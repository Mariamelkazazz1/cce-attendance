/* Manager portal (also used by Super Admin): dashboard, employees, face enrolment, attendance, requests, shifts, reports.
   Everything is scoped by the server to the employees this manager is authorised for. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, $$, icon, tile, mins, badge, fmtDT, toast, dataTable, tilt, formModal, confirmBox, modal, COL } = CCE;
  const qs = CCE.qs;
  CCE.views = CCE.views || {};
  const sel = (id, opts, val = '') => html`<select class="in" id="${id}">${opts.map((o) => html`<option value="${o.value}" ${raw(String(o.value) === String(val) ? 'selected' : '')}>${o.label}</option>`)}</select>`;
  const deptOpts = async (all = true) => [{ value: '', label: all ? 'All departments' : 'None' }, ...(await CCE.api.get('/api/departments')).items.map((d) => ({ value: d.id, label: d.name }))];
  const shiftOpts = async (all = true) => [{ value: '', label: all ? 'All shifts' : 'None' }, ...(await CCE.api.get('/api/shifts')).items.filter((s) => s.active || all).map((s) => ({ value: s.id, label: `${s.name} (${s.start_time}-${s.end_time})` }))];
  const statusOpts = [{ value: '', label: 'All statuses' }, ...['PRESENT', 'LATE', 'ABSENT', 'MISSING_CHECKOUT', 'ON_LEAVE'].map((s) => ({ value: s, label: CCE.STATUS_LABEL[s] }))];
  const stat = (ico, v, l, c) => html`<div class="card stat tilt">${tile(ico, c)}<div><div class="v">${v}</div><div class="l">${l}</div></div></div>`;
  const dayName = (d) => CCE.dayName(d);

  // ------------------------------------------------------------------ dashboard
  CCE.views['/dashboard'] = async (ctx) => {
    let day = CCE.today(), dept = '', q = '', st = '', rows = [];
    const depts = await deptOpts();
    mount(ctx.el, html`<div class="top"><div><h1>Attendance Overview</h1><div class="muted">Live from stored attendance records &middot; ${ctx.me.scope_all ? 'all employees' : 'your team'}</div></div><div class="spacer"></div>
      <input class="in" type="date" id="d" value="${day}" aria-label="Date">${sel('dp', depts)}</div>
      <div class="grid g4 keep2" id="stats"></div>
      <div class="grid g3" style="margin-top:16px"><div class="card"><h3>Today's attendance</h3><div id="c1"></div></div><div class="card" style="grid-column:span 2"><h3>Last 7 days</h3><div id="c2"></div></div></div>
      <div class="grid g2" style="margin-top:16px"><div class="card"><h3>By department</h3><div id="c3"></div></div><div class="card" id="pend"></div></div>
      <div class="card" style="margin-top:16px"><h3>Employee attendance</h3><div class="tools"><input class="in grow" id="q" placeholder="Search name or ID">${sel('sf', statusOpts)}</div><div id="tbl"></div></div>`);
    const table = () => {
      let r = rows; if (q) r = r.filter((x) => (x.full_name + x.employee_code).toLowerCase().includes(q.toLowerCase())); if (st) r = r.filter((x) => x.status === st);
      dataTable($('#tbl', ctx.el), { rows: r, pageSize: 12, empty: 'No records for this selection', onRow: (x) => (location.hash = '#/attendance?u=' + x.user_id), columns: [
        { label: 'Employee', render: (x) => html`<b>${x.full_name}</b><div class="small muted">${x.employee_code}</div>`, sort: (x) => x.full_name }, { key: 'department', label: 'Department' }, { key: 'shift_name', label: 'Shift' },
        { label: 'Check-in', render: (x) => x.check_in || '-', sort: (x) => x.check_in }, { label: 'Check-out', render: (x) => x.check_out || '-', sort: (x) => x.check_out },
        { label: 'Hours', render: (x) => (x.worked_minutes ? mins(x.worked_minutes) : '-'), sort: (x) => x.worked_minutes }, { label: 'Status', render: (x) => badge(x.status), sort: (x) => x.status }] });
    };
    const draw = async () => {
      const d = await CCE.api.get('/api/dashboard?' + qs({ date: day, department_id: dept })); if (ctx.dead) return;
      const s = d.summary; rows = d.rows;
      mount($('#stats', ctx.el), html`${stat('users', d.total_employees, 'Employees')}${stat('check', s.present, 'Present')}${stat('x', s.absent, 'Absent', 'red')}${stat('alert', s.late, 'Late arrivals', 'amber')}${stat('work', s.currently_working, 'Currently working', 'blue')}${stat('out', s.checked_out, 'Checked out', 'silver')}${stat('clock', s.missing_checkout, 'Missing check-out', 'amber')}${stat('pct', s.attendance_rate + '%', 'Attendance rate')}`);
      tilt($('#stats', ctx.el));
      CCE.donut($('#c1', ctx.el), { center: s.attendance_rate + '%', segments: [{ name: 'On time', value: Math.max(0, s.present - s.late), color: COL.green }, { name: 'Late', value: s.late, color: COL.amber }, { name: 'Absent', value: s.absent, color: COL.red }, { name: 'On leave', value: s.on_leave, color: COL.silver }] });
      CCE.barChart($('#c2', ctx.el), { labels: d.trend.map((t) => t.date.slice(5)), stacked: true, series: [{ name: 'On time', color: COL.green, values: d.trend.map((t) => t.present) }, { name: 'Late', color: COL.amber, values: d.trend.map((t) => t.late) }, { name: 'Absent', color: COL.red, values: d.trend.map((t) => t.absent) }] });
      CCE.barChart($('#c3', ctx.el), { labels: d.by_department.map((x) => x.department), series: [{ name: 'Present', color: COL.green, values: d.by_department.map((x) => x.present) }, { name: 'Late', color: COL.amber, values: d.by_department.map((x) => x.late) }, { name: 'Absent', color: COL.red, values: d.by_department.map((x) => x.absent) }] });
      mount($('#pend', ctx.el), html`<h3>Waiting for your decision</h3><div class="setrow"><div><b>Leave requests</b></div><a class="btn sm ${d.pending.leave ? '' : 'ghost'}" href="#/requests">${d.pending.leave}</a></div><div class="setrow"><div><b>Correction requests</b></div><a class="btn sm ${d.pending.corrections ? '' : 'ghost'}" href="#/requests?tab=corrections">${d.pending.corrections}</a></div>
        <div class="setrow"><div><b>Unread notifications</b></div><a class="btn ghost sm" href="#/notifications">${d.unread}</a></div>`);
      table();
    };
    $('#d', ctx.el).addEventListener('change', (e) => { if (e.target.value) { day = e.target.value; draw(); } });
    $('#dp', ctx.el).addEventListener('change', (e) => { dept = e.target.value; draw(); });
    $('#sf', ctx.el).addEventListener('change', (e) => { st = e.target.value; table(); });
    let tm; $('#q', ctx.el).addEventListener('input', (e) => { q = e.target.value; clearTimeout(tm); tm = setTimeout(table, 200); });
    await draw();
    ctx.on('notification', () => { if (day === CCE.today()) draw().catch(() => {}); });
  };

  // ------------------------------------------------------------------ employees
  async function personFields(e, creating, ctx) {
    const [depts, shifts, titles] = await Promise.all([deptOpts(false), CCE.api.get('/api/shifts'), CCE.api.get('/api/job-titles')]);
    const mgrs = ctx.user.role === 'admin' ? (await CCE.api.get('/api/managers')).items : [];
    return [
      { name: 'full_name', label: 'Full name', required: true, value: e.full_name, max: 100 },
      ...(creating ? [{ name: 'employee_code', label: 'Employee ID', required: true, pattern: '[A-Za-z0-9._\\-]{2,32}', hint: 'Letters, digits . _ - (2-32). Used to sign in.' },
        { name: 'password', label: 'Temporary password', type: 'password', required: true, autocomplete: 'new-password', hint: 'At least 10 characters, upper and lower case and a digit. Changed at first sign-in.' }] : []),
      { name: 'email', label: 'Email (for password recovery)', type: 'email', value: e.email }, { name: 'phone', label: 'Phone', type: 'tel', value: e.phone },
      { name: 'department_id', label: 'Department', type: 'select', options: depts, value: e.department_id ?? '' },
      { name: 'job_title', label: 'Job title', type: 'select', value: e.job_title || '', options: [{ value: '', label: 'None' }, ...titles.items.filter((t) => t.active || t.name === e.job_title).map((t) => ({ value: t.name, label: t.name }))] },
      ...(mgrs.length || ctx.user.role === 'admin' ? [{ name: 'manager_id', label: 'Assigned manager', type: 'select', value: e.manager_id ?? '', options: [{ value: '', label: 'None' }, ...mgrs.filter((m) => m.active).map((m) => ({ value: m.id, label: m.full_name }))] }] : []),
      { name: 'shift_ids', label: 'Shifts (leave empty to use the department shifts)', type: 'checks', value: e.shift_ids || [], options: shifts.items.filter((s) => s.active).map((s) => ({ value: s.id, label: `${s.name} ${s.start_time}-${s.end_time}` })) }];
  }
  const cleanPerson = (v) => { const o = { ...v }; for (const k of ['department_id', 'manager_id']) if (k in o) o[k] = o[k] === '' ? null : Number(o[k]); return o; };

  CCE.views['/employees'] = async (ctx) => {
    let q = '', dept = '', rows = [];
    const canEdit = ctx.can('manage_employees'), canFace = ctx.can('enroll_faces'), depts = await deptOpts();
    mount(ctx.el, html`<div class="top"><div><h1>Employees</h1><div class="muted">Accounts, shifts and face registration</div></div><div class="spacer"></div>${canEdit ? html`<button class="btn" id="add">${icon('plus')} Add employee</button>` : ''}</div>
      <div class="card"><div class="tools"><input class="in grow" id="q" placeholder="Search name, ID or email">${sel('dp', depts)}</div><div id="tbl"></div></div>`);
    const draw = () => dataTable($('#tbl', ctx.el), { rows, pageSize: 12, empty: 'No employees to show.', columns: [
      { label: 'Employee', render: (r) => html`<div class="row">${r.has_photo ? html`<img src="/api/users/${r.id}/photo" alt="" style="width:34px;height:34px;border-radius:50%;object-fit:cover">` : html`<div class="avatar">${CCE.initials(r.full_name)}</div>`}<div><b>${r.full_name}</b><div class="small muted">${r.employee_code} &middot; ${r.job_title || ''}</div></div></div>`, sort: (r) => r.full_name },
      { label: 'Department', render: (r) => r.department || '-', sort: (r) => r.department }, { label: 'Manager', render: (r) => r.manager_name || '-' },
      { label: 'Shifts', render: (r) => (r.shifts || []).map((s) => s.name).join(', ') || '-' },
      { label: 'Face', render: (r) => (r.face_enrolled ? html`<span class="badge b-ok">Registered</span>` : html`<span class="badge b-warn">Pending</span>`), sort: (r) => +r.face_enrolled },
      { label: 'Status', render: (r) => (r.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Deactivated</span>`), sort: (r) => +r.active },
      { label: 'Actions', render: (r) => html`<div class="row wrap" style="gap:6px">${canEdit ? html`<button class="btn ghost sm" data-a="edit" data-id="${r.id}" title="Edit">${icon('edit')}</button><button class="btn ghost sm" data-a="link" data-id="${r.id}" title="Create a password reset link">${icon('key')}</button><button class="btn ghost sm" data-a="photo" data-id="${r.id}" title="Photo">${icon('camera')}</button>` : ''}
        ${canFace && r.active ? html`<a class="btn sm" href="#/enroll/${r.id}">${icon('face')} ${r.face_enrolled ? 'Re-register' : 'Register face'}</a>` : ''}${canFace && r.face_enrolled ? html`<button class="btn ghost sm" data-a="rmface" data-id="${r.id}" title="Delete face data">${icon('trash')}</button>` : ''}
        <a class="btn ghost sm" href="#/attendance?u=${r.id}" title="Attendance">${icon('cal')}</a></div>` }] });
    const load = async () => { rows = (await CCE.api.get('/api/employees?' + qs({ q, department_id: dept }))).items; draw(); };
    $('#tbl', ctx.el).addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-a]'); if (!b) return; const r = rows.find((x) => x.id === +b.dataset.id);
      try {
        if (b.dataset.a === 'edit') { const f = await personFields(r, false, ctx); f.push({ name: 'active', label: 'Account active', type: 'checkbox', value: r.active }); formModal({ title: 'Edit employee', fields: f, onSubmit: async (v) => { await CCE.api.put('/api/employees/' + r.id, cleanPerson(v)); toast('Employee updated'); load(); } }); }
        if (b.dataset.a === 'link') { const x = await CCE.api.post(`/api/users/${r.id}/reset-link`); modal(html`<h2>Password reset link</h2><p class="muted">Give this one-time link to ${r.full_name} in person. It works once and expires in ${x.expires_in_minutes} minutes.</p><div class="code">${x.link}</div><div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" data-close>Close</button></div>`); }
        if (b.dataset.a === 'photo') { const i = document.createElement('input'); i.type = 'file'; i.accept = 'image/jpeg,image/png,image/webp'; i.onchange = async () => { try { await CCE.api.put(`/api/employees/${r.id}/photo`, { photo: await CCE.resizePhoto(i.files[0]) }); toast('Photo saved'); load(); } catch (e) { toast(e.message, true); } }; i.click(); }
        if (b.dataset.a === 'rmface' && await confirmBox('Delete face data?', `${r.full_name} will need to be registered again before the station can recognise them.`, 'Delete')) { await CCE.api.del(`/api/employees/${r.id}/face`); toast('Face data deleted'); load(); }
      } catch (e) { toast(e.message, true); }
    });
    const add = $('#add', ctx.el);
    if (add) add.addEventListener('click', async () => formModal({ title: 'Add employee', fields: await personFields({}, true, ctx), submit: 'Create employee', onSubmit: async (v) => { await CCE.api.post('/api/employees', cleanPerson(v)); toast('Employee created'); load(); } }));
    $('#dp', ctx.el).addEventListener('change', (e) => { dept = e.target.value; load(); });
    let tm; $('#q', ctx.el).addEventListener('input', (e) => { q = e.target.value; clearTimeout(tm); tm = setTimeout(load, 250); });
    await load();
  };

  // ------------------------------------------------------------------ supervised face enrolment (consent first)
  CCE.views['/enroll'] = async (ctx) => {
    const id = +ctx.params[0];
    if (!ctx.can('enroll_faces')) { location.hash = '#/employees'; return; }
    let emp; try { emp = await CCE.api.get('/api/employees/' + id); } catch { mount(ctx.el, html`<div class="card empty">Employee not found</div>`); return; }
    const health = await CCE.api.get('/api/health');
    if (!health.face_engine_ready) { mount(ctx.el, html`<div class="card" style="max-width:560px"><h2>Face recognition engine is not available</h2><p class="muted">The server cannot register or recognise faces until the face models are installed. See the installation guide, then run <span class="mono">python manage.py check</span>.</p><a class="btn ghost" href="#/employees">Back</a></div>`); return; }
    const head = html`<div class="top"><div><h1>Register face: ${emp.full_name}</h1><div class="muted">${emp.employee_code}</div></div></div>`;
    const consentStep = () => {
      mount(ctx.el, html`${head}<div class="card" style="max-width:660px"><h3>Biometric consent required</h3><div class="consent">${CCE.CONSENT_POINTS()}</div>
        <label class="check" style="margin:14px 0"><input type="checkbox" id="ok"><span>${emp.full_name} has given consent (signed form on file or confirmed in person). This is recorded under my name in the audit log.</span></label>
        <div class="row"><a class="btn ghost" href="#/employees">Back</a><button class="btn" id="go" disabled>Record consent and continue</button></div></div>`);
      $('#ok', ctx.el).addEventListener('change', (e) => ($('#go', ctx.el).disabled = !e.target.checked));
      $('#go', ctx.el).addEventListener('click', async () => { try { await CCE.api.post(`/api/employees/${id}/consent`, { agree: true }); emp.consent = true; capture(); } catch (e) { toast(e.message, true); } });
    };
    const capture = () => {
      mount(ctx.el, html`${head}<p class="muted" style="margin-top:-8px">Ask the employee to look at the camera, then turn their head as instructed. This takes about 15 seconds.</p><div id="flow"></div>`);
      const f = CCE.enrollFlow($('#flow', ctx.el), id, {
        onDone: () => mount(ctx.el, html`<div class="result"><div class="card" style="max-width:460px;text-align:center"><div class="seal">${icon('check')}</div><h2>Face registered</h2><p class="muted">${emp.full_name} can now be identified at the attendance station.</p><a class="btn" href="#/employees">Back to employees</a></div></div>`),
        onFail: (x) => { mount(ctx.el, html`<div class="result"><div class="card" style="max-width:460px;text-align:center"><div class="seal bad">${icon('x')}</div><h2>${x.title}</h2><p class="muted">${x.message}</p><div class="row" style="justify-content:center"><a class="btn ghost" href="#/employees">Back</a><button class="btn" id="again">Try again</button></div></div></div>`); $('#again', ctx.el).addEventListener('click', capture); },
        onCancel: () => (location.hash = '#/employees') });
      ctx.cleanups.push(() => f.stop());
    };
    if (emp.consent) capture(); else consentStep();
  };

  // ------------------------------------------------------------------ attendance
  CCE.views['/attendance'] = async (ctx) => {
    const p = new URLSearchParams(location.hash.split('?')[1] || '');
    const f = { from: CCE.today(), to: CCE.today(), department_id: '', shift_id: '', user_id: p.get('u') || '', status: '', q: '' };
    if (f.user_id) f.from = CCE.today().slice(0, 8) + '01';
    const [depts, shifts, emps] = await Promise.all([deptOpts(), shiftOpts(), CCE.api.get('/api/employees')]);
    const canFix = ctx.can('approve_requests');
    mount(ctx.el, html`<div class="top"><div><h1>Attendance</h1><div class="muted">Check-in and check-out monitoring, absences, overtime and corrections</div></div><div class="spacer"></div>${canFix ? html`<button class="btn" id="manual">${icon('plus')} Manual entry</button>` : ''}</div>
      <div class="card"><div class="tools"><input class="in" type="date" id="from" value="${f.from}" aria-label="From"><input class="in" type="date" id="to" value="${f.to}" aria-label="To">${sel('dp', depts)}${sel('sh', shifts)}${sel('ef', [{ value: '', label: 'All employees' }, ...emps.items.map((e) => ({ value: e.id, label: e.full_name }))], f.user_id)}${sel('sf', statusOpts)}<input class="in grow" id="q" placeholder="Search"></div>
      <div class="row wrap" id="chips" style="margin-bottom:12px"></div><div id="tbl"></div></div>`);
    let cur = [];
    const load = async () => {
      const r = await CCE.api.get('/api/attendance?' + qs(f)), s = r.summary; if (ctx.dead) return; cur = r.rows;
      mount($('#chips', ctx.el), html`<span class="badge b-ok">Present ${s.present}</span><span class="badge b-warn">Late ${s.late}</span><span class="badge b-bad">Absent ${s.absent}</span><span class="badge b-neutral">On leave ${s.on_leave}</span><span class="badge b-warn">Missing check-out ${s.missing_checkout}</span><span class="badge b-neutral">Early departures ${s.early_leave}</span><span class="badge b-neutral">Overtime ${mins(s.overtime_minutes)}</span><span class="badge b-neutral">Rate ${s.attendance_rate}%</span>`);
      dataTable($('#tbl', ctx.el), { rows: cur, pageSize: 20, empty: 'No records', columns: [
        { label: 'Date', render: (x) => dayName(x.date), sort: (x) => x.date }, { label: 'Employee', render: (x) => html`<b>${x.full_name}</b><div class="small muted">${x.employee_code}</div>`, sort: (x) => x.full_name }, { key: 'shift_name', label: 'Shift' },
        { label: 'In', render: (x) => x.check_in || '-', sort: (x) => x.check_in }, { label: 'Out', render: (x) => x.check_out || '-', sort: (x) => x.check_out },
        { label: 'Hours', render: (x) => (x.worked_minutes ? mins(x.worked_minutes) : '-'), sort: (x) => x.worked_minutes },
        { label: 'Notes', render: (x) => [x.late_minutes ? `${CCE.t('Late')} ${x.late_minutes}m` : '', x.early_leave_minutes ? `${CCE.t('Early')} ${x.early_leave_minutes}m` : '', x.overtime_minutes ? `${CCE.t('Overtime')} ${mins(x.overtime_minutes)}` : ''].filter(Boolean).join(' · ') || '-' },
        { label: 'Status', render: (x) => badge(x.status), sort: (x) => x.status },
        { label: '', render: (x) => html`<div class="row" style="gap:6px">${canFix ? html`<button class="btn ghost sm" data-a="fix" data-i="${x.user_id}|${x.date}|${x.shift_id}">${icon('edit')} Correct</button>` : ''}${x.attendance_id ? html`<button class="btn ghost sm" data-a="aud" data-i="${x.attendance_id}" title="History">${icon('log')}</button>` : ''}</div>` }] });
    };
    const correct = async (row, date, uid, shiftId) => formModal({ title: 'Correct attendance', intro: 'The original values, your name and the reason are kept permanently. Nothing is overwritten silently.', submit: 'Save correction',
      fields: [{ name: 'user_id', label: 'Employee', type: 'select', value: uid, options: emps.items.map((e) => ({ value: e.id, label: `${e.full_name} (${e.employee_code})` })) }, { name: 'date', label: 'Date (start of the shift)', type: 'date', value: date, required: true },
        { name: 'shift_id', label: 'Shift', type: 'select', value: shiftId || '', options: [...shifts.slice(1), { value: 0, label: 'Outside any shift' }] },
        { name: 'status', label: 'Day type', type: 'select', value: row && ['ABSENT', 'ON_LEAVE'].includes(row.status) ? row.status : 'PRESENT', options: [{ value: 'PRESENT', label: 'Worked (lateness is calculated automatically)' }, { value: 'ABSENT', label: 'Absent' }, { value: 'ON_LEAVE', label: 'On leave' }] },
        { name: 'check_in', label: 'Check-in (company time)', type: 'time', value: row && row.check_in ? row.check_in.slice(0, 5) : '' }, { name: 'check_out', label: 'Check-out (company time)', type: 'time', value: row && row.check_out ? row.check_out.slice(0, 5) : '' },
        { name: 'reason', label: 'Reason for correction', type: 'textarea', required: true }],
      onSubmit: async (v) => { await CCE.api.post('/api/attendance/correct', { ...v, user_id: +v.user_id, shift_id: +v.shift_id || 0, check_in: v.check_in || null, check_out: v.check_out || null }); toast('Correction saved'); load(); } });
    $('#tbl', ctx.el).addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-a]'); if (!b) return;
      if (b.dataset.a === 'fix') { const [uid, date, sid] = b.dataset.i.split('|'); correct(cur.find((r) => String(r.user_id) === uid && r.date === date && String(r.shift_id) === sid), date, uid, sid); }
      if (b.dataset.a === 'aud') {
        const r = await CCE.api.get(`/api/attendance/${b.dataset.i}/history`), t = (iso) => (iso ? fmtDT(iso, { timeStyle: 'short', dateStyle: 'short' }) : '-');
        modal(html`<h2>Record history</h2>${r.items.length ? r.items.map((c) => html`<div class="notif" style="cursor:default"><div style="flex:1"><div class="row"><b>${c.by}</b><div class="spacer"></div><span class="small muted">${fmtDT(c.at)}</span></div><div style="margin:6px 0">${c.reason}</div>
          <div class="small muted">Before: ${c.original ? `${t(c.original.check_in_at)} → ${t(c.original.check_out_at)} (${c.original.status})` : 'no record'}</div><div class="small">After: ${t(c.new.check_in_at)} → ${t(c.new.check_out_at)} (${c.new.status})</div></div></div>`) : html`<div class="empty">No manual changes. This record came from the attendance station.</div>`}<div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>Close</button></div>`, { wide: true });
      }
    });
    const m = $('#manual', ctx.el); if (m) m.addEventListener('click', () => correct(null, CCE.today(), emps.items[0] && emps.items[0].id, shifts[1] && shifts[1].value));
    const bind = (id, k) => $('#' + id, ctx.el).addEventListener('change', (e) => { f[k] = e.target.value; load(); });
    bind('from', 'from'); bind('to', 'to'); bind('dp', 'department_id'); bind('sh', 'shift_id'); bind('ef', 'user_id'); bind('sf', 'status');
    let tm; $('#q', ctx.el).addEventListener('input', (e) => { f.q = e.target.value; clearTimeout(tm); tm = setTimeout(load, 250); });
    await load();
    ctx.on('notification', () => load().catch(() => {}));
  };

  // ------------------------------------------------------------------ leave + correction requests
  CCE.views['/requests'] = async (ctx) => {
    const canDecide = ctx.can('approve_requests');
    let tab = new URLSearchParams(location.hash.split('?')[1] || '').get('tab') === 'corrections' ? 'corrections' : 'leave', status = 'PENDING';
    mount(ctx.el, html`<div class="top"><div><h1>Requests</h1><div class="muted">Leave and attendance corrections from ${ctx.me.scope_all ? 'all employees' : 'your team'}</div></div></div>
      <div class="card"><div class="tabs" id="tabs"><button data-t="leave" class="${tab === 'leave' ? 'on' : ''}">Leave</button><button data-t="corrections" class="${tab === 'corrections' ? 'on' : ''}">Attendance corrections</button></div>
      <div class="tools">${sel('st', [{ value: 'PENDING', label: 'Pending' }, { value: 'APPROVED', label: 'Approved' }, { value: 'REJECTED', label: 'Rejected' }, { value: 'CANCELLED', label: 'Cancelled' }, { value: '', label: 'All' }], status)}</div><div id="list"></div></div>`);
    const decide = (kind, r, approve) => {
      const fields = [{ name: 'note', label: approve ? 'Note (optional)' : 'Reason for rejecting', type: 'textarea', required: !approve }];
      if (kind === 'correction' && approve) fields.unshift({ name: 'check_in', label: 'Check-in to record (change only if needed)', type: 'time', value: r.requested.check_in || '' }, { name: 'check_out', label: 'Check-out to record', type: 'time', value: r.requested.check_out || '' });
      formModal({ title: `${approve ? 'Approve' : 'Reject'} ${kind === 'leave' ? 'leave request' : 'correction'}`, intro: `${r.employee_name} (${r.employee_code})`, fields, submit: approve ? 'Approve' : 'Reject', danger: !approve,
        onSubmit: async (v) => { const body = { approve, note: v.note }; if (kind === 'correction' && approve) body.override = { check_in: v.check_in || null, check_out: v.check_out || null, status: r.requested.status }; await CCE.api.post(`/api/${kind === 'leave' ? 'leave-requests' : 'correction-requests'}/${r.id}/decide`, body); toast(approve ? 'Approved' : 'Rejected'); load(); CCE.refreshBadge(); } });
    };
    let items = [];
    const load = async () => {
      items = (await CCE.api.get(`/api/${tab === 'leave' ? 'leave-requests' : 'correction-requests'}?` + qs({ status }))).items; if (ctx.dead) return;
      mount($('#list', ctx.el), items.length ? html`${items.map((r) => html`<div class="req"><div class="hd"><b>${r.employee_name}</b><span class="small muted">${r.employee_code} &middot; ${r.department || '-'}</span><div class="spacer"></div>${CCE.reqBadge(r.status)}</div>
        ${tab === 'leave' ? html`<div><b>${r.type}</b> &middot; ${dayName(r.start_date)} → ${dayName(r.end_date)} &middot; ${r.days} ${CCE.t('day(s)')}</div>` : html`<div><b>${dayName(r.work_date)}</b> &middot; ${r.shift_name}</div><div class="small muted">Recorded: ${r.original ? `${r.original.check_in_at ? fmtDT(r.original.check_in_at, { timeStyle: 'short' }) : '-'} → ${r.original.check_out_at ? fmtDT(r.original.check_out_at, { timeStyle: 'short' }) : '-'} (${r.original.status})` : 'no record'}</div><div>Requested: <b>${r.requested.check_in || '-'} → ${r.requested.check_out || '-'}</b> (${CCE.STATUS_LABEL[r.requested.status] || r.requested.status})</div>`}
        <div>${r.reason}</div><div class="small muted">${fmtDT(r.created_at)}${r.decided_by ? ` · ${r.decided_by}: ${r.decision_note || ''}` : ''}</div>
        <div class="row wrap">${(r.has_document || r.has_evidence) ? html`<a class="btn ghost sm" target="_blank" href="/api/${tab === 'leave' ? 'leave-requests/' + r.id + '/document' : 'correction-requests/' + r.id + '/evidence'}">${icon('doc')} View file</a>` : ''}
        ${r.status === 'PENDING' && canDecide ? html`<button class="btn sm" data-a="ok" data-id="${r.id}">${icon('check')} Approve</button><button class="btn danger sm" data-a="no" data-id="${r.id}">${icon('x')} Reject</button>` : ''}</div></div>`)}` : html`<div class="empty">No requests</div>`);
    };
    $('#list', ctx.el).addEventListener('click', (ev) => { const b = ev.target.closest('[data-a]'); if (!b) return; decide(tab === 'leave' ? 'leave' : 'correction', items.find((x) => x.id === +b.dataset.id), b.dataset.a === 'ok'); });
    $('#tabs', ctx.el).addEventListener('click', (e) => { const b = e.target.closest('[data-t]'); if (!b) return; tab = b.dataset.t; $$('#tabs button', ctx.el).forEach((x) => x.classList.toggle('on', x === b)); load(); });
    $('#st', ctx.el).addEventListener('change', (e) => { status = e.target.value; load(); });
    await load();
    ctx.on('notification', () => load().catch(() => {}));
  };

  // ------------------------------------------------------------------ shifts
  const DAYS = [[6, 'Sun'], [0, 'Mon'], [1, 'Tue'], [2, 'Wed'], [3, 'Thu'], [4, 'Fri'], [5, 'Sat']];
  CCE.views['/shifts'] = async (ctx) => {
    const canEdit = ctx.can('manage_shifts');
    const fields = (s = {}) => [{ name: 'name', label: 'Shift name', required: true, value: s.name, max: 60 }, { name: 'start_time', label: 'Start time', type: 'time', required: true, value: s.start_time || '09:00' }, { name: 'end_time', label: 'End time', type: 'time', required: true, value: s.end_time || '17:00', hint: 'If the end time is earlier than the start time, the shift runs overnight into the next day.' },
      { name: 'workdays', label: 'Working days', type: 'checks', value: s.workdays || [6, 0, 1, 2, 3], options: DAYS.map(([v, l]) => ({ value: v, label: l })) },
      { name: 'grace_minutes', label: 'Late grace (minutes)', type: 'number', value: s.grace_minutes ?? 15 }, { name: 'early_departure_minutes', label: 'Early departure threshold (minutes before end)', type: 'number', value: s.early_departure_minutes ?? 15 },
      { name: 'overtime_enabled', label: 'Count overtime', type: 'checkbox', value: s.overtime_enabled ?? true }, { name: 'overtime_after_minutes', label: 'Overtime starts after (minutes past end)', type: 'number', value: s.overtime_after_minutes ?? 30 },
      ...(s.id ? [{ name: 'active', label: 'Shift active', type: 'checkbox', value: s.active }] : [])];
    const draw = async () => {
      const r = await CCE.api.get('/api/shifts'); if (ctx.dead) return;
      mount(ctx.el, html`<div class="top"><div><h1>Shifts</h1><div class="muted">Day, night and overnight shifts with lateness, early-departure and overtime rules</div></div><div class="spacer"></div>${canEdit ? html`<button class="btn" id="add">${icon('plus')} Add shift</button>` : ''}</div>
        <div class="card"><div id="tbl"></div></div>`);
      dataTable($('#tbl', ctx.el), { rows: r.items, pageSize: 20, empty: 'No shifts', columns: [
        { label: 'Shift', render: (s) => html`<b>${s.name}</b>${s.overnight ? html` <span class="badge b-neutral">Overnight</span>` : ''}`, sort: (s) => s.name }, { label: 'Hours', render: (s) => `${s.start_time} - ${s.end_time}` },
        { label: 'Days', render: (s) => DAYS.filter(([v]) => s.workdays.includes(v)).map(([, l]) => CCE.t(l)).join(' ') }, { label: 'Late after', render: (s) => s.grace_minutes + 'm' }, { label: 'Early leave before', render: (s) => s.early_departure_minutes + 'm' },
        { label: 'Overtime', render: (s) => (s.overtime_enabled ? `+${s.overtime_after_minutes}m` : '-') }, { key: 'employees', label: 'Assigned' }, { label: 'Status', render: (s) => (s.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Inactive</span>`) },
        { label: '', render: (s) => (canEdit ? html`<div class="row" style="gap:6px"><button class="btn ghost sm" data-a="edit" data-id="${s.id}">${icon('edit')}</button><button class="btn ghost sm" data-a="del" data-id="${s.id}">${icon('trash')}</button></div>` : '') }] });
      const save = (id) => async (v) => { const body = { ...v, grace_minutes: +v.grace_minutes, early_departure_minutes: +v.early_departure_minutes, overtime_after_minutes: +v.overtime_after_minutes }; if (id) await CCE.api.put('/api/shifts/' + id, body); else await CCE.api.post('/api/shifts', body); toast('Shift saved'); draw(); };
      const a = $('#add', ctx.el); if (a) a.addEventListener('click', () => formModal({ title: 'Add shift', fields: fields(), onSubmit: save() }));
      $('#tbl', ctx.el).addEventListener('click', async (ev) => {
        const b = ev.target.closest('[data-a]'); if (!b) return; const s = r.items.find((x) => x.id === +b.dataset.id);
        if (b.dataset.a === 'edit') formModal({ title: 'Edit shift', fields: fields(s), onSubmit: save(s.id) });
        if (b.dataset.a === 'del' && await confirmBox('Delete shift?', 'A shift that already has attendance history cannot be deleted; deactivate it instead.', 'Delete')) { try { await CCE.api.del('/api/shifts/' + s.id); toast('Shift deleted'); draw(); } catch (e) { toast(e.message, true); } }
      });
    };
    await draw();
  };

  // ------------------------------------------------------------------ reports
  CCE.views['/reports'] = async (ctx) => {
    if (!ctx.can('view_reports')) { location.hash = '#' + (ctx.user.role === 'admin' ? '/admin' : '/dashboard'); return; }
    const TYPES = (await CCE.api.get('/api/reports/types')).items;
    const f = { type: 'daily', date: CCE.today(), from: CCE.today().slice(0, 8) + '01', to: CCE.today(), user_id: '', department_id: '', shift_id: '', status: '' };
    const [depts, shifts, emps] = await Promise.all([deptOpts(), shiftOpts(), CCE.api.get('/api/employees')]);
    mount(ctx.el, html`<div class="top"><div><h1>Reports</h1><div class="muted">Generated from stored records. Export to Excel or PDF, or print.</div></div></div>
      <div class="card"><div class="tabs" id="types">${TYPES.map((t) => html`<button data-t="${t.id}" class="${t.id === f.type ? 'on' : ''}">${t.title.replace(' Report', '')}</button>`)}</div>
      <div class="tools"><input class="in" type="date" id="date" value="${f.date}" aria-label="Date"><input class="in hidden" type="date" id="from" value="${f.from}" aria-label="From"><input class="in hidden" type="date" id="to" value="${f.to}" aria-label="To">${sel('dp', depts)}${sel('sh', shifts)}${sel('ef', [{ value: '', label: 'All employees' }, ...emps.items.map((e) => ({ value: e.id, label: e.full_name }))])}
      <div class="spacer"></div><a class="btn sm" id="xl" download>${icon('download')} Excel</a><a class="btn sm" id="pdf" download>${icon('download')} PDF</a><button class="btn ghost sm" id="prn">${icon('print')} Print</button></div>
      <div id="meta" class="muted small" style="margin-bottom:10px"></div><div id="tbl"></div></div>`);
    const dated = () => ['daily', 'weekly', 'monthly'].includes(f.type);
    const url = (fmt) => `/api/reports/${f.type}?` + qs({ ...f, format: fmt, type: '' });
    const load = async () => {
      $('#date', ctx.el).classList.toggle('hidden', !dated()); $('#from', ctx.el).classList.toggle('hidden', dated()); $('#to', ctx.el).classList.toggle('hidden', dated());
      try {
        const r = await CCE.api.get(url('json')), s = r.summary;
        $('#meta', ctx.el).textContent = `${CCE.t(r.title)}: ${r.meta.from} → ${r.meta.to}  |  ${CCE.t('Present')} ${s.present}, ${CCE.t('Late')} ${s.late}, ${CCE.t('Absent')} ${s.absent}, ${CCE.t('Rate')} ${s.attendance_rate}%`;
        dataTable($('#tbl', ctx.el), { rows: r.rows.map((x) => ({ c: x })), pageSize: 25, empty: 'No data for this selection', columns: r.cols.map((c, i) => ({ label: c, render: (x) => (c === 'Status' && CCE.STATUS_LABEL[x.c[i]] ? badge(x.c[i]) : x.c[i]), sort: (x) => x.c[i] })) });
      } catch (e) { toast(e.message, true); }
      $('#xl', ctx.el).href = url('xlsx'); $('#pdf', ctx.el).href = url('pdf');
    };
    $('#types', ctx.el).addEventListener('click', (e) => { const t = e.target.closest('[data-t]'); if (!t) return; f.type = t.dataset.t; $$('#types button', ctx.el).forEach((x) => x.classList.toggle('on', x === t)); load(); });
    const bind = (id, k) => $('#' + id, ctx.el).addEventListener('change', (e) => { f[k] = e.target.value; load(); });
    bind('date', 'date'); bind('from', 'from'); bind('to', 'to'); bind('dp', 'department_id'); bind('sh', 'shift_id'); bind('ef', 'user_id');
    $('#prn', ctx.el).addEventListener('click', () => window.open(url('html'), '_blank', 'noopener'));
    await load();
  };
})();
