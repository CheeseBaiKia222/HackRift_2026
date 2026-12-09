const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), assert = require('node:assert/strict');
const root = path.join(__dirname, '../static');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
class Element {
  constructor(id = '') { this.id = id; this.value = ''; this.hidden = false; this.attrs = {}; this.handlers = {}; this.style = {}; this.dataset = {}; this.innerHTML = ''; this.textContent = ''; }
  contains() { return false } focus() {} append() {} close() {}
  setAttribute(k, v) { this.attrs[k] = v } getAttribute(k) { return this.attrs[k] }
  addEventListener(k, f) { (this.handlers[k] ??= []).push(f) }
  querySelector(s) { return (this.queries ??= {})[s] ??= new Element() } querySelectorAll() { return [] }
}
const els = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m => [m[1], new Element(m[1])]));
const tabs = [...html.matchAll(/class="view-tab" id="([^"]+)"/g)].map(m => els[m[1]]);
tabs.forEach(t => t.attrs['aria-controls'] = t.id.replace('tab-', 'view-'));
const document = {body: {dataset: {}}, activeElement: null, getElementById: id => els[id], createElement: () => new Element(),
  querySelectorAll: s => s === '.view-tab' ? tabs : [], querySelector: () => new Element(), addEventListener() {}};
const start = 'refresh(); setInterval(() => { if (!busy) refresh(); }, 500);';
const app = fs.readFileSync(path.join(root, 'app.js'), 'utf8');
assert.ok(app.includes(start));
const requests = [];
const context = {document, ResizeObserver: class { observe() {} }, fetch: (url, options = {}) => { requests.push([url, options.body]); return new Promise(() => {}) }};
context.window = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(root, 'tracking.js'), 'utf8') + '\n' +
  app.replace(start, 'globalThis.test={act,render,selectView,state(s){S=s}};'), context);
const {act, render, selectView, state: setState} = context.test;

const guest = id => ({id, name: 'Patron ' + id, plate: 'PLATE ' + id, status: 'monitoring', bracelet: 'on', skin_contact: true, sensor_sensed: true,
  sweat_detected: true, reading_paused: false, reading: 0, slope: 0, check_in: 0, drinks_served: 0, kiosk: {returned: false}});
const alert = (id, team, title = 'Alert ' + id) => ({id, t: 70, guest_id: 1, kind: 'lock', team, title, msg: 'Message', ack_by: null, ack_at: null, closed_at: null});
const state = {guests: [guest(1), guest(2)], t: 70, start_minute: 1200, speed: 60, limit: .08, predictive: true, drinks: {}, events: [], kpis: {}};
setState(state);

render();
assert.ok(els.alertList.innerHTML.includes('Restart the Haltkey server'));
assert.ok(els.alertPops.hidden !== false || !els.alertPops.innerHTML);
console.log('PASS: an older server without alerts still renders.');

state.staff = [{id: 'manager', name: 'Duty manager', team: 'all'}, {id: 'chloe', name: 'Chloe', team: 'bar'}];
state.alerts = [alert(1, 'security')];
render();
assert.equal(els.alertCount.textContent, 1);
assert.ok(els.alertPops.hidden);
state.alerts = [alert(3, 'bar'), alert(2, 'security', '<img onerror=x>'), ...state.alerts];
render();
assert.ok(!els.alertPops.hidden);
assert.ok(!els.alertPops.innerHTML.includes('Alert 1'));
assert.ok(els.alertPops.innerHTML.includes('Alert 3') && els.alertPops.innerHTML.includes('&lt;img onerror=x&gt;'));
assert.ok(!els.alertPops.innerHTML.includes('<img') && !els.alertList.innerHTML.includes('<img'));
assert.ok(els.alertLive.textContent.includes('Alert 3'));
console.log('PASS: only new alerts pop up, earlier ones just count, and text is escaped.');

els.alertStaff.value = 'chloe';
els.alertStaff.handlers.change.forEach(f => f());
assert.equal(els.alertCount.textContent, 1);
assert.ok(els.alertList.innerHTML.includes('Alert 3') && !els.alertList.innerHTML.includes('Alert 1'));
assert.ok(!els.alertPops.innerHTML.includes('&lt;img'));
act('alert-dismiss', '3');
assert.ok(els.alertPops.hidden);
assert.equal(els.alertCount.textContent, 1);
console.log('PASS: staff see their own team, and dismissing a pop-up keeps the alert open.');

state.alerts[0].ack_by = 'Chloe'; state.alerts[0].ack_at = 71; render();
assert.ok(els.alertCount.hidden);
assert.ok(els.alertList.innerHTML.includes('Chloe responded at 21:11'));
assert.ok(!els.alertList.innerHTML.includes('data-act="ack"'));
console.log('PASS: a claimed alert leaves the count and shows who responded.');

els.alertStaff.value = 'manager';
els.alertStaff.handlers.change.forEach(f => f());
state.t = 200; state.alerts = [alert(4, 'security'), ...state.alerts]; render();
assert.ok(!els.alertPops.hidden);
state.t = 70; state.alerts = [alert(1, 'security')]; render();
assert.ok(els.alertPops.hidden);
state.t = 80; state.alerts = [alert(2, 'security'), ...state.alerts]; render();
assert.ok(els.alertPops.innerHTML.includes('Alert 2'));
selectView(els['tab-alerts']);
assert.ok(els.alertPops.hidden);
console.log('PASS: a demo reset clears pop-ups, new ones still appear, and the Alerts tab hides them.');

act('ack', '2');
assert.deepEqual(requests.at(-1), ['/api/alerts/2/ack', '{"staff_id":"manager"}']);
console.log('PASS: I’m on it sends the chosen staff member.');
