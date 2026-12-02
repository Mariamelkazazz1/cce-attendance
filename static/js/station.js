/* Attendance station (/station): the ONLY place attendance is recorded.
   Runs full screen on an authorised company computer. No login, no manual input, no navigation.
   The browser never decides who a face belongs to: it captures frames and the server identifies the employee (1:N) after a liveness challenge. */
(function () {
  'use strict';
  const CCE = window.CCE, { html, raw, mount, $, icon, tile } = CCE;
  const NAME = { CHECK_IN: 'Check-in', CHECK_OUT: 'Check-out' };
  const LOCK = {
    NETWORK_DENIED: ['This computer is not on an approved company network.', 'Connect to the company network, or ask the administrator to add this network.'],
    NETWORK_NOT_CONFIGURED: ['The company network restriction is on but no network is configured.', 'Ask the administrator to add the headquarters network.'],
    MOBILE_BLOCKED: ['Attendance can only be recorded on a company computer.', 'Phones and tablets cannot be used as attendance stations.'],
    DEVICE_UNAUTHORIZED: ['This computer is no longer authorised as an attendance station.', 'It may have been revoked. Contact the administrator.'],
  };
  let cfg = null, flow = null, stopped = false, camOk = true, camErr = '', hb = null, clockT = null, root = null;

  const isMobile = () => /Android|iPhone|iPad|iPod|Mobile|Tablet|Silk|Kindle/i.test(navigator.userAgent);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function boot() {
    document.body.classList.add('in-station');
    document.addEventListener('contextmenu', (e) => e.preventDefault());
    const sp = CCE.splashUI(), started = Date.now(), reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const tasks = [
      ['Loading interface', async () => { if (document.fonts && document.fonts.ready) await document.fonts.ready; }],
      ['Connecting to server and database', async () => { const h = await CCE.api.get('/api/health'); CCE.health = h; CCE.timeOffset = Date.parse(h.server_time) - Date.now(); CCE.settings = { timezone: h.timezone, company_name: h.company_name }; }],
      ['Checking station authorisation', async () => { cfg = isMobile() ? { authorized: false, reason: 'MOBILE_BLOCKED' } : await CCE.api.get('/api/station/config'); }],
    ];
    let done = 0;
    const run = async () => {
      try { for (; done < tasks.length; done++) { sp.progress(done / tasks.length, CCE.t(tasks[done][0]) + '...'); await tasks[done][1](); } sp.progress(1, CCE.t('Ready')); }
      catch (e) { sp.error(e.message, run); return; }
      await sp.finish(new Promise((r) => setTimeout(r, Math.max(0, (reduce ? 500 : 2200) - (Date.now() - started)))));
      cfg.authorized ? kiosk() : setup(cfg.reason);
    };
    run();
  }

  // ------------------------------------------------------------------ not authorised: activation or lock
  function setup(reason) {
    const app = $('#app'), locked = LOCK[reason];
    const logo = html`<div class="plate" style="margin:0 auto 12px;width:max-content"><img src="/img/cce-logo.jpeg" alt="C.C.E" style="height:70px"></div>`;
    if (locked) {
      mount(app, html`<div class="k-setup"><div class="card" style="text-align:center">${logo}<div class="seal bad" style="margin:12px auto">${icon('lock')}</div><h2>${locked[0]}</h2><p class="muted">${locked[1]}</p><button class="btn" id="re">Check again</button></div></div>`);
      $('#re', app).addEventListener('click', () => location.reload()); return;
    }
    mount(app, html`<div class="k-setup"><form class="card" id="af" novalidate style="width:min(520px,100%)">${logo}<h2 style="text-align:center">Set up attendance station</h2>
      <p class="muted" style="text-align:center">An administrator registers this computer under <b>Stations & Networks</b> and gives you a one-time activation code. Enter it here once.</p>
      <div class="err hidden" id="err" role="alert"></div><div class="field"><label for="ac">Activation code</label><input class="in mono" id="ac" autocomplete="off" autocapitalize="none" spellcheck="false" required></div>
      <button class="btn block" type="submit">Activate this computer</button></form></div>`);
    $('#ac', app).focus();
    $('#af', app).addEventListener('submit', async (e) => {
      e.preventDefault(); const er = $('#err', app); er.classList.add('hidden');
      try { await CCE.api.post('/api/station/activate', { activation_code: $('#ac', app).value.trim() }); location.reload(); }
      catch (ex) { er.textContent = ex.message; er.classList.remove('hidden'); }
    });
  }

  // ------------------------------------------------------------------ kiosk
  function kiosk() {
    const app = $('#app');
    mount(app, html`<div class="kiosk" id="k"><div class="k-top"><div class="plate"><img src="/img/cce-logo.jpeg" alt="C.C.E"></div><div><div class="k-name">${cfg.company_name}</div><div class="k-name" style="font-size:12px;opacity:.7">${cfg.name}${cfg.location ? ' · ' + cfg.location : ''}</div></div>
      <div class="k-clock"><b id="kc">--:--</b><span id="kd"></span></div></div>
      <div class="k-main"><div class="k-cam" id="kcam"></div></div>
      <div class="k-foot"><span id="kst"><i class="k-dot"></i>Station online</span><span class="sp"></span><button class="linkbtn" id="kl" data-notr>${CCE.lang === 'ar' ? 'English' : 'العربية'}</button><button class="linkbtn" id="kf">Full screen</button></div></div>`);
    root = $('#k', app);
    const tick = () => { const d = new Date(CCE.now()); $('#kc', app).textContent = new Intl.DateTimeFormat(CCE.locale(), { timeZone: cfg.timezone, hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(d); $('#kd', app).textContent = new Intl.DateTimeFormat(CCE.locale(), { timeZone: cfg.timezone, dateStyle: 'full' }).format(d); };
    tick(); clockT = setInterval(tick, 1000);
    $('#kl', app).addEventListener('click', () => { CCE.setLang(CCE.lang === 'ar' ? 'en' : 'ar'); $('#kl', app).textContent = CCE.lang === 'ar' ? 'English' : 'العربية'; });
    const fs = $('#kf', app); if (!document.documentElement.requestFullscreen) fs.classList.add('hidden');
    fs.addEventListener('click', () => document.documentElement.requestFullscreen().catch(() => {}));
    document.addEventListener('fullscreenchange', () => fs.classList.toggle('hidden', !!document.fullscreenElement));
    heartbeat(); hb = setInterval(heartbeat, 30000);
    loop();
  }

  function status(ok, text) { const el = $('#kst'); if (el) mount(el, html`<i class="k-dot ${ok ? '' : 'bad'}"></i>${text}`); }

  async function heartbeat() {
    let cams = [];
    try { cams = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput').map((d) => ({ id: d.deviceId, label: d.label })); } catch {}
    try { await CCE.api.post('/api/station/heartbeat', { cameras: cams, camera_ok: camOk, camera_error: camErr }); }
    catch (e) { if (['DEVICE_UNAUTHORIZED', 'NETWORK_DENIED', 'NETWORK_NOT_CONFIGURED', 'MOBILE_BLOCKED'].includes(e.code)) lockOut(e.code); else status(false, CCE.t('Cannot reach the server')); }
  }

  function lockOut(code) {
    stopped = true; if (flow) flow.stop(); clearInterval(hb); clearInterval(clockT); document.body.classList.remove('in-station'); document.body.classList.add('in-station'); setup(code);
  }

  function overlay(inner, ms) {
    return new Promise((res) => {
      const el = document.createElement('div'); el.className = 'k-result'; root.appendChild(el); mount(el, inner);
      setTimeout(() => { el.remove(); res(); }, ms);
    });
  }

  const photoOrInitials = (r) => (r.photo ? html`<img class="k-photo" src="${r.photo}" alt="">` : html`<div class="k-photo ph">${CCE.initials(r.full_name)}</div>`);

  async function showSuccess(r) {
    const late = r.kind === 'CHECK_IN' && r.status === 'LATE';
    await overlay(html`<div class="k-card">${photoOrInitials(r)}<div class="k-kind">${NAME[r.kind].toUpperCase()}</div><h2>${r.full_name}</h2><p>${r.employee_code}${r.job_title ? ' · ' + r.job_title : ''}</p><div class="k-time">${r.time}</div>
      ${r.kind === 'CHECK_IN' ? html`<p>${late ? html`<span style="color:#ffd072">Late by ${r.late_minutes} min</span>` : 'On time'}</p><p>Have a productive day.</p>` : html`<p>Worked today: <b>${CCE.mins(r.worked_minutes)}</b>${r.overtime_minutes ? ' · Overtime ' + CCE.mins(r.overtime_minutes) : ''}${r.early_leave_minutes ? ' · Left ' + r.early_leave_minutes + ' min early' : ''}</p><p>Thank you. See you next time.</p>`}</div>`, 4500);
  }
  async function showProblem(title, message, name) {
    await overlay(html`<div class="k-card bad"><div class="seal bad" style="margin:0 auto 10px">${icon('x')}</div>${name ? html`<div class="k-kind">${name}</div>` : ''}<h2>${title}</h2><p>${message}</p></div>`, 3800);
  }

  // one recognition cycle at a time; restarts itself forever
  function loop() {
    if (stopped) return;
    const host = $('#kcam');
    flow = CCE.runFaceFlow(host, {
      purpose: 'SCAN', noCancel: true, failDelay: 300, camera: cfg.camera,
      endpoints: { analyze: '/api/station/analyze', challenge: () => CCE.api.post('/api/station/challenge'), submit: (b) => CCE.api.post('/api/station/scan', { challenge_id: b.challenge_id, frames: b.frames }) },
      onCamera: (ok, msg) => { camOk = ok; camErr = ok ? '' : msg || ''; status(ok, ok ? CCE.t('Station online') : CCE.t('Camera problem')); if (!ok) heartbeat(); },
      onSuccess: async (r) => { await showSuccess(r); await sleep(1500); loop(); },
      onFail: async (f) => {
        if (stopped) return;
        const code = f.code;
        if (LOCK[code]) return lockOut(code);
        if (code === 'CAMERA') { status(false, CCE.t('Camera problem')); await showProblem('Camera not available', f.message + ' ' + CCE.t('Retrying...'), null); await sleep(2000); return loop(); }
        if (code === 'ENGINE_NOT_READY') { await showProblem('Face recognition is unavailable', 'The administrator has been notified. Retrying...', null); await sleep(10000); return loop(); }
        if (code === 'NETWORK' || /reach the server/i.test(f.message)) { status(false, CCE.t('Cannot reach the server')); await showProblem('Connection lost', 'Trying to reconnect...', null); await sleep(4000); return loop(); }
        if (code === 'BUSY') { await sleep(1500); return loop(); }
        const emp = f.data && f.data.employee ? f.data.employee : (f.body && f.body.employee);
        const known = ['ALREADY_COMPLETE', 'TOO_SOON', 'DAY_LOCKED', 'MISSING_CHECKOUT', 'NO_SHIFT'].includes(code);
        await showProblem(known ? 'Attendance not recorded' : code === 'NOT_RECOGNIZED' ? 'Face not recognized' : 'Verification failed', f.message, emp ? emp.full_name : null);
        await sleep(800); loop();
      },
    });
  }

  CCE.stationStart = boot;
})();
