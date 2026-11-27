/* Elimu Hub: sign-in screen + API helper. Built with DOM calls and textContent only (no innerHTML), so
   nothing the server sends can inject markup. Session lives in the HttpOnly cookie; no tokens are stored here. */
(() => {
  'use strict';

  const cookie = (name) => {
    const hit = document.cookie.split('; ').find((c) => c.startsWith(name + '='));
    return hit ? decodeURIComponent(hit.split('=')[1]) : '';
  };

  const api = { me: null, tenantId: null, role: null };

  api.request = async (path, opts = {}) => {
    const headers = { 'X-CSRFToken': cookie('csrftoken') };
    if (opts.json !== undefined) headers['Content-Type'] = 'application/json';
    if (opts.tenant !== false && api.tenantId) headers['X-Tenant-ID'] = api.tenantId;
    const hasBody = opts.json !== undefined || opts.form !== undefined;
    const res = await fetch(path, {
      method: opts.method || (hasBody ? 'POST' : 'GET'),
      headers,
      credentials: 'same-origin',
      body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.form,
    });
    let data = null;
    try { data = await res.json(); } catch (_) { /* empty or non-JSON body */ }
    return { ok: res.ok, status: res.status, data };
  };

  // ---------------------------------------------------------------- tiny DOM helper
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === 'style') n.style.cssText = v;
      else if (k === 'onsubmit' || k === 'onclick') n.addEventListener(k.slice(2), v);
      else n.setAttribute(k, v);
    }
    n.append(...kids);
    return n;
  };

  const FIELD = 'width:100%;box-sizing:border-box;padding:10px 12px;margin:4px 0 12px;border:1px solid #94a3b8;border-radius:10px;font:15px system-ui,sans-serif;';
  const LABEL = 'font:600 13px system-ui,sans-serif;color:#0f172a;';

  const user = el('input', { id: 'elimu-user', type: 'text', autocomplete: 'username', required: '', style: FIELD });
  const pass = el('input', { id: 'elimu-pass', type: 'password', autocomplete: 'current-password', required: '', style: FIELD });
  const code = el('input', { id: 'elimu-otp', type: 'text', inputmode: 'numeric', maxlength: '6', autocomplete: 'one-time-code', style: FIELD });
  const codeWrap = el('div', { style: 'display:none' }, el('label', { for: 'elimu-otp', style: LABEL }, '6-digit code from your authenticator app'), code);
  const keyBox = el('div', { style: 'display:none;margin-bottom:12px;padding:10px;background:#ecfdf5;border:1px solid #6ee7b7;border-radius:10px;font:13px system-ui,sans-serif;color:#064e3b;' });
  const msg = el('p', { role: 'alert', style: 'min-height:20px;margin:0 0 10px;font:600 13px system-ui,sans-serif;color:#b91c1c;' });
  const button = el('button', { type: 'submit', style: 'width:100%;padding:12px;border:0;border-radius:10px;background:#065f46;color:#fff;font:700 15px system-ui,sans-serif;cursor:pointer;' }, 'Sign in');

  const form = el('form', { novalidate: '', style: 'background:#fff;border-radius:18px;padding:28px;width:min(92vw,380px);box-shadow:0 20px 60px rgba(0,0,0,.35);' },
    el('h1', { style: 'margin:0 0 4px;font:800 22px system-ui,sans-serif;color:#064e3b;' }, 'Elimu Hub'),
    el('p', { style: 'margin:0 0 18px;font:14px system-ui,sans-serif;color:#475569;' }, 'Sign in to continue'),
    el('label', { for: 'elimu-user', style: LABEL }, 'Username'), user,
    el('label', { for: 'elimu-pass', style: LABEL }, 'Password'), pass,
    codeWrap, keyBox, msg, button);
  const overlay = el('div', { id: 'elimu-login', style: 'position:fixed;inset:0;z-index:99999;background:rgba(6,78,59,.96);display:none;align-items:center;justify-content:center;' }, form);

  let stage = 'password'; // password -> otp (existing 2FA) | enroll (first login)
  const say = (t) => { msg.textContent = t; };
  const showCode = () => { codeWrap.style.display = 'block'; code.value = ''; code.focus(); };

  async function afterLogin() {
    const r = await api.request('/api/v1/auth/me/', { tenant: false });
    if (!r.ok) return false;
    api.me = r.data;
    const first = (r.data.memberships || [])[0];
    api.tenantId = first ? first.tenant_id : null;
    api.role = first ? first.role : null;
    overlay.style.display = 'none';
    renderBadge(first);
    document.dispatchEvent(new CustomEvent('elimu:signed-in', { detail: { me: api.me, tenantId: api.tenantId, role: api.role } }));
    return true;
  }

  async function startEnrollment() {
    const r = await api.request('/api/v1/auth/otp/enroll/', { method: 'POST', tenant: false });
    const m = /secret=([A-Z2-7]+)/.exec((r.data && r.data.config_url) || '');
    if (!m) { say('Could not start two-factor setup. Try again.'); return; }
    stage = 'enroll';
    keyBox.replaceChildren(
      el('strong', {}, 'First sign-in: set up two-factor'),
      el('div', { style: 'margin:6px 0' }, 'In your authenticator app choose "Enter a setup key" (time-based) and enter:'),
      el('code', { style: 'display:block;padding:6px;background:#fff;border-radius:6px;word-break:break-all;font-size:14px;user-select:all;' }, m[1]),
      el('div', { style: 'margin-top:6px' }, 'Then type the 6-digit code it shows below.'));
    keyBox.style.display = 'block';
    showCode();
    button.textContent = 'Confirm code';
    say('');
  }

  async function submit(ev) {
    ev.preventDefault();
    say('');
    button.disabled = true;
    try {
      if (stage === 'enroll') {
        const r = await api.request('/api/v1/auth/otp/confirm/', { json: { code: code.value.trim() }, tenant: false });
        if (r.ok && (await afterLogin())) return;
        say('That code was not accepted. Check the key on your phone and try again.');
        return;
      }
      const body = { username: user.value.trim(), password: pass.value };
      if (stage === 'otp') body.otp = code.value.trim();
      const r = await api.request('/api/v1/auth/login/', { json: body, tenant: false });
      if (r.status === 200) { pass.value = ''; if (await afterLogin()) return; say('Signed in, but could not load your profile.'); return; }
      if (r.status === 202) { pass.value = ''; await startEnrollment(); return; }
      if (r.status === 401 && r.data && r.data.otp_required) { stage = 'otp'; showCode(); button.textContent = 'Verify and sign in'; say('Enter the 6-digit code from your authenticator app.'); return; }
      if (r.status === 429) { say('Too many failed attempts. Try again in 30 minutes.'); return; }
      say('Invalid username, password or code.');
    } finally {
      button.disabled = false;
    }
  }
  form.addEventListener('submit', submit);

  // ---------------------------------------------------------------- signed-in badge
  const badge = el('div', { id: 'elimu-badge', style: 'display:none;position:fixed;right:12px;bottom:12px;z-index:9000;align-items:center;gap:10px;padding:8px 12px;background:#064e3b;color:#fff;border-radius:999px;font:600 12px system-ui,sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.3);' });
  function renderBadge(m) {
    const label = m ? `${api.me.username} · ${m.tenant_name} · ${m.role}` : `${api.me.username} · no school`;
    badge.replaceChildren(el('span', {}, label), el('button', { type: 'button', style: 'border:0;border-radius:999px;padding:4px 10px;background:#fbbf24;color:#451a03;font:700 12px system-ui,sans-serif;cursor:pointer;', onclick: api.logout }, 'Sign out'));
    badge.style.display = 'flex';
  }

  api.logout = async () => {
    await api.request('/api/v1/auth/logout/', { method: 'POST', tenant: false });
    location.reload();
  };

  async function init() {
    document.body.append(overlay, badge);
    await fetch('/api/v1/auth/csrf/', { credentials: 'same-origin' }); // sets the csrftoken cookie
    if (!(await afterLogin())) { overlay.style.display = 'flex'; user.focus(); }
  }

  // ---------------------------------------------------------------- admissions: real API instead of demo data
  const gv = (id) => { const n = document.getElementById(id); return n && n.value ? n.value.trim() : ''; };
  const gc = (id) => { const n = document.getElementById(id); return !!(n && n.checked); };
  const PATHWAYS = { STEM: 'STEM', Social: 'SOCIAL_SCIENCES', Arts: 'ARTS_SPORTS' };

  const errorText = (r) => {
    const d = r.data;
    if (!d) return `HTTP ${r.status}`;
    if (d.detail) return String(d.detail);
    return Object.entries(d).map(([k, v]) => `${k}: ${[].concat(v).join(' ')}`).join(' | ').slice(0, 240);
  };

  async function loadAdmissionQueue() {
    const r = await api.request('/api/v1/admissions/');
    if (!r.ok) {
      state.admissions = [];
      renderAdmissionsQueue();
      if (r.status !== 403) showToast('Could not load applications from the server.', 'danger');
      return;
    }
    state.admissions = (r.data.results || []).filter((a) => a.status !== 'REJECTED').map((a) => ({
      id: a.id,
      name: a.applicant_full_name,
      grade: a.target_grade,
      stream: a.preferred_stream,
      criteriaSummary: a.criteria_summary || `Guardian: ${a.guardian_name}`,
      status: a.status,
      admNo: a.admission_number || null,
    }));
    renderAdmissionsQueue();
  }

  // Replaces the prototype's demo submit: sends the form to the real, secured API.
  window.submitGuidedAdmission = async function (e) {
    e.preventDefault();
    if (!api.tenantId) { showToast('Sign in with a school account to submit applications.', 'danger'); return; }
    const grade = gv('adm-grade-select');
    const band = getGradeBand(grade);
    const name = gv('adm-learner-name');
    if (!NAME_RE.test(name)) { showToast("Enter a valid learner name (letters, spaces, . ' - only; 3-80 characters).", 'danger'); return; }
    const fileInput = document.getElementById('adm-doc-file');
    const file = fileInput && fileInput.files[0];
    if (!file) { showToast('Attach the supporting document (PDF, JPG or PNG, max 5 MB).', 'danger'); return; }

    const fd = new FormData();
    fd.append('applicant_full_name', name);
    fd.append('date_of_birth', gv('adm-dob'));
    fd.append('target_grade', grade);
    fd.append('preferred_stream', gv('adm-stream-select'));
    fd.append('guardian_name', gv('adm-guardian-name'));
    fd.append('guardian_phone', gv('adm-guardian-phone'));
    fd.append('kdpa_consent_signed', gc('adm-kdpa-consent') ? 'true' : 'false');
    fd.append('immunization_verified', band === 'Pre-Primary' && gc('crit-immunization') ? 'true' : 'false');
    fd.append('transfer_letter_verified', (band === 'Lower Primary' || band === 'Upper Primary') && gv('crit-prev-school') ? 'true' : 'false');
    fd.append('nemis_upi', gv('crit-upi'));
    fd.append('birth_certificate_no', band === 'Pre-Primary' ? gv('crit-birth-cert') : '');
    fd.append('previous_school', band === 'Lower Primary' || band === 'Upper Primary' ? gv('crit-prev-school') : '');
    fd.append('kpsea_assessment_index', gv('crit-kpsea-idx'));
    if (band === 'Junior Secondary') fd.append('kpsea_score', gv('crit-kpsea-score'));
    fd.append('kjsea_assessment_index', gv('crit-kjsea'));
    if (band === 'Senior Secondary') {
      fd.append('kjsea_score', gv('crit-kjsea-score'));
      fd.append('residence', gv('crit-boarding') === 'Boarding' ? 'BOARDING' : 'DAY');
    }
    fd.append('senior_pathway', band === 'Senior Secondary' ? (PATHWAYS[gv('crit-pathway').split(/[ (]/)[0]] || '') : '');
    fd.append('document', file);

    const submitter = e.submitter;
    if (submitter) submitter.disabled = true;
    try {
      const r = await api.request('/api/v1/admissions/', { form: fd });
      if (r.status === 201) {
        showToast(`Application saved for ${name} (${grade}).`, 'success');
        document.getElementById('adm-learner-name').value = '';
        fileInput.value = '';
        await loadAdmissionQueue();
        return;
      }
      showToast('Not saved: ' + errorText(r), 'danger');
    } finally {
      if (submitter) submitter.disabled = false;
    }
  };

  document.addEventListener('elimu:signed-in', () => { if (api.tenantId) loadAdmissionQueue(); });

  // ---------------------------------------------------------------- admissions: Verify / Approve / Signed doc via the real API
  async function admissionAction(id, action) {
    const r = await api.request(`/api/v1/admissions/${encodeURIComponent(id)}/${action}/`, { json: {} });
    return r;
  }

  window.advanceApplicationStage = async function (appId) {
    const app = state.admissions.find((a) => a.id === appId);
    if (!app) return;
    if (app.status !== 'SUBMITTED') { showToast('Documents are already verified. You can now Approve & Enroll.', 'info'); return; }
    const r = await admissionAction(appId, 'verify-documents');
    if (r.ok) { showToast(`${app.name}: documents verified.`, 'success'); await loadAdmissionQueue(); }
    else showToast('Not verified: ' + errorText(r), 'danger');
  };

  window.approveAndEnrollApplication = async function (appId) {
    const app = state.admissions.find((a) => a.id === appId);
    if (!app || app.status === 'APPROVED_ENROLLED') return;
    if (app.status !== 'DOCUMENT_VERIFIED') { showToast('Verify the documents first.', 'warning'); return; }
    const r = await admissionAction(appId, 'approve-enroll');
    if (r.ok) {
      showToast(`Enrolled ${app.name} as ${r.data.admission_number}.`, 'success');
      await loadAdmissionQueue();
    } else showToast('Not enrolled: ' + errorText(r), 'danger');
  };

  window.issueSignedDocPreview = async function (appId) {
    const win = window.open('', '_blank');   // opened first so the browser does not treat it as a pop-up
    const r = await admissionAction(appId, 'document-link');
    if (r.ok && r.data.url) {
      if (win) win.location = r.data.url; else showToast('Allow pop-ups to view the document.', 'warning');
      showToast('Signed link issued (expires in 5 minutes).', 'info');
    } else {
      if (win) win.close();
      showToast('Could not open the document: ' + errorText(r), 'danger');
    }
  };

  window.ElimuAPI = api;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();