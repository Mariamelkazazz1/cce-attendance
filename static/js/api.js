/* API client */
(function () {
  'use strict';
  const CCE = window.CCE;
  CCE.csrf = null;
  CCE.timeOffset = 0; // server - client, ms
  CCE.now = () => Date.now() + CCE.timeOffset;
  CCE.onAuthLost = null;

  async function api(method, url, body) {
    const opt = { method, credentials: 'same-origin', headers: {} };
    if (CCE.csrf && method !== 'GET') opt.headers['X-CSRF-Token'] = CCE.csrf;
    if (url.startsWith('/api/station/') && method !== 'GET') opt.headers['X-Station'] = '1';
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(url, opt); } catch (e) { throw Object.assign(new Error('Cannot reach the server. Check your connection.'), { code: 'NETWORK' }); }
    const ct = res.headers.get('content-type') || '';
    if (!ct.includes('json')) { if (res.ok) return res; throw Object.assign(new Error('Unexpected server response'), { code: 'SERVER', status: res.status }); }
    const data = await res.json();
    if (!res.ok) {
      const e = data.error || { code: 'ERR', message: 'Request failed' };
      if (res.status === 401 && e.code === 'AUTH' && CCE.onAuthLost && url !== '/api/me') CCE.onAuthLost();
      throw Object.assign(new Error(e.message), { code: e.code, status: res.status, data: data.error, body: data });
    }
    return data;
  }
  CCE.api = { get: (u) => api('GET', u), post: (u, b) => api('POST', u, b || {}), put: (u, b) => api('PUT', u, b || {}), patch: (u, b) => api('PATCH', u, b || {}), del: (u, b) => api('DELETE', u, b || {}) };
  CCE.qs = (o) => Object.entries(o).filter(([, v]) => v !== '' && v != null).map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&');
})();
