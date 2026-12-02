/* Screens shared by every role: notifications, profile (photo, preferences, security, biometric), enrolment helper. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, $$, icon, tile, mins, badge, fmtDT, toast, tilt, formModal, confirmBox, dataTable } = CCE;
  CCE.views = CCE.views || {};

  // ------------------------------------------------------------------ notification rendering
  const LABELS = { employee_name: 'Employee', employee_code: 'ID', department: 'Department', date: 'Date', attendance_status: 'Status', check_in_time: 'Check-in', check_out_time: 'Check-out',
    worked_minutes: 'Worked', late_minutes: 'Late by', shift: 'Shift', verification: 'Verification', station: 'Station', issue: 'Issue', failed_attempts: 'Failed attempts', window_minutes: 'Window',
    time: 'Time', leave_type: 'Leave type', from: 'From', to: 'To', days: 'Days', work_date: 'Date', requested: 'Requested', status: 'Decision', note: 'Note', decided_by: 'Decided by' };
  const SKIP = new Set(['email', 'request_id']);
  function noteBody(b) {
    const rows = Object.entries(b || {}).filter(([k, v]) => v !== null && v !== '' && !SKIP.has(k));
    return html`<dl class="kv small" style="margin:6px 0 0">${rows.map(([k, v]) => html`<dt>${LABELS[k] || k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())}</dt><dd>${/_minutes$/.test(k) ? (k === 'late_minutes' ? v + ' min' : mins(v)) : String(v)}</dd>`)}</dl>`;
  }
  CCE.noteBody = noteBody;

  CCE.views['/notifications'] = async (ctx) => {
    let only = false, items = [];
    mount(ctx.el, html`<div class="top"><h1>Notifications</h1><div class="spacer"></div><label class="check"><input type="checkbox" id="un"><span>Unread only</span></label><button class="btn ghost sm" id="all">Mark all as read</button></div><div id="list"></div>`);
    const draw = () => {
      const rows = items.filter((n) => !only || !n.read);
      mount($('#list', ctx.el), rows.length ? html`${rows.map((n) => html`<div class="notif k-${n.kind} ${n.read ? '' : 'unread'}" data-id="${n.id}" style="cursor:pointer">
        <div style="flex:1;min-width:0"><div class="row"><h4>${n.title}</h4><div class="spacer"></div><span class="small muted">${fmtDT(n.created_at)}</span></div>${noteBody(n.body)}</div></div>`)}` : html`<div class="card empty">No notifications</div>`);
      $$('.notif', ctx.el).forEach((el) => el.addEventListener('click', async () => {
        const n = items.find((x) => x.id === +el.dataset.id);
        if (!n.read) { n.read = true; el.classList.remove('unread'); CCE.api.post('/api/notifications/read', { ids: [n.id] }).then(() => CCE.refreshBadge()); }
        if (['LEAVE_REQUEST', 'CORRECTION_REQUEST'].includes(n.kind) && ctx.user.role !== 'employee') location.hash = '#/requests';
        else if (['LEAVE_DECIDED'].includes(n.kind)) location.hash = '#/leave'; else if (n.kind === 'CORRECTION_DECIDED') location.hash = '#/corrections';
      }));
    };
    const load = async () => { items = (await CCE.api.get('/api/notifications?since_id=0')).items; draw(); };
    $('#un', ctx.el).addEventListener('change', (e) => { only = e.target.checked; draw(); });
    $('#all', ctx.el).addEventListener('click', async () => { await CCE.api.post('/api/notifications/read', {}); await load(); CCE.refreshBadge(); });
    ctx.on('notification', load);
    await load();
  };

  // ------------------------------------------------------------------ enrolment helper (staff-supervised, or self when the company allows it)
  CCE.enrollFlow = (host, uid, { onDone, onFail, onCancel }) => CCE.runFaceFlow(host, {
    purpose: 'ENROLL',
    endpoints: { challenge: () => CCE.api.post(`/api/employees/${uid}/enroll/challenge`), submit: (b) => CCE.api.post(`/api/employees/${uid}/enroll`, { challenge_id: b.challenge_id, frames: b.frames }) },
    onSuccess: onDone, onFail, onCancel,
  });

  CCE.changePasswordModal = () => formModal({ title: 'Change password', intro: 'At least 10 characters with upper and lower case letters and a digit. Other devices will be signed out.', submit: 'Update password',
    fields: [{ name: 'current_password', label: 'Current password', type: 'password', required: true, autocomplete: 'current-password' }, { name: 'new_password', label: 'New password', type: 'password', required: true, autocomplete: 'new-password' }],
    onSubmit: async (v) => { await CCE.api.post('/api/change-password', v); toast('Password updated'); } });

  // ------------------------------------------------------------------ profile
  CCE.views['/profile'] = async (ctx) => {
    const u = ctx.user, emp = u.role === 'employee', staff = !emp;
    const [prefs, sess, health] = await Promise.all([CCE.api.get('/api/me/prefs'), CCE.api.get('/api/me/sessions'), CCE.api.get('/api/health')]);
    const roleLabel = u.role === 'admin' ? 'Super Admin' : u.role === 'manager' ? 'Manager' : 'Employee';
    const toggle = (k, label, hint) => html`<div class="setrow"><div><b>${label}</b>${hint ? html`<div class="small muted">${hint}</div>` : ''}</div><label class="switch"><input type="checkbox" data-pref="${k}" ${raw(prefs[k] ? 'checked' : '')}><i></i></label></div>`;
    const selfEnroll = emp && ctx.me.settings.allow_self_enrollment && health.face_engine_ready;
    mount(ctx.el, html`<div class="top"><h1>My Profile</h1></div><div class="grid g2">
      <div class="card tilt"><div class="row" style="margin-bottom:14px">${u.has_photo ? html`<img src="/api/users/${u.id}/photo?${Date.now()}" alt="" style="width:64px;height:64px;border-radius:50%;object-fit:cover">` : html`<div class="avatar" style="width:64px;height:64px;font-size:22px">${CCE.initials(u.full_name)}</div>`}
          <div><h2>${u.full_name}</h2><div class="muted">${u.job_title || roleLabel}</div></div></div>
        <dl class="kv"><dt>${emp ? 'Employee ID' : 'Username'}</dt><dd>${emp ? u.employee_code : u.username}</dd><dt>Role</dt><dd>${roleLabel}</dd><dt>Department</dt><dd>${u.department || '-'}</dd>
          ${emp ? html`<dt>Manager</dt><dd>${u.manager_name || '-'}</dd><dt>Shifts</dt><dd>${(u.shifts || []).map((s) => `${s.name} ${s.start}-${s.end}`).join(', ') || '-'}</dd>` : ''}
          <dt>Email</dt><dd>${u.email || '-'}</dd><dt>Phone</dt><dd id="phv">${u.phone || '-'}</dd></dl>
        <div class="row wrap" style="margin-top:14px"><button class="btn ghost sm" id="ph">${icon('edit')} Edit phone</button><button class="btn ghost sm" id="pic">${icon('camera')} Change photo</button><input type="file" id="pf" class="hidden" accept="image/jpeg,image/png,image/webp"></div></div>
      <div class="card tilt"><h3>Notification preferences</h3>${toggle('sound_enabled', 'Sound alerts', 'Play a sound for new notifications')}${toggle('email_enabled', 'Email alerts', 'Send important notifications to your email address')}
        ${staff ? html`${toggle('notify_checkin', 'Check-ins')}${toggle('notify_checkout', 'Check-outs')}${toggle('notify_late', 'Late arrivals')}${toggle('notify_failed', 'Failed scans and station alerts')}${toggle('notify_requests', 'Leave and correction requests')}` : ''}</div>
      ${emp ? html`<div class="card tilt"><h3>Face recognition & privacy</h3>
        <div class="setrow"><div><b>Biometric consent</b></div>${u.consent ? html`<span class="badge b-ok"><i class="dot"></i>Granted</span>` : html`<span class="badge b-neutral">Not given</span>`}</div>
        <div class="setrow"><div><b>Face registered</b><div class="small muted">Registered by your manager or administrator at the company</div></div>${u.face_enrolled ? html`<span class="badge b-ok"><i class="dot"></i>Yes</span>` : html`<span class="badge b-warn"><i class="dot"></i>Not yet</span>`}</div>
        <div class="row wrap" style="margin-top:14px">${!u.consent ? html`<button class="btn sm" id="cons">Give consent</button>` : ''}${selfEnroll && u.consent ? html`<button class="btn sm" id="enr">${u.face_enrolled ? 'Re-register my face' : 'Register my face'}</button>` : ''}
          ${u.consent ? html`<button class="btn danger sm" id="wd">Withdraw consent & delete my face data</button>` : ''}</div></div>` : ''}
      <div class="card tilt"><h3>Security</h3><button class="btn ghost sm" id="pw">${icon('key')} Change password</button>
        <div class="sect">Signed-in devices</div>${sess.items.map((s) => html`<div class="setrow"><div><b>${s.current ? 'This device' : s.portal}</b><div class="small muted">${(s.user_agent || '').slice(0, 60)} &middot; ${s.ip || ''}<br>${fmtDT(s.last_seen_at)}${s.remember ? ' &middot; remembered' : ''}</div></div></div>`)}
        ${sess.items.length > 1 ? html`<button class="btn danger sm" id="so" style="margin-top:10px">Sign out other devices</button>` : ''}</div></div>
      <div id="flowhost"></div>`);
    tilt(ctx.el);
    $$('[data-pref]', ctx.el).forEach((i) => i.addEventListener('change', async () => { try { await CCE.api.put('/api/me/prefs', { [i.dataset.pref]: i.checked }); CCE.prefs = await CCE.api.get('/api/me/prefs'); } catch (e) { toast(e.message, true); i.checked = !i.checked; } }));
    $('#ph', ctx.el).addEventListener('click', () => formModal({ title: 'Phone number', fields: [{ name: 'phone', label: 'Phone number', type: 'tel', value: u.phone || '', max: 30 }], onSubmit: async (v) => { await CCE.api.put('/api/me/profile', v); await ctx.refreshUser(); CCE.views['/profile'](ctx); } }));
    $('#pic', ctx.el).addEventListener('click', () => $('#pf', ctx.el).click());
    $('#pf', ctx.el).addEventListener('change', async (e) => { try { await CCE.api.put('/api/me/photo', { photo: await CCE.resizePhoto(e.target.files[0]) }); await ctx.refreshUser(); toast('Photo updated'); CCE.views['/profile'](ctx); } catch (ex) { toast(ex.message, true); } });
    $('#pw', ctx.el).addEventListener('click', () => CCE.changePasswordModal());
    const so = $('#so', ctx.el); if (so) so.addEventListener('click', async () => { await CCE.api.post('/api/me/sessions/revoke-others'); toast('Other devices signed out'); CCE.views['/profile'](ctx); });
    const cons = $('#cons', ctx.el); if (cons) cons.addEventListener('click', () => { const m = CCE.modal(html`<h2>Biometric consent</h2><div class="consent">${CCE.CONSENT_POINTS()}</div><label class="check" style="margin:14px 0"><input type="checkbox" id="ok"><span>I consent to C.C.E processing my facial biometric data for attendance.</span></label><div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>Cancel</button><button class="btn" id="go" disabled>Agree</button></div>`);
      $('#ok', m.box).addEventListener('change', (e) => ($('#go', m.box).disabled = !e.target.checked));
      $('#go', m.box).addEventListener('click', async () => { try { await CCE.api.post('/api/me/consent', { agree: true }); m.close(); await ctx.refreshUser(); CCE.views['/profile'](ctx); } catch (e) { toast(e.message, true); } }); });
    const wd = $('#wd', ctx.el);
    if (wd) wd.addEventListener('click', async () => { if (await confirmBox('Withdraw consent?', 'Your face data will be deleted immediately. You will not be recognised at the attendance station until you consent and register again.', 'Withdraw & delete')) { await CCE.api.post('/api/me/consent', { withdraw: true }); await ctx.refreshUser(); toast('Consent withdrawn and face data deleted'); CCE.views['/profile'](ctx); } });
    const enr = $('#enr', ctx.el);
    if (enr) enr.addEventListener('click', () => {
      const host = $('#flowhost', ctx.el); host.scrollIntoView({ behavior: 'smooth' });
      const flow = CCE.enrollFlow(host, u.id, { onDone: async () => { await ctx.refreshUser(); toast('Face registered'); CCE.views['/profile'](ctx); }, onFail: (f) => { toast(f.message, true); CCE.views['/profile'](ctx); }, onCancel: () => CCE.views['/profile'](ctx) });
      ctx.cleanups.push(() => flow.stop());
    });
  };
})();
