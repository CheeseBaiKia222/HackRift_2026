// Haltkey frontend: renders server state from the Python API and sends actions back.
// No simulation runs here; the backend owns the clock, physiology, devices and lock rules.
{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pc = v => v == null ? '—' : Number(v).toFixed(3) + '%';
let S = null, H = null, sel = null, busy = false;
const guestScreens = new Map();
const expandedNudges = new Set();
const driverSelections = new Map();
let contactDialogGuestId = null;
// Polling may replace a focused control. Keep its identity and restore focus.
const rendered = new WeakMap();
function setHTML(el, markup) {
  if (rendered.get(el) === markup) return;
  const active = document.activeElement;
  const keys = ['data-act', 'data-v', 'data-id', 'data-monitor-id', 'data-map-guest', 'data-map-select', 'data-patron-map', 'data-lot-guest'];
  const identity = el.contains(active) ? keys.filter(k => active.hasAttribute(k)).map(k => [k, active.getAttribute(k)]) : [];
  const scrollTop = el.scrollTop;
  el.innerHTML = markup;
  el.scrollTop = scrollTop;
  rendered.set(el, markup);
  if (identity.length) {
    const replacement = [...el.querySelectorAll('[data-act], [data-id], [data-monitor-id], [data-map-guest], [data-map-select], [data-patron-map], [data-lot-guest]')]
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
const aiModel = () => S.forecast_model?.kind === 'xgboost';
const guest = () => S.guests.find(g => g.id === sel) || S.guests[0];
// Cars held after a ride home or overnight parking can be collected from 07:00 (older servers: never).
const pickupOpen = () => S.pickup_from != null && S.t >= S.pickup_from;
const morningFailed = g => ['ride','overnight'].includes(g.status) && pickupOpen() &&
  g.kiosk.breath_t >= S.pickup_from && g.kiosk.breath_pct >= S.limit;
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

function driverStage(g) {
  const request = g.driver_request;
  const contact = g.driver_contacts?.find(c => c.id === request?.contact_id);
  const name = contact?.name || 'Driver';
  if (!request) return 'Choose a trusted friend or contact';
  return {waiting:`Waiting for ${name} to respond`, accepted:`${name} accepted; awaiting arrival`,
    arrived:request.identity_verified ? `${name} arrived; identity and consent confirmed` : `${name} arrived; staff verification required`,
    declined:`${name} declined. Choose another driver.`, no_response:`No reply from ${name}. Try another contact.`,
    cancelled:'Request cancelled. Choose another driver.', completed:`Vehicle handed over to ${name}`} [request.state];
}

function renderDriverFlow(g) {
  if (!Array.isArray(g.driver_contacts)) return '<p class="small warn">Restart the server to enable trusted-driver contacts.</p>';
  const request = g.driver_request;
  const contact = g.driver_contacts.find(c => c.id === request?.contact_id);
  const active = request && ['waiting','accepted','arrived'].includes(request.state);
  const chosen = g.driver_contacts.find(c => c.id === driverSelections.get(g.id)) || g.driver_contacts[0];
  return `<section class="driver-flow"><h3>Trusted driver</h3><p class="small mut">Fictional demo contacts. Calls, messages and responses are simulated.</p>
    <p class="driver-stage">${esc(driverStage(g))}</p>
    ${active ? `<div class="driver-request"><b>${esc(contact.name)}</b><p class="small mut">${esc(contact.phone)} · ${contact.source === 'here' ? 'Friend already here' : 'From your contacts'} · ${request.channel === 'call' ? 'Simulated call' : 'Simulated message'}</p>
      ${request.state === 'waiting' ? `<div class="acts"><span class="small mut">Simulate their response</span><button class="btn on" data-act="driver-event" data-v="accept">Simulate acceptance</button><button class="btn" data-act="driver-event" data-v="decline">Simulate decline</button><button class="btn" data-act="driver-event" data-v="no_response">Simulate no response</button></div>` : ''}
      ${request.state === 'accepted' ? '<button class="btn on" data-act="driver-event" data-v="arrive">Simulate driver arrival</button>' : ''}
      ${request.state === 'arrived' ? `<p class="small">Return your bracelet at the kiosk. Staff must confirm the nominated driver's identity and your consent, then run their breath test.</p>${request.breath_pct != null ? `<p class="warn small">Driver test: ${pc(request.breath_pct)}. Vehicle remains held; staff can retest, or choose another driver.</p>` : ''}` : ''}
      <button class="btn" data-act="driver-event" data-v="cancel">Choose another driver</button></div>` : `
      <div class="driver-contacts" role="group" aria-label="Choose trusted driver">${g.driver_contacts.map(c => `<button class="btn driver-contact" data-act="driver-select" data-v="${c.id}" aria-pressed="${c.id === chosen?.id}"><b>${esc(c.name)}</b><span>${c.source === 'here' ? 'Friend already here' : 'Saved contact'} · ${esc(c.phone)}</span></button>`).join('')}</div>
      <button class="btn" data-act="driver-add">Add trusted driver</button>
      <div class="driver-channels"><button class="btn on" data-act="driver-request" data-v="call" ${chosen ? '' : 'disabled'}>Simulate call</button><button class="btn" data-act="driver-request" data-v="message" ${chosen ? '' : 'disabled'}>Simulate message</button></div>`}
    <p class="small mut">Accepting a request never unlocks the car. Verified checkout is still required.</p></section>`;
}

function renderDriverKiosk(g) {
  const request = g.driver_request;
  const contact = g.driver_contacts?.find(c => c.id === request?.contact_id);
  const completed = request?.state === 'completed';
  const ready = request?.state === 'arrived' && request.identity_verified && g.kiosk.returned;
  return `<div class="step ${completed ? 'done' : request?.breath_pct != null ? 'fail' : ''}"><span class="n">2 · Driver verification</span><b>${esc(contact?.name || 'No driver requested yet')}</b><span class="small mut">${esc(driverStage(g))}</span>
    ${request?.state === 'arrived' && !request.identity_verified ? '<button class="btn" data-act="driver-event" data-v="verify">Confirm driver identity &amp; patron consent (demo)</button>' : ''}
    ${request?.breath_pct != null ? `<span class="${completed ? 'ok' : 'warn'}">Driver breath: ${pc(request.breath_pct)}</span>` : ''}
    ${completed ? '' : `<span class="small mut">${g.kiosk.returned ? 'Bracelet returned.' : 'Return the patron’s bracelet before handover.'}</span><button class="btn on" data-act="drvtest" data-v="pass" ${ready ? '' : 'disabled'}>Simulate passing driver test</button><button class="btn" data-act="drvtest" data-v="fail" ${ready ? '' : 'disabled'}>Simulate failed driver test</button>`}</div>`;
}

function renderPhone() {
  const g = guest();
  if (!g.nudge) expandedNudges.delete(g.id);
  const hasTravelPlan = ['ride','driver','overnight'].includes(g.status);
  const travelDetails = (hasTravelPlan || g.status === 'released') && guestScreens.get(g.id) !== 'home';
  const screenStatus = hasTravelPlan && !travelDetails ? (g.bracelet === 'broken' ? 'voided' : 'locked') : g.status;
  const [t, c] = ST[screenStatus], v = g.reading, [bn, bc] = band(v), k = g.kiosk, L = lim();
  const pos = v == null ? 0 : Math.min(100, v / (L * 1.5) * 100);
  const canChooseTravel = ['monitoring','locked','voided'].includes(g.status) || hasTravelPlan;
  const pickup = pickupOpen(), collectAt = hm(S.pickup_from ?? 660);
  const collectNow = 'Good morning. ' + (k.returned ? 'Take a breath test at the kiosk' : 'Return your bracelet and take a breath test at the kiosk') + ' to collect your car.';
  const sub = {monitoring:'Return your bracelet at the kiosk and pass a breath test to collect it.',
    locked:hasTravelPlan ? 'Your vehicle stays in custody. Your travel arrangement is saved. View it or choose another option below.' : `${g.why}. Your car stays safe here. Choose a way home below, or retest at the kiosk later.`,
    voided:'The bracelet clasp was broken. Staff will run a witnessed breath test before release.',
    released:g.collected_from ? `${g.release_msg} at ${hm(g.released_at)} after a sober morning breath test. Thanks for getting home safely last night.` : `${g.release_msg} at ${hm(g.released_at)}. Drive safe.`,
    ride:pickup ? collectNow : `Driver arriving ${g.ride_eta > S.t ? 'in ' + (g.ride_eta - S.t) + ' min' : 'now'}. Your car stays in custody; collect it tomorrow from ${collectAt} with a sober breath test.`,
    driver:'Choose a trusted friend or contact. They must accept, arrive and pass the verified driver breath test before handover.',
    overnight:pickup ? collectNow : `Car parked overnight. Collect from ${collectAt} with a sober breath test.`}[screenStatus];
  setHTML($('phone'), `<div class="row small mut"><span>${esc(S.venue)}</span><span>${hm(S.t)}</span></div>
  <div class="guest-screen-nav">${travelDetails ? '<button class="btn" data-act="guest-home">← Back to home</button>' : '<span class="small mut">Home</span>'}</div>
  <div><div class="small mut">Hi ${esc(g.name.split(' ')[0])}</div><h3 style="font-size:20px">${esc(g.plate)}</h3></div>
  <div class="car ${c}"><div class="small" style="font-weight:600">${esc(g.access_label)}${g.slot ? ' · slot ' + esc(g.slot) : ''}</div><div class="big">${t}</div><div class="small">${esc(sub)}</div></div>
  ${g.nudge ? `<aside class="nudge" aria-label="Alcohol risk advisory"><div class="nudge-head"><span class="nudge-dot" aria-hidden="true"></span><b>Heads up, ${esc(g.name.split(' ')[0])}</b><span class="nudge-risk">${Math.round(g.risk * 100)}% risk</span></div>
    <div class="nudge-summary"><p class="small">Risk of passing the limit within ${g.forecast_horizon_min} min.</p><button class="nudge-toggle" data-act="nudge-toggle" aria-expanded="${expandedNudges.has(g.id)}" aria-controls="guestNudgeAdvice">${expandedNudges.has(g.id) ? 'Minimize' : 'View advice'}</button></div>
    <div id="guestNudgeAdvice" class="nudge-advice" ${expandedNudges.has(g.id) ? '' : 'hidden'}>
      <p class="small">${aiModel() ? 'Our AI forecast' : 'Our risk forecast'} says you're likely to pass the limit within ${g.forecast_horizon_min} min (forecast ${pc(g.forecast_pct)}). Book a ride now and your car stays safely here until tomorrow.</p>
      <button class="btn on" data-act="alt" data-v="ride">Book a ride home now</button><button class="btn" data-act="snooze">Remind me in 20 min</button>
      <p class="small mut">${aiModel() ? `XGBoost model trained on ${Number(S.forecast_model.training_nights).toLocaleString()} simulated guest-nights. Uses bracelet trend, venue drink log and check-in details.` : 'Rule-based forecast (AI model not loaded). Uses bracelet trend and venue drink log.'}</p>
    </div></aside>` : ''}
  <div class="card bracelet-card"><img class="bracelet-thumb" src="bracelet/bracelet-${['locked','voided'].includes(screenStatus) ? 'locked' : 'ok'}.webp" width="326" height="360" alt=""><div class="row"><b>Bracelet</b><span class="small ${k.returned ? 'mut' : g.sensor_sensed ? 'ok' : 'warn'}">${k.returned ? 'Returned' : g.skin_contact ? (g.sensor_sensed ? 'Skin contact OK · Sensor ready' : 'Skin contact OK · Sensor not ready') : g.bracelet === 'broken' ? 'Clasp broken' : 'Readings paused'}</span></div>
    ${k.returned ? '' : `<div class="gauge"><i style="left:calc(${pos}% - 2px)"></i></div><div class="row small"><span class="${g.reading_paused ? 'warn' : bc}">${g.reading_paused ? 'Paused' : bn}</span><span class="mut">${g.reading_paused ? 'Last reading ' + pc(v) + (g.reading_at == null ? '' : ' at ' + hm(g.reading_at)) : 'Updates every minute'}</span></div>`}</div>
  ${!k.returned && ['monitoring','locked'].includes(g.status) && g.bracelet !== 'broken' ? `<div class="acts"><p class="small mut">${g.bracelet === 'removed' ? 'Bracelet off. Last reading is held; no measurements are taken during this break.' : !g.sensor_sensed ? 'Sensor not ready. Check the bracelet fit; readings stay paused until wear detection and sensor checks pass.' : 'Need a short break? You can remove the bracelet and wear it again.'} Vehicle access stays in custody until checkout.</p><button class="btn" data-act="${g.bracelet === 'removed' ? 'wear' : 'tamper'}" ${g.bracelet === 'removed' ? '' : 'data-v="remove"'}>${g.bracelet === 'removed' ? 'Wear bracelet again' : 'Take a bracelet break'}</button></div>` : ''}
  <div class="card small"><div class="row"><span class="mut">Checked in</span><span>${hm(g.check_in)}</span></div><div class="row"><span class="mut">Drinks recorded by venue</span><span>${g.drinks_served}</span></div><p class="small mut">Venue log, not a bracelet measurement.</p></div>
  ${g.status === 'driver' && travelDetails ? renderDriverFlow(g) : ''}
  ${g.status === 'ride' && travelDetails ? `<div class="acts"><button class="btn" data-act="cancel-ride">Cancel ride booking</button><p class="small mut">Cancels this simulated ride. Your vehicle stays in custody.</p></div>` : ''}
  ${canChooseTravel && !travelDetails ? `<div class="acts"><b class="small mut">Get home safely</b>
    ${hasTravelPlan ? '<p class="small mut">Your arrangement is saved. Choosing a different option replaces it.</p>' : ''}
    <button class="btn on" data-act="${g.status === 'ride' ? 'guest-booking' : 'alt'}" data-v="ride">${g.status === 'ride' ? 'View ride booking' : 'Book a ride home'}</button>
    <button class="btn" data-act="${g.status === 'driver' ? 'guest-booking' : 'alt'}" data-v="driver">${g.status === 'driver' ? 'View designated driver' : 'Hand keys to a designated driver'}</button>
    <button class="btn" data-act="${g.status === 'overnight' ? 'guest-booking' : 'alt'}" data-v="overnight">${g.status === 'overnight' ? 'View overnight parking' : 'Park overnight'}</button></div>` : ''}`);
}

function renderSim() {
  const g = guest(), live = !g.kiosk.returned && g.status !== 'released', on = g.skin_contact && !g.kiosk.returned;
  setHTML($('simbar'), `<span class="small mut" style="width:100%">Simulate for ${esc(g.name)}</span>` +
    Object.entries(S.drinks).map(([k, d]) => `<button class="btn" data-act="drink" data-v="${k}" ${live ? '' : 'disabled'}>+ ${esc(d.label)}</button>`).join('') +
    `<button class="btn hot" data-act="tamper" data-v="remove" ${on ? '' : 'disabled'}>Remove bracelet</button><button class="btn" data-act="wear" ${live && ['monitoring','locked'].includes(g.status) && g.bracelet === 'removed' ? '' : 'disabled'}>Wear again</button><button class="btn hot" data-act="tamper" data-v="break" ${on ? '' : 'disabled'}>Break clasp</button><button class="btn" data-act="signal" data-v="${g.sweat_detected ? 'off' : 'on'}" ${live && ['monitoring','locked'].includes(g.status) && g.bracelet !== 'broken' && g.sensor_controls_available !== false ? '' : 'disabled'} title="${g.sensor_controls_available === false ? 'Restart the server to enable this demo action' : 'Simulated sensor input'}">${g.sweat_detected ? 'Simulate holding bracelet' : 'Wear correctly'}</button>` +
    `<button class="btn" data-act="failed-pickup-demo" ${demoGid != null ? 'disabled' : ''} title="Resets demo data to a guest who is still over the limit at 07:00">Failed pickup demo (resets data)</button>` +
    (morningFailed(g) ? '<button class="btn" data-act="wait-retest">Advance to retest (demo)</button>' : ''));
}

function renderKiosk() {
  const g = guest(), L = lim(), k = g.kiosk, done = g.status === 'released';
  $('kWho').textContent = `${g.name} · ${g.plate}`;
  const held = ['ride','overnight'].includes(g.status), open = pickupOpen(), collectAt = hm(S.pickup_from ?? 660);
  const previous = held && k.breath_pct != null && k.breath_t < S.pickup_from;
  const b = previous ? null : k.breath_pct, pass = b != null && b < L, canBlow = ['monitoring','locked','voided'].includes(g.status);
  const morningFail = held && open && b != null && !pass && k.breath_t >= S.pickup_from;
  const s1 = `<div class="step ${k.returned ? (k.damaged ? 'fail' : 'done') : ''}"><span class="n">1 · Return bracelet</span>
    ${k.returned ? `<b class="${k.damaged ? 'bad' : 'ok'}">${k.damaged ? 'Bracelet clasp damaged' : 'Intact, session closed'}</b>` : `<span class="small mut">Scan the bracelet to close the monitoring session.</span><button class="btn on" data-act="return">Scan bracelet</button>`}</div>`;
  const driverCheckout = g.status === 'driver' || (done && g.released_to_driver);
  const s2 = driverCheckout ? renderDriverKiosk(g) : `<div class="step ${b == null ? '' : pass ? 'done' : 'fail'}"><span class="n">2 · Breath test</span>
    ${previous ? `<p class="small mut">Previous test: ${pc(k.breath_pct)} at ${hm(k.breath_t)}.</p>` : ''}
    ${held && b == null ? '<span class="small warn">Fresh collection test required.</span>' : ''}
    ${b != null ? `<div class="read ${pass ? 'ok' : 'bad'}">${pc(b)}</div><span class="small mut">${k.breath_ug} µg/100ml breath · at ${hm(k.breath_t)}</span>` : ''}
    ${canBlow ? `<button class="btn ${k.returned ? 'on' : ''}" data-act="breath" ${k.returned ? '' : 'disabled'}>${g.status === 'voided' ? 'Staff-witnessed test' : b != null ? 'Retest' : 'Blow now'}</button>` : ''}
    ${held && S.pickup_from != null ? `<button class="btn ${k.returned && open ? 'on' : ''}" data-act="morning" ${k.returned && open ? '' : 'disabled'}>${morningFail ? 'Retest' : 'Morning breath test'}</button>
      ${open ? '' : `<span class="small mut">Collection opens at ${collectAt}.</span>`}` : ''}
    ${b != null && !pass && (canBlow || morningFail) ? `<span class="small warn">Over ${pc(L)}. Estimated ${g.retest_in_min} min until retest could pass.</span>` : ''}</div>`;
  const s3 = `<div class="step ${done ? 'done' : ''}"><span class="n">3 · Release vehicle</span>
    ${done ? `<b class="ok">${esc(g.release_msg)}</b><span class="small mut">${g.released_to_driver ? 'Released to designated driver' : g.collected_from ? 'Collected next morning' : 'Released to guest'} at ${hm(g.released_at)}</span>` :
    g.status === 'driver' ? '<span class="small mut">Complete the nominated driver verification and breath test in step 2. Vehicle remains held until then.</span>' :
    `<span class="small mut">${held ? (open ? 'Unlocks after a sober morning breath test.' : `Held in custody until ${collectAt}.`) : 'Unlocks automatically after steps 1 and 2 pass.'}</span>`}</div>`;
  setHTML($('kiosk'), s1 + s2 + s3);
}

// Model risk of being over the limit in 30 min. Only meaningful while the bracelet session is live.
function riskCell(g) {
  if (g.kiosk.returned || !['monitoring','locked','voided'].includes(g.status) || g.risk == null) return '<span class="mut">—</span>';
  const r = Math.round(g.risk * 100), cl = g.risk >= .8 ? 'bad' : g.risk >= .5 ? 'warn' : 'ok';
  const note = g.status !== 'monitoring' ? '' : g.nudge ? ' · nudged' : g.nudge_snooze_until > S.t ? ' · snoozed' : '';
  return `<span class="chip ${cl}" title="Forecast ${pc(g.forecast_pct)} in ${g.forecast_horizon_min} min">${r}%</span>${note ? `<div class="small mut">${note.slice(3)}</div>` : ''}`;
}

function renderConsole() {
  $('riskHead').textContent = aiModel() ? 'AI risk (30 min)' : 'Risk (30 min)';
  const k = S.kpis;
  setHTML($('kpis'), [['Active sessions',k.active,''],['Cars locked',k.locked,'bad'],['Tamper alerts',k.tamper,'bad'],['AI nudges sent',k.nudges ?? 0,'warn'],['Safe rides home',k.safe_rides,'ok'],['Released sober',k.released,'ok']]
    .map(([l, v, cl]) => `<div class="kpi"><div class="small mut">${l}</div><div class="v ${v ? cl : ''}">${v}</div></div>`).join(''));
  setHTML($('rows'), S.guests.map(g => { const [, bc] = band(g.reading), [, cc, lab] = ST[g.status];
    const tr = g.reading_paused ? (g.skin_contact ? 'Paused · sensor not ready' : 'Paused · bracelet off') : g.kiosk.returned || g.reading == null ? '—' : g.slope > .0002 ? '↑ rising' : g.slope < -.0002 ? '↓ falling' : '→ steady';
    return `<tr class="${g.id === sel ? 'sel' : ''}" data-id="${g.id}" tabindex="0" aria-current="${g.id === sel}" aria-label="View ${esc(g.name)}${g.id === sel ? ' (selected)' : ''}"><td data-l="Guest"><b>${esc(g.name)}</b></td><td data-l="Car">${esc(g.plate)}</td><td data-l="Access">${esc(g.access_label)}${g.slot ? ' ' + esc(g.slot) : ''}</td>
    <td class="num ${g.kiosk.returned ? 'mut' : bc}" data-l="Bracelet">${g.kiosk.returned ? 'returned' : g.reading_paused ? pc(g.reading) + ' (last)' : pc(g.reading)}</td><td data-l="Trend" class="mut">${tr}</td><td class="num" data-l="${aiModel() ? 'AI risk (30 min)' : 'Risk (30 min)'}">${riskCell(g)}</td><td data-l="Status"><span class="chip ${cc}">${lab}</span></td></tr>`; }).join(''));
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
      g.status === 'driver' ? driverStage(g) :
      g.status === 'overnight' ? 'Vehicle held for overnight parking' :
      g.kiosk.returned ? (g.kiosk.breath_pct == null ? 'Bracelet returned; awaiting breath test' : 'Breath test failed; awaiting retest or alternative') :
      g.status === 'voided' ? 'Bracelet clasp broken; staff review required' :
      g.reading_paused ? (g.skin_contact ? 'Sensor not ready; readings paused, vehicle in custody' : 'Bracelet break; last reading held, vehicle in custody') :
      g.status === 'locked' ? (g.why || 'Vehicle release blocked') : 'Bracelet monitoring active; vehicle in custody';
    const contact = g.kiosk.returned ? 'Returned' : g.reading_paused ? pc(g.reading) + ' (last reading)' : pc(g.reading);
    const trend = g.reading_paused ? (g.skin_contact ? 'Paused · sensor not ready' : 'Paused · bracelet off') : g.kiosk.returned || g.reading == null ? '' : g.slope > .0002 ? 'Rising' : g.slope < -.0002 ? 'Falling' : 'Steady';
    return `<tr><td data-l="Patron"><b>${esc(g.name)}</b><div class="small mut">Checked in ${hm(g.check_in)}</div></td>
      <td data-l="Vehicle plate">${esc(g.plate)}</td>
      <td data-l="Map location"><button class="btn" data-patron-map="${g.id}" aria-label="Locate ${esc(g.name)} on map">${patronLocation(g, S.t).map.name}</button></td>
      <td data-l="Bracelet">${esc(contact)}<div class="small mut">${trend}</div></td><td data-l="Venue-recorded drinks">${g.drinks_served}</td>
      <td data-l="Status"><span class="chip ${color}">${label}</span></td><td class="activity" data-l="Activity">${esc(activity)}</td>
      <td data-l="Details"><button class="btn" data-monitor-id="${g.id}" aria-label="View ${esc(g.name)} in Operations">View patron</button></td></tr>`;
  }).join('') || '<tr><td colspan="8" class="mut">No patrons match your search.</td></tr>');
  setHTML($('monitorLog'), S.events.map(e => `<li class="${esc(e.level)}"><span class="mut">${hm(e.t)}</span><span>${e.who ? `<b>${esc(e.who)}</b> · ` : ''}${esc(e.msg)}</span></li>`).join('') || '<li>No recorded activity yet.</li>');
}

// Staff alerts. The server raises them; popIds holds the ones still showing as pop-ups here.
const TEAM = {security: 'Security', bar: 'Bar', all: 'All alerts'};
let staffId = 'manager', alertsOpen = false, lastAlertId = null, lastAlertT = 0;
const popIds = new Set();
let demoGid = null;   // set by demo.js while the scripted story runs: only its alerts pop up
function renderAlerts() {
  if (!S) return;
  if (!S.alerts) { // Older running server without alerts.
    setHTML($('alertList'), '<p class="mut">Restart the Haltkey server to turn on staff alerts.</p>');
    return;
  }
  const staff = S.staff.find(p => p.id === staffId) || S.staff[0];
  setHTML($('alertStaff'), S.staff.map(p => `<option value="${esc(p.id)}">${esc(p.name)} · ${TEAM[p.team]}</option>`).join(''));
  $('alertStaff').value = staff.id;
  const mine = S.alerts.filter(a => staff.team === 'all' || a.team === staff.team);
  const isOpen = a => !a.ack_by && a.closed_at == null;
  const open = mine.filter(isOpen), handled = mine.filter(a => !isOpen(a));

  // Alerts from before the page loaded, or before a demo reset, only count on the bell.
  const newest = Math.max(0, ...S.alerts.map(a => a.id));
  if (lastAlertId === null || S.t < lastAlertT) popIds.clear();
  else {
    const fresh = S.alerts.filter(a => a.id > lastAlertId && isOpen(a));
    for (const a of fresh) popIds.add(a.id);
    const announce = fresh.filter(a => mine.includes(a));
    if (announce.length) $('alertLive').textContent = announce.map(a => `${a.title}. ${a.msg}`).join(' ');
  }
  lastAlertId = newest; lastAlertT = S.t;
  if (alertsOpen) popIds.clear();

  $('alertCount').hidden = !open.length;
  $('alertCount').textContent = open.length;
  $('alertCount').setAttribute('aria-label', `${open.length} need a response`);

  const buttons = a => (isOpen(a) ? `<button class="btn on" data-act="ack" data-v="${a.id}" aria-label="I’m on it: ${esc(a.title)}">I’m on it</button>` : '') +
    `<button class="btn" data-act="alert-map" data-v="${a.id}" aria-label="Show on map: ${esc(a.title)}">Show on map</button>`;
  const row = a => { const g = S.guests.find(x => x.id === a.guest_id);
    const state = [a.ack_by ? `${a.ack_by} responded at ${hm(a.ack_at)}` : '', a.closed_at == null ? '' : `Closed at ${hm(a.closed_at)}, car released`].filter(Boolean).join(' · ');
    return `<li class="alert-row ${isOpen(a) ? 'open' : ''}"><div><div class="alert-meta"><span class="chip ${a.team === 'bar' ? 'warn' : 'bad'}">${TEAM[a.team]}</span><span class="small mut">${hm(a.t)} · ${patronLocation(g, S.t).map.name}</span></div>
      <h4>${esc(a.title)}</h4><p class="small mut">${esc(a.msg)}</p>${state ? `<p class="small ok">${esc(state)}</p>` : ''}</div><div class="alert-buttons">${buttons(a)}</div></li>`; };
  setHTML($('alertList'), `<h3>Needs a response (${open.length})</h3>` +
    (open.length ? `<ul class="alert-list">${open.map(row).join('')}</ul>` : '<p class="mut alert-empty">Nothing waiting. Locked cars, broken bracelets and failed breath tests show up here.</p>') +
    (handled.length ? `<h3>Handled (${handled.length})</h3><ul class="alert-list">${handled.map(row).join('')}</ul>` : ''));

  const pops = open.filter(a => popIds.has(a.id) && (demoGid == null || a.guest_id === demoGid));
  $('alertPops').hidden = !pops.length;
  setHTML($('alertPops'), pops.slice(0, 2).map(a => `<article class="alert-pop ${a.team}"><div class="alert-pop-head"><span class="small mut">${TEAM[a.team]} · ${hm(a.t)}</span><button class="alert-x" data-act="alert-dismiss" data-v="${a.id}" aria-label="Dismiss: ${esc(a.title)}">×</button></div>
    <h4>${esc(a.title)}</h4><p class="small">${esc(a.msg)}</p><div class="alert-buttons">${buttons(a)}</div></article>`).join('') +
    (open.length > 1 ? `<button class="btn" data-act="alert-all">View all ${open.length} open alerts</button>` : ''));
}
$('alertStaff').addEventListener('change', () => { staffId = $('alertStaff').value; renderAlerts(); });

const ch = $('chart');
function drawChart() {
  if (!S || !H) return; const g = guest(), W = ch.clientWidth, Ht = ch.clientHeight; if (!W) return;
  $('chTitle').textContent = `${g.name}: bracelet vs. true BAC`;
  $('chNow').textContent = g.true_bac != null ? `True ${pc(g.true_bac)} · bracelet ${pc(g.reading)}${g.reading_paused ? ' (last reading; paused)' : ''}` : '';
  const pts = H.points, L = lim(), x0 = H.check_in, x1 = Math.max(H.t, x0 + 120), ym = Math.max(L * 1.5, ...pts.map(p => p[1])) * 1.1;
  const p = {l:52, r:24, t:10, b:28}, X = t => p.l + (t - x0) / (x1 - x0) * (W - p.l - p.r), Y = v => Ht - p.b - v / ym * (Ht - p.t - p.b);
  const path = i => { let d = '', pen = false; for (const q of pts) { if (q[i] == null) { pen = false; continue; } d += (pen ? 'L' : 'M') + X(q[0]).toFixed(1) + ',' + Y(q[i]).toFixed(1); pen = true; } return d; };
  // Keep time labels at least 64 px apart, also over a whole night (e.g. after Skip to 07:00).
  const pxPerMin = (W - p.l - p.r) / (x1 - x0), step = [30, 60, 120, 180, 240].find(s => s * pxPerMin >= 64) || 360; let ax = '';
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
  renderSpeeds(); renderPhone(); renderSim(); renderKiosk(); renderConsole(); renderMonitoring(); renderPatronMaps(); renderAlerts(); renderWatch(); drawChart();
}
function toast(msg) { const el = $('err'); el.textContent = msg; el.hidden = !msg; }

// End-of-night report (GET /api/report): fetched only while its tab is open.
const JOURNEY = [['sober','Drove home sober','ok'],['ride','Ride home','ok'],['driver','Designated driver','ok'],['overnight','Parked overnight','ok'],['venue','Still at venue','neu']];
function renderReport(R) {
  const h = R.headline, ai = R.ai, sf = R.safety, b = R.bracelets, n = Math.max(1, h.guests);
  $('reportTime').textContent = `As of ${hm(R.t)} · limit ${pc(R.limit)}`;
  const tile = (v, label, cl = '', note = '') => `<div class="rep-tile"><div class="v ${v ? cl : ''}">${v ?? '—'}</div><div class="small">${label}</div>${note ? `<div class="small mut">${note}</div>` : ''}</div>`;
  const outcomeCl = k => k === 'venue' ? 'neu' : 'ok';
  setHTML($('report'), `
  <div class="rep-hero">
    ${tile(h.released_over_limit, 'cars released over the limit', 'bad', 'Every release needs a passed breath test')}
    ${tile(h.kept_off_road, 'guests held back from driving at risk', 'warn', 'Car locked, or a ride booked from an AI nudge')}
    ${tile(h.home_safe, 'guests home safe so far', 'ok', `${h.still_here} still at the venue`)}
    ${tile(h.guests, 'guests checked in')}
  </div>
  <div class="rep-cols">
    <section class="panel"><h3>${R.forecast_model?.kind === 'xgboost' ? 'AI early warning (XGBoost)' : 'Early warning (rule-based)'}</h3>
      <div class="rep-grid">${tile(ai.nudges, 'nudges sent', 'warn', `${ai.guests_nudged} guest${ai.guests_nudged === 1 ? '' : 's'}`)}
      ${tile(ai.nudge_rides, 'rides booked from a nudge', 'ok', 'before reaching the limit')}
      ${tile(ai.avg_nudge_lead_min == null ? null : ai.avg_nudge_lead_min + ' min', 'warning before the lock', 'ok', 'average, nudge to lock')}
      ${tile(ai.predicted_locks, 'predictive locks', 'warn', `${ai.reading_locks} on reading alone`)}</div></section>
    <section class="panel"><h3>Safety and staff</h3>
      <div class="rep-grid">${tile(sf.locks, 'cars locked', 'bad', sf.tamper ? `${sf.tamper} after bracelet tamper` : '')}
      ${tile(sf.failed_breaths, 'failed breath tests', 'bad', 'car stayed locked')}
      ${tile(sf.camera_alerts, 'camera alerts at held cars', 'bad', 'YOLO11 car park')}
      ${tile(sf.alerts, 'staff alerts raised', 'warn', `${sf.alerts_answered} answered${sf.median_response_min == null ? '' : `, median ${sf.median_response_min} min to respond`}`)}</div></section>
  </div>
  <section class="panel rep-journeys"><h3>How guests got home</h3>
    <div class="rep-bar" role="img" aria-label="${JOURNEY.map(([k, l]) => `${l}: ${R.journeys[k]}`).join(', ')}">${JOURNEY.filter(([k]) => R.journeys[k]).map(([k, l, cl]) => `<i class="${k}" style="flex:${R.journeys[k]}" title="${l}: ${R.journeys[k]}"></i>`).join('')}</div>
    <div class="rep-legend small">${JOURNEY.map(([k, l]) => `<span><b class="${k}"></b>${l} <strong>${R.journeys[k]}</strong></span>`).join('')}</div>
    <p class="small mut">Bracelets: ${b.returned_intact} returned intact for reuse, ${b.damaged} damaged, ${b.still_worn} still being worn.</p>
  </section>
  <div class="scroll"><table class="rep-table"><caption class="small mut">Guest by guest. Readings are the bracelet's smoothed estimate; breath is the last kiosk test.</caption>
    <thead><tr><th>Guest</th><th>Car</th><th class="num">Drinks</th><th class="num">Peak bracelet</th><th>AI nudge</th><th>Car locked</th><th class="num">Breath</th><th>How they got home</th></tr></thead>
    <tbody>${R.guests.map(g => `<tr><td data-l="Guest"><b>${esc(g.name)}</b></td><td data-l="Car">${esc(g.plate)}</td><td class="num" data-l="Drinks">${g.drinks}</td>
      <td class="num" data-l="Peak bracelet">${pc(g.peak_reading)}</td><td data-l="AI nudge">${g.nudged_at == null ? '<span class="mut">—</span>' : hm(g.nudged_at)}</td>
      <td data-l="Car locked">${g.locked_at == null ? '<span class="mut">—</span>' : `${hm(g.locked_at)} <span class="small mut">${({predicted: 'predicted', reading: 'reading', breath: 'breath test', tamper: 'tamper'})[g.lock_kind]}</span>`}</td>
      <td class="num ${g.breath_pct == null ? 'mut' : g.breath_pct < R.limit ? 'ok' : 'bad'}" data-l="Breath">${pc(g.breath_pct)}</td>
      <td data-l="How they got home"><span class="chip ${outcomeCl(g.outcome)}">${esc(g.outcome_label)}</span></td></tr>`).join('')}</tbody></table></div>`);
}
async function refreshReport() {
  if ($('view-report').hidden) return;
  try { renderReport(await api('/report')); } catch (e) { toast(e.message); }
}

async function refresh() {
  try { S = await api('/state'); S.guests = S.guests.map(normalizeGuest); if (!S.guests.some(g => g.id === sel)) sel = S.guests[0]?.id;
    H = sel ? await api(`/guests/${sel}/history`) : null; render(); toast(''); refreshReport(); }
  catch (e) { toast('Cannot reach the Haltkey server. Is `python -m haltkey` running?'); }
}

async function act(a, v) {
  if (a === 'nudge-toggle') {
    const id = guest().id;
    if (expandedNudges.has(id)) expandedNudges.delete(id); else expandedNudges.add(id);
    renderPhone();
    return;
  }
  if (a === 'alert-dismiss') { popIds.delete(+v); renderAlerts(); return; }
  if (a === 'alert-map') { popIds.delete(+v); showOnMap(S.alerts.find(x => x.id === +v).guest_id); return; }
  if (a === 'alert-all') { selectView($('tab-alerts')); $('tab-alerts').focus(); return; }
  if (a === 'guest-home' || a === 'guest-booking') {
    guestScreens.set(guest().id, a === 'guest-home' ? 'home' : 'booking');
    renderPhone();
    $('phone').scrollTop = 0;
    return;
  }
  if (a === 'driver-select') {
    driverSelections.set(guest().id, +v);
    renderPhone();
    return;
  }
  if (a === 'driver-add') {
    contactDialogGuestId = guest().id;
    $('driverContactForm').reset();
    $('driverContactError').hidden = true;
    $('driverContactDialog').showModal();
    return;
  }
  if (busy) return; busy = true;
  const g = guest(), G = `/guests/${g.id}`;
  try {
    if (a === 'speed') await api('/clock', {speed: +v});
    if (a === 'skip') await api('/clock/skip', {minutes: 30});
    if (a === 'reset') { await api('/reset', {}); guestScreens.clear(); driverSelections.clear(); expandedNudges.clear(); }
    if (a === 'drink') await api(G + '/drinks', {kind: v});
    if (a === 'signal') await api(G + '/bracelet/signal', {sensed: v === 'on'});
    if (a === 'wear') await api(G + '/bracelet/wear', {});
    if (a === 'tamper') await api(G + '/tamper', {kind: v});
    if (a === 'return') await api(G + '/kiosk/return', {});
    if (a === 'breath') await api(G + '/kiosk/breath', {});
    if (a === 'drvtest') await api(G + '/kiosk/driver-test', {driver_bac: v === 'fail' ? .12 : 0});
    if (a === 'driver-request') await api(G + '/driver/request', {contact_id: driverSelections.get(g.id) || g.driver_contacts[0]?.id, channel: v});
    if (a === 'driver-event') await api(G + '/driver/event', {action: v});
    if (a === 'morning') await api(G + '/kiosk/morning', {});
    if (a === 'to-morning') await api('/clock/morning', {});
    if (a === 'failed-pickup-demo') {
      const r = await api('/demo/morning-retest', {});
      sel = r.guest_id; H = null; guestScreens.clear();
      selectAudience('security');
    }
    if (a === 'wait-retest' && morningFailed(g)) await api('/clock/skip', {minutes: Math.min(600, Math.max(30, (g.retest_in_min || 0) + 30))});
    if (a === 'snooze') await api(G + '/nudge/snooze', {});
    if (a === 'ack') await api(`/alerts/${v}/ack`, {staff_id: staffId});
    if (a === 'cancel-ride') { await api(G + '/ride/cancel', {}); guestScreens.delete(g.id); }
    if (a === 'alt') {
      await api(G + '/alternative', {choice: v});
      guestScreens.set(g.id, 'booking');
    }
    await refresh();
    if (a === 'alt' || a === 'cancel-ride') $('phone').scrollTop = 0;
  } catch (e) { toast(e.message); }
  busy = false;
}
document.addEventListener('click', e => { const b = e.target.closest('[data-act]'); if (b && !b.disabled) act(b.dataset.act, b.dataset.v); });
const pickRow = e => { const r = e.target.closest('tr[data-id]'); if (r) { sel = +r.dataset.id; refresh(); } };
$('rows').addEventListener('click', pickRow); $('rows').addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pickRow(e); } });
$('limit').addEventListener('change', async () => { try { await api('/settings', {limit: +$('limit').value}); refresh(); } catch (e) { toast(e.message); } });
$('pred').addEventListener('change', async () => { try { await api('/settings', {predictive: $('pred').checked}); refresh(); } catch (e) { toast(e.message); } });
$('ciRandomPlate').addEventListener('click', () => {
  const letters = 'ABCDEFGHJKLMNPQRSTUVWXYZ', suffixes = 'ABCDEHJKLMPRSTUXYZ';
  $('ciPlate').value = `S${letters[Math.floor(Math.random() * letters.length)]}K ${100 + Math.floor(Math.random() * 9800)} ${suffixes[Math.floor(Math.random() * suffixes.length)]}`;
  $('ciPlate').setCustomValidity('');
});
$('ciPlate').addEventListener('input', () => $('ciPlate').setCustomValidity(''));
$('ci').addEventListener('submit', async e => { e.preventDefault();
  const plate = $('ciPlate').value.trim().toUpperCase().replace(/\s+/g, ' ');
  if (plate && !/^[A-Z0-9]+(?:[ -][A-Z0-9]+)*$/.test(plate)) {
    $('ciPlate').setCustomValidity('Use letters and numbers, separated by spaces or single hyphens.');
    $('ciPlate').reportValidity(); return;
  }
  try { const r = await api('/guests', {name: $('ciName').value.trim(), weight_kg: +$('ciW').value || 70, sex: $('ciS').value, access: $('ciA').value, plate: plate || null});
    sel = r.id; $('ciName').value = ''; $('ciPlate').value = ''; refresh(); } catch (err) { toast(err.message); } });

function selectAudience(audience) {
  if (audience !== 'guest' && $('driverContactDialog').open) $('driverContactDialog').close();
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

// Car park camera: replay YOLO11 approach events (static/CCTV/carpark_events.json) in sync with the video.
const HELD = ['locked','voided','ride','driver','overnight'];
let carEvents = [], watchGid = null, watchPinned = false, lastVideoT = 0;   // pinned once staff pick a car
const firedTracks = new Set(), watchLog = [];
fetch('CCTV/carpark_events.json').then(r => r.json()).then(j => { carEvents = j.events || []; }).catch(() => {});
function renderWatch() {
  if (!S) return;
  const options = S.guests.filter(g => g.status !== 'released');
  // Follow the first held car until staff choose one; fall back if the chosen car leaves.
  if (!watchPinned || !options.some(g => g.id === watchGid)) {
    const auto = (options.find(g => HELD.includes(g.status)) || options.find(g => g.id === watchGid) || options[0])?.id ?? null;
    if (auto !== watchGid) firedTracks.clear();
    watchGid = auto;
    if (!options.some(g => g.id === watchGid)) watchPinned = false;
  }
  setHTML($('watchGuest'), options.map(g => `<option value="${g.id}">${esc(g.name)} · ${esc(g.plate)}</option>`).join(''));
  if (watchGid != null) $('watchGuest').value = String(watchGid);
  const g = S.guests.find(x => x.id === watchGid);
  setHTML($('watchStatus'), !g ? '<span class="mut">No car in custody.</span>' : HELD.includes(g.status) ?
    `<span class="chip bad">${esc(ST[g.status][2])}</span> Car held: anyone at it alerts security.` :
    `<span class="chip ok">${esc(ST[g.status][2])}</span> In custody until checkout: approaches are logged only.`);
  setHTML($('watchLog'), watchLog.slice(0, 5).map(e => `<li class="${e.alert ? 'bad' : ''}"><span class="mut">${e.at}</span> Person #${e.track} at watched car · ${e.alert ? 'alert sent to security' : 'logged, car not locked'}</li>`).join('') ||
    '<li class="mut">No detections yet. Play the video.</li>');
}
async function cameraApproach(e) {
  if (watchGid == null) return;
  try {
    const r = await api('/cctv/approach', {guest_id: watchGid, person_track: e.person_track});
    watchLog.unshift({at: `0:${String(Math.floor(e.t)).padStart(2, '0')}`, track: e.person_track, alert: r.alert});
    await refresh();
  } catch (err) { toast(err.message); }
}
$('carparkVideo').addEventListener('timeupdate', () => {
  const t = $('carparkVideo').currentTime;
  if (t < lastVideoT) firedTracks.clear();        // looped or rewound: replay detections
  for (const e of carEvents) if (e.t > lastVideoT && e.t <= t && !firedTracks.has(e.person_track)) {
    firedTracks.add(e.person_track); cameraApproach(e);
  }
  lastVideoT = t;
});
$('watchGuest').addEventListener('change', () => { watchGid = +$('watchGuest').value; watchPinned = true; firedTracks.clear(); renderWatch(); });

// Club cameras: replay YOLO11 headcounts (static/CCTV/crowd_counts.json) in sync with each video.
let crowd = {};
const CROWD_LEVEL = {normal: ['Normal', 'ok'], busy: ['Busy', 'warn'], over: ['Over limit', 'bad']};
function renderCrowd(id, t = 0) {
  const c = crowd[id], el = $('crowd-' + id);
  if (!el) return;
  if (!c) { setHTML(el, '<span class="small mut">Crowd counts not loaded. Run <code>python -m haltkey.crowd</code>.</span>'); return; }
  let n = c.counts[0][1];
  for (const [ts, v] of c.counts) { if (ts > t) break; n = v; }
  const lv = n >= c.limit ? 'over' : n >= c.busy_from ? 'busy' : 'normal', [lab, cl] = CROWD_LEVEL[lv];
  setHTML(el, `<div class="crowd-count"><span class="small mut">People in view</span><b class="${cl}">${n}</b><span class="small mut">/ ${c.limit} limit</span><span class="chip ${cl}">${lab}</span></div>
    <div class="crowd-bar"><i class="${cl}" style="width:${Math.min(100, n / c.limit * 100)}%"></i></div>
    <p class="small mut">${lv === 'over' ? 'Over this view\'s limit: send floor staff to ease the crowd.' : lv === 'busy' ? 'Getting busy. Keep an eye on this area.' : 'Comfortable.'} Clip peak ${c.peak}, average ${c.average}.</p>`);
}
fetch('CCTV/crowd_counts.json').then(r => r.json()).then(j => { crowd = j.cameras || {}; Object.keys(crowd).forEach(id => renderCrowd(id)); })
  .catch(() => { renderCrowd('lvl1'); renderCrowd('lvl2'); });
for (const v of document.querySelectorAll('video[data-crowd]')) v.addEventListener('timeupdate', () => renderCrowd(v.dataset.crowd, v.currentTime));

const cctvVideos = [...document.querySelectorAll('video[data-cctv]')];
for (const video of cctvVideos) video.volume = .1;

const viewTabs = [...document.querySelectorAll('.view-tab')];
function selectView(tab) {
  if (tab.id !== 'tab-cctv') for (const video of cctvVideos) video.pause();
  for (const item of viewTabs) {
    const selected = item === tab;
    item.setAttribute('aria-selected', String(selected));
    item.tabIndex = selected ? 0 : -1;
    $(item.getAttribute('aria-controls')).hidden = !selected;
  }
  $('simControls').hidden = tab.id !== 'tab-operations';
  document.querySelector('.skip-link').href = '#' + (tab.id === 'tab-operations' ? 'workspace' : tab.getAttribute('aria-controls'));
  alertsOpen = tab.id === 'tab-alerts';
  if (tab.id === 'tab-report') { popIds.clear(); refreshReport(); }
  renderAlerts();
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

let dialogPatronId = null;
let dialogFromParking = false;
let selectedMap = venueMaps[0].id;
const mapNodes = new Map();
for (const map of venueMaps) {
  const section = document.createElement('section');
  section.className = 'map-panel';
  section.setAttribute('aria-label', map.name + ' patron map');
  section.hidden = map.id !== selectedMap;
  section.innerHTML = `<div class="row map-heading"><h3>${map.name}</h3><span class="small mut" data-map-count></span></div><div class="map-scroll"><div class="map-frame ${map.id === 'carpark' ? 'carpark-frame' : ''}"><img src="${map.image}" alt="${map.name} venue floor plan">${map.id === 'carpark' ? '<div class="parking-lots" aria-label="Car parking spaces"></div>' : ''}<div class="map-markers" aria-label="Patron positions"></div></div></div>${map.id === 'carpark' ? '<div class="parking-summary" aria-label="Parking occupancy"></div>' : ''}`;
  $('venueMapPanels').append(section);
  mapNodes.set(map.id, {section, layer: section.querySelector('.map-markers'), count: section.querySelector('[data-map-count]'), lots: map.id === 'carpark' ? section.querySelector('.parking-lots') : null, parkingSummary: map.id === 'carpark' ? section.querySelector('.parking-summary') : null});
}

function renderPatronMaps() {
  if (!S) return;
  const locations = S.guests.map(g => ({guest: g, ...patronLocation(g, S.t)}));
  $('mapTotal').textContent = `${S.guests.length} patrons · ${S.guests.length} circles across all maps`;
  $('mapTime').textContent = `Simulation time ${hm(S.t)}`;
  $('mapPause').textContent = S.speed === 0 ? 'Resume demo' : 'Pause demo';
  $('mapPause').setAttribute('aria-pressed', String(S.speed === 0));
  setHTML($('mapSwitch'), venueMaps.map(map => `<button class="btn" data-map-select="${map.id}" aria-pressed="${map.id === selectedMap}">${map.name} <span class="map-count">${locations.filter(p => p.map.id === map.id).length}</span></button>`).join(''));
  for (const map of venueMaps) {
    const patrons = locations.filter(p => p.map.id === map.id);
    const nodes = mapNodes.get(map.id);
    nodes.section.hidden = map.id !== selectedMap;
    nodes.count.textContent = `${patrons.length} patrons`;
    setHTML(nodes.layer, patrons.map(({guest: g}) => {
      const color = ['locked','voided'].includes(g.status) ? 'alert' : g.reading_paused ? 'caution' : g.status === 'monitoring' ? 'clear' : 'neutral';
      return `<button class="patron-marker ${color}" data-map-guest="${g.id}" aria-haspopup="dialog" aria-controls="patronDialog" aria-pressed="${g.id === sel}" aria-label="${esc(g.name)}, ${esc(map.name)}, ${ST[g.status][2]}"><span class="marker-label">${esc(g.name)}</span></button>`;
    }).join(''));
    for (const marker of nodes.layer.querySelectorAll('[data-map-guest]')) {
      const position = patrons.find(p => p.guest.id === +marker.dataset.mapGuest);
      marker.style.left = position.x.toFixed(3) + '%';
      marker.style.top = position.y.toFixed(3) + '%';
    }
  }
  renderParkingLots();
  const g = guest();
  setHTML($('mapPatron'), g ? `<div><b>${esc(g.name)}</b><p class="small mut">${patronLocation(g, S.t).map.name} · ${esc(g.plate)} · ${ST[g.status][2]}${g.reading_paused ? ' · reading paused' : ''}</p></div><button class="btn" data-monitor-id="${g.id}">Open patron in Operations</button>` : '<p class="mut">No patrons checked in yet.</p>');
  renderPatronDialog();
}

$('mapSwitch').addEventListener('click', e => {
  const button = e.target.closest('[data-map-select]');
  if (!button) return;
  selectedMap = button.dataset.mapSelect;
  renderPatronMaps();
});
$('venueMapPanels').addEventListener('click', e => {
  const marker = e.target.closest('[data-map-guest]') || e.target.closest('[data-lot-guest]');
  if (!marker) return;
  sel = +(marker.dataset.mapGuest || marker.dataset.lotGuest);
  dialogPatronId = sel;
  dialogFromParking = Boolean(marker.dataset.lotGuest);
  H = null;
  render();
  $('patronDialog').showModal();
  refresh();
});
$('mapPause').addEventListener('click', () => act('speed', S.speed === 0 ? 60 : 0));
$('monitorRows').addEventListener('click', e => {
  const button = e.target.closest('[data-patron-map]');
  if (button) showOnMap(+button.dataset.patronMap);
});
function showOnMap(id) {
  sel = id;
  H = null;
  selectedMap = patronLocation(guest(), S.t).map.id;
  render();
  selectView($('tab-monitoring'));
  $('tab-monitoring').focus();
  refresh();
}
$('mapPatron').addEventListener('click', e => {
  const button = e.target.closest('[data-monitor-id]');
  if (!button) return;
  selectView($('tab-operations'));
  $('tab-operations').focus();
});

function renderParkingLots() {
  const nodes = mapNodes.get('carpark');
  const lots = parkingLots(S.guests);
  const names = {open:'Free', in_use:'Occupied', locked:'Locked'};
  setHTML(nodes.lots, lots.map(lot => {
    const label = `${lot.id} · ${names[lot.state]}` + (lot.guest ? ` · ${lot.guest.plate} · ${lot.guest.name}` : ' · no vehicle');
    const tag = lot.guest ? 'button' : 'div';
    return `<${tag} class="parking-lot" style="left:${lot.x}%;top:${lot.y}%;width:${lot.width}%;height:${lot.height}%" title="${esc(label)}" ${lot.guest ? `data-lot-guest="${lot.guest.id}" aria-haspopup="dialog" aria-controls="patronDialog"` : 'role="img"'} aria-label="${esc(label)}"><img class="lot-shade" src="monitoring/LotAssets/lot_${lot.state}.png" alt="">${lot.guest ? '<img class="lot-car" src="monitoring/LotAssets/car_icon.png" alt="">' : ''}<span class="lot-label">${lot.id}</span></${tag}>`;
  }).join(''));
  const counts = Object.fromEntries(Object.keys(names).map(state => [state, lots.filter(lot => lot.state === state).length]));
  setHTML(nodes.parkingSummary, Object.entries(names).map(([state,name]) => `<span><img src="monitoring/LotAssets/lot_${state}.png" alt="">${name}: <b>${counts[state]}</b></span>`).join('') + '<span class="small mut">Release frees the space in this demo. Click a parked car for patron details.</span>');
}

function renderPatronDialog() {
  if (dialogPatronId === null || !S) return;
  const g = S.guests.find(patron => patron.id === dialogPatronId);
  if (!g) {
    $('patronDialog').close();
    dialogPatronId = null;
    return;
  }
  $('patronDialogName').textContent = dialogFromParking ? 'Vehicle details' : g.name;
  $('patronDialogContext').textContent = dialogFromParking ? 'Car park · simulated data' : 'Patron details · simulated data';
  $('patronDialogFooter').hidden = dialogFromParking;
  const bay = parkingLots(S.guests).find(lot => lot.guest?.id === g.id)?.id || (g.status === 'released' ? 'Free · vehicle departed' : 'No mapped space');
  if (dialogFromParking) {
    const details = [['Map location', 'Car park'], ['Vehicle', g.plate], ['Parking bay', bay], ['Owner', g.name]];
    setHTML($('patronDialogBody'), `<dl class="patron-facts">${details.map(([label,value]) => `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>`);
    return;
  }
  const [, color, status] = ST[g.status];
  const reading = g.reading == null ? 'No reading yet' : pc(g.reading);
  const readingNote = g.kiosk.returned ? 'Last reading · bracelet returned' : g.reading_paused ? 'Last reading · paused' : 'Current bracelet estimate';
  const trend = g.kiosk.returned || g.reading_paused || g.reading == null ? 'Not available' : g.slope > .0002 ? 'Rising' : g.slope < -.0002 ? 'Falling' : 'Steady';
  const bracelet = g.kiosk.returned ? 'Returned' : g.bracelet === 'broken' ? 'Clasp broken' : !g.skin_contact ? 'Off wrist · readings paused' : g.sensor_sensed ? 'Skin contact OK · Sensor ready' : 'Skin contact OK · Sensor not ready';
  const breath = g.kiosk.breath_pct == null ? 'Not taken' : pc(g.kiosk.breath_pct) + ' at ' + hm(g.kiosk.breath_t);
  const items = [
    ['Map location', patronLocation(g, S.t).map.name + ' · simulated'],
    ['Vehicle', g.plate],
    ['Parking bay', bay],
    ['Bracelet estimate', reading + ' · ' + readingNote + (g.reading_at == null ? '' : ' at ' + hm(g.reading_at))],
    ['Alcohol trend', trend],
    ['Bracelet checks', bracelet],
    ['Vehicle access', (g.access_label || g.access || 'Venue custody') + (g.slot ? ' · slot ' + g.slot : '') + (g.status === 'released' ? ' · released' : ' · held by venue')],
    ['Checked in', hm(g.check_in)],
    ['Drinks recorded by venue', String(g.drinks_served)],
    ['Checkout breath test', breath],
    ['Release limit', pc(S.limit)],
  ];
  setHTML($('patronDialogBody'), `<div class="popup-status"><span class="chip ${color}">${status}</span><span class="small mut">Updated at simulation time ${hm(S.t)}</span></div>
    ${g.why && ['locked','voided'].includes(g.status) ? `<p class="popup-reason">${esc(g.why)}</p>` : ''}
    <dl class="patron-facts">${items.map(([label, value]) => `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
    <p class="small mut popup-note">Bracelet estimates and map positions are simulated. Drink counts are venue records. Vehicle release still requires the checkout process.</p>`);
}
$('patronDialogClose').addEventListener('click', () => $('patronDialog').close());
$('patronDialog').addEventListener('close', () => { dialogPatronId = null; });
$('patronDialog').addEventListener('click', e => {
  if (e.target === $('patronDialog')) $('patronDialog').close();
});
$('patronDialogOperations').addEventListener('click', () => {
  $('patronDialog').close();
  selectView($('tab-operations'));
  $('tab-operations').focus();
});

$('driverContactBack').addEventListener('click', () => $('driverContactDialog').close());
$('driverContactDialog').addEventListener('click', e => {
  if (e.target === $('driverContactDialog')) $('driverContactDialog').close();
});
$('driverContactForm').addEventListener('submit', async e => {
  e.preventDefault();
  if ($('driverContactSave').disabled) return;
  $('driverContactSave').disabled = true;
  const gid = contactDialogGuestId;
  try {
    const contact = await api(`/guests/${gid}/driver/contacts`, {
      name: $('driverContactName').value.trim(), phone: $('driverContactPhone').value.trim(), source: $('driverContactSource').value,
    });
    driverSelections.set(gid, contact.id);
    $('driverContactDialog').close();
    await refresh();
  } catch (error) {
    $('driverContactError').textContent = error.message;
    $('driverContactError').hidden = false;
  } finally { $('driverContactSave').disabled = false; }
});

// Bridge for demo.js (this file is block-scoped).
window.haltkey = {
  api, refresh, toast, selectAudience, selectView, pc, hm, $,
  get state() { return S; },
  select(id) { sel = id; },
  setDemoGuest(id) { demoGid = id; },
  watch(id) { watchGid = id; watchPinned = id != null; firedTracks.clear(); watchLog.length = 0; },
  cameraAlerted: () => watchLog.some(e => e.alert),
  ackOpenAlerts: async (gid, kind, staff) => { for (const a of S.alerts) if (a.guest_id === gid && a.kind === kind && !a.ack_by && a.closed_at == null) await api(`/alerts/${a.id}/ack`, {staff_id: staff}); },
};

// Links from the Bracelet 3D page: /#security opens Security view, /#security-alerts its Alerts tab, and so on.
const deepLink = location.hash.match(/^#security(?:-(operations|alerts|patrons|monitoring|report|cctv))?$/);
if (deepLink) {
  selectAudience('security');
  if (deepLink[1]) selectView($('tab-' + deepLink[1]));
  history.replaceState(null, '', location.pathname);
}

refresh(); setInterval(() => { if (!busy) refresh(); }, 500);
}
