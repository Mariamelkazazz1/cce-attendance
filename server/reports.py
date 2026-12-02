"""Report generation from stored attendance data: Excel, PDF, printable HTML."""
import html
import io
from collections import defaultdict
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from . import core, db

REPORT_TYPES = {
    "daily": "Daily Attendance Report",
    "weekly": "Weekly Attendance Report",
    "monthly": "Monthly Attendance Report",
    "employee": "Employee Attendance Report",
    "department": "Department Attendance Report",
    "late": "Late Arrival Report",
    "absence": "Absence Report",
    "working_hours": "Working Hours Report",
    "overtime": "Overtime Report",
    "leave": "Leave Report",
    "corrections": "Attendance Correction Report",
}

GREEN = "0B6B3A"


def hm(mins):
    return f"{mins // 60}:{mins % 60:02d}"


def resolve_range(rtype, d, start=None, end=None):
    if rtype == "daily":
        return d, d
    if rtype == "weekly":
        s = d - timedelta(days=d.weekday())
        return s, s + timedelta(days=6)
    if rtype == "monthly":
        s = d.replace(day=1)
        e = (s.replace(month=12, day=31) if s.month == 12 else s.replace(month=s.month + 1) - timedelta(days=1))
        return s, e
    return start or d.replace(day=1), end or d


def build(rtype, d, start=None, end=None, user_ids=None, dept_id=None, shift_id=None, status=None):
    """`user_ids`: None = all employees, list = restricted (the caller's scope, possibly narrowed to one employee)."""
    if rtype not in REPORT_TYPES:
        raise ValueError("unknown report type")
    d1, d2 = resolve_range(rtype, d, start, end)
    if (d2 - d1).days > 366:
        raise ValueError("range too large (max 366 days)")
    meta = {"from": d1.isoformat(), "to": d2.isoformat(), "generated": core.local(core.utcnow()).strftime("%Y-%m-%d %H:%M"),
            "timezone": core.setting("timezone"), "company": core.setting("company_name")}
    rows = core.build_rows(d1, d2, dept_id=dept_id, user_ids=user_ids, shift_id=shift_id)
    if status:
        rows = [r for r in rows if r["status"] == status]
    summary = core.summarize(rows)

    if rtype in ("daily", "weekly", "monthly", "employee", "department"):
        cols = ["Date", "Employee ID", "Name", "Department", "Shift", "Check-in", "Check-out", "Worked (h:mm)", "Status"]
        data = [[r["date"], r["employee_code"], r["full_name"], r["department"], r["shift_name"], r["check_in"] or "-", r["check_out"] or "-",
                 hm(r["worked_minutes"]), r["status"]] for r in rows]
    elif rtype == "late":
        cols = ["Date", "Employee ID", "Name", "Department", "Shift", "Check-in", "Minutes late"]
        data = [[r["date"], r["employee_code"], r["full_name"], r["department"], r["shift_name"], r["check_in"], r["late_minutes"]] for r in rows if r["status"] == "LATE"]
    elif rtype == "absence":
        cols = ["Date", "Employee ID", "Name", "Department", "Shift"]
        data = [[r["date"], r["employee_code"], r["full_name"], r["department"], r["shift_name"]] for r in rows if r["status"] == "ABSENT"]
    elif rtype == "working_hours":
        agg = defaultdict(lambda: {"days": 0, "mins": 0, "late": 0, "absent": 0, "early": 0, "row": None})
        for r in rows:
            a = agg[r["user_id"]]
            a["row"] = r
            if r["status"] in ("PRESENT", "LATE", "MISSING_CHECKOUT"):
                a["days"] += 1
            a["mins"] += r["worked_minutes"]
            a["late"] += r["status"] == "LATE"
            a["absent"] += r["status"] == "ABSENT"
            a["early"] += 1 if r["early_leave_minutes"] else 0
        cols = ["Employee ID", "Name", "Department", "Days present", "Total hours", "Avg h/day", "Late days", "Early departures", "Absent days"]
        data = [[a["row"]["employee_code"], a["row"]["full_name"], a["row"]["department"], a["days"], hm(a["mins"]),
                 hm(a["mins"] // a["days"]) if a["days"] else "0:00", a["late"], a["early"], a["absent"]] for a in agg.values()]
    elif rtype == "overtime":
        agg = defaultdict(lambda: {"mins": 0, "days": 0, "row": None})
        for r in rows:
            if r["overtime_minutes"]:
                a = agg[r["user_id"]]
                a["row"], a["mins"], a["days"] = r, a["mins"] + r["overtime_minutes"], a["days"] + 1
        cols = ["Employee ID", "Name", "Department", "Overtime days", "Overtime (h:mm)"]
        data = [[a["row"]["employee_code"], a["row"]["full_name"], a["row"]["department"], a["days"], hm(a["mins"])] for a in agg.values()]
    elif rtype == "leave":
        sql = ("SELECT lr.*, u.full_name, u.employee_code, d.name AS dept, lt.name AS type_name, m.full_name AS decider FROM leave_requests lr "
               "JOIN users u ON u.id=lr.user_id LEFT JOIN departments d ON d.id=u.department_id JOIN leave_types lt ON lt.id=lr.leave_type_id "
               "LEFT JOIN users m ON m.id=lr.decided_by WHERE lr.end_date>=? AND lr.start_date<=?")
        args = [d1.isoformat(), d2.isoformat()]
        if user_ids is not None:
            sql += f" AND lr.user_id IN ({','.join('?' * len(user_ids)) or 'NULL'})"
            args += list(user_ids)
        if dept_id:
            sql += " AND u.department_id=?"
            args.append(dept_id)
        if status:
            sql += " AND lr.status=?"
            args.append(status)
        cols = ["Employee ID", "Name", "Department", "Leave type", "From", "To", "Days", "Status", "Decided by", "Note"]
        data = [[r["employee_code"], r["full_name"], r["dept"] or "-", r["type_name"], r["start_date"], r["end_date"], r["days"], r["status"],
                 r["decider"] or "-", r["decision_note"] or ""] for r in db.q(sql + " ORDER BY lr.start_date DESC", args)]
    else:  # corrections
        sql = ("SELECT cr.*, u.full_name, u.employee_code, d.name AS dept, m.full_name AS decider FROM correction_requests cr "
               "JOIN users u ON u.id=cr.user_id LEFT JOIN departments d ON d.id=u.department_id LEFT JOIN users m ON m.id=cr.decided_by "
               "WHERE cr.work_date BETWEEN ? AND ?")
        args = [d1.isoformat(), d2.isoformat()]
        if user_ids is not None:
            sql += f" AND cr.user_id IN ({','.join('?' * len(user_ids)) or 'NULL'})"
            args += list(user_ids)
        if dept_id:
            sql += " AND u.department_id=?"
            args.append(dept_id)
        if status:
            sql += " AND cr.status=?"
            args.append(status)
        import json as _j
        cols = ["Employee ID", "Name", "Department", "Date", "Requested", "Status", "Decided by", "Note"]
        data = []
        for r in db.q(sql + " ORDER BY cr.work_date DESC", args):
            q_ = _j.loads(r["requested_json"])
            data.append([r["employee_code"], r["full_name"], r["dept"] or "-", r["work_date"], f"{q_.get('check_in') or '-'} - {q_.get('check_out') or '-'} ({q_.get('status', '')})",
                         r["status"], r["decider"] or "-", r["decision_note"] or ""])
    return {"title": REPORT_TYPES[rtype], "cols": cols, "rows": data, "meta": meta, "summary": summary}


# ---------------------------------------------------------------- Excel
def to_xlsx(rep):
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"[:31]
    ws["A1"] = f"C.C.E - {rep['meta']['company']}"
    ws["A1"].font = Font(bold=True, size=14, color=GREEN)
    ws["A2"] = rep["title"]
    ws["A2"].font = Font(bold=True, size=12)
    ws["A3"] = f"Period: {rep['meta']['from']} to {rep['meta']['to']}  |  Generated: {rep['meta']['generated']} ({rep['meta']['timezone']})"
    hdr = 5
    fill = PatternFill("solid", fgColor=GREEN)
    thin = Side(style="thin", color="BBBBBB")
    for i, c in enumerate(rep["cols"], 1):
        cell = ws.cell(row=hdr, column=i, value=c)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), fill
        cell.alignment = Alignment(horizontal="center")
    for ri, row in enumerate(rep["rows"], hdr + 1):
        for ci, v in enumerate(row, 1):
            cell = ws.cell(row=ri, column=ci, value=v)
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
    for i, c in enumerate(rep["cols"], 1):
        width = max([len(str(c))] + [len(str(r[i - 1])) for r in rep["rows"]] + [8])
        ws.column_dimensions[get_column_letter(i)].width = min(40, width + 3)
    ws.freeze_panes = ws.cell(row=hdr + 1, column=1)
    s = rep["summary"]
    ws.cell(row=hdr + len(rep["rows"]) + 2, column=1,
            value=f"Present: {s['present']}   Late: {s['late']}   Absent: {s['absent']}   Attendance rate: {s['attendance_rate']}%")
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


# ---------------------------------------------------------------- PDF (reportlab)
def to_pdf(rep, logo_path):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image

    font, fontb = "Helvetica", "Helvetica-Bold"
    try:  # DejaVu has wide glyph coverage (note: Arabic letters are NOT joined without a shaping engine)
        pdfmetrics.registerFont(TTFont("DJ", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"))
        pdfmetrics.registerFont(TTFont("DJB", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))
        font, fontb = "DJ", "DJB"
    except Exception:
        pass
    bio = io.BytesIO()
    doc = SimpleDocTemplate(bio, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=rep["title"], author="C.C.E")
    ss = getSampleStyleSheet()
    h = ss["Title"].clone("h")
    h.fontName, h.textColor = fontb, colors.HexColor("#" + GREEN)
    story = []
    try:
        story.append(Image(logo_path, width=28 * mm, height=24 * mm))
    except Exception:
        pass
    story += [Paragraph(f"C.C.E - {rep['meta']['company']}", h), Paragraph(rep["title"], ss["Heading2"]),
              Paragraph(f"Period {rep['meta']['from']} to {rep['meta']['to']} | Generated {rep['meta']['generated']} ({rep['meta']['timezone']})", ss["Normal"]),
              Spacer(1, 6)]
    data = [rep["cols"]] + [[str(v) for v in r] for r in rep["rows"]] if rep["rows"] else [rep["cols"], ["No records"] + [""] * (len(rep["cols"]) - 1)]
    t = Table(data, repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + GREEN)), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), fontb), ("FONTNAME", (0, 1), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BBBBBB")),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F6F3")])]))
    s = rep["summary"]
    story += [t, Spacer(1, 8), Paragraph(f"Present {s['present']} | Late {s['late']} | Absent {s['absent']} | Attendance rate {s['attendance_rate']}%", ss["Normal"])]
    doc.build(story)
    return bio.getvalue()


# ---------------------------------------------------------------- printable HTML (browser prints / saves PDF, full Arabic support)
def to_html(rep, logo_url):
    e = html.escape
    head = "".join(f"<th>{e(c)}</th>" for c in rep["cols"])
    body = "".join("<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in r) + "</tr>" for r in rep["rows"]) or \
           f"<tr><td colspan='{len(rep['cols'])}'>No records</td></tr>"
    s = rep["summary"]
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{e(rep['title'])}</title>
<style>body{{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:24px;color:#111}}header{{display:flex;gap:16px;align-items:center;border-bottom:3px solid #{GREEN};padding-bottom:10px}}
img{{height:70px}}h1{{margin:0;font-size:20px;color:#{GREEN}}}table{{border-collapse:collapse;width:100%;margin-top:16px;font-size:12px}}
th{{background:#{GREEN};color:#fff;text-align:left;padding:6px}}td{{border-bottom:1px solid #ddd;padding:5px 6px}}tr:nth-child(even) td{{background:#f4f8f5}}
.s{{margin-top:14px;font-weight:600}}@media print{{button{{display:none}}}}</style></head><body>
<header><img src="{e(logo_url)}" alt="C.C.E"><div><h1>{e(rep['meta']['company'])}</h1><div>{e(rep['title'])}</div>
<div style="font-size:12px;color:#555">Period {rep['meta']['from']} to {rep['meta']['to']} &middot; Generated {rep['meta']['generated']} ({e(rep['meta']['timezone'])})</div></div></header>
<button onclick="print()" style="margin-top:12px;padding:8px 14px">Print / Save as PDF</button>
<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>
<div class="s">Present {s['present']} &middot; Late {s['late']} &middot; Absent {s['absent']} &middot; Attendance rate {s['attendance_rate']}%</div></body></html>"""
