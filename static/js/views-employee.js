/* Employee portal: dashboard, attendance history, leave, correction requests. Employees never record or edit attendance here. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, $$, icon, tile, mins, badge, fmtDT, toast, dataTable, tilt, formModal, confirmBox } = CCE;
  CCE.views = CCE.views || {};

  const clock = (host) => {
    const tick = () => { host.textContent = new Intl.DateTimeFormat(CCE.locale(), { timeZone: CCE.settings.timezone, hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(new Date(CCE.now())); };
    tick(); return setInterval(tick, 1000);
  };
  const stat = (ico, v, l, c) => html`<div class="card stat tilt">${tile(ico, c)}<div><div class="v">${v}</div><div class="l">${l}</div></div></div>`;
  const REQ_BADGE = { PENDING: 'b-warn', APPROVED: 'b-ok', REJECTED: 'b-bad', CANCELLED: 'b-neutral' };
  const REQ_LABEL = { PENDING: 'Pending', APPROVED: 'Approved', REJECTED: 'Rejected', CANCELLED: 'Cancelled' };
  const reqBadge = (s) => html`<span class="badge ${REQ_BADGE[s]}"><i class="dot"></i>${REQ_LABEL[s] || s}</span>`;
  CCE.reqBadge = reqBadge;
  const dayName = (iso) => new Intl.DateTimeFormat(CCE.locale(), { timeZone: 'UTC', weekday: 'short', day: '2-digit', month: 'short', year: 'numeric' }).format(new Date(iso + 'T00:00:00Z'));
  CCE.dayName = dayName;

  function histCols(onFix) {
    return [{ label: 'Date', render: (r) => dayName(r.date), sort: (r) => r.date }, { key: 'shift_name', label: 'Shift' },
      { label: 'Check-in', render: (r) => r.check_in || '-', sort: (r) => r.check_in }, { label: 'Check-out', render: (r) => r.check_out || '-', sort: (r) => r.check_out },
      { label: 'Hours', render: (r) => (r.worked_minutes ? mins(r.worked_minutes) : '-'), sort: (r) => r.worked_minutes },
      { label: 'Notes', render: (r) => [r.late_minutes ? `${CCE.t('Late')} ${r.late_minutes}m` : '', r.early_leave_minutes ? `${CCE.t('Early')} ${r.early_leave_minutes}m` : '', r.overtime_minutes ? `${CCE.t('Overtime')} ${mins(r.overtime_minutes)}` : ''].filter(Boolean).join(' · ') || '-' },
      { label: 'Status', render: (r) => badge(r.status), sort: (r) => r.status },
      ...(onFix ? [{ label: '', render: (r) => (['ABSENT', 'MISSING_CHECKOUT', 'PRESENT', 'LATE'].includes(r.status) ? html`<button class="btn ghost sm" data-fix="${r.date}|${r.shift_id}">Request correction</button>` : '') }] : [])];
  }

  // ------------------------------------------------------------------ dashboard (read-only)
  CCE.views['/home'] = async (ctx) => {
    const u = ctx.user;
    const [td, ov] = await Promise.all([CCE.api.get('/api/my/today'), CCE.api.get('/api/my/overview')]);
    const s = ov.month;
    const hour = +new Intl.DateTimeFormat('en-GB', { timeZone: CCE.settings.timezone, hour: '2-digit', hour12: false }).format(new Date(CCE.now()));
    const greet = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
    const dateStr = new Intl.DateTimeFormat(CCE.locale(), { timeZone: CCE.settings.timezone, dateStyle: 'full' }).format(new Date(CCE.now()));
    const open = td.rows.find((r) => r.check_in && !r.check_out);
    const main = open || td.rows[0];
    const state = open ? (open.status === 'MISSING_CHECKOUT' ? 'MISSING_CHECKOUT' : 'CHECKED_IN') : td.rows.some((r) => r.check_out) ? 'COMPLETED' : 'NOT_CHECKED_IN';
    mount(ctx.el, html`
      <div class="top"><div><h1>${greet}, ${u.full_name.split(' ')[0]}</h1><div class="muted">${dateStr} &middot; ${u.employee_code} &middot; ${u.department || 'No department'}</div></div></div>
      <div class="hero">
        <div class="card tilt"><div class="row wrap"><div><div class="muted small">Company time (${CCE.settings.timezone})</div><div class="clock" id="clk"></div></div><div class="spacer"></div>${badge(state === 'CHECKED_IN' ? (main.status) : state)}</div>
          <div class="notice" style="margin-top:16px">${icon('info')} Attendance is recorded automatically when you are identified at the company attendance station. There is nothing to press here.</div>
          ${!td.face_enrolled ? html`<div class="notice" style="background:rgba(245,185,66,.12);border-color:rgba(245,185,66,.4)">Your face is not registered yet. Ask your manager or the administrator to register it so the station can recognise you.</div>` : ''}</div>
        <div class="card tilt"><h3>Today</h3>
          ${td.shifts.filter((x) => x.works_today).length ? td.shifts.filter((x) => x.works_today).map((sh) => { const r = td.rows.find((x) => x.shift_id === sh.id && x.date === td.date); return html`<div class="tline">${tile('clock')}<div><div class="muted small">${sh.name} ${sh.start} - ${sh.end}${sh.overnight ? ' (overnight)' : ''}</div><div class="t">${r && r.check_in ? r.check_in : '--:--'} <span class="muted">→</span> ${r && r.check_out ? r.check_out : '--:--'}</div></div><div style="margin-inline-start:auto">${r ? badge(r.status) : badge('NOT_YET')}</div></div>`; }) : html`<p class="muted">You have no scheduled shift today.</p>`}
        </div></div>
      <div class="grid g4 keep2" style="margin-top:16px">${stat('check', s.present, 'Days present (month)')}${stat('alert', s.late, 'Late arrivals', 'amber')}${stat('x', s.absent, 'Absences', 'red')}${stat('work', Math.floor(s.worked_minutes / 60) + 'h', 'Hours worked', 'silver')}</div>
      <div class="grid g2" style="margin-top:16px"><div class="card"><h3>Leave balances (this year)</h3>${ov.balances.map((b) => html`<div class="setrow"><div><b>${b.name}</b><div class="small muted">${b.pending ? b.pending + ' ' + CCE.t('pending') : ''}</div></div><div><b>${b.remaining === null ? '∞' : b.remaining}</b> <span class="muted small">/ ${b.entitlement === null ? '∞' : b.entitlement}</span></div></div>`)}<a class="btn sm" href="#/leave" style="margin-top:10px">${icon('plus')} Request leave</a></div>
        <div class="card"><h3>Requests</h3><div class="setrow"><div><b>Leave requests pending</b></div><b>${ov.pending_leave}</b></div><div class="setrow"><div><b>Correction requests pending</b></div><b>${ov.pending_corrections}</b></div>
          <div class="setrow"><div><b>Unread notifications</b></div><b>${ov.unread}</b></div><a class="btn ghost sm" href="#/attendance" style="margin-top:10px">View my attendance</a></div></div>`);
    ctx.timers.push(clock($('#clk', ctx.el)));
    ctx.on('notification', () => CCE.views['/home'](ctx));
  };

  // ------------------------------------------------------------------ attendance history
  CCE.views['employee:/attendance'] = async (ctx) => {
    const t = CCE.today(); let from = t.slice(0, 8) + '01', to = t;
    mount(ctx.el, html`<div class="top"><h1>My Attendance</h1><div class="spacer"></div><input class="in" type="date" id="f" value="${from}" aria-label="From"><input class="in" type="date" id="t" value="${to}" aria-label="To"></div>
      <div class="grid g4 keep2" id="sum"></div><div class="card" style="margin-top:16px"><div id="tbl"></div></div>`);
    const load = async () => {
      const r = await CCE.api.get(`/api/my/history?from=${from}&to=${to}`), s = r.summary;
      mount($('#sum', ctx.el), html`${stat('check', s.present, 'Present')}${stat('alert', s.late, 'Late', 'amber')}${stat('x', s.absent, 'Absent', 'red')}${stat('work', mins(s.worked_minutes), 'Working hours' + (s.overtime_minutes ? ' (+' + mins(s.overtime_minutes) + ' overtime)' : ''), 'silver')}`);
      dataTable($('#tbl', ctx.el), { rows: r.rows.slice().reverse(), pageSize: 20, columns: histCols(true), empty: 'No attendance records for this period' });
      $$('[data-fix]', ctx.el).forEach((b) => b.addEventListener('click', () => { const [d, sid] = b.dataset.fix.split('|'); correctionModal(ctx, { work_date: d, shift_id: +sid }); }));
      tilt(ctx.el);
    };
    $('#f', ctx.el).addEventListener('change', (e) => { if (e.target.value) { from = e.target.value; load(); } });
    $('#t', ctx.el).addEventListener('change', (e) => { if (e.target.value) { to = e.target.value; load(); } });
    await load();
  };

  // ------------------------------------------------------------------ correction requests
  function correctionModal(ctx, pre = {}) {
    const shifts = ctx.user.shifts || [];
    formModal({ title: 'Request an attendance correction', intro: 'Your manager will review it. Your attendance record is not changed until a manager approves, and the original is always kept.', submit: 'Send request',
      fields: [{ name: 'work_date', label: 'Date', type: 'date', required: true, value: pre.work_date || '' },
        { name: 'shift_id', label: 'Shift', type: 'select', value: pre.shift_id ?? '', options: [...shifts.map((s) => ({ value: s.id, label: `${s.name} (${s.start}-${s.end})` })), { value: 0, label: 'Outside my shifts' }] },
        { name: 'status', label: 'Status that should be recorded', type: 'select', value: 'PRESENT', options: [{ value: 'PRESENT', label: 'Present' }, { value: 'LATE', label: 'Late' }, { value: 'ABSENT', label: 'Absent' }, { value: 'ON_LEAVE', label: 'On leave' }] },
        { name: 'check_in', label: 'Check-in time', type: 'time' }, { name: 'check_out', label: 'Check-out time', type: 'time' },
        { name: 'reason', label: 'What happened?', type: 'textarea', required: true }, { name: 'evidence', label: 'Supporting file (optional, JPEG/PNG/PDF up to 3 MB)', type: 'file', accept: 'image/jpeg,image/png,application/pdf' }],
      onSubmit: async (v) => {
        const body = { work_date: v.work_date, shift_id: +v.shift_id || 0, status: v.status, check_in: v.check_in || null, check_out: v.check_out || null, reason: v.reason };
        const f = await CCE.readFile(v.evidence); if (f) body.attachment = f;
        await CCE.api.post('/api/my/corrections', body); toast('Request sent to your manager');
        if (ctx.refresh) ctx.refresh(); else location.hash = '#/corrections';
      } });
  }

  CCE.views['/corrections'] = async (ctx) => {
    ctx.refresh = () => CCE.views['/corrections'](ctx);
    const r = await CCE.api.get('/api/my/corrections');
    mount(ctx.el, html`<div class="top"><h1>Correction Requests</h1><div class="spacer"></div><button class="btn" id="new">${icon('plus')} New request</button></div><div class="card"><div id="tbl"></div></div>`);
    dataTable($('#tbl', ctx.el), { rows: r.items, pageSize: 15, empty: 'No correction requests yet', columns: [
      { label: 'Date', render: (x) => dayName(x.work_date), sort: (x) => x.work_date }, { key: 'shift_name', label: 'Shift' },
      { label: 'Requested', render: (x) => `${x.requested.check_in || '-'} → ${x.requested.check_out || '-'} (${CCE.STATUS_LABEL[x.requested.status] || x.requested.status})` },
      { key: 'reason', label: 'Reason' }, { label: 'Status', render: (x) => html`${reqBadge(x.status)}${x.decision_note ? html`<div class="small muted">${x.decided_by}: ${x.decision_note}</div>` : ''}` },
      { label: '', render: (x) => html`${x.has_evidence ? html`<a class="btn ghost sm" target="_blank" href="/api/correction-requests/${x.id}/evidence">File</a>` : ''}${x.status === 'PENDING' ? html`<button class="btn ghost sm" data-c="${x.id}">Cancel</button>` : ''}` }] });
    $$('[data-c]', ctx.el).forEach((b) => b.addEventListener('click', async () => { if (await confirmBox('Cancel this request?', 'The request will be withdrawn.', 'Cancel request')) { await CCE.api.post(`/api/my/corrections/${b.dataset.c}/cancel`); toast('Request cancelled'); ctx.refresh(); } }));
    $('#new', ctx.el).addEventListener('click', () => correctionModal(ctx));
  };

  // ------------------------------------------------------------------ leave
  CCE.views['/leave'] = async (ctx) => {
    const [r, lt] = await Promise.all([CCE.api.get('/api/my/leave'), CCE.api.get('/api/leave-types')]);
    const redo = () => CCE.views['/leave'](ctx);
    mount(ctx.el, html`<div class="top"><h1>Leave</h1><div class="spacer"></div><button class="btn" id="new">${icon('plus')} Request leave</button></div>
      <div class="grid g4 keep2">${r.balances.map((b) => html`<div class="card stat tilt">${tile('leave')}<div><div class="v">${b.remaining === null ? '∞' : b.remaining}</div><div class="l">${b.name} remaining${b.pending ? ' (' + b.pending + ' ' + CCE.t('pending') + ')' : ''}</div></div></div>`)}</div>
      <div class="card" style="margin-top:16px"><div id="tbl"></div></div>`);
    dataTable($('#tbl', ctx.el), { rows: r.items, pageSize: 15, empty: 'No leave requests yet', columns: [
      { key: 'type', label: 'Type' }, { label: 'From', render: (x) => dayName(x.start_date), sort: (x) => x.start_date }, { label: 'To', render: (x) => dayName(x.end_date) }, { key: 'days', label: 'Days' }, { key: 'reason', label: 'Reason' },
      { label: 'Status', render: (x) => html`${reqBadge(x.status)}${x.decision_note ? html`<div class="small muted">${x.decided_by}: ${x.decision_note}</div>` : ''}` },
      { label: '', render: (x) => html`${x.has_document ? html`<a class="btn ghost sm" target="_blank" href="/api/leave-requests/${x.id}/document">File</a>` : ''}${x.status === 'PENDING' ? html`<button class="btn ghost sm" data-c="${x.id}">Cancel</button>` : ''}` }] });
    $$('[data-c]', ctx.el).forEach((b) => b.addEventListener('click', async () => { if (await confirmBox('Cancel this request?', 'The request will be withdrawn.', 'Cancel request')) { await CCE.api.post(`/api/my/leave/${b.dataset.c}/cancel`); toast('Request cancelled'); redo(); } }));
    $('#new', ctx.el).addEventListener('click', () => formModal({ title: 'Request leave', intro: 'Your manager will be notified. Only working days from your shifts count.', submit: 'Send request',
      fields: [{ name: 'leave_type_id', label: 'Leave type', type: 'select', options: lt.items.map((t) => ({ value: t.id, label: t.name })) }, { name: 'start_date', label: 'From', type: 'date', required: true }, { name: 'end_date', label: 'To', type: 'date', required: true },
        { name: 'reason', label: 'Reason', type: 'textarea', required: true }, { name: 'doc', label: 'Supporting document (optional, JPEG/PNG/PDF up to 3 MB)', type: 'file', accept: 'image/jpeg,image/png,application/pdf' }],
      onSubmit: async (v) => { const body = { leave_type_id: +v.leave_type_id, start_date: v.start_date, end_date: v.end_date, reason: v.reason }; const f = await CCE.readFile(v.doc); if (f) body.attachment = f; await CCE.api.post('/api/my/leave', body); toast('Request sent to your manager'); redo(); } }));
  };
})();
