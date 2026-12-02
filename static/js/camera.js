/* Face scanner: camera, live guidance, server-issued liveness challenge, submit.
   Identity decisions are made ONLY by the server; this file never decides who a face belongs to. */
(function () {
  'use strict';
  const { html, mount, $, icon } = window.CCE;
  const CCE = window.CCE;

  const POSE_OK = { center: (y) => Math.abs(y) <= 0.11, left: (y) => y >= 0.21, right: (y) => y <= -0.21 };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function cameraError(e) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return 'The camera needs a secure connection (HTTPS) or localhost. Ask your administrator to enable HTTPS.';
    if (e && (e.name === 'NotAllowedError' || e.name === 'SecurityError')) return 'Camera permission was denied. Allow camera access in your browser settings and try again.';
    if (e && (e.name === 'NotFoundError' || e.name === 'OverconstrainedError')) return 'No camera was found on this device.';
    if (e && e.name === 'NotReadableError') return 'The camera is being used by another application.';
    return 'Could not start the camera.';
  }

  /** runFaceFlow(host, {purpose:'SCAN'|'ENROLL', userId?, title, onSuccess(resultJson), onFail({code,title,message}), onCancel}) */
  function runFaceFlow(host, opt) {
    const EP = Object.assign({ analyze: '/api/face/analyze', challenge: () => CCE.api.post('/api/face/challenge', { purpose: opt.purpose, user_id: opt.userId }), submit: (b) => CCE.api.post(opt.purpose === 'SCAN' ? '/api/attendance/scan' : '/api/face/enroll', b) }, opt.endpoints || {});
    let netFails = 0;
    const state = { stopped: false, stream: null, raf: 0, status: 'Camera Initializing', sub: 'Starting camera...', box: null, stepIdx: -1, steps: [], phase: 'init', t0: performance.now() };

    mount(host, html`<div class="cam" id="cam"><video playsinline muted autoplay></video><canvas></canvas>
      <div class="hud"><b id="st">Camera Initializing</b><span id="sub">Starting camera...</span></div></div>
      <div class="steps" id="steps" aria-hidden="true"></div>
      ${opt.noCancel ? '' : html`<div class="row" style="justify-content:center;margin-top:6px"><button class="btn ghost" id="cancel">Cancel</button></div>`}`);
    const cam = $('#cam', host), video = $('video', host), cv = $('canvas', host), stEl = $('#st', host), subEl = $('#sub', host), stepsEl = $('#steps', host);
    const cb = $('#cancel', host); if (cb) cb.addEventListener('click', () => { stop(); opt.onCancel && opt.onCancel(); });
    const ctx = cv.getContext('2d');
    const grab = document.createElement('canvas');

    function setStatus(s, sub) { state.status = s; if (sub !== undefined) state.sub = sub; stEl.textContent = s; subEl.textContent = state.sub; }
    function drawSteps() { stepsEl.innerHTML = state.steps.map((_, i) => `<i class="${i < state.stepIdx ? 'on' : i === state.stepIdx ? 'cur' : ''}"></i>`).join(''); }

    function stop() {
      state.stopped = true; cancelAnimationFrame(state.raf);
      if (state.stream) state.stream.getTracks().forEach((t) => t.stop());
    }
    function capture(maxW = 640, q = 0.88) {
      const w = video.videoWidth, h = video.videoHeight; if (!w) return null;
      const s = Math.min(1, maxW / w); grab.width = Math.round(w * s); grab.height = Math.round(h * s);
      grab.getContext('2d').drawImage(video, 0, 0, grab.width, grab.height);
      return grab.toDataURL('image/jpeg', q);
    }

    // ---------- overlay animation: frame brackets, scan line, face box ----------
    function draw(t) {
      if (state.stopped) return;
      const r = cam.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
      if (cv.width !== Math.round(r.width * dpr)) { cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr); }
      const W = cv.width, H = cv.height; ctx.clearRect(0, 0, W, H);
      const ok = ['Identity Verified', 'Attendance Recorded Successfully'].includes(state.status), bad = /Not Recognized|Failed/.test(state.status);
      const col = bad ? '#ff5d6c' : '#34d27b';
      const fw = Math.min(W, H) * 0.74, fh = fw * 1.12, fx = (W - fw) / 2, fy = (H - fh) / 2 - H * 0.03, L = fw * 0.16;
      ctx.lineWidth = 4 * dpr; ctx.strokeStyle = col; ctx.shadowColor = col; ctx.shadowBlur = 16 * dpr; ctx.lineCap = 'round';
      [[fx, fy, 1, 1], [fx + fw, fy, -1, 1], [fx, fy + fh, 1, -1], [fx + fw, fy + fh, -1, -1]].forEach(([x, y, dx, dy]) => { ctx.beginPath(); ctx.moveTo(x, y + dy * L); ctx.lineTo(x, y); ctx.lineTo(x + dx * L, y); ctx.stroke(); });
      ctx.shadowBlur = 0;
      if (!ok && !bad && state.phase !== 'init') {
        const p = ((t - state.t0) / 1800) % 1, y = fy + fh * (p < 0.5 ? p * 2 : 2 - p * 2);
        const g = ctx.createLinearGradient(0, y - 30 * dpr, 0, y + 6 * dpr); g.addColorStop(0, 'rgba(52,210,123,0)'); g.addColorStop(1, 'rgba(52,210,123,.55)');
        ctx.fillStyle = g; ctx.fillRect(fx + 6 * dpr, y - 30 * dpr, fw - 12 * dpr, 36 * dpr);
        ctx.fillStyle = '#7bf2b2'; ctx.fillRect(fx + 6 * dpr, y, fw - 12 * dpr, 2 * dpr);
      }
      if (state.box) { // mirrored to match the mirrored preview
        const [bx, by, bw, bh] = state.box, x = (1 - bx - bw) * W, y = by * H;
        ctx.strokeStyle = ok ? '#34d27b' : 'rgba(255,255,255,.75)'; ctx.lineWidth = 2 * dpr; ctx.setLineDash([8 * dpr, 6 * dpr]); ctx.strokeRect(x, y, bw * W, bh * H); ctx.setLineDash([]);
        ctx.fillStyle = '#34d27b'; for (let i = 0; i < 12; i++) { ctx.globalAlpha = 0.35 + 0.65 * Math.abs(Math.sin(t / 400 + i)); ctx.beginPath(); ctx.arc(x + ((i * 53) % 100) / 100 * bw * W, y + ((i * 37) % 100) / 100 * bh * H, 2 * dpr, 0, 7); ctx.fill(); } ctx.globalAlpha = 1;
      }
      state.raf = requestAnimationFrame(draw);
    }

    async function analyze() {
      const img = capture(); if (!img) return null;
      try { const r = await CCE.api.post(EP.analyze, { image: img }); netFails = 0; return { img, r }; }
      catch (e) { if (['ENGINE_NOT_READY', 'DEVICE_UNAUTHORIZED', 'NETWORK_DENIED', 'NETWORK_NOT_CONFIGURED', 'AUTH'].includes(e.code) || ++netFails >= 6) throw e; return null; }
    }
    function fail(code, title, message, err) { setStatus(title, message); stop(); setTimeout(() => opt.onFail && opt.onFail({ code, title, message, data: err && err.body }), opt.failDelay ?? 900); }

    async function main() {
      try {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error('nomedia');
        const cc = opt.camera || {};
        const video0 = cc.device_id ? { deviceId: { exact: cc.device_id }, width: { ideal: cc.width || 1280 }, height: { ideal: cc.height || 720 } } : { facingMode: 'user', width: { ideal: cc.width || 960 }, height: { ideal: cc.height || 720 } };
        state.stream = await navigator.mediaDevices.getUserMedia({ video: video0, audio: false });
        state.stream.getVideoTracks().forEach((t) => t.addEventListener('ended', () => { if (!state.stopped) { opt.onCamera && opt.onCamera(false, 'The camera was disconnected.'); fail('CAMERA', 'Camera Disconnected', 'The camera was disconnected or stopped.'); } }));
      } catch (e) { opt.onCamera && opt.onCamera(false, cameraError(e)); return fail('CAMERA', 'Camera Unavailable', cameraError(e)); }
      opt.onCamera && opt.onCamera(true);
      video.srcObject = state.stream; await video.play().catch(() => {});
      for (let i = 0; i < 40 && !video.videoWidth; i++) await sleep(100);
      state.phase = 'position'; state.raf = requestAnimationFrame(draw);
      setStatus('Position Your Face', 'Centre your face inside the frame');

      // ----- phase 1: wait for a steady, well-placed face
      let steady = 0;
      while (!state.stopped && steady < 3) {
        let a; try { a = await analyze(); } catch (e) { return fail(e.code, 'Verification Failed', e.message); }
        if (state.stopped) return;
        if (!a) { await sleep(350); continue; }
        const r = a.r; state.box = r.box || null;
        if (r.status === 'FACE_DETECTED') { steady++; setStatus('Face Detected', 'Hold still...'); }
        else { steady = 0; const m = { NO_FACE: ['Position Your Face', 'No face found - look at the camera'], TOO_FAR: ['Position Your Face', 'Move closer'], POSITION: ['Position Your Face', 'Face the camera in good light'], MULTIPLE_FACES: ['Position Your Face', 'Only one person in view, please'] }[r.status] || ['Position Your Face', '']; setStatus(m[0], m[1]); if (r.status === 'NO_FACE') state.box = null; }
        await sleep(300);
      }
      if (state.stopped) return;

      // ----- phase 2: server-issued random liveness challenge
      let ch;
      try { ch = await EP.challenge(); }
      catch (e) { return fail(e.code, 'Verification Failed', e.message); }
      state.steps = ch.steps; state.phase = 'liveness'; const frames = [];
      for (let i = 0; i < ch.steps.length; i++) {
        state.stepIdx = i; drawSteps(); const pose = ch.steps[i], t0 = performance.now(); let hits = 0, got = null;
        setStatus('Liveness Check', ch.instructions[i]); subEl.dataset.pose = pose;
        while (!state.stopped && !got) {
          if (performance.now() - t0 > 20000) return fail('LIVENESS_TIMEOUT', 'Verification Failed', 'Liveness check timed out. Please try again.');
          let a; try { a = await analyze(); } catch (e) { return fail(e.code, 'Verification Failed', e.message); }
          if (state.stopped) return;
          if (!a) { await sleep(250); continue; }
          state.box = a.r.box || null;
          if (a.r.status === 'FACE_DETECTED' && POSE_OK[pose](a.r.yaw)) { hits++; } else hits = 0;
          if (hits >= 2 && performance.now() - t0 > 900) got = a.img;
          await sleep(220);
        }
        if (state.stopped) return;
        frames.push(got);
      }
      state.stepIdx = ch.steps.length; drawSteps();

      // ----- phase 3: server verification
      state.phase = 'verify'; setStatus('Verifying Identity', 'Comparing with your registered face...');
      try {
        const body = { challenge_id: ch.challenge_id, frames, user_id: opt.userId };
        const res = await EP.submit(body);
        setStatus('Identity Verified', opt.purpose === 'SCAN' ? 'Saving attendance...' : 'Saving secure template...');
        await sleep(700); setStatus(opt.purpose === 'SCAN' ? 'Attendance Recorded Successfully' : 'Identity Verified', ''); await sleep(500);
        stop(); opt.onSuccess && opt.onSuccess(res);
      } catch (e) {
        const nr = e.code === 'NOT_RECOGNIZED';
        const known = ['ALREADY_COMPLETE', 'TOO_SOON', 'DAY_LOCKED', 'DUPLICATE_FACE'].includes(e.code);
        fail(e.code, nr ? 'Face Not Recognized' : known ? 'Attendance Not Recorded' : 'Verification Failed', e.message, e);
      }
    }
    main();
    return { stop };
  }

  CCE.runFaceFlow = runFaceFlow;
})();
