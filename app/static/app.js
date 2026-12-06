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
  if (['Pending Manager Approval', 'Awaiting Effectiveness Verification', 'Pending Closure Acceptance'].includes(s)) return 'st-wait';
  if (['Rejected - Revision Required', 'Reopened - Investigation Required'].includes(s)) return 'st-back';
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
function dialog({title, intro = '', fields = [], ok = 'Confirm', danger = false, run}) {
  const dlg = $('#dlg');
  $('#dlgTitle').textContent = title; $('#dlgIntro').textContent = intro; $('#dlgErr').textContent = '';
  $('#dlgFields').innerHTML = fields.map(f => {
    const req = f.required ? ' required' : '', min = f.minlength ? ` minlength="${f.minlength}"` : '';
    let ctl;
    if (f.type === 'textarea') ctl = `<textarea name="${f.name}"${req}${min} maxlength="${f.max || 1000}" placeholder="${esc(f.placeholder || '')}">${esc(f.value || '')}</textarea>`;
    else if (f.type === 'select') ctl = `<select name="${f.name}"${req}>${f.options.map(([v, l]) => `<option value="${esc(v)}"${v === f.value ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select>`;
    else ctl = `<input name="${f.name}" type="${f.type || 'text'}"${req}${min}${f.min ? ` min="${f.min}"` : ''} value="${esc(f.value || '')}">`;
    return `<label>${esc(f.label)}${ctl}</label>`;
  }).join('');
  const okBtn = $('#dlgOk'); okBtn.textContent = ok; okBtn.className = 'btn ' + (danger ? 'danger' : 'primary'); okBtn.disabled = false;
  const form = $('#dlgForm');
  form.onsubmit = async e => {
    e.preventDefault();
    okBtn.disabled = true; $('#dlgErr').textContent = '';
    try { await run(Object.fromEntries(new FormData(form))); dlg.close(); }
    catch (err) { $('#dlgErr').textContent = err.message; okBtn.disabled = false; }
  };
  $('#dlgCancel').onclick = () => dlg.close();
  dlg.showModal();
  const first = $('#dlgFields').querySelector('textarea,input,select'); if (first) first.focus();
}

/* ------------------------------------------------------------ auth */
function showAuth(tab = 'login') {
  $('#authScreen').classList.remove('hidden'); $('#appShell').classList.add('hidden');
  $('#loginForm').classList.toggle('hidden', tab !== 'login'); $('#signupForm').classList.toggle('hidden', tab !== 'signup');
  $('#loginTab').classList.toggle('active', tab === 'login'); $('#signupTab').classList.toggle('active', tab === 'signup');
  $('#loginTab').setAttribute('aria-selected', tab === 'login'); $('#signupTab').setAttribute('aria-selected', tab === 'signup');
  $('#authTitle').textContent = tab === 'login' ? 'Sign in' : 'Create your account'; $('#authMsg').textContent = '';
}
function loggedOut() { state.user = null; showAuth('login'); }
$('#loginTab').onclick = () => showAuth('login'); $('#signupTab').onclick = () => showAuth('signup');
async function authSubmit(e, url) {
  e.preventDefault(); const msg = $('#authMsg'); msg.className = 'form-msg'; msg.textContent = 'Please wait…';
  try { const d = await api(url, {json: Object.fromEntries(new FormData(e.target))}); e.target.reset(); enter(d.user); }
  catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
}
$('#loginForm').onsubmit = e => authSubmit(e, '/api/auth/login');
$('#signupForm').onsubmit = e => authSubmit(e, '/api/auth/signup');
$('#logoutBtn').onclick = async () => { try { await api('/api/auth/logout', {method: 'POST'}); } finally { location.hash = ''; loggedOut(); } };
$('#menuBtn').onclick = () => { const s = $('#sidebar'); const open = s.classList.toggle('open'); $('#menuBtn').setAttribute('aria-expanded', open); };

function enter(user) {
  state.user = user; state.assignable = null;
  $('#authScreen').classList.add('hidden'); $('#appShell').classList.remove('hidden');
  $('#userName').textContent = user.name; $('#userRole').textContent = user.role_label;
  if (!location.hash || location.hash === '#/') location.hash = '#/dashboard';
  route();
}

/* ------------------------------------------------------------ routing */
function navItems() {
  const r = state.user.role, items = [['dashboard', 'Dashboard']];
  if (REPORTERS.includes(r)) items.push(['report', 'Report incident']);
  items.push(['incidents', ['hospital_staff', 'safety_auditor'].includes(r) ? 'My incidents' : 'Incidents']);
  if (r !== 'admin') items.push(['actions', 'My actions']);
  if (r === 'admin') items.push(['admin', 'Administration']);
  items.push(['about', 'Model & safety notes']);
  return items;
}
function route() {
  if (!state.user) return;
  const [, page = 'dashboard', arg] = location.hash.split('/');
  const items = navItems();
  $('#nav').innerHTML = items.map(([k, l]) => `<a href="#/${k}" ${(page === k || (page === 'incident' && k === 'incidents')) ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">${ICONS[k]}</svg>${esc(l)}</a>`).join('');
  $('#sidebar').classList.remove('open'); $('#menuBtn').setAttribute('aria-expanded', 'false');
  const views = {dashboard: viewDashboard, report: viewReport, incidents: viewIncidents, incident: () => viewIncident(arg), actions: viewActions, admin: viewAdmin, about: viewAbout};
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
    ${kpi('Awaiting verification', d.awaiting_verification, 'effectiveness checks', 'blue')}
    ${kpi('Estimated impact', money(d.total_estimated_impact), 'planning estimate, not accounts')}
    ${kpi('Avg days to close', d.avg_days_to_close ?? '—', d.avg_days_to_close === null ? 'no closed incidents yet' : 'created to closed')}
    ${kpi('Verified effective', d.verification_effective_rate === null ? '—' : pct(d.verification_effective_rate), `${d.verifications} verification(s); ${d.reopened} reopened`)}
  </section>
  <section class="charts">
    <div class="card chart"><h3>Incidents by severity</h3><div class="row">${donut(sevData)}<div>${legend(sevData)}</div></div></div>
    <div class="card chart"><h3>Reported vs closed (last 6 months)</h3>${monthly(d.monthly)}<div class="legend"><span><i data-c="#2575c4"></i>Reported</span><span><i data-c="#0f9488"></i>Closed</span></div></div>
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
  if (r === 'quality_officer') return {title: 'Awaiting Quality Officer', rows: pick(['Submitted', 'Under Investigation', 'Rejected - Revision Required', 'Reopened - Investigation Required', 'Awaiting Effectiveness Verification']).slice(0, 8)};
  if (r === 'department_manager') return {title: 'Awaiting Department Manager', rows: pick(['Pending Manager Approval', 'Pending Closure Acceptance']).slice(0, 8)};
  if (r === 'admin') return {title: 'Open high and critical incidents', rows: list.filter(i => i.status !== 'Closed' && ['High', 'Critical'].includes(i.severity)).slice(0, 8)};
  return {title: 'Your incidents needing information', rows: pick(['More Information Required']).slice(0, 8)};
}

/* ------------------------------------------------------------ finance inputs */
function financeFields(v = {}) {
  const f = (name, label, step) => `<label>${label}<input name="${name}" type="number" inputmode="decimal" min="0" step="${step}" value="${esc(v[name] ?? '')}" placeholder="0"></label>`;
  return `<div class="drop stack"><div><b>Financial impact estimate</b><div class="hint">Optional. Estimate = units affected × rework cost per unit + downtime hours × downtime cost per hour (₹).</div></div>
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
      out.className = 'note ok';
      out.innerHTML = e.provided ? `Rework: <b>${money(e.rework_cost)}</b> · Downtime: <b>${money(e.downtime_cost)}</b> · Total: <b>${money(e.total)}</b>` : 'Enter figures to see the estimate.';
    } catch (err) { out.className = 'note bad'; out.textContent = err.message; }
  });
  names.forEach(n => $(`[name=${n}]`, root).addEventListener('input', upd));
  upd();
}

/* ------------------------------------------------------------ report incident */
function viewReport() {
  const meta = state.meta, today = todayIso();
  const m = setMain(`
  <div class="page-head"><div><h1>Report an incident</h1><p>Describe the operational issue. The system classifies it, rates severity with transparent rules and suggests next steps.</p></div></div>
  <div class="cols"><form id="incForm" class="card stack" novalidate>
    <div class="note warn"><b>Privacy:</b> do not enter patient or staff names, phone numbers, emails, record numbers or dates of birth. Use bed, room or department instead. This system is for non-clinical operational incidents and gives no diagnosis or treatment advice.</div>
    <label>Title<input name="title" required minlength="5" maxlength="120" placeholder="Short summary of what happened"></label>
    <label>What happened?<textarea name="description" required minlength="20" maxlength="3000" rows="5" placeholder="Describe the operational issue, where it was found and what was affected (minimum 20 characters)."></textarea></label>
    <div class="grid3">
      <label>Department<select name="department" required><option value="">Select…</option>${meta.departments.map(d => `<option>${esc(d)}</option>`).join('')}</select></label>
      <label>Location (optional)<input name="location" maxlength="120" placeholder="e.g. Ward 3, Bed 12"></label>
      <label>Date it occurred<input name="occurred_on" type="date" max="${today}" value="${today}" required></label>
    </div>
    ${financeFields()}
    <label>Evidence image (optional, JPG/PNG/WEBP, max 5 MB)<input name="image" type="file" accept="image/png,image/jpeg,image/webp"></label>
    <img id="imgPrev" class="img-prev hidden" alt="Selected evidence preview">
    <div class="row"><button class="btn primary" type="submit" id="incSubmit">Submit and analyse</button><span id="incMsg" class="form-msg" role="status"></span></div>
  </form>
  <div id="incResult"><div class="card"><h3>What happens next</h3><ol class="stack muted"><li>The text is classified into one of nine operational categories with a confidence score.</li><li>Severity is calculated from visible rules.</li><li>A Quality Officer investigates and assigns corrective and preventive actions.</li><li>A Department Manager approves; actions are tracked and verified before closure.</li></ol></div></div></div>`);
  bindFinance(m);
  $('[name=image]', m).onchange = e => {
    const f = e.target.files[0], p = $('#imgPrev');
    if (f) { p.src = URL.createObjectURL(f); p.classList.remove('hidden'); } else p.classList.add('hidden');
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
function resultCard(d) {
  const c = d.classification, s = d.severity, e = d.financial_estimate;
  return `<div class="card stack" aria-live="polite"><div class="row between"><h3>Submitted: ${esc(d.id)}</h3>${statusChip(d.status)}</div>
    ${d.scope_warning ? `<div class="note warn">${esc(d.scope_warning)}</div>` : ''}
    <div><h4>Predicted category</h4><p><b>${esc(c.label)}</b></p>${confBar(c.confidence, c.low_confidence)}
      ${c.low_confidence ? `<div class="note warn">Low confidence — ${esc(c.low_confidence_reason || '')} A Quality Officer will confirm the category.</div>` : ''}</div>
    <div><h4>Severity (rule-based)</h4><p>${sevChip(s.level)}</p><ul class="muted">${s.reasons.map(r => `<li>${esc(r.text)}${r.matched ? ` — “${esc(r.matched)}”` : ''} <b>(${esc(r.effect)})</b></li>`).join('')}</ul></div>
    ${e.provided ? `<div><h4>Financial estimate</h4><p>Rework ${money(e.rework_cost)} + Downtime ${money(e.downtime_cost)} = <b>${money(e.total)}</b></p></div>` : ''}
    <a class="btn blue" href="#/incident/${esc(d.id)}">Open incident</a></div>`;
}

/* ------------------------------------------------------------ incident list */
const filt = {q: '', status: '', severity: '', category: ''};
async function viewIncidents() {
  const meta = state.meta, u = state.user;
  const m = setMain(`<div class="page-head"><div><h1>${['hospital_staff', 'safety_auditor'].includes(u.role) ? 'My incidents' : 'Incidents'}</h1><p id="countLine" class="muted"></p></div>${REPORTERS.includes(u.role) ? '<a class="btn primary" href="#/report">+ Report incident</a>' : ''}</div>
  <form class="filters" id="filters" role="search">
    <label>Search<input name="q" type="search" placeholder="ID, title, text, department" value="${esc(filt.q)}"></label>
    <label>Status<select name="status"><option value="">All</option>${meta.statuses.map(s => `<option ${filt.status === s ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label>
    <label>Severity<select name="severity"><option value="">All</option>${meta.severities.map(s => `<option ${filt.severity === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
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
  $('#clearFilters').onclick = () => { Object.assign(filt, {q: '', status: '', severity: '', category: ''}); $('#filters').reset(); $$('#filters input,#filters select').forEach(x => x.value = ''); load(); };
  $('#tbl').addEventListener('click', e => { const tr = e.target.closest('tr[data-href]'); if (tr && !e.target.closest('a')) location.hash = tr.dataset.href; });
  await load();
}

/* ------------------------------------------------------------ incident detail */
const STAGES = ['Reported', 'Investigation', 'Approval', 'Implementation', 'Verification', 'Closed'];
const STAGE_OF = {'Submitted': 0, 'More Information Required': 0, 'Under Investigation': 1, 'Rejected - Revision Required': 1, 'Reopened - Investigation Required': 1,
  'Pending Manager Approval': 2, 'Approved - Actions In Progress': 3, 'Awaiting Effectiveness Verification': 4, 'Pending Closure Acceptance': 4, 'Closed': 5};
let current = null;

async function viewIncident(id) {
  if (!id) { location.hash = '#/incidents'; return; }
  const d = await api('/api/incidents/' + encodeURIComponent(id));
  current = d;
  if (state.user.role === 'quality_officer' || state.user.role === 'department_manager' || state.user.role === 'admin') {
    if (d.available_actions.includes('add_action') && !state.assignable) state.assignable = await api('/api/users/assignable');
  }
  renderIncident(d);
}
function renderIncident(d) {
  const A = d.available_actions, stage = STAGE_OF[d.status] ?? 0, back = ['Rejected - Revision Required', 'Reopened - Investigation Required'].includes(d.status);
  const stepper = `<ol class="stepper" aria-label="Lifecycle progress">${STAGES.map((s, i) => `<li data-n="${i + 1}" class="${i < stage ? 'done' : i === stage ? (back ? 'active back' : 'active') : ''}" ${i === stage ? 'aria-current="step"' : ''}>${s}</li>`).join('')}</ol>`;
  const cls = d.classification || {}, confirmedDiff = d.category_confirmed && d.predicted_category && d.predicted_category !== d.category;
  const topActions = [
    A.includes('start_investigation') ? '<button class="btn primary" data-act="start">Start investigation</button>' : '',
    A.includes('request_info') ? '<button class="btn" data-act="requestInfo">Request more information</button>' : '',
    A.includes('provide_info') ? '<button class="btn primary" data-act="provideInfo">Provide requested information</button>' : '',
    A.includes('submit_for_approval') ? '<button class="btn blue" data-act="submitApproval">Submit for manager approval</button>' : '',
    A.includes('manager_decision') ? '<button class="btn primary" data-act="approve">Approve plan</button><button class="btn danger" data-act="reject">Reject plan</button>' : '',
    A.includes('record_verification') ? '<button class="btn primary" data-act="verify">Record effectiveness verification</button>' : '',
    A.includes('closure_decision') ? '<button class="btn primary" data-act="accept">Accept and close</button><button class="btn danger" data-act="returnClosure">Return for more verification</button>' : '',
  ].join('');
  const info = d.status === 'More Information Required' && d.info_request ? `<div class="note warn"><b>Quality Officer asked:</b> ${esc(d.info_request)}</div>` : '';
  const rej = d.status === 'Rejected - Revision Required' && d.manager_note ? `<div class="note bad"><b>Manager rejected the plan:</b> ${esc(d.manager_note)}</div>` : '';
  const reopen = d.reopen_count ? `<div class="note bad"><b>Reopened ×${d.reopen_count}:</b> a previous round of actions was verified as ineffective. Earlier actions remain in the record; assign new corrective and preventive actions.</div>` : '';
  const m = setMain(`
  <div class="page-head"><div><a href="#/incidents" class="muted">← All incidents</a><h1>${esc(d.title)}</h1>
    <p><b>${esc(d.id)}</b> · ${esc(d.department)}${d.location ? ' · ' + esc(d.location) : ''} · occurred ${fdate(d.occurred_on)} · reported by ${esc(d.reporter)} on ${fdate(d.created_at)}</p></div>
    <div class="row">${sevChip(d.severity)}${statusChip(d.status)}</div></div>
  ${stepper}${info}${rej}${reopen}
  ${topActions ? `<div class="card actions-bar" role="group" aria-label="Available actions">${topActions}</div><br>` : ''}
  <div class="cols"><div class="stackcol">
    <section class="card"><h3>Incident description</h3><p class="prose">${esc(d.description)}</p>
      ${d.image_url ? `<h4>Evidence image</h4><img class="img-prev" src="${esc(d.image_url)}" alt="Evidence image attached to ${esc(d.id)}">` : ''}</section>
    ${renderAnalysis(d, cls, confirmedDiff)}
    ${d.similar_cases ? renderSimilar(d) : ''}
    ${d.recommendations ? renderRecs(d, A.includes('add_action')) : ''}
    ${A.includes('edit_investigation') ? renderInvForm(d) : renderInvRead(d)}
    ${A.includes('add_action') ? renderAddAction(d) : ''}
    ${renderActions(d)}
  </div><div class="stackcol">
    ${renderEstimate(d)}
    ${renderVerifications(d)}
    <section class="card"><h3>Activity history</h3><ol class="timeline">${d.activity.map(a => `<li><b>${esc(a.event)}</b>${a.detail ? `<div class="prose muted">${esc(a.detail)}</div>` : ''}<small>${esc(a.actor_name || 'System')} · ${fdt(a.at)}</small></li>`).join('')}</ol></section>
  </div></div>`);
  bindIncident(m, d);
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
   <div><h4>Severity</h4><p>${sevChip(d.severity)} ${d.severity_overridden ? '<span class="tag warn">overridden by Quality Officer</span>' : '<span class="tag">rule-based</span>'}</p>
   ${sr ? `<details><summary class="muted">How the rule-based severity was calculated (${esc(sr.rules_version)})</summary><div class="table-wrap"><table><thead><tr><th>Rule</th><th>Effect</th><th>Reason</th><th>Matched text</th></tr></thead><tbody>${sr.reasons.map(r => `<tr><td>${esc(r.rule)}</td><td>${esc(r.effect)}</td><td>${esc(r.text)}</td><td>${esc(r.matched || '')}</td></tr>`).join('')}</tbody></table></div><p class="hint">Rule result: ${esc(sr.level)}. ${esc(sr.note)}</p></details>` : '<p class="muted">Calculated at submission.</p>'}</div></section>`;
}
function renderSimilar(d) {
  return `<section class="card"><h3>Similar historical incidents</h3>${d.similar_cases.length ? `<ul class="list">${d.similar_cases.map(s => `<li><div class="row between"><b>${esc(s.title || s.id)}</b><span class="row"><span class="tag ${s.source === 'Facility record' ? 'teal' : ''}">${esc(s.source)}</span><span class="tag">${pct(s.similarity)} similar</span></span></div>
    <div class="muted">${esc(s.category_label)}${s.severity ? ' · ' + esc(s.severity) : ''}${s.source === 'Facility record' ? ' · <a href="#/incident/' + esc(s.id) + '">' + esc(s.id) + '</a>' : ''}</div>
    ${s.root_cause ? `<p><b>Root cause then:</b> ${esc(s.root_cause)}</p>` : ''}${s.corrective ? `<p><b>Corrective:</b> ${esc(s.corrective)}</p>` : ''}${s.preventive ? `<p><b>Preventive:</b> ${esc(s.preventive)}</p>` : ''}</li>`).join('')}</ul>
    <p class="hint">Lexical (TF-IDF) similarity over synthetic reference cases and this facility's investigated incidents. Not semantic or vector search.</p>` : '<div class="empty">No sufficiently similar record found. Investigate from first principles and document findings.</div>'}</section>`;
}
function renderRecs(d, canAdd) {
  const r = d.recommendations;
  const block = (title, arr, kind) => arr.length ? `<h4>${title}</h4><ul class="list rec">${arr.map(t => `<li><span>${esc(t)}</span>${canAdd && kind ? `<button class="btn sm" data-act="useRec" data-kind="${kind}" data-text="${esc(t)}">Use as action</button>` : ''}</li>`).join('')}</ul>` : '';
  return `<section class="card stack"><h3>AI-assisted recommendations</h3>${r.notes.map((n, i) => `<div class="note ${i === 0 && /low/i.test(n) ? 'warn' : ''}">${esc(n)}</div>`).join('')}
   ${block('Immediate containment', r.containment)}${block('Suggested corrective actions', r.corrective, 'corrective')}${block('Suggested preventive actions', r.preventive, 'preventive')}${block('Effectiveness verification ideas', r.verification)}</section>`;
}
function renderInvRead(d) {
  if (!d.root_cause && !d.findings && !d.containment) return '';
  return `<section class="card"><h3>Investigation</h3><dl class="kv"><dt>Investigator</dt><dd>${esc(d.investigator || '—')}</dd><dt>Root cause</dt><dd class="prose">${esc(d.root_cause || '—')}</dd><dt>Findings</dt><dd class="prose">${esc(d.findings || '—')}</dd><dt>Containment</dt><dd class="prose">${esc(d.containment || '—')}</dd></dl></section>`;
}
function renderInvForm(d) {
  const est = d.estimate.inputs, sevAuto = d.severity_reasons && d.severity_reasons.level;
  return `<form id="invForm" class="card stack"><h3>Investigation (Quality Officer)</h3>
   <div class="grid2"><label>Confirm incident category<select name="category">${Object.entries(state.meta.categories).map(([k, v]) => `<option value="${k}" ${k === d.category ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
   <label>Severity<select name="severity" id="sevSel">${state.meta.severities.map(s => `<option ${s === d.severity ? 'selected' : ''}>${s}</option>`).join('')}</select></label></div>
   <label id="sevJust" class="hidden">Justification for changing severity from the rule result (${esc(sevAuto || '')})<textarea name="severity_justification" maxlength="500" rows="2"></textarea></label>
   <label>Root cause<textarea name="root_cause" rows="3" maxlength="2000" placeholder="Why did this happen? (required before submission, min 10 characters)">${esc(d.root_cause)}</textarea></label>
   <label>Findings<textarea name="findings" rows="3" maxlength="3000">${esc(d.findings)}</textarea></label>
   <label>Containment taken<textarea name="containment" rows="2" maxlength="2000">${esc(d.containment)}</textarea></label>
   ${financeFields({quantity_affected: est.quantity_affected || '', rework_cost_per_unit: est.rework_cost_per_unit || '', downtime_hours: est.downtime_hours || '', downtime_cost_per_hour: est.downtime_cost_per_hour || ''})}
   <div class="row"><button class="btn primary" type="submit">Save investigation</button><span id="invMsg" class="form-msg" role="status"></span></div></form>`;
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
  const A = d.available_actions, editable = A.includes('edit_investigation');
  if (!d.actions.length) return `<section class="card"><h3>Corrective and preventive actions</h3><div class="empty">No actions assigned yet.</div></section>`;
  return `<section class="card"><h3>Corrective and preventive actions</h3><div class="table-wrap"><table><thead><tr><th>Type</th><th>Action</th><th>Owner</th><th>Due</th><th>Status</th><th></th></tr></thead><tbody>${d.actions.map(a => `<tr>
   <td><span class="tag ${a.kind === 'corrective' ? 'teal' : ''}">${esc(a.kind)}</span>${a.current_cycle ? '' : `<span class="sub">round ${a.cycle + 1}</span>`}</td>
   <td>${esc(a.description)}${a.completion_note ? `<span class="sub">Done: ${esc(a.completion_note)}</span>` : ''}</td><td>${esc(a.owner_name)}</td>
   <td>${fdate(a.due_date)}${a.overdue ? ' <span class="tag bad">overdue</span>' : ''}</td>
   <td><span class="chip ${a.status === 'Completed' ? 'st-done' : a.status === 'In Progress' ? 'st-work' : 'st-new'}">${esc(a.status)}</span></td>
   <td class="row">${a.can_update && a.status === 'Assigned' ? `<button class="btn sm" data-act="actStart" data-id="${esc(a.id)}">Start</button>` : ''}${a.can_update ? `<button class="btn sm primary" data-act="actDone" data-id="${esc(a.id)}">Complete</button>` : ''}${editable && a.current_cycle && a.status === 'Assigned' ? `<button class="btn sm danger" data-act="actDel" data-id="${esc(a.id)}">Remove</button>` : ''}</td></tr>`).join('')}</tbody></table></div></section>`;
}
function renderEstimate(d) {
  const e = d.estimate, i = e.inputs;
  return `<section class="card"><h3>Financial impact estimate</h3>${e.provided ? `<div class="cost"><span>Rework: ${i.quantity_affected.toLocaleString('en-IN')} units × ${money(i.rework_cost_per_unit)}</span><span class="num">${money(e.rework_cost)}</span>
   <span>Downtime: ${i.downtime_hours.toLocaleString('en-IN')} h × ${money(i.downtime_cost_per_hour)}</span><span class="num">${money(e.downtime_cost)}</span>
   <span class="tot">Estimated total</span><span class="num tot">${money(e.total)}</span></div><p class="hint">${esc(e.disclaimer)}</p>` : '<div class="empty">No financial figures entered. A Quality Officer can add them during investigation.</div>'}</section>`;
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
  if ($('#actForm')) $('#actForm').onsubmit = async e => {
    e.preventDefault(); const msg = $('#actMsg'); msg.className = 'form-msg'; msg.textContent = 'Saving…';
    try { await doPost('actions', Object.fromEntries(new FormData(e.target)), 'Action assigned.'); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
  };
  m.onclick = ev => {
    const t = ev.target.closest('[data-act]'); if (!t) return;
    const h = handlers[t.dataset.act]; if (h) h(t, d);
  };
}
const handlers = {
  start: () => doPost('start-investigation', {}, 'Investigation started.').catch(e => toast(e.message, 'err')),
  submitApproval: () => doPost('submit-for-approval', {}, 'Submitted for manager approval.').catch(e => toast(e.message, 'err')),
  requestInfo: () => dialog({title: 'Request more information', intro: 'The reporter will be asked to respond.', fields: [{name: 'note', label: 'What do you need to know?', type: 'textarea', required: true, minlength: 5}], ok: 'Send request', run: v => doPost('request-info', v, 'Information requested.')}),
  provideInfo: () => dialog({title: 'Provide information', intro: 'Do not include patient or staff identifiers.', fields: [{name: 'note', label: 'Additional information', type: 'textarea', required: true, minlength: 5}], ok: 'Submit', run: v => doPost('provide-info', v, 'Information provided.')}),
  approve: () => dialog({title: 'Approve corrective and preventive plan', intro: 'Review the root cause, actions and financial estimate before approving.', fields: [{name: 'note', label: 'Note (optional)', type: 'textarea'}], ok: 'Approve plan', run: v => doPost('manager-decision', {decision: 'approve', note: v.note}, 'Plan approved.')}),
  reject: () => dialog({title: 'Reject plan', intro: 'The Quality Officer will revise and resubmit.', fields: [{name: 'note', label: 'Reason for rejection (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Reject plan', danger: true, run: v => doPost('manager-decision', {decision: 'reject', note: v.note}, 'Plan rejected.')}),
  verify: () => dialog({title: 'Record effectiveness verification', intro: 'Confirm whether the actions stopped the problem from recurring. An ineffective result reopens the incident.', fields: [
    {name: 'outcome', label: 'Outcome', type: 'select', options: [['Effective', 'Effective — problem has not recurred'], ['Ineffective', 'Ineffective — reopen the incident']]},
    {name: 'note', label: 'Verification findings (what was checked, over what period)', type: 'textarea', required: true, minlength: 10},
    {name: 'evidence', label: 'Evidence reference (optional)', type: 'text'}], ok: 'Record verification', run: v => doPost('verification', v, v.outcome === 'Effective' ? 'Verification recorded; awaiting manager acceptance.' : 'Incident reopened.')}),
  accept: () => dialog({title: 'Accept verification and close incident', fields: [{name: 'note', label: 'Note (optional)', type: 'textarea'}], ok: 'Close incident', run: v => doPost('closure-decision', {decision: 'accept', note: v.note}, 'Incident closed.')}),
  returnClosure: () => dialog({title: 'Return for more verification', fields: [{name: 'note', label: 'What is missing? (required)', type: 'textarea', required: true, minlength: 10}], ok: 'Return', danger: true, run: v => doPost('closure-decision', {decision: 'return', note: v.note}, 'Returned for further verification.')}),
  useRec: t => {
    const f = $('#actForm'); if (!f) return;
    f.kind.value = t.dataset.kind; f.description.value = t.dataset.text.slice(0, 500); f.scrollIntoView({behavior: 'smooth', block: 'center'}); f.description.focus();
  },
  actStart: t => patchAction(t.dataset.id, {status: 'In Progress'}, 'Action started.'),
  actDone: t => dialog({title: 'Complete action', intro: 'Describe what was done.', fields: [{name: 'note', label: 'Completion note', type: 'textarea', required: true, minlength: 5}], ok: 'Mark completed', run: v => patchAction(t.dataset.id, {status: 'Completed', note: v.note}, 'Action completed.', true)}),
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
  ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Incident</th><th>Type</th><th>Action</th><th>Due</th><th>Status</th><th></th></tr></thead><tbody>${rows.map(a => `<tr><td><a href="#/incident/${esc(a.incident_id)}"><b>${esc(a.incident_id)}</b></a><span class="sub">${esc(a.incident_title)}</span></td><td><span class="tag ${a.kind === 'corrective' ? 'teal' : ''}">${esc(a.kind)}</span></td><td>${esc(a.description)}</td><td>${fdate(a.due_date)}${a.overdue ? ' <span class="tag bad">overdue</span>' : ''}</td><td><span class="chip ${a.status === 'Completed' ? 'st-done' : a.status === 'In Progress' ? 'st-work' : 'st-new'}">${esc(a.status)}</span>${!a.actionable && a.status !== 'Completed' ? `<span class="sub">${esc(a.incident_status)}</span>` : ''}</td><td class="row">${a.actionable && a.status === 'Assigned' ? `<button class="btn sm" data-act="mStart" data-inc="${esc(a.incident_id)}" data-id="${esc(a.id)}">Start</button>` : ''}${a.actionable ? `<button class="btn sm primary" data-act="mDone" data-inc="${esc(a.incident_id)}" data-id="${esc(a.id)}">Complete</button>` : ''}</td></tr>`).join('')}</tbody></table></div>` : '<div class="empty">No actions are assigned to you.</div>'}`);
  m.onclick = e => {
    const t = e.target.closest('[data-act]'); if (!t) return; current = {id: t.dataset.inc};
    if (t.dataset.act === 'mStart') patchAction(t.dataset.id, {status: 'In Progress'}, 'Action started.');
    if (t.dataset.act === 'mDone') dialog({title: 'Complete action', fields: [{name: 'note', label: 'Completion note', type: 'textarea', required: true, minlength: 5}], ok: 'Mark completed', run: v => patchAction(t.dataset.id, {status: 'Completed', note: v.note}, 'Action completed.', true)});
  };
}

/* ------------------------------------------------------------ administration */
async function viewAdmin() {
  const [users, audit] = await Promise.all([api('/api/admin/users'), api('/api/admin/audit')]);
  const roles = Object.entries(state.meta.roles).filter(([k]) => k !== 'admin');
  const m = setMain(`<div class="page-head"><div><h1>Administration</h1><p>Manage accounts and review the audit trail. Administrators cannot modify incidents.</p></div></div>
  <section class="card"><h3>User accounts</h3><div class="table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Status</th><th></th></tr></thead><tbody>${users.map(u => u.role === 'admin' ? `<tr><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td>Administrator</td><td>Active</td><td class="muted">Protected</td></tr>` :
    `<tr data-uid="${esc(u.id)}"><td>${esc(u.name)}</td><td>${esc(u.email)}</td><td><select aria-label="Role for ${esc(u.name)}" name="role">${roles.map(([k, l]) => `<option value="${k}" ${u.role === k ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></td><td><label><input type="checkbox" name="active" ${u.active ? 'checked' : ''}> Active</label></td><td><button class="btn sm primary" data-act="saveUser">Save</button></td></tr>`).join('')}</tbody></table></div></section><br>
  <section class="card"><h3>Create user</h3><form id="newUser" class="grid4"><label>Name<input name="name" required minlength="2"></label><label>Email<input name="email" type="email" required></label><label>Temporary password<input name="password" type="password" required minlength="10" autocomplete="new-password"></label><label>Role<select name="role">${roles.map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join('')}</select></label><div class="row"><button class="btn primary" type="submit">Create user</button><span id="newUserMsg" class="form-msg"></span></div></form></section><br>
  <details class="card"><summary>Audit log (latest ${audit.length})</summary><div class="table-wrap"><table><thead><tr><th>When</th><th>Incident</th><th>Who</th><th>Event</th><th>Detail</th></tr></thead><tbody>${audit.map(a => `<tr><td>${fdt(a.at)}</td><td>${a.ticket_id === '-' ? '—' : `<a href="#/incident/${esc(a.ticket_id)}">${esc(a.ticket_id)}</a>`}</td><td>${esc(a.actor_name || 'System')}<span class="sub">${esc(a.actor_role)}</span></td><td>${esc(a.event)}</td><td>${esc(a.detail)}</td></tr>`).join('')}</tbody></table></div></details>`);
  m.onclick = async e => {
    const t = e.target.closest('[data-act=saveUser]'); if (!t) return;
    const tr = t.closest('tr');
    try { await api('/api/admin/users/' + tr.dataset.uid, {method: 'PATCH', json: {role: $('[name=role]', tr).value, active: $('[name=active]', tr).checked}}); toast('User updated.', 'ok'); }
    catch (err) { toast(err.message, 'err'); }
  };
  $('#newUser').onsubmit = async e => {
    e.preventDefault(); const msg = $('#newUserMsg');
    try { await api('/api/admin/users', {json: Object.fromEntries(new FormData(e.target))}); toast('User created.', 'ok'); viewAdmin(); }
    catch (err) { msg.className = 'form-msg err'; msg.textContent = err.message; }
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
  try { state.meta = await api('/api/meta'); } catch { /* shown below */ }
  try { const d = await api('/api/auth/me'); enter(d.user); } catch { showAuth('login'); }
})();
