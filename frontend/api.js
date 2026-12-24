/* Elimu Hub: sign-in screen + API helper. Built with DOM calls and textContent only (no innerHTML), so
   nothing the server sends can inject markup. Session lives in the HttpOnly cookie; no tokens are stored here. */
(() => {
  'use strict';

  const cookie = (name) => {
    const hit = document.cookie.split('; ').find((c) => c.startsWith(name + '='));
    return hit ? decodeURIComponent(hit.split('=')[1]) : '';
  };

  const api = { me: null, tenantId: null, role: null };
  const DEMO_ADMIN = Array.from((document.getElementById('mod-admin') || { children: [] }).children);   // the original sample panels, hidden once real ones exist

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

  const FIELD = 'width:100%;box-sizing:border-box;padding:12px 14px;margin:6px 0 14px;border:1.5px solid #cbd5e1;border-radius:12px;background:#f8fafc;font:16px system-ui,sans-serif;color:#0f172a;transition:border-color .15s,box-shadow .15s;';
  const LABEL = 'font:700 12px system-ui,sans-serif;color:#334155;letter-spacing:.04em;text-transform:uppercase;';
  if (!document.getElementById('elimu-login-css')) {
    const st = document.createElement('style'); st.id = 'elimu-login-css';
    st.textContent = '#elimu-login input:focus{outline:none;border-color:#059669!important;background:#fff!important;box-shadow:0 0 0 4px rgba(5,150,105,.18)}'
      + '#elimu-login button[type=submit]:hover{filter:brightness(1.08)}#elimu-login button[type=submit]:active{transform:translateY(1px)}'
      + '#elimu-login .elimu-chip{display:inline-block;margin:0 6px 6px 0;padding:4px 10px;border-radius:999px;background:#ecfdf5;color:#065f46;font:700 12px system-ui,sans-serif}';
    document.head.append(st);
  }

  const PORTAL = /(^|[?&])portal=1(&|$)/.test(location.search);   // the link parents and learners are given
  const user = el('input', { id: 'elimu-user', type: 'text', autocomplete: 'username', autocapitalize: 'none', spellcheck: 'false', required: '', placeholder: PORTAL ? 'e.g. adm-2026-0001' : 'Username', style: FIELD });
  const pass = el('input', { id: 'elimu-pass', type: 'password', autocomplete: 'current-password', required: '', placeholder: 'Password', style: FIELD + 'padding-right:70px;' });
  const peek = el('button', { type: 'button', 'aria-label': 'Show or hide password', style: 'position:absolute;right:8px;top:12px;padding:6px 10px;border:0;border-radius:8px;background:#e2e8f0;color:#334155;font:700 12px system-ui,sans-serif;cursor:pointer;',
    onclick: () => { const show = pass.type === 'password'; pass.type = show ? 'text' : 'password'; peek.textContent = show ? 'Hide' : 'Show'; } }, 'Show');
  const passWrap = el('div', { style: 'position:relative' }, pass, peek);
  const code = el('input', { id: 'elimu-otp', type: 'text', inputmode: 'numeric', maxlength: '6', autocomplete: 'one-time-code', placeholder: '123456', style: FIELD + 'letter-spacing:.3em;text-align:center;font-size:20px;' });
  const codeWrap = el('div', { style: 'display:none' }, el('label', { for: 'elimu-otp', style: LABEL }, '6-digit code from your authenticator app'), code);
  const keyBox = el('div', { style: 'display:none;margin-bottom:12px;padding:10px;background:#ecfdf5;border:1px solid #6ee7b7;border-radius:10px;font:13px system-ui,sans-serif;color:#064e3b;' });
  const msg = el('p', { role: 'alert', style: 'min-height:20px;margin:0 0 10px;font:600 13px system-ui,sans-serif;color:#b91c1c;' });
  const button = el('button', { type: 'submit', style: 'width:100%;padding:14px;border:0;border-radius:12px;background:linear-gradient(135deg,#047857,#065f46);color:#fff;font:800 16px system-ui,sans-serif;cursor:pointer;box-shadow:0 8px 20px rgba(6,95,70,.35);' }, 'Sign in');

  const chips = PORTAL ? el('div', { style: 'margin:0 0 16px' }, ...['Results', 'Fee balance', 'Timetable', 'Notices'].map((t) => el('span', { class: 'elimu-chip' }, t))) : '';
  const form = el('form', { novalidate: '', style: 'background:#fff;border-radius:22px;padding:30px 28px;width:min(92vw,400px);box-shadow:0 24px 70px rgba(0,0,0,.4);' },
    el('h1', { style: 'margin:0 0 6px;font:800 24px system-ui,sans-serif;color:#064e3b;' }, PORTAL ? 'Welcome back' : 'Sign in'),
    el('p', { style: 'margin:0 0 16px;font:14px/1.5 system-ui,sans-serif;color:#475569;' }, PORTAL ? 'Use the username and temporary password from your school. First time? You will be asked to choose your own password.' : 'Sign in to continue'),
    chips,
    el('label', { for: 'elimu-user', style: LABEL }, 'Username'), user,
    el('label', { for: 'elimu-pass', style: LABEL }, 'Password'), passWrap,
    codeWrap, keyBox, msg, button,
    el('p', { style: 'margin:16px 0 0;text-align:center;font:13px system-ui,sans-serif;color:#64748b;' }, PORTAL ? 'Forgot your password? Ask the school office to reset it.' : ''));
  const brand = el('div', { style: 'text-align:center;margin-bottom:18px;color:#fff;' },
    el('div', { style: 'width:64px;height:64px;margin:0 auto 10px;border-radius:18px;background:#fbbf24;color:#064e3b;display:flex;align-items:center;justify-content:center;font:900 24px system-ui,sans-serif;box-shadow:0 10px 25px rgba(0,0,0,.3);' }, 'EH'),
    el('div', { style: 'font:800 20px system-ui,sans-serif;' }, PORTAL ? 'Student and Parent Portal' : 'Elimu Hub \u00D7 Elimu Library Kenya'),
    el('div', { style: 'margin-top:2px;font:13px system-ui,sans-serif;color:#a7f3d0;' }, PORTAL ? 'Your child\u2019s school life in one place' : 'PP1\u2013Grade 12 CBC school management'));
  const foot = el('p', { style: 'margin:16px 0 0;text-align:center;font:12px system-ui,sans-serif;color:#6ee7b7;' }, 'Your information is private and protected under the Kenya Data Protection Act (2019).');
  const overlay = el('div', { id: 'elimu-login', style: 'position:fixed;inset:0;z-index:99999;background:radial-gradient(circle at 20% 10%,#047857 0%,#064e3b 45%,#022c22 100%);display:none;flex-direction:column;align-items:center;justify-content:center;padding:20px 16px;overflow:auto;' }, brand, form, foot);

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

  // ---- each real role sees only the screens it is allowed to use (the sample screens stay hidden)
  const ROLE_MODULES = {
    PRINCIPAL: ['library', 'principal', 'admissions', 'analytics', 'assessment', 'records', 'teaching', 'admin', 'portal'],
    HOD: ['library', 'analytics', 'assessment', 'records', 'teaching', 'admin', 'portal'],
    TEACHER: ['library', 'analytics', 'assessment', 'records', 'teaching', 'admin', 'portal'],
    BURSAR: ['library', 'admin', 'portal'],
    ADMISSIONS_OFFICER: ['library', 'admissions', 'portal'],
  };
  const ROLE_HOME = { PRINCIPAL: 'principal', HOD: 'records', TEACHER: 'records', BURSAR: 'admin', ADMISSIONS_OFFICER: 'admissions' };
  let roleNavWatch = null;

  function applyRoleLayout() {
    const role = api.role;
    if (!role || !api.tenantId) return;
    // the demo role switcher, the sample "RBAC" card and the made-up counters are not for real accounts
    const rs = document.getElementById('global-role-select');
    if (rs) {
      if ([...rs.options].some((o) => o.value === role) && rs.value !== role) { rs.value = role; if (typeof window.onRoleSwitch === 'function') window.onRoleSwitch(); }
      if (rs.parentElement) rs.parentElement.style.display = 'none';
    }
    const card = document.getElementById('sidebar-rbac-card'); if (card) card.style.display = 'none';
    ['sidebar-entitlement-count', 'sidebar-audit-count'].forEach((id) => { const x = document.getElementById(id); if (x && x.parentElement) x.parentElement.style.display = 'none'; });
    const allowed = ROLE_MODULES[role];
    if (!allowed) return;   // parents and learners already hide the staff screens themselves
    document.querySelectorAll('nav.space-y-1 .nav-btn').forEach((b) => { b.style.display = allowed.includes(b.dataset.mod) ? '' : 'none'; });
    if (['BURSAR', 'PRINCIPAL', 'HOD', 'TEACHER'].includes(role)) DEMO_ADMIN.forEach((c) => { if (!c.dataset.live) c.style.display = 'none'; });
  }

  function startRoleLayout() {
    applyRoleLayout();
    const nav = document.querySelector('nav.space-y-1');
    if (nav && !roleNavWatch) { roleNavWatch = new MutationObserver(() => applyRoleLayout()); roleNavWatch.observe(nav, { childList: true }); }   // buttons added later by other screens
    setTimeout(applyRoleLayout, 400); setTimeout(applyRoleLayout, 1500);
    const home = ROLE_HOME[api.role];
    if (home) setTimeout(() => { if (document.getElementById('mod-' + home) && typeof window.switchModule === 'function') window.switchModule(home); }, 600);
  }
  document.addEventListener('elimu:signed-in', () => { if (api.me && !api.me.platform_admin) startRoleLayout(); });

  // the platform owner may look at the Elimu Library Store (a shop), never at a school's records
  function ownerMode() {
    const apply = () => {
      document.querySelectorAll('.nav-btn').forEach((b) => { if (b.dataset.mod !== 'library') b.style.display = 'none'; });
      const rs = document.getElementById('global-role-select'); if (rs && rs.parentElement) rs.parentElement.style.display = 'none';
      ['global-grade-sync', 'global-tenant-select'].forEach((id) => { const x = document.getElementById(id); if (x) x.style.display = 'none'; });
      if (typeof window.switchModule === 'function') window.switchModule('library');
    };
    apply(); setTimeout(apply, 400); setTimeout(apply, 1500);   // buttons added by other screens appear a moment later
  }

  // signed in but not part of any school: a platform administrator, or a person not yet added to a school
  function showNoSchool(admin) {
    keyBox.style.display = 'none'; codeWrap.style.display = 'none';
    const h = { style: 'margin:0 0 8px;font:800 22px system-ui,sans-serif;color:#064e3b;' };
    const p = { style: 'margin:0 0 12px;font:14px system-ui,sans-serif;color:#334155;line-height:1.5;' };
    form.replaceChildren(
      el('h1', h, admin ? 'Platform administrator' : 'No school linked yet'),
      el('p', p, admin
        ? 'You are signed in as the platform owner. School records (learners, fees, marks) are private to each school, so they are not shown here.'
        : 'Your login is not linked to a school yet. Ask your school principal to add you, then sign in again.'),
      admin ? el('p', { style: 'margin:0 0 16px;font:600 14px system-ui,sans-serif;color:#0f172a;line-height:1.5;' },
        'Use your private admin address to add schools, record subscription payments and open the platform console.') : '',
      el('button', { type: 'button', style: 'width:100%;padding:12px;border:0;border-radius:10px;background:#065f46;color:#fff;font:700 15px system-ui,sans-serif;cursor:pointer;', onclick: () => api.logout() }, 'Sign out'));
    overlay.style.display = 'flex';
  }

  // ---------------------------------------------------------------- change password (forced after a temporary one, or chosen)
  function showChangePassword(forced, done) {
    const cur = el('input', { type: 'password', autocomplete: 'current-password', style: FIELD });
    const n1 = el('input', { type: 'password', autocomplete: 'new-password', style: FIELD });
    const n2 = el('input', { type: 'password', autocomplete: 'new-password', style: FIELD });
    const note = el('p', { role: 'alert', style: 'min-height:20px;margin:0 0 10px;font:600 13px system-ui,sans-serif;color:#b91c1c;' });
    const go = el('button', { type: 'submit', style: 'width:100%;padding:12px;border:0;border-radius:10px;background:#065f46;color:#fff;font:700 15px system-ui,sans-serif;cursor:pointer;' }, 'Save new password');
    const close = () => ov.remove();
    const f = el('form', { novalidate: '', style: 'background:#fff;border-radius:18px;padding:28px;width:min(92vw,380px);box-shadow:0 20px 60px rgba(0,0,0,.35);' },
      el('h1', { style: 'margin:0 0 4px;font:800 22px system-ui,sans-serif;color:#064e3b;' }, forced ? 'Choose your own password' : 'Change password'),
      el('p', { style: 'margin:0 0 14px;font:14px system-ui,sans-serif;color:#475569;' }, forced ? 'You are using a temporary password. Set one only you know before you continue.' : 'Use at least 12 characters. A few words together is easy to remember.'),
      el('label', { style: LABEL }, forced ? 'Temporary password' : 'Current password'), cur,
      el('label', { style: LABEL }, 'New password (12 or more characters)'), n1,
      el('label', { style: LABEL }, 'Type the new password again'), n2, note, go);
    if (forced) f.append(el('button', { type: 'button', style: 'width:100%;margin-top:8px;padding:10px;border:0;background:none;color:#475569;font:600 13px system-ui,sans-serif;cursor:pointer;', onclick: () => api.logout() }, 'Sign out'));
    else f.append(el('button', { type: 'button', style: 'width:100%;margin-top:8px;padding:10px;border:0;background:none;color:#475569;font:600 13px system-ui,sans-serif;cursor:pointer;', onclick: close }, 'Cancel'));
    const ov = el('div', { style: 'position:fixed;inset:0;z-index:100000;background:rgba(6,78,59,.96);display:flex;align-items:center;justify-content:center;' }, f);
    f.addEventListener('submit', async (ev) => {
      ev.preventDefault(); note.style.color = '#b91c1c';
      if (n1.value !== n2.value) { note.textContent = 'The two new passwords are not the same.'; return; }
      go.disabled = true;
      const r = await api.request('/api/v1/auth/password/', { json: { current_password: cur.value, new_password: n1.value }, tenant: false });
      go.disabled = false;
      if (!r.ok) { note.textContent = (r.data && r.data.detail) || 'Could not change the password.'; return; }
      close(); if (done) done(); else if (typeof window.showToast === 'function') window.showToast('Password changed.', 'success');
    });
    document.body.append(ov); cur.focus();
  }
  api.showChangePassword = showChangePassword;

  async function afterLogin() {
    const r = await api.request('/api/v1/auth/me/', { tenant: false });
    if (!r.ok) return false;
    api.me = r.data;
    if (r.data.must_change_password) { overlay.style.display = 'none'; showChangePassword(true, () => afterLogin()); return true; }
    const all = r.data.memberships || [];
    const first = all.find((m) => m.subscription_active) || null;
    if (all.length && !first) { showExpired(all[0]); return true; }
    if (!all.length && !r.data.platform_admin) { showNoSchool(false); return true; }   // no school: never show the sample screens  // every school this user belongs to is unpaid
    api.tenantId = first ? first.tenant_id : null;
    api.role = first ? first.role : null;
    overlay.style.display = 'none';
    renderBadge(first);
    if (!all.length) ownerMode();   // platform owner: the shop only, no school screens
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
    const label = m ? `${api.me.username} · ${m.tenant_name} · ${m.role}` : `${api.me.username} · ${api.me.platform_admin ? 'platform owner' : 'no school'}`;
    badge.replaceChildren(el('span', {}, label), el('button', { type: 'button', style: 'border:0;border-radius:999px;padding:4px 10px;background:#fff;color:#064e3b;font:700 12px system-ui,sans-serif;cursor:pointer;', onclick: () => showChangePassword(false) }, 'Change password'), el('button', { type: 'button', style: 'border:0;border-radius:999px;padding:4px 10px;background:#fbbf24;color:#451a03;font:700 12px system-ui,sans-serif;cursor:pointer;', onclick: api.logout }, 'Sign out'));
    badge.style.display = 'flex';
    if (window.innerWidth < 640) {   // phones: a slim full-width bar that never hides the page's last lines
      const short = m ? `${api.me.username} · ${m.role}` : api.me.username;
      badge.firstChild.textContent = short;
      badge.firstChild.style.cssText = 'flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;';
      badge.style.left = '8px'; badge.style.right = '8px'; badge.style.bottom = '8px'; badge.style.gap = '6px'; badge.style.borderRadius = '16px';
      document.body.style.paddingBottom = '64px';
    }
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
    let r = await api.request('/api/v1/admissions/');
    // the server sends 25 at a time: keep reading the next pages so nothing is hidden (up to 8 pages)
    for (let n = 0; r.ok && r.data && r.data.next && n < 8; n += 1) {
      const more = await api.request(r.data.next.replace(/^https?:\/\/[^/]+/, ''));
      if (!more.ok) break;
      r = { ...r, data: { ...r.data, results: (r.data.results || []).concat(more.data.results || []), next: more.data.next } };
    }
    if (!r.ok) {
      state.admissions = [];
      renderAdmissionsQueue();
      // say why the list is empty instead of pretending there is nothing to show
      const list = document.getElementById('admissions-queue-list');
      if (list) {
        const why = r.status === 403 ? errorText(r) + ' (If you are the principal, sign in again and enter your authenticator code.)' : 'The server did not answer properly (' + errorText(r) + '). Check the terminal window running the server.';
        const box = mkEl('div', 'p-4 rounded-2xl border border-rose-300 bg-rose-50 text-xs text-rose-900 font-semibold', 'Could not load the applications: ' + why);
        list.replaceChildren(box);
      }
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
    if (!gv('adm-gender')) { showToast('Choose the learner\'s gender.', 'danger'); return; }
    fd.append('date_of_birth', gv('adm-dob'));
    fd.append('gender', gv('adm-gender'));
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

  document.addEventListener('elimu:signed-in', () => { if (api.tenantId && !['PARENT', 'LEARNER'].includes(api.role)) loadAdmissionQueue(); });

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
    document.dispatchEvent(new CustomEvent('elimu:catalog-updated'));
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
    mountTabs(panel, wrap);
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
    if (['PARENT', 'LEARNER'].includes(api.role)) return;   // parents and learners only use their own page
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

  // ---------------------------------------------------------------- e-Records: marks entry (DOM only, no innerHTML)
  const mk = { mounted: false, rows: [], assessment: null, stream: '' };
  const mke = {};

  function mkEl(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }
  function mkInput(type, cls, extra = {}) { const n = document.createElement('input'); n.type = type; n.className = cls; Object.assign(n, extra); return n; }
  const MFIELD = 'rounded-xl border border-slate-300 px-3 py-2 text-slate-800 text-xs';

  function mountTabs(panel, rollPane) {
    const marksPane = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    marksPane.style.display = 'none';
    const compPane = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    compPane.style.display = 'none';
    const repPane = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    repPane.style.display = 'none';
    const bar = mkEl('div', 'flex gap-2 mb-3');
    const mkTab = (label, pane) => { const b = mkEl('button', 'px-4 py-2 rounded-xl font-bold text-xs cursor-pointer border', label); b.type = 'button'; b.addEventListener('click', () => select(pane, b)); return b; };
    const tabs = [mkTab('Daily Roll-Call', rollPane), mkTab('Marks & Assessments', marksPane), mkTab('Competencies', compPane), mkTab('Term Report', repPane)];
    function select(pane, btn) {
      [rollPane, marksPane, compPane, repPane].forEach((p) => { p.style.display = p === pane ? '' : 'none'; });
      tabs.forEach((t) => { const on = t === btn; t.style.cssText = on ? 'background:#065f46;color:#fff;border-color:#065f46' : 'background:#fff;color:#334155;border-color:#cbd5e1'; });
    }
    bar.append(...tabs);
    panel.append(bar, rollPane, marksPane, compPane, repPane);
    select(rollPane, tabs[0]);
    mountMarks(marksPane);
    mountCompetencies(compPane);
    mountReport(repPane);
  }

  function mountMarks(pane) {
    if (mk.mounted) return;
    mk.mounted = true;
    pane.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Marks & Assessments'),
      mkEl('p', 'text-xs text-slate-500', 'Choose your subject and class, pick the assessment, type each learner\'s mark and save. The CBC level is worked out for you. Leave a box empty for a learner who did not sit.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 text-xs');
    mke.cls = mkEl('select', MFIELD + ' font-bold bg-slate-50');
    mke.assess = mkEl('select', MFIELD + ' font-bold bg-slate-50');
    const newBtn = mkEl('button', 'px-3 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold cursor-pointer', '+ New assessment');
    newBtn.type = 'button';
    bar.append(mke.cls, mke.assess, newBtn);

    mke.form = mkEl('div', 'flex flex-wrap items-end gap-2 p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs');
    mke.form.style.display = 'none';
    const lab = (t, input) => { const w = mkEl('label', 'flex flex-col gap-1 font-bold text-slate-700', t); w.append(input); return w; };
    mke.fName = mkInput('text', MFIELD, { placeholder: 'e.g. Term 3 End-of-Term Exam', maxLength: 100 });
    mke.fTerm = mkEl('select', MFIELD); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; mke.fTerm.append(o); });
    mke.fYear = mkInput('number', MFIELD, { min: 2000, max: 2100 }); mke.fYear.style.width = '90px';
    mke.fOut = mkInput('number', MFIELD, { min: 1, max: 1000, value: 100 }); mke.fOut.style.width = '90px';
    mke.fKind = mkEl('select', MFIELD); [['CAT', 'CAT'], ['MIDTERM', 'Mid-term'], ['SBA', 'SBA / practical'], ['ENDTERM', 'End-of-term'], ['OTHER', 'Other']].forEach(([v, n]) => { const o = mkEl('option', '', n); o.value = v; mke.fKind.append(o); });
    mke.fWeight = mkInput('number', MFIELD, { min: 0, max: 100, value: 0 }); mke.fWeight.style.width = '80px';
    const create = mkEl('button', 'px-4 py-2 rounded-xl bg-emerald-800 text-white font-bold cursor-pointer', 'Create');
    create.type = 'button';
    mke.form.append(lab('Name', mke.fName), lab('Type', mke.fKind), lab('Term', mke.fTerm), lab('Year', mke.fYear), lab('Out of', mke.fOut), lab('Weight %', mke.fWeight), create);

    mke.summary = mkEl('div', 'flex flex-wrap gap-2 text-xs font-bold');
    mke.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');
    mke.body = mkEl('div', 'divide-y divide-slate-100 border border-slate-200 rounded-xl');
    mke.save = mkEl('button', 'px-5 py-2.5 rounded-xl bg-emerald-800 hover:bg-emerald-900 text-white font-extrabold cursor-pointer disabled:opacity-40', 'Save marks');
    mke.save.type = 'button'; mke.save.disabled = true;
    pane.append(bar, mke.form, mke.summary, mke.msg, mke.body, mke.save);

    newBtn.addEventListener('click', () => { mke.form.style.display = mke.form.style.display === 'none' ? 'flex' : 'none'; });
    mke.cls.addEventListener('change', loadAssessments);
    mke.assess.addEventListener('change', loadEntry);
    create.addEventListener('click', createAssessment);
    mke.save.addEventListener('click', saveMarks);
  }

  const selectedClass = () => { const [sid, grade, stream] = (mke.cls.value || '||').split('|'); return { sid, grade, stream }; };

  async function initMarks() {
    if (['PARENT', 'LEARNER'].includes(api.role)) return;   // parents and learners only use their own page
    if (!api.tenantId || !mke.cls) return;
    const r = await api.request('/api/v1/marks/classes/');
    if (!r.ok) { mke.msg.textContent = r.status === 403 ? 'Marks entry is for teachers, heads of department and the principal.' : errorText(r); return; }
    mke.fYear.value = r.data.year;
    const list = r.data.results || [];
    mke.cls.replaceChildren(...list.map((c) => { const o = mkEl('option', '', `${c.subject} · ${c.grade} ${c.stream} (${c.learners})`); o.value = `${c.subject_id}|${c.grade}|${c.stream}`; return o; }));
    if (!list.length) { mke.msg.textContent = 'No subject has been assigned to you yet. Ask the principal.'; return; }
    await loadAssessments();
  }

  async function loadAssessments() {
    const { sid, grade } = selectedClass();
    mk.assessment = null; mk.rows = []; drawMarks();
    if (!sid) return;
    const r = await api.request(`/api/v1/marks/assessments/?subject=${encodeURIComponent(sid)}&grade=${encodeURIComponent(grade)}`);
    if (!r.ok) { mke.assess.replaceChildren(); mke.msg.textContent = errorText(r); return; }
    const list = r.data.results || [];
    mke.assess.replaceChildren(...list.map((a) => { const o = mkEl('option', '', `${a.name} · T${a.term} ${a.year} · /${a.out_of}`); o.value = a.id; return o; }));
    mke.msg.textContent = list.length ? '' : 'No assessment yet for this subject and grade. Click "+ New assessment".';
    if (list.length) await loadEntry();
  }

  async function createAssessment() {
    const { sid, grade } = selectedClass();
    const r = await api.request('/api/v1/marks/assessments/', { json: { subject_id: Number(sid), grade, name: mke.fName.value.trim(), term: Number(mke.fTerm.value), year: Number(mke.fYear.value), out_of: Number(mke.fOut.value), kind: mke.fKind.value, weight: Number(mke.fWeight.value || 0) } });
    if (!r.ok) { showToast('Not created: ' + errorText(r), 'danger'); return; }
    showToast('Assessment created.', 'success');
    mke.fName.value = ''; mke.form.style.display = 'none';
    await loadAssessments();
    mke.assess.value = r.data.id;
    await loadEntry();
  }

  async function loadEntry() {
    const { stream } = selectedClass();
    if (!mke.assess.value) return;
    const r = await api.request(`/api/v1/marks/entry/?assessment=${encodeURIComponent(mke.assess.value)}&stream=${encodeURIComponent(stream)}`);
    if (!r.ok) { mk.rows = []; mk.assessment = null; drawMarks(); mke.msg.textContent = errorText(r); return; }
    mk.assessment = r.data.assessment; mk.stream = stream;
    mk.rows = r.data.rows.map((x) => ({ ...x, input: x.score === null ? '' : String(x.score) }));
    mke.msg.textContent = '';
    drawMarks();
  }

  function markProblem(row) {
    if (row.input === '') return '';
    const v = Number(row.input);
    if (!Number.isFinite(v) || v < 0 || v > mk.assessment.out_of) return `0 to ${mk.assessment.out_of}`;
    if (!/^\d+(\.\d{1,2})?$/.test(row.input)) return 'max 2 decimals';
    return '';
  }

  function drawSummaryOnly() {
    const out = mk.assessment ? mk.assessment.out_of : 100;
    const nums = mk.rows.filter((r) => r.input !== '' && !markProblem(r)).map((r) => Number(r.input));
    const avg = nums.length ? (nums.reduce((a, b) => a + b, 0) / nums.length) : null;
    const pill = (t, bg) => { const p = mkEl('span', 'px-3 py-1 rounded-full text-white', t); p.style.background = bg; return p; };
    mke.summary.replaceChildren(
      pill(`Entered: ${nums.length}/${mk.rows.length}`, '#334155'),
      pill(`Average: ${avg === null ? '-' : (avg / out * 100).toFixed(1) + '%'}`, '#065f46'),
      pill(`Highest: ${nums.length ? Math.max(...nums) : '-'}`, '#1d4ed8'),
      pill(`Lowest: ${nums.length ? Math.min(...nums) : '-'}`, '#b45309'));
    mke.save.disabled = !mk.rows.length || mk.rows.some((r) => markProblem(r));
  }

  function drawMarks() {
    const out = mk.assessment ? mk.assessment.out_of : 100;
    drawSummaryOnly();
    mke.body.replaceChildren(...mk.rows.map((r) => {
      const row = mkEl('div', 'flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs');
      const who = mkEl('div'); who.append(mkEl('span', 'font-mono font-bold text-slate-500 mr-2', r.admission_number), mkEl('span', 'font-bold text-slate-900', r.full_name));
      const right = mkEl('div', 'flex items-center gap-2');
      const inp = mkInput('text', MFIELD, { value: r.input, placeholder: `/${out}`, inputMode: 'decimal' });
      inp.style.width = '90px';
      const problem = mkEl('span', 'text-rose-700 font-bold', markProblem(r));
      const level = mkEl('span', 'font-extrabold text-emerald-800 w-20 text-right', r.level ? `${r.level} · ${r.percent}%` : '');
      inp.addEventListener('input', () => { r.input = inp.value.trim(); r.level = ''; level.textContent = ''; problem.textContent = markProblem(r); drawSummaryOnly(); });
      right.append(inp, problem, level);
      row.append(who, right);
      return row;
    }));
  }

  async function saveMarks() {
    mke.save.disabled = true;
    const entries = mk.rows.map((r) => ({ learner_id: r.learner_id, score: r.input === '' ? null : r.input }));
    const r = await api.request('/api/v1/marks/entry/', { json: { assessment: mk.assessment.id, stream: mk.stream, entries } });
    if (r.ok) { showToast(`Marks saved: ${r.data.created} new, ${r.data.changed} corrected, ${r.data.cleared} cleared.`, 'success'); await loadEntry(); }
    else { showToast('Marks not saved: ' + errorText(r), 'danger'); mke.save.disabled = false; }
  }

  document.addEventListener('elimu:signed-in', () => { initMarks(); });

  // ---------------------------------------------------------------- e-Records: competency ratings (class teacher, once a term)
  const cp = { mounted: false, rows: [], comps: [], ratings: {}, term: 3, year: 2026 };
  const cpe = {};
  const LEVEL_STYLE = { EE: 'background:#047857;color:#fff', ME: 'background:#a7f3d0;color:#064e3b', AE: 'background:#fde68a;color:#78350f', BE: 'background:#fecdd3;color:#881337' };

  function mountCompetencies(pane) {
    if (cp.mounted) return;
    cp.mounted = true;
    pane.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Competency Ratings'),
      mkEl('p', 'text-xs text-slate-500', 'Once a term, rate each learner on the six core competencies: EE (exceeds), ME (meets), AE (approaches) or BE (below). Tap a level again to clear it.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 text-xs');
    cpe.cls = mkEl('select', MFIELD + ' font-bold bg-slate-50');
    cpe.term = mkEl('select', MFIELD + ' font-bold bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; cpe.term.append(o); });
    cpe.term.value = '3';
    bar.append(cpe.cls, cpe.term);
    cpe.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');
    cpe.body = mkEl('div', 'divide-y divide-slate-100 border border-slate-200 rounded-xl');
    cpe.save = mkEl('button', 'px-5 py-2.5 rounded-xl bg-emerald-800 hover:bg-emerald-900 text-white font-extrabold cursor-pointer disabled:opacity-40', 'Save ratings');
    cpe.save.type = 'button'; cpe.save.disabled = true;
    pane.append(bar, cpe.msg, cpe.body, cpe.save);
    cpe.cls.addEventListener('change', loadRatings);
    cpe.term.addEventListener('change', loadRatings);
    cpe.save.addEventListener('click', saveRatings);
  }

  async function initCompetencies() {
    if (['PARENT', 'LEARNER'].includes(api.role)) return;   // parents and learners only use their own page
    if (!api.tenantId || !cpe.cls) return;
    const r = await api.request('/api/v1/competencies/classes/');
    if (!r.ok) { cpe.msg.textContent = r.status === 403 ? 'Ratings are for teachers, heads of department and the principal.' : errorText(r); return; }
    cp.year = r.data.year;
    const list = r.data.results || [];
    cpe.cls.replaceChildren(...list.map((c) => { const o = mkEl('option', '', `${c.grade} ${c.stream} (${c.learners})`); o.value = `${c.grade}|${c.stream}`; return o; }));
    if (!list.length) { cpe.msg.textContent = 'No class has been assigned to you yet. Ask the principal.'; drawRatings(); return; }
    await loadRatings();
  }

  async function loadRatings() {
    const [grade, stream] = (cpe.cls.value || '|').split('|');
    cp.rows = []; cp.ratings = {}; drawRatings();
    if (!grade) return;
    cpe.msg.textContent = 'Loading...';
    const r = await api.request(`/api/v1/competencies/?grade=${encodeURIComponent(grade)}&stream=${encodeURIComponent(stream)}&term=${cpe.term.value}&year=${cp.year}`);
    if (!r.ok) { cpe.msg.textContent = r.status === 403 ? 'You are not assigned to this class.' : errorText(r); return; }
    cp.rows = r.data.rows; cp.comps = r.data.competencies; cp.grade = grade; cp.stream = stream;
    cp.ratings = {};
    cp.rows.forEach((x) => { cp.ratings[x.learner_id] = { ...x.ratings }; });
    cpe.msg.textContent = cp.rows.length ? '' : 'No learners in this class yet.';
    drawRatings();
  }

  function drawRatings() {
    const rows = cp.rows.map((x) => {
      const row = mkEl('div', 'p-3 space-y-2');
      row.append(mkEl('p', 'text-sm font-bold text-slate-900', `${x.full_name} · ${x.admission_number}`));
      const grid = mkEl('div', 'grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1');
      cp.comps.forEach((c) => {
        const line = mkEl('div', 'flex items-center justify-between gap-2 text-xs');
        line.append(mkEl('span', 'font-semibold text-slate-700', c.name));
        const group = mkEl('span', 'flex gap-1');
        ['EE', 'ME', 'AE', 'BE'].forEach((lv) => {
          const b = mkEl('button', 'px-2 py-1 rounded-lg font-bold border cursor-pointer', lv); b.type = 'button';
          b.style.cssText = cp.ratings[x.learner_id][c.code] === lv ? LEVEL_STYLE[lv] : 'background:#fff;color:#64748b;border-color:#cbd5e1';
          b.addEventListener('click', () => {
            const cur = cp.ratings[x.learner_id];
            if (cur[c.code] === lv) delete cur[c.code]; else cur[c.code] = lv;
            drawRatings(); cpe.save.disabled = false;
          });
          group.append(b);
        });
        line.append(group); grid.append(line);
      });
      row.append(grid); return row;
    });
    cpe.body.replaceChildren(...rows);
  }

  async function saveRatings() {
    cpe.save.disabled = true;
    const entries = cp.rows.map((x) => {
      const mine = cp.ratings[x.learner_id], ratings = {};
      cp.comps.forEach((c) => { ratings[c.code] = mine[c.code] || null; });   // null clears a rating the teacher removed
      return { learner_id: x.learner_id, ratings };
    });
    const r = await api.request('/api/v1/competencies/', { json: { grade: cp.grade, stream: cp.stream, term: Number(cpe.term.value), year: cp.year, entries } });
    if (r.ok) { showToast(`Ratings saved: ${r.data.created} new, ${r.data.changed} changed, ${r.data.cleared} cleared.`, 'success'); await loadRatings(); }
    else { showToast('Ratings not saved: ' + errorText(r), 'danger'); cpe.save.disabled = false; }
  }

  document.addEventListener('elimu:signed-in', () => { initCompetencies(); });

  // ---------------------------------------------------------------- e-Records: term report (weighted scores and class position)
  const rp = { mounted: false };
  const rpe = {};

  function mountReport(pane) {
    if (rp.mounted) return;
    rp.mounted = true;
    pane.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Term Report'),
      mkEl('p', 'text-xs text-slate-500', 'Each learner\'s score per subject, combined by the assessment weights (CAT 20%, End-term 60% and so on), with the CBC level and class position. For the class teacher, heads of department and the principal.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 text-xs');
    rpe.cls = mkEl('select', MFIELD + ' font-bold bg-slate-50');
    rpe.term = mkEl('select', MFIELD + ' font-bold bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; rpe.term.append(o); });
    rpe.term.value = '3';
    bar.append(rpe.cls, rpe.term);
    rpe.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');
    rpe.body = mkEl('div', 'overflow-x-auto border border-slate-200 rounded-xl');
    rpe.note = mkEl('p', 'text-[11px] text-slate-500', '* The learner missed an assessment, so the score uses the ones they sat. "avg" means no weights were set, so it is a plain average.');
    pane.append(bar, rpe.msg, rpe.body, rpe.note);
    rpe.cls.addEventListener('change', loadReport);
    rpe.term.addEventListener('change', loadReport);
  }

  async function initReport() {
    if (['PARENT', 'LEARNER'].includes(api.role)) return;   // parents and learners only use their own page
    if (!api.tenantId || !rpe.cls) return;
    const r = await api.request('/api/v1/competencies/classes/');
    if (!r.ok) { rpe.msg.textContent = r.status === 403 ? 'The term report is for teachers, heads of department and the principal.' : errorText(r); return; }
    rp.year = r.data.year;
    const list = r.data.results || [];
    rpe.cls.replaceChildren(...list.map((c) => { const o = mkEl('option', '', `${c.grade} ${c.stream} (${c.learners})`); o.value = `${c.grade}|${c.stream}`; return o; }));
    if (!list.length) { rpe.msg.textContent = 'No class has been assigned to you yet. Ask the principal.'; return; }
    await loadReport();
  }

  async function loadReport() {
    const [grade, stream] = (rpe.cls.value || '|').split('|');
    rpe.body.replaceChildren();
    if (!grade) return;
    rpe.msg.textContent = 'Loading...';
    const r = await api.request(`/api/v1/marks/report/?grade=${encodeURIComponent(grade)}&stream=${encodeURIComponent(stream)}&term=${rpe.term.value}&year=${rp.year}`);
    if (!r.ok) { rpe.msg.textContent = r.status === 403 ? 'The term report is only for the class teacher of this class.' : errorText(r); return; }
    const d = r.data;
    rpe.msg.textContent = !d.subjects.length ? 'No assessments for this term yet.' : '';
    const table = mkEl('table', 'w-full text-left border-collapse text-xs');
    const head = mkEl('tr', 'bg-slate-50 text-[11px] font-bold uppercase text-slate-500 border-b border-slate-200');
    ['Pos', 'Learner', ...d.subjects, 'Overall'].forEach((h) => head.append(mkEl('th', 'py-2 px-3', h)));
    const thead = mkEl('thead'); thead.append(head);
    const tbody = mkEl('tbody', 'divide-y divide-slate-100');
    d.rows.slice().sort((a, b) => (a.position || 9999) - (b.position || 9999)).forEach((x) => {
      const tr = mkEl('tr');
      tr.append(mkEl('td', 'py-2 px-3 font-extrabold', x.position ? `${x.position}/${d.class_size}` : '-'), mkEl('td', 'py-2 px-3 font-bold', `${x.full_name} · ${x.admission_number}`));
      d.subjects.forEach((s) => {
        const v = x.scores[s];
        tr.append(mkEl('td', 'py-2 px-3 font-mono', v ? `${v.percent}% ${v.level}${v.complete ? '' : ' *'}${v.basis === 'average' ? ' avg' : ''}` : '-'));
      });
      tr.append(mkEl('td', 'py-2 px-3 font-mono font-extrabold', x.overall ? `${x.overall.percent}% ${x.overall.level}` : '-'));
      tbody.append(tr);
    });
    table.append(thead, tbody); const rwrap = mkEl('div', 'overflow-x-auto border border-slate-200 rounded-xl'); rwrap.append(table); rpe.body.replaceChildren(rwrap);
  }

  document.addEventListener('elimu:signed-in', () => { initReport(); });

  // ---------------------------------------------------------------- parents: their own child's report and school fees (read-only)
  const pa = { built: false };
  const kesP = (n) => 'KES ' + Number(n || 0).toLocaleString('en-KE', { maximumFractionDigits: 2 });

  function buildParent() {
    if (pa.built) return;
    pa.built = true;
    const container = document.getElementById('mod-records').parentElement;
    const section = mkEl('section', 'module-panel hidden space-y-6'); section.id = 'mod-parent';
    const card = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    card.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'My Child'),
      mkEl('p', 'text-xs text-slate-500', 'Your child\'s term report and school fees. This page is read-only.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 text-xs');
    pa.kid = mkEl('select', MFIELD + ' font-bold bg-slate-50');
    pa.term = mkEl('select', MFIELD + ' font-bold bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; pa.term.append(o); });
    pa.term.value = '3';
    bar.append(pa.kid, pa.term);
    pa.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');
    pa.report = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    pa.fees = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    pa.lib = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    pa.notices = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    pa.timetable = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    card.append(pa.notices, bar, pa.msg, pa.report, pa.fees, pa.timetable, pa.lib); section.append(card); container.append(section);
    const nav = document.querySelector('nav.space-y-1');
    // a parent only needs this page, so the staff modules are hidden from them
    nav.querySelectorAll('.nav-btn').forEach((b) => { b.style.display = 'none'; });
    const btn = mkEl('button', 'nav-btn w-full flex items-center justify-between px-3 py-2.5 rounded-xl transition cursor-pointer'); btn.type = 'button'; btn.dataset.mod = 'parent';
    btn.append(mkEl('span', '', 'My Child'));
    btn.addEventListener('click', () => window.switchModule('parent'));
    nav.prepend(btn);
    pa.kid.addEventListener('change', loadParent);
    pa.term.addEventListener('change', loadParent);
  }

  async function initParent() {
    if (api.role !== 'PARENT' || !api.tenantId) return;
    buildParent();
    window.switchModule('parent');
    loadParentNotices();
    const r = await api.request('/api/v1/parent/children/');
    if (!r.ok) { pa.msg.textContent = errorText(r); return; }
    const kids = r.data.results || [];
    pa.kids = kids;
    pa.kid.replaceChildren(...kids.map((k) => { const o = mkEl('option', '', `${k.full_name} · ${k.grade} ${k.stream}`); o.value = k.learner_id; return o; }));
    if (!kids.length) { pa.msg.textContent = 'No child is linked to your account yet. Please ask the school office to link your child.'; return; }
    await loadParent();
  }

  function renderFamilyReport(R, rep) {
    R.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'Term report'));
    if (!rep.ok) R.append(mkEl('p', 'text-slate-500', errorText(rep)));
    else if (!rep.data.subjects.length) R.append(mkEl('p', 'text-slate-500', 'No results have been entered for this term yet.'));
    else {
      rep.data.subjects.forEach((s) => {
        const v = rep.data.scores[s];
        const line = mkEl('div', 'flex justify-between border-b border-slate-100 py-1');
        line.append(mkEl('span', 'font-semibold text-slate-700', s), mkEl('span', 'font-mono font-bold', v ? `${v.percent}% · ${v.level}${v.complete ? '' : ' (some assessments not sat)'}` : 'not yet'));
        R.append(line);
      });
      const o = rep.data.overall;
      R.append(mkEl('p', 'font-extrabold text-slate-900 pt-1', o ? `Overall ${o.percent}% · ${o.level} · Position ${rep.data.position} of ${rep.data.class_size}` : 'Overall: not available yet'));
    }
  }

  // ---- payment request: sends an M-Pesa prompt to a phone, then waits for the answer
  async function requestFeePayment(learnerId, term, year, balance, done) {
    const am = prompt(`How much to pay now, in KES? (balance ${Math.round(balance).toLocaleString()})`, String(Math.max(0, Math.floor(balance))));
    if (am === null) return;
    const ph = prompt('M-Pesa number to send the request to, like 0712345678. Leave empty to use the number the school has on file.', '');
    if (ph === null) return;
    const r = await api.request('/api/v1/fees/stk/', { json: { learner_id: learnerId, term, year, amount: am.trim(), phone: ph.trim() } });
    if (!r.ok) { showToast('Not sent: ' + errorText(r), 'danger'); return; }
    const id = r.data.id;
    if (r.data.simulated) {
      const ok = confirm('TEST MODE (no real money). Press OK to pretend the parent approved the payment, or Cancel to pretend they declined.');
      await api.request(`/api/v1/fees/stk/${id}/simulate/`, { json: { outcome: ok ? 'pay' : 'cancel' } });
    } else showToast('Request sent. Approve it on the phone with your M-Pesa PIN.', 'success');
    for (let i = 0; i < 25; i += 1) {
      const s = await api.request(`/api/v1/fees/stk/${id}/`, { method: 'GET' });
      if (s.ok && s.data.status === 'PAID') { showToast(`Payment received (${s.data.receipt}). Thank you.`, 'success'); if (done) await done(); return; }
      if (s.ok && s.data.status !== 'PENDING') { showToast(`Not paid: ${s.data.message || s.data.status_name}`, 'danger'); return; }
      await new Promise((res) => setTimeout(res, 4000));
    }
    showToast('Still waiting. If you approved the prompt, the payment will show up shortly.', 'info');
  }

  function renderFamilyFees(F, fee, learnerId, onPaid) {
    F.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'School fees'));
    if (!fee.ok) { F.append(mkEl('p', 'text-slate-500', errorText(fee))); return; }
    const f = fee.data;
    if (!f.terms.length) F.append(mkEl('p', 'text-slate-500', 'No fees have been set for this year yet.'));
    else { const owing = f.terms.reduce((a, x) => a + x.balance, 0); F.append(mkEl('p', 'text-sm font-extrabold ' + (owing > 0 ? 'text-rose-700' : 'text-emerald-700'), owing > 0 ? `Fee balance for ${new Date().getFullYear()}: ${kesP(owing)}` : `Fees for ${new Date().getFullYear()} are fully paid`)); }
    f.terms.forEach((t) => {
      const line = mkEl('div', 'flex flex-wrap justify-between gap-2 border-b border-slate-100 py-1');
      line.append(mkEl('span', 'font-bold text-slate-800', `Term ${t.term}`), mkEl('span', 'font-mono', `Charged ${kesP(t.charged)} · Paid ${kesP(t.paid)}`),
        mkEl('span', 'font-mono font-extrabold ' + (t.balance > 0 ? 'text-rose-700' : 'text-emerald-700'), t.balance > 0 ? `Balance ${kesP(t.balance)}` : 'Cleared'));
      F.append(line);
    });
    if (f.items.length) { F.append(mkEl('p', 'font-bold text-slate-700 pt-2', `What Term ${f.term} covers`)); f.items.forEach((i) => F.append(mkEl('p', 'font-mono', `${i.name}: ${kesP(i.amount)}`))); }
    if (f.payments.length) {
      F.append(mkEl('p', 'font-bold text-slate-700 pt-2', `Payments received in Term ${f.term}`));
      f.payments.forEach((p) => F.append(mkEl('p', 'font-mono' + (p.reversed ? ' line-through text-slate-400' : ''), `${p.received_on} · ${p.source}${p.reference ? ' ' + p.reference : ''} · ${kesP(p.amount)}${p.reversed ? ' (reversed)' : ''}`)));
    }
    const due = f.terms.find((t) => t.balance > 0);
    if (due) {
      const box = mkEl('div', 'pt-2 space-y-1');
      F.append(box);
      api.request('/api/v1/fees/stk/info/', { method: 'GET' }).then((r) => {
        const i = r.ok ? r.data : { online: false, mpesa: false };
        if (i.online && learnerId && api.role === 'PARENT') {
          const pb = mkEl('button', 'px-4 py-2 rounded-xl bg-emerald-800 text-white font-bold cursor-pointer', `Pay Term ${due.term} fees now (M-Pesa)`); pb.type = 'button';
          pb.addEventListener('click', () => requestFeePayment(learnerId, due.term, f.year, due.balance, onPaid));
          box.append(pb, mkEl('p', 'text-[11px] text-slate-500', 'You will get an M-Pesa prompt on your phone. Enter your PIN to pay. It will appear here once paid.'));
        } else if (i.mpesa) {
          box.append(mkEl('p', 'text-[11px] text-slate-600', `Pay by M-Pesa to ${i.kind === 'BUYGOODS' ? 'Till number' : 'Paybill'} ${i.number}. Use ${f.learner.admission_number} as the account number. The school records it and it will appear here.`));
        } else {
          box.append(mkEl('p', 'text-[11px] text-slate-600', 'Please pay at the school office or the school\'s bank account and keep the receipt. The bursar will record the payment and it will appear here.'));
        }
      });
    }
  }

  async function loadParent() {
    const id = pa.kid.value, year = new Date().getFullYear();
    if (!id) return;
    pa.msg.textContent = 'Loading...';
    loadParentTimetable((pa.kids || []).find((k) => k.learner_id === id));
    const q = `learner_id=${encodeURIComponent(id)}&term=${pa.term.value}&year=${year}`;
    const [rep, fee] = await Promise.all([api.request('/api/v1/parent/report/?' + q), api.request('/api/v1/parent/fees/?' + q)]);
    pa.msg.textContent = '';

    renderFamilyReport(pa.report, rep);
    renderFamilyFees(pa.fees, fee, id, loadParent);
    renderParentLibrary();
  }

  // the library resources written for the grade this parent's child is in (the store, narrowed to one grade)
  function renderParentLibrary() {
    if (!pa.lib || !pa.kids) return;
    const kid = pa.kids.find((k) => k.learner_id === pa.kid.value);
    pa.lib.replaceChildren();
    if (!kid) return;
    pa.lib.append(mkEl('p', 'text-sm font-extrabold text-slate-900', `Library for ${kid.grade}`));
    const items = (state.libraryResources || []).filter((x) => x.grade === kid.grade);
    if (!items.length) { pa.lib.append(mkEl('p', 'text-slate-500', `No library resources for ${kid.grade} yet.`)); return; }
    items.forEach((x) => {
      const row = mkEl('div', 'flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 py-2');
      const info = mkEl('div', 'space-y-0.5'); info.append(mkEl('p', 'font-bold text-slate-800', x.title), mkEl('p', 'text-slate-500', [x.subject, x.category, x.pages ? `${x.pages} pages` : ''].filter(Boolean).join(' \u00B7 ')));
      if (x.excerpt && !x.owned) info.append(mkEl('p', 'text-slate-600 italic', x.excerpt));
      const b = mkEl('button', 'px-3 py-1.5 rounded-lg font-bold text-xs cursor-pointer border border-emerald-800 bg-emerald-800 text-white', x.owned ? 'Download' : `Buy for ${kesP(x.price)}`); b.type = 'button';
      b.addEventListener('click', () => (x.owned ? window.downloadSignedResource(x.id) : window.buyNowResource(x.id)));
      row.append(info, b); pa.lib.append(row);
    });
  }
  document.addEventListener('elimu:catalog-updated', () => { if (pa.built) renderParentLibrary(); });
  document.addEventListener('elimu:signed-in', () => { initParent(); });

  // ---------------------------------------------------------------- principal: read-only view of everything in the school
  const pr = { built: false, tab: 'overview', before: null };
  const dayName = (iso) => (iso ? new Date(iso).toLocaleDateString('en-KE', { day: 'numeric', month: 'short', year: 'numeric' }) : 'never');
  const chip = (txt, bg, fg) => { const s = mkEl('span', 'px-2.5 py-1 rounded-lg font-bold text-[11px]', txt); s.style.background = bg; s.style.color = fg; return s; };
  const statCard = (label, big, small) => { const d = mkEl('div', 'p-3.5 rounded-2xl bg-slate-50 border border-slate-200'); d.append(mkEl('p', 'text-[11px] font-bold text-slate-500', label), mkEl('p', 'text-xl font-extrabold text-slate-900 font-mono mt-0.5', big), mkEl('p', 'text-[11px] text-slate-500', small || '')); return d; };
  const block = (title, ...kids) => { const d = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-1 text-xs'); d.append(mkEl('p', 'text-sm font-extrabold text-slate-900', title), ...kids); return d; };
  // a proper table: headers + rows of cells (text or elements). Scrolls sideways inside its own box on a phone.
  const dTable = (headers, rows, empty) => {
    const wrap = mkEl('div', 'overflow-x-auto border border-slate-200 rounded-xl');
    if (!rows.length) { wrap.append(mkEl('p', 'p-3 text-xs text-slate-500', empty || 'Nothing to show yet.')); return wrap; }
    const t = mkEl('table', 'w-full text-left border-collapse text-xs');
    const hr = mkEl('tr', 'bg-slate-50 text-[11px] font-bold uppercase text-slate-500 border-b border-slate-200');
    headers.forEach((h) => hr.append(mkEl('th', 'py-2 px-3 whitespace-nowrap', h)));
    const th = mkEl('thead'); th.append(hr);
    const tb = mkEl('tbody', 'divide-y divide-slate-100');
    rows.forEach((r) => { const tr = mkEl('tr', r.cls || ''); (r.cells || r).forEach((c, i) => { const td = mkEl('td', 'py-2 px-3 align-top' + (r.mono && r.mono.includes(i) ? ' font-mono' : '')); if (c instanceof Node) td.append(c); else td.textContent = c == null ? '' : String(c); tr.append(td); }); tb.append(tr); });
    t.append(th, tb); wrap.append(t); return wrap;
  };
  const dBtns = (...b) => { const s = mkEl('span', 'flex flex-wrap gap-1.5'); s.append(...b); return s; };
  const line = (a, b, cls = '') => { const d = mkEl('div', 'flex flex-wrap justify-between gap-2 border-b border-slate-100 py-1 ' + cls); d.append(mkEl('span', 'font-semibold text-slate-700', a), mkEl('span', 'font-mono', b)); return d; };

  function buildPrincipal() {
    if (pr.built) return;
    pr.built = true;
    const container = document.getElementById('mod-records').parentElement;
    const section = mkEl('section', 'module-panel hidden space-y-6'); section.id = 'mod-principal';
    const card = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    card.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Principal Overview'),
      mkEl('p', 'text-xs text-slate-500', 'A read-only window onto everything in your school. Nothing here changes any record. Phone numbers are masked.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2'); pr.tabs = {};
    [['overview', 'Overview'], ['staff', 'Staff'], ['activity', 'Activity log'], ['sms', 'SMS to guardians'], ['learners', 'Learners'], ['manage', 'Manage']].forEach(([k, n]) => {
      const b = mkEl('button', 'px-4 py-2 rounded-xl font-bold text-xs cursor-pointer border', n); b.type = 'button'; b.addEventListener('click', () => showPrincipalTab(k)); pr.tabs[k] = b; bar.append(b);
    });
    pr.term = mkEl('select', MFIELD + ' font-bold bg-slate-50 text-xs'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; pr.term.append(o); }); pr.term.value = '3';
    pr.term.addEventListener('change', () => { if (pr.tab === 'overview') loadPrincipalOverview(); });
    bar.append(pr.term);
    pr.body = mkEl('div', 'space-y-3');
    card.append(bar, pr.body); section.append(card); container.append(section);
    const nav = document.querySelector('nav.space-y-1');
    const btn = mkEl('button', 'nav-btn w-full flex items-center justify-between px-3 py-2.5 rounded-xl transition cursor-pointer'); btn.type = 'button'; btn.dataset.mod = 'principal';
    btn.append(mkEl('span', '', 'Principal Overview')); btn.addEventListener('click', () => window.switchModule('principal'));
    nav.prepend(btn);
  }

  function showPrincipalTab(k) {
    pr.tab = k; pr.before = null;
    if (k !== 'manage') pr.secret = null;   // a shown temporary password never lingers
    Object.entries(pr.tabs).forEach(([n, b]) => { b.style.cssText = n === k ? 'background:#065f46;color:#fff;border-color:#065f46' : 'background:#fff;color:#334155;border-color:#cbd5e1'; });
    pr.term.style.display = k === 'overview' ? '' : 'none';
    pr.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    ({ overview: loadPrincipalOverview, staff: loadPrincipalStaff, activity: loadPrincipalActivity, sms: loadPrincipalSms, learners: loadPrincipalLearners, manage: loadPrincipalManage })[k]();
  }

  async function initPrincipal() {
    if (api.role !== 'PRINCIPAL' || !api.tenantId) return;
    buildPrincipal();
    window.switchModule('principal');
    showPrincipalTab('overview');
  }

  async function pget(path) {
    const r = await api.request(path);
    if (!r.ok) { pr.body.replaceChildren(mkEl('p', 'text-xs font-semibold text-rose-700', r.status === 403 ? 'This page is for the principal only.' : errorText(r))); return null; }
    return r.data;
  }

  async function loadPrincipalOverview() {
    const d = await pget(`/api/v1/principal/overview/?term=${pr.term.value}&year=${new Date().getFullYear()}`);
    if (!d) return;
    const out = [];
    const sc = d.school, subBg = !sc.active ? ['#fecdd3', '#881337'] : sc.days_left <= 7 ? ['#fde68a', '#78350f'] : ['#a7f3d0', '#064e3b'];
    const head = mkEl('div', 'flex flex-wrap items-center gap-2'); head.append(mkEl('span', 'text-sm font-extrabold text-slate-900', sc.name),
      chip(sc.active ? `Subscription active until ${dayName(sc.paid_until)} (${sc.days_left} days left)` : 'Subscription ended', subBg[0], subBg[1]));
    out.push(head);

    const submitted = d.roll_call.classes.filter((c) => c.submitted).length;
    const staffN = Object.entries(d.people.staff).reduce((a, [, n]) => a + n, 0);
    const cards = mkEl('div', 'grid grid-cols-2 lg:grid-cols-3 gap-3');
    cards.append(statCard('Learners', String(d.people.learners), `${d.people.parents_linked} with a parent login`),
      statCard('Staff', String(staffN), Object.entries(d.people.staff).filter(([r]) => !['PARENT', 'LEARNER'].includes(r)).map(([r, n]) => `${n} ${r.toLowerCase()}`).join(' · ')),
      statCard('Roll-call today', `${submitted}/${d.roll_call.classes.length}`, 'classes done'),
      statCard(`Fees, Term ${d.term}`, d.fees.collected_pct === null ? '-' : `${d.fees.collected_pct}%`, `${kesP(d.fees.collected)} of ${kesP(d.fees.charged)}`),
      statCard('Marks entered', String(d.marks.marks), `${d.marks.assessments} assessments in Term ${d.term}`),
      statCard('Admissions', String(Object.values(d.admissions).reduce((a, n) => a + n, 0)), Object.entries(d.admissions).map(([s, n]) => `${n} ${s.toLowerCase().replace(/_/g, ' ')}`).join(' · ')));
    out.push(cards);

    // things that need attention
    const todo = [];
    d.roll_call.missing.forEach((c) => todo.push(`Roll-call not taken today: ${c}`));
    d.marks.without_marks.forEach((a) => todo.push(`No marks yet: ${a.name} (${a.subject}, ${a.grade})`));
    d.marks.weights_not_100.forEach((w) => todo.push(`Weights add up to ${w.total}%, not 100%: ${w.subject}, ${w.grade}`));
    if (d.sms.failed_week) todo.push(`${d.sms.failed_week} guardian SMS failed in the last 7 days`);
    if (d.people.learners_without_parent) todo.push(`${d.people.learners_without_parent} learners have no parent login linked`);
    if (!sc.active || sc.days_left <= 7) todo.push(sc.active ? `Subscription ends in ${sc.days_left} days` : 'Subscription has ended');
    const attention = block('Needs attention', ...(todo.length ? todo.map((t) => mkEl('p', 'text-amber-900 bg-amber-50 border border-amber-200 rounded-lg px-3 py-1.5', t)) : [mkEl('p', 'text-emerald-700 font-bold', 'Nothing needs attention right now.')]));
    out.push(attention);

    const rc = block(`Roll-call today (${d.today})`);
    rc.append(dTable(['Class', 'Class teacher', 'Present', 'Absent', 'Late', 'Excused', 'Status'],
      d.roll_call.classes.map((c) => ({ cells: [`${c.grade} ${c.stream}`, c.class_teacher, c.submitted ? c.present : '-', c.submitted ? c.absent : '-', c.submitted ? c.late : '-', c.submitted ? c.excused : '-', c.submitted ? 'Done' : 'not taken yet'], cls: c.submitted ? '' : 'text-rose-700' })),
      'No learners enrolled yet.'));
    out.push(rc);

    const fe = block(`Fees, Term ${d.term} ${d.year}`,
      dTable(['Charged', 'Collected', 'Outstanding'], [{ cells: [kesP(d.fees.charged), kesP(d.fees.collected), kesP(d.fees.outstanding)], mono: [0, 1, 2] }]));
    if (d.fees.top_balances.length) {
      fe.append(mkEl('p', 'font-bold text-slate-700 pt-2', 'Largest balances'),
        dTable(['Learner', 'Adm no', 'Grade', 'Balance'], d.fees.top_balances.map((b) => ({ cells: [b.name, b.admission_number || '', b.grade, kesP(b.balance)], mono: [3] }))));
    }
    out.push(fe);

    const lv = block('Learners by grade', dTable(['Grade', 'Learners'], d.people.by_grade.map((g) => [g.grade, g.n]))); out.push(lv);
    const sub = block('Subscription payments', mkEl('p', 'text-slate-600', `Monthly fee: ${kesP(sc.monthly_fee)}`),
      dTable(['Receipt', 'Paid until', 'Amount'], sc.payments.map((p) => ({ cells: [p.receipt, p.until, kesP(p.amount)], mono: [0, 2] })), 'No payments yet.')); out.push(sub);
    pr.body.replaceChildren(...out);
  }

  async function loadPrincipalStaff() {
    const d = await pget('/api/v1/principal/staff/'); if (!d) return;
    pr.body.replaceChildren(dTable(['Name', 'Username', 'Role', 'Status', 'Last sign-in', 'Class teacher of', 'Teaches'],
      d.results.map((s) => [s.name || s.username, s.username, s.role_name, s.active ? 'Active' : 'Inactive', dayName(s.last_login), s.class_teacher_of.join(', ') || '-', s.teaches.join('; ') || '-']), 'No staff yet.'));
  }

  async function loadPrincipalActivity(more) {
    const cat = pr.cat ? pr.cat.value : 'ALL';
    const d = await pget(`/api/v1/principal/activity/?category=${cat}&limit=50` + (more && pr.before ? `&before=${pr.before}` : '')); if (!d) return;
    if (!more) {
      pr.cat = mkEl('select', MFIELD + ' font-bold bg-slate-50 text-xs');
      [['ALL', 'Everything'], ['ATTENDANCE', 'Roll-call'], ['MARKS', 'Marks and competencies'], ['FEES', 'Fees and subscription'], ['ADMISSIONS', 'Admissions'], ['LIBRARY', 'Library and M-Pesa'], ['SECURITY', 'Sign-ins and security']]
        .forEach(([v, n]) => { const o = mkEl('option', '', n); o.value = v; pr.cat.append(o); });
      pr.cat.value = cat; pr.cat.addEventListener('change', () => { pr.before = null; loadPrincipalActivity(false); });
      pr.list = mkEl('div', ''); pr.moreBtn = mkEl('button', 'px-4 py-2 rounded-xl border border-slate-300 font-bold text-xs cursor-pointer', 'Load older'); pr.moreBtn.type = 'button';
      pr.moreBtn.addEventListener('click', () => loadPrincipalActivity(true));
      pr.body.replaceChildren(pr.cat, pr.list, pr.moreBtn);
    }
    pr.rows = more ? (pr.rows || []).concat(d.results) : d.results;
    pr.list.replaceChildren(dTable(['When', 'Who', 'Action', 'Record', 'Details'], pr.rows.map((r) => [new Date(r.at).toLocaleString('en-KE'), r.who, r.action, r.object,
      Object.entries(r.details || {}).map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' · ')]), 'No activity in this category yet.'));
    pr.before = d.next_before; pr.moreBtn.style.display = d.next_before ? '' : 'none';
  }

  async function loadPrincipalSms() {
    const d = await pget('/api/v1/principal/sms/'); if (!d) return;
    pr.body.replaceChildren(dTable(['Date', 'Learner', 'Type', 'Status', 'Message', 'Problem'],
      d.results.map((x) => [x.date, x.learner, x.kind, x.status_name, x.message, x.error || '']), 'No SMS have been queued yet.'));
  }

  async function loadPrincipalLearners() {
    const d = await pget('/api/v1/principal/learners/'); if (!d) return;
    const search = mkInput('search', MFIELD, { placeholder: 'Search name or admission number' }); search.style.width = '260px';
    const list = mkEl('div', '');
    const reload = async () => { const r = await api.request('/api/v1/principal/learners/?q=' + encodeURIComponent(search.value.trim())); if (r.ok) { rows = r.data.results; draw(rows); } };
    let rows = d.results;
    const editBtn = (l) => {
      const b = mkEl('button', 'px-3 py-1.5 rounded-lg font-bold text-xs cursor-pointer border border-emerald-800 text-emerald-800', 'Edit'); b.type = 'button';
      b.addEventListener('click', async () => {
        const g = prompt(`Gender for ${l.full_name}: type F for Female or M for Male (leave empty to keep as is)`, l.gender_code || '');
        if (g === null) return;
        const body = {};
        const gv = g.trim().toUpperCase();
        if (gv && gv !== (l.gender_code || '')) body.gender = gv;
        const u = prompt(`NEMIS UPI for ${l.full_name} (leave empty to keep as is)`, '');
        if (u === null) return;
        if (u.trim()) body.nemis_upi = u.trim();
        if (!Object.keys(body).length) { showToast('Nothing changed.', 'info'); return; }
        const r = await api.request(`/api/v1/principal/learners/${encodeURIComponent(l.admission_number)}/edit/`, { json: body, method: 'POST' });
        if (r.ok) { showToast('Saved.', 'success'); await reload(); } else showToast('Not saved: ' + errorText(r), 'danger');
      });
      return b;
    };
    const draw = (rs) => list.replaceChildren(dTable(['Adm no', 'Learner', 'Gender', 'NEMIS UPI', 'Class', 'Guardian', 'Guardian phone', 'Learner login', 'Parent login', ''],
      rs.map((l) => [l.admission_number, l.full_name, l.gender || '-', l.nemis_upi || 'Pending', `${l.grade} ${l.stream}`, l.guardian, l.guardian_phone, l.learner_login ? 'Yes' : 'No', l.parent_login ? 'Yes' : 'No', dBtns(editBtn(l))]), 'No learners found.'));
    draw(rows);
    let t = null;
    search.addEventListener('input', () => { clearTimeout(t); t = setTimeout(reload, 300); });

    // whole-class gender: fills only learners whose gender is still empty
    const classes = [...new Map(d.results.map((l) => [`${l.grade}|${l.stream}`, `${l.grade} ${l.stream}`])).entries()];
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 border border-slate-200 rounded-xl p-3 bg-slate-50 mb-3');
    bar.append(mkEl('span', 'text-xs font-bold text-slate-700', 'Set gender for a whole class (only learners with no gender yet):'));
    const cs = mgSelect(classes, 'Choose class');
    const gs = mgSelect([['F', 'Female'], ['M', 'Male']], 'Gender');
    const go = mgBtn('Apply', async () => {
      if (!cs.value || !gs.value) { showToast('Choose a class and a gender first.', 'danger'); return; }
      if (!confirm(`Set ${gs.options[gs.selectedIndex].text} for every learner in ${cs.options[cs.selectedIndex].text} who has no gender yet?`)) return;
      const [grade, stream] = cs.value.split('|');
      const r = await api.request('/api/v1/principal/learners/class-gender/', { json: { grade, stream, gender: gs.value }, method: 'POST' });
      if (r.ok) { showToast(`${r.data.updated} learner(s) updated.`, 'success'); await reload(); } else showToast('Not done: ' + errorText(r), 'danger');
    });
    bar.append(cs, gs, go);
    const missing = d.results.filter((l) => !l.learner_login || !l.parent_login).length;
    const help = mkEl('div', 'flex flex-wrap items-center gap-2 border border-emerald-200 rounded-xl p-3 bg-emerald-50 mb-3');
    help.append(mkEl('span', 'text-xs font-bold text-emerald-900 flex-1', missing ? `${missing} learner(s) here are missing a learner login or a parent login. Create them for a whole class at once, with a printable sheet of passwords.` : 'Every learner shown has a learner login and a parent login.'),
      mgBtn('Create logins (Manage)', () => showPrincipalTab('manage')));
    pr.body.replaceChildren(help, bar, search, list, mkEl('p', 'text-[11px] text-slate-500', 'Showing up to 200 learners. Use search to find others. Tip: for a mixed class, set the majority for the class, then press Edit on the others.'));
  }

  document.addEventListener('elimu:signed-in', () => { initPrincipal(); });

  // ---------------------------------------------------------------- principal: manage accounts, teachers and parent links
  const MG = '/api/v1/principal/manage';
  async function mgDo(path, opts, okMsg) {
    const r = await api.request(`${MG}/${path}`, opts);
    if (r.ok) { if (okMsg) showToast(okMsg, 'success'); await loadPrincipalManage(); } else showToast('Not done: ' + errorText(r), 'danger');
    return r;
  }
  const mgSelect = (items, ph) => { const s = mkEl('select', MFIELD + ' text-xs bg-slate-50'); const first = mkEl('option', '', ph); first.value = ''; s.append(first); items.forEach(([v, n]) => { const o = mkEl('option', '', n); o.value = v; s.append(o); }); return s; };
  const mgBtn = (txt, fn, danger) => { const b = mkEl('button', 'px-3 py-1.5 rounded-lg font-bold text-xs cursor-pointer border ' + (danger ? 'border-rose-300 text-rose-700' : 'border-emerald-800 bg-emerald-800 text-white'), txt); b.type = 'button'; b.addEventListener('click', fn); return b; };
  const mgRow = (label, ...actions) => { const d = mkEl('div', 'flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 py-1.5'); d.append(mkEl('span', 'font-semibold text-slate-800', label)); const a = mkEl('span', 'flex flex-wrap gap-1.5'); a.append(...actions); d.append(a); return d; };
  const mgForm = (...kids) => { const d = mkEl('div', 'flex flex-wrap items-center gap-2 pt-2'); d.append(...kids); return d; };
  const mgClass = (c) => [`${c.grade}|${c.stream}`, `${c.grade} ${c.stream} (${c.learners})`];

  async function loadPrincipalManage() {
    const d = await pget(`${MG}/setup/`);
    if (!d) return;
    const out = [];
    if (pr.secret) out.push(pr.secret);

    // class teachers
    const ct = block('Class teachers (they take the roll-call and rate competencies)');
    ct.append(dTable(['Class', 'Class teacher', ''], d.class_teachers.map((c) => [`${c.grade} ${c.stream}`, c.name, dBtns(mgBtn('Remove', () => { if (confirm(`Remove ${c.name} as class teacher of ${c.grade} ${c.stream}?`)) mgDo(`class-teachers/${c.id}/`, { method: 'DELETE' }, 'Removed.'); }, true))]), 'No class teachers assigned yet.'));
    const ctC = mgSelect(d.classes.map(mgClass), 'Class'), ctT = mgSelect(d.teachers.map((t) => [t.username, t.name]), 'Teacher');
    ct.append(mgForm(ctC, ctT, mgBtn('Assign', () => { if (!ctC.value || !ctT.value) return showToast('Choose a class and a teacher.', 'danger'); const [g, s] = ctC.value.split('|'); mgDo('class-teachers/', { json: { username: ctT.value, grade: g, stream: s } }, 'Class teacher assigned.'); })));
    out.push(ct);

    // subjects and subject teachers
    const st = block('Subject teachers (they enter marks for their subject and class)');
    st.append(dTable(['Subject', 'Class', 'Teacher', ''], d.subject_teachers.map((a) => [a.subject, `${a.grade} ${a.stream}`, a.name, dBtns(mgBtn('Remove', () => { if (confirm(`Remove ${a.name} from ${a.subject}, ${a.grade} ${a.stream}?`)) mgDo(`subject-teachers/${a.id}/`, { method: 'DELETE' }, 'Removed.'); }, true))]), 'No subject teachers assigned yet.'));
    const sS = mgSelect(d.subjects.map((s) => [s.id, s.name]), 'Subject'), sC = mgSelect(d.classes.map(mgClass), 'Class'), sT = mgSelect(d.teachers.map((t) => [t.username, t.name]), 'Teacher');
    st.append(mgForm(sS, sC, sT, mgBtn('Assign', () => { if (!sS.value || !sC.value || !sT.value) return showToast('Choose a subject, a class and a teacher.', 'danger'); const [g, s] = sC.value.split('|'); mgDo('subject-teachers/', { json: { username: sT.value, subject_id: Number(sS.value), grade: g, stream: s } }, 'Subject teacher assigned.'); })));
    const newSub = mkInput('text', MFIELD + ' text-xs', { placeholder: 'New subject, e.g. Mathematics', maxLength: 64 });
    st.append(mgForm(newSub, mgBtn('Add subject', () => { if (newSub.value.trim()) mgDo('subjects/', { json: { name: newSub.value.trim() } }, 'Subject added.'); })));
    out.push(st);

    // accounts
    const people = d.accounts.filter((a) => a.role !== 'PRINCIPAL');
    const onOff = (a) => mgBtn(a.active ? 'Switch off' : 'Switch on', () => { if (confirm(`${a.active ? 'Switch off' : 'Switch on'} access for ${a.name}?`)) mgDo(`users/${encodeURIComponent(a.username)}/${a.active ? 'deactivate' : 'activate'}/`, { json: {} }, a.active ? 'Access switched off.' : 'Access switched on.'); }, a.active);
    const editBtn = (a) => mgBtn('Edit', () => editPerson(a));
    const resetBtn = (a) => mgBtn('Reset password', () => { if (confirm(`Make a new temporary password for ${a.name}?`)) resetPw(a.username); }, true);
    const removeBtn = (a) => mgBtn('Remove', () => { if (confirm(`Remove ${a.name} (${a.username}) from your school?\n\nTheir class and subject assignments${a.role === 'PARENT' ? ' and child links' : ''} are deleted and they can no longer sign in. Marks and records they made are kept.`)) mgDo(`users/${encodeURIComponent(a.username)}/remove/`, { json: {} }, 'Removed from your school.'); }, true);
    const lastIn = (a) => (a.last_login ? dayName(a.last_login) : 'never');

    // staff: teachers, heads of department, bursar, admissions officers
    const ac = block('Staff accounts (teachers, bursar, admissions)');
    const staff = people.filter((a) => a.role !== 'PARENT');
    ac.append(dTable(['Name', 'Username', 'Role', 'Status', 'Last sign-in', 'Actions'],
      staff.map((a) => ({ cells: [a.name, a.username, a.role_name, a.active ? 'Active' : 'OFF', lastIn(a), dBtns(editBtn(a), resetBtn(a), onOff(a), removeBtn(a))], cls: a.active ? '' : 'text-slate-400' })), 'No staff accounts yet.'));
    const u = mkInput('text', MFIELD + ' text-xs', { placeholder: 'username', maxLength: 30 }), f = mkInput('text', MFIELD + ' text-xs', { placeholder: 'First name', maxLength: 60 }),
      l = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Last name', maxLength: 60 }), ro = mgSelect(d.creatable_roles.map((r) => [r.value, r.name]), 'Role');
    ac.append(mkEl('p', 'font-bold text-slate-700 pt-2', 'Create a new account (staff or parent)'), mgForm(u, f, l, ro, mgBtn('Create', async () => {
      const r = await api.request(`${MG}/users/`, { json: { username: u.value.trim(), first_name: f.value.trim(), last_name: l.value.trim(), role: ro.value } });
      if (!r.ok) return showToast('Not created: ' + errorText(r), 'danger');
      showSecret(`Account created for ${u.value.trim()}`, r.data.username, r.data.temporary_password); await loadPrincipalManage();
    })));
    out.push(ac);

    // parents: their own table, with their children
    const pl = block('Parents and their children');
    const parents = people.filter((a) => a.role === 'PARENT');
    pl.append(dTable(['Name', 'Username', 'Status', 'Last sign-in', 'Children', 'Actions'], parents.map((p) => {
      const kids = mkEl('div', 'space-y-1');
      p.children.forEach((c) => { const r = mkEl('div', 'flex flex-wrap items-center gap-1.5'); r.append(mkEl('span', '', `${c.learner} · ${c.admission_number}${c.relationship ? ' · ' + c.relationship : ''}`),
        mgBtn('Unlink', () => { if (confirm(`Unlink ${c.learner} from ${p.name}?`)) mgDo(`parent-links/${c.link_id}/`, { method: 'DELETE' }, 'Unlinked.'); }, true)); kids.append(r); });
      if (!p.children.length) kids.append(mkEl('span', 'text-slate-500', 'No child linked yet'));
      return { cells: [p.name, p.username, p.active ? 'Active' : 'OFF', lastIn(p), kids, dBtns(editBtn(p), resetBtn(p), onOff(p), removeBtn(p))], cls: p.active ? '' : 'text-slate-400' };
    }), 'No parent accounts yet. Create one above with the role Parent / Guardian.'));
    const pP = mgSelect(parents.map((p) => [p.username, p.name]), 'Parent'), pA = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Child admission no', maxLength: 32 }), pR = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Relationship, e.g. Mother', maxLength: 40 });
    pl.append(mkEl('p', 'font-bold text-slate-700 pt-2', 'Link a parent to a child'), mgForm(pP, pA, pR, mgBtn('Link', () => { if (!pP.value || !pA.value.trim()) return showToast('Choose a parent and type the admission number.', 'danger'); mgDo('parent-links/', { json: { username: pP.value, admission_number: pA.value.trim(), relationship: pR.value.trim() } }, 'Linked.'); })));
    out.push(pl);

    // learner logins
    const ll = block('Learner logins');
    ll.append(dTable(['Learner', 'Username', 'Class', 'Status', 'Actions'], (d.learner_accounts || []).map((a) => [a.name, a.username, `${a.grade} ${a.stream}`, a.active ? 'Active' : 'OFF',
      dBtns(mgBtn('Reset password', () => { if (confirm(`Make a new temporary password for ${a.name}?`)) resetPw(a.username); }, true),
        mgBtn(a.active ? 'Switch off' : 'Switch on', () => { if (confirm(`${a.active ? 'Switch off' : 'Switch on'} access for ${a.name}?`)) mgDo(`users/${encodeURIComponent(a.username)}/${a.active ? 'deactivate' : 'activate'}/`, { json: {} }, a.active ? 'Access switched off.' : 'Access switched on.'); }, a.active))]), 'No learner has a login yet.'));
    const lA = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Admission number', maxLength: 32 }), lU = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Username (optional)', maxLength: 30 });
    ll.append(mkEl('p', 'font-bold text-slate-700 pt-2', 'Give a learner a login'), mkEl('p', 'text-slate-500', 'With a login a learner sees their class timetable and notices, and can join e-Clash quizzes. The username is the admission number unless you type another.'),
      mgForm(lA, lU, mgBtn('Create login', async () => {
        if (!lA.value.trim()) return showToast('Type the admission number.', 'danger');
        const r = await api.request(`${MG}/learner-accounts/`, { json: { admission_number: lA.value.trim(), username: lU.value.trim() } });
        if (!r.ok) return showToast('Not created: ' + errorText(r), 'danger');
        showSecret(`Login created for ${lA.value.trim()}`, r.data.username, r.data.temporary_password); await loadPrincipalManage();
      })));
    // a login for every learner (and guardian) of one class, printed on slips
    const bc = mgSelect((d.classes || []).map(mgClass), 'Choose class');
    const bp = mkInput('checkbox', ''); bp.checked = true;
    const bpl = mkEl('label', 'flex items-center gap-1 text-xs font-bold text-slate-700', ' Also make a login for each parent or guardian'); bpl.prepend(bp);
    ll.append(mkEl('p', 'font-bold text-slate-700 pt-3', 'Create logins for a whole class'),
      mkEl('p', 'text-slate-500', 'Every learner in the class who has no login gets one (username = admission number) with their own random temporary password. Parents get their own login, linked to all their children in the class. Everyone must choose a new password the first time they sign in. You get a printable sheet: the passwords are shown only once.'),
      mgForm(bc, bpl, mgBtn('Create logins and print sheet', async () => {
        if (!bc.value) return showToast('Choose a class first.', 'danger');
        const [grade, stream] = bc.value.split('|');
        if (!confirm(`Create logins for ${grade} ${stream}? This can take a little while for a big class.`)) return;
        showToast('Creating logins, please wait...', 'info');
        const r = await api.request(`${MG}/bulk-logins/`, { json: { grade, stream, include_parents: bp.checked } });
        if (!r.ok) return showToast('Not created: ' + errorText(r), 'danger');
        await loadPrincipalManage();
        showLoginSheet(r.data);
      })));
    out.push(ll);
    pr.body.replaceChildren(...out);
  }

  // printable slips for the logins just created. The overlay is the only thing printed.
  function showLoginSheet(data) {
    if (!document.getElementById('slip-print')) {
      const st = document.createElement('style'); st.id = 'slip-print';
      st.textContent = '@media print { body > *:not(#slip-overlay) { display: none !important; } #slip-overlay { position: static !important; overflow: visible !important; } .no-print { display: none !important; } .slip { break-inside: avoid; } }';
      document.head.append(st);
    }
    const old = document.getElementById('slip-overlay'); if (old) old.remove();
    const school = ((api.me && api.me.memberships || []).find((m) => m.tenant_id === api.tenantId) || {}).tenant_name || '';
    const ov = mkEl('div', 'fixed inset-0 z-50 bg-white overflow-auto p-4 text-slate-900'); ov.id = 'slip-overlay';
    const bar = mkEl('div', 'no-print flex flex-wrap items-center gap-2 mb-3');
    bar.append(mkEl('p', 'font-extrabold text-sm flex-1', `Logins for ${data.grade} ${data.stream}: ${data.learners.length} learner(s), ${data.parents.length} parent(s)`),
      mgBtn('Print', () => window.print()), mgBtn('Close', () => ov.remove(), true));
    ov.append(bar, mkEl('p', 'no-print text-xs font-bold text-rose-700 mb-3', 'These passwords are shown only now. Print this sheet, hand each slip to its owner, then close it. Nobody can read them again, but you can reset any password later from this screen.'));
    const where = location.origin;
    const slip = (title, lines) => {
      const s = mkEl('div', 'slip border-2 border-dashed border-slate-400 rounded-lg p-3 text-xs space-y-0.5');
      s.append(mkEl('p', 'font-extrabold text-sm', title));
      lines.forEach(([k, v, mono]) => { const p = mkEl('p', ''); p.append(mkEl('span', 'text-slate-500', k + ' '), mkEl('span', mono ? 'font-mono font-extrabold text-sm' : 'font-bold', v)); s.append(p); });
      s.append(mkEl('p', 'text-[10px] text-slate-500 pt-1', `Sign in at ${where}. You will be asked to choose your own new password the first time.`));
      return s;
    };
    const grid = () => mkEl('div', 'grid grid-cols-1 sm:grid-cols-2 gap-3 mb-4');
    if (data.learners.length) {
      ov.append(mkEl('h3', 'font-extrabold text-sm mb-2', `${school} · Learners · ${data.grade} ${data.stream}`));
      const g = grid(); data.learners.forEach((x) => g.append(slip(x.name, [['Admission no:', x.admission_number], ['Username:', x.username, true], ['Temporary password:', x.temporary_password, true]]))); ov.append(g);
    }
    if (data.parents.length) {
      ov.append(mkEl('h3', 'font-extrabold text-sm mb-2', `${school} · Parents and guardians`));
      const g = grid(); data.parents.forEach((x) => g.append(slip(x.name, [['Parent of:', x.children.join(', ')], ['Username:', x.username, true], ['Temporary password:', x.temporary_password, true]]))); ov.append(g);
    }
    if (!data.learners.length && !data.parents.length) ov.append(mkEl('p', 'text-sm', 'Nothing new to create: everyone in this class already has a login.'));
    if (data.linked_existing_parents) ov.append(mkEl('p', 'no-print text-xs text-slate-600', `${data.linked_existing_parents} existing parent login(s) were linked to more children. Their passwords did not change.`));
    if (data.skipped.length) {
      const sk = mkEl('div', 'no-print border border-amber-300 bg-amber-50 rounded-lg p-3 text-xs mt-2');
      sk.append(mkEl('p', 'font-extrabold', 'Not created:')); data.skipped.forEach((x) => sk.append(mkEl('p', '', `${x.who}: ${x.reason}`))); ov.append(sk);
    }
    document.body.append(ov);
  }

  // edit a person's name (the username cannot change)
  function editPerson(a) {
    const parts = (a.name || '').split(' ');
    const first = mkInput('text', MFIELD + ' text-xs', { placeholder: 'First name', maxLength: 60 }), last = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Last name', maxLength: 60 });
    first.value = parts[0] || ''; last.value = parts.slice(1).join(' ');
    const box = mkEl('div', 'p-4 rounded-xl border-2 border-emerald-700 bg-emerald-50 space-y-2 text-xs');
    box.append(mkEl('p', 'font-extrabold text-emerald-900', `Edit ${a.username}`), mkEl('p', 'text-slate-600', 'You can correct the name. The username stays the same.'),
      mgForm(first, last, mgBtn('Save', async () => {
        const r = await api.request(`${MG}/users/${encodeURIComponent(a.username)}/rename/`, { json: { first_name: first.value.trim(), last_name: last.value.trim() } });
        if (!r.ok) return showToast('Not saved: ' + errorText(r), 'danger');
        showToast('Name updated.', 'success'); await loadPrincipalManage();
      }), mgBtn('Cancel', () => box.remove(), true)));
    pr.body.prepend(box); box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  async function resetPw(username) {
    const r = await api.request(`${MG}/users/${encodeURIComponent(username)}/reset-password/`, { json: {} });
    if (!r.ok) return showToast('Not reset: ' + errorText(r), 'danger');
    showSecret(`New temporary password for ${username}`, r.data.username, r.data.temporary_password); await loadPrincipalManage();
  }

  // a temporary password is shown once, here, and is never stored or logged
  function showSecret(title, username, password) {
    const box = mkEl('div', 'p-4 rounded-xl border-2 border-amber-400 bg-amber-50 space-y-2 text-xs');
    const pw = mkEl('code', 'block p-2 bg-white rounded-lg text-base font-mono font-extrabold select-all', password);
    const copy = mgBtn('Copy password', async () => { try { await navigator.clipboard.writeText(password); showToast('Copied.', 'success'); } catch (_) { showToast('Select the password and copy it by hand.', 'danger'); } });
    const done = mgBtn('I have noted it. Hide', () => { pr.secret = null; box.remove(); }, true);
    box.append(mkEl('p', 'font-extrabold text-amber-900', title), mkEl('p', 'text-amber-900', `Username: ${username}`), pw,
      mkEl('p', 'text-amber-900', 'Give this to the person privately (not in a group chat). It is shown only once. Ask them to sign in and keep it safe. Bursars and admissions officers will be asked to set up their authenticator on first sign-in.'),
      mgForm(copy, done));
    pr.secret = box;
  }

  // ---------------------------------------------------------------- e-Teaching & TSC: schemes of work and lesson plans
  const TT = '/api/v1/teaching';
  const tc = { built: false, tab: 'mine', opts: null };
  const T_STATUS = { DRAFT: ['#e2e8f0', '#334155'], SUBMITTED: ['#fde68a', '#78350f'], APPROVED: ['#a7f3d0', '#064e3b'], RETURNED: ['#fecdd3', '#881337'] };
  const SCHEME_FIELDS = [['topic', 'Strand / topic', 'line'], ['outcomes', 'Specific learning outcomes', 'area'], ['activities', 'Learning experiences', 'area'], ['resources', 'Learning resources', 'line'], ['assessment', 'Assessment', 'line']];
  const LESSON_FIELDS = [['topic', 'Topic', 'line'], ['strand', 'Strand', 'line'], ['sub_strand', 'Sub-strand', 'line'], ['outcomes', 'Specific learning outcomes', 'area'], ['inquiry_question', 'Key inquiry question', 'line'],
    ['values', 'Values', 'line'], ['intro', 'Introduction', 'area'], ['development', 'Lesson development', 'area'], ['conclusion', 'Conclusion', 'area'], ['resources', 'Learning resources', 'line'],
    ['assessment', 'Assessment', 'line'], ['reflection', 'Reflection (after the lesson)', 'area']];
  const tBtn = (txt, fn, kind) => { const b = mkEl('button', 'px-3 py-1.5 rounded-lg font-bold text-xs cursor-pointer border ' + (kind === 'danger' ? 'border-rose-300 text-rose-700' : kind === 'solid' ? 'border-emerald-800 bg-emerald-800 text-white' : 'border-slate-300 text-slate-800'), txt); b.type = 'button'; b.addEventListener('click', fn); return b; };
  const tChip = (st, txt) => { const s = mkEl('span', 'px-2.5 py-1 rounded-lg font-bold text-[11px]', txt); s.style.background = T_STATUS[st][0]; s.style.color = T_STATUS[st][1]; return s; };

  function buildTeaching() {
    if (tc.built) return;
    tc.built = true;
    const sec = document.getElementById('mod-teaching');
    const demo = document.getElementById('tsc-lesson-list');
    if (demo && demo.closest('.bg-white')) demo.closest('.bg-white').style.display = 'none';   // the old demo list had invented numbers
    const card = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    card.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Schemes of Work and Lesson Plans'),
      mkEl('p', 'text-xs text-slate-500', 'Teachers write and submit. The head of department or principal approves. An approved plan gets an e-stamp (SHA-256) so any later change can be detected.'));
    tc.bar = mkEl('div', 'flex flex-wrap items-center gap-2'); tc.tabs = {};
    [['mine', 'My documents'], ['review', 'To review'], ['coverage', 'Coverage']].forEach(([k, n]) => { const b = mkEl('button', 'px-4 py-2 rounded-xl font-bold text-xs cursor-pointer border', n); b.type = 'button'; b.addEventListener('click', () => showTeachingTab(k)); tc.tabs[k] = b; tc.bar.append(b); });
    tc.body = mkEl('div', 'space-y-3');
    card.append(tc.bar, tc.body); sec.prepend(card);
    if (!document.getElementById('tsc-print-style')) {
      const st = document.createElement('style'); st.id = 'tsc-print-style';
      st.textContent = '@media print{body.printing-tsc>*:not(#tsc-print-root){display:none!important}#tsc-print-root{display:block!important;color:#000;font:12pt serif}}#tsc-print-root{display:none}';
      document.head.append(st);
    }
  }

  async function initTeaching() {
    if (!['TEACHER', 'HOD', 'PRINCIPAL'].includes(api.role) || !api.tenantId) return;
    buildTeaching();
    const r = await api.request(`${TT}/options/`);
    if (!r.ok) { tc.body.replaceChildren(mkEl('p', 'text-xs text-rose-700 font-semibold', errorText(r))); return; }
    tc.opts = r.data;
    tc.tabs.review.style.display = tc.opts.can_review ? '' : 'none';
    showTeachingTab(tc.opts.can_author ? 'mine' : 'review');
  }

  function showTeachingTab(k) {
    tc.tab = k;
    Object.entries(tc.tabs).forEach(([n, b]) => { b.style.cssText = (n === 'review' && !tc.opts.can_review ? 'display:none;' : '') + (n === k ? 'background:#065f46;color:#fff;border-color:#065f46' : 'background:#fff;color:#334155;border-color:#cbd5e1'); });
    ({ mine: loadMyDocs, review: loadReviewDocs, coverage: loadCoverage })[k]();
  }

  function docCard(d, actions) {
    const c = mkEl('div', 'p-3 rounded-xl border border-slate-200 text-xs space-y-1.5');
    const top = mkEl('div', 'flex flex-wrap items-center gap-2'); top.append(mkEl('span', 'font-extrabold text-slate-900 text-sm', d.title), tChip(d.status, d.status_name));
    if (d.status === 'APPROVED') top.append(mkEl('span', 'font-mono font-bold ' + (d.stamp_ok ? 'text-emerald-700' : 'text-rose-700'), d.stamp_ok ? `✓ e-Stamp ${d.stamp_code}` : '⚠ CONTENT CHANGED AFTER APPROVAL'));
    c.append(top, mkEl('p', 'text-slate-600', `${d.kind_name} · ${d.subject} · ${d.grade} · Term ${d.term} ${d.year} · version ${d.version} · by ${d.author}`));
    if (d.status === 'RETURNED' && d.review_note) c.append(mkEl('p', 'text-rose-800 bg-rose-50 border border-rose-200 rounded-lg px-3 py-1.5', `Returned: ${d.review_note}`));
    const row = mkEl('div', 'flex flex-wrap gap-1.5 pt-1'); row.append(...actions); c.append(row); return c;
  }

  async function tcAct(id, action, body, okMsg, after) {
    const r = await api.request(`${TT}/docs/${id}/${action}/`, { json: body || {} });
    if (r.ok) { if (okMsg) showToast(okMsg, 'success'); if (after) after(r); else showTeachingTab(tc.tab); } else showToast('Not done: ' + errorText(r), 'danger');
  }

  async function loadMyDocs() {
    const head = mkEl('div', 'flex flex-wrap items-center gap-2');
    if (tc.opts.can_author) head.append(tBtn('+ New scheme of work', () => openEditor('SCHEME'), 'solid'), tBtn('+ New lesson plan', () => openEditor('LESSON'), 'solid'));
    else head.append(mkEl('p', 'text-xs text-slate-500', 'The principal reviews plans. Open "To review" to approve them.'));
    tc.body.replaceChildren(head, mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${TT}/docs/?scope=mine`);
    if (!r.ok) { tc.body.replaceChildren(head, mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const cards = (r.data.results || []).map((d) => {
      const acts = [tBtn('Open', () => openView(d.id))];
      if (d.status === 'DRAFT' || d.status === 'RETURNED') acts.push(tBtn('Edit', () => openEditor(d.kind, d.id)), tBtn('Submit for approval', () => tcAct(d.id, 'submit', {}, 'Submitted for approval.')), tBtn('Delete', async () => { if (!confirm('Delete this document?')) return; const x = await api.request(`${TT}/docs/${d.id}/`, { method: 'DELETE' }); if (x.ok) showTeachingTab('mine'); else showToast(errorText(x), 'danger'); }, 'danger'));
      if (d.status === 'APPROVED') acts.push(tBtn('Print', () => printDoc(d.id)), tBtn('Revise', () => tcAct(d.id, 'revise', {}, 'A new draft was created.', (x) => openEditor(d.kind, x.data.id))));
      return docCard(d, acts);
    });
    tc.body.replaceChildren(head, ...(cards.length ? cards : [mkEl('p', 'text-xs text-slate-500', 'Nothing yet. Start with a scheme of work for your subject and class.')]));
  }

  async function loadReviewDocs() {
    tc.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${TT}/docs/?scope=review`);
    if (!r.ok) { tc.body.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const cards = (r.data.results || []).map((d) => docCard(d, [tBtn('Read and decide', () => openView(d.id), 'solid')]));
    tc.body.replaceChildren(...(cards.length ? cards : [mkEl('p', 'text-xs text-emerald-700 font-bold', 'Nothing is waiting for approval.')]));
  }

  // one document as a clean page, used for reading, approving and printing
  function renderDoc(d) {
    const root = mkEl('div', 'space-y-3 text-xs');
    root.append(mkEl('h2', 'text-base font-extrabold', d.title), mkEl('p', '', `${d.kind_name} · ${d.subject} · ${d.grade} · Term ${d.term} ${d.year} · version ${d.version}`), mkEl('p', '', `Author: ${d.author}`));
    const section = (label, val) => { if (!val) return; const s = mkEl('div', 'space-y-0.5'); s.append(mkEl('p', 'font-bold', label), mkEl('p', 'whitespace-pre-wrap', val)); root.append(s); };
    if (d.kind === 'SCHEME') (d.content.weeks || []).forEach((w) => { const b = mkEl('div', 'border border-slate-300 rounded-lg p-2 space-y-1'); b.append(mkEl('p', 'font-extrabold', `Week ${w.week}: ${w.topic || ''}`)); SCHEME_FIELDS.slice(1).forEach(([k, l]) => { if (w[k]) { b.append(mkEl('p', 'font-bold', l), mkEl('p', 'whitespace-pre-wrap', w[k])); } }); root.append(b); });
    else {
      if (d.content.week || d.content.lesson_date || d.content.duration_min) section('Lesson', [d.content.week ? `Week ${d.content.week}` : '', d.content.lesson_date || '', d.content.duration_min ? `${d.content.duration_min} minutes` : ''].filter(Boolean).join(' · '));
      LESSON_FIELDS.forEach(([k, l]) => section(l, d.content[k]));
      const names = Object.fromEntries((tc.opts.competencies || []).map((c) => [c.code, c.name]));
      section('Core competencies', (d.content.competencies || []).map((c) => names[c] || c).join(', '));
    }
    if (d.status === 'APPROVED') root.append(mkEl('p', 'font-mono font-bold border-t border-slate-300 pt-2', `Approved by ${d.reviewed_by} on ${new Date(d.reviewed_at).toLocaleDateString('en-KE')}  ·  e-Stamp (SHA-256): ${d.stamp}`));
    return root;
  }

  async function openView(id) {
    const r = await api.request(`${TT}/docs/${id}/`);
    if (!r.ok) { showToast(errorText(r), 'danger'); return; }
    const d = r.data, acts = [tBtn('Back', () => showTeachingTab(tc.tab))];
    if (d.status === 'APPROVED') acts.push(tBtn('Print', () => printDoc(id)), tBtn('Verify e-stamp', async () => { const v = await api.request(`${TT}/docs/${id}/verify/`); showToast(v.ok ? (v.data.valid ? 'The e-stamp matches. The plan is unchanged since approval.' : 'WARNING: the content does not match the e-stamp.') : errorText(v), v.ok && v.data.valid ? 'success' : 'danger'); }));
    if (d.status === 'SUBMITTED' && tc.opts.can_review && !d.mine) acts.push(tBtn('Approve and stamp', () => { if (confirm('Approve this document and issue its e-stamp?')) tcAct(id, 'approve', {}, 'Approved and stamped.', () => showTeachingTab('review')); }, 'solid'),
      tBtn('Return for changes', () => { const note = prompt('What needs to change? (5 to 300 characters)'); if (note) tcAct(id, 'return', { note }, 'Returned to the author.', () => showTeachingTab('review')); }, 'danger'));
    const bar = mkEl('div', 'flex flex-wrap gap-1.5'); bar.append(...acts, tChip(d.status, d.status_name));
    tc.body.replaceChildren(bar, renderDoc(d));
  }

  async function printDoc(id) {
    const r = await api.request(`${TT}/docs/${id}/`);
    if (!r.ok) { showToast(errorText(r), 'danger'); return; }
    let root = document.getElementById('tsc-print-root');
    if (!root) { root = document.createElement('div'); root.id = 'tsc-print-root'; document.body.append(root); }
    root.replaceChildren(renderDoc(r.data));
    document.body.classList.add('printing-tsc');
    window.print();
    document.body.classList.remove('printing-tsc');
  }

  async function openEditor(kind, id) {
    let doc = null;
    if (id) { const r = await api.request(`${TT}/docs/${id}/`); if (!r.ok) { showToast(errorText(r), 'danger'); return; } doc = r.data; }
    if (!tc.opts.choices.length) { showToast('You have no subject assigned yet. Ask the principal to assign you a subject and class.', 'danger'); return; }
    const f = {}, wrap = mkEl('div', 'space-y-3 text-xs');
    wrap.append(mkEl('h2', 'text-sm font-extrabold', `${id ? 'Edit' : 'New'} ${kind === 'SCHEME' ? 'scheme of work' : 'lesson plan'}`));
    const meta = mkEl('div', 'flex flex-wrap gap-2');
    f.subject = mkEl('select', MFIELD + ' bg-slate-50'); tc.opts.choices.forEach((c, i) => { const o = mkEl('option', '', `${c.subject} · ${c.grade}`); o.value = i; f.subject.append(o); });
    if (doc) { const i = tc.opts.choices.findIndex((c) => c.subject_id === doc.subject_id && c.grade === doc.grade); if (i >= 0) f.subject.value = i; }
    f.term = mkEl('select', MFIELD + ' bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; f.term.append(o); }); f.term.value = doc ? doc.term : '3';
    f.year = mkInput('number', MFIELD, { value: doc ? doc.year : tc.opts.year, min: tc.opts.year - 1, max: tc.opts.year }); f.year.style.width = '90px';
    f.title = mkInput('text', MFIELD, { placeholder: 'Title, e.g. Term 3 Mathematics scheme', maxLength: 150, value: doc ? doc.title : '' }); f.title.style.minWidth = '260px';
    meta.append(f.subject, f.term, f.year, f.title); wrap.append(meta);

    const field = (label, kind2, value) => {
      const w = mkEl('label', 'flex flex-col gap-1 font-bold text-slate-700', label);
      const i = kind2 === 'area' ? mkEl('textarea', MFIELD + ' font-normal') : mkInput('text', MFIELD + ' font-normal'); if (kind2 === 'area') i.rows = 3; i.value = value || ''; w.append(i); wrap.append(w); return i;
    };
    const getters = [];
    if (kind === 'SCHEME') {
      const weeksBox = mkEl('div', 'space-y-2'), weeks = [];
      const addWeek = (w) => {
        const b = mkEl('div', 'border border-slate-300 rounded-xl p-3 space-y-2'), refs = {};
        refs.week = mkInput('number', MFIELD, { min: 1, max: 20, value: w ? w.week : weeks.length + 1 }); refs.week.style.width = '80px';
        const head = mkEl('div', 'flex items-center gap-2'); head.append(mkEl('span', 'font-bold', 'Week'), refs.week, tBtn('Remove week', () => { weeks.splice(weeks.indexOf(refs), 1); b.remove(); }, 'danger')); b.append(head);
        SCHEME_FIELDS.forEach(([k, l, t]) => { const lab = mkEl('label', 'flex flex-col gap-1 font-bold text-slate-700', l); refs[k] = t === 'area' ? mkEl('textarea', MFIELD + ' font-normal') : mkInput('text', MFIELD + ' font-normal'); if (t === 'area') refs[k].rows = 2; refs[k].value = w ? w[k] || '' : ''; lab.append(refs[k]); b.append(lab); });
        weeks.push(refs); weeksBox.append(b);
      };
      ((doc && doc.content.weeks) || []).forEach(addWeek); if (!doc) addWeek();
      wrap.append(weeksBox, tBtn('+ Add a week', () => addWeek()));
      getters.push(() => ({ weeks: weeks.map((r) => ({ week: Number(r.week.value), ...Object.fromEntries(SCHEME_FIELDS.map(([k]) => [k, r[k].value])) })) }));
    } else {
      const c = (doc && doc.content) || {}, m2 = mkEl('div', 'flex flex-wrap gap-2');
      f.week = mkInput('number', MFIELD, { min: 1, max: 20, placeholder: 'Week', value: c.week || '' }); f.week.style.width = '80px';
      f.day = mkInput('date', MFIELD, { value: c.lesson_date || '' });
      f.mins = mkInput('number', MFIELD, { min: 10, max: 240, placeholder: 'Minutes', value: c.duration_min || '' }); f.mins.style.width = '100px';
      m2.append(f.week, f.day, f.mins); wrap.append(m2);
      const refs = LESSON_FIELDS.map(([k, l, t]) => [k, field(l, t, c[k])]);
      const comp = mkEl('div', 'flex flex-wrap gap-3'); comp.append(mkEl('span', 'font-bold', 'Core competencies:'));
      const cbs = tc.opts.competencies.map((x) => { const cb = mkInput('checkbox', ''); cb.checked = (c.competencies || []).includes(x.code); const l = mkEl('label', 'flex items-center gap-1', ` ${x.name}`); l.prepend(cb); comp.append(l); return [x.code, cb]; });
      wrap.append(comp);
      getters.push(() => ({ ...Object.fromEntries(refs.map(([k, i]) => [k, i.value])), competencies: cbs.filter(([, cb]) => cb.checked).map(([code]) => code),
        week: f.week.value ? Number(f.week.value) : null, lesson_date: f.day.value || null, duration_min: f.mins.value ? Number(f.mins.value) : null }));
    }
    const save = async (submit) => {
      const ch = tc.opts.choices[Number(f.subject.value)];
      const payload = { kind, subject_id: ch.subject_id, grade: ch.grade, term: Number(f.term.value), year: Number(f.year.value), title: f.title.value.trim(), content: getters[0]() };
      const r = await api.request(id ? `${TT}/docs/${id}/` : `${TT}/docs/`, { method: id ? 'PUT' : 'POST', json: payload });
      if (!r.ok) { showToast('Not saved: ' + errorText(r), 'danger'); return; }
      const docId = id || r.data.id;
      if (submit) { const s = await api.request(`${TT}/docs/${docId}/submit/`, { json: {} }); if (!s.ok) { showToast('Saved as a draft, but not submitted: ' + errorText(s), 'danger'); showTeachingTab('mine'); return; } showToast('Submitted for approval.', 'success'); } else showToast('Draft saved.', 'success');
      showTeachingTab('mine');
    };
    wrap.append(mkEl('div', 'flex flex-wrap gap-2 pt-2'));
    wrap.lastChild.append(tBtn('Save draft', () => save(false), 'solid'), tBtn('Save and submit for approval', () => save(true), 'solid'), tBtn('Cancel', () => showTeachingTab('mine')));
    tc.body.replaceChildren(wrap);
  }

  async function loadCoverage() {
    const term = mkEl('select', MFIELD + ' bg-slate-50 font-bold'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; term.append(o); }); term.value = tc.covTerm || '3';
    const box = mkEl('div', 'space-y-2');
    const draw = async () => {
      tc.covTerm = term.value; box.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
      const r = await api.request(`${TT}/coverage/?term=${term.value}&year=${tc.opts.year}`);
      if (!r.ok) { box.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
      const s = r.data.summary, cards = mkEl('div', 'grid grid-cols-2 lg:grid-cols-4 gap-3');
      const stat = (a, b, c) => { const d = mkEl('div', 'p-3 rounded-2xl bg-slate-50 border border-slate-200'); d.append(mkEl('p', 'text-[11px] font-bold text-slate-500', a), mkEl('p', 'text-xl font-extrabold font-mono', b), mkEl('p', 'text-[11px] text-slate-500', c)); return d; };
      cards.append(stat('Scheme coverage', s.scheme_coverage_pct === null ? '-' : `${s.scheme_coverage_pct}%`, `${s.schemes_approved} of ${s.assignments} classes have an approved scheme`), stat('Lesson plans approved', String(s.lessons_approved), 'this term'), stat('Lesson plans waiting', String(s.lessons_waiting), 'for approval'));
      const NAMES = { APPROVED: 'Approved', SUBMITTED: 'Waiting', RETURNED: 'Returned', DRAFT: 'Draft', NONE: 'Not started' };
      const rows = r.data.rows.map((x) => { const l = mkEl('div', 'flex flex-wrap justify-between gap-2 border-b border-slate-100 py-1.5 text-xs'); l.append(mkEl('span', 'font-semibold text-slate-800', `${x.teacher} · ${x.subject} · ${x.grade}`), mkEl('span', 'font-mono ' + (x.scheme === 'APPROVED' ? 'text-emerald-700' : x.scheme === 'NONE' ? 'text-rose-700' : 'text-amber-700'), `Scheme: ${NAMES[x.scheme]} · Lessons approved: ${x.lessons_approved}`)); return l; });
      box.replaceChildren(cards, ...(rows.length ? rows : [mkEl('p', 'text-xs text-slate-500', 'No subject teaching assignments yet. The principal assigns them under Manage.')]),
        mkEl('p', 'text-[11px] text-slate-500 pt-2', 'This counts submitted and approved plans. It is not the TSC TPAD2 appraisal.'));
    };
    term.addEventListener('change', draw);
    tc.body.replaceChildren(term, box); draw();
  }

  document.addEventListener('elimu:signed-in', () => { initTeaching(); });

  // ---------------------------------------------------------------- e-Clash live quizzes and CBC rubrics
  const CL = '/api/v1/clash';
  const cl = { built: false, tab: 'quiz', ws: null, timer: null, pin: null, host: false };
  const LV_COL = { EE: ['#d1fae5', '#065f46'], ME: ['#dbeafe', '#1e40af'], AE: ['#fef3c7', '#92400e'], BE: ['#ffe4e6', '#9f1239'] };
  const lvChip = (l) => { const s = mkEl('span', 'px-2 py-0.5 rounded font-bold text-[11px]', l || '—'); if (LV_COL[l]) { s.style.background = LV_COL[l][0]; s.style.color = LV_COL[l][1]; } return s; };

  function buildClash() {
    if (cl.built) return;
    cl.built = true;
    const sec = document.getElementById('mod-assessment');
    const demo = sec.querySelector(':scope > .grid');
    if (demo) demo.style.display = 'none';                       // the old demo arena had a made-up PIN and leaderboard
    const card = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    card.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'e-Clash and Rubrics'),
      mkEl('p', 'text-xs text-slate-500', 'Live quizzes scored by the server (faster correct answers earn more points), and CBC rubrics scored EE, ME, AE or BE.'));
    cl.bar = mkEl('div', 'flex flex-wrap items-center gap-2'); cl.tabs = {};
    [['quiz', 'Quizzes'], ['rubric', 'Rubrics']].forEach(([k, n]) => { const b = mkEl('button', 'px-4 py-2 rounded-xl font-bold text-xs cursor-pointer border', n); b.type = 'button'; b.addEventListener('click', () => showClashTab(k)); cl.tabs[k] = b; cl.bar.append(b); });
    cl.body = mkEl('div', 'space-y-3');
    card.append(cl.bar, cl.body); sec.prepend(card);
  }

  function initClash() {
    if (!api.tenantId || !['LEARNER', 'TEACHER', 'HOD', 'PRINCIPAL'].includes(api.role)) return;
    buildClash();
    cl.staff = api.role !== 'LEARNER';
    cl.tabs.rubric.style.display = cl.staff ? '' : 'none';
    showClashTab('quiz');
  }

  function showClashTab(k) {
    closeClashSocket();
    cl.tab = k;
    Object.entries(cl.tabs).forEach(([n, b]) => { b.style.cssText = (n === 'rubric' && !cl.staff ? 'display:none;' : '') + (n === k ? 'background:#065f46;color:#fff;border-color:#065f46' : 'background:#fff;color:#334155;border-color:#cbd5e1'); });
    (k === 'quiz' ? loadQuizHome : loadRubrics)();
  }

  function closeClashSocket() {
    if (cl.timer) { clearInterval(cl.timer); cl.timer = null; }
    if (cl.ws) { try { cl.ws.onclose = null; cl.ws.close(); } catch (e) { /* already closed */ } cl.ws = null; }
  }

  // ---- quizzes: home (join box, my quizzes)
  async function loadQuizHome() {
    const join = mkEl('div', 'p-3 rounded-xl border border-slate-200 flex flex-wrap items-center gap-2');
    const pin = mkInput('text', MFIELD + ' w-32 font-mono tracking-widest', { placeholder: '6-digit PIN', maxLength: 6, inputMode: 'numeric' });
    const go = tBtn('Join quiz', async () => {
      if (!/^\d{6}$/.test(pin.value.trim())) { showToast('Type the 6-digit PIN.', 'danger'); return; }
      const r = await api.request(`${CL}/join/${pin.value.trim()}/`);
      if (!r.ok) { showToast(errorText(r), 'danger'); return; }
      openArena(r.data);
    }, 'solid');
    join.append(mkEl('span', 'text-xs font-bold text-slate-700', 'Have a PIN?'), pin, go);
    cl.body.replaceChildren(join);
    if (!cl.staff) { cl.body.append(mkEl('p', 'text-xs text-slate-500', 'Your teacher gives you the PIN when the quiz starts.')); return; }
    const head = mkEl('div', 'flex items-center gap-2'); head.append(tBtn('+ New quiz', openQuizBuilder, 'solid'));
    const list = mkEl('div', 'space-y-2', ''); list.append(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    cl.body.append(head, list);
    const r = await api.request(`${CL}/sessions/`);
    if (!r.ok) { list.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const rows = r.data.results || [];
    list.replaceChildren(...(rows.length ? rows.map(quizCard) : [mkEl('p', 'text-xs text-slate-500', 'No quizzes yet. Make one, then share its PIN with your class.')]));
  }

  function quizCard(s) {
    const c = mkEl('div', 'p-3 rounded-xl border border-slate-200 text-xs space-y-1.5');
    const top = mkEl('div', 'flex flex-wrap items-center gap-2');
    top.append(mkEl('span', 'font-extrabold text-slate-900 text-sm', s.title || 'Quiz'), mkEl('span', 'font-mono font-bold text-emerald-800', `PIN ${s.pin}`), mkEl('span', 'text-slate-500', `${s.questions} questions · ${s.status.toLowerCase()}`));
    const acts = mkEl('div', 'flex flex-wrap gap-1.5');
    if (s.status !== 'ENDED') acts.append(tBtn('Host', () => openArena({ pin: s.pin, title: s.title, status: s.status, is_host: true }), 'solid'), tBtn('End', async () => { if (!confirm('End this quiz? Nobody can join after this.')) return; const r = await api.request(`${CL}/sessions/${s.pin}/end/`, { json: {} }); if (r.ok) loadQuizHome(); else showToast(errorText(r), 'danger'); }));
    acts.append(tBtn('Results', () => openResults(s.pin, true)), tBtn('Delete', async () => { if (!confirm('Delete this quiz?')) return; const r = await api.request(`${CL}/sessions/${s.pin}/`, { method: 'DELETE' }); if (r.ok) loadQuizHome(); else showToast(errorText(r), 'danger'); }, 'danger'));
    c.append(top, acts); return c;
  }

  // ---- quiz builder
  function openQuizBuilder() {
    const title = mkInput('text', MFIELD + ' w-full', { placeholder: 'Quiz name, e.g. Fractions revision', maxLength: 80 });
    const qbox = mkEl('div', 'space-y-3'); const blocks = [];
    const addQ = () => {
      const b = mkEl('div', 'p-3 rounded-xl border border-slate-200 space-y-2');
      const text = mkInput('text', MFIELD + ' w-full', { placeholder: `Question ${blocks.length + 1}`, maxLength: 300 });
      const secs = mkInput('number', MFIELD + ' w-20', { min: 5, max: 60, value: 20 });
      const name = 'correct-' + Math.random().toString(36).slice(2);
      const opts = [];
      for (let i = 0; i < 4; i++) {
        const row = mkEl('label', 'flex items-center gap-2'); const rad = mkInput('radio', '', { name, checked: i === 0 }); const t = mkInput('text', MFIELD + ' flex-1', { placeholder: `Option ${i + 1}${i === 0 ? ' (tick the correct one)' : ''}`, maxLength: 100 });
        row.append(rad, t); b.append(row); opts.push({ rad, t, row });
      }
      const foot = mkEl('div', 'flex items-center gap-2 text-xs text-slate-600'); foot.append('Seconds to answer:', secs);
      b.prepend(text); b.append(foot); qbox.append(b); blocks.push({ text, secs, opts });
    };
    addQ();
    const msg = mkEl('p', 'text-xs text-rose-700 font-semibold');
    const save = tBtn('Make quiz', async () => {
      const questions = [];
      for (const [i, q] of blocks.entries()) {
        const used = q.opts.filter((o) => o.t.value.trim());
        const idx = used.findIndex((o) => o.rad.checked);
        if (used.length < 2 || idx < 0) { msg.textContent = `Question ${i + 1}: write at least two options and tick the correct one.`; return; }
        questions.push({ text: q.text.value.trim(), options: used.map((o) => o.t.value.trim()), correct_index: idx, time_limit_s: parseInt(q.secs.value, 10) || 20 });
      }
      const r = await api.request(`${CL}/sessions/`, { json: { title: title.value.trim(), questions } });
      if (!r.ok) { msg.textContent = errorText(r); return; }
      showToast(`Quiz ready. PIN ${r.data.pin}`, 'success'); loadQuizHome();
    }, 'solid');
    cl.body.replaceChildren(mkEl('h2', 'text-sm font-extrabold text-slate-900', 'New quiz'), title, qbox,
      (() => { const r = mkEl('div', 'flex flex-wrap gap-2'); r.append(tBtn('+ Add question', addQ), save, tBtn('Cancel', loadQuizHome)); return r; })(), msg);
  }

  // ---- live arena (host and players share it; the server decides who is the host)
  function openArena(info) {
    closeClashSocket();
    cl.pin = info.pin; cl.host = !!info.is_host; cl.qCount = info.questions || 0; cl.next = 1; cl.answered = 0;
    const status = mkEl('p', 'text-xs font-bold text-slate-700', 'Connecting...');
    const qText = mkEl('p', 'text-base font-extrabold text-slate-900');
    const clock = mkEl('p', 'font-mono font-bold text-amber-700 text-sm');
    const opts = mkEl('div', 'grid grid-cols-1 sm:grid-cols-2 gap-2');
    const fb = mkEl('p', 'text-xs font-bold');
    const board = mkEl('div', 'space-y-1 text-xs');
    const ctl = mkEl('div', 'flex flex-wrap gap-2');
    const head = mkEl('div', 'flex flex-wrap items-center gap-2');
    head.append(mkEl('span', 'font-extrabold text-slate-900 text-sm', info.title || 'Quiz'), mkEl('span', 'font-mono font-bold text-emerald-800', `PIN ${info.pin}`), tBtn('Leave', () => showClashTab('quiz')));
    cl.body.replaceChildren(head, status, ctl, qText, clock, opts, fb, mkEl('p', 'text-xs font-bold uppercase text-slate-500', 'Leaderboard'), board);
    const drawBoard = (top) => board.replaceChildren(...(top.length ? top : [{ rank: '', name: 'No scores yet', points: '' }]).map((t) => { const r = mkEl('div', 'flex justify-between px-3 py-1.5 rounded-lg bg-slate-50 border border-slate-200'); r.append(mkEl('span', 'font-bold', `${t.rank} ${t.name}`), mkEl('span', 'font-mono', `${t.points}`)); return r; }));
    drawBoard([]);
    const send = (o) => { if (cl.ws && cl.ws.readyState === 1) cl.ws.send(JSON.stringify(o)); };
    const lock = (on) => opts.querySelectorAll('button').forEach((b) => { b.disabled = on; b.style.opacity = on ? '.5' : '1'; });
    const stopClock = () => { if (cl.timer) { clearInterval(cl.timer); cl.timer = null; } clock.textContent = ''; };
    if (cl.host) {
      const startBtn = tBtn(`Start question 1`, () => { send({ type: 'START_QUESTION', order: cl.next }); }, 'solid');
      ctl.append(startBtn, tBtn('Show leaderboard', () => send({ type: 'SHOW_LEADERBOARD' })), tBtn('End quiz', () => { if (confirm('End the quiz for everyone?')) send({ type: 'END_SESSION' }); }, 'danger'));
      cl.startBtn = startBtn;
    }
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(`${proto}://${location.host}/ws/clash/${info.pin}/`);
    cl.ws = ws;
    ws.onopen = () => { status.textContent = cl.host ? 'You are hosting. Share the PIN, then start question 1.' : 'Joined. Waiting for the teacher to start...'; };
    ws.onclose = (e) => { stopClock(); status.textContent = e.code === 4403 ? 'You cannot join this quiz (it may have ended).' : e.code === 4429 ? 'Too many connections. Close other quiz tabs.' : 'Disconnected.'; lock(true); };
    ws.onmessage = (ev) => {
      let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
      if (m.type === 'QUESTION') {
        fb.textContent = ''; qText.textContent = `Q${m.order}. ${m.text}`; status.textContent = cl.host ? `Question ${m.order} is live.` : 'Answer now: faster correct answers score more.';
        opts.replaceChildren(...m.options.map((o, i) => { const b = mkEl('button', 'p-3 rounded-xl border border-slate-300 hover:bg-amber-100 font-bold text-left text-xs cursor-pointer', o); b.type = 'button'; b.addEventListener('click', () => { send({ type: 'SUBMIT_ANSWER', choice: i }); lock(true); }); return b; }));
        if (cl.host) { lock(true); cl.next = m.order + 1; cl.startBtn.textContent = cl.next <= cl.qCount || !cl.qCount ? `Start question ${cl.next}` : 'No more questions'; }
        stopClock(); let left = m.time_limit_s; clock.textContent = `${left}s`;
        cl.timer = setInterval(() => { left -= 1; clock.textContent = left > 0 ? `${left}s` : 'Time is up'; if (left <= 0) { stopClock(); lock(true); clock.textContent = 'Time is up'; } }, 1000);
      } else if (m.type === 'ANSWER_RESULT') {
        fb.textContent = m.correct ? `Correct! +${m.points} points` : 'Not this time. 0 points'; fb.style.color = m.correct ? '#047857' : '#be123c';
      } else if (m.type === 'POINTS') {
        if (cl.host) { cl.answered += 1; status.textContent = `${cl.answered} answers so far (latest: ${m.learner}).`; }
      } else if (m.type === 'LEADERBOARD') { drawBoard(m.top || []); }
      else if (m.type === 'ENDED') { stopClock(); lock(true); drawBoard(m.top || []); status.textContent = 'The quiz has ended. Final scores below.'; qText.textContent = ''; opts.replaceChildren(); ctl.replaceChildren(tBtn(cl.host ? 'Full results' : 'See my result', () => openResults(info.pin, cl.host), 'solid')); }
      else if (m.type === 'ERROR') { const t = { TIME_UP: 'Too late for that question.', ALREADY_ANSWERED: 'You already answered.', NO_ACTIVE_QUESTION: 'No question is open right now.', RATE_LIMITED: 'Slow down a little.', NO_SUCH_QUESTION: 'There is no such question.' }; fb.textContent = t[m.code] || 'Something went wrong.'; fb.style.color = '#be123c'; }
    };
  }

  async function openResults(pin, isHost) {
    closeClashSocket();
    cl.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${CL}/results/${pin}/`);
    const back = tBtn('Back', () => showClashTab('quiz'));
    if (!r.ok) { cl.body.replaceChildren(back, mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const d = r.data;
    const t = mkEl('div', 'space-y-1 text-xs');
    (d.results || []).forEach((x) => { const row = mkEl('div', 'flex justify-between px-3 py-1.5 rounded-lg border ' + (x.you ? 'bg-amber-50 border-amber-300' : 'bg-slate-50 border-slate-200')); row.append(mkEl('span', 'font-bold', `${x.rank}. ${x.name}${x.you ? ' (you)' : ''}`), mkEl('span', 'font-mono', `${x.points} pts · ${x.correct}/${x.answered} right`)); t.append(row); });
    const parts = [back, mkEl('h2', 'text-sm font-extrabold text-slate-900', `${d.title || 'Quiz'}: results (${d.players} players)`)];
    if (d.me && !(d.results || []).some((x) => x.you)) parts.push(mkEl('p', 'text-xs font-bold text-amber-800', `You are number ${d.me.rank} with ${d.me.points} points.`));
    parts.push(t.children.length ? t : mkEl('p', 'text-xs text-slate-500', 'Nobody has scored yet.'));
    if (d.per_question) { parts.push(mkEl('h3', 'text-xs font-extrabold text-slate-700 pt-2', 'How each question went')); d.per_question.forEach((q) => parts.push(mkEl('p', 'text-xs text-slate-700', `Q${q.order}. ${q.text}: ${q.correct} of ${q.answered} correct`))); }
    cl.body.replaceChildren(...parts);
  }

  // ---- rubrics
  const RB = '/api/v1/rubrics';
  async function loadRubrics() {
    cl.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${RB}/`);
    if (!r.ok) { cl.body.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    cl.rb = r.data;
    const head = mkEl('div', 'flex items-center gap-2'); head.append(tBtn('+ New rubric', openRubricBuilder, 'solid'));
    const cards = (r.data.results || []).map((x) => {
      const c = mkEl('div', 'p-3 rounded-xl border border-slate-200 text-xs space-y-1.5'); const acts = mkEl('div', 'flex gap-1.5');
      acts.append(tBtn('Score learners', () => openRubricScoring(x.id), 'solid'), tBtn('Delete', async () => { if (!confirm('Delete this rubric?')) return; const d = await api.request(`${RB}/${x.id}/`, { method: 'DELETE' }); if (d.ok) loadRubrics(); else showToast(errorText(d), 'danger'); }, 'danger'));
      c.append(mkEl('p', 'font-extrabold text-slate-900 text-sm', x.title), mkEl('p', 'text-slate-600', `${x.grade} ${x.stream}${x.subject ? ' · ' + x.subject : ''} · ${x.criteria} criteria`), acts); return c;
    });
    cl.body.replaceChildren(head, ...(cards.length ? cards : [mkEl('p', 'text-xs text-slate-500', 'No rubrics yet. A rubric lists what you are looking for, then you score each learner EE, ME, AE or BE on each point.')]));
  }

  function openRubricBuilder() {
    const o = cl.rb;
    const title = mkInput('text', MFIELD + ' w-full', { placeholder: 'Task name, e.g. Science fair project', maxLength: 120 });
    const cls = mkEl('select', MFIELD); (o.classes || []).forEach((c, i) => { const p = document.createElement('option'); p.value = i; p.textContent = `${c.grade} ${c.stream}`; cls.append(p); });
    const sub = mkEl('select', MFIELD); const none = document.createElement('option'); none.value = ''; none.textContent = 'No subject'; sub.append(none); (o.subjects || []).forEach((s) => { const p = document.createElement('option'); p.value = s; p.textContent = s; sub.append(p); });
    const crit = mkEl('textarea', MFIELD + ' w-full h-32', ''); crit.placeholder = 'One criterion per line, e.g.\nPlans the investigation\nCollects and records data\nExplains the findings'; crit.maxLength = 1600;
    const msg = mkEl('p', 'text-xs text-rose-700 font-semibold');
    const save = tBtn('Save rubric', async () => {
      const c = (o.classes || [])[cls.value]; if (!c) { msg.textContent = 'You have no class yet. Ask the principal to assign you one.'; return; }
      const criteria = crit.value.split('\n').map((x) => x.trim()).filter(Boolean);
      const r = await api.request(`${RB}/`, { json: { title: title.value.trim(), grade: c.grade, stream: c.stream, subject: sub.value, criteria } });
      if (!r.ok) { msg.textContent = errorText(r); return; } openRubricScoring(r.data.id);
    }, 'solid');
    const r1 = mkEl('div', 'flex flex-wrap gap-2'); r1.append(cls, sub);
    const r2 = mkEl('div', 'flex gap-2'); r2.append(save, tBtn('Cancel', loadRubrics));
    cl.body.replaceChildren(mkEl('h2', 'text-sm font-extrabold text-slate-900', 'New rubric'), title, r1, crit, r2, msg);
  }

  async function openRubricScoring(id) {
    cl.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${RB}/${id}/`);
    if (!r.ok) { cl.body.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const d = r.data; const crit = d.criteria_list; const sels = new Map();
    const overall = (vals) => { const P = { EE: 4, ME: 3, AE: 2, BE: 1 }; const p = vals.filter((v) => P[v]).map((v) => P[v]); if (!p.length) return null; const m = p.reduce((a, b) => a + b, 0) / p.length; return m >= 3.5 ? 'EE' : m >= 2.5 ? 'ME' : m >= 1.5 ? 'AE' : 'BE'; };
    const table = mkEl('table', 'w-full text-xs'); const thead = mkEl('tr', 'text-left text-slate-500'); thead.append(mkEl('th', 'py-1 pr-2', 'Learner'));
    crit.forEach((c) => thead.append(mkEl('th', 'py-1 px-1', c.text))); thead.append(mkEl('th', 'py-1 px-1', 'Overall')); table.append(thead);
    d.rows.forEach((row) => {
      const tr = mkEl('tr', 'border-t border-slate-100'); const sc = []; const ov = mkEl('td', 'py-1 px-1');
      const refresh = () => ov.replaceChildren(lvChip(overall(sc.map((s) => s.value))));
      tr.append(mkEl('td', 'py-1 pr-2 font-bold', row.full_name));
      crit.forEach((c) => { const s = mkEl('select', MFIELD + ' py-1'); ['', 'EE', 'ME', 'AE', 'BE'].forEach((v) => { const p = document.createElement('option'); p.value = v; p.textContent = v || '—'; s.append(p); }); s.value = row.ratings[String(c.id)] || ''; s.addEventListener('change', refresh); sc.push(s); const td = mkEl('td', 'py-1 px-1'); td.append(s); tr.append(td); });
      tr.append(ov); refresh(); sels.set(row.learner_id, { sc }); table.append(tr);
    });
    const msg = mkEl('p', 'text-xs font-semibold');
    const save = tBtn('Save scores', async () => {
      const entries = [...sels.entries()].map(([lid, o]) => ({ learner_id: lid, ratings: Object.fromEntries(crit.map((c, i) => [String(c.id), o.sc[i].value])) }));
      const x = await api.request(`${RB}/${id}/`, { json: { entries } });
      msg.style.color = x.ok ? '#047857' : '#be123c'; msg.textContent = x.ok ? `Saved (${x.data.saved} scores, ${x.data.cleared} cleared).` : errorText(x);
    }, 'solid');
    const wrap = mkEl('div', 'overflow-x-auto'); wrap.append(table);
    cl.body.replaceChildren(tBtn('Back', loadRubrics), mkEl('h2', 'text-sm font-extrabold text-slate-900', `${d.title} · ${d.grade} ${d.stream}`),
      d.rows.length ? wrap : mkEl('p', 'text-xs text-slate-500', 'No learners in this class yet.'), save, msg);
  }

  document.addEventListener('elimu:signed-in', () => { initClash(); });

  // ---------------------------------------------------------------- master timetable
  const TTU = '/api/v1/timetable';
  const tt = { mounted: false, tab: 'class' };

  // phones: a family member or teacher reading the week sees one day at a time instead of a five-column table
  function ttDayView(data, o) {
    const wrap = mkEl('div', 'space-y-2'); const bar = mkEl('div', 'flex gap-1'); const list = mkEl('div', 'space-y-1.5');
    const today = new Date().getDay(); let cur = today >= 1 && today <= data.days.length ? today : 1;
    const used = Math.max(8, ...data.slots.map((s) => s.period));
    const draw = () => {
      [...bar.children].forEach((b, i) => { b.style.background = i + 1 === cur ? '#065f46' : '#fff'; b.style.color = i + 1 === cur ? '#fff' : '#334155'; });
      const rows = [];
      for (let p = 1; p <= used; p++) {
        const s = data.slots.find((x) => x.day === cur && x.period === p); if (!s) continue;
        const pt = (data.period_times || {})[String(p)];
        const r = mkEl('div', 'flex items-center justify-between gap-2 p-2 rounded-lg bg-emerald-50 border border-emerald-200');
        const left = mkEl('div', 'text-slate-500 font-bold whitespace-nowrap', `P${p}`); if (pt) left.append(mkEl('span', 'block font-normal text-[10px]', `${pt[0]}-${pt[1]}`));
        const right = mkEl('div', 'text-right min-w-0'); right.append(mkEl('span', 'block font-bold text-slate-900', s.subject), mkEl('span', 'block text-slate-500', o.showClass ? `${s.grade} ${s.stream}` : s.teacher));
        r.append(left, right); rows.push(r);
      }
      list.replaceChildren(...(rows.length ? rows : [mkEl('p', 'text-slate-500', 'No lessons on this day.')]));
    };
    data.days.forEach((d, i) => { const b = mkEl('button', 'flex-1 py-1.5 rounded-lg border border-slate-300 font-bold text-[11px] cursor-pointer', d.slice(0, 3)); b.type = 'button'; b.addEventListener('click', () => { cur = i + 1; draw(); }); bar.append(b); });
    wrap.append(bar, list); draw(); return wrap;
  }

  function ttGrid(data, opts) {
    const o = opts || {};
    // people reading the week see Saturday only if there is a Saturday lesson; the editor always shows it
    if (!o.onCell && data && data.days) { const last = Math.max(5, ...(data.slots || []).map((s) => s.day)); data = { ...data, days: data.days.slice(0, last) }; }
    if (!o.onCell && window.innerWidth < 640) return ttDayView({ ...data, slots: data.slots || [], days: data.days || [] }, o);
    data = { ...data, slots: data.slots || [], days: data.days || [] };
    const used = Math.max(8, ...data.slots.map((s) => s.period), o.minPeriods || 0);
    const bySlot = {}; data.slots.forEach((s) => { bySlot[`${s.day}-${s.period}`] = s; });
    const wrap = mkEl('div', 'overflow-x-auto'); const t = mkEl('table', 'w-full text-xs border-collapse');
    const head = mkEl('tr'); head.append(mkEl('th', 'p-1.5 text-left text-slate-500', ''));
    data.days.forEach((d) => head.append(mkEl('th', 'p-1.5 text-left text-slate-600', d))); t.append(head);
    for (let p = 1; p <= used; p++) {
      const tr = mkEl('tr', 'border-t border-slate-100'); const ph = mkEl('td', 'p-1.5 font-bold text-slate-500 whitespace-nowrap', `P${p}`);
      const pt = (data.period_times || {})[String(p)]; if (pt) ph.append(mkEl('span', 'block font-normal text-[10px]', `${pt[0]}-${pt[1]}`)); tr.append(ph);
      for (let d = 1; d <= data.days.length; d++) {
        const s = bySlot[`${d}-${p}`]; const td = mkEl('td', 'p-1 align-top');
        const cell = mkEl(o.onCell ? 'button' : 'div', 'w-full text-left rounded-lg p-1.5 min-h-[2.5rem] border ' + (s ? 'bg-emerald-50 border-emerald-200' : 'bg-slate-50 border-dashed border-slate-200') + (o.onCell ? ' cursor-pointer hover:border-emerald-500' : ''));
        if (o.onCell) { cell.type = 'button'; cell.addEventListener('click', () => o.onCell(d, p, s)); }
        if (s) { cell.append(mkEl('span', 'block font-bold text-slate-900', s.subject), mkEl('span', 'block text-slate-500', o.showClass ? `${s.grade} ${s.stream}` : s.teacher)); }
        else if (o.onCell) cell.append(mkEl('span', 'text-slate-400', '+'));
        td.append(cell); tr.append(td);
      }
      t.append(tr);
    }
    wrap.append(t); return wrap;
  }

  function mountTimetable() {
    if (tt.mounted) return;
    const host = document.getElementById('mod-admin');
    if (!host) return;
    tt.mounted = true;
    const box = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3'); box.dataset.live = '1';
    box.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Master Timetable'));
    tt.hint = mkEl('p', 'text-xs text-slate-500', '');
    tt.bar = mkEl('div', 'flex flex-wrap items-center gap-2'); tt.body = mkEl('div', 'space-y-3');
    box.append(tt.hint, tt.bar, tt.body);
    host.prepend(box);
    if (['TEACHER', 'HOD'].includes(api.role)) [...host.children].forEach((c) => { if (!c.dataset.live) c.style.display = 'none'; });   // the old demo panels have invented figures
  }

  async function initTimetable() {
    if (!api.tenantId || !['PRINCIPAL', 'HOD', 'TEACHER'].includes(api.role)) return;
    mountTimetable(); if (!tt.mounted) return;
    const r = await api.request(`${TTU}/options/`);
    if (!r.ok) { tt.body.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    tt.opts = r.data;
    tt.hint.textContent = tt.opts.can_edit ? 'Click a box to set the subject and teacher for that lesson. A teacher can only be put on a subject you have assigned them in Manage, and cannot be in two classes at once.' : 'Your lessons for the week.';
    tt.bar.replaceChildren();
    if (tt.opts.can_edit) {
      [['class', 'Class timetable'], ['teacher', 'By teacher'], ...(tt.opts.can_set_times ? [['times', 'Period times']] : [])].forEach(([k, n]) => { const b = tBtn(n, () => { tt.tab = k; ttShow(); }); b.dataset.k = k; tt.bar.append(b); });
      tt.tab = 'class'; ttShow();
    } else ttMine();
  }

  function ttTabStyle() { tt.bar.querySelectorAll('button').forEach((b) => { b.style.background = b.dataset.k === tt.tab ? '#065f46' : ''; b.style.color = b.dataset.k === tt.tab ? '#fff' : ''; }); }

  async function ttMine(username, target) {
    const out = target || tt.body;
    out.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(`${TTU}/mine/${username ? '?username=' + encodeURIComponent(username) : ''}`);
    if (!r.ok) { out.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    out.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', r.data.teacher), r.data.slots.length ? ttGrid(r.data, { showClass: true }) : mkEl('p', 'text-xs text-slate-500', 'No lessons have been placed yet.'));
  }

  function ttShow() {
    ttTabStyle();
    const o = tt.opts;
    if (tt.tab === 'times') { ttTimes(); return; }
    if (tt.tab === 'teacher') {
      const sel = mkEl('select', MFIELD + ' font-bold'); o.teachers.forEach((x) => { const p = mkEl('option', '', x.name); p.value = x.username; sel.append(p); });
      const view = mkEl('div', 'space-y-2');
      const load = () => ttMine(sel.value, view);
      sel.addEventListener('change', load); tt.body.replaceChildren(sel, view); if (o.teachers.length) load(); else view.append(mkEl('p', 'text-xs text-slate-500', 'No teachers yet.'));
      return;
    }
    if (!o.classes.length) { tt.body.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'No classes yet. Add learners and subject teachers first.')); return; }
    const sel = mkEl('select', MFIELD + ' font-bold'); o.classes.forEach((c, i) => { const p = mkEl('option', '', `${c.grade} ${c.stream}`); p.value = i; sel.append(p); });
    const grid = mkEl('div'); const panel = mkEl('div');
    const draw = async () => {
      const c = o.classes[sel.value]; panel.replaceChildren();
      const r = await api.request(`${TTU}/class/?grade=${encodeURIComponent(c.grade)}&stream=${encodeURIComponent(c.stream)}`);
      if (!r.ok) { grid.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
      grid.replaceChildren(ttGrid(r.data, { minPeriods: 10, onCell: (d, p, s) => ttEditor(panel, c, d, p, s, draw) }));
    };
    sel.addEventListener('change', draw); tt.body.replaceChildren(sel, grid, panel); draw();
  }

  function ttTimes() {
    const rows = [], cur = tt.opts.period_times || {};
    const wrap = mkEl('div', 'space-y-1.5');
    wrap.append(mkEl('p', 'text-xs text-slate-500', 'Set when each period starts and ends. Leave a period empty if the school does not use it. Breaks are simply the gaps between periods.'));
    for (let p = 1; p <= 10; p++) {
      const a = mkInput('time', MFIELD, { value: (cur[p] || ['', ''])[0] }), b = mkInput('time', MFIELD, { value: (cur[p] || ['', ''])[1] });
      const r = mkEl('div', 'flex items-center gap-2 text-xs'); r.append(mkEl('span', 'w-10 font-bold text-slate-600', `P${p}`), a, mkEl('span', '', 'to'), b); wrap.append(r); rows.push([p, a, b]);
    }
    const msg = mkEl('p', 'text-xs font-semibold text-rose-700');
    const save = tBtn('Save period times', async () => {
      const times = rows.filter(([, a, b]) => a.value || b.value).map(([p, a, b]) => ({ period: p, start: a.value, end: b.value }));
      const r = await api.request(`${TTU}/period-times/`, { method: 'PUT', json: { times } });
      msg.style.color = r.ok ? '#047857' : '#be123c'; msg.textContent = r.ok ? 'Saved. Every timetable now shows these times.' : errorText(r);
      if (r.ok) tt.opts.period_times = r.data.period_times;
    }, 'solid');
    tt.body.replaceChildren(wrap, save, msg);
  }

  function ttEditor(panel, c, day, period, slot, redraw) {
    const o = tt.opts;
    const subj = mkEl('select', MFIELD); const none = mkEl('option', '', 'Choose subject'); none.value = ''; subj.append(none);
    (o.subjects || []).forEach((s) => { const p = mkEl('option', '', s.name); p.value = s.id; subj.append(p); });
    const teach = mkEl('select', MFIELD);
    const fillTeachers = () => {
      const ok = new Set((o.assignments || []).filter((a) => String(a.subject_id) === subj.value && a.grade === c.grade && a.stream === c.stream).map((a) => a.username));
      teach.replaceChildren(); const n0 = mkEl('option', '', ok.size ? 'Choose teacher' : 'No teacher assigned to this subject here'); n0.value = ''; teach.append(n0);
      o.teachers.filter((t) => ok.has(t.username)).forEach((t) => { const p = mkEl('option', '', t.name); p.value = t.username; teach.append(p); });
      if (slot && String(slot.subject_id) === subj.value) teach.value = slot.username;
    };
    subj.addEventListener('change', fillTeachers);
    if (slot) subj.value = String(slot.subject_id); fillTeachers();
    const msg = mkEl('p', 'text-xs font-semibold text-rose-700');
    const save = tBtn('Save lesson', async () => {
      const r = await api.request(`${TTU}/slot/`, { json: { grade: c.grade, stream: c.stream, day, period, subject_id: subj.value, username: teach.value } });
      if (!r.ok) { msg.textContent = errorText(r); return; } redraw();
    }, 'solid');
    const row = mkEl('div', 'flex flex-wrap items-center gap-2'); row.append(subj, teach, save);
    if (slot) row.append(tBtn('Clear', async () => { const r = await api.request(`${TTU}/slot/${slot.id}/`, { method: 'DELETE' }); if (r.ok) redraw(); else msg.textContent = errorText(r); }, 'danger'));
    row.append(tBtn('Close', () => panel.replaceChildren()));
    const box = mkEl('div', 'p-3 rounded-xl border border-emerald-300 bg-emerald-50 space-y-2');
    box.append(mkEl('p', 'text-xs font-extrabold text-slate-900', `${c.grade} ${c.stream} · ${o.days[day - 1]} · Period ${period}`), row, msg);
    panel.replaceChildren(box);
  }

  document.addEventListener('elimu:signed-in', () => { initTimetable(); });

  async function loadParentTimetable(kid) {
    const box = pa.timetable; box.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'Class timetable'));
    if (!kid) return;
    const r = await api.request(`${TTU}/class/?grade=${encodeURIComponent(kid.grade)}&stream=${encodeURIComponent(kid.stream)}`);
    if (!r.ok) { box.append(mkEl('p', 'text-slate-500', errorText(r))); return; }
    box.append((r.data.slots || []).length ? ttGrid(r.data, {}) : mkEl('p', 'text-slate-500', 'The timetable has not been set yet.'));
  }

  // ---------------------------------------------------------------- learner page: my class timetable and notices
  const lr = { built: false };

  function buildLearner() {
    if (lr.built) return;
    lr.built = true;
    const container = document.getElementById('mod-records').parentElement;
    const section = mkEl('section', 'module-panel hidden space-y-6'); section.id = 'mod-learner';
    const card = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    lr.title = mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'My Class');
    lr.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');
    lr.notices = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    lr.tt = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    lr.term = mkEl('select', MFIELD + ' font-bold bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; lr.term.append(o); }); lr.term.value = '3';
    lr.report = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    lr.fees = mkEl('div', 'p-4 rounded-xl border border-slate-200 space-y-2 text-xs');
    lr.term.addEventListener('change', () => loadLearnerResults());
    card.append(lr.title, mkEl('p', 'text-xs text-slate-500', 'Your results, fee balance, class timetable and notices from the school. To play a quiz, open e-Clash and type the PIN from your teacher.'), lr.msg, lr.term, lr.report, lr.fees, lr.notices, lr.tt);
    section.append(card); container.append(section);
    const nav = document.querySelector('nav.space-y-1');
    nav.querySelectorAll('.nav-btn').forEach((b) => { if (b.dataset.mod !== 'assessment') b.style.display = 'none'; });   // learners use their page and e-Clash only
    const btn = mkEl('button', 'nav-btn w-full flex items-center justify-between px-3 py-2.5 rounded-xl transition cursor-pointer'); btn.type = 'button'; btn.dataset.mod = 'learner';
    btn.append(mkEl('span', '', 'My Class')); btn.addEventListener('click', () => window.switchModule('learner')); nav.prepend(btn);
  }

  async function loadLearnerResults() {
    const q = `learner_id=${encodeURIComponent(lr.id)}&term=${lr.term.value}&year=${new Date().getFullYear()}`;
    const [rep, fee] = await Promise.all([api.request('/api/v1/parent/report/?' + q), api.request('/api/v1/parent/fees/?' + q)]);
    renderFamilyReport(lr.report, rep);
    renderFamilyFees(lr.fees, fee);
  }

  async function initLearner() {
    if (api.role !== 'LEARNER' || !api.tenantId) return;
    buildLearner();
    window.switchModule('learner');
    const me = await api.request('/api/v1/learner/me/');
    if (!me.ok) { lr.msg.textContent = 'Your login is not linked to a learner record yet. Please ask the school office.'; return; }
    lr.title.textContent = `${me.data.full_name} · ${me.data.grade} ${me.data.stream}`;
    lr.id = me.data.learner_id; loadLearnerResults();
    const [nr, tr] = await Promise.all([api.request('/api/v1/notices/'), api.request(`/api/v1/timetable/class/?grade=${encodeURIComponent(me.data.grade)}&stream=${encodeURIComponent(me.data.stream)}`)]);
    lr.notices.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'Notices from the school'));
    if (!nr.ok) lr.notices.append(mkEl('p', 'text-slate-500', errorText(nr)));
    else if (!(nr.data.results || []).length) lr.notices.append(mkEl('p', 'text-slate-500', 'No notices at the moment.'));
    else nr.data.results.forEach((n) => lr.notices.append(noticeCard(n)));
    lr.tt.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'Class timetable'));
    if (!tr.ok) lr.tt.append(mkEl('p', 'text-slate-500', errorText(tr)));
    else lr.tt.append((tr.data.slots || []).length ? ttGrid(tr.data, {}) : mkEl('p', 'text-slate-500', 'The timetable has not been set yet.'));
  }

  document.addEventListener('elimu:signed-in', () => { initLearner(); });

  // ---------------------------------------------------------------- Student and Parent Portal: the link staff share with families
  const pt = { built: false };

  function buildPortalInfo() {
    if (pt.built) return;
    pt.built = true;
    const container = document.getElementById('mod-records').parentElement;
    const section = mkEl('section', 'module-panel hidden space-y-6'); section.id = 'mod-portal';
    const link = `${location.origin}/?portal=1`;
    const pBtn = (label, fn, kind) => {
      const b = mkEl('button', '', label); b.type = 'button'; b.addEventListener('click', fn);
      b.style.cssText = 'padding:10px 18px;border-radius:12px;font:700 14px system-ui,sans-serif;cursor:pointer;' + (kind === 'solid' ? 'background:#064e3b;color:#fff;border:1px solid #064e3b;' : 'background:#fff;color:#064e3b;border:1px solid #064e3b;');
      return b;
    };
    const css = (n, s) => { n.style.cssText = s; return n; };
    const icon = (name, size) => { const i = mkEl('i'); i.setAttribute('data-lucide', name); i.style.cssText = `width:${size || 18}px;height:${size || 18}px;`; return i; };
    const copy = async (text, ok) => { try { await navigator.clipboard.writeText(text); showToast(ok, 'success'); } catch (e) { showToast('Select the text and copy it.', 'danger'); } };

    // hero banner
    const hero = css(mkEl('div'), 'border-radius:20px;padding:26px 28px;color:#fff;background:linear-gradient(135deg,#064e3b 0%,#0f766e 60%,#0e7490 100%);display:flex;flex-wrap:wrap;gap:18px;align-items:center;box-shadow:0 10px 28px rgba(6,78,59,.25);');
    const heroIcon = css(mkEl('div'), 'width:56px;height:56px;border-radius:16px;background:rgba(255,255,255,.16);display:grid;place-items:center;flex:none;');
    heroIcon.append(icon('graduation-cap', 28));
    const heroText = css(mkEl('div'), 'flex:1;min-width:220px;');
    heroText.append(css(mkEl('h1', '', 'Student and Parent Portal'), 'font:800 26px system-ui,sans-serif;margin:0;'),
      css(mkEl('p', '', 'One simple link for families. It opens a sign-in page written for parents and learners.'), 'margin:6px 0 0;opacity:.85;font-size:14px;'));
    hero.append(heroIcon, heroText);

    // the link
    const linkCard = css(mkEl('div'), 'background:#fff;border:1px solid #a7f3d0;border-radius:16px;padding:18px 20px;box-shadow:0 1px 3px rgba(0,0,0,.05);');
    linkCard.append(css(mkEl('div', '', 'FAMILY SIGN-IN LINK'), 'font:700 11px system-ui,sans-serif;letter-spacing:.08em;color:#047857;margin-bottom:8px;'));
    const linkRow = css(mkEl('div'), 'display:flex;flex-wrap:wrap;gap:10px;align-items:center;');
    const addr = css(mkEl('code', '', link), 'flex:1;min-width:200px;padding:12px 14px;border-radius:12px;background:#ecfdf5;color:#064e3b;font:700 15px ui-monospace,Consolas,monospace;word-break:break-all;border:1px dashed #6ee7b7;');
    const openBtn = pBtn('Open page', () => window.open(link, '_blank', 'noopener'), 'outline');
    linkRow.append(addr, pBtn('Copy link', () => copy(link, 'Link copied.'), 'solid'), openBtn);
    linkCard.append(linkRow);

    // what families see
    const seeWrap = css(mkEl('div'), 'display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;');
    [['file-text', 'Results', 'Marks and CBC levels for every subject', '#059669', '#ecfdf5'],
     ['wallet', 'Fees', 'Balance, payments, and a Pay now button', '#d97706', '#fffbeb'],
     ['calendar', 'Timetable', 'The class timetable, Monday to Saturday', '#2563eb', '#eff6ff'],
     ['bell', 'Notices', 'Circulars and news from the school', '#7c3aed', '#f5f3ff'],
     ['book-open', 'Library', 'Books the learner can borrow', '#0e7490', '#ecfeff']].forEach(([ic, t, d, fg, bg]) => {
      const c = css(mkEl('div'), 'background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:14px 16px;');
      const chip = css(mkEl('div'), `width:38px;height:38px;border-radius:12px;background:${bg};color:${fg};display:grid;place-items:center;margin-bottom:10px;`);
      chip.append(icon(ic, 19));
      c.append(chip, css(mkEl('div', '', t), 'font:800 14px system-ui,sans-serif;color:#0f172a;'), css(mkEl('div', '', d), 'font-size:12px;color:#64748b;margin-top:2px;line-height:1.4;'));
      seeWrap.append(c);
    });

    // steps
    const stepsCard = css(mkEl('div'), 'background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:20px;');
    stepsCard.append(css(mkEl('h2', '', 'How families get in'), 'font:800 17px system-ui,sans-serif;color:#0f172a;margin:0 0 14px;'));
    const steps = [['Create their logins', 'Use Principal Overview, then Manage, then Create logins for a whole class. You get a printable slip for each family.'],
      ['Share the link', 'Send it by SMS or WhatsApp, or print it on the slip. Parents can save it to their phone home screen.'],
      ['First sign-in', 'The system asks them to choose their own password (at least 12 characters).'],
      ['They see everything', 'Parents see their child\'s results, fee balance, timetable, notices and library. Learners see the same for themselves and can join e-Clash quizzes.'],
      ['Forgot password?', 'The principal resets it in the Manage tab.']];
    steps.forEach(([t, d], i) => {
      const row = css(mkEl('div'), 'display:flex;gap:14px;align-items:flex-start;padding:10px 0;' + (i ? 'border-top:1px solid #f1f5f9;' : ''));
      row.append(css(mkEl('div', '', String(i + 1)), 'flex:none;width:30px;height:30px;border-radius:50%;background:#064e3b;color:#fff;display:grid;place-items:center;font:800 13px system-ui,sans-serif;'));
      const tx = mkEl('div'); tx.append(css(mkEl('div', '', t), 'font:700 14px system-ui,sans-serif;color:#0f172a;'), css(mkEl('div', '', d), 'font-size:13px;color:#475569;margin-top:2px;line-height:1.5;'));
      row.append(tx); stepsCard.append(row);
    });

    // ready-made message
    const sms = `Hello, you can now see your child's results, fees and timetable on the school portal. Open ${link} and sign in with the username and temporary password we gave you. You will be asked to choose your own password.`;
    const msgCard = css(mkEl('div'), 'background:#f8fafc;border:1px solid #e2e8f0;border-radius:16px;padding:18px 20px;');
    const msgHead = css(mkEl('div'), 'display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;');
    msgHead.append(css(mkEl('h2', '', 'Message you can send to parents'), 'font:800 15px system-ui,sans-serif;color:#0f172a;margin:0;'), pBtn('Copy message', () => copy(sms, 'Message copied.'), 'outline'));
    msgCard.append(msgHead, css(mkEl('p', '', sms), 'margin:0;padding:12px 14px;background:#fff;border-radius:12px;border:1px solid #e2e8f0;font-size:13px;line-height:1.6;color:#334155;'));

    const card = css(mkEl('div'), 'display:grid;gap:16px;max-width:980px;');
    card.append(hero, linkCard, seeWrap, stepsCard, msgCard);
    section.append(card); container.append(section);
    const nav = document.querySelector('nav.space-y-1');
    const btn = mkEl('button', 'nav-btn w-full flex items-center justify-between px-3 py-2.5 rounded-xl transition cursor-pointer'); btn.type = 'button'; btn.dataset.mod = 'portal';
    const ic = mkEl('i', 'w-4 h-4 shrink-0'); ic.setAttribute('data-lucide', 'graduation-cap');
    const lab = mkEl('span', 'flex items-center gap-2'); lab.append(ic, mkEl('span', '', 'Student & Parent Portal')); btn.append(lab); btn.addEventListener('click', () => window.switchModule('portal'));
    const lib = nav.querySelector('[data-mod="library"]'); if (lib) lib.after(btn); else nav.append(btn);
    if (window.lucide && window.lucide.createIcons) window.lucide.createIcons();   // sits right under the Elimu Library Store
  }

  document.addEventListener('elimu:signed-in', () => { if (api.tenantId && !['PARENT', 'LEARNER'].includes(api.role)) buildPortalInfo(); });

  // ---------------------------------------------------------------- notices and circulars (principal posts, parents read)
  const NT = '/api/v1/notices/';
  const nt = { mounted: false };

  function noticeCard(n, onDelete) {
    const c = mkEl('div', 'p-3 rounded-xl border border-slate-200 text-xs space-y-1.5');
    const top = mkEl('div', 'flex flex-wrap items-center gap-2');
    top.append(mkEl('span', 'font-extrabold text-slate-900 text-sm', n.title), mkEl('span', 'px-2 py-0.5 rounded bg-emerald-50 text-emerald-800 font-bold text-[11px]', n.audience));
    if (n.event_date) top.append(mkEl('span', 'px-2 py-0.5 rounded bg-amber-100 text-amber-900 font-bold text-[11px]', `Date: ${n.event_date}`));
    c.append(top, mkEl('p', 'text-slate-700 whitespace-pre-wrap', n.body));
    if (n.body_sw) c.append(mkEl('p', 'text-slate-600 italic whitespace-pre-wrap', n.body_sw));
    c.append(mkEl('p', 'text-slate-400', `Posted by ${n.posted_by || 'the school'} on ${new Date(n.created_at).toLocaleDateString()}`));
    if (n.sms && n.sms.total) c.append(mkEl('p', 'text-slate-500', `SMS: ${n.sms.total} guardians${n.sms.simulated ? ' (test mode, not really sent)' : ''}${n.sms.failed ? `, ${n.sms.failed} failed` : ''}`));
    if (onDelete) { const row = mkEl('div', 'pt-1'); row.append(tBtn('Remove', onDelete, 'danger')); c.append(row); }
    return c;
  }

  function mountNotices() {
    if (nt.mounted) return;
    const host = document.getElementById('mod-admin');
    if (!host) return;
    nt.mounted = true;
    const box = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    box.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'Notices and Circulars'),
      mkEl('p', 'text-xs text-slate-500', 'Post a notice for the whole school or one grade, such as a trip or a meeting. Parents see it on their page. You can also send it to guardians by SMS.'));
    const title = mkInput('text', MFIELD + ' w-full', { placeholder: 'Title, e.g. Grade 6 trip to Nairobi National Park', maxLength: 120 });
    const body = mkEl('textarea', MFIELD + ' w-full h-24'); body.placeholder = 'The notice in English'; body.maxLength = 2000;
    const sw = mkEl('textarea', MFIELD + ' w-full h-20'); sw.placeholder = 'Taarifa kwa Kiswahili (optional)'; sw.maxLength = 2000;
    const grade = mkEl('select', MFIELD + ' font-bold'); const allG = mkEl('option', '', 'Whole school'); allG.value = ''; grade.append(allG);
    GRADES.forEach((g) => { const o = mkEl('option', '', g); o.value = g; grade.append(o); });
    const when = mkInput('date', MFIELD, {});
    const smsOn = mkInput('checkbox', '', {});
    const smsLbl = mkEl('label', 'flex items-center gap-2 text-xs font-bold text-slate-700'); smsLbl.append(smsOn, 'Also send by SMS to guardians');
    const sms = mkEl('textarea', MFIELD + ' w-full h-16'); sms.placeholder = 'SMS text (up to 300 characters, English and Kiswahili if you like)'; sms.maxLength = 300; sms.style.display = 'none';
    const count = mkEl('p', 'text-[11px] text-slate-500', ''); count.style.display = 'none';
    sms.addEventListener('input', () => { count.textContent = `${sms.value.length}/300`; });
    smsOn.addEventListener('change', () => { sms.style.display = count.style.display = smsOn.checked ? '' : 'none'; });
    const msg = mkEl('p', 'text-xs font-semibold text-rose-700');
    const post = tBtn('Post notice', async () => {
      msg.style.color = '#be123c';
      if (smsOn.checked && !confirm(`Send this SMS to guardians of ${grade.value || 'the whole school'}? Texts cannot be taken back.`)) return;
      const r = await api.request(NT, { json: { title: title.value.trim(), body: body.value.trim(), body_sw: sw.value.trim(), grade: grade.value, event_date: when.value || null, send_sms: smsOn.checked, sms_text: sms.value.trim() } });
      if (!r.ok) { msg.textContent = errorText(r); return; }
      msg.style.color = '#047857'; msg.textContent = r.data.sms_queued ? `Posted. SMS queued for ${r.data.sms_queued} guardians.` : 'Posted.';
      [title, body, sw, sms].forEach((x) => { x.value = ''; }); when.value = ''; smsOn.checked = false; sms.style.display = count.style.display = 'none';
      loadNotices();
    }, 'solid');
    const r1 = mkEl('div', 'flex flex-wrap gap-2 items-center'); r1.append(mkEl('span', 'text-xs font-bold text-slate-600', 'Send to'), grade, mkEl('span', 'text-xs font-bold text-slate-600', 'Event date (optional)'), when);
    nt.list = mkEl('div', 'space-y-2');
    box.append(title, body, sw, r1, smsLbl, sms, count, post, msg, mkEl('h2', 'text-sm font-extrabold text-slate-900 pt-2', 'Posted notices'), nt.list);
    host.prepend(box);
  }

  async function loadNotices() {
    nt.list.replaceChildren(mkEl('p', 'text-xs text-slate-500', 'Loading...'));
    const r = await api.request(NT);
    if (!r.ok) { nt.list.replaceChildren(mkEl('p', 'text-xs text-rose-700', errorText(r))); return; }
    const rows = r.data.results || [];
    nt.list.replaceChildren(...(rows.length ? rows.map((n) => noticeCard(n, async () => { if (!confirm('Remove this notice? Parents will no longer see it.')) return; const x = await api.request(`${NT}${n.id}/`, { method: 'DELETE' }); if (x.ok) loadNotices(); else showToast(errorText(x), 'danger'); })) : [mkEl('p', 'text-xs text-slate-500', 'No notices yet.')]));
  }

  document.addEventListener('elimu:signed-in', () => { if (api.role === 'PRINCIPAL' && api.tenantId) { mountNotices(); if (nt.mounted) loadNotices(); } });

  async function loadParentNotices() {
    const r = await api.request(NT);
    const box = pa.notices; box.replaceChildren(mkEl('p', 'text-sm font-extrabold text-slate-900', 'Notices from the school'));
    if (!r.ok) { box.append(mkEl('p', 'text-slate-500', errorText(r))); return; }
    const rows = r.data.results || [];
    if (!rows.length) box.append(mkEl('p', 'text-slate-500', 'No notices at the moment.'));
    rows.forEach((n) => box.append(noticeCard(n)));
  }

  // ---------------------------------------------------------------- M-Pesa fee payments (bursar and principal)
  const MPF = '/api/v1/fees/mpesa';
  const mp = { mounted: false };

  function mountMpesa() {
    if (mp.mounted) return;
    const host = document.getElementById('mod-admin');
    if (!host) return;
    mp.mounted = true;
    const box = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3'); box.dataset.live = '1';
    mp.head = mkEl('div', 'flex flex-wrap items-center gap-2');
    mp.note = mkEl('p', 'text-xs text-slate-500', '');
    mp.sim = mkEl('div', 'p-3 rounded-xl border border-amber-300 bg-amber-50 text-xs space-y-2'); mp.sim.style.display = 'none';
    mp.attn = mkEl('div', 'space-y-2'); mp.recent = mkEl('div', 'space-y-1 text-xs');
    box.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'M-Pesa Fee Payments'), mp.note, mp.head, mp.sim, mp.attn, mp.recent);
    // sits under the fees card if it is there, otherwise at the top
    const fees = host.querySelector(':scope > [data-live="1"]');
    if (fees) fees.after(box); else host.prepend(box);
    // the old demo ledger and SMS box carried invented names and amounts
    const led = document.getElementById('mpesa-ledger-list');
    const grid = led && led.closest('.grid'); if (grid) grid.style.display = 'none';
  }

  async function loadMpesa() {
    const r = await api.request(`${MPF}/inbox/`);
    if (!r.ok) { mp.note.textContent = errorText(r); return; }
    const d = r.data;
    mp.note.textContent = d.configured || d.simulation
      ? 'Payments to the school\'s paybill or till appear here by themselves. Each one is matched to a learner by the admission number the parent typed as the account number, or by the parent\'s phone number. Anything unclear waits for you below.'
      : 'The school\'s paybill or till is not connected yet. Ask the platform owner to connect it. Until then, record payments by hand in the fees section above.';
    mp.head.replaceChildren(...[['Matched', d.counts.MATCHED, 'bg-emerald-100 text-emerald-800'], ['Needs attention', d.counts.UNMATCHED, d.counts.UNMATCHED ? 'bg-rose-100 text-rose-800' : 'bg-slate-100 text-slate-700'], ['Set aside', d.counts.DISMISSED, 'bg-slate-100 text-slate-700']]
      .map(([n, v, c]) => mkEl('span', `px-2.5 py-1 rounded-lg text-xs font-bold ${c}`, `${n}: ${v}`)));
    mpSim(d.simulation);
    const money = (n) => `KES ${Number(n).toLocaleString()}`;
    mp.attn.replaceChildren(...(d.attention.length ? [mkEl('h2', 'text-sm font-extrabold text-slate-900', 'Needs your attention')] : []), ...d.attention.map((x) => mpAttention(x, money)));
    mp.recent.replaceChildren(...(d.recent.length ? [mkEl('h2', 'text-sm font-extrabold text-slate-900 pt-2', 'Recent payments')] : []),
      dTable(['Date', 'Receipt no', 'Amount', 'Learner', 'Adm no', 'Status'], d.recent.map((x) => ({
        cells: [new Date(x.paid_at).toLocaleDateString(), x.trans_id, money(x.amount), x.status === 'MATCHED' ? x.learner : '-', x.status === 'MATCHED' ? x.admission_number : '-',
          x.status === 'MATCHED' ? 'Matched' : (x.status === 'DISMISSED' ? `Set aside${x.note ? `: ${x.note}` : ''}` : 'Needs attention')],
        mono: [1, 2], cls: x.status === 'DISMISSED' ? 'text-slate-400' : '' })), 'No M-Pesa payments yet.'));
  }

  function mpAttention(x, money) {
    const c = mkEl('div', 'p-3 rounded-xl border border-rose-200 bg-rose-50/40 text-xs space-y-2');
    c.append(mkEl('p', 'font-bold text-slate-900', `${money(x.amount)} · ${x.trans_id} · ${x.payer || 'unknown payer'} ${x.phone}`),
      mkEl('p', 'text-slate-600', `Account number typed: ${x.bill_ref || '(none)'} · ${new Date(x.paid_at).toLocaleString()}`), mkEl('p', 'text-rose-700 font-semibold', x.note));
    const adm = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Learner admission no', maxLength: 32, value: x.admission_number || '' });
    const term = mkEl('select', MFIELD + ' text-xs'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; term.append(o); });
    const cur = new Date().getMonth() + 1; term.value = String(cur <= 4 ? 1 : cur <= 8 ? 2 : 3);
    const msg = mkEl('span', 'text-rose-700 font-semibold');
    const row = mkEl('div', 'flex flex-wrap items-center gap-2');
    row.append(adm, term, tBtn('Record payment', async () => {
      const r = await api.request(`${MPF}/inbox/${x.id}/resolve/`, { json: { admission_number: adm.value.trim(), term: parseInt(term.value, 10), year: new Date().getFullYear() } });
      if (!r.ok) { msg.textContent = errorText(r); return; }
      showToast('Payment recorded.', 'success'); loadMpesa(); if (typeof loadFees === 'function') loadFees();
    }, 'solid'), tBtn('Set aside', async () => {
      const reason = prompt('Why is this payment being set aside? (for example: refunded to the parent)'); if (!reason) return;
      const r = await api.request(`${MPF}/inbox/${x.id}/dismiss/`, { json: { reason: reason.trim() } });
      if (!r.ok) { msg.textContent = errorText(r); return; } loadMpesa();
    }, 'danger'), msg);
    c.append(row); return c;
  }

  function mpSim(on) {
    mp.sim.style.display = on ? '' : 'none';
    if (!on || mp.sim.children.length) return;
    const ref = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Account number (admission no)', maxLength: 40 });
    const ph = mkInput('text', MFIELD + ' text-xs', { placeholder: 'Parent phone, e.g. 0712345678', maxLength: 20 });
    const amt = mkInput('number', MFIELD + ' text-xs', { placeholder: 'Amount KES', min: 1 });
    const msg = mkEl('span', 'font-semibold');
    const row = mkEl('div', 'flex flex-wrap items-center gap-2');
    row.append(ref, ph, amt, tBtn('Simulate a payment', async () => {
      const r = await api.request(`${MPF}/simulate/`, { json: { bill_ref: ref.value.trim(), msisdn: ph.value.trim(), amount: amt.value } });
      msg.style.color = r.ok ? '#047857' : '#be123c'; msg.textContent = r.ok ? (r.data.status === 'MATCHED' ? `Recorded for ${r.data.learner}.` : `Waiting for you: ${r.data.note}`) : errorText(r);
      if (r.ok) { loadMpesa(); if (typeof loadFees === 'function') loadFees(); }
    }, 'solid'), msg);
    mp.sim.append(mkEl('p', 'font-extrabold text-amber-900', 'Test mode: pretend a parent paid'), mkEl('p', 'text-amber-900', 'This runs through the same matching as a real M-Pesa payment, but no money moves.'), row);
  }

  document.addEventListener('elimu:signed-in', () => { if (api.tenantId && ['BURSAR', 'PRINCIPAL'].includes(api.role)) { mountMpesa(); if (mp.mounted) loadMpesa(); } });

  // ---------------------------------------------------------------- e-Admin: school fees for the bursar and principal
  const GRADES = ['PP1', 'PP2', 'Grade 1', 'Grade 2', 'Grade 3', 'Grade 4', 'Grade 5', 'Grade 6', 'Grade 7', 'Grade 8', 'Grade 9', 'Grade 10', 'Grade 11', 'Grade 12'];
  const fe = { mounted: false, rows: [], open: null };
  const kes = (n) => 'KES ' + Number(n || 0).toLocaleString('en-KE', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  const feeParams = () => `term=${fe.term.value}&year=${fe.year}`;

  function mountFees() {
    if (fe.mounted) return;
    const host = document.getElementById('mod-admin');
    if (!host) return;
    fe.mounted = true;
    fe.year = new Date().getFullYear();
    const box = mkEl('div', 'bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4');
    box.append(mkEl('h1', 'text-lg sm:text-xl font-extrabold text-slate-900', 'School Fees'),
      mkEl('p', 'text-xs text-slate-500', 'Set the fee items for a grade, then record each payment with its M-Pesa code, bank slip or bursary/CDF number. Balances update at once. A wrong payment is reversed, never edited.'));
    const bar = mkEl('div', 'flex flex-wrap items-center gap-2 text-xs');
    fe.grade = mkEl('select', MFIELD + ' font-bold bg-slate-50'); GRADES.forEach((g) => { const o = mkEl('option', '', g); o.value = g; fe.grade.append(o); });
    fe.stream = mkEl('select', MFIELD + ' font-bold bg-slate-50'); const all = mkEl('option', '', 'All streams'); all.value = 'ALL'; fe.stream.append(all);
    fe.term = mkEl('select', MFIELD + ' font-bold bg-slate-50'); [1, 2, 3].forEach((t) => { const o = mkEl('option', '', `Term ${t}`); o.value = t; fe.term.append(o); });
    fe.term.value = '3';
    bar.append(fe.grade, fe.stream, fe.term);
    fe.msg = mkEl('p', 'text-xs font-semibold text-slate-600', '');

    // fee structure for the chosen grade and term
    const struct = mkEl('div', 'p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2 text-xs');
    struct.append(mkEl('p', 'font-extrabold text-slate-800', 'Fee items for this grade and term'));
    fe.items = mkEl('div', 'space-y-1');
    const add = mkEl('div', 'flex flex-wrap items-end gap-2');
    fe.iName = mkInput('text', MFIELD, { placeholder: 'e.g. Tuition, Lunch', maxLength: 60 });
    fe.iAmount = mkInput('number', MFIELD, { min: 0, step: '0.01', placeholder: 'Amount KES' }); fe.iAmount.style.width = '120px';
    fe.iOpt = mkInput('checkbox', ''); const optLab = mkEl('label', 'flex items-center gap-1 font-bold text-slate-700', ' Optional'); optLab.prepend(fe.iOpt);
    const addBtn = mkEl('button', 'px-4 py-2 rounded-xl bg-emerald-800 text-white font-bold cursor-pointer', 'Save item'); addBtn.type = 'button';
    add.append(fe.iName, fe.iAmount, optLab, addBtn);
    struct.append(fe.items, add);

    fe.summary = mkEl('div', 'flex flex-wrap gap-2 text-xs font-bold');
    fe.table = mkEl('div', 'overflow-x-auto border border-slate-200 rounded-xl');
    fe.detail = mkEl('div', 'space-y-3');
    box.append(bar, fe.msg, struct, fe.summary, fe.table, fe.detail);
    host.prepend(box);
    // the old demo matrix below shows invented numbers, so hide it once real fees are live
    const demo = document.getElementById('grade-fee-matrix-tbody');
    if (demo && demo.closest('.bg-white')) demo.closest('.bg-white').style.display = 'none';

    fe.grade.addEventListener('change', () => { fe.open = null; fe.detail.replaceChildren(); loadFees(); });
    fe.stream.addEventListener('change', loadLedger);
    fe.term.addEventListener('change', () => { fe.open = null; fe.detail.replaceChildren(); loadFees(); });
    addBtn.addEventListener('click', saveFeeItem);
  }

  async function initFees() {
    if (!api.tenantId) return;
    if (!['BURSAR', 'PRINCIPAL'].includes(api.role)) return;
    mountFees();
    if (fe.mounted) await loadFees();
  }

  async function loadFees() {
    fe.msg.textContent = 'Loading...';
    await Promise.all([loadItems(), loadLedger()]);
  }

  async function loadItems() {
    const r = await api.request(`/api/v1/fees/items/?grade=${encodeURIComponent(fe.grade.value)}&${feeParams()}`);
    if (!r.ok) { fe.msg.textContent = r.status === 403 ? 'Fees are for the school bursar and the principal.' : errorText(r); return; }
    const itemBtn = (txt, fn, danger) => { const b = mkEl('button', 'px-2.5 py-1 rounded-lg font-bold text-xs cursor-pointer border ' + (danger ? 'border-rose-300 text-rose-700' : 'border-emerald-800 text-emerald-800'), txt); b.type = 'button'; b.addEventListener('click', fn); return b; };
    const rows = r.data.results.map((i) => {
      const line = mkEl('div', 'flex flex-wrap items-center justify-between gap-2 bg-white rounded-lg border border-slate-200 px-3 py-1.5');
      const acts = mkEl('span', 'flex items-center gap-1.5');
      acts.append(itemBtn('Edit', async () => {
        const nm = prompt('Fee item name', i.name); if (nm === null) return;
        const am = prompt(`Amount in KES for ${nm.trim() || i.name}`, i.amount); if (am === null) return;
        const rr = await api.request(`/api/v1/fees/items/${i.id}/`, { method: 'PATCH', json: { name: nm.trim(), amount: am.trim() } });
        if (rr.ok) { showToast('Fee item updated.', 'success'); await loadFees(); } else showToast('Not saved: ' + errorText(rr), 'danger');
      }), itemBtn('Remove', async () => {
        if (!confirm(`Remove "${i.name}" from this grade and term? Learners' totals will go down by ${kes(i.amount)}.`)) return;
        const rr = await api.request(`/api/v1/fees/items/${i.id}/`, { method: 'DELETE' });
        if (rr.ok) { showToast('Fee item removed.', 'success'); await loadFees(); } else showToast('Not removed: ' + errorText(rr), 'danger');
      }, true));
      line.append(mkEl('span', 'font-bold text-slate-800', i.name + (i.optional ? ' (optional)' : '')), mkEl('span', 'font-mono font-bold text-slate-900', kes(i.amount)), acts);
      return line;
    });
    fe.items.replaceChildren(...(rows.length ? rows : [mkEl('p', 'text-slate-500', 'No fee items yet for this grade and term. Add one below.')]),
      mkEl('p', 'font-extrabold text-slate-800 pt-1', `Compulsory total per learner: ${kes(r.data.total_compulsory)}`));
  }

  async function saveFeeItem() {
    const name = fe.iName.value.trim();
    if (!name) { showToast('Name the fee item first.', 'danger'); return; }
    const r = await api.request('/api/v1/fees/items/', { json: { grade: fe.grade.value, term: Number(fe.term.value), year: fe.year, name, amount: fe.iAmount.value, optional: fe.iOpt.checked } });
    if (!r.ok) { showToast('Not saved: ' + errorText(r), 'danger'); return; }
    showToast(r.status === 201 ? 'Fee item added.' : 'Fee item updated.', 'success');
    fe.iName.value = ''; fe.iAmount.value = ''; fe.iOpt.checked = false;
    await loadFees();
  }

  async function loadLedger() {
    const r = await api.request(`/api/v1/fees/ledger/?grade=${encodeURIComponent(fe.grade.value)}&stream=${encodeURIComponent(fe.stream.value)}&${feeParams()}`);
    if (!r.ok) { fe.msg.textContent = errorText(r); return; }
    fe.msg.textContent = r.data.rows.length ? '' : 'No learners in this grade yet.';
    fe.rows = r.data.rows;
    const streams = [...new Set(r.data.rows.map((x) => x.stream))];
    if (fe.stream.value === 'ALL' && streams.length) {
      fe.stream.replaceChildren(...[['ALL', 'All streams'], ...streams.map((s) => [s, s])].map(([v, n]) => { const o = mkEl('option', '', n); o.value = v; return o; }));
    }
    const t = r.data.totals;
    fe.summary.replaceChildren(
      ...[[`Charged ${kes(t.charged)}`, '#e2e8f0', '#0f172a'], [`Paid ${kes(t.paid)}`, '#a7f3d0', '#064e3b'], [`Bursary/CDF ${kes(t.sponsored)}`, '#bae6fd', '#0c4a6e'],
        [`Balance ${kes(t.balance)}`, t.balance > 0 ? '#fecdd3' : '#a7f3d0', t.balance > 0 ? '#881337' : '#064e3b'],
        [r.data.collected_pct === null ? 'Collected: no fees set' : `Collected ${r.data.collected_pct}%`, '#fde68a', '#78350f']]
        .map(([txt, bg, fg]) => { const s = mkEl('span', 'px-3 py-1 rounded-lg', txt); s.style.background = bg; s.style.color = fg; return s; }));
    drawLedger();
  }

  function drawLedger() {
    const table = mkEl('table', 'w-full text-left border-collapse text-xs');
    const head = mkEl('tr', 'bg-slate-50 text-[11px] font-bold uppercase text-slate-500 border-b border-slate-200');
    ['Adm no', 'Learner', 'Stream', 'Charged', 'Paid', 'Bursary/CDF', 'Balance', ''].forEach((h) => head.append(mkEl('th', 'py-2 px-3', h)));
    const thead = mkEl('thead'); thead.append(head);
    const tbody = mkEl('tbody', 'divide-y divide-slate-100');
    fe.rows.forEach((x) => {
      const tr = mkEl('tr');
      [x.admission_number, x.full_name, x.stream, kes(x.charged), kes(x.paid), kes(x.sponsored)].forEach((v, i) => tr.append(mkEl('td', 'py-2 px-3' + (i > 2 ? ' font-mono' : ''), v)));
      tr.append(mkEl('td', 'py-2 px-3 font-mono font-extrabold ' + (x.balance > 0 ? 'text-rose-700' : 'text-emerald-700'), kes(x.balance)));
      const td = mkEl('td', 'py-2 px-3'); const b = mkEl('button', 'px-3 py-1 rounded-lg bg-emerald-800 text-white font-bold cursor-pointer', 'Open'); b.type = 'button';
      b.addEventListener('click', () => openStatement(x.learner_id)); td.append(b); tr.append(td); tbody.append(tr);
    });
    table.append(thead, tbody); fe.table.replaceChildren(table);
  }

  async function openStatement(learnerId) {
    fe.open = learnerId;
    const r = await api.request(`/api/v1/fees/statement/?learner_id=${encodeURIComponent(learnerId)}&${feeParams()}`);
    if (!r.ok) { showToast('Could not open: ' + errorText(r), 'danger'); return; }
    const d = r.data, box = mkEl('div', 'p-4 rounded-xl border border-emerald-200 bg-emerald-50/40 space-y-3 text-xs');
    box.append(mkEl('p', 'text-sm font-extrabold text-slate-900', `${d.learner.full_name} · ${d.learner.admission_number} · Term ${d.term} ${d.year}`),
      mkEl('p', 'font-bold text-slate-700', `Charged ${kes(d.charged)} · Paid ${kes(d.paid)} · Balance ${kes(d.balance)}`));

    const optional = d.items.filter((i) => i.optional);
    if (optional.length) {
      const o = mkEl('div', 'flex flex-wrap items-center gap-3'); o.append(mkEl('span', 'font-bold text-slate-700', 'Optional items taken:'));
      const boxes = optional.map((i) => { const c = mkInput('checkbox', ''); c.checked = i.charged; const l = mkEl('label', 'flex items-center gap-1', ` ${i.name} (${kes(i.amount)})`); l.prepend(c); o.append(l); return [i, c]; });
      const sv = mkEl('button', 'px-3 py-1 rounded-lg border border-slate-300 font-bold cursor-pointer', 'Save choices'); sv.type = 'button';
      sv.addEventListener('click', async () => {
        const rr = await api.request('/api/v1/fees/optin/', { json: { learner_id: learnerId, term: Number(fe.term.value), year: fe.year, fee_item_ids: boxes.filter(([, c]) => c.checked).map(([i]) => i.id) } });
        if (rr.ok) { showToast('Optional items saved.', 'success'); await loadLedger(); await openStatement(learnerId); } else showToast('Not saved: ' + errorText(rr), 'danger');
      });
      o.append(sv); box.append(o);
    }

    // record a payment
    const pay = mkEl('div', 'flex flex-wrap items-end gap-2 p-3 rounded-xl bg-white border border-slate-200');
    const lab = (t, input) => { const w = mkEl('label', 'flex flex-col gap-1 font-bold text-slate-700', t); w.append(input); return w; };
    const amt = mkInput('number', MFIELD, { min: 0, step: '0.01' }); amt.style.width = '110px';
    const src = mkEl('select', MFIELD); [['MPESA', 'M-Pesa'], ['BANK', 'Bank'], ['CASH', 'Cash'], ['BURSARY', 'Bursary'], ['CDF', 'CDF']].forEach(([v, n]) => { const o = mkEl('option', '', n); o.value = v; src.append(o); });
    const ref = mkInput('text', MFIELD, { maxLength: 40, placeholder: 'M-Pesa code / slip no' }); ref.style.width = '170px';
    const day = mkInput('date', MFIELD); day.value = new Date().toISOString().slice(0, 10);
    const go = mkEl('button', 'px-4 py-2 rounded-xl bg-emerald-800 text-white font-bold cursor-pointer', 'Record payment'); go.type = 'button';
    pay.append(lab('Amount (KES)', amt), lab('Source', src), lab('Reference', ref), lab('Date received', day), go);
    go.addEventListener('click', async () => {
      go.disabled = true;
      const rr = await api.request('/api/v1/fees/payments/', { json: { learner_id: learnerId, term: Number(fe.term.value), year: fe.year, amount: amt.value, source: src.value, reference: ref.value, received_on: day.value } });
      go.disabled = false;
      if (rr.ok) { showToast(`Payment recorded. Balance now ${kes(rr.data.balance)}.`, 'success'); await loadLedger(); await openStatement(learnerId); }
      else showToast('Not recorded: ' + errorText(rr), 'danger');
    });
    const info = await api.request('/api/v1/fees/stk/info/', { method: 'GET' });
    if (d.balance > 0 && info.ok && !info.data.online) {
      pay.append(mkEl('p', 'basis-full text-[11px] text-slate-500', 'Phone payment requests are not switched on for this school. Record cash, bank and M-Pesa payments here as before.'));
    }
    if (d.balance > 0 && info.ok && info.data.online) {
      const rq = mkEl('button', 'px-4 py-2 rounded-xl border border-emerald-800 text-emerald-800 font-bold cursor-pointer', 'Send payment request to phone'); rq.type = 'button';
      rq.title = 'The parent gets an M-Pesa prompt and only enters their PIN';
      rq.addEventListener('click', () => requestFeePayment(learnerId, Number(fe.term.value), fe.year, d.balance, async () => { await loadLedger(); await openStatement(learnerId); }));
      pay.append(rq);
    }
    box.append(pay);

    // history, with reversal
    const hist = mkEl('div', 'space-y-1'); hist.append(mkEl('p', 'font-extrabold text-slate-800', 'Payments'));
    if (!d.payments.length) hist.append(mkEl('p', 'text-slate-500', 'No payments yet.'));
    d.payments.forEach((p) => {
      const line = mkEl('div', 'flex flex-wrap items-center justify-between gap-2 bg-white rounded-lg border border-slate-200 px-3 py-1.5');
      const label = `${p.received_on} · ${p.source}${p.reference ? ' ' + p.reference : ''} · ${kes(p.amount)}` + (p.is_reversal ? ` · REVERSAL: ${p.reason}` : '') + (p.reversed ? ' · reversed' : '');
      const t = mkEl('span', 'font-semibold ' + (p.reversed || p.is_reversal ? 'text-slate-400 line-through' : 'text-slate-800'), label);
      line.append(t);
      if (!p.reversed && !p.is_reversal) {
        const rv = mkEl('button', 'px-2 py-1 rounded-lg border border-rose-300 text-rose-700 font-bold cursor-pointer', 'Reverse'); rv.type = 'button';
        rv.addEventListener('click', async () => {
          const reason = window.prompt('Why is this payment being reversed? (at least 5 characters)');
          if (!reason) return;
          const rr = await api.request(`/api/v1/fees/payments/${p.id}/reverse/`, { json: { reason } });
          if (rr.ok) { showToast('Payment reversed.', 'success'); await loadLedger(); await openStatement(learnerId); } else showToast('Not reversed: ' + errorText(rr), 'danger');
        });
        line.append(rv);
      }
      hist.append(line);
    });
    box.append(hist);
    fe.detail.replaceChildren(box);
  }

  document.addEventListener('elimu:signed-in', () => { initFees(); });

  // ---------------------------------------------------------------- e-Analytics: real numbers instead of demo data
  const PALETTE = ['#065f46', '#d97706', '#0ea5e9', '#7c3aed', '#be123c', '#475569'];
  const HEAT = { EE: 'bg-emerald-600 text-white', ME: 'bg-emerald-200 text-emerald-950', AE: 'bg-amber-200 text-amber-950', BE: 'bg-rose-200 text-rose-950' };
  const band4 = (p) => (p >= 75 ? 'EE' : p >= 41 ? 'ME' : p >= 21 ? 'AE' : 'BE');
  let anaBanner = null;

  function anaNote(canvasId, text) {   // show a plain message instead of an empty chart
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    let note = canvas.parentElement.querySelector('[data-note]');
    if (!note) { note = document.createElement('p'); note.dataset.note = '1'; note.className = 'text-xs text-slate-500 text-center py-16'; canvas.parentElement.append(note); }
    note.textContent = text || '';
    note.style.display = text ? 'block' : 'none';
    canvas.style.display = text ? 'none' : 'block';
  }

  function anaChart(key, canvasId, config, emptyText) {
    if (chartInstances[key]) chartInstances[key].destroy();
    delete chartInstances[key];
    anaNote(canvasId, emptyText);
    if (!emptyText) chartInstances[key] = new Chart(document.getElementById(canvasId), config);
  }

  const baseOpts = (extra = {}) => ({ responsive: true, maintainAspectRatio: false, ...extra });

  window.updateAnalyticsCharts = async function () {
    if (!api.tenantId) return;
    const scope = document.getElementById('ana-scope-select').value;
    const grade = document.getElementById('ana-grade-select').value;
    const stream = document.getElementById('ana-stream-select').value;
    const termSel = document.getElementById('global-term-select');
    const term = Number((termSel.value.match(/\d/) || ['3'])[0]);
    const year = Number(((termSel.selectedOptions[0] || {}).textContent || '').match(/\((\d{4})\)/)?.[1] || new Date().getFullYear());
    const panel = document.getElementById('mod-analytics');
    if (!anaBanner) { anaBanner = document.createElement('p'); anaBanner.className = 'text-xs font-semibold text-slate-600 px-1'; panel.prepend(anaBanner); }

    const r = await api.request(`/api/v1/analytics/overview/?scope=${scope}&grade=${encodeURIComponent(grade)}&stream=${encodeURIComponent(stream)}&term=${term}&year=${year}`);
    if (!r.ok) { anaBanner.textContent = r.status === 403 ? 'Analytics is for teachers, heads of department and the principal.' : 'Could not load analytics: ' + errorText(r); return; }
    const d = r.data;
    const label = scope === 'SCHOOL' ? 'Whole school' : grade;
    anaBanner.textContent = `Real data from your school: ${d.kpi.marks} mark${d.kpi.marks === 1 ? '' : 's'} · ${label} · Term ${d.term} ${d.year}` + (d.role === 'TEACHER' ? ' · your subjects and classes only' : '');

    // headline numbers
    const kp = document.querySelectorAll('#mod-analytics .grid.grid-cols-2 .font-mono');
    document.getElementById('kpi-mean-score').textContent = d.kpi.mean === null ? 'No marks yet' : `${d.kpi.mean}% (${d.kpi.level})`;
    document.getElementById('kpi-grade-label').textContent = `${label} • Term ${d.term}`;
    const setKpi = (el, big, small) => { if (!el) return; el.textContent = big; if (el.nextElementSibling) el.nextElementSibling.textContent = small; };
    setKpi(kp[1], d.kpi.attendance === null ? 'No data yet' : `${d.kpi.attendance}%`, 'Last 30 days, from roll-call');
    setKpi(kp[2], d.fees ? `${d.fees.collected_pct}%` : 'Not recorded', d.fees ? `${kes(d.fees.charged)} charged this term` : (d.role === 'PRINCIPAL' ? 'Set fee items under e-Admin' : 'Principal only'));
    setKpi(kp[3], d.store ? String(d.store.unlocks) : '-', d.store ? `KES ${d.store.kes.toLocaleString()} unlocked by your school` : 'Principal and HOD only');

    // 1. subject means per stream
    const s = d.streams;
    anaChart('streamBar', 'chart-stream-bar', { type: 'bar', data: { labels: s.subjects, datasets: s.series.map((x, i) => ({ label: `${label} ${x.stream}`, data: x.values, backgroundColor: PALETTE[i % PALETTE.length], borderRadius: 6 })) },
      options: baseOpts({ plugins: { legend: { position: 'bottom' } }, scales: { y: { min: 0, max: 100 } } }) }, s.subjects.length ? '' : 'No marks entered for this selection yet.');
    // 2. progression
    anaChart('termLine', 'chart-term-line', { type: 'line', data: { labels: d.progression.labels, datasets: [{ label: `${label} progression (%)`, data: d.progression.values, borderColor: '#059669', backgroundColor: 'rgba(5,150,105,0.12)', fill: true, tension: 0.3 }] },
      options: baseOpts({ plugins: { legend: { position: 'bottom' } }, scales: { y: { min: 0, max: 100 } } }) }, d.progression.labels.length ? '' : 'No assessments with marks yet.');
    // 3. competencies (not recorded yet)
    const cm = d.competencies;
    anaChart('cbcRadar', 'chart-cbc-radar', cm ? { type: 'radar', data: { labels: cm.labels, datasets: [{ label: `${label} average rating (1 = BE, 4 = EE)`, data: cm.values, borderColor: '#047857', backgroundColor: 'rgba(4,120,87,0.2)' }] },
      options: baseOpts({ scales: { r: { min: 0, max: 4, ticks: { stepSize: 1 } } } }) } : {}, cm ? '' : 'No competency ratings for this term yet. Class teachers add them under e-Records, Competencies.');
    // 4. assessment types
    anaChart('catTraj', 'chart-cat-trajectory', { type: 'bar', data: { labels: d.kinds.labels, datasets: [{ label: 'Mean attainment %', data: d.kinds.values, backgroundColor: PALETTE, borderRadius: 8 }] },
      options: baseOpts({ plugins: { legend: { display: false } }, scales: { y: { min: 0, max: 100 } } }) }, d.kinds.labels.length ? '' : 'No assessments in this term yet.');
    // 5. attendance vs score
    anaChart('attScatter', 'chart-attendance-scatter', { type: 'scatter', data: { datasets: [{ label: 'Learners (attendance % vs mean score %)', data: d.scatter, backgroundColor: '#059669' }] },
      options: baseOpts({ scales: { x: { min: 0, max: 100, title: { display: true, text: 'Attendance %' } }, y: { min: 0, max: 100, title: { display: true, text: 'Mean score %' } } } }) }, d.scatter.length ? '' : 'Needs both roll-call and marks for the same learners.');
    // 6. fees (not recorded yet)
    const fs = d.fees;
    anaChart('feeDoughnut', 'chart-fee-doughnut', fs ? { type: 'doughnut', data: { labels: fs.labels, datasets: [{ data: fs.values, backgroundColor: ['#059669', '#0ea5e9', '#7c3aed', '#fda4af'] }] },
      options: baseOpts({ plugins: { legend: { position: 'bottom' } } }) } : {}, fs ? '' : (d.role === 'PRINCIPAL' ? 'No fee items set for this selection yet. The bursar adds them under e-Admin.' : 'Fee collection is visible to the principal only.'));
    // 7. library unlocks
    anaChart('storeBar', 'chart-store-bar', { type: 'bar', data: { labels: d.store ? d.store.labels : [], datasets: [{ label: 'KES unlocked (Till 323253)', data: d.store ? d.store.values : [], backgroundColor: PALETTE, borderRadius: 6 }] },
      options: baseOpts({ plugins: { legend: { display: false } } }) }, d.store ? (d.store.unlocks ? '' : 'No library purchases by your school yet.') : 'Visible to the principal and heads of department.');

    // 8. girls and boys
    const gd = d.gender, sum = document.getElementById('gender-summary');
    const hasG = gd && gd.series.some((x) => x.mean !== null);
    anaChart('genderBar', 'chart-gender-bar', hasG ? { type: 'bar', data: { labels: gd.subjects, datasets: gd.series.map((x, i) => ({ label: `${x.gender} (${x.learners} learner${x.learners === 1 ? '' : 's'})`, data: x.values, backgroundColor: i === 0 ? '#e11d48' : '#0369a1', borderRadius: 6 })) },
      options: baseOpts({ plugins: { legend: { position: 'bottom' } }, scales: { y: { min: 0, max: 100 } } }) } : {},
      hasG ? '' : 'Not enough marks with gender recorded for this selection yet.');
    const tot = document.getElementById('gender-totals');
    if (tot) {
      tot.replaceChildren();
      if (gd) {
        const [f, m] = gd.series;
        const tile = (x, color) => {
          const t = mkEl('div', 'rounded-xl border p-3 text-center'); t.style.borderColor = color;
          t.append(mkEl('div', 'text-[11px] font-extrabold uppercase tracking-wider text-slate-600', x.gender));
          const big = mkEl('div', 'text-3xl font-extrabold', x.mean !== null ? `${x.mean}%` : '-'); big.style.color = color; t.append(big);
          t.append(mkEl('div', 'text-[11px] text-slate-500', x.hidden ? `fewer than ${gd.min_learners} learners` : `${x.learners} learner${x.learners === 1 ? '' : 's'} with marks`));
          return t;
        };
        tot.append(tile(f, '#e11d48'), tile(m, '#0369a1'));
        if (f.mean !== null && m.mean !== null) {
          const diff = Math.abs(f.mean - m.mean).toFixed(1);
          const c = mkEl('div', 'col-span-2 text-center text-xs font-semibold text-slate-700', f.mean === m.mean ? 'Girls and boys are level overall.' : `${f.mean > m.mean ? 'Girls' : 'Boys'} are ahead overall by ${diff} points.`);
          tot.append(c);
        }
      }
    }
    if (sum) {
      const lines = [];
      if (hasG) {
        const [f, m] = gd.series;
        if (f.mean !== null && m.mean !== null) lines.push(`Overall: girls ${f.mean}%, boys ${m.mean}%.`);
        const lead = (a, b) => gd.subjects.map((s, i) => [s, a.values[i], b.values[i]]).filter((t) => t[1] !== null && t[2] !== null && t[1] - t[2] >= 2).sort((x, y) => (y[1] - y[2]) - (x[1] - x[2])).slice(0, 3).map((t) => `${t[0]} (+${(t[1] - t[2]).toFixed(1)})`);
        const g = lead(f, m), b = lead(m, f);
        if (g.length) lines.push('Girls lead in: ' + g.join(', ') + '.');
        if (b.length) lines.push('Boys lead in: ' + b.join(', ') + '.');
      }
      gd.series.filter((x) => x.hidden).forEach((x) => lines.push(`${x.gender}: fewer than ${gd.min_learners} learners here, so no figure is shown.`));
      if (gd.unrecorded) lines.push(`${gd.unrecorded} learner${gd.unrecorded === 1 ? ' has' : 's have'} no gender recorded and ${gd.unrecorded === 1 ? 'is' : 'are'} left out.`);
      sum.textContent = lines.join(' ');
    }

    // 9. girls and boys: levels and grade by grade
    const hasL = gd && gd.levels && gd.levels.some((x) => x.percent.some((v) => v !== null));
    const lvlNames = { EE: 'EE (Exceeding)', ME: 'ME (Meeting)', AE: 'AE (Approaching)', BE: 'BE (Below)' };
    anaChart('genderLevels', 'chart-gender-levels', hasL ? { type: 'bar', data: { labels: (gd.level_order || []).map((k) => lvlNames[k] || k), datasets: gd.levels.map((x, i) => ({ label: `${x.gender} (${x.learners})`, data: x.percent, backgroundColor: i === 0 ? '#e11d48' : '#0369a1', borderRadius: 6 })) },
      options: baseOpts({ plugins: { legend: { position: 'bottom' } }, scales: { y: { min: 0, max: 100, title: { display: true, text: '% of learners' } } } }) } : {},
      hasL ? '' : 'Not enough marks with gender recorded for this selection yet.');
    const gg = document.getElementById('gender-grades');
    if (gg) {
      gg.replaceChildren();
      const rows = ((gd && gd.grades) || []).map((r) => [r.grade, r.girls !== null ? `${r.girls}%` : `hidden (${r.girls_n})`, r.boys !== null ? `${r.boys}%` : `hidden (${r.boys_n})`,
        r.gap === null ? '-' : (r.gap === 0 ? 'Level' : `${r.gap > 0 ? 'Girls' : 'Boys'} +${Math.abs(r.gap)}`)]);
      if (rows.length) gg.append(dTable(['Grade', 'Girls mean', 'Boys mean', 'Gap'], rows, ''));
    }

    drawHeatmap(d.heatmap, grade);
  };

  function drawHeatmap(h, selected) {
    const box = document.getElementById('cbc-heatmap-container');
    if (!box) return;
    if (!h.grades.length) { box.replaceChildren(Object.assign(document.createElement('p'), { className: 'text-xs text-slate-500 py-6', textContent: 'No marks entered for this term yet.' })); return; }
    const table = document.createElement('table'); table.className = 'w-full text-xs border-collapse';
    const th = (t, cls = '') => { const c = document.createElement('th'); c.className = 'p-2 text-center border border-slate-200 bg-slate-50 text-slate-600 font-bold ' + cls; c.textContent = t; return c; };
    const head = document.createElement('tr'); head.append(th('Grade', 'text-left'), ...h.subjects.map((x) => th(x)));
    const thead = document.createElement('thead'); thead.append(head);
    const tbody = document.createElement('tbody');
    h.grades.forEach((g) => {
      const tr = document.createElement('tr'); if (g.grade === selected) tr.className = 'ring-2 ring-amber-500';
      const first = document.createElement('td'); first.className = 'p-2 font-extrabold border border-slate-200 bg-slate-50 text-slate-900'; first.textContent = g.grade; tr.append(first);
      h.subjects.forEach((sub) => {
        const v = g.values[sub]; const td = document.createElement('td');
        td.className = 'p-2 text-center font-mono font-bold border border-slate-200 ' + (v === null || v === undefined ? 'text-slate-300' : HEAT[band4(v)]);
        td.textContent = v === null || v === undefined ? '-' : `${v}% (${band4(v)})`; tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(thead, tbody); box.replaceChildren(table);
  }

  window.renderCbcHeatmap = function () {};   // the demo heatmap is replaced by drawHeatmap above
  document.addEventListener('elimu:signed-in', () => { if (state.activeModule === 'analytics') window.updateAnalyticsCharts(); });

  window.ElimuAPI = api;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();