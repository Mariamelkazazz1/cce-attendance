/* Super Admin portal: overview, managers & roles, organisation, stations & networks, recognition monitoring, settings, logs. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, $$, icon, tile, mins, badge, fmtDT, toast, dataTable, tilt, formModal, confirmBox, modal, COL } = CCE;
  CCE.views = CCE.views || {};
  const stat = (ico, v, l, c) => html`<div class="card stat tilt">${tile(ico, c)}<div><div class="v">${v}</div><div class="l">${l}</div></div></div>`;
  const yes = (b) => (b ? html`<span class="badge b-ok"><i class="dot"></i>Yes</span>` : html`<span class="badge b-warn"><i class="dot"></i>No</span>`);
  const tabs = (host, list, cur, on) => { mount(host, html`<div class="tabs">${list.map(([k, l]) => html`<button data-t="${k}" class="${k === cur ? 'on' : ''}">${l}</button>`)}</div>`); host.addEventListener('click', (e) => { const b = e.target.closest('[data-t]'); if (b) on(b.dataset.t); }); };
  const PERM_LABEL = { manage_employees: 'Manage employees', enroll_faces: 'Register faces', manage_shifts: 'Manage shifts', approve_requests: 'Approve leave and corrections', view_reports: 'View reports' };

  // ------------------------------------------------------------------ overview
  CCE.views['/admin'] = async (ctx) => {
    const o = await CCE.api.get('/api/admin/overview');
    const check = (ok, label, hint) => html`<div class="setrow"><div><b>${label}</b>${!ok && hint ? html`<div class="small muted">${hint}</div>` : ''}</div>${yes(ok)}</div>`;
    mount(ctx.el, html`<div class="top"><div><h1>System Overview</h1><div class="muted">Real status read from the server and database</div></div></div>
      <div class="grid g4 keep2">${stat('users', o.employees, 'Active employees')}${stat('user', o.managers, 'Active managers', 'amber')}${stat('face', `${o.enrolled}/${o.employees}`, 'Faces registered')}${stat('monitor', `${o.devices_online}/${o.devices}`, 'Stations online (5 min)', 'blue')}
        ${stat('alert', o.failed_scans_24h, 'Failed scans (24 h)', 'red')}${stat('shield', o.security_events_24h, 'Security events (24 h)', 'amber')}${stat('building', o.departments, 'Departments', 'silver')}${stat('shift', o.shifts, 'Active shifts', 'silver')}</div>
      <div class="grid g2" style="margin-top:16px"><div class="card"><h3>Readiness checklist</h3>
        ${check(o.engine_ready, 'Face recognition engine', o.engine_message || 'Install the face models, then restart (see the AI integration guide).')}
        ${check(o.anti_spoof_model, 'Passive anti-spoof model', 'Optional but recommended. Without it, only the head-turn challenge protects against photos and screens.')}
        ${check(o.devices > 0, 'At least one attendance station is registered', 'Register the headquarters computer under Stations & Networks.')}
        ${check(o.devices_online > 0, 'A station reported in during the last 5 minutes', 'Open /station on the headquarters computer.')}
        ${check(o.network_rule, 'Company network restriction is enforced', 'Add the headquarters network and turn the rule on under Stations & Networks.')}
        ${check(o.smtp_configured, 'Email (SMTP) is configured', 'Password-recovery emails and email alerts cannot be sent until CCE_SMTP_HOST is set.')}
        ${check(o.https, 'HTTPS is enforced (cookies marked secure)', 'Camera access outside localhost requires HTTPS. Set CCE_HTTPS=1 behind your TLS proxy.')}
        ${check(!!o.last_backup, 'A backup exists', 'Create one under System Settings > Backups.')}</div>
        <div class="card"><h3>Quick actions</h3><div class="row wrap"><a class="btn" href="#/admin/managers">${icon('user')} Managers & roles</a><a class="btn ghost" href="#/admin/stations">${icon('monitor')} Stations</a><a class="btn ghost" href="#/admin/recognition">${icon('face')} Recognition</a><a class="btn ghost" href="#/admin/logs">${icon('log')} Logs</a><a class="btn ghost" href="#/admin/settings">${icon('gear')} Settings</a></div>
          <dl class="kv" style="margin-top:16px"><dt>Database schema version</dt><dd>${o.schema_version}</dd><dt>Last backup</dt><dd>${o.last_backup ? fmtDT(o.last_backup.created_at) : '-'}</dd></dl></div></div>`);
    tilt(ctx.el);
  };

  // ------------------------------------------------------------------ managers & permissions
  CCE.views['/admin/managers'] = async (ctx) => {
    const [r, depts] = await Promise.all([CCE.api.get('/api/managers'), CCE.api.get('/api/departments')]);
    const fields = (m = {}, creating) => [{ name: 'full_name', label: 'Full name', required: true, value: m.full_name, max: 100 },
      ...(creating ? [{ name: 'employee_code', label: 'Manager ID / username', required: true, pattern: '[A-Za-z0-9._\\-]{2,32}' }, { name: 'password', label: 'Temporary password', type: 'password', required: true, autocomplete: 'new-password', hint: 'At least 10 characters, upper and lower case and a digit.' }] : []),
      { name: 'email', label: 'Email', type: 'email', value: m.email }, { name: 'phone', label: 'Phone', type: 'tel', value: m.phone },
      { name: 'permissions', label: 'Permissions', type: 'checks', value: m.permissions || [], options: Object.entries(PERM_LABEL).map(([v, l]) => ({ value: v, label: l })) },
      { name: 'scope_all', label: 'May see every employee (otherwise only assigned employees and the departments below)', type: 'checkbox', value: !!m.scope_all },
      { name: 'department_ids', label: 'Departments this manager is responsible for', type: 'checks', value: m.department_ids || [], options: depts.items.map((d) => ({ value: d.id, label: d.name })) },
      ...(creating ? [] : [{ name: 'active', label: 'Account active', type: 'checkbox', value: m.active }])];
    // permissions are strings: formModal's 'checks' reader maps to numbers, so read them back manually
    const send = (v, f) => { const body = { ...v }; body.permissions = $$('[name=permissions]:checked', f.box).map((x) => x.value); return body; };
    mount(ctx.el, html`<div class="top"><div><h1>Managers & Roles</h1><div class="muted">Each manager sees only the employees and actions you grant</div></div><div class="spacer"></div><button class="btn" id="add">${icon('plus')} Add manager</button></div><div class="card"><div id="tbl"></div></div>`);
    dataTable($('#tbl', ctx.el), { rows: r.items, pageSize: 15, empty: 'No managers yet', columns: [
      { label: 'Manager', render: (m) => html`<b>${m.full_name}</b><div class="small muted">${m.username} &middot; ${m.email || '-'}</div>`, sort: (m) => m.full_name },
      { label: 'Scope', render: (m) => (m.scope_all ? html`<span class="badge b-warn">All employees</span>` : html`${m.employees} ${CCE.t('assigned')}${m.department_ids.length ? ' + ' + m.department_ids.length + ' ' + CCE.t('dept.') : ''}`) },
      { label: 'Permissions', render: (m) => (m.permissions.length ? m.permissions.map((p) => CCE.t(PERM_LABEL[p])).join(', ') : '-') }, { label: 'Status', render: (m) => (m.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Disabled</span>`) },
      { label: '', render: (m) => html`<div class="row" style="gap:6px"><button class="btn ghost sm" data-a="edit" data-id="${m.id}">${icon('edit')}</button><button class="btn ghost sm" data-a="link" data-id="${m.id}" title="Password reset link">${icon('key')}</button></div>` }] });
    const mk = (title, m, creating) => { const f = formModal({ title, fields: fields(m, creating), submit: 'Save', onSubmit: async (v) => { const body = send(v, f); if (creating) await CCE.api.post('/api/managers', body); else await CCE.api.put('/api/managers/' + m.id, body); toast('Saved'); CCE.views['/admin/managers'](ctx); } }); return f; };
    $('#add', ctx.el).addEventListener('click', () => mk('Add manager', {}, true));
    $('#tbl', ctx.el).addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-a]'); if (!b) return; const m = r.items.find((x) => x.id === +b.dataset.id);
      if (b.dataset.a === 'edit') mk('Edit manager', m, false);
      if (b.dataset.a === 'link') { try { const x = await CCE.api.post(`/api/users/${m.id}/reset-link`); modal(html`<h2>Password reset link</h2><p class="muted">One-time link for ${m.full_name}, valid for ${x.expires_in_minutes} minutes.</p><div class="code">${x.link}</div><div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" data-close>Close</button></div>`); } catch (e) { toast(e.message, true); } }
    });
  };

  // ------------------------------------------------------------------ organisation: departments, job titles, leave types
  CCE.views['/admin/org'] = async (ctx) => {
    let tab = 'departments';
    mount(ctx.el, html`<div class="top"><div><h1>Organization</h1><div class="muted">Departments, job titles and leave types</div></div></div><div class="card"><div id="tb"></div><div id="body"></div></div>`);
    const draw = async () => {
      tabs($('#tb', ctx.el), [['departments', 'Departments'], ['titles', 'Job titles'], ['leave', 'Leave types']], tab, (t) => { tab = t; draw(); });
      const body = $('#body', ctx.el);
      if (tab === 'departments') {
        const [d, sh] = await Promise.all([CCE.api.get('/api/departments'), CCE.api.get('/api/shifts')]);
        mount(body, html`<div class="tools"><button class="btn sm" id="add">${icon('plus')} Add department</button></div><div id="t"></div>`);
        dataTable($('#t', body), { rows: d.items, pageSize: 20, columns: [{ key: 'name', label: 'Department' }, { key: 'employees', label: 'Employees' }, { label: 'Default shifts', render: (x) => sh.items.filter((s) => x.shift_ids.includes(s.id)).map((s) => s.name).join(', ') || '-' },
          { label: '', render: (x) => html`<div class="row" style="gap:6px"><button class="btn ghost sm" data-a="edit" data-id="${x.id}">${icon('edit')}</button><button class="btn ghost sm" data-a="del" data-id="${x.id}">${icon('trash')}</button></div>` }] });
        $('#add', body).addEventListener('click', () => formModal({ title: 'Add department', fields: [{ name: 'name', label: 'Name', required: true, max: 80 }], onSubmit: async (v) => { await CCE.api.post('/api/departments', v); draw(); } }));
        $('#t', body).addEventListener('click', async (ev) => { const b = ev.target.closest('[data-a]'); if (!b) return; const x = d.items.find((q) => q.id === +b.dataset.id);
          if (b.dataset.a === 'edit') { const f = formModal({ title: 'Edit department', fields: [{ name: 'name', label: 'Name', required: true, value: x.name }, { name: 'shift_ids', label: 'Default shifts for employees without their own', type: 'checks', value: x.shift_ids, options: sh.items.filter((s) => s.active).map((s) => ({ value: s.id, label: `${s.name} ${s.start_time}-${s.end_time}` })) }], onSubmit: async (v) => { await CCE.api.put('/api/departments/' + x.id, v); draw(); } }); }
          if (b.dataset.a === 'del' && await confirmBox('Delete department?', 'Only empty departments can be deleted.', 'Delete')) { try { await CCE.api.del('/api/departments/' + x.id); draw(); } catch (e) { toast(e.message, true); } } });
      } else if (tab === 'titles') {
        const t = await CCE.api.get('/api/job-titles');
        mount(body, html`<div class="tools"><button class="btn sm" id="add">${icon('plus')} Add job title</button></div><div id="t"></div>`);
        dataTable($('#t', body), { rows: t.items, pageSize: 20, columns: [{ key: 'name', label: 'Job title' }, { label: 'Status', render: (x) => (x.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Hidden</span>`) }, { label: '', render: (x) => html`<button class="btn ghost sm" data-id="${x.id}">${x.active ? 'Hide' : 'Show'}</button>` }] });
        $('#add', body).addEventListener('click', () => formModal({ title: 'Add job title', fields: [{ name: 'name', label: 'Title', required: true, max: 80 }], onSubmit: async (v) => { await CCE.api.post('/api/job-titles', v); draw(); } }));
        $('#t', body).addEventListener('click', async (ev) => { const b = ev.target.closest('[data-id]'); if (!b) return; const x = t.items.find((q) => q.id === +b.dataset.id); await CCE.api.put('/api/job-titles/' + x.id, { active: !x.active }); draw(); });
      } else {
        const t = await CCE.api.get('/api/leave-types');
        const fields = (x = {}) => [{ name: 'name', label: 'Name', required: true, value: x.name, max: 60 }, { name: 'annual_days', label: 'Days per year (empty = unlimited)', type: 'number', value: x.annual_days ?? '' }, { name: 'paid', label: 'Paid leave', type: 'checkbox', value: x.paid ?? true }, ...(x.id ? [{ name: 'active', label: 'Available to employees', type: 'checkbox', value: x.active }] : [])];
        mount(body, html`<div class="tools"><button class="btn sm" id="add">${icon('plus')} Add leave type</button></div><div id="t"></div>`);
        dataTable($('#t', body), { rows: t.items, pageSize: 20, columns: [{ key: 'name', label: 'Leave type' }, { label: 'Days / year', render: (x) => (x.annual_days === null ? '∞' : x.annual_days) }, { label: 'Paid', render: (x) => yes(x.paid) }, { label: 'Status', render: (x) => (x.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Hidden</span>`) }, { label: '', render: (x) => html`<button class="btn ghost sm" data-id="${x.id}">${icon('edit')}</button>` }] });
        const body_ = (v) => ({ ...v, annual_days: v.annual_days === null ? null : Number(v.annual_days) });
        $('#add', body).addEventListener('click', () => formModal({ title: 'Add leave type', fields: fields(), onSubmit: async (v) => { await CCE.api.post('/api/leave-types', body_(v)); draw(); } }));
        $('#t', body).addEventListener('click', (ev) => { const b = ev.target.closest('[data-id]'); if (!b) return; const x = t.items.find((q) => q.id === +b.dataset.id); formModal({ title: 'Edit leave type', fields: fields(x), onSubmit: async (v) => { await CCE.api.put('/api/leave-types/' + x.id, body_(v)); draw(); } }); });
      }
    };
    await draw();
  };

  // ------------------------------------------------------------------ stations & company networks
  CCE.views['/admin/stations'] = async (ctx) => {
    const redo = () => CCE.views['/admin/stations'](ctx);
    const [dv, nw] = await Promise.all([CCE.api.get('/api/admin/devices'), CCE.api.get('/api/admin/networks')]);
    const showCode = (title, x) => modal(html`<h2>${title}</h2><p class="muted">Enter this activation code once on the headquarters computer at <span class="mono">${location.origin}/station</span>. <b>It is shown only now</b> and cannot be recovered; rotate it if lost.</p><div class="code">${x.activation_code}</div><div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn" data-close>I have copied it</button></div>`, { sticky: true });
    mount(ctx.el, html`<div class="top"><div><h1>Stations & Networks</h1><div class="muted">Attendance is accepted only from authorised company computers</div></div><div class="spacer"></div><button class="btn" id="add">${icon('plus')} Register station</button></div>
      <div class="card"><h3>Authorised attendance stations</h3><div id="dv"></div></div>
      <div class="card" style="margin-top:16px"><h3>Company networks</h3>
        <div class="notice">${nw.rule_enabled ? 'Rule ON: station requests are accepted only from the networks below.' : 'Rule OFF: stations are accepted from any network. Add the headquarters network and turn the rule on.'} Your current address: <b class="mono">${nw.your_ip}</b></div>
        <div class="tools"><button class="btn sm" id="addn">${icon('plus')} Add network</button><label class="check"><input type="checkbox" id="rule" ${raw(nw.rule_enabled ? 'checked' : '')}><span>Require company network for attendance stations</span></label></div><div id="nw"></div></div>`);
    dataTable($('#dv', ctx.el), { rows: dv.items, pageSize: 10, empty: 'No stations yet. Register the headquarters computer.', columns: [
      { label: 'Station', render: (d) => html`<b>${d.name}</b><div class="small muted">${d.device_code}${d.location ? ' · ' + d.location : ''}</div>` },
      { label: 'Status', render: (d) => (d.revoked_at ? html`<span class="badge b-bad">Revoked</span>` : d.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Disabled</span>`) },
      { label: 'Last seen', render: (d) => (d.last_seen_at ? html`${fmtDT(d.last_seen_at)}<div class="small muted">${d.last_ip || ''}</div>` : '-') },
      { label: 'Camera', render: (d) => (d.cameras.length ? html`<span class="${d.camera_ok ? 'dot-ok' : 'dot-bad'}"></span>${d.camera_ok ? CCE.t('OK') : CCE.t('Problem')} <span class="small muted">(${d.cameras.length})</span>` : '-') },
      { label: '', render: (d) => (d.revoked_at ? '' : html`<div class="row wrap" style="gap:6px"><button class="btn ghost sm" data-a="edit" data-id="${d.id}">${icon('edit')}</button><button class="btn ghost sm" data-a="act" data-id="${d.id}" title="Recent activity">${icon('log')}</button><button class="btn ghost sm" data-a="rot" data-id="${d.id}" title="New activation code">${icon('key')}</button><button class="btn danger sm" data-a="rev" data-id="${d.id}">Revoke</button></div>`) }] });
    $('#add', ctx.el).addEventListener('click', () => formModal({ title: 'Register attendance station', intro: 'One entry per physical computer at headquarters.', fields: [{ name: 'name', label: 'Station name', required: true, placeholder: 'Reception desk', max: 80 }, { name: 'location', label: 'Location', max: 120 }], submit: 'Register', onSubmit: async (v) => { const x = await CCE.api.post('/api/admin/devices', v); redo(); showCode('Activation code', x); } }));
    $('#dv', ctx.el).addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-a]'); if (!b) return; const d = dv.items.find((x) => x.id === +b.dataset.id);
      try {
        if (b.dataset.a === 'edit') formModal({ title: 'Station settings', intro: 'Camera choices are the cameras this station reported. Leave on automatic to use the default camera.', fields: [{ name: 'name', label: 'Name', required: true, value: d.name }, { name: 'location', label: 'Location', value: d.location },
          { name: 'camera_id', label: 'Camera', type: 'select', value: d.camera.device_id || '', options: [{ value: '', label: 'Automatic (default camera)' }, ...d.cameras.map((c) => ({ value: c.id, label: c.label || c.id.slice(0, 12) }))] },
          { name: 'width', label: 'Capture width (px)', type: 'number', value: d.camera.width || 1280 }, { name: 'height', label: 'Capture height (px)', type: 'number', value: d.camera.height || 720 }, { name: 'active', label: 'Station enabled', type: 'checkbox', value: d.active }],
          onSubmit: async (v) => { await CCE.api.put('/api/admin/devices/' + d.id, { name: v.name, location: v.location, active: v.active, camera: { device_id: v.camera_id, width: v.width, height: v.height } }); toast('Saved'); redo(); } });
        if (b.dataset.a === 'rot' && await confirmBox('Issue a new activation code?', 'The station will stop working until the new code is entered on it.', 'Issue new code')) { showCode('New activation code', await CCE.api.post(`/api/admin/devices/${d.id}/rotate`)); }
        if (b.dataset.a === 'rev' && await confirmBox('Revoke this station?', `${d.name} will be rejected immediately and cannot be reactivated. Register a new station to replace it.`, 'Revoke')) { await CCE.api.post(`/api/admin/devices/${d.id}/revoke`); toast('Station revoked'); redo(); }
        if (b.dataset.a === 'act') { const a = await CCE.api.get(`/api/admin/devices/${d.id}/activity`); modal(html`<h2>${d.name}: recent scans</h2><div id="t"></div><div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>Close</button></div>`, { wide: true }); dataTable($('#t', $('#modal-root')), { rows: a.items, pageSize: 10, empty: 'No scans yet', columns: [{ label: 'Time', render: (x) => fmtDT(x.at) }, { label: 'Result', render: (x) => (x.outcome === 'SUCCESS' ? html`<span class="badge b-ok">${x.reason === 'CHECK_OUT' ? 'Check-out' : 'Check-in'}</span>` : html`<span class="badge b-bad">${x.outcome.replace(/_/g, ' ').toLowerCase()}</span>`) }, { label: 'Employee', render: (x) => x.employee || '-' }, { label: 'Score', render: (x) => (x.score == null ? '-' : x.score.toFixed(2)) }, { label: 'Time (ms)', render: (x) => x.duration_ms ?? '-' }] }); }
      } catch (e) { toast(e.message, true); }
    });
    dataTable($('#nw', ctx.el), { rows: nw.items, pageSize: 10, empty: 'No networks configured', columns: [{ key: 'name', label: 'Name' }, { label: 'Network (CIDR)', render: (n) => html`<span class="mono">${n.cidr}</span>` }, { label: 'Status', render: (n) => (n.active ? html`<span class="badge b-ok">Active</span>` : html`<span class="badge b-neutral">Off</span>`) },
      { label: '', render: (n) => html`<div class="row" style="gap:6px"><button class="btn ghost sm" data-a="tog" data-id="${n.id}">${n.active ? 'Disable' : 'Enable'}</button><button class="btn ghost sm" data-a="del" data-id="${n.id}">${icon('trash')}</button></div>` }] });
    $('#addn', ctx.el).addEventListener('click', () => formModal({ title: 'Add company network', intro: 'Use the public address range stations reach this server from, e.g. 192.168.1.0/24 for a LAN, or a single address.', fields: [{ name: 'name', label: 'Name', required: true, placeholder: 'Headquarters LAN' }, { name: 'cidr', label: 'Network (CIDR)', required: true, value: nw.your_ip ? nw.your_ip + '/32' : '' }], onSubmit: async (v) => { await CCE.api.post('/api/admin/networks', v); redo(); } }));
    $('#nw', ctx.el).addEventListener('click', async (ev) => { const b = ev.target.closest('[data-a]'); if (!b) return; const n = nw.items.find((x) => x.id === +b.dataset.id); try { if (b.dataset.a === 'tog') await CCE.api.put('/api/admin/networks/' + n.id, { active: !n.active }); else if (await confirmBox('Remove network?', 'Stations on this network will be rejected if the rule is on.', 'Remove')) await CCE.api.del('/api/admin/networks/' + n.id); redo(); } catch (e) { toast(e.message, true); } });
    $('#rule', ctx.el).addEventListener('change', async (e) => { try { await CCE.api.put('/api/admin/settings', { require_company_network: e.target.checked }); toast('Saved'); redo(); } catch (x) { toast(x.message, true); e.target.checked = !e.target.checked; } });
  };

  // ------------------------------------------------------------------ recognition performance
  CCE.views['/admin/recognition'] = async (ctx) => {
    let days = 30;
    const draw = async () => {
      const s = await CCE.api.get('/api/admin/recognition?days=' + days); if (ctx.dead) return;
      const e = s.engine;
      mount(ctx.el, html`<div class="top"><div><h1>Recognition Performance</h1><div class="muted">Measured from real scans at the attendance stations</div></div><div class="spacer"></div><select class="in" id="days" style="width:auto">${[7, 30, 90].map((d) => html`<option value="${d}" ${raw(d === days ? 'selected' : '')}>${d} days</option>`)}</select></div>
        <div class="grid g4 keep2">${stat('face', s.total, 'Scan attempts')}${stat('check', s.success_rate + '%', 'Success rate')}${stat('pct', s.avg_score == null ? '-' : s.avg_score.toFixed(2), 'Average match score', 'silver')}${stat('clock', s.avg_duration_ms == null ? '-' : (s.avg_duration_ms / 1000).toFixed(1) + 's', 'Average scan time', 'blue')}</div>
        <div class="grid g2" style="margin-top:16px"><div class="card"><h3>Scans per day</h3><div id="c1"></div></div><div class="card"><h3>Outcomes</h3><div id="c2"></div></div></div>
        <div class="grid g2" style="margin-top:16px"><div class="card"><h3>By station</h3><div id="c3"></div></div>
        <div class="card"><h3>Engine</h3><dl class="kv"><dt>Engine</dt><dd>${e.id}</dd><dt>Ready</dt><dd>${yes(e.ready)}</dd>${e.message ? html`<dt>Message</dt><dd class="small">${e.message}</dd>` : ''}<dt>Anti-spoof model</dt><dd>${yes(e.anti_spoof_model)}</dd><dt>Faces registered</dt><dd>${e.enrolled_employees} / ${e.active_employees}</dd>
          <dt>Match threshold</dt><dd>${e.thresholds.match_threshold}</dd><dt>Required margin over 2nd best</dt><dd>${e.thresholds.match_margin}</dd><dt>Lowest successful score</dt><dd>${s.min_score ?? '-'}</dd></dl>
          <p class="small muted">Thresholds are changed under System Settings > Face recognition. A very low "lowest successful score" or frequent "not recognized" results means lighting, camera position or registration quality should be reviewed.</p></div></div>`);
      CCE.barChart($('#c1', ctx.el), { labels: s.by_day.map((x) => x.date.slice(5)), stacked: true, series: [{ name: 'Successful', color: COL.green, values: s.by_day.map((x) => x.success) }, { name: 'Failed', color: COL.red, values: s.by_day.map((x) => x.failed) }] });
      CCE.donut($('#c2', ctx.el), { center: String(s.total), segments: Object.entries(s.by_outcome).map(([k, v], i) => ({ name: CCE.t(k.replace(/_/g, ' ').toLowerCase()), value: v, color: k === 'SUCCESS' ? COL.green : [COL.red, COL.amber, COL.blue, COL.silver][i % 4] })) });
      CCE.barChart($('#c3', ctx.el), { labels: s.by_device.map((x) => x.device), series: [{ name: 'Successful', color: COL.green, values: s.by_device.map((x) => x.success) }, { name: 'Failed', color: COL.red, values: s.by_device.map((x) => x.failed) }] });
      $('#days', ctx.el).addEventListener('change', (ev) => { days = +ev.target.value; draw(); });
      tilt(ctx.el);
    };
    await draw();
  };

  // ------------------------------------------------------------------ system settings (+ backups, retention)
  const GROUPS = {
    company: ['Company', [['company_name', 'Company name'], ['company_address', 'Address'], ['company_phone', 'Phone'], ['company_email', 'Email'], ['public_url', 'Public URL', 'Used in password-reset links, e.g. https://attendance.example.com'], ['timezone', 'Time zone', 'IANA name, e.g. Africa/Cairo. All attendance times use it.']]],
    rules: ['Attendance rules', [['early_checkin_window_minutes', 'Early check-in window (minutes)', 'How long before a shift starts a scan counts as its check-in', 'n'], ['min_checkout_gap_minutes', 'Minimum minutes between check-in and check-out', 'Blocks accidental double scans', 'n'], ['auto_break_minutes', 'Automatic break deduction (minutes)', 'Deducted from days over 6 hours. 0 = off', 'n'],
      ['missing_checkout_after_hours', 'Missing check-out after (hours past shift end)', '', 'n'], ['max_open_hours', 'Maximum open record without a shift (hours)', '', 'n'], ['allow_outside_shift', 'Record scans outside every assigned shift', 'When off, such scans are rejected', 'b'], ['session_idle_minutes', 'Sign out idle users after (minutes)', '', 'n']]],
    face: ['Face recognition', [['match_threshold', 'Match threshold (cosine)', 'Higher = stricter. Default 0.40', 'n'], ['match_margin', 'Required margin over the second-best employee', 'Protects against look-alikes. Default 0.05', 'n'], ['consistency_threshold', 'Same-person consistency threshold', '', 'n'], ['pad_threshold', 'Anti-spoof threshold', 'Used only when the anti-spoof model is installed', 'n'],
      ['yaw_turn_threshold', 'Head-turn angle required', '', 'n'], ['min_sharpness', 'Minimum image sharpness', '', 'n'], ['challenge_ttl_seconds', 'Liveness challenge lifetime (seconds)', '', 'n'], ['failed_alert_after', 'Alert administrators after N failed scans in 10 minutes', '', 'n'], ['allow_self_enrollment', 'Let employees register their own face from their portal', 'Off = faces are registered only by authorised staff', 'b']]],
    privacy: ['Privacy & retention', [['retention_inactive_template_days', 'Delete face data of deactivated employees after (days)', '', 'n'], ['retention_recognition_days', 'Keep recognition events for (days)', '', 'n'], ['retention_security_days', 'Keep security events for (days)', 'Audit logs are never deleted', 'n']]],
  };
  CCE.views['/admin/settings'] = async (ctx) => {
    let tab = 'company';
    mount(ctx.el, html`<div class="top"><div><h1>System Settings</h1><div class="muted">Every change is recorded in the audit log</div></div></div><div class="card"><div id="tb"></div><div id="body"></div></div>`);
    const draw = async () => {
      tabs($('#tb', ctx.el), [...Object.entries(GROUPS).map(([k, v]) => [k, v[0]]), ['backups', 'Backups']], tab, (t) => { tab = t; draw(); });
      const body = $('#body', ctx.el);
      if (tab === 'backups') {
        const b = await CCE.api.get('/api/admin/backups');
        mount(body, html`<div class="tools"><button class="btn sm" id="mk">${icon('plus')} Create backup now</button><span class="muted small">Automatic daily backup: ${b.auto ? 'on' : 'off'}, keeping the latest ${b.keep}. Backups contain encrypted face templates; store them securely, and keep the encryption key separately.</span></div><div id="t"></div>`);
        dataTable($('#t', body), { rows: b.items, pageSize: 10, empty: 'No backups yet', columns: [{ key: 'name', label: 'File' }, { label: 'Created', render: (x) => fmtDT(x.created_at) }, { label: 'Size', render: (x) => (x.size / 1024).toFixed(0) + ' KB' }, { label: '', render: (x) => html`<a class="btn ghost sm" href="/api/admin/backups/${x.name}">${icon('download')}</a> <button class="btn ghost sm" data-n="${x.name}">${icon('trash')}</button>` }] });
        $('#mk', body).addEventListener('click', async () => { await CCE.api.post('/api/admin/backups'); toast('Backup created'); draw(); });
        $('#t', body).addEventListener('click', async (ev) => { const x = ev.target.closest('[data-n]'); if (x && await confirmBox('Delete backup?', x.dataset.n, 'Delete')) { await CCE.api.del('/api/admin/backups/' + x.dataset.n); draw(); } });
        return;
      }
      const cur = (await CCE.api.get('/api/admin/settings')).settings, [, items] = GROUPS[tab];
      mount(body, html`<form id="sf" novalidate style="max-width:640px"><div class="err hidden" role="alert"></div>${items.map(([k, l, h, t]) => (t === 'b' ? html`<label class="check field"><input type="checkbox" name="${k}" ${raw(cur[k] === '1' ? 'checked' : '')}><span>${l}${h ? html`<div class="small muted">${h}</div>` : ''}</span></label>`
        : html`<div class="field"><label for="s_${k}">${l}</label><input class="in" id="s_${k}" name="${k}" value="${cur[k]}" ${raw(t === 'n' ? 'inputmode="decimal"' : '')}>${h ? html`<div class="small muted">${h}</div>` : ''}</div>`))}
        <div class="row"><button class="btn" type="submit">Save</button>${tab === 'privacy' ? html`<button class="btn ghost" type="button" id="ret">Run retention now</button>` : ''}</div></form>`);
      $('#sf', body).addEventListener('submit', async (e) => {
        e.preventDefault(); const er = $('.err', body); er.classList.add('hidden'); const out = {};
        for (const [k, , , t] of items) { const el = $('#sf', body).elements[k]; const v = t === 'b' ? (el.checked ? '1' : '0') : el.value.trim(); if (v !== cur[k]) out[k] = v; }
        if (!Object.keys(out).length) return toast('Nothing changed');
        try { await CCE.api.put('/api/admin/settings', out); toast('Settings saved'); CCE.settings = Object.assign(CCE.settings, { timezone: out.timezone || CCE.settings.timezone }); draw(); } catch (ex) { er.textContent = ex.message; er.classList.remove('hidden'); }
      });
      const rt = $('#ret', body); if (rt) rt.addEventListener('click', async () => { if (await confirmBox('Run retention now?', 'Deletes data older than the periods above (including face data of long-deactivated employees). Audit logs are kept.', 'Run now', false)) { const r = await CCE.api.post('/api/admin/retention/run'); toast(`Done: ${r.templates_deleted_for_users} ${CCE.t('face data sets')}, ${r.recognition_events} ${CCE.t('events deleted')}`); } });
    };
    await draw();
  };

  // ------------------------------------------------------------------ logs & security
  CCE.views['/admin/logs'] = async (ctx) => {
    let tab = 'audit', filter = '';
    mount(ctx.el, html`<div class="top"><div><h1>Logs & Security</h1><div class="muted">Audit trail of administrative actions and security events</div></div></div><div class="card"><div id="tb"></div><div class="tools"><input class="in grow" id="f" placeholder="Filter by action / event name, e.g. LEAVE, LOGIN, DEVICE"></div><div id="t"></div></div>`);
    const draw = async () => {
      tabs($('#tb', ctx.el), [['audit', 'Audit log'], ['security', 'Security events']], tab, (t) => { tab = t; draw(); });
      if (tab === 'audit') {
        const r = await CCE.api.get('/api/admin/audit?limit=300&action=' + encodeURIComponent(filter));
        dataTable($('#t', ctx.el), { rows: r.items, pageSize: 20, empty: 'No entries', columns: [{ label: 'Time', render: (x) => fmtDT(x.at) }, { key: 'actor', label: 'Actor' }, { label: 'Action', render: (x) => html`<span class="mono">${x.action}</span>` }, { label: 'Target', render: (x) => (x.target_type ? `${x.target_type} ${x.target_id ?? ''}` : '-') }, { label: 'Detail', render: (x) => html`<span class="small muted mono">${x.detail ? JSON.stringify(x.detail).slice(0, 140) : ''}</span>` }, { key: 'ip', label: 'IP' }] });
      } else {
        const r = await CCE.api.get('/api/admin/security-events?limit=300' + (filter ? '&kind=' + encodeURIComponent(filter.toUpperCase()) : ''));
        dataTable($('#t', ctx.el), { rows: r.items, pageSize: 20, empty: 'No events', columns: [{ label: 'Time', render: (x) => fmtDT(x.at) }, { label: 'Event', render: (x) => html`<span class="badge b-warn mono">${x.kind}</span>` }, { label: 'User', render: (x) => x.user || '-' }, { label: 'Station', render: (x) => x.device || '-' }, { label: 'Detail', render: (x) => html`<span class="small muted mono">${x.detail ? JSON.stringify(x.detail).slice(0, 140) : ''}</span>` }, { key: 'ip', label: 'IP' }] });
      }
    };
    let tm; $('#f', ctx.el).addEventListener('input', (e) => { filter = e.target.value.trim(); clearTimeout(tm); tm = setTimeout(draw, 300); });
    await draw();
  };
})();
