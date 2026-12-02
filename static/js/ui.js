/* C.C.E UI toolkit: auto-escaping templates, icons, modal/toast, tables, charts */
(function () {
  'use strict';
  const CCE = (window.CCE = window.CCE || {});

  // ---------- auto-escaping html template ----------
  class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
  const raw = (s) => new Raw(String(s));
  const escMap = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => escMap[c]);
  const part = (v) => (v instanceof Raw ? v.s : Array.isArray(v) ? v.map(part).join('') : v === false || v == null ? '' : esc(v));
  const html = (s, ...v) => raw(s.reduce((a, str, i) => a + str + (i < v.length ? part(v[i]) : ''), ''));
  const $ = (sel, el = document) => (el ? el.querySelector(sel) : null);
  const $$ = (sel, el = document) => (el ? Array.from(el.querySelectorAll(sel)) : []);
  const mount = (el, r) => { if (!el) return el; el.innerHTML = r instanceof Raw ? r.s : esc(r); return el; };

  // ---------- icons (stroke icons, drawn inside 3D tiles) ----------
  const P = {
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>',
    eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>', eyeoff: '<path d="M17.9 17.9A10.9 10.9 0 0 1 12 20C5 20 1 12 1 12a18.5 18.5 0 0 1 5.1-5.9M9.9 4.2A9.1 9.1 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.2 3.2M1 1l22 22"/><path d="M14.1 14.1a3 3 0 1 1-4.2-4.2"/>',
    arrow: '<path d="M5 12h14M12 5l7 7-7 7"/>', back: '<path d="M19 12H5M12 19l-7-7 7-7"/>', monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
    leave: '<path d="M17 8c-4-5-12-3-12 5 0 3 2 5 5 5 6 0 9-6 7-10z"/><path d="M5 21c1-5 4-8 9-10"/>', fix: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>', refresh: '<path d="M23 4v6h-6M1 20v-6h6"/><path d="M3.5 9a9 9 0 0 1 15-3.4L23 10M1 14l4.5 4.4A9 9 0 0 0 20.5 15"/>',
    shift: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>', camera: '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
    server: '<rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><path d="M6 7h.01M6 17h.01"/>', db: '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.7-4 3-9 3s-9-1.3-9-3M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
    check: '<path d="M20 6 9 17l-5-5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
    clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>', alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/>',
    work: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
    out: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    pct: '<path d="M19 5 5 19"/><circle cx="6.5" cy="6.5" r="2.5"/><circle cx="17.5" cy="17.5" r="2.5"/>',
    home: '<path d="M3 11 12 3l9 8v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/>',
    face: '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M9 10v1M15 10v1M12 10v4h-1M9 16c1.6 1.3 4.4 1.3 6 0"/>',
    cal: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    user: '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0"/>',
    chart: '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 5-6"/>',
    doc: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h8"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    log: '<path d="M4 6h16M4 12h16M4 18h10"/>', building: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>', plus: '<path d="M12 5v14M5 12h14"/>',
    edit: '<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>', download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3"/>',
    key: '<circle cx="7.5" cy="15.5" r="4.5"/><path d="m10.7 12.3 9.3-9.3M17 6l3 3"/>', trash: '<path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>',
    print: '<path d="M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
    lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  };
  const icon = (n) => raw(`<svg viewBox="0 0 24 24" aria-hidden="true">${P[n] || ''}</svg>`);
  const tile = (n, c = '') => html`<div class="ico3d ${c}">${icon(n)}</div>`;

  // ---------- formatting ----------
  const mins = (m) => { m = Math.round(m || 0); return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`; };
  const STATUS_LABEL = { NOT_YET: 'Not yet in',  PRESENT: 'Present', LATE: 'Late', ABSENT: 'Absent', ON_LEAVE: 'On leave', MISSING_CHECKOUT: 'Missing check-out', NOT_YET: 'Not yet in', UPCOMING: 'Upcoming', COMPLETED: 'Completed', CHECKED_IN: 'Checked in', NOT_CHECKED_IN: 'Not checked in' };
  const badge = (s) => html`<span class="badge b-${s}"><i class="dot"></i>${STATUS_LABEL[s] || s}</span>`;
  const tzOf = () => (CCE.settings && CCE.settings.timezone) || undefined;
  const fmtDT = (iso, opt) => { if (!iso) return '-'; try { return new Intl.DateTimeFormat(CCE.locale ? CCE.locale() : undefined, { timeZone: tzOf(), ...(opt || { dateStyle: 'medium', timeStyle: 'short' }) }).format(new Date(iso)); } catch { return iso; } };
  const initials = (n) => String(n || '?').split(/\s+/).slice(0, 2).map((x) => x[0]).join('').toUpperCase();
  const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: tzOf() }).format(new Date(CCE.now ? CCE.now() : Date.now()));

  // ---------- toast ----------
  function toast(msg, bad) {
    const el = document.createElement('div');
    el.className = 'toast' + (bad ? ' bad' : '');
    el.textContent = msg;
    $('#toasts').appendChild(el);
    setTimeout(() => el.remove(), bad ? 6000 : 3500);
  }

  // ---------- modal ----------
  function modal(inner, opts = {}) {
    const root = $('#modal-root');
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    const box = document.createElement('div');
    box.className = 'card modal' + (opts.wide ? ' wide' : '');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    mount(box, inner);
    bg.appendChild(box); root.appendChild(bg);
    const close = (v) => { bg.remove(); document.removeEventListener('keydown', onKey); if (opts.onClose) opts.onClose(v); };
    const onKey = (e) => { if (e.key === 'Escape' && !opts.sticky) close(); };
    document.addEventListener('keydown', onKey);
    bg.addEventListener('mousedown', (e) => { if (e.target === bg && !opts.sticky) close(); });
    $$('[data-close]', box).forEach((b) => b.addEventListener('click', () => close()));
    return { box, close };
  }

  function fieldHTML(f) {
    const id = 'f_' + f.name;
    const req = f.required ? 'required' : '';
    let ctl;
    if (f.type === 'select') ctl = html`<select class="in" id="${id}" name="${f.name}" ${raw(req)}>${(f.options || []).map((o) => html`<option value="${o.value}" ${raw(String(o.value) === String(f.value ?? '') ? 'selected' : '')}>${o.label}</option>`)}</select>`;
    else if (f.type === 'textarea') ctl = html`<textarea class="in" id="${id}" name="${f.name}" rows="3" ${raw(req)} placeholder="${f.placeholder || ''}">${f.value ?? ''}</textarea>`;
    else if (f.type === 'checkbox') return html`<label class="check field"><input type="checkbox" name="${f.name}" ${raw(f.value ? 'checked' : '')}><span>${f.label}</span></label>`;
    else if (f.type === 'checks') ctl = html`<div class="row wrap">${(f.options || []).map((o) => html`<label class="check"><input type="checkbox" name="${f.name}" value="${o.value}" ${raw((f.value || []).includes(o.value) ? 'checked' : '')}>${o.label}</label>`)}</div>`;
    else ctl = html`<input class="in" id="${id}" name="${f.name}" type="${f.type || 'text'}" value="${f.value ?? ''}" ${raw(req)} ${raw(f.disabled ? 'disabled' : '')} placeholder="${f.placeholder || ''}" autocomplete="${f.autocomplete || 'off'}" ${raw(f.pattern ? `pattern="${esc(f.pattern)}"` : '')} ${raw(f.max ? `maxlength="${+f.max}"` : '')} ${raw(f.accept ? `accept="${esc(f.accept)}"` : '')} ${raw(f.min ? `min="${esc(f.min)}"` : '')}>`;
    return html`<div class="field"><label for="${id}">${f.label}${f.required ? ' *' : ''}</label>${ctl}${f.hint ? html`<div class="small muted">${f.hint}</div>` : ''}</div>`;
  }

  function readForm(form, fields) {
    const out = {};
    for (const f of fields) {
      if (f.type === 'file') out[f.name] = form.elements[f.name].files[0] || null;
      else if (f.type === 'checkbox') out[f.name] = form.elements[f.name].checked;
      else if (f.type === 'checks') out[f.name] = $$(`[name="${f.name}"]:checked`, form).map((x) => +x.value);
      else { const v = form.elements[f.name].value; out[f.name] = f.type === 'number' ? (v === '' ? null : Number(v)) : v; }
    }
    return out;
  }

  function formModal({ title, intro, fields, submit = 'Save', onSubmit, danger }) {
    const m = modal(html`<form novalidate><h2 style="margin-bottom:6px">${title}</h2>${intro ? html`<p class="muted small" style="margin-top:0">${intro}</p>` : ''}
      <div class="err hidden" role="alert"></div>${fields.map(fieldHTML)}
      <div class="row" style="justify-content:flex-end;margin-top:8px"><button type="button" class="btn ghost" data-close>Cancel</button>
      <button class="btn ${danger ? 'danger' : ''}" type="submit">${submit}</button></div></form>`);
    const form = $('form', m.box), errEl = $('.err', m.box);
    const first = form.querySelector('input,select,textarea'); if (first) first.focus();
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!form.checkValidity()) { form.reportValidity(); return; }
      const btn = $('button[type=submit]', form); btn.disabled = true; errEl.classList.add('hidden');
      try { await onSubmit(readForm(form, fields), m); m.close(); }
      catch (ex) { errEl.textContent = ex.message || 'Failed'; errEl.classList.remove('hidden'); btn.disabled = false; }
    });
    return m;
  }

  function confirmBox(title, text, okLabel = 'Confirm', danger = true) {
    return new Promise((res) => {
      const m = modal(html`<h2>${title}</h2><p class="muted">${text}</p><div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>Cancel</button><button class="btn ${danger ? 'danger' : ''}" id="ok">${okLabel}</button></div>`, { onClose: (v) => res(!!v) });
      $('#ok', m.box).addEventListener('click', () => m.close(true));
    });
  }

  // ---------- 3D tilt ----------
  function tilt(root = document) {
    $$('.tilt', root).forEach((el) => {
      if (el._t) return; el._t = 1;
      el.addEventListener('pointermove', (e) => {
        if (e.pointerType === 'touch') return;
        const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
        el.style.setProperty('--ry', ((x - 0.5) * 7).toFixed(2) + 'deg'); el.style.setProperty('--rx', ((0.5 - y) * 7).toFixed(2) + 'deg');
        el.style.setProperty('--mx', x * 100 + '%'); el.style.setProperty('--my', y * 100 + '%'); el.style.setProperty('--glow', 1);
      });
      el.addEventListener('pointerleave', () => { el.style.setProperty('--rx', '0deg'); el.style.setProperty('--ry', '0deg'); el.style.setProperty('--glow', 0); });
    });
  }

  // ---------- data table: search, sort, paging ----------
  function dataTable(host, { columns, rows, pageSize = 15, onRow, empty = 'No records', cards = true }) {
    if (!host) return;
    let sortKey = null, asc = true, page = 0;
    const draw = () => {
      let data = rows.slice();
      if (sortKey != null) {
        const c = columns[sortKey];
        const val = (r) => (c.sort ? c.sort(r) : r[c.key]);
        data.sort((a, b) => { const x = val(a), y = val(b); return (x == null ? 1 : y == null ? -1 : x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1); });
      }
      const pages = Math.max(1, Math.ceil(data.length / pageSize)); page = Math.min(page, pages - 1);
      const slice = data.slice(page * pageSize, page * pageSize + pageSize);
      mount(host, html`<div class="tscroll"><table class="tbl ${cards ? 'cards' : ''}"><thead><tr>${columns.map((c, i) => html`<th data-i="${i}" class="${sortKey === i ? 'sorted ' + (asc ? 'asc' : '') : ''}">${c.label}</th>`)}</tr></thead>
        <tbody>${slice.length ? slice.map((r, ri) => html`<tr class="${onRow ? 'click' : ''}" data-r="${page * pageSize + ri}">${columns.map((c) => html`<td data-l="${c.label}">${c.render ? c.render(r) : r[c.key] ?? '-'}</td>`)}</tr>`) : html`<tr><td colspan="${columns.length}" class="empty">${empty}</td></tr>`}</tbody></table></div>
        ${data.length > pageSize ? html`<div class="pager"><span>${data.length} records</span><button class="btn ghost sm" data-p="-1">Prev</button><span>${page + 1} / ${pages}</span><button class="btn ghost sm" data-p="1">Next</button></div>` : ''}`);
      $$('th', host).forEach((th) => th.addEventListener('click', () => { const i = +th.dataset.i; if (sortKey === i) asc = !asc; else { sortKey = i; asc = true; } draw(); }));
      $$('[data-p]', host).forEach((b) => b.addEventListener('click', () => { page = Math.max(0, page + +b.dataset.p); draw(); }));
      if (onRow) $$('tbody tr[data-r]', host).forEach((tr) => tr.addEventListener('click', (e) => { if (e.target.closest('button,a,input,select')) return; onRow(data[+tr.dataset.r]); }));
    };
    draw();
  }

  // ---------- charts (SVG, with tooltips) ----------
  const COL = { green: '#34d27b', deep: '#1f8f4e', amber: '#f5b942', red: '#ff5d6c', silver: '#c5cdc8', blue: '#5aa9ff' };
  function tipper(host) {
    const tip = document.createElement('div'); tip.className = 'tip'; tip.style.display = 'none'; host.appendChild(tip);
    return { show(x, y, h) { tip.innerHTML = h; tip.style.display = 'block'; tip.style.left = x + 'px'; tip.style.top = y + 'px'; }, hide() { tip.style.display = 'none'; } };
  }
  const niceTop = (v) => (v <= 4 ? 4 : Math.ceil(v / 4) * 4);
  function axes(W, H, m, max, ticks = 4, fmt = (v) => v) {
    let s = '';
    for (let i = 0; i <= ticks; i++) { const y = m.t + (H - m.t - m.b) * (1 - i / ticks); s += `<line class="ax" x1="${m.l}" x2="${W - m.r}" y1="${y}" y2="${y}"/><text x="${m.l - 8}" y="${y + 4}" text-anchor="end">${esc(fmt(Math.round(max * i / ticks * 10) / 10))}</text>`; }
    return s;
  }
  function legend(series) { return `<div class="legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join('')}</div>`; }

  function barChart(host, { labels, series, stacked = false, max, fmt, height = 240 }) {
    if (!host) return; host.classList.add('chart'); const W = 640, H = height, m = { l: 38, r: 10, t: 12, b: 28 };
    const tot = labels.map((_, i) => series.reduce((a, s) => a + (s.values[i] || 0), 0));
    const top = max || niceTop(Math.max(1, ...(stacked ? tot : series.flatMap((s) => s.values))));
    const iw = (W - m.l - m.r) / Math.max(1, labels.length), ih = H - m.t - m.b;
    let bars = '';
    labels.forEach((l, i) => {
      const gw = iw * 0.66, x0 = m.l + i * iw + (iw - gw) / 2; let acc = 0;
      series.forEach((s, k) => {
        const v = s.values[i] || 0, h = (v / top) * ih;
        const bw = stacked ? gw : gw / series.length, x = stacked ? x0 : x0 + k * bw, y = stacked ? m.t + ih - ((acc + v) / top) * ih : m.t + ih - h;
        bars += `<rect x="${x}" y="${y}" width="${Math.max(2, bw - 2)}" height="${Math.max(0, h)}" rx="4" fill="${s.color}" opacity=".92"/>`; acc += v;
      });
      bars += `<rect data-i="${i}" x="${m.l + i * iw}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent"/><text x="${m.l + i * iw + iw / 2}" y="${H - 8}" text-anchor="middle">${esc(l)}</text>`;
    });
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}">${axes(W, H, m, top, 4, fmt)}${bars}</svg>${series.length > 1 ? legend(series) : ''}`;
    const t = tipper(host);
    $$('rect[data-i]', host).forEach((r) => {
      r.addEventListener('pointermove', (e) => { const i = +r.dataset.i, b = host.getBoundingClientRect(); t.show(e.clientX - b.left, e.clientY - b.top, `<b>${esc(labels[i])}</b><br>` + series.map((s) => `<span style="color:${s.color}">&#9632;</span> ${esc(s.name)}: <b>${esc(fmt ? fmt(s.values[i]) : s.values[i])}</b>`).join('<br>')); });
      r.addEventListener('pointerleave', t.hide);
    });
  }

  function lineChart(host, { labels, series, max, fmt, height = 240 }) {
    if (!host) return; host.classList.add('chart'); const W = 640, H = height, m = { l: 38, r: 14, t: 12, b: 28 };
    const top = max || niceTop(Math.max(1, ...series.flatMap((s) => s.values)));
    const iw = (W - m.l - m.r) / Math.max(1, labels.length - 1), ih = H - m.t - m.b;
    const X = (i) => m.l + (labels.length === 1 ? (W - m.l - m.r) / 2 : i * iw), Y = (v) => m.t + ih - (v / top) * ih;
    let g = '', defs = '';
    series.forEach((s, k) => {
      const pts = s.values.map((v, i) => `${X(i)},${Y(v)}`);
      defs += `<linearGradient id="lg${k}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${s.color}" stop-opacity=".35"/><stop offset="1" stop-color="${s.color}" stop-opacity="0"/></linearGradient>`;
      if (k === 0 && labels.length > 1) g += `<polygon points="${X(0)},${m.t + ih} ${pts.join(' ')} ${X(labels.length - 1)},${m.t + ih}" fill="url(#lg0)"/>`;
      g += `<polyline points="${pts.join(' ')}" fill="none" stroke="${s.color}" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round" style="filter:drop-shadow(0 4px 6px ${s.color}66)"/>`;
      s.values.forEach((v, i) => { g += `<circle cx="${X(i)}" cy="${Y(v)}" r="3.6" fill="var(--bg)" stroke="${s.color}" stroke-width="2"/>`; });
    });
    labels.forEach((l, i) => { g += `<rect data-i="${i}" x="${X(i) - iw / 2}" y="${m.t}" width="${iw || 40}" height="${ih}" fill="transparent"/><text x="${X(i)}" y="${H - 8}" text-anchor="middle">${esc(l)}</text>`; });
    host.innerHTML = `<svg viewBox="0 0 ${W} ${H}"><defs>${defs}</defs>${axes(W, H, m, top, 4, fmt)}${g}</svg>${series.length > 1 ? legend(series) : ''}`;
    const t = tipper(host);
    $$('rect[data-i]', host).forEach((r) => {
      r.addEventListener('pointermove', (e) => { const i = +r.dataset.i, b = host.getBoundingClientRect(); t.show(e.clientX - b.left, e.clientY - b.top, `<b>${esc(labels[i])}</b><br>` + series.map((s) => `<span style="color:${s.color}">&#9679;</span> ${esc(s.name)}: <b>${esc(fmt ? fmt(s.values[i]) : s.values[i])}</b>`).join('<br>')); });
      r.addEventListener('pointerleave', t.hide);
    });
  }

  function donut(host, { segments, center }) {
    if (!host) return; host.classList.add('chart'); const tot = segments.reduce((a, s) => a + s.value, 0), R = 70, C = 2 * Math.PI * R;
    let off = 0, arcs = '';
    segments.forEach((s) => { const len = tot ? (s.value / tot) * C : 0; arcs += `<circle r="${R}" cx="100" cy="100" fill="none" stroke="${s.color}" stroke-width="26" stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-off}" transform="rotate(-90 100 100)" style="filter:drop-shadow(0 4px 6px ${s.color}55)"><title>${esc(s.name)}: ${s.value}</title></circle>`; off += len; });
    host.innerHTML = `<svg viewBox="0 0 200 200" style="max-width:240px;margin:auto"><circle r="${R}" cx="100" cy="100" fill="none" stroke="var(--line)" stroke-width="26"/>${arcs}<text x="100" y="104" text-anchor="middle" style="font-size:26px;font-weight:700;fill:#eaf1ec">${esc(center ?? tot)}</text></svg>${legend(segments.map((s) => ({ name: `${s.name} (${s.value})`, color: s.color })))}`;
  }

  function hbars(host, items, suffix = '%') {
    if (!host) return;
    host.innerHTML = items.length ? items.map((i) => `<div class="hb"><span title="${esc(i.label)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(i.label)}</span><div class="track"><div class="fill" style="width:0" data-w="${Math.max(0, Math.min(100, i.value))}"></div></div><b>${esc(i.value)}${suffix}</b></div>`).join('') : '<div class="empty">No data yet</div>';
    requestAnimationFrame(() => $$('.fill', host).forEach((f) => (f.style.width = f.dataset.w + '%')));
  }

  const readFile = (file, maxMB = 3) => new Promise((res, rej) => {
    if (!file) return res(null);
    if (file.size > maxMB * 1024 * 1024) return rej(new Error('Attachment is larger than ' + maxMB + ' MB'));
    if (!/^(image\/(jpeg|png)|application\/pdf)$/.test(file.type)) return rej(new Error('Attachment must be a JPEG, PNG or PDF file'));
    const r = new FileReader(); r.onload = () => res({ name: file.name, data: r.result }); r.onerror = () => rej(new Error('Could not read the file')); r.readAsDataURL(file);
  });
  Object.assign(CCE, { readFile, raw, esc, html, $, $$, mount, icon, tile, mins, badge, fmtDT, initials, toast, modal, formModal, confirmBox, tilt, dataTable, barChart, lineChart, donut, hbars, COL, today, STATUS_LABEL });
})();
