const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm'), assert = require('node:assert/strict');
const root = path.join(__dirname, '../static');
const html = fs.readFileSync(path.join(root,'index.html'),'utf8');
class Element {
  constructor(id='') {this.id=id;this.value='';this.hidden=false;this.attrs={};this.handlers={};this.style={};this.dataset={};this.children=[];this.clientWidth=0;this._html='';this.markers=[];}
  showModal(){this.open=true}
  close(){this.open=false;for(const handler of this.handlers.close??[])handler()}
  reset(){this.resetCalled=true}
  contains(){return false} focus(){} setAttribute(k,v){this.attrs[k]=v} getAttribute(k){return this.attrs[k]}
  addEventListener(k,f){(this.handlers[k]??=[]).push(f)} append(el){this.children.push(el)}
  set innerHTML(value){this._html=value;this.markers=[...value.matchAll(/data-map-guest="(\d+)"/g)].map(m=>{const e=new Element();e.dataset.mapGuest=m[1];return e;});}
  get innerHTML(){return this._html}
  querySelector(selector){return (this.queries??={})[selector]??=new Element();}
  querySelectorAll(selector){return selector==='[data-map-guest]'?this.markers:[];}
}
const els=Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(m=>[m[1],new Element(m[1])]));
const tabs=['operations','patrons','monitoring','cctv'].map(n=>els['tab-'+n]);tabs.forEach(t=>t.attrs['aria-controls']=t.id.replace('tab-','view-'));
const videos=Array.from({length:3},()=>({volume:1,pauses:0,pause(){this.pauses++}}));
const document={body:{dataset:{audience:'security'}},activeElement:null,getElementById:id=>els[id],createElement:()=>new Element(),querySelectorAll:selector=>selector==='.view-tab'?tabs:selector==='video[data-cctv]'?videos:[],querySelector:()=>new Element(),addEventListener(k,f){((this.handlers??={})[k]??=[]).push(f)}};
let source=fs.readFileSync(path.join(root,'app.js'),'utf8');
source=source.replace('refresh(); setInterval(() => { if (!busy) refresh(); }, 500);','globalThis.test={act,render,renderPatronMaps,mapNodes,selectView,state(s){S=s},location:patronLocation,maps:venueMaps};');
let requests=0;
const context={document,ResizeObserver:class{observe(){}},fetch:()=>{requests++;return new Promise(()=>{})},location:{hash:'',pathname:'/'},history:{replaceState(){}}};context.window=context;vm.createContext(context);
vm.runInContext(fs.readFileSync(path.join(root,'tracking.js'),'utf8')+'\n'+source,context);
const makeGuest=id=>({id,name:'Patron '+id,plate:'PLATE '+id,status:'monitoring',bracelet:'on',skin_contact:true,sensor_sensed:true,sweat_detected:true,reading_paused:false,reading:0,slope:0,check_in:0,drinks_served:0,kiosk:{returned:false}});
const state={guests:[1,2,3,4,5].map(makeGuest),t:70,start_minute:1200,speed:60,limit:.08,predictive:true,drinks:{},events:[],kpis:{}};
context.test.state(state);context.test.render();
for(const label of ['Book a ride home','Hand keys to a designated driver','Park overnight']) assert.ok(els.phone.innerHTML.includes(label));
assert.equal(state.guests[0].status,'monitoring');
console.log('PASS: all home travel options are visible immediately, before any alcohol lock or saved plan.');

assert.ok(videos.every(video=>video.volume===.1));
const pauses=videos[0].pauses;
context.test.selectView(tabs[3]);assert.equal(videos[0].pauses,pauses);
context.test.selectView(tabs[2]);assert.ok(videos.every(video=>video.pauses===pauses+1));
assert.equal((html.match(/<video data-cctv/g)||[]).length,3);
const cameraSources=[...html.matchAll(/<source src="CCTV\/([^"]+)"/g)].map(m=>m[1]);
assert.deepEqual(cameraSources,['ClubLvl1_ai.mp4','ClubLvl2_ai.mp4','Carpark_CCTV_ai.mp4']);
for(const filename of cameraSources) assert.ok(fs.existsSync(path.join(root,'CCTV',filename)),filename+' is missing');
console.log('PASS: three CCTV sources, 10% default volume and pause when leaving CCTV.');
state.guests[0].status='ride';state.guests[0].ride_eta=90;context.test.render();
assert.ok(els.phone.innerHTML.includes('Cancel ride booking'));
assert.ok(els.phone.innerHTML.includes('data-act="cancel-ride"'));
assert.ok(els.phone.innerHTML.includes('Back to home'));
const beforeNavigation=requests, bookedEta=state.guests[0].ride_eta;
context.test.act('guest-home');
assert.ok(els.phone.innerHTML.includes('Car locked'));
assert.ok(els.phone.innerHTML.includes('View ride booking'));
assert.ok(els.phone.innerHTML.includes('Hand keys to a designated driver'));
assert.ok(els.phone.innerHTML.includes('Park overnight'));
assert.ok(!els.phone.innerHTML.includes('Back to home'));
assert.equal(state.guests[0].status,'ride');
assert.equal(state.guests[0].ride_eta,bookedEta);
assert.equal(requests,beforeNavigation);
context.test.render();assert.ok(els.phone.innerHTML.includes('View ride booking'));
context.test.act('guest-booking');
assert.ok(els.phone.innerHTML.includes('Back to home'));
assert.ok(els.phone.innerHTML.includes('Driver arriving'));
assert.equal(requests,beforeNavigation);
console.log('PASS: Back to home and View ride booking preserve booking/ETA, survive polling, and send no cancellation request.');

state.guests[0].status='locked';context.test.render();
assert.ok(!els.phone.innerHTML.includes('Cancel ride booking'));
assert.ok(els.phone.innerHTML.includes('Book a ride home'));
assert.ok(els.phone.innerHTML.includes('Park overnight'));
state.guests[0].status='monitoring';context.test.render();

for(const status of ['driver','overnight']) {
  state.guests[0].status=status;context.test.render();
  context.test.act('guest-home');
  assert.ok(els.phone.innerHTML.includes('data-v="ride"'));
  assert.ok(els.phone.innerHTML.includes('data-v="driver"'));
  assert.ok(els.phone.innerHTML.includes('data-v="overnight"'));
  assert.ok(els.phone.innerHTML.includes('guest-screen-nav'));
  context.test.act('guest-booking');
  assert.ok(els.phone.innerHTML.includes('Back to home'));
  assert.equal(state.guests[0].status,status);
}
state.guests[0].status='monitoring';context.test.render();
console.log('PASS: all three travel choices on saved-plan home screens and consistent navigation for ride, driver and overnight.');
state.guests[0].status='released';context.test.render();
assert.ok(els.phone.innerHTML.includes('Back to home'));
const beforeBack=requests;context.test.act('guest-home');
assert.equal(state.guests[0].status,'released');assert.equal(requests,beforeBack);
assert.ok(!els.phone.innerHTML.includes('Back to home'));
assert.ok(!html.includes('data-back-operations'));
assert.ok(!html.includes('Back to map'));
state.guests[0].status='monitoring';context.test.render();
console.log('PASS: guest home buttons retained; added security back controls removed.');


function markers(){return [...context.test.mapNodes.values()].flatMap(n=>n.layer.markers);}
assert.equal(markers().length,state.guests.length);
assert.equal(new Set(markers().map(m=>m.dataset.mapGuest)).size,5);
assert.ok(els.mapTotal.textContent.includes('5 circles'));
assert.ok(els.monitorRows.innerHTML.includes('data-patron-map="5"'));
assert.deepEqual([...context.test.mapNodes.values()].map(n=>n.layer.markers.length),[2,2,1]);
const marker=markers()[0], before={...marker.style};state.t+=1;context.test.render();
assert.equal(markers()[0],marker);assert.notDeepEqual(marker.style,before);
state.speed=0;const paused={...marker.style};context.test.render();assert.deepEqual(marker.style,paused);
assert.equal(els.mapPause.textContent,'Resume demo');
state.guests.push(makeGuest(6));context.test.render();assert.equal(markers().length,6);
state.guests=state.guests.filter(g=>g.id!==2);context.test.render();assert.equal(markers().length,5);
assert.ok(!markers().some(m=>m.dataset.mapGuest==='2'));
state.guests[0].name='<script>';context.test.render();assert.ok(context.test.mapNodes.get('level1').layer.innerHTML.includes('&lt;script&gt;'));
for(let t=0;t<1000;t+=3){for(const g of state.guests){const p=context.test.location(g,t);assert.ok(p.x>=0&&p.x<=100&&p.y>=0&&p.y<=100);if(p.map.id==='level2')assert.ok(!(p.x>30&&p.x<70&&p.y>27&&p.y<58),'Marker entered Level 2 void');}}
const mapButton={dataset:{patronMap:'3'}};for(const handler of els.monitorRows.handlers.click)handler({target:{closest:s=>s==='[data-patron-map]'?mapButton:null}});
assert.equal(els['view-monitoring'].hidden,false);assert.equal(context.test.mapNodes.get('carpark').section.hidden,false);

const dotEvent={target:{closest:()=>({dataset:{mapGuest:'3'}})}};
for(const handler of els.venueMapPanels.handlers.click)handler(dotEvent);
assert.equal(els.patronDialog.open,true);
assert.equal(els.patronDialogName.textContent,'Patron 3');
assert.ok(els.patronDialogBody.innerHTML.includes('0.000%'));
assert.ok(els.patronDialogBody.innerHTML.includes('Sensor ready'));
assert.ok(els.patronDialogBody.innerHTML.includes('Car park'));
const selected=state.guests.find(g=>g.id===3);
selected.reading_paused=true;selected.skin_contact=false;selected.bracelet='removed';selected.reading=.07;selected.reading_at=80;
state.t=90;context.test.render();
assert.ok(els.patronDialogBody.innerHTML.includes('Last reading · paused'));
assert.ok(els.patronDialogBody.innerHTML.includes('Off wrist'));
selected.status='locked';selected.why='<script>Locked</script>';context.test.render();
assert.ok(els.patronDialogBody.innerHTML.includes('&lt;script&gt;Locked'));
for(const handler of els.patronDialogClose.handlers.click)handler();
assert.equal(els.patronDialog.open,false);
const closedBody=els.patronDialogBody.innerHTML;state.t+=1;context.test.render();assert.equal(els.patronDialogBody.innerHTML,closedBody);
for(const handler of els.venueMapPanels.handlers.click)handler(dotEvent);
for(const handler of els.patronDialogOperations.handlers.click)handler();
assert.equal(els.patronDialog.open,false);assert.equal(els['view-operations'].hidden,false);
for(const handler of els.venueMapPanels.handlers.click)handler(dotEvent);
for(const handler of els.patronDialog.handlers.click)handler({target:els.patronDialog});
assert.equal(els.patronDialog.open,false);
for(const handler of els.venueMapPanels.handlers.click)handler(dotEvent);
state.guests=state.guests.filter(g=>g.id!==3);context.test.renderPatronMaps();assert.equal(els.patronDialog.open,false);
console.log('PASS: dot opens correct live patron dialog, zero reading, paused state, escaped alert reason, close/backdrop, Operations link, and removed-patron dismissal.');


assert.ok(context.test.mapNodes.get('carpark').lots.innerHTML.includes('lot_in_use.png'));
assert.ok(context.test.mapNodes.get('carpark').lots.innerHTML.includes('lot_open.png'));
assert.ok(context.test.mapNodes.get('carpark').lots.innerHTML.includes('car_icon.png'));
state.guests[0].status='locked';context.test.render();
assert.ok(context.test.mapNodes.get('carpark').lots.innerHTML.includes('lot_locked.png'));
const lotEvent={target:{closest:selector=>selector==='[data-lot-guest]'?{dataset:{lotGuest:'1'}}:null}};
for(const handler of els.venueMapPanels.handlers.click)handler(lotEvent);
assert.equal(els.patronDialog.open,true);
assert.ok(els.patronDialogBody.innerHTML.includes('A01'));
assert.equal((els.patronDialogBody.innerHTML.match(/<dt>/g)||[]).length,4);
assert.ok(els.patronDialogBody.innerHTML.includes('<dt>Owner</dt>'));
assert.ok(els.patronDialogBody.innerHTML.includes('Car park'));
assert.ok(!els.patronDialogBody.innerHTML.includes('Bracelet estimate'));
assert.equal(els.patronDialogFooter.hidden,true);
for(const handler of els.patronDialogClose.handlers.click)handler();
const patronEvent={target:{closest:selector=>selector==='[data-map-guest]'?{dataset:{mapGuest:'1'}}:null}};
for(const handler of els.venueMapPanels.handlers.click)handler(patronEvent);
assert.ok(els.patronDialogBody.innerHTML.includes('Bracelet estimate'));
assert.equal(els.patronDialogFooter.hidden,false);
for(const handler of els.patronDialogClose.handlers.click)handler();
state.guests[0].status='released';context.test.render();
assert.ok(!context.test.mapNodes.get('carpark').lots.innerHTML.includes('data-lot-guest="1"'));
console.log('PASS: parking assets rendered, live lock shading, parked-car popup and car removal after release.');


const driverGuest=state.guests[0];
driverGuest.status='driver';driverGuest.kiosk.returned=false;
driverGuest.driver_contacts=[{id:1,name:'Alex <Friend>',phone:'0000 0101',source:'here'},{id:2,name:'Jamie',phone:'0000 0102',source:'contact'}];
driverGuest.driver_request=null;
context.test.act('guest-booking');context.test.render();
assert.ok(els.phone.innerHTML.includes('Simulate call'));
assert.ok(els.phone.innerHTML.includes('Simulate message'));
assert.ok(els.phone.innerHTML.includes('Add trusted driver'));
assert.ok(els.phone.innerHTML.includes('Alex &lt;Friend&gt;'));
assert.ok(!els.phone.innerHTML.includes('tel:')&&!els.phone.innerHTML.includes('sms:'));
assert.ok(els.kiosk.innerHTML.includes('data-v="pass" disabled'));
context.test.act('driver-add');assert.equal(els.driverContactDialog.open,true);
els.driverContactName.value='Draft contact';context.test.render();assert.equal(els.driverContactName.value,'Draft contact');
for(const handler of els.driverContactBack.handlers.click)handler();assert.equal(els.driverContactDialog.open,false);
driverGuest.driver_request={contact_id:1,channel:'message',state:'waiting',identity_verified:false,breath_pct:null};context.test.render();
assert.ok(els.phone.innerHTML.includes('Simulate acceptance'));assert.ok(els.phone.innerHTML.includes('Simulate decline'));assert.ok(els.phone.innerHTML.includes('Simulate no response'));
driverGuest.driver_request.state='accepted';context.test.render();assert.ok(els.phone.innerHTML.includes('Simulate driver arrival'));
driverGuest.driver_request.state='arrived';context.test.render();assert.ok(els.kiosk.innerHTML.includes('Confirm driver identity'));
assert.ok(els.kiosk.innerHTML.includes('data-v="pass" disabled'));
driverGuest.driver_request.identity_verified=true;context.test.render();assert.ok(els.kiosk.innerHTML.includes('data-v="pass" disabled'));
driverGuest.kiosk.returned=true;context.test.render();assert.ok(els.kiosk.innerHTML.includes('data-v="pass" >'));
driverGuest.driver_request.breath_pct=.12;context.test.render();assert.ok(els.phone.innerHTML.includes('Vehicle remains held'));
const driverRequests=requests;context.test.act('guest-home');assert.equal(driverGuest.driver_request.state,'arrived');assert.equal(requests,driverRequests);
assert.ok(els.phone.innerHTML.includes('View designated driver'));
context.test.act('guest-booking');driverGuest.driver_request.state='declined';context.test.render();assert.ok(els.phone.innerHTML.includes('Simulate message'));
console.log('PASS: trusted contacts, safe simulated call/message UI, draft persistence, responses/arrival, staff verification/bracelet gates, failed driver feedback and Back to home.');


const nudged=state.guests[0];nudged.status='monitoring';nudged.nudge=true;nudged.risk=.81;nudged.forecast_horizon_min=30;nudged.forecast_pct=.084;
els.phone.inert=false;els.phone.scrollTop=320;
const beforeAdviceRequests=requests, beforeAdviceFocus=document.activeElement;
context.test.render();
assert.ok(els.phone.innerHTML.includes('View advice'));
assert.ok(els.phone.innerHTML.includes('aria-expanded="false"'));
assert.ok(els.phone.innerHTML.includes('class="nudge-advice" hidden'));
assert.ok(!els.phone.innerHTML.includes('class="nudge" role="alert"'));
assert.equal(els.phone.scrollTop,320);assert.equal(els.phone.inert,false);
context.test.act('nudge-toggle');
assert.ok(els.phone.innerHTML.includes('Minimize'));assert.ok(els.phone.innerHTML.includes('aria-expanded="true"'));
assert.ok(els.phone.innerHTML.includes('Book a ride home now'));assert.equal(els.phone.scrollTop,320);
nudged.risk=.85;context.test.render();assert.ok(els.phone.innerHTML.includes('aria-expanded="true"'));
context.test.act('nudge-toggle');context.test.render();assert.ok(els.phone.innerHTML.includes('aria-expanded="false"'));
assert.equal(nudged.nudge,true);assert.equal(requests,beforeAdviceRequests);assert.equal(document.activeElement,beforeAdviceFocus);assert.equal(els.phone.inert,false);
context.test.selectView(tabs[2]);assert.equal(els['view-monitoring'].hidden,false);
context.test.selectView(tabs[0]);assert.equal(els['view-operations'].hidden,false);
context.test.act('nudge-toggle');nudged.nudge=false;context.test.render();nudged.nudge=true;context.test.render();
assert.ok(els.phone.innerHTML.includes('aria-expanded="false"'));
console.log('PASS: compact non-modal advisory, local expand/minimize, stable scroll and focus during polling, normal tab access, no API side effects and fresh-warning reset.');

state.guests=[];context.test.renderPatronMaps();assert.equal(markers().length,0);
assert.ok(els.mapTotal.textContent.includes('0 circles'));
assert.ok(els.mapPatron.innerHTML.includes('No patrons'));
console.log('PASS: one marker per patron; map counts; check-ins/removals; movement/pause; stable marker nodes; escaped names; Level 2 void avoidance; patron-to-map navigation; empty maps.');

// The previous night’s result must not make the morning test step look complete.
for(const status of ['ride','overnight']) {
  state.guests=[makeGuest(1)];state.t=660;state.pickup_from=660;
  const g=state.guests[0];g.status=status;
  Object.assign(g.kiosk,{returned:true,breath_pct:0,breath_t:120});
  context.test.render();
  assert.ok(els.kiosk.innerHTML.includes('Previous test: 0.000% at 22:00'));
  assert.ok(els.kiosk.innerHTML.includes('Fresh collection test required'));
  assert.ok(!els.kiosk.innerHTML.includes('class="step done"><span class="n">2 · Breath test'));
  Object.assign(g.kiosk,{breath_pct:.12,breath_t:660});context.test.render();
  assert.ok(!els.kiosk.innerHTML.includes('Previous test:'));
  assert.ok(els.kiosk.innerHTML.includes('0.120%'));
  assert.ok(els.simbar.innerHTML.includes('Advance to retest (demo)'));
  g.kiosk.returned=false;context.test.render();
  assert.ok(els.kiosk.innerHTML.includes('data-act="morning" disabled'));
}
console.log('PASS: previous tests are labelled, a fresh collection test is required, and failed pickup exposes the retest demo control.');
