/* App shell: splash (real initialisation progress) -> portal selection -> role login -> role dashboards. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, $$, icon, tile, toast, tilt, esc } = CCE;
  const app = $('#app');
  let me = null, user = null, sse = null, ctx = null, audioCtx = null, unread = 0;
  CCE.views = CCE.views || {};

  const PORTALS = {
    employee: { icon: 'user', title: 'Employee Portal', blurb: 'View your attendance, request leave and attendance corrections, and follow your notifications.', idLabel: 'Employee ID or email', idHint: 'e.g. E1024', klass: '' },
    manager: { icon: 'users', title: 'Manager Portal', blurb: 'Monitor your team, approve leave and corrections, manage shifts and review reports.', idLabel: 'Username or email', idHint: '', klass: 'amber' },
    admin: { icon: 'shield', title: 'Super Admin Portal', blurb: 'Manage managers, organisation, attendance stations, security, privacy and system settings.', idLabel: 'Username or email', idHint: '', klass: 'silver' },
  };
  const HOME = { employee: '/home', manager: '/dashboard', admin: '/admin' };
  const NAV = {
    employee: [['/home', 'Dashboard', 'home'], ['/attendance', 'My Attendance', 'cal'], ['/leave', 'Leave', 'leave'], ['/corrections', 'Corrections', 'fix'], ['/notifications', 'Notifications', 'bell'], ['/profile', 'Profile', 'user']],
    manager: [['/dashboard', 'Dashboard', 'chart'], ['/attendance', 'Attendance', 'clock'], ['/employees', 'Employees', 'users'], ['/requests', 'Requests', 'doc'], ['/shifts', 'Shifts', 'shift'], ['/reports', 'Reports', 'doc', 'view_reports'], ['/notifications', 'Notifications', 'bell'], ['/profile', 'Profile', 'user']],
    admin: [['/admin', 'Overview', 'shield'], ['/dashboard', 'Dashboard', 'chart'], ['/attendance', 'Attendance', 'clock'], ['/employees', 'Employees', 'users'], ['/requests', 'Requests', 'doc'], ['/shifts', 'Shifts', 'shift'], ['/reports', 'Reports', 'doc'],
      ['/admin/managers', 'Managers & Roles', 'user'], ['/admin/org', 'Organization', 'building'], ['/admin/stations', 'Stations & Networks', 'monitor'], ['/admin/recognition', 'Recognition', 'face'],
      ['/admin/settings', 'System Settings', 'gear'], ['/admin/logs', 'Logs & Security', 'log'], ['/notifications', 'Notifications', 'bell'], ['/profile', 'Profile', 'lock']],
  };
  const ALLOWED = {
    employee: ['/home', '/attendance', '/leave', '/corrections', '/notifications', '/profile'],
    manager: ['/dashboard', '/attendance', '/employees', '/enroll', '/requests', '/shifts', '/reports', '/notifications', '/profile'],
    admin: ['/dashboard', '/attendance', '/employees', '/enroll', '/requests', '/shifts', '/reports', '/notifications', '/profile', '/admin'],
  };
  const prefsBar = () => raw(CCE.prefsBarHTML());

  // ------------------------------------------------------------------ splash: the bar shows REAL initialisation progress
  function splashUI() {
    const el = document.createElement('div'); el.id = 'splash';
    const layers = Array.from({ length: 7 }, (_, i) => `<div class="layer" style="transform:translateZ(${-(i + 1) * 3}px)"></div>`).join('');
    el.innerHTML = `<div class="stage"><div class="coin">${layers}<div class="face" role="img" aria-label="C.C.E logo"></div></div><div class="reflect"></div>
      <div class="splash-name">Cooperative Consulting Engineers</div><div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><i></i></div><div class="splash-status" id="sps">Starting</div><div id="spe"></div></div>`;
    document.body.appendChild(el);
    const bar = $('.bar i', el), st = $('#sps', el);
    return {
      progress(frac, label) { bar.style.width = Math.round(frac * 100) + '%'; $('.bar', el).setAttribute('aria-valuenow', Math.round(frac * 100)); if (label) st.textContent = label; },
      error(msg, retry) {
        bar.style.background = 'var(--red)'; st.textContent = '';
        mount($('#spe', el), html`<div class="splash-err"><div class="err" role="alert">${msg}</div><button class="btn" id="retry">Retry</button></div>`);
        $('#retry', el).addEventListener('click', () => { bar.style.background = ''; mount($('#spe', el), ''); retry(); });
      },
      async finish(minShown) { await minShown; el.classList.add('out'); await new Promise((r) => setTimeout(r, 800)); el.remove(); },
    };
  }

  async function boot() {
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const started = Date.now(), minMs = reduce ? 500 : 2200;
    const minShown = () => new Promise((r) => setTimeout(r, Math.max(0, minMs - (Date.now() - started))));
    const sp = splashUI();
    const tasks = [
      ['Loading interface', async () => { if (document.fonts && document.fonts.ready) await document.fonts.ready; }],
      ['Connecting to server and database', async () => { const h = await CCE.api.get('/api/health'); CCE.health = h; CCE.timeOffset = Date.parse(h.server_time) - Date.now(); CCE.settings = { timezone: h.timezone, company_name: h.company_name }; }],
      ['Restoring your session', async () => { try { me = await CCE.api.get('/api/me'); } catch (e) { if (e.status !== 401) throw e; me = null; } }],
    ];
    let done = 0;
    const run = async () => {
      try {
        for (; done < tasks.length; done++) { sp.progress(done / tasks.length, CCE.t(tasks[done][0]) + '...'); await tasks[done][1](); }
        sp.progress(1, CCE.health && !CCE.health.face_engine_ready ? CCE.t('Ready - face recognition engine unavailable') : CCE.t('Ready'));
      } catch (e) { sp.error(e.message || 'Initialisation failed', run); return; }
      await sp.finish(minShown());
      if (me) await enter(me); else route();
    };
    run();
  }

  // ------------------------------------------------------------------ public screens
  const publicPage = (inner) => mount(app, html`${prefsBar()}${inner}`);

  function portalScreen(msg) {
    teardown();
    publicPage(html`<div class="portal-page"><div class="portal-head"><div class="plate"><img src="/img/cce-logo.jpeg" alt="C.C.E - Cooperative Consulting Engineers"></div>
      <h1>Smart Attendance</h1><div class="muted">Choose how you want to sign in</div></div>
      ${msg ? html`<div class="err" role="alert" style="max-width:520px">${msg}</div>` : ''}
      <div class="portal-grid">${Object.entries(PORTALS).map(([k, p]) => html`<button class="portal tilt" data-portal="${k}" type="button">${tile(p.icon, p.klass)}<h2>${p.title}</h2><p>${p.blurb}</p><span class="go">Continue ${icon('arrow')}</span></button>`)}</div>
      <div class="station-link">Attendance is recorded only at the company attendance station.</div></div>`);
    tilt(app);
    $$('[data-portal]').forEach((b) => { b.addEventListener('click', () => (location.hash = '#/login/' + b.dataset.portal)); });
  }

  function pwField(id, label, auto, hint) {
    return html`<div class="field"><label for="${id}">${label}</label><div class="pw-wrap"><input class="in" id="${id}" type="password" autocomplete="${auto}" required><button type="button" class="pw-eye" data-eye="${id}" aria-label="Show password">${icon('eye')}</button></div>${hint ? html`<div class="small muted">${hint}</div>` : ''}</div>`;
  }
  function wireEyes(root) {
    $$('[data-eye]', root).forEach((b) => b.addEventListener('click', () => {
      const i = $('#' + b.dataset.eye, root), show = i.type === 'password'; i.type = show ? 'text' : 'password';
      b.innerHTML = icon(show ? 'eyeoff' : 'eye').s; b.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
    }));
  }

  function loginScreen(portal, msg) {
    const p = PORTALS[portal]; if (!p) return (location.hash = '#/portal');
    teardown();
    publicPage(html`<div class="center-page"><form class="card login-card tilt" id="lf" novalidate>
      <button type="button" class="back-link" id="back">${icon('back')} Back to portal selection</button>
      <div class="plate"><img src="/img/cce-logo.jpeg" alt="C.C.E - Cooperative Consulting Engineers"></div>
      <h2>${p.title}</h2><div class="sub muted">Sign in to continue</div>
      <div class="err ${msg ? '' : 'hidden'}" id="err" role="alert">${msg || ''}</div>
      <div class="field"><label for="u">${p.idLabel}</label><input class="in" id="u" autocomplete="username" autocapitalize="none" spellcheck="false" placeholder="${p.idHint}" required></div>
      ${pwField('p', 'Password', 'current-password')}
      <div class="auth-row"><label class="check"><input type="checkbox" id="rm"><span>Remember me</span></label><button type="button" class="linkbtn" id="fg">Forgot password?</button></div>
      <button class="btn block" id="go" type="submit">Sign in</button></form></div>`);
    tilt(app); wireEyes(app); $('#u').focus();
    $('#back').addEventListener('click', () => (location.hash = '#/portal'));
    $('#fg').addEventListener('click', () => (location.hash = '#/forgot/' + portal));
    $('#lf').addEventListener('submit', async (e) => {
      e.preventDefault(); const b = $('#go'), er = $('#err'); er.classList.add('hidden');
      if (!$('#u').value.trim() || !$('#p').value) { er.textContent = CCE.t('Enter your ID / email and password.'); er.classList.remove('hidden'); return; }
      b.disabled = true; b.innerHTML = '<span class="spinner"></span>';
      try {
        const r = await CCE.api.post('/api/login', { identifier: $('#u').value.trim(), password: $('#p').value, portal, remember: $('#rm').checked });
        CCE.csrf = r.csrf; await enter(await CCE.api.get('/api/me'));
      } catch (ex) { er.textContent = ex.message; er.classList.remove('hidden'); b.disabled = false; b.textContent = CCE.t('Sign in'); $('#p').value = ''; $('#p').focus(); }
    });
  }

  function forgotScreen(portal) {
    teardown();
    publicPage(html`<div class="center-page"><form class="card login-card tilt" id="ff" novalidate>
      <button type="button" class="back-link" id="back">${icon('back')} Back to sign in</button>
      <h2>Reset your password</h2><div class="sub muted">Enter your ID or email. If it matches an active account, we will send a one-time link that expires in 30 minutes.</div>
      <div class="err hidden" id="err" role="alert"></div><div class="notice hidden" id="ok" role="status"></div>
      <div class="field"><label for="u">${(PORTALS[portal] || PORTALS.employee).idLabel}</label><input class="in" id="u" autocomplete="username" autocapitalize="none" spellcheck="false" required></div>
      <button class="btn block" id="go" type="submit">Send reset link</button>
      <p class="small muted" style="text-align:center;margin:14px 0 0">No email on your account? Ask your manager or the administrator to give you a reset link in person.</p></form></div>`);
    tilt(app); $('#u').focus();
    $('#back').addEventListener('click', () => (location.hash = '#/login/' + portal));
    $('#ff').addEventListener('submit', async (e) => {
      e.preventDefault(); const b = $('#go'), er = $('#err'); er.classList.add('hidden');
      if (!$('#u').value.trim()) return;
      b.disabled = true;
      try { await CCE.api.post('/api/password/forgot', { identifier: $('#u').value.trim() }); const ok = $('#ok'); ok.textContent = CCE.t('If the account exists and has an email address, a reset link has been sent. Check your inbox.'); ok.classList.remove('hidden'); }
      catch (ex) { er.textContent = ex.message; er.classList.remove('hidden'); b.disabled = false; }
    });
  }

  const strength = (pw) => { let s = 0; if (pw.length >= 10) s++; if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) s++; if (/\d/.test(pw)) s++; if (/[^A-Za-z0-9]/.test(pw) || pw.length >= 14) s++; return s; };
  function meter(input, host) {
    input.addEventListener('input', () => { const s = strength(input.value), i = $('i', host); i.style.width = s * 25 + '%'; i.style.background = ['var(--red)', 'var(--red)', 'var(--amber)', 'var(--g2)', 'var(--g2)'][s]; });
  }

  async function resetScreen() {
    teardown();
    const token = new URLSearchParams(location.hash.split('?')[1] || '').get('token') || '';
    let valid = false; try { valid = (await CCE.api.get('/api/password/reset-check?token=' + encodeURIComponent(token))).valid; } catch {}
    if (!valid) return publicPage(html`<div class="center-page"><div class="card login-card"><h2>Link not valid</h2><p class="muted" style="text-align:center">This reset link is invalid, already used, or has expired.</p><button class="btn block" id="b">Back to portal selection</button></div></div>`), $('#b').addEventListener('click', () => (location.hash = '#/portal'));
    publicPage(html`<div class="center-page"><form class="card login-card tilt" id="rf" novalidate><h2>Choose a new password</h2><div class="sub muted">At least 10 characters with upper and lower case letters and a digit.</div>
      <div class="err hidden" id="err" role="alert"></div>${pwField('n', 'New password', 'new-password')}<div class="pwmeter" id="pm" style="margin:-4px 0 12px"><i></i></div>${pwField('n2', 'Repeat new password', 'new-password')}
      <button class="btn block" type="submit">Set password</button></form></div>`);
    tilt(app); wireEyes(app); meter($('#n'), $('#pm'));
    $('#rf').addEventListener('submit', async (e) => {
      e.preventDefault(); const er = $('#err'); er.classList.add('hidden');
      if ($('#n').value !== $('#n2').value) { er.textContent = CCE.t('The new passwords do not match.'); er.classList.remove('hidden'); return; }
      try { await CCE.api.post('/api/password/reset', { token, new_password: $('#n').value }); toast('Password updated. Please sign in.'); location.hash = '#/portal'; }
      catch (ex) { er.textContent = ex.message; er.classList.remove('hidden'); }
    });
  }

  // ------------------------------------------------------------------ first sign-in wizard: password -> profile -> consent
  function resizePhoto(file, max = 480) {
    return new Promise((res, rej) => {
      if (!/^image\/(jpeg|png|webp)$/.test(file.type)) return rej(new Error('Choose a JPEG, PNG or WebP image.'));
      const img = new Image(), url = URL.createObjectURL(file);
      img.onload = () => { const s = Math.min(1, max / Math.max(img.width, img.height)), c = document.createElement('canvas'); c.width = Math.round(img.width * s); c.height = Math.round(img.height * s); c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url); res(c.toDataURL('image/jpeg', 0.88)); };
      img.onerror = () => rej(new Error('Could not read this image.')); img.src = url;
    });
  }
  CCE.resizePhoto = resizePhoto;

  CCE.CONSENT_POINTS = () => html`<ul>
    <li><b>What is collected:</b> short camera images at registration are converted into numeric face templates. Images are processed in memory and are <b>not stored</b>.</li>
    <li><b>Purpose:</b> only to identify you when you record attendance at the company attendance station.</li>
    <li><b>Protection:</b> templates are encrypted (AES-256) and are never shown to anyone, including managers and administrators.</li>
    <li><b>Your rights:</b> you can withdraw consent at any time from your profile. Your templates are deleted immediately.</li>
    <li><b>Retention:</b> templates are deleted when you withdraw consent, and after your account has been deactivated for the retention period set by the company.</li></ul>`;

  function wizard(step = 1) {
    teardown();
    const emp = user.role === 'employee', total = emp ? 3 : 2;
    const dots = html`<div class="steps-dots">${Array.from({ length: total }, (_, i) => html`<i class="${i < step ? 'on' : ''}"></i>`)}</div>`;
    const head = (t, s) => html`<div class="plate"><img src="/img/cce-logo.jpeg" alt="C.C.E"></div>${dots}<h2>${t}</h2><div class="sub muted">${s}</div><div class="err hidden" id="err" role="alert"></div>`;
    const fail = (ex) => { const er = $('#err'); er.textContent = ex.message; er.classList.remove('hidden'); };
    if (step === 1) {
      publicPage(html`<div class="center-page"><form class="card login-card tilt" id="wf" novalidate>${head('Secure your account', `Welcome ${user.full_name}. Choose a new password before continuing.`)}
        ${pwField('c', 'Current (temporary) password', 'current-password')}${pwField('n', 'New password', 'new-password', 'At least 10 characters, upper and lower case, and a digit.')}<div class="pwmeter" id="pm" style="margin:-4px 0 12px"><i></i></div>${pwField('n2', 'Repeat new password', 'new-password')}
        <button class="btn block" type="submit">Save and continue</button><button class="btn ghost block" type="button" id="lo" style="margin-top:12px">Sign out</button></form></div>`);
      tilt(app); wireEyes(app); meter($('#n'), $('#pm')); $('#lo').addEventListener('click', logout);
      $('#wf').addEventListener('submit', async (e) => {
        e.preventDefault(); $('#err').classList.add('hidden');
        if ($('#n').value !== $('#n2').value) return fail(new Error(CCE.t('The new passwords do not match.')));
        try { await CCE.api.post('/api/change-password', { current_password: $('#c').value, new_password: $('#n').value }); user.must_change_password = false; wizard(2); } catch (ex) { fail(ex); }
      });
    } else if (step === 2) {
      let photo = null;
      publicPage(html`<div class="center-page"><form class="card login-card tilt" id="wf" novalidate>${head('Your profile', 'Confirm your contact details' + (emp ? ' and add a profile photo shown to you at the attendance station.' : '.'))}
        <div class="field"><label for="ph">Phone number</label><input class="in" id="ph" type="tel" value="${user.phone || ''}" autocomplete="tel" maxlength="30"></div>
        ${emp ? html`<div class="field"><label for="pf">Profile photo (optional)</label><input class="in" id="pf" type="file" accept="image/jpeg,image/png,image/webp"><div class="row" style="margin-top:8px"><img id="pv" alt="" class="hidden" style="width:84px;height:84px;border-radius:50%;object-fit:cover"></div></div>` : ''}
        <button class="btn block" type="submit">Continue</button></form></div>`);
      tilt(app);
      if (emp) $('#pf').addEventListener('change', async (e) => { try { photo = await resizePhoto(e.target.files[0]); const pv = $('#pv'); pv.src = photo; pv.classList.remove('hidden'); } catch (ex) { fail(ex); } });
      $('#wf').addEventListener('submit', async (e) => {
        e.preventDefault();
        try { if ($('#ph').value.trim() !== (user.phone || '')) await CCE.api.put('/api/me/profile', { phone: $('#ph').value.trim() }); if (photo) await CCE.api.put('/api/me/photo', { photo }); emp ? wizard(3) : finishWizard(); } catch (ex) { fail(ex); }
      });
    } else {
      publicPage(html`<div class="center-page"><form class="card login-card tilt" id="wf" novalidate style="width:min(560px,100%)">${head('Biometric consent', 'Your face is registered by your manager or administrator at the company. Please read and decide.')}
        <div class="consent">${CCE.CONSENT_POINTS()}</div>
        <label class="check" style="margin:14px 0"><input type="checkbox" id="ok"><span>I have read this notice and I consent to C.C.E processing my facial biometric data for attendance.</span></label>
        <button class="btn block" type="submit" id="agree" disabled>Agree and continue</button><button class="btn ghost block" type="button" id="skip" style="margin-top:12px">Not now</button></form></div>`);
      tilt(app); $('#ok').addEventListener('change', (e) => ($('#agree').disabled = !e.target.checked));
      $('#skip').addEventListener('click', finishWizard);
      $('#wf').addEventListener('submit', async (e) => { e.preventDefault(); try { await CCE.api.post('/api/me/consent', { agree: true }); finishWizard(); } catch (ex) { fail(ex); } });
    }
  }
  async function finishWizard() { await enter(await CCE.api.get('/api/me')); }

  // ------------------------------------------------------------------ shell + router
  function can(perm) { return !perm || user.role === 'admin' || (me.permissions || []).includes(perm); }

  function shell() {
    const nav = NAV[user.role].filter((n) => can(n[3]));
    const link = (p, l, i, pill) => `<a href="#${p}" data-p="${p}">${icon(i)}<span>${esc(l)}</span>${pill ? `<b class="pill hidden" data-pill="${pill}">0</b>` : ''}</a>`;
    const pillFor = (p) => (p === '/notifications' ? 'n' : p === '/requests' ? 'r' : '');
    const label = user.role === 'admin' ? 'Super Admin' : user.role === 'manager' ? 'Manager' : user.employee_code;
    mount(app, html`<div class="shell"><aside class="side"><div class="brand"><div class="plate"><img src="/img/cce-logo.jpeg" alt="C.C.E"></div><div><b>C.C.E</b><span>Cooperative<br>Consulting Engineers</span></div></div>
      ${prefsBar()}<nav class="nav" aria-label="Main">${raw(nav.map(([p, l, i]) => link(p, l, i, pillFor(p))).join(''))}</nav><div class="spacer"></div>
      <div class="userchip"><div class="avatar">${CCE.initials(user.full_name)}</div><div style="min-width:0;flex:1"><div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${user.full_name}</div><div class="small muted">${label}</div></div>
      <button class="bell" id="lo" title="Sign out" aria-label="Sign out" style="width:34px;height:34px;border-radius:50%">${icon('logout')}</button></div></aside>
      <section class="main"><div class="mtop">${prefsBar()}</div><div id="view"></div></section></div>
      <nav class="mnav" aria-label="Main">${raw(nav.map(([p, l, i]) => link(p, l, i, pillFor(p) && 'm' + pillFor(p))).join(''))}<a href="#" id="lom">${icon('logout')}<span>Sign out</span></a></nav>`);
    $('#lo').addEventListener('click', logout); $('#lom').addEventListener('click', (e) => { e.preventDefault(); logout(); });
    setPills();
  }

  function teardown() { if (ctx) { ctx.dead = true; ctx.cleanups.forEach((f) => { try { f(); } catch {} }); ctx.timers.forEach(clearInterval); ctx = null; } }

  CCE.on && CCE.on('lang', () => { if (user && !location.pathname.startsWith('/station')) route(); });

  async function route() {
    const h = location.hash.slice(1), path = h.split('?')[0];
    if (!user) {
      if (path.startsWith('/login/')) return loginScreen(path.split('/')[2]);
      if (path.startsWith('/forgot/')) return forgotScreen(path.split('/')[2]);
      if (path === '/reset') return resetScreen();
      return portalScreen();
    }
    if (user.must_change_password) return wizard(1);
    if (!path || path === '/' || path === '/portal' || path.startsWith('/login/') || path.startsWith('/forgot/')) { location.hash = '#' + HOME[user.role]; return; }
    teardown();
    const table = {}; for (const k of Object.keys(CCE.views)) { const i = k.indexOf(':'); if (i < 0) table[k] = table[k] || CCE.views[k]; else if (k.slice(0, i) === user.role) table[k.slice(i + 1)] = CCE.views[k]; }
    const keys = Object.keys(table).filter((k) => path === k || path.startsWith(k + '/')).sort((a, b) => b.length - a.length), key = keys[0];
    const ok = key && ALLOWED[user.role].some((a) => key === a || (a === '/admin' && key.startsWith('/admin')));
    if (!ok) { location.hash = '#' + HOME[user.role]; return; }
    const view = $('#view'); if (!view) return;
    $$('[data-p]').forEach((a) => a.classList.toggle('on', a.dataset.p === key || (key === '/enroll' && a.dataset.p === '/employees')));
    mount(view, html`<div class="loading"><span class="spinner"></span></div>`);
    const my = (ctx = { el: view, user, me, params: path.slice(key.length).split('/').filter(Boolean), timers: [], cleanups: [], dead: false, refreshUser, can });
    my.on = (ev, fn) => { const off = CCE.on(ev, (d) => { if (!my.dead) fn(d); }); my.cleanups.push(off); };
    window.scrollTo(0, 0);
    try { await table[key](my); if (ctx === my) tilt(view); }
    catch (e) { if (ctx === my) mount(view, html`<div class="card" style="max-width:520px"><h2>Something went wrong</h2><p class="muted">${e.message}</p><button class="btn" onclick="location.reload()">Reload</button></div>`); }
  }

  async function refreshUser() { me = await CCE.api.get('/api/me'); user = me.user; Object.assign(ctx || {}, { user, me }); return user; }

  // ------------------------------------------------------------------ notifications (all roles): badge, sound, live toast
  function beep() {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      const t = audioCtx.currentTime;
      [[880, 0], [1320, 0.14]].forEach(([f, d]) => { const o = audioCtx.createOscillator(), g = audioCtx.createGain(); o.type = 'sine'; o.frequency.value = f; g.gain.setValueAtTime(0.0001, t + d); g.gain.exponentialRampToValueAtTime(0.25, t + d + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.3); o.connect(g).connect(audioCtx.destination); o.start(t + d); o.stop(t + d + 0.32); });
    } catch {}
  }
  document.addEventListener('pointerdown', () => { try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); if (audioCtx.state === 'suspended') audioCtx.resume(); } catch {} }, { once: true });

  const pending = { r: 0 };
  function setPills() {
    $$('[data-pill]').forEach((el) => { const v = el.dataset.pill.replace('m', '') === 'r' ? pending.r : unread; el.textContent = v > 99 ? '99+' : v; el.classList.toggle('hidden', !v); });
  }
  CCE.refreshBadge = async () => {
    try {
      const r = await CCE.api.get('/api/notifications?since_id=0'); unread = r.unread;
      if (user.role !== 'employee' && can('approve_requests')) { const d = await CCE.api.get('/api/dashboard'); pending.r = d.pending.leave + d.pending.corrections; }
      setPills();
    } catch {}
  };

  function liveToast(n) {
    const old = $('.livetoast'); if (old) old.remove();
    const el = document.createElement('div'); el.className = 'livetoast card';
    el.innerHTML = '<div class="notif k-' + esc(n.kind) + ' unread" style="margin:0"><div style="flex:1"><h4>' + esc(n.title) + '</h4>' + CCE.noteBody(n.body).s + '</div></div>';
    el.style.cursor = 'pointer'; el.addEventListener('click', () => { el.remove(); location.hash = '#/notifications'; });
    document.body.appendChild(el); setTimeout(() => el.remove(), 9000);
  }

  function startStream() {
    if (sse) sse.close();
    CCE.api.get('/api/me/prefs').then((p) => (CCE.prefs = p)).catch(() => {});
    CCE.refreshBadge();
    if (typeof EventSource === 'undefined') return;
    sse = new EventSource('/api/notifications/stream');
    sse.addEventListener('notification', (ev) => {
      const n = JSON.parse(ev.data); unread++; setPills(); CCE.refreshBadge();
      liveToast(n); if (!CCE.prefs || CCE.prefs.sound_enabled) beep();
      CCE.emit('notification', n);
    });
  }

  async function logout() {
    try { await CCE.api.post('/api/logout'); } catch {}
    CCE.csrf = null; user = me = null; unread = 0; pending.r = 0; if (sse) { sse.close(); sse = null; teardown(); }
    location.hash = '#/portal'; route();
  }

  async function enter(meData) {
    me = meData; user = me.user; CCE.csrf = me.csrf; CCE.settings = me.settings; CCE.policyVersion = me.policy_version; CCE.timeOffset = Date.parse(me.server_time) - Date.now();
    if (user.must_change_password) return wizard(1);
    shell(); startStream();
    const h = location.hash.slice(1).split('?')[0];
    if (!h || h === '/' || h === '/portal' || h.startsWith('/login/') || h.startsWith('/forgot/')) location.hash = '#' + HOME[user.role]; else route();
  }

  window.addEventListener('hashchange', route);
  CCE.onAuthLost = () => { if (user) { user = me = null; if (sse) { sse.close(); sse = null; } teardown(); location.hash = '#/portal'; portalScreen('Your session expired. Please sign in again.'); } };

  CCE.splashUI = splashUI;
  CCE.i18nStart();
  if (location.pathname.replace(/\/+$/, '') === '/station' && CCE.stationStart) CCE.stationStart(); else boot();
})();
