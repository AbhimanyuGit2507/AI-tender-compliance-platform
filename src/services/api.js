/**
 * BidKaro — Frontend API Client Service
 * Connects React UI to FastAPI backend with full JWT authentication,
 * Company Vault CRUD, real-time SSE streams, and PDF page rendering.
 */

const TOKEN_KEY = 'bidkaro_access_token';
const TENANT_KEY = 'bidkaro_tenant_id';

export class ApiError extends Error {
  constructor(status, code, message, detail) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }

  static from(status, body) {
    const detail = body?.detail;
    let message = '';
    let code = null;
    if (typeof detail === 'string') message = detail;
    else if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      message = detail.message || detail.msg || '';
      code = detail.code || null;
    } else if (Array.isArray(detail)) {
      message = detail.map((d) => d.msg).filter(Boolean).join('. ');
      code = 'validation_error';
    }
    if (!code) {
      code = { 400: 'bad_request', 401: 'unauthorized', 402: 'insufficient_credits', 403: 'forbidden', 404: 'not_found', 409: 'conflict', 413: 'too_large', 422: 'validation_error', 429: 'rate_limited', 503: 'unavailable' }[status] || 'server_error';
    }
    if (!message) {
      message = status >= 500 ? 'BidBharo had a problem handling this. Try again in a minute.' : `Request failed (${status}).`;
    }
    return new ApiError(status, code, message, detail ?? body);
  }
}

class ApiService {
  constructor() {
    this.token = localStorage.getItem(TOKEN_KEY) || null;
    this.tenantId = localStorage.getItem(TENANT_KEY) || null;
  }

  getToken() {
    return this.token || localStorage.getItem(TOKEN_KEY);
  }

  setToken(token) {
    this.token = token;
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  }

  setAuth(token, tenantId) {
    this.token = token;
    this.tenantId = tenantId;
    if (token) localStorage.setItem(TOKEN_KEY, token);
    if (tenantId) localStorage.setItem(TENANT_KEY, tenantId);
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('bidkaro:auth-changed'));
    }
  }

  /** Only this tab's copy, when another tab has saved a newer session since. */
  _renew(used, renewed) {
    if (this.getToken() !== used) return; // signed out or in another company since the request was sent
    if (localStorage.getItem(TOKEN_KEY) === used) this.setToken(renewed);
    else this.token = renewed;
  }

  clearAuth() {
    this.token = null;
    this.tenantId = null;
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(TENANT_KEY);
  }

  clearToken() {
    this.clearAuth();
  }

  isAuthenticated() {
    return !!this.getToken();
  }

  /** Revoke every session of this user on the server (all devices), then sign out here. */
  async logoutEverywhere() {
    try {
      await this.request('/api/auth/logout', { method: 'POST' });
    } finally {
      this.logout();
    }
  }

  logout() {
    this.clearAuth();
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('bidkaro:unauthorized'));
    }
  }

  _resolveUrl(endpoint) {
    const apiBase = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');
    return (endpoint.startsWith('http://') || endpoint.startsWith('https://') || !apiBase)
      ? endpoint
      : `${apiBase}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;
  }

  // Pauses (ms) before retrying a GET that failed because the API is asleep or restarting (free hosting wakes in
  // 30-60 s, and a restart answers 502/503 without CORS headers). Empty under test; POST/PUT/DELETE never retry.
  wakeRetryDelays = import.meta.env.MODE === 'test' ? [] : [2000, 5000, 10000, 20000];

  /** A 503 with an error code comes from the running app (for example feed_not_connected): waiting won't change it. */
  async _isOwnAnswer(response) {
    try {
      return Boolean((await response.clone().json())?.detail?.code);
    } catch {
      return false;
    }
  }

  async _fetchWithWakeRetry(url, init) {
    const method = (init.method || 'GET').toUpperCase();
    const delays = method === 'GET' || method === 'HEAD' ? this.wakeRetryDelays : [];
    const announce = (waking) => {
      if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('bidbharo:server-waking', { detail: { waking } }));
    };
    let waking = false;
    try {
      for (let attempt = 0; ; attempt += 1) {
        try {
          const response = await fetch(url, init);
          if (![502, 503, 504].includes(response.status) || attempt >= delays.length || await this._isOwnAnswer(response)) return response;
        } catch (err) {
          if (attempt >= delays.length) throw err;
        }
        if (!waking) { waking = true; announce(true); }
        await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
      }
    } finally {
      if (waking) announce(false);
    }
  }

  async request(endpoint, options = {}, isRetry = false) {
    const targetUrl = this._resolveUrl(endpoint);

    const headers = {
      ...(options.headers || {}),
    };

    const activeToken = this.getToken();
    if (activeToken && !headers['Authorization']) {
      headers['Authorization'] = `Bearer ${activeToken}`;
    }

    if (!(options.body instanceof FormData) && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }

    try {
      const response = await this._fetchWithWakeRetry(targetUrl, {
        ...options,
        headers,
      });

      // Sliding session: the API hands back a fresh token once the current one is past half its life.
      const renewed = response.headers?.get?.('X-Renewed-Token');
      if (renewed) this._renew(activeToken, renewed);

      if (!response.ok) {
        let body = null;
        try {
          body = await response.json();
        } catch (_) {}
        const err = ApiError.from(response.status, body);
        if (response.status === 401 && !endpoint.startsWith('/api/auth/') && this.getToken() === activeToken) {
          this.clearAuth();
          if (typeof window !== 'undefined') {
            if (['session_expired', 'token_expired'].includes(err.code)) sessionStorage.setItem('bidbharo_session_expired', '1');
            window.dispatchEvent(new CustomEvent('bidkaro:unauthorized'));
          }
        }
        if (typeof window !== 'undefined') {
          // stage_locked is also 402, but it means "not unlocked yet", not "out of credits".
          if (response.status === 402 && ['insufficient_credits', 'import_trial_used'].includes(err.code)) {
            window.dispatchEvent(new CustomEvent('bidbharo:insufficient-credits', { detail: err.detail }));
          }
          if (response.status === 403 && err.code === 'account_suspended') {
            window.dispatchEvent(new CustomEvent('bidbharo:suspended', { detail: err.detail }));
          }
        }
        throw err;
      }

      const contentType = response.headers.get('content-type');
      if (contentType && contentType.includes('application/json')) {
        return await response.json();
      }
      return response;
    } catch (err) {
      if (err instanceof ApiError) throw err;
      throw new ApiError(0, 'network_error', 'Could not reach BidBharo. Check your internet connection and try again.', null);
    }
  }

  // ── Authentication & Diagnostic Error Parsing ─────────────────────
  _parseAuthError(res, errJson, defaultMsg) {
    let msg = defaultMsg;
    let code = null;
    let suggestedMethod = null;
    let email = null;
    let meta = {};

    const detail = errJson?.detail;
    if (typeof detail === 'string') {
      msg = detail;
    } else if (typeof detail === 'object' && detail !== null) {
      msg = detail.message || detail.error || defaultMsg;
      code = detail.code || null;
      suggestedMethod = detail.suggested_method || null;
      email = detail.email || null;
      meta = detail;
    }

    const err = new Error(msg);
    err.code = code;
    err.suggestedMethod = suggestedMethod;
    err.email = email;
    err.status = res.status;
    err.meta = meta;
    return err;
  }

  /** Sign-in calls: a server that can't be reached gives a message a person can act on, not the browser's own error. */
  async _authFetch(endpoint, init) {
    try {
      return await fetch(this._resolveUrl(endpoint), init);
    } catch {
      throw new ApiError(0, 'network_error', 'Could not reach BidBharo. Check your internet connection and try again.', null);
    }
  }

  /** Start waking a sleeping server while the person is still typing their email. */
  wakeServer() {
    this._fetchWithWakeRetry(this._resolveUrl('/api/health'), { method: 'GET' }).catch(() => {});
  }

  async login(email, password) {
    const res = await this._authFetch('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Login failed');
    }
    const data = await res.json();
    this.setAuth(data.access_token, data.tenant_id);
    return data;
  }

  async register(companyName, name, email, password, gstin = null, marketingOptIn = false, tenderAlertsOptIn = true) {
    const res = await this._authFetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        company_name: companyName,
        name,
        email,
        password,
        gstin,
        marketing_opt_in: Boolean(marketingOptIn),
        tender_alerts_opt_in: Boolean(tenderAlertsOptIn),
      }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Registration failed');
    }
    const data = await res.json();
    this.setAuth(data.access_token, data.tenant_id);
    return data;
  }

  async sendOtp(email) {
    const res = await this._authFetch('/api/auth/otp/send', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Failed to dispatch verification code');
    }
    return await res.json();
  }

  async verifyOtp(email, otp, companyName = null, marketingOptIn = false, tenderAlertsOptIn = true) {
    const res = await this._authFetch('/api/auth/otp/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email,
        otp,
        company_name: companyName || undefined,
        marketing_opt_in: Boolean(marketingOptIn),
        tender_alerts_opt_in: Boolean(tenderAlertsOptIn),
      }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Invalid or expired verification code');
    }
    const data = await res.json();
    this.setAuth(data.access_token, data.tenant_id);
    return data;
  }

  async loginWithGoogle(credential, companyName = null, marketingOptIn = false, tenderAlertsOptIn = true) {
    const res = await this._authFetch('/api/auth/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        credential,
        company_name: companyName || undefined,
        marketing_opt_in: Boolean(marketingOptIn),
        tender_alerts_opt_in: Boolean(tenderAlertsOptIn),
      }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Google authentication failed');
    }
    const data = await res.json();
    this.setAuth(data.access_token, data.tenant_id);
    return data;
  }

  async forgotPassword(email) {
    const res = await this._authFetch('/api/auth/forgot-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Failed to send password reset code');
    }
    return await res.json();
  }

  async resetPassword(email, otp, newPassword) {
    const res = await this._authFetch('/api/auth/reset-password', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, otp, new_password: newPassword }),
    });
    if (!res.ok) {
      let errJson = null;
      try { errJson = await res.json(); } catch (_) {}
      throw this._parseAuthError(res, errJson, 'Failed to reset password');
    }
    return await res.json();
  }

  async migrateGuestSession(guestTenderId = null, anonSessionId = null) {
    return await this.request('/api/auth/migrate', {
      method: 'POST',
      body: JSON.stringify({
        guest_tender_id: guestTenderId,
        anon_session_id: anonSessionId,
      }),
    });
  }

  async subscribeNewsletter(email, name = null, company = null, source = 'landing_page') {
    const res = await fetch(this._resolveUrl('/api/newsletter/subscribe'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, name, company, source }),
    });
    if (!res.ok) {
      let msg = 'Failed to subscribe to newsletter';
      try {
        const err = await res.json();
        msg = err.detail || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return await res.json();
  }

  // `token` comes from the unsubscribe link in a newsletter email; an email address alone is refused.
  async unsubscribeNewsletter(token) {
    const res = await fetch(this._resolveUrl('/api/newsletter/unsubscribe'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    });
    if (!res.ok) {
      let msg = 'Failed to unsubscribe';
      try {
        const err = await res.json();
        msg = err.detail || msg;
      } catch (_) {}
      throw new Error(msg);
    }
    return await res.json();
  }

  async getAuditLogs(limit = 50, offset = 0, action = null) {
    let url = `/api/auth/audit-logs?limit=${limit}&offset=${offset}`;
    if (action) url += `&action=${encodeURIComponent(action)}`;
    return await this.request(url);
  }

  async getMe() {
    return await this.request('/api/auth/me');
  }

  // ── Health ────────────────────────────────────────────────────────
  async checkHealth() {
    try {
      return await this.request('/api/health');
    } catch {
      return { status: 'offline', service: 'BidKaro Local Preview' };
    }
  }

  // ── Company Vault CRUD ────────────────────────────────────────────
  async getCompanyVault() {
    return await this.request('/api/company/vault');
  }

  async updateCompanyVault(vaultData) {
    return await this.request('/api/company/vault', {
      method: 'PUT',
      body: JSON.stringify(vaultData),
    });
  }

  async addCompanyProject(projectData) {
    return await this.request('/api/company/projects', {
      method: 'POST',
      body: JSON.stringify(projectData),
    });
  }

  async changeCompanyProject(projectId, projectData) {
    return await this.request(`/api/company/projects/${projectId}`, { method: 'PUT', body: JSON.stringify(projectData) });
  }

  async deleteCompanyProject(projectId) {
    return await this.request(`/api/company/projects/${projectId}`, {
      method: 'DELETE',
    });
  }

  async addCompanyCertificate(certData) {
    return await this.request('/api/company/certificates', {
      method: 'POST',
      body: JSON.stringify(certData),
    });
  }

  async deleteCompanyCertificate(certId) {
    return await this.request(`/api/company/certificates/${certId}`, {
      method: 'DELETE',
    });
  }

  async listCompanyDocuments() {
    return await this.request('/api/company/documents');
  }

  /** docType 'auto': the server sorts the paper. `later`: it is read in the background. `replaceId`: the paper this one replaces. */
  async uploadCompanyDocument(file, category, docType, { later = false, replaceId } = {}) {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('category', category);
    formData.append('doc_type', docType);
    if (later) formData.append('later', 'true');
    if (replaceId) formData.append('replace', replaceId);

    return this.request('/api/company/documents', { method: 'POST', body: formData });
  }

  async changeCompanyDocumentKind(docId, docType) {
    return this.request(`/api/company/documents/${docId}`, { method: 'PATCH', body: JSON.stringify({ doc_type: docType }) });
  }

  async deleteCompanyDocument(docId) {
    return await this.request(`/api/company/documents/${docId}`, {
      method: 'DELETE',
    });
  }

  async getCompanyLetterhead() {
    return await this.request('/api/company/letterhead');
  }

  async updateCompanyLetterhead(config) {
    return await this.request('/api/company/letterhead', {
      method: 'PUT',
      body: JSON.stringify(config),
    });
  }

  async uploadLetterheadImage(file, position) {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('position', position);

    return this.request('/api/company/letterhead/upload', { method: 'POST', body: formData });
  }

  async getCompanyCredits() {
    return await this.request('/api/company/credits');
  }

  // ── Tenders & Upload ──────────────────────────────────────────────
  async uploadTender(files, tenderTitle = 'Untitled Tender', language = 'auto') {
    const formData = new FormData();
    formData.append('tender_title', tenderTitle);
    if (language !== 'auto') formData.append('language', language);
    for (const f of files) {
      formData.append('files', f);
    }
    return await this.request('/api/tenders/upload', {
      method: 'POST',
      body: formData,
    });
  }

  async setTenderLanguage(tenderId, action, language) {
    return await this.request(`/api/tenders/${tenderId}/language`, {
      method: 'POST',
      body: JSON.stringify({ action, language: language || null }),
    });
  }

  async listTenders() {
    return await this.request('/api/tenders');
  }

  async getTender(tenderId) {
    return await this.request(`/api/tenders/${tenderId}`);
  }

  async getTenderWork(tenderId) {
    return await this.request(`/api/tenders/${tenderId}/work`);
  }

  /** `language`: a code, to read it with language support this time (charged by the server). */
  async readTenderAgain(tenderId, language = null) {
    return await this.request(`/api/tenders/${tenderId}/process${language ? `?language=${language}` : ''}`, { method: 'POST' });
  }

  async getTenderDetail(tenderId) {
    return await this.getTender(tenderId);
  }

  async addTenderDocuments(tenderId, files, category = null) {
    const formData = new FormData();
    [...files].forEach((f) => formData.append('files', f));
    if (category) formData.append('category', category);
    return await this.request(`/api/tenders/${tenderId}/documents`, { method: 'POST', body: formData });
  }

  async updateTender(tenderId, patch) {
    return await this.request(`/api/tenders/${tenderId}`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    });
  }

  /** Page image needs the auth header, so fetch it as a blob and return an object URL (caller revokes). */
  async fetchPageImage(tenderId, pageNumber = 1, { highlightText, docId } = {}) {
    const params = new URLSearchParams();
    if (docId) params.set('doc_id', docId);
    if (highlightText) params.set('highlight_text', highlightText.slice(0, 200));
    const qs = params.toString();
    const res = await this.request(`/api/tenders/${tenderId}/pages/${pageNumber}/image${qs ? `?${qs}` : ''}`);
    const blob = await res.blob();
    return URL.createObjectURL(blob);
  }

  async _downloadBlob(endpoint, filename, options) {
    const res = await this.request(endpoint, options);
    if (!(res instanceof Response)) return res; // e.g. 202 {status: 'waiting'}: nothing to save yet
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return res;
  }

  async deleteTender(tenderId) {
    return await this.request(`/api/tenders/${tenderId}`, {
      method: 'DELETE',
    });
  }

  getTenderPageImageUrl(tenderId, pageNumber = 1, options = {}) {
    const apiBase = (import.meta.env.VITE_API_URL || '').replace(/\/+$/, '');
    let url = `${apiBase}/api/tenders/${tenderId}/pages/${pageNumber}/image`;
    const params = new URLSearchParams();
    if (options.highlightClause) params.set('highlight_clause', options.highlightClause);
    if (options.highlightText) params.set('highlight_text', options.highlightText);
    const qs = params.toString();
    return qs ? `${url}?${qs}` : url;
  }

  /**
   * Live progress over SSE using fetch, so the token goes in the Authorization header (never the URL).
   * The screens poll GET /api/tenders/{id} instead; this is for callers that want push updates.
   * Returns an unsubscribe function.
   */
  subscribeTenderStatus(tenderId, onProgress, onComplete, onError) {
    const ctrl = new AbortController();
    (async () => {
      try {
        const res = await fetch(this._resolveUrl(`/api/tenders/${tenderId}/status`), {
          headers: { Authorization: `Bearer ${this.getToken()}`, Accept: 'text/event-stream' },
          signal: ctrl.signal,
        });
        if (!res.ok || !res.body) throw ApiError.from(res.status, await res.json().catch(() => null));
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        let buf = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += value;
          let i;
          while ((i = buf.indexOf('\n\n')) >= 0) {
            const block = buf.slice(0, i);
            buf = buf.slice(i + 2);
            const data = block.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trim()).join('\n');
            if (!data) continue;
            let evt;
            try { evt = JSON.parse(data); } catch { continue; }
            onProgress?.(evt);
            if (evt.done) {
              ctrl.abort();
              if (evt.error) onError?.(new Error(evt.error)); else onComplete?.(evt);
              return;
            }
          }
        }
      } catch (err) {
        if (err?.name !== 'AbortError') onError?.(err);
      }
    })();
    return () => ctrl.abort();
  }

  connectTenderStatusSSE(tenderId, onMessage, onComplete, onError) {
    return this.subscribeTenderStatus(tenderId, onMessage, onComplete, onError);
  }

  // ── RAG / Copilot ─────────────────────────────────────────────────
  async queryRAG(tenderId, question, topK = 6, language = 'en') {
    return await this.request(`/api/rag/${tenderId}/query`, {
      method: 'POST',
      body: JSON.stringify({ question, top_k: topK, language }),
    });
  }

  async localizedResults(tenderId, part, language) {
    return await this.request(`/api/tenders/${tenderId}/localized`, {
      method: 'POST',
      body: JSON.stringify({ part, language }),
    });
  }

  async downloadPreBidDocx(tenderId) {
    const token = this.getToken();
    const res = await fetch(`${this.baseUrl}/api/compliance/${tenderId}/pre-bid-queries/export`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `PreBid_Queries_${String(tenderId).slice(0, 8)}.docx`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  // ── Compliance & Pre-Bid Queries ──────────────────────────────────
  async getComplianceMatrix(tenderId) {
    return await this.request(`/api/compliance/${tenderId}`);
  }

  /** withoutPapers: the user was told that the company details are empty and wants the check anyway. */
  async runComplianceCheck(tenderId, withoutPapers = false) {
    return await this.request(`/api/compliance/${tenderId}/check${withoutPapers ? '?without_papers=true' : ''}`, {
      method: 'POST',
    });
  }

  async getPreBidQueries(tenderId) {
    return await this.request(`/api/compliance/${tenderId}/pre-bid-queries`);
  }

  // ── BOQ ───────────────────────────────────────────────────────────
  async getBOQ(tenderId) {
    return await this.request(`/api/boq/${tenderId}`);
  }

  getBOQExportUrl(tenderId) {
    return `/api/boq/${tenderId}/export`;
  }

  // ── Corrigendum ───────────────────────────────────────────────────
  async getCorrigenda(tenderId) {
    return await this.request(`/api/corrigendum/${tenderId}`);
  }

  /** body: { change_ids, dismiss, values: { [changeId]: newValue } } */
  async applyCorrigendum(tenderId, body) {
    return await this.request(`/api/corrigendum/${tenderId}/apply`, {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  async answerCondition(tenderId, requirementId, answer) {
    return await this.request(`/api/compliance/${tenderId}/requirements/${requirementId}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ answer }),
    });
  }

  async whatIfEligibility(tenderId, numbers) {
    return await this.request(`/api/compliance/${tenderId}/what-if`, {
      method: 'POST',
      body: JSON.stringify(numbers),
    });
  }

  async listPendingFacts() {
    return await this.request('/api/company/pending');
  }

  async confirmPendingFact(id, fields = {}) {
    return await this.request(`/api/company/pending/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ fields }),
    });
  }

  async confirmPendingFacts(ids) {
    return await this.request('/api/company/pending/confirm-all', { method: 'POST', body: JSON.stringify({ ids }) });
  }

  async rejectPendingFact(id) {
    return await this.request(`/api/company/pending/${id}/reject`, { method: 'POST' });
  }

  // ── Company Facts (Legacy/Raw) ────────────────────────────────────
  async getCompanyFacts(category = null) {
    const q = category ? `?category=${category}` : '';
    return await this.request(`/api/company/facts${q}`);
  }

  async saveCompanyFact(fact) {
    return await this.request('/api/company/facts', {
      method: 'POST',
      body: JSON.stringify(fact),
    });
  }

  async uploadOldBid(file) {
    const formData = new FormData();
    formData.append('file', file);
    return await this.request('/api/company/upload-old-bid', {
      method: 'POST',
      body: formData,
    });
  }

  // ── Document Generation & Final Audit ─────────────────────────────
  async compileBid(tenderId, docType = 'all', customFields = {}, withoutPapers = false) {
    return await this.request(`/api/generation/${tenderId}/compile`, {
      method: 'POST',
      body: JSON.stringify({ doc_type: docType, custom_fields: customFields, without_papers: withoutPapers }),
    });
  }

  async compileDocument(tenderId, docType = 'cover_letter', customFields = {}) {
    return await this.compileBid(tenderId, docType, customFields);
  }

  async listGeneratedDocuments(tenderId) {
    return await this.request(`/api/generation/${tenderId}/documents`);
  }

  async runFinalAudit(tenderId) {
    return await this.request(`/api/generation/${tenderId}/audit`, {
      method: 'POST',
    });
  }

  getDownloadDocxUrl(tenderId, docId) {
    return `/api/generation/${tenderId}/download/${docId}`;
  }

  async downloadDocxFile(tenderId, docId, filename = 'bid_document.docx') {
    return this._downloadBlob(`/api/generation/${tenderId}/download/${docId}`, filename);
  }

  async downloadTenderBrief(tenderId, filename = 'BidBharo_tender_brief.docx') {
    return this._downloadBlob(`/api/tenders/${tenderId}/brief`, filename);
  }

  async downloadBOQFile(tenderId, filename = 'BOQ.xlsx') {
    return this._downloadBlob(`/api/boq/${tenderId}/export`, filename);
  }

  // ── Plans & Credits ───────────────────────────────────────────────
  async listPlans(languages = false) {
    return await this.request(languages ? '/api/plans?languages=true' : '/api/plans');
  }

  async sendConfirmCode() {
    return await this.request('/api/auth/email/send-code', { method: 'POST' });
  }

  async confirmEmail(otp) {
    return await this.request('/api/auth/email/confirm', { method: 'POST', body: JSON.stringify({ otp }) });
  }

  async getCredits() {
    return await this.request('/api/plans/credits');
  }

  async getLedger(page = 1, pageSize = 25) {
    return await this.request(`/api/plans/credits/ledger?page=${page}&page_size=${pageSize}`);
  }

  // ── Razorpay Payment Gateway ───────────────────────────────────────
  async getRazorpayConfig() {
    return await this.request('/api/plans/razorpay/config');
  }

  async createRazorpayOrder(planId) {
    return await this.request('/api/plans/razorpay/create-order', {
      method: 'POST',
      body: JSON.stringify({ plan_id: planId }),
    });
  }

  /** Asks Razorpay about orders we have no answer for: { credited, credit_balance }. */
  async checkOpenOrders() {
    return await this.request('/api/plans/razorpay/check-open', { method: 'POST' });
  }

  async verifyRazorpayPayment({ razorpay_order_id, razorpay_payment_id, razorpay_signature, plan_id }) {
    return await this.request('/api/plans/razorpay/verify-payment', {
      method: 'POST',
      body: JSON.stringify({
        razorpay_order_id,
        razorpay_payment_id,
        razorpay_signature,
        plan_id,
      }),
    });
  }

  async getTaxInvoiceDetails(invoiceNo) {
    return await this.request(`/api/plans/invoice/${encodeURIComponent(invoiceNo)}`);
  }

  // ── Live Tender Discovery & Instant Import ────────────────────────
  // filters: { q, state, category, source, closingWithinDays, minValue, maxValue, mse, sort, page, qualifiedOnly }
  async getDiscoveryFeed({ q, state, category, source, closingWithinDays, minValue, maxValue, mse, sort, page = 1, qualifiedOnly = false } = {}) {
    const params = new URLSearchParams();
    const set = (k, v) => { if (v !== undefined && v !== null && v !== '' && v !== 'all') params.set(k, String(v)); };
    set('q', q);
    set('state', state);
    set('category', category);
    set('source', source);
    set('closing_within_days', closingWithinDays);
    set('min_value', minValue);
    set('max_value', maxValue);
    if (mse) params.set('mse', 'true');
    set('sort', sort);
    set('page', page);
    if (qualifiedOnly) params.set('qualified_only', 'true');
    return await this.request(`/api/discovery/feed?${params.toString()}`);
  }

  async getPublicDiscoveryFeed({ q, state, category, closingWithinDays, minValue, maxValue, sort, page = 1 } = {}) {
    const params = new URLSearchParams();
    const set = (k, v) => { if (v !== undefined && v !== null && v !== '' && v !== 'all') params.set(k, String(v)); };
    set('q', q);
    set('state', state);
    set('category', category);
    set('closing_within_days', closingWithinDays);
    set('min_value', minValue);
    set('max_value', maxValue);
    set('sort', sort);
    set('page', page);
    return await this.request(`/api/discovery/public/feed?${params.toString()}`);
  }

  async getPublicDiscoveryTender(irn) {
    return await this.request(`/api/discovery/public/tender/${encodeURIComponent(irn)}`);
  }

  async getDiscoveryTender(irn) {
    return await this.request(`/api/discovery/tender/${encodeURIComponent(irn)}`);
  }

  /** One document of a live tender, or all of them as a zip when docId is null. */
  downloadTenderFile(irn, docId, filename, partial = false) {
    const file = docId == null ? `zip${partial ? '?partial=true' : ''}` : `${docId}/download`;
    return this._downloadBlob(`/api/discovery/tender/${encodeURIComponent(irn)}/documents/${file}`, filename, { method: 'POST' });
  }

  listUnlockedTenders() { return this.request('/api/discovery/unlocked'); }

  async importDiscoveryTender(externalId) {
    return await this.request(`/api/discovery/${externalId}/import`, {
      method: 'POST',
    });
  }

  // ── Saved searches, EMD/BG ledger, notifications (Phase 2) ─────────
  listSavedSearches() { return this.request('/api/alerts/searches'); }
  createSavedSearch(data) { return this.request('/api/alerts/searches', { method: 'POST', body: JSON.stringify(data) }); }
  updateSavedSearch(id, patch) { return this.request(`/api/alerts/searches/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }); }
  deleteSavedSearch(id) { return this.request(`/api/alerts/searches/${id}`, { method: 'DELETE' }); }
  getAlertIdeas() { return this.request('/api/alerts/ideas'); }
  previewAlert(filters) { return this.request('/api/alerts/preview', { method: 'POST', body: JSON.stringify({ filters }) }); }
  listWatches() { return this.request('/api/alerts/watches'); }
  followTender(irn) { return this.request(`/api/alerts/watches/${encodeURIComponent(irn)}`, { method: 'POST' }); }
  unfollowTender(irn) { return this.request(`/api/alerts/watches/${encodeURIComponent(irn)}`, { method: 'DELETE' }); }

  // ── What we send (backend/app/api/messages.py and admin_messages.py) ─────────
  getMessagePrefs() { return this.request('/api/messages/preferences'); }
  updateMessagePrefs(patch) { return this.request('/api/messages/preferences', { method: 'PATCH', body: JSON.stringify(patch) }); }
  getWhatsAppLink() { return this.request('/api/whatsapp/link', { method: 'POST' }); }
  adminMessages(path, method = 'GET', body) {
    return this.request(`/api/admin/comms/${path}`, body === undefined ? { method } : { method, body: JSON.stringify(body) });
  }

  listInstruments(params = {}) {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
    return this.request(`/api/instruments${qs ? `?${qs}` : ''}`);
  }
  getInstrumentSummary() { return this.request('/api/instruments/summary'); }
  createInstrument(data) { return this.request('/api/instruments', { method: 'POST', body: JSON.stringify(data) }); }
  updateInstrument(id, patch) { return this.request(`/api/instruments/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }); }
  deleteInstrument(id) { return this.request(`/api/instruments/${id}`, { method: 'DELETE' }); }

  listNotifications({ unread = false } = {}) { return this.request(`/api/notifications${unread ? '?unread=1' : ''}`); }
  markNotificationsRead(ids) { return this.request('/api/notifications/read', { method: 'POST', body: JSON.stringify(ids ? { ids } : {}) }); }

  // ── Onboarding ────────────────────────────────────────────────────
  async completeOnboarding() {
    return await this.request('/api/auth/me/onboarding', { method: 'PATCH' });
  }

  async updateProfile(data) {
    return await this.request('/api/auth/me/profile', {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  }

  // ── Guest Trial ───────────────────────────────────────────────────
  async getTrialStatus() {
    try {
      return await this.request('/api/trial/status');
    } catch {
      return { available: true, message: 'Check available' };
    }
  }

  async submitGuestTrial(file) {
    const formData = new FormData();
    formData.append('file', file);
    const res = await fetch('/api/trial/analyze', {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) {
      let msg = 'Analysis failed';
      let code = null;
      try {
        const err = await res.json();
        msg = err.detail?.message || err.detail || msg;
        code = err.detail?.code || null;
      } catch (_) {}
      const error = new Error(msg);
      error.code = code; // file_unreadable, ai_unavailable, analysis_failed
      error.isTrialExhausted = res.status === 429;
      throw error;
    }
    return await res.json();
  }

  // ── Admin Control Center APIs ─────────────────────────────────────
  async getAdminMetrics() {
    return await this.request('/api/admin/metrics');
  }

  async getAdminOps() {
    return await this.request('/api/admin/ops');
  }

  async getAdminLedgerReconciliation() {
    return await this.request('/api/admin/ledger/reconciliation');
  }

  async runAdminLedgerReconciliation() {
    return await this.request('/api/admin/ledger/reconciliation/run', {
      method: 'POST',
    });
  }

  async repairAdminTenantLedger(tenantId, reason, expectedDiff) {
    return await this.request(`/api/admin/tenants/${tenantId}/ledger-repair`, {
      method: 'POST',
      body: JSON.stringify({ reason, expected_diff: Number(expectedDiff) }),
    });
  }

  async getAdminNewsletter({ q = '', activeOnly = false, limit = 50, offset = 0 } = {}) {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (activeOnly) params.set('active_only', 'true');
    if (limit) params.set('limit', String(limit));
    if (offset) params.set('offset', String(offset));
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/admin/newsletter${qs}`);
  }

  async getAdminCostAnalytics({ granularity = 'day', days = 30 } = {}) {
    const params = new URLSearchParams({ granularity, days: String(days) });
    return await this.request(`/api/admin/cost-analytics?${params.toString()}`);
  }

  async getAdminTenants({ page = 1, limit = 25, search = '', filter = 'all' } = {}) {
    const params = new URLSearchParams();
    if (page) params.set('page', String(page));
    if (limit) params.set('limit', String(limit));
    if (search) params.set('q', search);
    if (filter && filter !== 'all') params.set('status_filter', filter);
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/admin/tenants${qs}`);
  }

  async getAdminTenantDossier(tenantId) {
    return await this.request(`/api/admin/tenants/${tenantId}`);
  }

  async grantAdminCredits(tenantId, delta, reason, idempotencyKey) {
    return await this.request(`/api/admin/tenants/${tenantId}/credits`, {
      method: 'POST',
      body: JSON.stringify({ delta: Number(delta), reason, idempotency_key: idempotencyKey }),
    });
  }

  async updateAdminTenantStatus(tenantId, isActive, reason = '') {
    return await this.request(`/api/admin/tenants/${tenantId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ is_active: Boolean(isActive), reason }),
    });
  }

  async updateAdminTenantPlan(tenantId, planTier, reason = '') {
    return await this.request(`/api/admin/tenants/${tenantId}/plan`, {
      method: 'PATCH',
      body: JSON.stringify({ plan_tier: planTier, reason }),
    });
  }

  async getAdminPlans() {
    return await this.request('/api/admin/plans');
  }

  async createAdminPlan(planData) {
    return await this.request('/api/admin/plans', {
      method: 'POST',
      body: JSON.stringify(planData),
    });
  }

  async updateAdminPlan(planId, planData) {
    return await this.request(`/api/admin/plans/${planId}`, {
      method: 'PUT',
      body: JSON.stringify(planData),
    });
  }

  async getAdminAuditLogs({ page = 1, limit = 50, action = '', search = '' } = {}) {
    const params = new URLSearchParams();
    if (limit) params.set('limit', String(limit));
    const offset = Math.max(0, (page - 1) * limit);
    if (offset) params.set('offset', String(offset));
    if (action || search) params.set('action', action || search);
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/admin/audit-logs${qs}`);
  }

  async getAdminEmailLogs({ page = 1, limit = 50, search = '' } = {}) {
    const params = new URLSearchParams();
    if (limit) params.set('limit', String(limit));
    const offset = Math.max(0, (page - 1) * limit);
    if (offset) params.set('offset', String(offset));
    if (search) params.set('recipient', search);
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/admin/email-logs${qs}`);
  }

  // ── Blog (public read + admin CRUD) ───────────────────────────────
  async listBlogPosts({ q = '', category = '', limit = 20, offset = 0 } = {}) {
    const params = new URLSearchParams();
    if (q) params.set('q', q);
    if (category) params.set('category', category);
    if (limit) params.set('limit', String(limit));
    if (offset) params.set('offset', String(offset));
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/blog/posts${qs}`);
  }

  async getBlogPost(slug) {
    return await this.request(`/api/blog/posts/${encodeURIComponent(slug)}`);
  }

  async getAdminBlogPosts({ status = '', q = '' } = {}) {
    const params = new URLSearchParams();
    if (status) params.set('status', status);
    if (q) params.set('q', q);
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await this.request(`/api/admin/blog/posts${qs}`);
  }

  async createAdminBlogPost(postData) {
    return await this.request('/api/admin/blog/posts', {
      method: 'POST',
      body: JSON.stringify(postData),
    });
  }

  async updateAdminBlogPost(postId, postData) {
    return await this.request(`/api/admin/blog/posts/${encodeURIComponent(postId)}`, {
      method: 'PUT',
      body: JSON.stringify(postData),
    });
  }

  async deleteAdminBlogPost(postId) {
    return await this.request(`/api/admin/blog/posts/${encodeURIComponent(postId)}`, {
      method: 'DELETE',
    });
  }

  async getChannelPrefs() {
    return await this.request('/api/whatsapp/preferences');
  }

  async updateChannelPrefs(payload) {
    return await this.request('/api/whatsapp/preferences', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  async getAdminCommsOverview() {
    return await this.request('/api/admin/comms/overview');
  }

  // Bid file (backend/app/api/generation.py)
  getBidPack(tenderId) { return this.request(`/api/generation/${tenderId}/pack`); }
  updateBidPack(tenderId, patch) { return this.request(`/api/generation/${tenderId}/pack`, { method: 'PUT', body: JSON.stringify(patch) }); }
  previewPackItem(tenderId, itemId) { return this.request(`/api/generation/${tenderId}/pack/items/${itemId}/preview`); }
  downloadPackItem(tenderId, itemId, format, filename) {
    return this._downloadBlob(`/api/generation/${tenderId}/pack/items/${itemId}/file?format=${format}`, filename);
  }
  downloadPack(tenderId, { format = 'zip', cover } = {}, filename) {
    return this._downloadBlob(`/api/generation/${tenderId}/pack/download?format=${format}${cover ? `&cover=${cover}` : ''}`, filename);
  }
  uploadPackFile(tenderId, file, { itemId, cover } = {}) {
    const formData = new FormData();
    formData.append('file', file);
    if (itemId) formData.append('item_id', itemId);
    if (cover) formData.append('cover', cover);
    return this.request(`/api/generation/${tenderId}/pack/files`, { method: 'POST', body: formData });
  }
  deletePackFile(tenderId, fileId) { return this.request(`/api/generation/${tenderId}/pack/files/${fileId}`, { method: 'DELETE' }); }
  updatePricing(tenderId, pricing) { return this.request(`/api/boq/${tenderId}/pricing`, { method: 'PUT', body: JSON.stringify(pricing) }); }

  async updateBOQRates(tenderId, rates) {
    return await this.request(`/api/boq/${tenderId}/rates`, {
      method: 'PUT',
      body: JSON.stringify({ rates }),
    });
  }

  async getMarketIntelAwards(groupBy = 'winner', state = '', category = '') {
    const params = new URLSearchParams({ group_by: groupBy });
    if (state) params.set('state', state);
    if (category) params.set('category', category);
    return await this.request(`/api/intel/awards?${params.toString()}`);
  }

  async getMarketIntelWinner(slug) {
    return await this.request(`/api/intel/winner/${encodeURIComponent(slug)}`);
  }

  async getTenderAwardHistory(irn) {
    return await this.request(`/api/intel/tender/${encodeURIComponent(irn)}/history`);
  }

  async getTenderTeam(tenderId) {
    return await this.request(`/api/tenders/${tenderId}/team`);
  }

  async updateTenderReview(tenderId, payload) {
    return await this.request(`/api/tenders/${tenderId}/review`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  async addTenderComment(tenderId, payload) {
    return await this.request(`/api/tenders/${tenderId}/comments`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async deleteTenderComment(tenderId, commentId) {
    return await this.request(`/api/tenders/${tenderId}/comments/${commentId}`, {
      method: 'DELETE',
    });
  }
}

export const api = new ApiService();
export default api;
