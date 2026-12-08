// Haltkey frontend: renders server state from the Python API and sends actions back.
// No simulation runs here; the backend owns the clock, physiology, devices and lock rules.
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pc = v => v == null ? '—' : Number(v).toFixed(3) + '%';
let S = null, H = null, sel = null, busy = false;
// Polling may replace a focused control. Keep its identity and restore focus.
const rendered = new WeakMap();
function setHTML(el, markup) {
  if (rendered.get(el) === markup) return;
  const active = document.activeElement;
  const keys = ['data-act', 'data-v', 'data-id', 'data-monitor-id'];
  const identity = el.contains(active) ? keys.filter(k => active.hasAttribute(k)).map(k => [k, active.getAttribute(k)]) : [];
  el.innerHTML = markup;
  rendered.set(el, markup);
  if (identity.length) {
    const replacement = [...el.querySelectorAll('[data-act], [data-id], [data-monitor-id]')]
      .find(node => identity.every(([key, value]) => node.getAttribute(key) === value));
    if (replacement && !replacement.disabled) replacement.focus({preventScroll: true});
  }
}
const hm = m => { const x = (((S ? S.start_minute : 1200) + Math.floor(m)) % 1440 + 1440) % 1440;
  return String(Math.floor(x / 60)).padStart(2, '0') + ':' + String(x % 60).padStart(2, '0'); };

async function api(path, body) {
  const r = await fetch('/api' + path, body === undefined ? {} :
    { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Request failed');
  return j;
}

const ST = {monitoring:['Car available at checkout','ok','Monitoring'], locked:['Car locked','bad','Locked'],
  voided:['Session voided','bad','Tamper'], released:['Car released','ok','Released'], ride:['Ride home booked','neu','Safe ride'],
  driver:['Designated driver','neu','Driver'], overnight:['Parked overnight','neu','Overnight']};
const lim = () => S.limit;
const guest = () => S.guests.find(g => g.id === sel) || S.guests[0];
function band(v) { const L = lim(); return v == null ? ['No contact','bad'] : v < L * .4 ? ['Clear','ok'] : v < L ? ['Caution','warn'] : ['Over limit','bad']; }

function normalizeGuest(g) {
  // Older demo servers implicitly sensed whenever the bracelet had skin contact.
  const supported = typeof g.sensor_sensed === 'boolean' && typeof g.sweat_detected === 'boolean';
  const sweat = g.sweat_detected ?? true;
  const sensed = g.sensor_sensed ?? (g.skin_contact && sweat && !g.kiosk.returned);
  return {...g, sweat_detected: sweat, sensor_sensed: sensed,
    reading_paused: g.reading_paused ?? (!sensed && !g.kiosk.returned),
    sensor_controls_available: supported};
}

function renderPhone() {
  const g = guest(), [t, c] = ST[g.status], v = g.reading, [bn, bc] = band(v), k = g.kiosk, L = lim();
  const pos = v == null ? 0 : Math.min(100, v / (L * 1.5) * 100);
  const stuck = ['locked','voided'].includes(g.status) || (k.breath_pct != null && k.breath_pct >= L && g.status === 'monitoring');
  const sub = {monitoring:'Return your bracelet at the kiosk and pass a breath test to collect it.',
    locked:`${g.why}. Your car stays safe here. Choose a way home below, or retest at the kiosk later.`,
    voided:'The bracelet clasp was broken. Staff will run a witnessed breath test before release.',
    released:`${g.release_msg} at ${hm(g.released_at)}. Drive safe.`,
    ride:`Driver arriving ${g.ride_eta > S.t ? 'in ' + (g.ride_eta - S.t) + ' min' : 'now'}. Your car stays in custody; collect it tomorrow from 07:00 with a sober reading.`,
    driver:'Your nominated driver must pass the kiosk breath test to collect the keys.',
    overnight:'Car parked overnight. Collect from 07:00 with a sober reading.'}[g.status];
  setHTML($('phone'), `<div class="row small mut"><span>${esc(S.venue)}</span><span>${hm(S.t)}</span></div>
  <div><div class="small mut">Hi ${esc(g.name.split(' ')[0])}</div><h3 style="font-size:20px">${esc(g.plate)}</h3></div>
  <div class="car ${c}"><div class="small" style="font-weight:600">${esc(g.access_label)}${g.slot ? ' · slot ' + esc(g.slot) : ''}</div><div class="big">${t}</div><div class="small">${esc(sub)}</div></div>
  <div class="card"><div class="row"><b>Bracelet</b><span class="small ${k.returned ? 'mut' : g.sensor_sensed ? 'ok' : 'warn'}">${k.returned ? 'Returned' : g.skin_contact ? (g.sensor_sensed ? 'Skin contact OK · Sensor ready' : 'Skin contact OK · Sensor not ready') : g.bracelet === 'broken' ? 'Clasp broken' : 'Readings paused'}</span></div>
    ${k.returned ? '' : `<div class="gauge"><i style="left:calc(${pos}% - 2px)"></i></div><div class="row small"><span class="${g.reading_paused ? 'warn' : bc}">${g.reading_paused ? 'Paused' : bn}</span><span class="mut">${g.reading_paused ? 'Last reading ' + pc(v) + (g.reading_at == null ? '' : ' at ' + hm(g.reading_at)) : 'Updates every minute'}</span></div>`}</div>
  ${!k.returned && ['monitoring','locked'].includes(g.status) && g.bracelet !== 'broken' ? `<div class="acts"><p class="small mut">${g.bracelet === 'removed' ? 'Bracelet off. Last reading is held; no measurements are taken during this break.' : !g.sensor_sensed ? 'Sensor not ready. Check the bracelet fit; readings stay paused until wear detection and sensor checks pass.' : 'Need a short break? You can remove the bracelet and wear it again.'} Vehicle access stays in custody until checkout.</p><button class="btn" data-act="${g.bracelet === 'removed' ? 'wear' : 'tamper'}" ${g.bracelet === 'removed' ? '' : 'data-v="remove"'}>${g.bracelet === 'removed' ? 'Wear bracelet again' : 'Take a bracelet break'}</button></div>` : ''}
  <div class="card small"><div class="row"><span class="mut">Checked in</span><span>${hm(g.check_in)}</span></div><div class="row"><span class="mut">Drinks recorded by venue</span><span>${g.drinks_served}</span></div><p class="small mut">Venue log, not a bracelet measurement.</p></div>
  ${stuck ? `<div class="acts"><b class="small mut">Get home safely</b>
   <button class="btn on" data-act="alt" data-v="ride">Book a ride home</button><button class="btn" data-act="alt" data-v="driver">Hand keys to a designated driver</button><button class="btn" data-act="alt" data-v="overnight">Park overnight</button></div>` : ''}`);
}

function renderSim() {
  const g = guest(), live = !g.kiosk.returned && g.status !== 'released', on = g.skin_contact && !g.kiosk.returned;
  setHTML($('simbar'), `<span class="small mut" style="width:100%">Simulate for ${esc(g.name)}</span>` +
    Object.entries(S.drinks).map(([k, d]) => `<button class="btn" data-act="drink" data-v="${k}" ${live ? '' : 'disabled'}>+ ${esc(d.label)}</button>`).join('') +
    `<button class="btn hot" data-act="tamper" data-v="remove" ${on ? '' : 'disabled'}>Remove bracelet</button><button class="btn" data-act="wear" ${live && ['monitoring','locked'].includes(g.status) && g.bracelet === 'removed' ? '' : 'disabled'}>Wear again</button><button class="btn hot" data-act="tamper" data-v="break" ${on ? '' : 'disabled'}>Break clasp</button><button class="btn" data-act="signal" data-v="${g.sweat_detected ? 'off' : 'on'}" ${live && ['monitoring','locked'].includes(g.status) && g.bracelet !== 'broken' && g.sensor_controls_available !== false ? '' : 'disabled'} title="${g.sensor_controls_available === false ? 'Restart the server to enable this demo action' : 'Simulated sensor input'}">${g.sweat_detected ? 'Simulate holding bracelet' : 'Wear correctly'}</button>`);
}

function renderKiosk() {
  const g = guest(), L = lim(), k = g.kiosk, done = g.status === 'released';
  $('kWho').textContent = `${g.name} · ${g.plate}`;
  const b = k.breath_pct, pass = b != null && b < L, canBlow = ['monitoring','locked','voided'].includes(g.status);
  const s1 = `<div class="step ${k.returned ? (k.damaged ? 'fail' : 'done') : ''}"><span class="n">1 · Return bracelet</span>
    ${k.returned ? `<b class="${k.damaged ? 'bad' : 'ok'}">${k.damaged ? 'Bracelet clasp damaged' : 'Intact, session closed'}</b>` : `<span class="small mut">Scan the bracelet to close the monitoring session.</span><button class="btn on" data-act="return">Scan bracelet</button>`}</div>`;
  const s2 = `<div class="step ${b == null ? '' : pass ? 'done' : 'fail'}"><span class="n">2 · Breath test</span>
    ${b != null ? `<div class="read ${pass ? 'ok' : 'bad'}">${pc(b)}</div><span class="small mut">${k.breath_ug} µg/100ml breath · at ${hm(k.breath_t)}</span>` : ''}
    ${canBlow ? `<button class="btn ${k.returned ? 'on' : ''}" data-act="breath" ${k.returned ? '' : 'disabled'}>${g.status === 'voided' ? 'Staff-witnessed test' : b != null ? 'Retest' : 'Blow now'}</button>` : ''}
    ${b != null && !pass && canBlow ? `<span class="small warn">Over ${pc(L)}. Estimated ${g.retest_in_min} min until retest could pass.</span>` : ''}</div>`;
  const s3 = `<div class="step ${done ? 'done' : ''}"><span class="n">3 · Release vehicle</span>
    ${done ? `<b class="ok">${esc(g.release_msg)}</b><span class="small mut">${g.released_to_driver ? 'Released to designated driver' : 'Released to guest'} at ${hm(g.released_at)}</span>` :
    g.status === 'driver' ? `<span class="small mut">Designated driver must blow under the limit.</span><button class="btn on" data-act="drvtest">Driver breath test</button>` :
    `<span class="small mut">${['ride','overnight'].includes(g.status) ? 'Held in custody until tomorrow.' : 'Unlocks automatically after steps 1 and 2 pass.'}</span>`}</div>`;
  setHTML($('kiosk'), s1 + s2 + s3);
}

function renderConsole() {
  const k = S.kpis;
  setHTML($('kpis'), [['Active sessions',k.active,''],['Cars locked',k.locked,'bad'],['Tamper alerts',k.tamper,'bad'],['Safe rides home',k.safe_rides,'ok'],['Released sober',k.released,'ok']]
    .map(([l, v, cl]) => `<div class="kpi"><div class="small mut">${l}</div><div class="v ${v ? cl : ''}">${v}</div></div>`).join(''));
  setHTML($('rows'), S.guests.map(g => { const [, bc] = band(g.reading), [, cc, lab] = ST[g.status];
    const tr = g.reading_paused ? (g.skin_contact ? 'Paused · sensor not ready' : 'Paused · bracelet off') : g.kiosk.returned || g.reading == null ? '—' : g.slope > .0002 ? '↑ rising' : g.slope < -.0002 ? '↓ falling' : '→ steady';
    return `<tr class="${g.id === sel ? 'sel' : ''}" data-id="${g.id}" tabindex="0" aria-current="${g.id === sel}" aria-label="View ${esc(g.name)}${g.id === sel ? ' (selected)' : ''}"><td data-l="Guest"><b>${esc(g.name)}</b></td><td data-l="Car">${esc(g.plate)}</td><td data-l="Access">${esc(g.access_label)}${g.slot ? ' ' + esc(g.slot) : ''}</td>
    <td class="num ${g.kiosk.returned ? 'mut' : bc}" data-l="Bracelet">${g.kiosk.returned ? 'returned' : g.reading_paused ? pc(g.reading) + ' (last)' : pc(g.reading)}</td><td data-l="Trend" class="mut">${tr}</td><td data-l="Status"><span class="chip ${cc}">${lab}</span></td></tr>`; }).join(''));
  setHTML($('log'), S.events.map(e => `<li class="${esc(e.level)}"><span class="mut">${hm(e.t)}</span><span>${e.who ? `<b>${esc(e.who)}</b> · ` : ''}${esc(e.msg)}</span></li>`).join(''));
}

function renderMonitoring() {
  if (!S) return;
  const query = $('monitorSearch').value.trim().toLowerCase();
  const status = $('monitorFilter').value;
  const patrons = S.guests.filter(g => (!status || g.status === status) &&
    `${g.name} ${g.plate}`.toLowerCase().includes(query));
  $('monitorCount').textContent = `${patrons.length} of ${S.guests.length} patrons`;
  $('monitorUpdated').textContent = `Simulation time ${hm(S.t)}`;
  setHTML($('monitorRows'), patrons.map(g => {
    const [, color, label] = ST[g.status];
    const activity = g.status === 'released' ? (g.released_to_driver ? 'Vehicle released to designated driver' : 'Vehicle released after breath test') :
      g.status === 'ride' ? 'Ride home arranged; vehicle held overnight' :
      g.status === 'driver' ? 'Awaiting designated driver breath test' :
      g.status === 'overnight' ? 'Vehicle held for overnight parking' :
      g.kiosk.returned ? (g.kiosk.breath_pct == null ? 'Bracelet returned; awaiting breath test' : 'Breath test failed; awaiting retest or alternative') :
      g.status === 'voided' ? 'Bracelet clasp broken; staff review required' :
      g.reading_paused ? (g.skin_contact ? 'Sensor not ready; readings paused, vehicle in custody' : 'Bracelet break; last reading held, vehicle in custody') :
      g.status === 'locked' ? (g.why || 'Vehicle release blocked') : 'Bracelet monitoring active; vehicle in custody';
    const contact = g.kiosk.returned ? 'Returned' : g.reading_paused ? pc(g.reading) + ' (last reading)' : pc(g.reading);
    const trend = g.reading_paused ? (g.skin_contact ? 'Paused · sensor not ready' : 'Paused · bracelet off') : g.kiosk.returned || g.reading == null ? '' : g.slope > .0002 ? 'Rising' : g.slope < -.0002 ? 'Falling' : 'Steady';
    return `<tr><td data-l="Patron / vehicle"><b>${esc(g.name)}</b><div class="small mut">${esc(g.plate)} · checked in ${hm(g.check_in)}</div></td>
      <td data-l="Bracelet">${esc(contact)}<div class="small mut">${trend}</div></td><td data-l="Venue-recorded drinks">${g.drinks_served}</td>
      <td data-l="Status"><span class="chip ${color}">${label}</span></td><td class="activity" data-l="Activity">${esc(activity)}</td>
      <td data-l="Details"><button class="btn" data-monitor-id="${g.id}" aria-label="View ${esc(g.name)} in Operations">View patron</button></td></tr>`;
  }).join('') || '<tr><td colspan="6" class="mut">No patrons match your search.</td></tr>');
  setHTML($('monitorLog'), S.events.map(e => `<li class="${esc(e.level)}"><span class="mut">${hm(e.t)}</span><span>${e.who ? `<b>${esc(e.who)}</b> · ` : ''}${esc(e.msg)}</span></li>`).join('') || '<li>No recorded activity yet.</li>');
}

const ch = $('chart');
function drawChart() {
  if (!S || !H) return; const g = guest(), W = ch.clientWidth, Ht = ch.clientHeight; if (!W) return;
  $('chTitle').textContent = `${g.name}: bracelet vs. true BAC`;
  $('chNow').textContent = g.true_bac != null ? `True ${pc(g.true_bac)} · bracelet ${pc(g.reading)}${g.reading_paused ? ' (last reading; paused)' : ''}` : '';
  const pts = H.points, L = lim(), x0 = H.check_in, x1 = Math.max(H.t, x0 + 120), ym = Math.max(L * 1.5, ...pts.map(p => p[1])) * 1.1;
  const p = {l:52, r:24, t:10, b:28}, X = t => p.l + (t - x0) / (x1 - x0) * (W - p.l - p.r), Y = v => Ht - p.b - v / ym * (Ht - p.t - p.b);
  const path = i => { let d = '', pen = false; for (const q of pts) { if (q[i] == null) { pen = false; continue; } d += (pen ? 'L' : 'M') + X(q[0]).toFixed(1) + ',' + Y(q[i]).toFixed(1); pen = true; } return d; };
  const step = W < 520 ? 60 : 30; let ax = '';
  for (let t = Math.ceil(x0 / step) * step; t <= x1; t += step) ax += `<line x1="${X(t)}" x2="${X(t)}" y1="${p.t}" y2="${Ht - p.b}" stroke="var(--line)"/><text x="${X(t)}" y="${Ht - 8}" fill="var(--mut)" font-size="12" text-anchor="middle">${hm(t)}</text>`;
  for (let v = 0; v <= ym; v += .04) ax += `<text x="${p.l - 8}" y="${Y(v) + 4}" fill="var(--mut)" font-size="12" text-anchor="end">${v.toFixed(2)}%</text>`;
  ch.innerHTML = `${ax}<line x1="${p.l}" x2="${W - p.r}" y1="${Y(L)}" y2="${Y(L)}" stroke="var(--coral)" stroke-width="2"/>
   <text x="${W - p.r - 4}" y="${Y(L) - 6}" fill="var(--coral)" font-size="12" text-anchor="end">limit ${L}%</text>
   <path d="${path(1)}" fill="none" stroke="var(--ink)" stroke-width="2" stroke-dasharray="5 4"/>
   <path d="${path(2)}" fill="none" stroke="var(--teal)" stroke-width="3" stroke-linejoin="round"/>
   <line x1="${X(H.t)}" x2="${X(H.t)}" y1="${p.t}" y2="${Ht - p.b}" stroke="var(--ink)" stroke-opacity=".35"/>`;
}
const ro = new ResizeObserver(drawChart); ro.observe(ch);

function renderSpeeds() { setHTML($('speeds'), [[0,'Pause'],[10,'10×'],[60,'60×'],[300,'300×']].map(([v, l]) => `<button class="btn ${S.speed === v ? 'on' : ''}" data-act="speed" data-v="${v}" aria-pressed="${S.speed === v}">${l}</button>`).join('')); }
function render() {
  if (!S) return; if (!S.guests.some(g => g.id === sel)) sel = S.guests[0]?.id;
  setHTML($('demoGuest'), S.guests.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join(''));
  $('demoGuest').value = String(sel);
  $('clock').textContent = hm(S.t); $('limit').value = String(S.limit); $('pred').checked = S.predictive;
  renderSpeeds(); renderPhone(); renderSim(); renderKiosk(); renderConsole(); renderMonitoring(); drawChart();
}
function toast(msg) { const el = $('err'); el.textContent = msg; el.hidden = !msg; }

async function refresh() {
  try { S = await api('/state'); S.guests = S.guests.map(normalizeGuest); if (!S.guests.some(g => g.id === sel)) sel = S.guests[0]?.id;
    H = sel ? await api(`/guests/${sel}/history`) : null; render(); toast(''); }
  catch (e) { toast('Cannot reach the Haltkey server. Is `python -m haltkey` running?'); }
}

async function act(a, v) {
  if (busy) return; busy = true;
  const g = guest(), G = `/guests/${g.id}`;
  try {
    if (a === 'speed') await api('/clock', {speed: +v});
    if (a === 'skip') await api('/clock/skip', {minutes: 30});
    if (a === 'reset') await api('/reset', {});
    if (a === 'drink') await api(G + '/drinks', {kind: v});
    if (a === 'signal') await api(G + '/bracelet/signal', {sensed: v === 'on'});
    if (a === 'wear') await api(G + '/bracelet/wear', {});
    if (a === 'tamper') await api(G + '/tamper', {kind: v});
    if (a === 'return') await api(G + '/kiosk/return', {});
    if (a === 'breath') await api(G + '/kiosk/breath', {});
    if (a === 'drvtest') await api(G + '/kiosk/driver-test', {});
    if (a === 'alt') await api(G + '/alternative', {choice: v});
    await refresh();
  } catch (e) { toast(e.message); }
  busy = false;
}
document.addEventListener('click', e => { const b = e.target.closest('[data-act]'); if (b && !b.disabled) act(b.dataset.act, b.dataset.v); });
const pickRow = e => { const r = e.target.closest('tr[data-id]'); if (r) { sel = +r.dataset.id; refresh(); } };
$('rows').addEventListener('click', pickRow); $('rows').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickRow(e); } });
$('limit').addEventListener('change', async () => { try { await api('/settings', {limit: +$('limit').value}); refresh(); } catch (e) { toast(e.message); } });
$('pred').addEventListener('change', async () => { try { await api('/settings', {predictive: $('pred').checked}); refresh(); } catch (e) { toast(e.message); } });
$('ci').addEventListener('submit', async e => { e.preventDefault();
  try { const r = await api('/guests', {name: $('ciName').value.trim(), weight_kg: +$('ciW').value || 70, sex: $('ciS').value, access: $('ciA').value});
    sel = r.id; $('ciName').value = ''; refresh(); } catch (err) { toast(err.message); } });

function selectAudience(audience) {
  document.body.dataset.audience = audience;
  $('audience-guest').setAttribute('aria-pressed', String(audience === 'guest'));
  $('audience-security').setAttribute('aria-pressed', String(audience === 'security'));
  $('audienceTitle').textContent = audience === 'guest' ? 'Guest app' : 'Security view';
  $('audienceDescription').textContent = audience === 'guest' ?
    'The patron’s view of their bracelet, vehicle access and journey home.' :
    'Monitor alcohol trends, review alerts and manage vehicle release.';
  selectView($('tab-operations'));
}
$('audience-guest').addEventListener('click', () => selectAudience('guest'));
$('audience-security').addEventListener('click', () => selectAudience('security'));
$('demoGuest').addEventListener('change', () => {
  sel = +$('demoGuest').value;
  H = null;
  if (S) render();
  refresh();
});

const viewTabs = [...document.querySelectorAll('.view-tab')];
function selectView(tab) {
  for (const item of viewTabs) {
    const selected = item === tab;
    item.setAttribute('aria-selected', String(selected));
    item.tabIndex = selected ? 0 : -1;
    $(item.getAttribute('aria-controls')).hidden = !selected;
  }
  $('simControls').hidden = tab.id !== 'tab-operations';
  document.querySelector('.skip-link').href = '#' + (tab.id === 'tab-operations' ? 'workspace' : tab.getAttribute('aria-controls'));
  drawChart();
}
for (const tab of viewTabs) {
  tab.addEventListener('click', () => selectView(tab));
  tab.addEventListener('keydown', e => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
    e.preventDefault();
    const index = viewTabs.indexOf(tab);
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? viewTabs.length - 1 :
      (index + (e.key === 'ArrowRight' ? 1 : -1) + viewTabs.length) % viewTabs.length;
    selectView(viewTabs[next]);
    viewTabs[next].focus();
  });
}

$('monitorSearch').addEventListener('input', renderMonitoring);
$('monitorFilter').addEventListener('change', renderMonitoring);
$('monitorRows').addEventListener('click', e => {
  const button = e.target.closest('[data-monitor-id]');
  if (!button) return;
  sel = +button.dataset.monitorId;
  H = null;
  render();
  selectView($('tab-operations'));
  $('tab-operations').focus();
  refresh();
});

refresh(); setInterval(() => { if (!busy) refresh(); }, 500);
}
