'use strict';
// Scripted on-stage demo. Drives the live app through one guest's night using the same API
// the buttons use, so every number on screen (AI risk, lock, camera alert, breath test) is real.
// Talks to app.js through window.haltkey.
{
const hk = window.haltkey;
const { $, api, refresh, toast, pc, hm, selectAudience, selectView } = hk;

const demo = { on: false, step: -1, auto: false, timer: null, running: false, gid: null };
const AUTO_DELAY_MS = 9000;
const me = () => hk.state.guests.find(g => g.id === demo.gid);
const first = () => me().name.split(' ')[0];
const G = path => `/guests/${demo.gid}${path}`;
const wait = ms => new Promise(r => setTimeout(r, ms));
const show = (audience, tabId, el) => {
  if (document.body.dataset.audience !== audience) selectAudience(audience);
  selectView($(tabId));
  if (el) $(el).scrollIntoView({ behavior: 'smooth', block: 'center' });
};
async function drink(kind, thenMinutes) {
  await api(G('/drinks'), { kind });
  if (thenMinutes) await api('/clock/skip', { minutes: thenMinutes });
}

const STEPS = [
  { title: 'Arrival: the car is held from the start',
    run: async () => {
      const r = await api('/demo/start', {});
      demo.gid = r.guest_id; hk.select(demo.gid); hk.setDemoGuest(demo.gid);
      show('guest', 'tab-operations', 'phone');
    },
    text: () => `${first()} checks in at ${hk.state.venue}. He gets a bracelet and his car key goes into the smart locker. ` +
      'No car leaves without a sober checkout.' },

  { title: 'First drinks: the bracelet lags behind',
    run: async () => { await drink('beer', 15); await drink('cocktail', 15); show('guest', 'tab-operations', 'phone'); },
    text: () => `Over 30 minutes he has a beer and a cocktail. His bracelet still reads ${pc(me().reading)}: ` +
      'alcohol takes about 40 minutes to reach the skin.' },

  { title: 'AI nudge: warned before he is over',
    run: async () => {
      await drink('cocktail');
      await api('/demo/advance', { guest_id: demo.gid, until: 'nudge', max_minutes: 60 });
      show('guest', 'tab-operations', 'phone');
    },
    text: () => { const g = me();
      return `On his third drink, our XGBoost model gives a ${Math.round(g.risk * 100)}% chance he passes the limit within ` +
        `30 minutes, while the bracelet still reads ${pc(g.reading)}. It offers a ride home now.`; } },

  { title: 'Security sees the same risk',
    run: async () => show('security', 'tab-operations', 'rows'),
    text: () => 'Staff see an AI risk score for every guest, so they can check in early, ' +
      'not when someone is already at the car park.' },

  { title: 'He ignores the nudge',
    run: async () => { await api(G('/nudge/snooze'), {}); await drink('shot'); show('guest', 'tab-operations', 'phone'); },
    text: () => `${first()} taps "Remind me in 20 min" and orders a shot.` },

  { title: 'Car locked, before he reaches it',
    run: async () => {
      await api('/demo/advance', { guest_id: demo.gid, until: 'locked', max_minutes: 120 });
      show('security', 'tab-operations', 'rows');
    },
    text: () => { const g = me();
      return `At ${hm(hk.state.t)} his bracelet trend crosses the line, so Haltkey locks his car. ` +
        'Security and the bar get an alert. No one had to confront him.'; } },

  { title: 'YOLO11 spots him at his car',
    run: async () => {
      show('security', 'tab-cctv', 'carparkVideo');
      hk.watch(demo.gid);
      const v = $('carparkVideo');
      v.muted = true; v.currentTime = 1.5;
      await v.play().catch(() => {});
      for (let i = 0; i < 40 && !hk.cameraAlerted(); i++) await wait(100);
      await refresh();
      await hk.ackOpenAlerts(demo.gid, 'camera', 'aisha');
    },
    text: () => `He heads to his car anyway. YOLO11 tracks people in the car park, sees someone at ${first()}'s ` +
      'locked car and alerts security. Aisha taps "I\'m on it" and heads out.' },

  { title: 'Kiosk: the breath test confirms it',
    run: async () => {
      $('carparkVideo').pause();
      await api(G('/kiosk/return'), {});
      await api(G('/kiosk/breath'), {});
      show('security', 'tab-operations', 'kiosk');
    },
    text: () => { const k = me().kiosk;
      return `He returns the bracelet and blows ${pc(k.breath_pct)}, over the ${pc(hk.state.limit)} limit. ` +
        'The car stays locked. The breath test is always the final gate.'; } },

  { title: 'Home safe',
    run: async () => { await api(G('/alternative'), { choice: 'ride' }); show('guest', 'tab-operations', 'phone'); },
    text: () => `${first()} books a ride from the app. His car stays safe overnight and he collects it tomorrow ` +
      'with a sober reading.' },

  { title: 'Next morning: sober pickup',
    run: async () => {
      await api('/clock/morning', {});
      await api(G('/kiosk/morning'), {});
      show('security', 'tab-operations', 'kiosk');
    },
    text: () => { const g = me(), k = g.kiosk;
      return `At ${hm(hk.state.t)} the next morning, ${first()} comes back for his car. He blows ${pc(k.breath_pct)}, ` +
        (g.status === 'released' ? 'well under the limit, and his key is released. The loop closes with a sober driver.'
          : 'still over the limit, so the car stays held until a retest passes.'); } },

  { title: 'One night, four layers of protection',
    run: async () => show('security', 'tab-operations', 'kpis'),
    text: () => 'AI nudge before the limit → car locked before the car park → camera alert at the car → ' +
      'breath test at checkout. He got home, and so did everyone else on the road.' },

  { title: 'The venue\'s night report',
    run: async () => { show('security', 'tab-report'); window.scrollTo({ top: 0, behavior: 'smooth' }); },
    text: () => 'The night report updates live and goes to the manager at closing: zero cars released over the limit, who was held back, ' +
      'what the AI and cameras caught, and how every guest got home. That is what a venue pays for.' },
];

function paint() {
  const s = STEPS[demo.step];
  $('demoStep').textContent = `Step ${demo.step + 1} of ${STEPS.length}`;
  $('demoTitle').textContent = s.title;
  try { $('demoText').textContent = s.text(); } catch { $('demoText').textContent = ''; }
  $('demoNext').textContent = demo.running ? 'Working…' : demo.step === STEPS.length - 1 ? 'Finish' : 'Next ▶';
  $('demoNext').disabled = demo.running;
}

async function next() {
  if (!demo.on || demo.running) return;
  clearTimeout(demo.timer);
  if (demo.step === STEPS.length - 1) return exitDemo();
  demo.step += 1; demo.running = true; paint();
  try { await STEPS[demo.step].run(); await refresh(); }
  catch (e) { toast(`Demo step failed: ${e.message}`); }
  demo.running = false; paint();
  if (demo.auto) demo.timer = setTimeout(next, AUTO_DELAY_MS);
}

function startDemo() {
  Object.assign(demo, { on: true, step: -1, auto: false, running: false });
  setAuto(false);
  document.body.classList.add('demo-running');
  $('demoBar').hidden = false;
  next();
}

async function exitDemo() {
  clearTimeout(demo.timer);
  Object.assign(demo, { on: false, auto: false, running: false });
  hk.setDemoGuest(null); hk.watch(null);
  $('demoBar').hidden = true;
  document.body.classList.remove('demo-running');
  $('carparkVideo').pause();
  try { await api('/clock', { speed: 60 }); await refresh(); } catch (e) { toast(e.message); }
}

function setAuto(on) {
  demo.auto = on;
  $('demoAuto').setAttribute('aria-pressed', String(on));
  $('demoAuto').textContent = on ? 'Pause auto-play' : 'Auto-play';
  clearTimeout(demo.timer);
  if (on && demo.on && !demo.running) demo.timer = setTimeout(next, 1500);
}

$('demoStart').addEventListener('click', startDemo);
$('demoNext').addEventListener('click', next);
$('demoExit').addEventListener('click', exitDemo);
$('demoAuto').addEventListener('click', () => setAuto(!demo.auto));
document.addEventListener('keydown', e => {
  if (!demo.on || e.target.closest('input, select, textarea, [contenteditable]')) return;
  if (e.key === 'ArrowRight' || (e.key === ' ' && !e.target.closest('button'))) { e.preventDefault(); next(); }
  if (e.key === 'Escape') { e.preventDefault(); exitDemo(); }
});
}
