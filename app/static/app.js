'use strict';
/* Healthcare Quality & Patient Safety CAPA Assistant — single-page client.
   No external libraries or CDNs. All dynamic text is escaped via esc(). */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const state = {user: null, meta: null, assignable: null};
const REPORTERS = ['hospital_staff', 'safety_auditor', 'quality_officer'];
const SHORT_CAT = {infection_control: 'Infection control', equipment_safety: 'Equipment safety', medication_storage: 'Medication storage',
  patient_identification: 'Patient identification', sterilisation: 'Sterilisation', documentation: 'Documentation',
  facility_hazard: 'Facility hazards', administrative: 'Administrative', other: 'Other'};
const SEV_COLOR = {Low: '#1b9a73', Medium: '#e0a100', High: '#e0701f', Critical: '#b5233a'};
const ICONS = {
  dashboard: '<path d="M4 13h6V4H4zM14 20h6V11h-6zM4 20h6v-5H4zM14 9h6V4h-6z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/>',
  report: '<path d="M12 5v14M5 12h14" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
  incidents: '<path d="M5 6h14M5 12h14M5 18h9" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  actions: '<path d="M5 12l4 4 10-10" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
  admin: '<circle cx="12" cy="8" r="3.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M5 20c0-4 3-6 7-6s7 2 7 6" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>',
  account: '<rect x="5" y="11" width="14" height="9" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 11V8a4 4 0 018 0v3" fill="none" stroke="currentColor" stroke-width="2"/>',
  about: '<circle cx="12" cy="12" r="8.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 11v5M12 8v.01" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/>',
};

/* ------------------------------------------------------------ utilities */
async function api(url, opts = {}) {
  const o = {credentials: 'same-origin', ...opts};
  if (o.json !== undefined) {
    o.method = o.method || 'POST';
    o.headers = {'Content-Type': 'application/json'};
    o.body = JSON.stringify(o.json);
    delete o.json;
  }
  const r = await fetch(url, o);
  let d = {};
  try { d = await r.json(); } catch { /* non-JSON */ }
  if (r.status === 401 && !url.startsWith('/api/auth/')) { loggedOut(); throw new Error(d.detail || 'Please log in again.'); }
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : `Request failed (${r.status})`);
  return d;
}
function toast(msg, type = '') {
  const t = document.createElement('div');
  t.className = 'toast ' + type; t.textContent = msg;
  $('#toasts').appendChild(t);
  setTimeout(() => t.remove(), type === 'err' ? 7000 : 3800);
}
const money = n => '₹' + Number(n || 0).toLocaleString('en-IN', {minimumFractionDigits: Number.isInteger(Number(n)) ? 0 : 2, maximumFractionDigits: 2});
const fdate = iso => { if (!iso) return '—'; const d = new Date(iso.length === 10 ? iso + 'T00:00:00' : iso); return isNaN(d) ? esc(iso) : d.toLocaleDateString('en-IN', {day: '2-digit', month: 'short', year: 'numeric'}); };
const fdt = iso => { const d = new Date(iso); return isNaN(d) ? esc(iso) : d.toLocaleString('en-IN', {day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit'}); };
const sevChip = s => `<span class="chip sev-${esc(String(s).toLowerCase())}">${esc(s)}</span>`;
function statusClass(s) {
  if (['Submitted', 'More Information Required'].includes(s)) return 'st-new';
  if (['Under Investigation', 'Approved - Actions In Progress'].includes(s)) return 'st-work';
  if (['Pending Quality Review', 'Pending Manager Approval', 'Awaiting Effectiveness Verification', 'Pending Closure Acceptance'].includes(s)) return 'st-wait';
  if (['Correction Required', 'Rejected - Revision Required', 'Reopened - Investigation Required', 'Cancelled'].includes(s)) return 'st-back';
  return 'st-done';
}
const statusChip = s => `<span class="chip ${statusClass(s)}">${esc(s)}</span>`;
const pct = v => Math.round(v * 100) + '%';
const debounce = (fn, ms = 250) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
const todayIso = () => new Date().toISOString().slice(0, 10);

function setMain(html) { const m = $('#main'); m.innerHTML = html; window.scrollTo(0, 0); return m; }
function errorView(e) { return setMain(`<div class="note bad" role="alert">${esc(e.message)}</div>`); }

/* ------------------------------------------------------------ SVG charts */
function donut(data, size = 170) {
  const total = data.reduce((a, d) => a + d.value, 0);
  if (!total) return '<div class="empty">No data yet</div>';
  const r = 62, c = 80, w = 26; let a0 = -Math.PI / 2, paths = '';
  data.filter(d => d.value > 0).forEach(d => {
    const frac = d.value / total, a1 = a0 + frac * Math.PI * 2 - (frac === 1 ? 0.0001 : 0);
    const p = (a, rr) => `${(c + rr * Math.cos(a)).toFixed(2)} ${(c + rr * Math.sin(a)).toFixed(2)}`;
    const large = a1 - a0 > Math.PI ? 1 : 0;
    paths += `<path d="M${p(a0, r)} A${r} ${r} 0 ${large} 1 ${p(a1, r)}" fill="none" stroke="${d.color}" stroke-width="${w}"><title>${esc(d.label)}: ${d.value}</title></path>`;
    a0 += frac * Math.PI * 2;
  });
  return `<svg viewBox="0 0 160 160" width="${size}" height="${size}" role="img" aria-label="Severity distribution">${paths}<text x="80" y="78" text-anchor="middle" font-size="26" font-weight="800" fill="#12324a">${total}</text><text x="80" y="96" text-anchor="middle" font-size="11" fill="#5b7186">incidents</text></svg>`;
}
function hbars(rows, color = '#0f9488', labelW = 150) {
  const max = Math.max(1, ...rows.map(r => r.value));
  const h = 30, W = 520, barW = W - labelW - 40;
  const body = rows.map((r, i) => {
    const y = i * h, bw = Math.max(r.value ? 3 : 0, (r.value / max) * barW);
    return `<g><title>${esc(r.title || r.label)}: ${r.value}</title><text x="0" y="${y + 18}" font-size="13.5" fill="#34536b">${esc(r.label)}</text><rect x="${labelW}" y="${y + 5}" width="${bw}" height="16" rx="4" fill="${r.color || color}"/><text x="${labelW + bw + 6}" y="${y + 18}" font-size="13.5" font-weight="700" fill="#12324a">${r.value}</text></g>`;
  }).join('');
  return `<svg viewBox="0 0 ${W} ${rows.length * h + 4}" role="img" aria-label="Bar chart">${body}</svg>`;
}
function monthly(rows) {
  if (!rows.some(r => r.reported || r.closed)) return '<div class="empty">No incidents reported in the last 6 months.</div>';
  const W = 520, H = 230, pad = 28, base = H - 26;
  const max = Math.max(3, ...rows.flatMap(r => [r.reported, r.closed]));
  const slot = (W - pad) / rows.length, bw = Math.min(22, slot / 3);
  const mon = m => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', {month: 'short'});
  let out = '';
  [0, .5, 1].forEach(f => { const y = base - f * (base - 14); out += `<line x1="${pad}" x2="${W}" y1="${y}" y2="${y}" stroke="#e1ebf0"/><text x="${pad - 6}" y="${y + 4}" text-anchor="end" font-size="11" fill="#5b7186">${Math.round(max * f)}</text>`; });
  rows.forEach((r, i) => {
    const x = pad + i * slot + slot / 2, h1 = (r.reported / max) * (base - 14), h2 = (r.closed / max) * (base - 14);
    out += `<g><title>${esc(mon(r.month))}: ${r.reported} reported, ${r.closed} closed</title><rect x="${x - bw - 1}" y="${base - h1}" width="${bw}" height="${h1}" rx="3" fill="#2575c4"/><rect x="${x + 1}" y="${base - h2}" width="${bw}" height="${h2}" rx="3" fill="#0f9488"/><text x="${x}" y="${H - 8}" text-anchor="middle" font-size="12" fill="#34536b">${mon(r.month)}</text></g>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Incidents reported and closed per month">${out}</svg>`;
}
function confBar(v, low) {
  return `<div class="meter"><svg viewBox="0 0 100 10" preserveAspectRatio="none" role="img" aria-label="Confidence ${pct(v)}"><rect width="100" height="10" rx="5" fill="#e4edf2"/><rect width="${(v * 100).toFixed(1)}" height="10" rx="5" fill="${low ? '#d98a00' : '#0f9488'}"/></svg><b>${pct(v)}</b></div>`;
}

/* ------------------------------------------------------------ dialog */
let dialogSeq = 0;
function dialog({title, intro = '', fields = [], ok = 'Confirm', danger = false, run}) {
  const dlg = $('#dlg'), seq = ++dialogSeq;
  $('#dlgTitle').textContent = title; $('#dlgIntro').textContent = intro; $('#dlgErr').textContent = '';
  $('#dlgFields').innerHTML = fields.map(f => {
    const req = f.required ? ' required' : '', min = f.minlength ? ` minlength="${f.minlength}"` : '';
    let ctl;
    if (f.type === 'textarea') ctl = `<textarea name="${f.name}"${req}${min} maxlength="${f.max || 1000}" placeholder="${esc(f.placeholder || '')}">${esc(f.value || '')}</textarea>`;
    else if (f.type === 'select') ctl = `<select name="${f.name}"${req}>${f.options.map(([v, l]) => `<option value="${esc(v)}"${v === f.value ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
    else if (f.type === 'file') ctl = `<input name="${f.name}" type="file"${req} accept="${esc(f.accept || 'image/png,image/jpeg,image/webp')}">`;
    else ctl = `<input name="${f.name}" type="${f.type || 'text'}"${f.readonly ? ' readonly class="secret-box"' : ''}${req}${min}${f.min ? ` min="${f.min}"` : ''}${f.max ? ` max="${f.max}"` : ''}${f.step ? ` step="${f.step}"` : ''} value="${esc(f.value || '')}">`;
    return `<label>${esc(f.label)}${ctl}</label>`;
  }).join('');
  const okBtn = $('#dlgOk'); okBtn.textContent = ok; okBtn.className = 'btn ' + (danger ? 'danger' : 'primary'); okBtn.disabled = false;
  const form = $('#dlgForm');
  form.onsubmit = async e => {
    e.preventDefault();
    okBtn.disabled = true; $('#dlgErr').textContent = '';
    try { await run(Object.fromEntries(new FormData(form)), form); if (seq === dialogSeq) dlg.close(); }
    catch (err) { $('#dlgErr').textContent = err.message; okBtn.disabled = false; }
  };
  $('#dlgCancel').onclick = () => dlg.close();
  dlg.showModal();
  const first = $('#dlgFields').querySelector('textarea,input,select'); if (first) first.focus();
}

/* ------------------------------------------------------------ auth */
function populateSignupDepts() {
  const sel = $('#signupDept');
  if (!sel || !state.meta) return;
  const cur = sel.value;
  sel.innerHTML = '<option value="">None / assign later</option>' + state.meta.departments.map(d => `<option${d === cur ? ' selected' : ''}>${esc(d)}</option>`).join('');
}
function showAuth(tab = 'login') {
  $('#authScreen').classList.remove('hidden'); $('#appShell').classList.add('hidden');
  $('#loginForm').classList.toggle('hidden', tab !== 'login'); $('#signupForm').classList.toggle('hidden', tab !== 'signup');
  $('#recoverForm').classList.toggle('hidden', tab !== 'recover');
  $('#loginTab').classList.toggle('active', tab === 'login'); $('#signupTab').classList.toggle('active', tab === 'signup');
  $('#loginTab').setAttribute('aria-selected', tab === 'login'); $('#signupTab').setAttribute('aria-selected', tab === 'signup');
  $('#authTitle').textContent = tab === 'login' ? 'Sign in' : tab === 'signup' ? 'Create your account' : 'Recover your account';
  $('#authMsg').textContent = '';
  if (tab === 'signup') populateSignupDepts();
  if (tab === 'recover') recoverStep1();
}
function loggedOut() { state.user = null; showAuth('login'); }
$('#loginTab').onclick = () => showAuth('login'); $('#signupTab').onclick = () => showAuth('signup');
$('#forgotLink').onclick = () => showAuth('recover'); $('#backToLogin').onclick = () => showAuth('login');
function authMsg(text, err) { const m = $('#authMsg'); m.className = 'form-msg' + (err ? ' err' : ''); m.textContent = text; }
function recoverStep1() {
  $('#recoverBody').innerHTML = '<label>Account email<input name="email" type="email" required autocomplete="username"></label><button class="btn primary" type="submit">Continue</button>';
  $('#recoverForm').onsubmit = async e => {
    e.preventDefault(); authMsg('Please wait…');
    const email = $('[name=email]', e.target).value;
    try {
      const d = await api('/api/auth/recovery/questions', {json: {email}});
      authMsg('');
      $('#recoverBody').innerHTML = `<p class="hint">Answers are not case-sensitive. Punctuation is ignored.</p>
        ${d.questions.map((q, i) => `<label>${esc(q.text)}<input name="a${i}" required autocomplete="off"></label>`).join('')}
        <label>New password<input name="new_password" type="password" required minlength="10" autocomplete="new-password"></label>
        <label>Confirm new password<input name="confirm_password" type="password" required minlength="10" autocomplete="new-password"></label>
        <button class="btn primary" type="submit">Reset password</button>`;
      $('#recoverForm').onsubmit = async ev => {
        ev.preventDefault(); authMsg('Please wait…');
        const f = ev.target;
        try {
          await api('/api/auth/recovery/reset', {json: {email, answers: [f.a0.value, f.a1.value], new_password: f.new_password.value, confirm_password: f.confirm_password.value}});
          f.reset(); showAuth('login'); authMsg('Password updated. Please log in with your new password.');
        } catch (err) { authMsg(err.message, true); }
      };
    } catch (err) { authMsg(err.message, true); }
  };
}
async function authSubmit(e, url) {
  e.preventDefault(); const msg = $('#authMsg'); msg.className = 'form-msg'; msg.textContent = 'Please wait?';
  try {
    const d = await api(url, {json: Object.fromEntries(new FormData(e.target))});
    e.target.reset(); enter(d.user);
  }
  catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
}
$('#loginForm').onsubmit = e => authSubmit(e, '/api/auth/login');
$('#signupForm').onsubmit = e => authSubmit(e, '/api/auth/signup');
$('#logoutBtn').onclick = async () => { try { await api('/api/auth/logout', {method: 'POST'}); } finally { location.hash = ''; loggedOut(); } };
$('#menuBtn').onclick = () => { const s = $('#sidebar'); const open = s.classList.toggle('open'); $('#menuBtn').setAttribute('aria-expanded', open); };

function enter(user) {
  state.user = user; state.assignable = null;
  $('#authScreen').classList.add('hidden'); $('#appShell').classList.remove('hidden');
  $('#userName').textContent = user.name; $('#userRole').textContent = user.role_label + (user.department ? ' · ' + user.department : '');
  if (!location.hash || location.hash === '#/') location.hash = '#/dashboard';
  route();
}

/* ------------------------------------------------------------ routing */
function navItems() {
  const r = state.user.role, items = [['dashboard', 'Dashboard']];
  if (REPORTERS.includes(r)) items.push(['report', 'Report incident']);
  items.push(['incidents', 'Incidents']);
  if (r !== 'admin') items.push(['actions', 'My actions']);
  if (r === 'admin') items.push(['admin', 'Administration']);
  items.push(['about', 'Model & safety notes'], ['account', 'Account & security']);
  return items;
}
function route() {
  if (!state.user) return;
  if (state.user.must_change_password) { $('#nav').innerHTML = ''; viewAccount(true); return; }
  const [, page = 'dashboard', arg] = location.hash.split('/');
  const items = navItems();
  $('#nav').innerHTML = items.map(([k, l]) => `<a href="#/${k}" ${(page === k || (page === 'incident' && k === 'incidents')) ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">${ICONS[k]}</svg>${esc(l)}</a>`).join('');
  $('#sidebar').classList.remove('open'); $('#menuBtn').setAttribute('aria-expanded', 'false');
  const views = {dashboard: viewDashboard, report: viewReport, incidents: viewIncidents, incident: () => viewIncident(arg), actions: viewActions, admin: viewAdmin, about: viewAbout, account: viewAccount};
  const guard = (page === 'report' && !REPORTERS.includes(state.user.role)) || (page === 'admin' && state.user.role !== 'admin') || (page === 'actions' && state.user.role === 'admin');
  if (!views[page] || guard) { location.hash = '#/dashboard'; return; }
  Promise.resolve(views[page]()).then(() => $('#main').focus({preventScroll: true})).catch(errorView);
}
window.addEventListener('hashchange', route);

/* ------------------------------------------------------------ dashboard */
const kpi = (label, value, sub = '', cls = '') => `<div class="kpi ${cls}"><small>${esc(label)}</small><strong>${value}</strong><span>${esc(sub)}</span></div>`;
async function viewDashboard() {
  const [d, list] = await Promise.all([api('/api/dashboard'), api('/api/incidents?limit=300')]);
  const u = state.user, att = attentionList(list);
  const legend = items => `<div class="legend">${items.map(i => `<span><i data-c="${i.color}"></i>${esc(i.label)}: <b>${i.value}</b></span>`).join('')}</div>`;
  const sevData = Object.entries(d.by_severity).map(([k, v]) => ({label: k, value: v, color: SEV_COLOR[k]}));
  const stat = Object.entries(d.by_status).filter(([, v]) => v > 0).map(([k, v]) => ({label: k, value: v}));
  const m = setMain(`
  <div class="page-head"><div><h1>Dashboard</h1><p>Live statistics from ${esc(d.scope)}. Welcome, ${esc(u.name)}.</p></div>
    ${REPORTERS.includes(u.role) ? '<a class="btn primary" href="#/report">+ Report incident</a>' : ''}</div>
  <section class="kpis" aria-label="Key figures">
    ${kpi('Total incidents', d.total, `${d.closed} closed`)}
    ${kpi('Open incidents', d.open, `${d.pending_approval} awaiting approval`, 'blue')}
    ${kpi('High / Critical open', d.high_critical_open, 'need priority attention', d.high_critical_open ? 'bad' : '')}
    ${kpi('Overdue actions', d.overdue_actions, `${d.open_actions} open actions`, d.overdue_actions ? 'warn' : '')}
    ${kpi('Overdue verification plans', d.overdue_verification_plans, `${d.open_verification_plans} open plan(s)`, d.overdue_verification_plans ? 'warn' : '')}
    ${kpi('Awaiting verification', d.awaiting_verification, 'effectiveness checks', 'blue')}
    ${kpi('Estimated impact', money(d.total_estimated_impact), 'operational planning estimate')}
    ${kpi('Avg days to close', d.avg_days_to_close ?? '—', d.avg_days_to_close === null ? 'no closed incidents yet' : 'created to closed')}
    ${kpi('Verified effective', d.verification_effective_rate === null ? '—' : pct(d.verification_effective_rate), `${d.verifications} verification(s); ${d.reopened} reopened`)}
  </section>
  <section class="charts">
    <div class="card chart"><h3>Incidents by severity</h3><div class="row">${donut(sevData)}<div>${legend(sevData)}</div></div></div>
    <div class="card chart"><h3>Reported vs closed (last 6 months)</h3>${monthly(d.monthly)}${d.monthly.some(r => r.reported || r.closed) ? '<div class="legend"><span><i data-c="#2575c4"></i>Reported</span><span><i data-c="#0f9488"></i>Closed</span></div>' : ''}</div>
    <div class="card chart"><h3>Incidents by category</h3>${d.total ? hbars(d.by_category.map(c => ({label: SHORT_CAT[c.key], title: c.label, value: c.count})), '#1a5ea6', 160) : '<div class="empty">No data yet</div>'}</div>
    <div class="card chart"><h3>Incidents by workflow status</h3>${stat.length ? hbars(stat.map(s => ({label: s.label.length > 31 ? s.label.slice(0, 30) + '…' : s.label, title: s.label, value: s.value})), '#0b7a75', 215) : '<div class="empty">No data yet</div>'}</div>
  </section>
  <section class="cols">
    <div class="card"><h3>${esc(att.title)}</h3>${att.rows.length ? `<ul class="list">${att.rows.map(i => `<li class="row between"><span><a href="#/incident/${esc(i.id)}"><b>${esc(i.id)}</b></a> · ${esc(i.title)}<br><span class="muted">${esc(i.category_label)}</span></span><span class="row">${sevChip(i.severity)}${statusChip(i.status)}</span></li>`).join('')}</ul>` : '<div class="empty">Nothing needs your attention right now.</div>'}</div>
    <div class="card"><h3>Recent activity</h3>${d.recent_activity.length ? `<ol class="timeline">${d.recent_activity.map(a => `<li><b>${esc(a.event)}</b><small>${esc(a.actor_name || 'System')} · ${fdt(a.at)} · <a href="#/incident/${esc(a.ticket_id)}">${esc(a.ticket_id)}</a></small></li>`).join('')}</ol>` : '<div class="empty">No activity yet.</div>'}</div>
  </section>`);
  $$('.legend i', m).forEach(i => { i.style.background = i.dataset.c; });
}
function attentionList(list) {
  const r = state.user.role, pick = sts => list.filter(i => sts.includes(i.status));
  if (r === 'quality_officer') return {title: 'Awaiting Quality Officer', rows: pick(['Submitted', 'Pending Quality Review', 'Under Investigation', 'Rejected - Revision Required', 'Reopened - Investigation Required', 'Awaiting Effectiveness Verification']).slice(0, 8)};
  if (r === 'safety_auditor') return {title: 'Ready for Safety Auditor investigation', rows: pick(['Submitted', 'Under Investigation', 'Correction Required', 'Reopened - Investigation Required']).slice(0, 8)};
  if (r === 'department_manager') return {title: 'Awaiting Department Manager', rows: pick(['Pending Manager Approval', 'Pending Closure Acceptance']).slice(0, 8)};
  if (r === 'admin') return {title: 'Open high and critical incidents', rows: list.filter(i => !['Closed', 'Cancelled', 'Resolved'].includes(i.status) && ['High', 'Critical'].includes(i.severity)).slice(0, 8)};
  return {title: 'Incidents needing your attention', rows: pick(['More Information Required']).slice(0, 8)};
}

/* ------------------------------------------------------------ finance inputs */
function financeFields(v = {}) {
  const f = (name, label, step) => `<label>${label}<input name="${name}" type="number" inputmode="decimal" min="0" step="${step}" value="${esc(v[name] ?? '')}" placeholder="0"></label>`;
  return `<div class="drop stack"><div><b>Financial impact estimate</b><div class="hint">Optional operational planning estimate (not an accounting value or a patient-harm valuation): units affected × rework cost per unit + downtime hours × downtime cost per hour (₹).</div></div>
    <div class="grid2">${f('quantity_affected', 'Units / items affected', 1)}${f('rework_cost_per_unit', 'Rework or reprocessing cost per unit (₹)', 0.01)}${f('downtime_hours', 'Downtime (hours)', 0.1)}${f('downtime_cost_per_hour', 'Downtime cost per hour (₹)', 0.01)}</div>
    <div class="note ok" data-finance-out aria-live="polite">Enter figures to see the estimate.</div></div>`;
}
function bindFinance(root) {
  const out = $('[data-finance-out]', root); if (!out) return;
  const names = ['quantity_affected', 'rework_cost_per_unit', 'downtime_hours', 'downtime_cost_per_hour'];
  const upd = debounce(async () => {
    const body = Object.fromEntries(names.map(n => [n, $(`[name=${n}]`, root).value]));
    try {
      const e = await api('/api/finance/estimate', {json: body});
      out.className = e.incomplete ? 'note warn' : 'note ok';
      out.innerHTML = e.provided ? `Rework: <b>${money(e.rework_cost)}</b> · Downtime: <b>${money(e.downtime_cost)}</b> · Total: <b>${money(e.total)}</b>${e.incomplete ? `<br>Incomplete: still missing ${esc(e.missing.join(', '))}.` : ''}` : 'Enter figures to see the estimate.';
    } catch (err) { out.className = 'note bad'; out.textContent = err.message; }
  });
  names.forEach(n => $(`[name=${n}]`, root).addEventListener('input', upd));
  upd();
}

/* ------------------------------------------------------------ report incident */
function viewReport() {
  const meta = state.meta, today = todayIso();
  const m = setMain(`
  <div class="page-head"><div><h1>Report an incident</h1><p>Describe the operational issue. You can preview the ML classification and rule-based severity, and enter an optional manual operational planning estimate.</p></div></div>
  <div class="cols"><form id="incForm" class="card stack" novalidate>
    <div class="note warn"><b>Privacy:</b> do not enter patient or staff names, phone numbers, emails, record numbers or dates of birth. Use bed, room or department instead. This system is for non-clinical operational incidents and gives no diagnosis or treatment advice.</div>
    <label>Title<input name="title" required minlength="5" maxlength="120" placeholder="Short summary of what happened"></label>
    <label>What happened?<textarea name="description" required minlength="20" maxlength="3000" rows="5" placeholder="Describe the operational issue, where it was found and what was affected (minimum 20 characters)."></textarea></label>
    <div class="grid3">
      <label>Department<select name="department" required><option value="">Select…</option>${meta.departments.map(d => `<option>${esc(d)}</option>`).join('')}</select></label>
      <label>Location (optional)<input name="location" maxlength="120" placeholder="e.g. Ward 3, Bed 12"></label>
      <label>Date it occurred<input name="occurred_on" type="date" max="${today}" value="${today}" required></label>
    </div>
    <div class="grid2">
      <label>Category (optional)<select name="category"><option value="">Auto-detect (ML suggestion)</option>${Object.entries(meta.categories).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      <label>Initial severity (optional)<select name="severity"><option value="">Auto (rule-based)</option>${meta.severities.map(s => `<option value="${s}">${s}</option>`).join('')}</select></label>
    </div>
    ${financeFields()}
    <label>Evidence image (optional, JPG/PNG/WEBP, max 5 MB)<input name="image" type="file" accept="image/png,image/jpeg,image/webp"></label>
    <img id="imgPrev" class="img-prev hidden" alt="Selected evidence preview">
    <div class="row"><button class="btn" type="button" id="incPreview">Preview ML &amp; severity</button><button class="btn primary" type="submit" id="incSubmit">Submit and analyse</button><span id="incMsg" class="form-msg" role="status"></span></div>
  </form>
  <div id="incResult"><div class="card"><h3>What happens next</h3><ol class="stack muted"><li>The text is classified into one of nine operational categories with a confidence score.</li><li>Severity is calculated from visible rules.</li><li>An authorised Safety Auditor or Quality Officer investigates and records root cause.</li><li>Quality Officer plans corrective and preventive actions; Department Manager approves, owners implement, and Quality Officer verifies effectiveness before closure.</li></ol></div></div></div>`);
  bindFinance(m);
  $('[name=image]', m).onchange = e => {
    const f = e.target.files[0], p = $('#imgPrev');
    if (f) { p.src = URL.createObjectURL(f); p.classList.remove('hidden'); } else p.classList.add('hidden');
  };
  $('#incPreview').onclick = async () => {
    const form = $('#incForm'), msg = $('#incMsg');
    if (!$('[name=title]', form).value.trim() || !$('[name=description]', form).value.trim()) {
      msg.className = 'form-msg err'; msg.textContent = 'Enter title and description before previewing.'; return;
    }
    msg.className = 'form-msg'; msg.textContent = 'Analysing preview…';
    try {
      const body = Object.fromEntries(new FormData(form));
      delete body.image;
      const d = await api('/api/incidents/preview', {json: body});
      msg.textContent = '';
      $('#incResult').innerHTML = previewCard(d);
    } catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  $('#incForm').onsubmit = async e => {
    e.preventDefault();
    const form = e.target, msg = $('#incMsg'), btn = $('#incSubmit');
    if (!form.checkValidity()) { form.reportValidity(); return; }
    btn.disabled = true; msg.className = 'form-msg'; msg.textContent = 'Analysing…';
    try {
      const d = await api('/api/incidents', {method: 'POST', body: new FormData(form)});
      msg.textContent = '';
      form.reset(); $('#imgPrev').classList.add('hidden'); $('[name=occurred_on]', form).value = today; bindFinance(m);
      $('#incResult').innerHTML = resultCard(d);
      toast(`Incident ${d.id} submitted.`, 'ok');
    } catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
    btn.disabled = false;
  };
}
function previewCard(d) {
  const c = d.classification, s = d.severity, e = d.financial_estimate;
  return `<div class="card stack" aria-live="polite"><div class="row between"><h3>Analysis preview</h3><span class="tag">Not yet submitted</span></div>
    ${d.scope_warning ? `<div class="note warn">${esc(d.scope_warning)}</div>` : ''}
    <div><h4>Predicted category</h4><p><b>${esc(c.label)}</b></p>${confBar(c.confidence, c.low_confidence)}
      ${c.low_confidence ? `<div class="note warn">Low confidence — ${esc(c.low_confidence_reason || '')} Select a category or let a Quality Officer confirm it.</div>` : ''}</div>
    <div><h4>Severity (rule-based)</h4><p>${sevChip(s.level)}</p><ul class="muted">${s.reasons.map(r => `<li>${esc(r.text)}${r.matched ? ` — “${esc(r.matched)}”` : ''} <b>(${esc(r.effect)})</b></li>`).join('')}</ul></div>
    ${e.provided ? `<div><h4>Operational planning estimate</h4><p>Rework ${money(e.rework_cost)} + Downtime ${money(e.downtime_cost)} = <b>${money(e.total)}</b></p></div>` : ''}</div>`;
}
function resultCard(d) {
  const c = d.classification, s = d.severity, e = d.financial_estimate;
  return `<div class="card stack" aria-live="polite"><div class="row between"><h3>Submitted: ${esc(d.id)}</h3>${statusChip(d.status)}</div>
    ${d.scope_warning ? `<div class="note warn">${esc(d.scope_warning)}</div>` : ''}
    <div><h4>Category</h4><p><b>${esc(d.category_label || c.label)}</b></p>${confBar(c.confidence, c.low_confidence)}
      ${c.low_confidence ? `<div class="note warn">Low confidence — ${esc(c.low_confidence_reason || '')} A Quality Officer will confirm the category.</div>` : ''}</div>
    <div><h4>Severity (rule-based)</h4><p>${sevChip(s.level)}</p><ul class="muted">${s.reasons.map(r => `<li>${esc(r.text)}${r.matched ? ` — “${esc(r.matched)}”` : ''} <b>(${esc(r.effect)})</b></li>`).join('')}</ul></div>
    ${e.provided ? `<div><h4>Operational planning estimate</h4><p>Rework ${money(e.rework_cost)} + Downtime ${money(e.downtime_cost)} = <b>${money(e.total)}</b></p></div>` : ''}
    <a class="btn blue" href="#/incident/${esc(d.id)}">Open incident</a></div>`;
}

/* ------------------------------------------------------------ incident list */
const filt = {q: '', status: '', severity: '', category: '', department: ''};
async function viewIncidents() {
  const meta = state.meta, u = state.user;
  const sub = u.role === 'hospital_staff' ? 'Incidents you reported, own actions in, or shared with you.' : (u.role === 'safety_auditor' ? 'Incidents within your assigned department/facility scope, assigned to you, or reported by you.' : '');
  const m = setMain(`<div class="page-head"><div><h1>Incidents</h1><p class="muted">${esc(sub)} <span id="countLine"></span></p></div>${REPORTERS.includes(u.role) ? '<a class="btn primary" href="#/report">+ Report incident</a>' : ''}</div>
  <form class="filters" id="filters" role="search">
    <label>Search<input name="q" type="search" placeholder="ID, title, text, department" value="${esc(filt.q)}"></label>
    <label>Status<select name="status"><option value="">All</option>${meta.statuses.map(s => `<option ${filt.status === s ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>
    <label>Severity<select name="severity"><option value="">All</option>${meta.severities.map(s => `<option ${filt.severity === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
    <label>Department<select name="department"><option value="">All</option>${meta.departments.map(d => `<option ${filt.department === d ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select></label>
    <label>Category<select name="category"><option value="">All</option>${Object.entries(meta.categories).map(([k, v]) => `<option value="${k}" ${filt.category === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
    <button class="btn" type="button" id="clearFilters">Clear</button></form>
  <div id="tbl"></div>`);
  const load = async () => {
    Object.assign(filt, Object.fromEntries(new FormData($('#filters'))));
    const qs = new URLSearchParams(Object.entries(filt).filter(([, v]) => v)).toString();
    try {
      const rows = await api('/api/incidents' + (qs ? '?' + qs : ''));
      $('#countLine').textContent = `${rows.length} incident${rows.length === 1 ? '' : 's'} shown`;
      $('#tbl').innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>ID</th><th>Incident</th><th>Category</th><th>Severity</th><th>Status</th><th>Reported</th><th>Est. impact</th></tr></thead><tbody>${rows.map(i => `<tr class="click" data-href="#/incident/${esc(i.id)}"><td><a href="#/incident/${esc(i.id)}"><b>${esc(i.id)}</b></a></td><td>${esc(i.title)}<span class="sub">${esc([i.department, i.location].filter(Boolean).join(' · '))}</span></td><td>${esc(i.category_label)}${i.low_confidence && !i.category_confirmed ? ' <span class="tag warn">low confidence</span>' : ''}${i.legacy ? ' <span class="tag">legacy</span>' : ''}</td><td>${sevChip(i.severity)}</td><td>${statusChip(i.status)}${i.reopen_count ? ` <span class="tag bad">reopened ×${i.reopen_count}</span>` : ''}</td><td>${fdate(i.created_at)}</td><td>${i.estimated_total === null ? '—' : money(i.estimated_total)}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">No incidents match your filters.</div>';
    } catch (err) { $('#tbl').innerHTML = `<div class="note bad">${esc(err.message)}</div>`; }
  };
  $('#filters').addEventListener('input', debounce(load, 300)); $('#filters').addEventListener('change', load);
  $('#filters').addEventListener('submit', e => e.preventDefault());
  $('#clearFilters').onclick = () => { Object.assign(filt, {q: '', status: '', severity: '', category: '', department: ''}); $('#filters').reset(); $$('#filters input,#filters select').forEach(x => x.value = ''); load(); };
  $('#tbl').addEventListener('click', e => { const tr = e.target.closest('tr[data-href]'); if (tr && !e.target.closest('a')) location.hash = tr.dataset.href; });
  await load();
}

/* ------------------------------------------------------------ incident detail */
const STAGES = ['Reported', 'Investigation', 'Approval', 'Implementation', 'Verification', 'Closed'];
const STAGE_OF = {
  'Submitted': 0, 'More Information Required': 0,
  'Under Investigation': 1, 'Pending Quality Review': 1, 'Correction Required': 1, 'Rejected - Revision Required': 1, 'Reopened - Investigation Required': 1,
  'Pending Manager Approval': 2,
  'Approved - Actions In Progress': 3,
  'Awaiting Effectiveness Verification': 4, 'Pending Closure Acceptance': 4,
  'Resolved': 5, 'Closed': 5, 'Cancelled': 5,
};
let current = null;

async function viewIncident(id) {
  if (!id) { location.hash = '#/incidents'; return; }
  const d = await api('/api/incidents/' + encodeURIComponent(id));
  current = d;
  if (['quality_officer', 'department_manager', 'admin', 'safety_auditor'].includes(state.user.role)) {
    const needUsers = d.available_actions.some(a => ['add_action', 'assign_investigator', 'share_incident'].includes(a));
    if (needUsers && !state.assignable) state.assignable = await api('/api/users/assignable');
  }
  renderIncident(d);
}
function renderIncident(d) {
  const A = d.available_actions, stage = STAGE_OF[d.status] ?? 0;
  const back = ['Correction Required', 'Rejected - Revision Required', 'Reopened - Investigation Required', 'Cancelled'].includes(d.status);
  const stepper = `<ol class="stepper" aria-label="Lifecycle progress">${STAGES.map((s, i) => `<li data-n="${i + 1}" class="${i < stage ? 'done' : i === stage ? (back ? 'active back' : 'active') : ''}" ${i === stage ? 'aria-current="step"' : ''}>${s}</li>`).join('')}</ol>`;
  const cls = d.classification || {}, confirmedDiff = d.category_confirmed && d.predicted_category && d.predicted_category !== d.category;
  const topActions = [
    A.includes('edit_incident') ? '<button class="btn" data-act="editIncident">Edit incident</button>' : '',
    A.includes('assign_investigator') ? '<button class="btn" data-act="assignInv">Assign investigator</button>' : '',
    A.includes('share_incident') ? '<button class="btn" data-act="shareIncident">Share incident</button>' : '',
    A.includes('start_investigation') ? '<button class="btn primary" data-act="start">Start investigation</button>' : '',
    A.includes('request_info') ? '<button class="btn" data-act="requestInfo">Request more information</button>' : '',
    A.includes('provide_info') ? '<button class="btn primary" data-act="provideInfo">Provide requested information</button>' : '',
    A.includes('submit_for_quality_review') ? '<button class="btn blue" data-act="submitQualityReview">Submit for Quality Review</button>' : '',
    A.includes('review_investigation') ? '<button class="btn primary" data-act="acceptInv">Accept investigation</button><button class="btn danger" data-act="returnInv">Request corrections</button>' : '',
    A.includes('submit_for_approval') ? '<button class="btn blue" data-act="submitApproval">Submit for manager approval</button>' : '',
    A.includes('manager_decision') ? '<button class="btn primary" data-act="approve">Approve plan</button><button class="btn danger" data-act="reject">Reject plan</button>' : '',
    A.includes('record_verification') ? '<button class="btn primary" data-act="verify">Record effectiveness verification</button>' : '',
    A.includes('closure_decision') ? '<button class="btn primary" data-act="accept">Accept and close</button><button class="btn danger" data-act="returnClosure">Return for more verification</button>' : '',
    A.includes('resolve_incident') ? '<button class="btn" data-act="resolveIncident">Mark resolved</button>' : '',
    A.includes('reopen_incident') ? '<button class="btn warn" data-act="reopenIncident">Reopen incident</button>' : '',
    A.includes('cancel_incident') ? '<button class="btn danger" data-act="cancelIncident">Cancel incident</button>' : '',
  ].join('');
  const info = d.status === 'More Information Required' && d.info_request ? `<div class="note warn"><b>Information requested:</b> ${esc(d.info_request)}</div>` : '';
  const corr = d.status === 'Correction Required' && d.correction_note ? `<div class="note bad"><b>Quality Officer requested corrections:</b> ${esc(d.correction_note)}</div>` : '';
  const pendingQr = d.status === 'Pending Quality Review' ? `<div class="note"><b>Investigation submitted:</b> awaiting Quality Officer review (${esc(d.investigator || 'investigator')}).</div>` : '';
  const rej = d.status === 'Rejected - Revision Required' && d.manager_note ? `<div class="note bad"><b>Manager rejected the plan:</b> ${esc(d.manager_note)}</div>` : '';
  const cancelled = d.status === 'Cancelled' ? `<div class="note bad"><b>Incident cancelled</b> by ${esc(d.cancelled_by || 'authorised user')} on ${fdt(d.cancelled_at)}: ${esc(d.cancel_reason)}</div>` : '';
  const resolved = d.status === 'Resolved' ? `<div class="note ok"><b>Marked resolved</b> by ${esc(d.resolved_by || 'authorised user')} on ${fdt(d.resolved_at)}: ${esc(d.resolution_note)}</div>` : '';
  const reopen = d.reopen_count ? `<div class="note bad"><b>Reopened ×${d.reopen_count}:</b> earlier cycle records remain preserved; complete updated investigation and actions.</div>` : '';
  const m = setMain(`
  <div class="page-head"><div><a href="#/incidents" class="muted">← All incidents</a><h1>${esc(d.title)}</h1>
    <p><b>${esc(d.id)}</b> · ${esc(d.department)}${d.location ? ' · ' + esc(d.location) : ''} · occurred ${fdate(d.occurred_on)} · reported by ${esc(d.reporter)} on ${fdate(d.created_at)}${d.investigator ? ' · investigator: ' + esc(d.investigator) : ''}</p></div>
    <div class="row">${sevChip(d.severity)}${statusChip(d.status)}</div></div>
  ${stepper}${info}${corr}${pendingQr}${rej}${cancelled}${resolved}${reopen}
  ${topActions ? `<div class="card actions-bar" role="group" aria-label="Available actions">${topActions}</div><br>` : ''}
  <div class="cols"><div class="stackcol">
    <section class="card"><h3>Incident description</h3><p class="prose">${esc(d.description)}</p>
      ${d.image_url ? `<h4>Primary evidence image</h4><img class="img-prev" src="${esc(d.image_url)}" alt="Evidence image attached to ${esc(d.id)}">` : ''}</section>
    ${renderAnalysis(d, cls, confirmedDiff)}
    ${A.includes('review_investigation') ? renderQualityReviewPanel(d) : ''}
    ${A.includes('manager_decision') ? renderManagerReviewPanel(d) : ''}
    ${d.similar_cases ? renderSimilar(d) : ''}
    ${d.recommendations ? renderRecs(d, A.includes('add_action'), A.includes('create_verification_plan')) : ''}
    ${A.includes('edit_investigation') ? renderInvForm(d) : renderInvRead(d)}
    ${renderEvidence(d, A.includes('upload_evidence'))}
    ${A.includes('add_action') ? renderAddAction(d) : ''}
    ${renderActions(d)}
    ${A.includes('create_verification_plan') ? renderVerificationPlanForm(d) : ''}
    ${renderVerificationPlans(d)}
  </div><div class="stackcol">
    ${renderEstimate(d)}
    ${renderShares(d)}
    ${renderVerifications(d)}
    <section class="card"><h3>Activity history</h3><ol class="timeline">${d.activity.map(a => `<li><b>${esc(a.event)}</b>${a.detail ? `<div class="prose muted">${esc(a.detail)}</div>` : ''}<small>${esc(a.actor_name || 'System')} · ${fdt(a.at)}</small></li>`).join('')}</ol></section>
  </div></div>`);
  bindIncident(m, d);
}
function renderQualityReviewPanel(d) {
  return `<section class="card stack"><h3>Quality Officer investigation review</h3>
    <p class="muted">Review the investigator's root cause, findings, immediate corrective action, contributing factors, evidence and conclusion below, then accept to proceed to CAPA planning or return for corrections.</p>
    <div class="row"><button class="btn primary" data-act="acceptInv">Accept investigation</button><button class="btn danger" data-act="returnInv">Request corrections</button></div></section>`;
}
function renderManagerReviewPanel(d) {
  const e = d.estimate;
  return `<section class="card stack"><h3>Department Manager CAPA &amp; financial review</h3>
    <dl class="kv"><dt>Root cause</dt><dd class="prose">${esc(d.root_cause || '—')}</dd>
    <dt>Conclusion</dt><dd class="prose">${esc(d.investigation_conclusion || d.findings || '—')}</dd>
    <dt>Proposed actions</dt><dd>${d.actions.filter(a => a.current_cycle).length} action(s) in current cycle</dd>
    <dt>Planning estimate</dt><dd>${e.provided ? money(e.total) + ' (manual operational planning estimate)' : 'No financial figures entered'}</dd></dl>
    <div class="row"><button class="btn primary" data-act="approve">Approve CAPA plan</button><button class="btn danger" data-act="reject">Reject CAPA plan (reason required)</button></div></section>`;
}
function renderAnalysis(d, cls, diff) {
  const sr = d.severity_reasons && d.severity_reasons.reasons ? d.severity_reasons : null;
  return `<section class="card stack"><h3>Classification and severity</h3>
   <div class="grid2"><div><h4>Category</h4><p><b>${esc(d.category_label)}</b> ${d.category_confirmed ? '<span class="tag teal">confirmed by Quality Officer</span>' : '<span class="tag">model prediction</span>'}</p>
     ${diff ? `<p class="muted">Model originally predicted: ${esc(state.meta.categories[d.predicted_category] || d.predicted_category)}</p>` : ''}
     ${d.legacy ? `<p class="muted">Legacy manufacturing record (original defect label: ${esc(d.legacy_defect)}).</p>` : ''}</div>
   <div><h4>Model confidence</h4>${typeof d.confidence === 'number' ? confBar(d.confidence, d.low_confidence && !d.category_confirmed) : '—'}</div></div>
   ${d.low_confidence && !d.category_confirmed ? `<div class="note warn"><b>Low confidence.</b> ${esc(cls.low_confidence_reason || 'The model is unsure.')} The category must be confirmed by a Quality Officer before the plan can be submitted.</div>` : ''}
   ${cls.alternatives ? `<div><h4>Other candidates</h4><div class="row">${cls.alternatives.map(a => `<span class="tag">${esc(SHORT_CAT[a.category] || a.label)} ${pct(a.probability)}</span>`).join('')}</div></div>` : ''}
   <div><h4>Severity</h4><p>${sevChip(d.severity)} ${d.severity_overridden ? '<span class="tag warn">overridden</span>' : '<span class="tag">rule-based</span>'}</p>
   ${sr ? `<details><summary class="muted">How the rule-based severity was calculated (${esc(sr.rules_version)})</summary><div class="table-wrap"><table><thead><tr><th>Rule</th><th>Effect</th><th>Reason</th><th>Matched text</th></tr></thead><tbody>${sr.reasons.map(r => `<tr><td>${esc(r.rule)}</td><td>${esc(r.effect)}</td><td>${esc(r.text)}</td><td>${esc(r.matched || '')}</td></tr>`).join('')}</tbody></table></div><p class="hint">Rule result: ${esc(sr.level)}. ${esc(sr.note)}</p></details>` : '<p class="muted">Calculated at submission.</p>'}</div></section>`;
}
function renderSimilar(d) {
  return `<section class="card"><h3>Similar historical incidents</h3>${d.similar_cases.length ? `<ul class="list">${d.similar_cases.map(s => `<li><div class="row between"><b>${esc(s.title || s.id)}</b><span class="row"><span class="tag ${s.source === 'Facility record' ? 'teal' : ''}">${esc(s.source)}</span><span class="tag">${pct(s.similarity)} similar</span></span></div>
    <div class="muted">${esc(s.category_label)}${s.severity ? ' · ' + esc(s.severity) : ''}${s.source === 'Facility record' ? ' · <a href="#/incident/' + esc(s.id) + '">' + esc(s.id) + '</a>' : ''}</div>
    ${s.root_cause ? `<p><b>Root cause then:</b> ${esc(s.root_cause)}</p>` : ''}${s.corrective ? `<p><b>Corrective:</b> ${esc(s.corrective)}</p>` : ''}${s.preventive ? `<p><b>Preventive:</b> ${esc(s.preventive)}</p>` : ''}</li>`).join('')}</ul>
    <p class="hint">Lexical (TF-IDF) similarity over synthetic reference cases and this facility's investigated incidents. Not semantic or vector search.</p>` : '<div class="empty">No sufficiently similar record found. Investigate from first principles and document findings.</div>'}</section>`;
}
function renderRecs(d, canAdd, canAddPlan) {
  const r = d.recommendations;
  const block = (title, arr, kind, label) => arr.length ? `<h4>${title}</h4><ul class="list rec">${arr.map(t => `<li><span>${esc(t)}</span>${kind === 'verification' ? (canAddPlan ? `<button class="btn sm" data-act="useRec" data-kind="verification" data-text="${esc(t)}">Use as criterion</button>` : '') : (canAdd && kind ? `<button class="btn sm" data-act="useRec" data-kind="${kind}" data-text="${esc(t)}">Use as action</button>` : '')}</li>`).join('')}</ul>` : '';
  return `<section class="card stack"><h3>AI-assisted recommendations</h3>${r.notes.map((n, i) => `<div class="note ${i === 0 && /low/i.test(n) ? 'warn' : ''}">${esc(n)}</div>`).join('')}
   ${block('Immediate containment', r.containment)}${block('Suggested corrective actions', r.corrective, 'corrective')}${block('Suggested preventive actions', r.preventive, 'preventive')}${block('Effectiveness verification ideas', r.verification, 'verification')}</section>`;
}
function renderInvRead(d) {
  if (!d.investigator && !d.root_cause && !d.findings && !d.containment && !d.contributing_factors && !d.investigation_conclusion) return '';
  return `<section class="card"><h3>Investigation ${d.investigation_accepted ? '<span class="tag teal">Accepted by Quality Officer</span>' : ''}</h3><dl class="kv">
    <dt>Investigator</dt><dd>${esc(d.investigator || '—')}</dd>
    <dt>Root cause</dt><dd class="prose">${esc(d.root_cause || '—')}</dd>
    <dt>Investigation notes</dt><dd class="prose">${esc(d.findings || '—')}</dd>
    <dt>Immediate corrective action</dt><dd class="prose">${esc(d.containment || '—')}</dd>
    <dt>Contributing factors</dt><dd class="prose">${esc(d.contributing_factors || '—')}</dd>
    <dt>Investigation conclusion</dt><dd class="prose">${esc(d.investigation_conclusion || '—')}</dd>
  </dl></section>`;
}
function renderInvForm(d) {
  const est = d.estimate.inputs, sevAuto = d.severity_reasons && d.severity_reasons.level;
  const canSubmitQR = d.available_actions.includes('submit_for_quality_review');
  return `<form id="invForm" class="card stack"><h3>Investigation (${esc(state.user.role_label)})</h3>
   <div class="grid2"><label>${state.user.role === 'quality_officer' ? 'Confirm incident category' : 'Incident category'}<select name="category">${Object.entries(state.meta.categories).map(([k, v]) => `<option value="${k}" ${k === d.category ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
   <label>Severity<select name="severity" id="sevSel">${state.meta.severities.map(s => `<option ${s === d.severity ? 'selected' : ''}>${s}</option>`).join('')}</select></label></div>
   <label id="sevJust" class="hidden">Justification for changing severity from the rule result (${esc(sevAuto || '')})<textarea name="severity_justification" maxlength="500" rows="2"></textarea></label>
   <label>Root cause<textarea name="root_cause" rows="3" maxlength="2000" placeholder="Why did this happen? (required before submission, min 10 characters)">${esc(d.root_cause)}</textarea></label>
   <label>Investigation notes / findings<textarea name="findings" rows="3" maxlength="3000" placeholder="Observations, interviews, log checks">${esc(d.findings)}</textarea></label>
   <label>Immediate corrective action / containment<textarea name="containment" rows="2" maxlength="2000" placeholder="Immediate steps taken to make the area/process safe">${esc(d.containment)}</textarea></label>
   <label>Contributing factors<textarea name="contributing_factors" rows="2" maxlength="2000" placeholder="Process, equipment, environment or training factors">${esc(d.contributing_factors)}</textarea></label>
   <label>Investigation conclusion<textarea name="investigation_conclusion" rows="2" maxlength="2000" placeholder="Summary conclusion for Quality Review">${esc(d.investigation_conclusion)}</textarea></label>
   ${financeFields({quantity_affected: est.quantity_affected || '', rework_cost_per_unit: est.rework_cost_per_unit || '', downtime_hours: est.downtime_hours || '', downtime_cost_per_hour: est.downtime_cost_per_hour || ''})}
   <div class="row"><button class="btn primary" type="submit">Save investigation</button>${canSubmitQR ? '<button class="btn blue" type="button" data-act="submitQualityReview">Submit for Quality Review</button>' : ''}<span id="invMsg" class="form-msg" role="status"></span></div></form>`;
}
function renderEvidence(d, canUpload) {
  const evs = d.evidence || [];
  if (!evs.length && !canUpload) return '';
  const stageOpt = d.status === 'Awaiting Effectiveness Verification' ? 'verification' : 'investigation';
  return `<section class="card stack"><h3>Supporting evidence</h3>
    ${evs.length ? `<div class="ev-grid">${evs.map(e => `<div class="ev-card"><img src="${esc(e.url)}" alt="${esc(e.caption || e.original_name || 'Evidence')}"><span class="tag">${esc(e.stage)}</span>${e.caption ? `<div>${esc(e.caption)}</div>` : ''}<small class="muted">${esc(e.uploaded_by_name || '')} · ${fdt(e.created_at)}</small></div>`).join('')}</div>` : '<div class="empty">No additional supporting evidence uploaded yet.</div>'}
    ${canUpload ? `<form id="evForm" class="drop stack"><input type="hidden" name="stage" value="${stageOpt}"><b>Upload supporting evidence (JPG/PNG/WEBP, max 5 MB)</b><div class="grid2"><label>Image file<input name="image" type="file" accept="image/png,image/jpeg,image/webp" required></label><label>Caption / note (optional)<input name="caption" maxlength="300" placeholder="What does this show?"></label></div><div class="row"><button class="btn sm primary" type="submit">Upload evidence</button><span id="evMsg" class="form-msg" role="status"></span></div></form>` : ''}</section>`;
}
function renderShares(d) {
  if (!d.shares || !d.shares.length) return '';
  return `<section class="card"><h3>Shared visibility</h3><ul class="list">${d.shares.map(s => `<li><b>${esc([s.user_name, s.department ? 'Dept: ' + s.department : ''].filter(Boolean).join(' · '))}</b>${s.note ? `<div class="muted">${esc(s.note)}</div>` : ''}<small class="muted">Shared by ${esc(s.shared_by_name)} · ${fdt(s.created_at)}</small></li>`).join('')}</ul></section>`;
}
function renderAddAction(d) {
  const users = state.assignable || [];
  return `<form id="actForm" class="card stack"><h3>Assign corrective or preventive action</h3>
   <div class="grid2"><label>Type<select name="kind"><option value="corrective">Corrective (fix this incident)</option><option value="preventive">Preventive (stop recurrence)</option></select></label>
   <label>Owner<select name="owner_id" required><option value="">Select owner…</option>${users.map(u => `<option value="${esc(u.id)}">${esc(u.name)} (${esc(u.role_label)})</option>`).join('')}</select></label></div>
   <label>Action<textarea name="description" required minlength="5" maxlength="500" rows="2" placeholder="What exactly must be done?"></textarea></label>
   <label>Due date<input type="date" name="due_date" required min="${todayIso()}"></label>
   <div class="row"><button class="btn primary" type="submit">Assign action</button><span id="actMsg" class="form-msg" role="status"></span></div></form>`;
}
function renderActions(d) {
  const A = d.available_actions, editable = A.includes('add_action');
  if (!d.actions.length) return `<section class="card"><h3>Corrective and preventive actions</h3><div class="empty">No actions assigned yet.</div></section>`;
  return `<section class="card"><h3>Corrective and preventive actions</h3><div class="table-wrap"><table><thead><tr><th>Type</th><th>Action</th><th>Owner</th><th>Due</th><th>Status</th><th></th></tr></thead><tbody>${d.actions.map(a => `<tr>
   <td><span class="tag ${a.kind === 'corrective' ? 'teal' : ''}">${esc(a.kind)}</span>${a.current_cycle ? '' : `<span class="sub">round ${a.cycle + 1}</span>`}</td>
   <td>${esc(a.description)}${a.progress_note ? `<span class="sub">Progress: ${esc(a.progress_note)}</span>` : ''}${a.completion_note ? `<span class="sub">Done: ${esc(a.completion_note)}</span>` : ''}${a.evidence && a.evidence.length ? `<div class="row">${a.evidence.map(e => `<a href="${esc(e.url)}" target="_blank" class="tag teal">Evidence</a>`).join('')}</div>` : ''}</td><td>${esc(a.owner_name)}</td>
   <td>${fdate(a.due_date)}${a.overdue ? ' <span class="tag bad">overdue</span>' : ''}</td>
   <td><span class="chip ${a.status === 'Completed' ? 'st-done' : a.status === 'In Progress' ? 'st-work' : 'st-new'}">${esc(a.status)}</span></td>
   <td class="row">${a.can_update && a.status === 'Assigned' ? `<button class="btn sm" data-act="actStart" data-id="${esc(a.id)}">Start</button>` : ''}${a.can_update && a.status === 'In Progress' ? `<button class="btn sm" data-act="actProg" data-id="${esc(a.id)}">Update progress</button>` : ''}${a.can_update ? `<button class="btn sm" data-act="actEv" data-id="${esc(a.id)}">Upload evidence</button><button class="btn sm primary" data-act="actDone" data-id="${esc(a.id)}">Complete</button>` : ''}${editable && a.current_cycle && a.status === 'Assigned' ? `<button class="btn sm danger" data-act="actDel" data-id="${esc(a.id)}">Remove</button>` : ''}</td></tr>`).join('')}</tbody></table></div></section>`;
}
function renderEstimate(d) {
  const e = d.estimate, i = e.inputs;
  if (e.legacy_total_only) return `<section class="card"><h3>Operational planning estimate</h3><div class="cost"><span class="tot">Recorded total (historical record)</span><span class="num tot">${money(e.total)}</span></div><p class="hint">Carried over from the earlier system without a rework/downtime breakdown. Can be updated via Edit or Investigation. ${esc(e.disclaimer)}</p></section>`;
  return `<section class="card"><h3>Operational planning estimate</h3>${e.provided ? `<div class="cost"><span>Rework: ${i.quantity_affected.toLocaleString('en-IN')} units × ${money(i.rework_cost_per_unit)}</span><span class="num">${money(e.rework_cost)}</span>
   <span>Downtime: ${i.downtime_hours.toLocaleString('en-IN')} h × ${money(i.downtime_cost_per_hour)}</span><span class="num">${money(e.downtime_cost)}</span>
   <span class="tot">Estimated total</span><span class="num tot">${money(e.total)}</span></div>${e.incomplete ? `<div class="note warn">Incomplete figures: missing ${esc(e.missing.join(', '))}. The total may understate the impact.</div>` : ''}<p class="hint">${esc(e.disclaimer)}</p>` : '<div class="empty">No figures entered. Manual planning figures can be added when reporting, editing, or investigating.</div>'}</section>`;
}
function renderVerificationPlanForm(d) {
  return `<form id="planForm" class="card stack"><h3>Create verification plan</h3>
   <p class="hint">Define what will be checked before the outcome is recorded. Use the suggestions above or write your own, one per line.</p>
   <label>Verification criteria (one per line)<textarea name="criteria" required minlength="5" rows="4" placeholder="e.g. No recurrence in 30 days of loads&#10;Staff retrained and signed off"></textarea></label>
   <label>Verification due date<input type="date" name="due_date" required min="${todayIso()}"></label>
   <div class="row"><button class="btn primary" type="submit">Create plan</button><span id="planMsg" class="form-msg" role="status"></span></div></form>`;
}
function renderVerificationPlans(d) {
  if (!d.verification_plans || !d.verification_plans.length) return '';
  return `<section class="card stack"><h3>Verification plans</h3><ul class="list">${d.verification_plans.map(p => `<li><div class="row between"><b>Round ${p.cycle + 1}${p.auto_created ? ' (no plan — outcome recorded directly)' : ''}</b><span class="tag ${p.display_status === 'Overdue' ? 'bad' : p.display_status === 'Completed' ? 'teal' : ''}">${esc(p.display_status)}</span></div>
   ${p.criteria.length ? `<ul class="list">${p.criteria.map(c => `<li>${esc(c)}</li>`).join('')}</ul>` : '<p class="muted">No criteria recorded.</p>'}
   ${p.due_date ? `<p class="muted">Due ${fdate(p.due_date)}</p>` : ''}<small class="muted">${esc(p.created_by_name || '')} · ${fdt(p.created_at)}</small></li>`).join('')}</ul></section>`;
}
function renderVerifications(d) {
  if (!d.verifications.length) return '';
  return `<section class="card"><h3>Effectiveness verification</h3><ul class="list">${d.verifications.map(v => `<li><div class="row between"><b>Round ${v.cycle + 1}: ${esc(v.outcome)}</b><span class="tag ${v.outcome === 'Effective' ? 'teal' : 'bad'}">${esc(v.decision || 'Awaiting manager decision')}</span></div>
   <p class="prose">${esc(v.note)}</p>${v.evidence ? `<p class="muted">Evidence: ${esc(v.evidence)}</p>` : ''}<small class="muted">${esc(v.verifier_name)} · ${fdt(v.created_at)}${v.decision_note ? ' · Manager: ' + esc(v.decision_note) : ''}</small></li>`).join('')}</ul></section>`;
}

/* ---- incident event wiring */
async function doPost(path, body, okMsg) {
  const d = await api(`/api/incidents/${encodeURIComponent(current.id)}/${path}`, {json: body || {}});
  toast(okMsg, 'ok'); await viewIncident(current.id); return d;
}
function bindIncident(m, d) {
  if ($('#invForm')) {
    bindFinance($('#invForm'));
    const sel = $('#sevSel'), just = $('#sevJust'), auto = d.severity_reasons && d.severity_reasons.level;
    const syncSev = () => { const need = auto && sel.value !== auto; just.classList.toggle('hidden', !need); $('textarea', just).required = !!need; };
    sel.onchange = syncSev; syncSev();
    $('#invForm').onsubmit = async e => {
      e.preventDefault(); const msg = $('#invMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
      const body = Object.fromEntries(new FormData(e.target));
      if (!body.severity_justification) delete body.severity_justification;
      try { await api(`/api/incidents/${d.id}/investigation`, {method: 'PUT', json: body}); toast('Investigation saved.', 'ok'); await viewIncident(d.id); }
      catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
    };
  }
  if ($('#evForm')) $('#evForm').onsubmit = async e => {
    e.preventDefault(); const msg = $('#evMsg'); msg.className = 'form-msg'; msg.textContent = 'Uploading…';
    try { await api(`/api/incidents/${d.id}/evidence`, {method: 'POST', body: new FormData(e.target)}); toast('Supporting evidence uploaded.', 'ok'); await viewIncident(d.id); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  if ($('#actForm')) $('#actForm').onsubmit = async e => {
    e.preventDefault(); const msg = $('#actMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
    try { await doPost('actions', Object.fromEntries(new FormData(e.target)), 'Action assigned.'); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  if ($('#planForm')) $('#planForm').onsubmit = async e => {
    e.preventDefault(); const msg = $('#planMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
    const fd = Object.fromEntries(new FormData(e.target));
    const criteria = String(fd.criteria || '').split('\n').map(x => x.trim()).filter(Boolean);
    try { await doPost('verification-plan', {criteria, due_date: fd.due_date}, 'Verification plan created.'); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  m.onclick = ev => {
    const t = ev.target.closest('[data-act]'); if (!t) return;
    const h = handlers[t.dataset.act]; if (h) h(t, d);
  };
}
const handlers = {
  editIncident: (_, d) => {
    const ei = d.estimate.inputs;
    dialog({
      title: `Edit incident ${d.id}`,
      intro: 'All changes are recorded in the incident activity history.',
      fields: [
        {name: 'title', label: 'Title', value: d.title, required: true, minlength: 5, max: 120},
        {name: 'description', label: 'Description', type: 'textarea', value: d.description, required: true, minlength: 20, max: 3000},
        {name: 'department', label: 'Department', type: 'select', value: d.department, options: state.meta.departments.map(x => [x, x])},
        {name: 'location', label: 'Location', value: d.location || '', max: 120},
        {name: 'occurred_on', label: 'Date occurred', type: 'date', value: d.occurred_on, max: todayIso(), required: true},
        {name: 'category', label: 'Category', type: 'select', value: d.category, options: Object.entries(state.meta.categories)},
        {name: 'quantity_affected', label: 'Units / items affected', type: 'number', value: ei.quantity_affected || '', min: '0', step: '1'},
        {name: 'rework_cost_per_unit', label: 'Rework cost per unit (₹)', type: 'number', value: ei.rework_cost_per_unit || '', min: '0', step: '0.01'},
        {name: 'downtime_hours', label: 'Downtime (hours)', type: 'number', value: ei.downtime_hours || '', min: '0', step: '0.1'},
        {name: 'downtime_cost_per_hour', label: 'Downtime cost per hour (₹)', type: 'number', value: ei.downtime_cost_per_hour || '', min: '0', step: '0.01'},
        {name: 'image', label: 'Replace/update primary evidence image (optional)', type: 'file'},
      ],
      ok: 'Save changes',
      run: async (_, form) => {
        const fd = new FormData(form);
        const f = $('[name=image]', form);
        if (!f || !f.files || !f.files.length) fd.delete('image');
        await api(`/api/incidents/${encodeURIComponent(d.id)}`, {method: 'PUT', body: fd});
        toast('Incident updated.', 'ok');
        await viewIncident(d.id);
      },
    });
  },
  assignInv: (_, d) => {
    const invs = (state.assignable || []).filter(u => ['safety_auditor', 'quality_officer'].includes(u.role));
    if (!invs.length) { toast('No active Safety Auditors or Quality Officers available.', 'err'); return; }
    dialog({
      title: 'Assign investigator',
      intro: 'Choose the Safety Auditor or Quality Officer responsible for investigating this incident.',
      fields: [{name: 'investigator_id', label: 'Investigator', type: 'select', value: d.investigator_id || '', options: invs.map(u => [u.id, `${u.name} (${u.role_label}${u.department ? ' · ' + u.department : ''})`])}],
      ok: 'Assign investigator',
      run: v => doPost('assign-investigator', v, 'Investigator assigned.'),
    });
  },
  shareIncident: () => {
    const users = state.assignable || [];
    dialog({
      title: 'Share incident visibility',
      intro: 'Share this incident with a specific user and/or an entire department.',
      fields: [
        {name: 'user_id', label: 'Specific user (optional)', type: 'select', options: [['', 'None'], ...users.map(u => [u.id, `${u.name} (${u.role_label})`])]},
        {name: 'department', label: 'Department (optional)', type: 'select', options: [['', 'None'], ...state.meta.departments.map(x => [x, x])]},
        {name: 'note', label: 'Reason / note (optional)', type: 'textarea', max: 500},
      ],
      ok: 'Share incident',
      run: v => doPost('share', v, 'Incident shared.'),
    });
  },
  start: () => doPost('start-investigation', {}, 'Investigation started.').catch(e => toast(e.message, 'err')),
  submitQualityReview: () => {
    if (!confirm('Submit your investigation findings to the Quality Officer for review?')) return;
    doPost('submit-for-quality-review', {}, 'Investigation submitted for Quality Review.').catch(e => toast(e.message, 'err'));
  },
  acceptInv: () => dialog({title: 'Accept investigation findings', intro: 'Confirm the investigation is complete and proceed to CAPA planning.', fields: [{name: 'note', label: 'Review note (optional)', type: 'textarea'}], ok: 'Accept investigation', run: v => doPost('review-investigation', {decision: 'accept', note: v.note}, 'Investigation accepted.')}),
  returnInv: () => dialog({title: 'Request investigation corrections', intro: 'Return this investigation to the Safety Auditor with specific feedback.', fields: [{name: 'note', label: 'Required corrections (min 10 chars)', type: 'textarea', required: true, minlength: 10}], ok: 'Return for correction', danger: true, run: v => doPost('review-investigation', {decision: 'return', note: v.note}, 'Returned for correction.')}),
  submitApproval: () => doPost('submit-for-approval', {}, 'Submitted for manager approval.').catch(e => toast(e.message, 'err')),
  requestInfo: () => dialog({title: 'Request more information', intro: 'The reporter will be asked to respond.', fields: [{name: 'note', label: 'What do you need to know?', type: 'textarea', required: true, minlength: 5}], ok: 'Send request', run: v => doPost('request-info', v, 'Information requested.')}),
  provideInfo: () => dialog({title: 'Provide information', intro: 'Do not include patient or staff identifiers.', fields: [{name: 'note', label: 'Additional information', type: 'textarea', required: true, minlength: 5}], ok: 'Submit', run: v => doPost('provide-info', v, 'Information provided.')}),
  approve: () => dialog({title: 'Approve corrective and preventive plan', intro: 'Review the root cause, actions and operational financial estimate before approving.', fields: [{name: 'note', label: 'Note (optional)', type: 'textarea'}], ok: 'Approve plan', run: v => doPost('manager-decision', {decision: 'approve', note: v.note}, 'Plan approved.')}),
  reject: () => dialog({title: 'Reject plan', intro: 'The Quality Officer will revise and resubmit.', fields: [{name: 'note', label: 'Reason for rejection (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Reject plan', danger: true, run: v => doPost('manager-decision', {decision: 'reject', note: v.note}, 'Plan rejected.')}),
  verify: (_, d) => {
    const plan = (d.verification_plans || []).find(p => p.status === 'Open');
    const criteria = (plan && !plan.auto_created) ? plan.criteria : [];
    const critFields = criteria.map((c, i) => ({name: `c${i}`, label: `Criterion ${i + 1}: ${c}`, type: 'select',
      options: [['met', 'Met'], ['unmet', 'Not met']]}));
    dialog({
      title: 'Record effectiveness verification',
      intro: criteria.length
        ? 'Assess every criterion from the verification plan before recording the outcome. An ineffective result reopens the incident.'
        : 'Confirm whether the actions stopped the problem from recurring. An ineffective result reopens the incident.',
      fields: [
        ...critFields,
        {name: 'outcome', label: 'Outcome', type: 'select', options: [['Effective', 'Effective — problem has not recurred'], ['Ineffective', 'Ineffective — reopen the incident']]},
        {name: 'note', label: 'Verification findings (what was checked, over what period)', type: 'textarea', required: true, minlength: 10},
        {name: 'evidence', label: 'Evidence reference (optional)', type: 'text'}],
      ok: 'Record verification',
      run: v => {
        const body = {outcome: v.outcome, note: v.note, evidence: v.evidence};
        if (criteria.length) {
          const criteria_results = {};
          criteria.forEach((c, i) => { criteria_results[String(i)] = v[`c${i}`] === 'met'; });
          body.criteria_results = criteria_results;
        }
        return doPost('verification', body, v.outcome === 'Effective' ? 'Verification recorded; awaiting manager acceptance.' : 'Incident reopened.');
      },
    });
  },
  accept: () => dialog({title: 'Accept verification and close incident', fields: [{name: 'note', label: 'Note (optional)', type: 'textarea'}], ok: 'Close incident', run: v => doPost('closure-decision', {decision: 'accept', note: v.note}, 'Incident closed.')}),
  returnClosure: () => dialog({title: 'Return for more verification', fields: [{name: 'note', label: 'What is missing? (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Return', danger: true, run: v => doPost('closure-decision', {decision: 'return', note: v.note}, 'Returned for further verification.')}),
  resolveIncident: () => dialog({title: 'Mark incident resolved', intro: 'Record how this incident was resolved. The record remains preserved in history.', fields: [{name: 'note', label: 'Resolution note (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Mark resolved', run: v => doPost('resolve', v, 'Incident marked resolved.')}),
  reopenIncident: () => dialog({title: 'Reopen incident', intro: 'Reopening starts a new investigation/CAPA cycle while preserving earlier records.', fields: [{name: 'reason', label: 'Reason for reopening (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Reopen incident', danger: true, run: v => doPost('reopen', v, 'Incident reopened.')}),
  cancelIncident: () => dialog({title: 'Cancel incident', intro: 'Cancelled incidents are preserved in the audit log and are never deleted.', fields: [{name: 'reason', label: 'Reason for cancellation (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Cancel incident', danger: true, run: v => doPost('cancel', v, 'Incident cancelled.')}),
  useRec: t => {
    if (t.dataset.kind === 'verification') {
      const pf = $('#planForm'); if (!pf) return;
      const ta = pf.criteria; ta.value = (ta.value ? ta.value.replace(/\n+$/, '') + '\n' : '') + t.dataset.text;
      pf.scrollIntoView({behavior: 'smooth', block: 'center'}); ta.focus();
      return;
    }
    const f = $('#actForm'); if (!f) return;
    f.kind.value = t.dataset.kind; f.description.value = t.dataset.text.slice(0, 500); f.scrollIntoView({behavior: 'smooth', block: 'center'}); f.description.focus();
  },
  actStart: t => patchAction(t.dataset.id, {status: 'In Progress'}, 'Action started.'),
  actProg: t => dialog({title: 'Update action progress', intro: 'Record implementation progress notes.', fields: [{name: 'note', label: 'Progress note', type: 'textarea', required: true, minlength: 5}], ok: 'Save progress', run: v => patchAction(t.dataset.id, {status: 'In Progress', note: v.note}, 'Progress updated.', true)}),
  actEv: t => dialog({title: 'Upload action evidence', fields: [{name: 'image', label: 'Image (JPG/PNG/WEBP, max 5 MB)', type: 'file', required: true}, {name: 'caption', label: 'Caption (optional)', type: 'text', max: 300}], ok: 'Upload evidence', run: async (_, form) => {
    const fd = new FormData(form); fd.append('stage', 'action'); fd.append('action_id', t.dataset.id);
    await api(`/api/incidents/${encodeURIComponent(current.id)}/evidence`, {method: 'POST', body: fd});
    toast('Action evidence uploaded.', 'ok'); await viewIncident(current.id);
  }}),
  actDone: t => dialog({title: 'Complete and submit action for verification', intro: 'Describe what was done.', fields: [{name: 'note', label: 'Completion note', type: 'textarea', required: true, minlength: 5}], ok: 'Mark completed', run: v => patchAction(t.dataset.id, {status: 'Completed', note: v.note}, 'Action completed.', true)}),
  actDel: t => { if (confirm('Remove this action?')) api(`/api/incidents/${current.id}/actions/${t.dataset.id}`, {method: 'DELETE'}).then(() => { toast('Action removed.', 'ok'); return viewIncident(current.id); }).catch(e => toast(e.message, 'err')); },
};
async function patchAction(id, body, okMsg, rethrow = false) {
  try {
    const r = await api(`/api/incidents/${encodeURIComponent(current.id)}/actions/${id}`, {method: 'PATCH', json: body});
    toast(okMsg + (r.incident_status === 'Awaiting Effectiveness Verification' ? ' All actions done — awaiting verification.' : ''), 'ok');
    await (location.hash.startsWith('#/actions') ? viewActions() : viewIncident(current.id));
  } catch (e) { if (rethrow) throw e; toast(e.message, 'err'); }
}

/* ------------------------------------------------------------ my actions */
async function viewActions() {
  const rows = await api('/api/actions/mine');
  const m = setMain(`<div class="page-head"><div><h1>My actions</h1><p>Corrective and preventive actions assigned to you.</p></div></div>
  ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Incident</th><th>Type</th><th>Action</th><th>Due</th><th>Status</th><th></th></tr></thead><tbody>${rows.map(a => `<tr><td><a href="#/incident/${esc(a.incident_id)}"><b>${esc(a.incident_id)}</b></a><span class="sub">${esc(a.incident_title)}</span></td><td><span class="tag ${a.kind === 'corrective' ? 'teal' : ''}">${esc(a.kind)}</span></td><td>${esc(a.description)}${a.progress_note ? `<span class="sub">Progress: ${esc(a.progress_note)}</span>` : ''}${a.completion_note ? `<span class="sub">Done: ${esc(a.completion_note)}</span>` : ''}</td><td>${fdate(a.due_date)}${a.overdue ? ' <span class="tag bad">overdue</span>' : ''}</td><td><span class="chip ${a.status === 'Completed' ? 'st-done' : a.status === 'In Progress' ? 'st-work' : 'st-new'}">${esc(a.status)}</span>${!a.actionable && a.status !== 'Completed' ? `<span class="sub">${esc(a.incident_status)}</span>` : ''}</td><td class="row">${a.actionable && a.status === 'Assigned' ? `<button class="btn sm" data-act="mStart" data-inc="${esc(a.incident_id)}" data-id="${esc(a.id)}">Start</button>` : ''}${a.actionable && a.status === 'In Progress' ? `<button class="btn sm" data-act="mProg" data-inc="${esc(a.incident_id)}" data-id="${esc(a.id)}">Progress</button>` : ''}${a.actionable ? `<button class="btn sm primary" data-act="mDone" data-inc="${esc(a.incident_id)}" data-id="${esc(a.id)}">Complete</button>` : ''}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">No actions are assigned to you.</div>'}`);
  m.onclick = e => {
    const t = e.target.closest('[data-act]'); if (!t) return; current = {id: t.dataset.inc};
    if (t.dataset.act === 'mStart') patchAction(t.dataset.id, {status: 'In Progress'}, 'Action started.');
    if (t.dataset.act === 'mProg') dialog({title: 'Update action progress', fields: [{name: 'note', label: 'Progress note', type: 'textarea', required: true, minlength: 5}], ok: 'Save progress', run: v => patchAction(t.dataset.id, {status: 'In Progress', note: v.note}, 'Progress updated.', true)});
    if (t.dataset.act === 'mDone') dialog({title: 'Complete action', fields: [{name: 'note', label: 'Completion note', type: 'textarea', required: true, minlength: 5}], ok: 'Mark completed', run: v => patchAction(t.dataset.id, {status: 'Completed', note: v.note}, 'Action completed.', true)});
  };
}

/* ------------------------------------------------------------ administration */
async function viewAdmin() {
  const [users, audit] = await Promise.all([api('/api/admin/users'), api('/api/admin/audit')]);
  const roles = Object.entries(state.meta.roles).filter(([k]) => k !== 'admin');
  const depts = state.meta.departments;
  const m = setMain(`<div class="page-head"><div><h1>Administration</h1><p>Manage user accounts, roles, department/facility assignments, and review the audit trail.</p></div></div>
  <section class="card"><h3>User accounts and assignments</h3><div class="table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Department</th><th>Scope</th><th>Status</th><th></th></tr></thead><tbody>${users.map(u => u.role === 'admin' ? `<tr><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td>Administrator</td><td>All</td><td>Organisation-wide</td><td>Active</td><td class="muted">Protected</td></tr>` :
    `<tr data-uid="${esc(u.id)}"><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td><select aria-label="Role for ${esc(u.name)}" name="role">${roles.map(([k, l]) => `<option value="${k}" ${u.role === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></td><td><select aria-label="Department for ${esc(u.name)}" name="department"><option value="">None</option>${depts.map(d => `<option value="${esc(d)}" ${u.department === d ? 'selected' : ''}>${esc(d)}</option>`).join('')}</select></td><td><label class="inline-check"><input type="checkbox" name="facility_access" ${u.facility_access ? 'checked' : ''}> Facility-wide</label></td><td><label class="inline-check"><input type="checkbox" name="active" ${u.active ? 'checked' : ''}> Active</label></td><td class="row"><button class="btn sm primary" data-act="saveUser">Save</button><button class="btn sm" data-act="resetPw">Reset password</button></td></tr>`).join('')}</tbody></table></div></section><br>
  <section class="card"><h3>Create user</h3><form id="newUser" class="grid4"><label>Name<input name="name" required minlength="2"></label><label>Email<input name="email" type="email" required></label><label>Temporary password<input name="password" type="password" required minlength="10" autocomplete="new-password"></label><label>Role<select name="role">${roles.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('')}</select></label><label>Department (optional)<select name="department"><option value="">None</option>${depts.map(d => `<option value="${esc(d)}">${esc(d)}</option>`).join('')}</select></label><label class="inline-check"><input type="checkbox" name="facility_access"> Facility-wide scope</label><div class="row"><button class="btn primary" type="submit">Create user</button><span id="newUserMsg" class="form-msg"></span></div></form></section><br>
  <details class="card"><summary>Audit log (latest ${audit.length})</summary><div class="table-wrap"><table><thead><tr><th>When</th><th>Incident</th><th>Who</th><th>Event</th><th>Detail</th></tr></thead><tbody>${audit.map(a => `<tr><td>${fdt(a.at)}</td><td>${a.ticket_id === '-' ? '—' : `<a href="#/incident/${esc(a.ticket_id)}">${esc(a.ticket_id)}</a>`}</td><td>${esc(a.actor_name || 'System')}<span class="sub">${esc(a.actor_role)}</span></td><td>${esc(a.event)}</td><td>${esc(a.detail)}</td></tr>`).join('')}</tbody></table></div></details>`);
  m.onclick = async e => {
    const rp = e.target.closest('[data-act=resetPw]');
    if (rp) {
      const tr0 = rp.closest('tr');
      dialog({title: 'Reset password?', intro: `Issue a one-time temporary password for ${tr0.children[1].textContent}. Their current password and all sessions stop working; they must choose a new password at next login.`, fields: [], ok: 'Issue temporary password', danger: true,
        run: async () => {
          const r = await api(`/api/admin/users/${tr0.dataset.uid}/reset-password`, {method: 'POST'});
          dialog({title: 'Temporary password', intro: 'Shown once. Give it to the user through a trusted channel.', fields: [{name: 'tmp', label: 'Temporary password', value: r.temporary_password, readonly: true}], ok: 'Done', run: async () => {}});
        }});
      return;
    }
    const t = e.target.closest('[data-act=saveUser]'); if (!t) return;
    const tr = t.closest('tr');
    try { await api('/api/admin/users/' + tr.dataset.uid, {method: 'PATCH', json: {role: $('[name=role]', tr).value, department: $('[name=department]', tr).value, facility_access: $('[name=facility_access]', tr).checked, active: $('[name=active]', tr).checked}}); toast('User updated.', 'ok'); }
    catch (err) { toast(err.message, 'err'); }
  };
  $('#newUser').onsubmit = async e => {
    e.preventDefault(); const msg = $('#newUserMsg');
    const fd = Object.fromEntries(new FormData(e.target));
    fd.facility_access = $('[name=facility_access]', e.target).checked;
    try { await api('/api/admin/users', {json: fd}); toast('User created.', 'ok'); viewAdmin(); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
}

/* ------------------------------------------------------------ account & security */
async function viewAccount(forced = false) {
  const [st, opts] = forced ? [{configured: false, questions: []}, []] : await Promise.all([api('/api/auth/recovery/status'), api('/api/auth/recovery/options')]);
  const qsel = n => `<label>Question ${n}<select name="q${n}">${opts.map((o, i) => `<option value="${esc(o.id)}" ${i === n - 1 ? 'selected' : ''}>${esc(o.text)}</option>`).join('')}</select></label><label>Answer ${n}<input name="a${n}" required minlength="3" autocomplete="off"></label>`;
  const m = setMain(`<div class="page-head"><div><h1>${forced ? 'Choose a new password' : 'Account & security'}</h1><p>${forced ? 'An administrator issued you a temporary password. Choose your own to continue.' : esc(state.user.name) + ' · ' + esc(state.user.role_label)}</p></div></div>
  <div class="${forced ? '' : 'cols'}"><form id="pwForm" class="card stack"><h3>Change password</h3>
    <label>Current ${forced ? 'temporary ' : ''}password<input name="current_password" type="password" required autocomplete="current-password"></label>
    <label>New password<input name="new_password" type="password" required minlength="10" autocomplete="new-password"></label>
    <label>Confirm new password<input name="confirm_password" type="password" required minlength="10" autocomplete="new-password"></label>
    <p class="pw-hint">At least 10 characters, different from your current password. Changing it signs out your other sessions.</p>
    <div class="row"><button class="btn primary" type="submit">Change password</button><span id="pwMsg" class="form-msg" role="status"></span></div></form>
  ${forced ? '' : `<form id="recForm" class="card stack"><h3>Password recovery questions</h3>
    ${st.configured ? `<div class="note ok">Recovery is set up (${esc(fdt(st.set_at))}). Questions: ${st.questions.map(q => esc(q.text)).join(' · ')}. You can replace them below.</div>` : '<div class="note warn">Not set up. Without recovery questions, only an administrator can reset your password.</div>'}
    ${qsel(1)}${qsel(2)}
    <label>Current password (to confirm it is you)<input name="current_password" type="password" required autocomplete="current-password"></label>
    <p class="pw-hint">Choose answers only you know and that others cannot find online. Answers are stored as salted hashes and cannot be read back. Email-based recovery is not configured in this installation.</p>
    <div class="row"><button class="btn primary" type="submit">${st.configured ? 'Replace' : 'Save'} recovery questions</button><span id="recMsg" class="form-msg" role="status"></span></div></form>`}</div>`);
  $('#pwForm').onsubmit = async e => {
    e.preventDefault(); const msg = $('#pwMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
    try {
      await api('/api/auth/change-password', {json: Object.fromEntries(new FormData(e.target))});
      toast('Password changed.', 'ok'); state.user.must_change_password = false; e.target.reset(); msg.textContent = '';
      if (forced) { location.hash = '#/dashboard'; route(); }
    } catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  if ($('#recForm')) $('#recForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target, msg = $('#recMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
    try {
      await api('/api/auth/recovery/setup', {json: {current_password: f.current_password.value, questions: [{id: f.q1.value, answer: f.a1.value}, {id: f.q2.value, answer: f.a2.value}]}});
      toast('Recovery questions saved.', 'ok'); viewAccount();
    } catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
}

/* ------------------------------------------------------------ about / transparency */
async function viewAbout() {
  const i = await api('/api/model'), cv = i.cross_validation, sr = i.severity_rules;
  setMain(`<div class="page-head"><div><h1>Model and safety notes</h1><p>What this system does, how it decides, and what it does not do.</p></div></div>
  <div class="cols"><div class="stackcol">
   <section class="card stack"><h3>Scope</h3><div class="note">This application records and manages <b>non-clinical operational and process incidents</b>. It does not diagnose, recommend treatment, prescribe or support clinical decisions. It must not be used to store patient-identifiable information. All demonstration data is synthetic.</div></section>
   <section class="card stack"><h3>Classification model</h3><dl class="kv"><dt>Method</dt><dd>${esc(i.model)}</dd><dt>Version</dt><dd>${esc(i.model_version)}</dd><dt>Training data</dt><dd>${i.training_examples} synthetic sentences across ${i.categories} categories</dd><dt>Low-confidence rule</dt><dd>Top probability below ${pct(i.confidence_threshold)} is flagged and needs manual confirmation</dd><dt>Measured accuracy</dt><dd><b>${pct(cv.accuracy)}</b> — ${esc(cv.method)} (${cv.examples} examples)</dd></dl><div class="note warn">${esc(cv.caveat)}</div></section>
   <section class="card stack"><h3>Retrieval and recommendations</h3><dl class="kv"><dt>Retrieval</dt><dd>${esc(i.retrieval)} Corpus: ${i.reference_cases} synthetic reference cases plus this facility's investigated incidents.</dd><dt>Recommendations</dt><dd>Rule-based playbooks per category plus actions of retrieved cases. Always validated by a Quality Officer.</dd><dt>External AI</dt><dd>${esc(i.external_ai)}</dd><dt>Image analysis</dt><dd>${esc(i.image_analysis)}</dd><dt>Clinical validation</dt><dd>${esc(i.clinical_validation)}</dd></dl></section>
  </div><div class="stackcol">
   <section class="card stack"><h3>Severity rules (${esc(i.severity_rules_version)})</h3><p class="muted">${esc(sr.scale)}. Score = baseline + modifiers, clamped to 1–4.</p>
    <h4>Baseline by category</h4><ul class="muted">${Object.entries(sr.baseline_by_category).map(([k, v]) => `<li>${esc(k)}: <b>${v}</b></li>`).join('')}</ul>
    <h4>Modifiers</h4><ul class="muted">${sr.modifiers.map(r => `<li>${esc(r.id)}: ${esc(r.rule)} <b>(${r.points > 0 ? '+' : ''}${r.points})</b></li>`).join('')}<li>Q1: ${esc(sr.quantity_rule)}</li></ul>
    <h4>Critical triggers</h4><ul class="muted">${sr.critical_triggers.map(r => `<li>${esc(r.id)}: ${esc(r.rule)}</li>`).join('')}</ul>
    <p class="hint">A Quality Officer may override severity with a recorded justification.</p></section></div></div>`);
}

/* ------------------------------------------------------------ boot */
(async function init() {
  try { state.meta = await api('/api/meta'); populateSignupDepts(); } catch { /* shown below */ }
  try { const d = await api('/api/auth/me'); enter(d.user); } catch { showAuth('login'); }
})();
