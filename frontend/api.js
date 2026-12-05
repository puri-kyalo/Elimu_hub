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
    if (res.status === 403 && data && /subscription/i.test(String(data.detail || ''))) {
      showExpired(api.me && (api.me.memberships || []).find((m) => m.tenant_id === api.tenantId));
    }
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

  function showExpired(m) {
    const until = m && m.paid_until ? new Date(m.paid_until).toLocaleDateString() : null;
    const fee = m && m.monthly_fee_kes ? Number(m.monthly_fee_kes).toLocaleString() : '4,000';
    keyBox.style.display = 'none'; codeWrap.style.display = 'none';
    form.replaceChildren(
      el('h1', { style: 'margin:0 0 8px;font:800 22px system-ui,sans-serif;color:#991b1b;' }, 'Subscription ended'),
      el('p', { style: 'margin:0 0 10px;font:14px system-ui,sans-serif;color:#334155;' },
        `${m ? m.tenant_name : 'Your school'}'s monthly subscription ${until ? 'ended on ' + until : 'has not been activated'}. Access is paused for everyone at the school.`),
      el('p', { style: 'margin:0 0 16px;font:600 14px system-ui,sans-serif;color:#0f172a;' },
        `Renew with KES ${fee} per month. Once your payment is recorded, access returns right away.`),
      el('button', { type: 'button', style: 'width:100%;padding:12px;border:0;border-radius:10px;background:#065f46;color:#fff;font:700 15px system-ui,sans-serif;cursor:pointer;', onclick: () => api.logout() }, 'Sign out'));
    overlay.style.display = 'flex';
  }

  async function afterLogin() {
    const r = await api.request('/api/v1/auth/me/', { tenant: false });
    if (!r.ok) return false;
    api.me = r.data;
    const all = r.data.memberships || [];
    const first = all.find((m) => m.subscription_active) || null;
    if (all.length && !first) { showExpired(all[0]); return true; }  // every school this user belongs to is unpaid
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

  // ---------------------------------------------------------------- Elimu Library Store: real catalogue, cart, M-Pesa, downloads
  const CART_KEY = 'elimu.cart';
  const saveCart = () => { try { localStorage.setItem(CART_KEY, JSON.stringify(state.cart)); } catch (_) { /* private window: cart just won't persist */ } };
  const readCart = () => { try { const v = JSON.parse(localStorage.getItem(CART_KEY) || '[]'); return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []; } catch (_) { return []; } };
  let storeTestMode = false;

  async function loadCatalog() {
    const r = await api.request('/api/v1/store/resources/', { tenant: false });
    if (!r.ok) { showToast('Could not load the Elimu Library from the server.', 'danger'); return; }
    state.libraryResources = r.data.results || [];
    storeTestMode = !!r.data.simulated;
    state.entitlements = new Set(state.libraryResources.filter((x) => x.owned).map((x) => x.id));
    const known = new Set(state.libraryResources.map((x) => x.id));
    state.cart = readCart().filter((id) => known.has(id) && !state.entitlements.has(id));
    const n = String(state.entitlements.size);
    ['sidebar-entitlement-count', 'store-entitlement-badge'].forEach((id) => { const e = document.getElementById(id); if (e) e.textContent = n; });
    saveCart();
    updateCartBadges();
    renderLibraryCatalog();
  }

  for (const name of ['addToCart', 'removeFromCart']) {
    const original = window[name];
    window[name] = function (...args) { original.apply(this, args); saveCart(); };
  }

  window.buyNowResource = function (id) {
    const res = state.libraryResources.find((x) => x.id === id);
    if (res) openMpesaModal(res.title, res.price, [res.id]);
  };

  const demoStk = window.triggerMpesaStkSimulation;  // the prototype's school-fee demo keeps working for non-store payments

  window.triggerMpesaStkSimulation = async function () {
    const ids = state.pendingUnlockResourceIds || [];
    if (!ids.length) return demoStk();
    const box = document.getElementById('mpesa-stk-status');
    const btn = document.getElementById('mpesa-send-btn');
    const phone = document.getElementById('mpesa-phone-input').value.trim();
    const say = (text, tone) => {
      box.className = 'p-3 rounded-xl border font-semibold ' + (tone === 'ok' ? 'bg-emerald-100 border-emerald-300 text-emerald-950'
        : tone === 'bad' ? 'bg-rose-100 border-rose-300 text-rose-950' : 'bg-amber-50 border-amber-200 text-amber-900');
      box.textContent = text;
      box.classList.remove('hidden');
    };
    btn.disabled = true;
    say('Starting payment...');
    const r = await api.request('/api/v1/store/checkout/', { json: { resource_codes: ids, phone }, tenant: false });
    if (r.status !== 202) { say(errorText(r), 'bad'); btn.disabled = false; return; }
    const pid = r.data.payment_id;

    const finish = async (st) => {
      if (st.status === 'PAID') {
        say(`Paid. M-Pesa receipt ${st.receipt} (KES ${Number(st.amount_kes).toLocaleString()}). Your resources are unlocked.`, 'ok');
        await loadCatalog();
        showToast('Payment confirmed. Resources unlocked.', 'success');
        setTimeout(closeMpesaModal, 1500);
      } else {
        say('The payment was not completed. You have not been charged for these items. Try again.', 'bad');
        btn.disabled = false;
      }
    };

    if (r.data.simulated) {   // local test mode only: stand-ins for the phone prompt
      say(`TEST MODE (no real money). KES ${Number(r.data.amount_kes).toLocaleString()} to Till ${r.data.till}.`);
      const row = document.createElement('div');
      row.style.cssText = 'display:flex;gap:8px;margin-top:8px;';
      const mk = (label, outcome, bg) => {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = label;
        b.style.cssText = `flex:1;padding:8px;border:0;border-radius:8px;color:#fff;font-weight:700;cursor:pointer;background:${bg};`;
        b.addEventListener('click', async () => {
          row.remove();
          await api.request(`/api/v1/store/dev/simulate-payment/${pid}/`, { json: { outcome } , tenant: false });
          const s = await api.request(`/api/v1/store/payments/${pid}/`, { tenant: false });
          await finish(s.data || { status: 'FAILED' });
        });
        return b;
      };
      row.append(mk('Pretend I paid', 'pay', '#065f46'), mk('Pretend I cancelled', 'cancel', '#991b1b'));
      box.append(row);
      return;
    }

    say(`A payment request for KES ${Number(r.data.amount_kes).toLocaleString()} was sent to ${phone}. Enter your M-Pesa PIN on your phone.`);
    for (let i = 0; i < 40; i++) {   // up to ~2 minutes
      await new Promise((ok) => setTimeout(ok, 3000));
      const s = await api.request(`/api/v1/store/payments/${pid}/`, { tenant: false });
      if (s.ok && s.data.status !== 'PENDING') { await finish(s.data); return; }
    }
    say('Still waiting. If you paid, your resources will unlock in a minute: refresh the page.', 'bad');
    btn.disabled = false;
  };

  window.downloadSignedResource = async function (id) {
    const r = await api.request(`/api/v1/store/resources/${encodeURIComponent(id)}/download-link/`, { json: {}, tenant: false });
    if (!r.ok || !r.data.url) { showToast('Download not allowed: ' + errorText(r), 'danger'); return; }
    const a = document.createElement('a');
    a.href = r.data.url;
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast('Your download is starting.', 'success');
  };

  document.addEventListener('elimu:signed-in', () => { loadCatalog(); });

  // ---------------------------------------------------------------- e-Records: real daily roll-call (DOM only, no innerHTML)
  const STATUSES = [['PRESENT', 'Present', '#065f46'], ['ABSENT', 'Absent', '#be123c'], ['LATE', 'Late', '#b45309'], ['EXCUSED', 'Excused', '#1d4ed8']];
  const REASONS = [['SICK', 'Sick'], ['FEES', 'Fees'], ['FAMILY', 'Family matter'], ['TRANSPORT', 'Transport'], ['UNKNOWN', 'Not known']];
  const roll = { mounted: false, rows: [], grade: '', stream: '', date: '' };
  const rc = {};   // element references

  window.renderLearnerRecords = function () {};   // the prototype's demo roll-call is replaced by the real one below

  function rcHeader(tag, cls, text) { const n = document.createElement(tag); n.className = cls; n.textContent = text; return n; }

  function mountRollCall() {
    const panel = document.getElementById('mod-records');
    if (!panel || roll.mounted) return;
    roll.mounted = true;
    Array.from(panel.children).forEach((c) => { c.style.display = 'none'; });   // hide the demo table
    const wrap = document.createElement('div');
    wrap.className = 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4';
    wrap.append(
      rcHeader('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Daily Roll-Call'),
      rcHeader('p', 'text-xs text-slate-500', 'Everyone starts as Present. Tap only the learners who are Absent, Late or Excused, then press Submit. The guardian of each learner marked Absent receives an SMS.'));

    const bar = document.createElement('div');
    bar.className = 'flex flex-wrap items-center gap-2 text-xs';
    rc.cls = document.createElement('select');
    rc.cls.className = 'rounded-xl border border-slate-300 bg-slate-50 px-3 py-2 font-bold text-slate-800';
    rc.date = document.createElement('input');
    rc.date.type = 'date';
    rc.date.className = 'rounded-xl border border-slate-300 px-3 py-2 text-slate-800';
    const load = rcHeader('button', 'px-4 py-2 rounded-xl bg-emerald-800 text-white font-bold cursor-pointer', 'Open register');
    load.type = 'button';
    load.addEventListener('click', loadRoll);
    rc.cls.addEventListener('change', loadRoll);
    rc.date.addEventListener('change', loadRoll);
    bar.append(rc.cls, rc.date, load);

    rc.summary = document.createElement('div');
    rc.summary.className = 'flex flex-wrap gap-2 text-xs font-bold';
    rc.msg = rcHeader('p', 'text-xs font-semibold text-slate-600', '');
    rc.body = document.createElement('div');
    rc.body.className = 'divide-y divide-slate-100 border border-slate-200 rounded-xl';
    rc.submit = rcHeader('button', 'px-5 py-2.5 rounded-xl bg-emerald-800 hover:bg-emerald-900 text-white font-extrabold cursor-pointer disabled:opacity-40', 'Submit roll-call');
    rc.submit.type = 'button';
    rc.submit.disabled = true;
    rc.submit.addEventListener('click', submitRoll);
    const allPresent = rcHeader('button', 'px-4 py-2.5 rounded-xl border border-slate-300 text-slate-700 font-bold cursor-pointer', 'Reset all to Present');
    allPresent.type = 'button';
    allPresent.addEventListener('click', () => { roll.rows.forEach((r) => { r.status = 'PRESENT'; r.reason = ''; }); drawRoll(); });
    const foot = document.createElement('div');
    foot.className = 'flex flex-wrap gap-2';
    foot.append(rc.submit, allPresent);
    wrap.append(bar, rc.summary, rc.msg, rc.body, foot);
    panel.append(wrap);
  }

  function drawSummary() {
    rc.summary.replaceChildren(...STATUSES.map(([key, label, color]) => {
      const n = roll.rows.filter((r) => r.status === key).length;
      const pill = rcHeader('span', 'px-3 py-1 rounded-full text-white', `${label}: ${n}`);
      pill.style.background = color;
      return pill;
    }));
  }

  function drawRoll() {
    drawSummary();
    rc.submit.disabled = roll.rows.length === 0;
    rc.body.replaceChildren(...roll.rows.map((r) => {
      const row = document.createElement('div');
      row.className = 'flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs';
      const who = document.createElement('div');
      who.append(rcHeader('span', 'font-mono font-bold text-slate-500 mr-2', r.admission_number), rcHeader('span', 'font-bold text-slate-900', r.full_name));
      const btns = document.createElement('div');
      btns.className = 'flex flex-wrap items-center gap-1.5';
      STATUSES.forEach(([key, label, color]) => {
        const b = rcHeader('button', 'px-2.5 py-1 rounded-lg font-bold cursor-pointer border', label);
        b.type = 'button';
        const on = r.status === key;
        b.style.cssText = on ? `background:${color};color:#fff;border-color:${color}` : 'background:#fff;color:#334155;border-color:#cbd5e1';
        b.addEventListener('click', () => { r.status = key; if (key !== 'ABSENT' && key !== 'EXCUSED') r.reason = ''; else if (!r.reason) r.reason = 'UNKNOWN'; drawRoll(); });
        btns.append(b);
      });
      if (r.status === 'ABSENT' || r.status === 'EXCUSED') {
        const sel = document.createElement('select');
        sel.className = 'rounded-lg border border-slate-300 px-2 py-1';
        REASONS.forEach(([v, t]) => { const o = document.createElement('option'); o.value = v; o.textContent = t; if (r.reason === v) o.selected = true; sel.append(o); });
        sel.addEventListener('change', () => { r.reason = sel.value; });
        btns.append(sel);
      }
      row.append(who, btns);
      return row;
    }));
  }

  async function loadRoll() {
    const [grade, stream] = (rc.cls.value || '|').split('|');
    if (!grade) return;
    const r = await api.request(`/api/v1/attendance/roll-call/?grade=${encodeURIComponent(grade)}&stream=${encodeURIComponent(stream)}&date=${encodeURIComponent(rc.date.value)}`, { tenant: true });
    if (!r.ok) { roll.rows = []; drawRoll(); rc.msg.textContent = errorText(r); return; }
    Object.assign(roll, { grade, stream, date: r.data.date });
    roll.rows = r.data.rows;
    rc.msg.textContent = r.data.submitted ? 'This register was already submitted. Changing it will be recorded as a correction.' : 'Not submitted yet.';
    drawRoll();
  }

  async function submitRoll() {
    const entries = roll.rows.filter((r) => r.status !== 'PRESENT').map((r) => ({ learner_id: r.learner_id, status: r.status, reason: r.reason || '' }));
    rc.submit.disabled = true;
    const r = await api.request('/api/v1/attendance/roll-call/', { json: { grade: roll.grade, stream: roll.stream, date: roll.date, entries } });
    if (r.ok) {
      const c = r.data.counts;
      showToast(`Roll-call saved: ${c.PRESENT} present, ${c.ABSENT} absent, ${c.LATE} late, ${c.EXCUSED} excused.` + (r.data.sms_queued ? ` SMS alert sent to ${r.data.sms_queued} guardian${r.data.sms_queued === 1 ? '' : 's'}.` : ''), 'success');
      await loadRoll();
    } else {
      showToast('Roll-call not saved: ' + errorText(r), 'danger');
      rc.submit.disabled = false;
    }
  }

  async function initRollCall() {
    mountRollCall();
    if (!api.tenantId) { rc.msg.textContent = 'Sign in with a school account to use roll-call.'; return; }
    const r = await api.request('/api/v1/attendance/classes/');
    if (!r.ok) {
      rc.cls.replaceChildren();
      rc.msg.textContent = r.status === 403 ? 'Roll-call is for class teachers, heads of department and the principal.' : errorText(r);
      return;
    }
    rc.date.max = r.data.today;
    rc.date.value = r.data.today;
    const classes = r.data.results || [];
    rc.cls.replaceChildren(...classes.map((c) => {
      const o = document.createElement('option');
      o.value = `${c.grade}|${c.stream}`;
      o.textContent = `${c.grade} ${c.stream} (${c.learners} learners)`;
      return o;
    }));
    if (!classes.length) { rc.msg.textContent = 'No class has been assigned to you yet. Ask the principal.'; return; }
    await loadRoll();
  }

  document.addEventListener('elimu:signed-in', () => { initRollCall(); });

  window.ElimuAPI = api;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();