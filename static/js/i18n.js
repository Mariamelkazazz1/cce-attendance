/* Language (English / Arabic with RTL), theme (dark / light) and the DOM translator.
   Strings are written in English in the views; the translator swaps them for Arabic using the dictionary in i18n-ar.js.
   Original English is remembered per node so switching back is exact. Missing strings are logged to CCE.untranslated. */
(function () {
  'use strict';
  const CCE = (window.CCE = window.CCE || {});
  const KEY_L = 'cce.lang', KEY_T = 'cce.theme';
  const store = {
    get(k) { try { return localStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch {} },
  };
  CCE.lang = store.get(KEY_L) === 'ar' ? 'ar' : (store.get(KEY_L) === 'en' ? 'en' : ((navigator.language || '').toLowerCase().startsWith('ar') ? 'ar' : 'en'));
  CCE.theme = store.get(KEY_T) || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  CCE.untranslated = new Set();
  CCE.dict = CCE.dict || {};     // exact: English -> Arabic (filled by i18n-ar.js)
  CCE.patterns = CCE.patterns || []; // [RegExp, (…groups) => Arabic]
  CCE.locale = () => (CCE.lang === 'ar' ? 'ar-EG-u-nu-latn' : 'en-GB');

  const norm = (s) => s.replace(/\s+/g, ' ').trim();
  const hasLetters = (s) => /[A-Za-z]{2,}/.test(s);

  /** t('English text') -> Arabic when the language is Arabic. */
  CCE.t = function (s) {
    if (CCE.lang !== 'ar' || s == null) return s;
    const k = norm(String(s));
    if (!k) return s;
    if (Object.prototype.hasOwnProperty.call(CCE.dict, k)) return CCE.dict[k];
    for (const [re, fn] of CCE.patterns) { const m = k.match(re); if (m) return fn(...m.slice(1)); }
    if (hasLetters(k)) CCE.untranslated.add(k);
    return s;
  };

  const orig = new WeakMap();        // node -> {text|attr: english}
  const ATTRS = ['placeholder', 'title', 'aria-label', 'alt'];
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE']);
  let busy = false;

  function textNode(n) {
    const p = n.parentNode;
    if (!p || SKIP.has(p.nodeName) || (p.closest && p.closest('[data-notr]'))) return;
    let rec = orig.get(n);
    const cur = n.nodeValue;
    if (rec && rec.out === cur) { /* unchanged since we wrote it */ }
    else rec = { en: cur, out: cur };
    if (!cur.trim()) { orig.set(n, rec); return; }
    const lead = rec.en.match(/^\s*/)[0], trail = rec.en.match(/\s*$/)[0];
    const out = CCE.lang === 'ar' ? lead + CCE.t(rec.en) + trail : rec.en;
    rec.out = out; orig.set(n, rec);
    if (n.nodeValue !== out) n.nodeValue = out;
  }
  function attrs(el) {
    if (el.closest && el.closest('[data-notr]')) return;
    let rec = orig.get(el) || {};
    for (const a of ATTRS) {
      if (!el.hasAttribute(a)) continue;
      const cur = el.getAttribute(a);
      const r = rec[a];
      const en = r && r.out === cur ? r.en : cur;
      const out = CCE.lang === 'ar' ? CCE.t(en) : en;
      rec[a] = { en, out };
      if (cur !== out) el.setAttribute(a, out);
    }
    if (el.tagName === 'INPUT' && (el.type === 'button' || el.type === 'submit') && el.value) {
      const r = rec.value, cur = el.value, en = r && r.out === cur ? r.en : cur, out = CCE.lang === 'ar' ? CCE.t(en) : en;
      rec.value = { en, out }; if (cur !== out) el.value = out;
    }
    orig.set(el, rec);
  }
  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) return textNode(root);
    if (root.nodeType !== 1 || SKIP.has(root.nodeName)) return;
    attrs(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n;
    while ((n = w.nextNode())) {
      if (n.nodeType === 3) textNode(n);
      else if (!SKIP.has(n.nodeName)) attrs(n);
    }
  }
  CCE.translate = (root) => { busy = true; try { walk(root || document.body); document.title = CCE.lang === 'ar' ? CCE.t(CCE._title || 'C.C.E - Cooperative Consulting Engineers') : (CCE._title || document.title); } finally { busy = false; } };

  const mo = new MutationObserver((muts) => {
    if (busy) return;
    busy = true;
    try {
      for (const m of muts) {
        if (m.type === 'characterData') textNode(m.target);
        else if (m.type === 'attributes') attrs(m.target);
        else m.addedNodes.forEach((n) => walk(n));
      }
    } finally { busy = false; }
  });

  function apply() {
    const h = document.documentElement;
    h.lang = CCE.lang; h.dir = CCE.lang === 'ar' ? 'rtl' : 'ltr';
    h.dataset.theme = CCE.theme;
    const m = document.querySelector('meta[name=theme-color]'); if (m) m.content = CCE.theme === 'light' ? '#eef2f0' : '#101820';
  }
  CCE.setLang = (l) => { CCE.lang = l === 'ar' ? 'ar' : 'en'; store.set(KEY_L, CCE.lang); apply(); CCE.translate(document.body); CCE.emit && CCE.emit('lang', CCE.lang); };
  CCE.setTheme = (t) => { CCE.theme = t === 'light' ? 'light' : 'dark'; store.set(KEY_T, CCE.theme); apply(); CCE.emit && CCE.emit('theme', CCE.theme); };

  /** Toggle buttons used on every screen. Wired by delegation, so they work after any re-render. */
  CCE.prefsBarHTML = () => {
    const sun = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
    const moon = '<svg viewBox="0 0 24 24"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
    const globe = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/></svg>';
    return `<div class="prefs-bar" data-notr-btn><button type="button" data-act="theme" aria-label="${CCE.t('Switch theme')}" title="${CCE.t('Switch theme')}">${CCE.theme === 'light' ? moon : sun}</button>` +
      `<button type="button" data-act="lang" aria-label="Language" title="Language">${globe}<span data-notr>${CCE.lang === 'ar' ? 'English' : 'العربية'}</span></button></div>`;
  };
  document.addEventListener('click', (e) => {
    const b = e.target.closest('.prefs-bar [data-act]'); if (!b) return;
    if (b.dataset.act === 'theme') CCE.setTheme(CCE.theme === 'light' ? 'dark' : 'light');
    else CCE.setLang(CCE.lang === 'ar' ? 'en' : 'ar');
    document.querySelectorAll('.prefs-bar').forEach((bar) => { bar.outerHTML = CCE.prefsBarHTML(); });
    CCE.translate(document.body);
  });

  // minimal event bus shared by all modules
  const subs = {};
  CCE.on = (ev, fn) => { (subs[ev] = subs[ev] || new Set()).add(fn); return () => subs[ev].delete(fn); };
  CCE.emit = (ev, d) => (subs[ev] || []).forEach((f) => { try { f(d); } catch (e) { console.error(e); } });

  CCE.i18nStart = () => {
    CCE._title = document.title; apply();
    mo.observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    CCE.translate(document.body);
  };
  apply();
})();
