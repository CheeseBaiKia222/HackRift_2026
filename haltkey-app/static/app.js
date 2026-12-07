// Haltkey frontend: renders server state from the Python API and sends actions back.
// No simulation runs here; the backend owns the clock, physiology, devices and lock rules.
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pc = v => v == null ? '—' : Number(v).toFixed(3) + '%';
let S = null, H = null, sel = null, busy = false, driverBac = '0';
const fcOf = g => g.kiosk.forecast || g.forecast;
const pct = r => r == null ? '—' : r > .99 ? '>99%' : r < .01 ? '<1%' : Math.round(r * 100) + '%';
const wait = m => m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
const collectable = g => ['ride','overnight'].includes(g.status) && S.t >= g.collect_from;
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

function renderPhone() {
  const g = guest(), [t, c] = ST[g.status], v = g.reading, k = g.kiosk, L = lim();
  const [bn, bc] = g.status === 'locked' && v != null && v < L ? ['Skin reading is behind your real level','warn'] : band(v);
  const pos = v == null ? 0 : Math.min(100, v / (L * 1.5) * 100);
  const stuck = ['locked','voided'].includes(g.status) ;
  const sub = {monitoring:'Return your bracelet at the kiosk and pass a breath test to collect it.',
    locked:`${g.why}. Your car stays safe here. Choose a way home below, or retest at the kiosk later.`,
    voided:'The bracelet left your wrist before checkout. Staff will run a witnessed breath test before release.',
    released:`${g.release_msg} at ${hm(g.released_at)}. Drive safe.`,
    ride: collectable(g) ? 'Your car is ready to collect. Return your bracelet if you still have it, then take a breath test at the kiosk.' : `Driver arriving ${g.ride_eta > S.t ? 'in ' + (g.ride_eta - S.t) + ' min' : 'now'}. Your car stays in custody; collect it tomorrow from 07:00 with a sober reading.`,
    driver:'Your nominated driver must pass the kiosk breath test to collect the keys.',
    overnight: collectable(g) ? 'Your car is ready to collect. Return your bracelet if you still have it, then take a breath test at the kiosk.' : 'Car parked overnight. Collect from 07:00 with a sober reading.'}[g.status];
  $('phone').innerHTML = `<div class="row small mut"><span>${esc(S.venue)}</span><span>${hm(S.t)}</span></div>
  <div><div class="small mut">Hi ${esc(g.name.split(' ')[0])}</div><h3 style="font-size:20px">${esc(g.plate)}</h3></div>
  <div class="car ${c}"><div class="small" style="font-weight:600">${esc(g.access_label)}${g.slot ? ' · slot ' + esc(g.slot) : ''}</div><div class="big">${t}</div><div class="small">${esc(sub)}</div></div>
  <div class="card"><div class="row"><b>Bracelet</b><span class="small ${k.returned ? 'mut' : g.skin_contact ? 'ok' : 'bad'}">${k.returned ? 'Returned' : g.skin_contact ? 'Skin contact OK' : 'No skin contact'}</span></div>
    ${k.returned ? '' : `<div class="gauge"><i style="left:calc(${pos}% - 2px)"></i></div><div class="row small"><span class="${bc}">${bn}</span><span class="mut">Updates every minute</span></div>`}</div>
  <div class="card small"><div class="row"><span class="mut">Checked in</span><span>${hm(g.check_in)}</span></div><div class="row"><span class="mut">Drinks served (venue POS)</span><span>${g.drinks_served}</span></div></div>
  ${stuck ? `<div class="acts"><b class="small mut">Get home safely</b>
   <button class="btn on" data-act="alt" data-v="ride">Book a ride home</button><button class="btn" data-act="alt" data-v="driver">Hand keys to a designated driver</button><button class="btn" data-act="alt" data-v="overnight">Park overnight</button></div>` : ''}`;
}

function renderSim() {
  const g = guest(), live = !g.kiosk.returned && g.status !== 'released', on = g.skin_contact && !g.kiosk.returned;
  $('simbar').innerHTML = `<span class="small mut" style="width:100%">Simulate for ${esc(g.name)}</span>` +
    Object.entries(S.drinks).map(([k, d]) => `<button class="btn" data-act="drink" data-v="${k}" ${live ? '' : 'disabled'}>+ ${esc(d.label)}</button>`).join('') +
    `<button class="btn" data-act="friend" data-v="beer" ${live ? '' : 'disabled'}>+ Friend's beer (not recorded)</button><button class="btn hot" data-act="tamper" data-v="remove" ${on ? '' : 'disabled'}>Remove bracelet</button><button class="btn hot" data-act="tamper" data-v="break" ${on ? '' : 'disabled'}>Break clasp</button>`;
}

function renderKiosk() {
  const g = guest(), L = lim(), k = g.kiosk, done = g.status === 'released';
  $('kWho').textContent = `${g.name} · ${g.plate}`;
  const b = k.breath_pct, pass = k.breath_ok, canBlow = ['monitoring','locked','voided'].includes(g.status) || collectable(g), f = k.forecast;
  const s1 = `<div class="step ${k.returned ? (k.damaged ? 'fail' : 'done') : ''}"><span class="n">1 · Return bracelet</span>
    ${k.returned ? `<b class="${k.damaged ? 'bad' : 'ok'}">${k.damaged ? 'Bracelet damaged or off-wrist' : 'Intact, session closed'}</b>` : `<span class="small mut">Scan the bracelet to close the monitoring session.</span><button class="btn on" data-act="return">Scan bracelet</button>`}</div>`;
  const s2 = `<div class="step ${b == null ? '' : pass ? 'done' : 'fail'}"><span class="n">2 · Breath test</span>
    ${b != null ? `<div class="read ${pass ? 'ok' : 'bad'}">${pc(b)}</div><span class="small mut">${k.breath_ug} µg/100ml breath · at ${hm(k.breath_t)}</span>` : ''}
    ${canBlow ? `<button class="btn ${k.returned ? 'on' : ''}" data-act="breath" ${k.returned ? '' : 'disabled'}>${g.status === 'voided' ? 'Staff-witnessed test' : b != null ? 'Retest' : 'Blow now'}</button>` : ''}
    ${b != null ? `<span class="small ${pass ? 'ok' : 'bad'}">${pass ? 'Under' : 'Over'} the limit right now.</span>` : ''}</div>`;
  const risky = f && f.risk >= S.release_max_risk;
  const sAi = `<div class="step ${!f ? '' : risky ? 'fail' : 'done'}"><span class="n">3 · AI forecast, next 60 min</span>
    ${!f ? '<span class="small mut">Runs with the breath test. Checks whether the guest will still be under the limit on the road.</span>' :
    `<div class="read ${risky ? 'bad' : 'ok'}">${pct(f.risk)}</div><span class="small">chance of being over ${pc(L)}. Expected peak ${pc(f.peak)}.</span>
     ${k.held ? '<span class="small warn">A breath test alone would have released this car.</span>' : done && risky && !g.released_to_driver ? '<span class="small bad">The AI would have held this car. It is switched off.</span>' : ''}`}
    ${g.retest_in_min != null && canBlow ? `<span class="small mut">${g.retest_in_min ? `Retest likely to pass in about ${wait(g.retest_in_min)}.` : 'Ready for a retest.'}</span>` : ''}</div>`;
  const s3 = `<div class="step ${done ? 'done' : ''}"><span class="n">4 · Release vehicle</span>
    ${done ? `<b class="ok">${esc(g.release_msg)}</b><span class="small mut">${g.released_to_driver ? 'Released to designated driver' : 'Released to guest'} at ${hm(g.released_at)}</span>` :
    g.status === 'driver' ? `<span class="small mut">The driver has no bracelet history to forecast from, so they must blow under ${pc(S.driver_limit)}.</span><label class="small mut">Simulated driver <select id="drv">${[['0','Sober'],['0.04','Had two drinks (0.04%)'],['0.1','Over the limit (0.10%)']].map(([v, l]) => `<option value="${v}" ${v === driverBac ? 'selected' : ''}>${l}</option>`).join('')}</select></label><button class="btn on" data-act="drvtest">Driver breath test</button>` :
    `<span class="small mut">${['ride','overnight'].includes(g.status) && !collectable(g) ? 'Held in custody until 07:00.' : 'Unlocks automatically when steps 1 to 3 pass.'}</span>${['ride','overnight'].includes(g.status) && !collectable(g) ? '<button class="btn" data-act="morning">Skip to 07:00</button>' : ''}`}</div>`;
  if (document.activeElement?.id !== 'drv') $('kiosk').innerHTML = s1 + s2 + sAi + s3;   // keep an open dropdown open
}

function renderConsole() {
  const k = S.kpis;
  $('kpis').innerHTML = [['Active sessions',k.active,''],['Cars locked',k.locked,'bad'],['Tamper alerts',k.tamper,'bad'],['Safe rides home',k.safe_rides,'ok'],['Released sober',k.released,'ok']]
    .map(([l, v, cl]) => `<div class="kpi"><div class="small mut">${l}</div><div class="v ${v ? cl : ''}">${v}</div></div>`).join('');
  $('rows').innerHTML = S.guests.map(g => { const [, bc] = band(g.reading), [, cc, lab] = ST[g.status];
    const tr = g.kiosk.returned || g.reading == null ? '—' : g.slope > .0002 ? '↑ rising' : g.slope < -.0002 ? '↓ falling' : '→ steady';
    return `<tr class="${g.id === sel ? 'sel' : ''}" data-id="${g.id}" tabindex="0"><td data-l="Guest"><b>${esc(g.name)}</b></td><td data-l="Car">${esc(g.plate)}</td><td data-l="Access">${esc(g.access_label)}${g.slot ? ' ' + esc(g.slot) : ''}</td>
    <td class="num ${g.kiosk.returned ? 'mut' : bc}" data-l="Bracelet">${g.kiosk.returned ? 'returned' : pc(g.reading)}</td><td data-l="Trend" class="mut">${tr}</td><td class="num" data-l="AI risk">${g.status === 'released' ? '—' : pct(fcOf(g)?.risk)}</td><td data-l="Status"><span class="chip ${cc}">${lab}</span></td></tr>`; }).join('');
  $('log').innerHTML = S.events.map(e => `<li class="${esc(e.level)}"><span class="mut">${hm(e.t)}</span><span>${e.who ? `<b>${esc(e.who)}</b> · ` : ''}${esc(e.msg)}</span></li>`).join('');
}

function renderMonitoring() {
  if (!S) return;
  const query = $('monitorSearch').value.trim().toLowerCase();
  const status = $('monitorFilter').value;
  const patrons = S.guests.filter(g => (!status || g.status === status) &&
    `${g.name} ${g.plate}`.toLowerCase().includes(query));
  $('monitorCount').textContent = `${patrons.length} of ${S.guests.length} patrons`;
  $('monitorUpdated').textContent = `Simulation time ${hm(S.t)}`;
  $('monitorRows').innerHTML = patrons.map(g => {
    const [, color, label] = ST[g.status];
    const activity = g.status === 'released' ? (g.released_to_driver ? 'Vehicle released to designated driver' : 'Vehicle released after breath test') :
      g.status === 'ride' ? 'Ride home arranged; vehicle held overnight' :
      g.status === 'driver' ? 'Awaiting designated driver breath test' :
      g.status === 'overnight' ? 'Vehicle held for overnight parking' :
      g.kiosk.returned ? (g.kiosk.breath_pct == null ? 'Bracelet returned; awaiting breath test' : g.kiosk.held ? 'Passed breath test but held by AI forecast' : 'Breath test failed; awaiting retest or alternative') :
      g.status === 'voided' ? 'Bracelet tampered with; staff review required' :
      g.status === 'locked' ? (g.why || 'Vehicle release blocked') : 'Bracelet monitoring active; vehicle in custody';
    const contact = g.kiosk.returned ? 'Returned' : !g.skin_contact ? 'No skin contact' : pc(g.reading);
    const trend = g.kiosk.returned || g.reading == null ? '' : g.slope > .0002 ? 'Rising' : g.slope < -.0002 ? 'Falling' : 'Steady';
    return `<tr><td><b>${esc(g.name)}</b><div class="small mut">${esc(g.plate)} · checked in ${hm(g.check_in)}</div></td>
      <td>${esc(contact)}<div class="small mut">${trend}</div></td><td>${g.drinks_served}</td>
      <td><span class="chip ${color}">${label}</span></td><td class="activity">${esc(activity)}</td>
      <td><button class="btn" data-monitor-id="${g.id}" aria-label="View ${esc(g.name)} in Operations">View patron</button></td></tr>`;
  }).join('') || '<tr><td colspan="6" class="mut">No patrons match your search.</td></tr>';
  $('monitorLog').innerHTML = S.events.map(e => `<li class="${esc(e.level)}"><span class="mut">${hm(e.t)}</span><span>${e.who ? `<b>${esc(e.who)}</b> · ` : ''}${esc(e.msg)}</span></li>`).join('') || '<li>No recorded activity yet.</li>';
}

const ch = $('chart');
function drawChart() {
  if (!S || !H) return; const g = guest(), W = ch.clientWidth, Ht = ch.clientHeight; if (!W) return;
  $('chTitle').textContent = `${g.name}: bracelet vs. true BAC`;
  $('chNow').textContent = g.true_bac != null ? `True ${pc(g.true_bac)} · bracelet ${pc(g.reading)}` : '';
  const pts = H.points, L = lim(), x0 = H.check_in, f = fcOf(g), x1 = Math.max(H.t, x0 + 120, f ? f.t + 60 : 0),
    ym = Math.max(L * 1.5, ...pts.map(p => p[1]), ...(f ? f.curve.map((v, i) => v + f.spread[i]) : [])) * 1.1;
  const p = {l:52, r:12, t:10, b:28}, X = t => p.l + (t - x0) / (x1 - x0) * (W - p.l - p.r), Y = v => Ht - p.b - v / ym * (Ht - p.t - p.b);
  const path = i => { let d = '', pen = false; for (const q of pts) { if (q[i] == null) { pen = false; continue; } d += (pen ? 'L' : 'M') + X(q[0]).toFixed(1) + ',' + Y(q[i]).toFixed(1); pen = true; } return d; };
  const at = (i, d) => `${X(f.t + f.horizons[i]).toFixed(1)},${Y(Math.max(0, f.curve[i] + d * f.spread[i])).toFixed(1)}`, idx = f ? f.horizons.map((_, i) => i) : [];
  const fc = f ? `<path d="M${idx.map(i => at(i, 1)).join('L')}L${idx.slice().reverse().map(i => at(i, -1)).join('L')}Z" fill="#e9c64a" fill-opacity=".18"/><path d="M${idx.map(i => at(i, 0)).join('L')}" fill="none" stroke="#e9c64a" stroke-width="3"/>` : '';
  const span = x1 - x0, step = (W < 520 ? 60 : 30) * Math.max(1, Math.ceil(span / 360)); let ax = '';
  for (let t = Math.ceil(x0 / step) * step; t <= x1; t += step) ax += `<line x1="${X(t)}" x2="${X(t)}" y1="${p.t}" y2="${Ht - p.b}" stroke="#2a3f44"/><text x="${X(t)}" y="${Ht - 8}" fill="#9bb0ad" font-size="12" text-anchor="middle">${hm(t)}</text>`;
  for (let v = 0; v <= ym; v += .04) ax += `<text x="${p.l - 8}" y="${Y(v) + 4}" fill="#9bb0ad" font-size="12" text-anchor="end">${v.toFixed(2)}%</text>`;
  ch.innerHTML = `${ax}<line x1="${p.l}" x2="${W - p.r}" y1="${Y(L)}" y2="${Y(L)}" stroke="#ff5a47" stroke-width="2"/>
   <text x="${p.l + 6}" y="${Y(L) - 6}" fill="#ff5a47" font-size="12">limit ${L}%</text>
   ${fc}<path d="${path(1)}" fill="none" stroke="#eef4f2" stroke-width="2" stroke-dasharray="5 4"/>
   <path d="${path(2)}" fill="none" stroke="#46d1b0" stroke-width="3" stroke-linejoin="round"/>
   <line x1="${X(H.t)}" x2="${X(H.t)}" y1="${p.t}" y2="${Ht - p.b}" stroke="#eef4f2" stroke-opacity=".35"/>`;
}
const ro = new ResizeObserver(drawChart); ro.observe(ch);

function renderSpeeds() { $('speeds').innerHTML = [[0,'Pause'],[10,'10×'],[60,'60×'],[300,'300×']].map(([v, l]) => `<button class="btn ${S.speed === v ? 'on' : ''}" data-act="speed" data-v="${v}">${l}</button>`).join(''); }
function render() {
  if (!S) return; if (!S.guests.some(g => g.id === sel)) sel = S.guests[0]?.id;
  $('clock').textContent = hm(S.t); $('limit').value = String(S.limit); $('mode').value = S.mode;
  renderSpeeds(); renderPhone(); renderSim(); renderKiosk(); renderConsole(); renderMonitoring(); drawChart();
}
function toast(msg) { const el = $('err'); el.textContent = msg; el.hidden = !msg; }

async function refresh() {
  try { S = await api('/state'); if (!S.guests.some(g => g.id === sel)) sel = S.guests[0]?.id;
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
    if (a === 'lastround') sel = (await api('/reset', {scenario: 'last_round'})).select;
    if (a === 'morning') await api('/clock/skip', {minutes: Math.max(1, g.collect_from - S.t)});
    if (a === 'friend') await api(G + '/drinks', {kind: v, recorded: false});
    if (a === 'drink') await api(G + '/drinks', {kind: v});
    if (a === 'tamper') await api(G + '/tamper', {kind: v});
    if (a === 'return') await api(G + '/kiosk/return', {});
    if (a === 'breath') await api(G + '/kiosk/breath', {});
    if (a === 'drvtest') await api(G + '/kiosk/driver-test', {driver_bac: +driverBac});
    if (a === 'alt') await api(G + '/alternative', {choice: v});
    await refresh();
  } catch (e) { toast(e.message); }
  busy = false;
}
document.addEventListener('pointerdown', e => { const b = e.target.closest('[data-act]'); if (b && !b.disabled) { e.preventDefault(); act(b.dataset.act, b.dataset.v); } });
document.addEventListener('click', e => { const b = e.target.closest('[data-act]'); if (b && !b.disabled && e.detail === 0) act(b.dataset.act, b.dataset.v); });
const pickRow = e => { const r = e.target.closest('tr[data-id]'); if (r) { sel = +r.dataset.id; refresh(); } };
$('rows').addEventListener('click', pickRow); $('rows').addEventListener('keydown', e => { if (e.key === 'Enter') pickRow(e); });
$('limit').addEventListener('change', async () => { try { await api('/settings', {limit: +$('limit').value}); refresh(); } catch (e) { toast(e.message); } });
$('mode').addEventListener('change', async () => { try { await api('/settings', {mode: $('mode').value}); refresh(); } catch (e) { toast(e.message); } });
$('kiosk').addEventListener('change', e => { if (e.target.id === 'drv') { driverBac = e.target.value; e.target.blur(); } });
$('ci').addEventListener('submit', async e => { e.preventDefault();
  try { const r = await api('/guests', {name: $('ciName').value.trim(), weight_kg: +$('ciW').value || 70, sex: $('ciS').value, access: $('ciA').value});
    sel = r.id; $('ciName').value = ''; refresh(); } catch (err) { toast(err.message); } });

const viewTabs = [...document.querySelectorAll('.view-tab')];
function selectView(tab) {
  for (const item of viewTabs) {
    const selected = item === tab;
    item.setAttribute('aria-selected', String(selected));
    item.tabIndex = selected ? 0 : -1;
    $(item.getAttribute('aria-controls')).hidden = !selected;
  }
  $('simControls').hidden = tab.id !== 'tab-operations';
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

function evidenceTable(title, note, head, rows) {
  return `<div class="evi"><h3>${title}</h3><p class="small mut" style="margin:0">${note}</p><div class="scroll"><table><thead><tr>${head.map((h, i) => `<th class="${i ? 'num' : ''}">${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr class="${r[0].startsWith('AI') ? 'ai' : ''}">${r.map((c, i) => `<td class="${i ? 'num' : ''}">${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div></div>`;
}
async function loadEvidence() {
  try {
    const E = await api('/evaluation'), n = v => v.toLocaleString('en-SG'), share = (a, b) => `${n(a)} (${(a / b * 100).toFixed(1)}%)`;
    const release = (title, k, extra) => evidenceTable(title, `${n(k.passed_breath)} guests blew under ${E.limit}% at the kiosk. ${extra}`,
      ['Who decides', 'Cars released', 'Over the limit within an hour', 'Safe guests held needlessly'],
      [['Breath test only (old)', 'breath'], ['Breath + textbook formula', 'formula'], ['Breath + formula with safety margin*', 'formula_margin'], ['AI forecast + breath', 'ai']]
        .map(([l, key]) => { const p = k.policies[key]; return [l, n(p.released), share(p.unsafe, p.released), share(p.needless_holds, k.truly_safe)]; }));
    const lockT = E.typical.locks, when = m => m > 0 ? `${m} min after` : m < 0 ? `${-m} min before` : 'at the same minute';
    $('evidence').innerHTML = release('Releasing cars at the kiosk', E.typical.kiosk, 'Each left 2 to 60 minutes after their last drink.') +
      release('Same test, harder crowd', E.harder.kiosk, 'Heavy meals, slower sensors and twice the share of unrecorded drinks the AI was trained on.') +
      evidenceTable('Locking cars during the evening', `${n(lockT.crossed)} of ${n(lockT.people)} guests really went over the limit.`,
        ['Who decides', 'Typical lock time vs. going over', 'Locked before going over', 'Never over, but locked'],
        [['Bracelet reading only', 'reading'], ['Trend rule (old)', 'trend'], ['Textbook formula', 'formula'], ['AI forecast', 'ai']]
          .map(([l, key]) => { const m = lockT.modes[key]; return [l, when(m.median_delay_min), share(m.locked_before_over, lockT.crossed), share(m.false_locks, lockT.never_crossed)]; })) +
      '<p class="small mut" style="margin-top:20px">* The margin is set so the formula holds as many safe guests as the AI, which makes it a like-for-like comparison. Rerun with <code>python -m training.evaluate</code>.</p>';
  } catch (e) { $('evidence').textContent = 'No evaluation results found. Run: python -m training.evaluate'; }
}
loadEvidence();

refresh(); setInterval(() => { if (!busy) refresh(); }, 500);
}
