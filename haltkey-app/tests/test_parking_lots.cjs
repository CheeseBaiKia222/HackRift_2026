const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync(path.join(__dirname,'../static/tracking.js'),'utf8');
const context={};vm.createContext(context);vm.runInContext(code+';globalThis.test={parkingBays,parkingLots};',context);
const {parkingBays,parkingLots}=context.test;
assert.equal(parkingBays.length,106);assert.equal(new Set(parkingBays.map(b=>b.id)).size,106);
let guests=[1,2,3,4,5].map(id=>({id,status:'monitoring',plate:'CAR'+id,name:'Patron '+id}));
let lots=parkingLots(guests);
assert.equal(lots.filter(l=>l.state==='in_use').length,5);assert.equal(lots.filter(l=>l.state==='open').length,101);
guests[0].status='locked';lots=parkingLots(guests);assert.equal(lots[0].state,'locked');
for(const status of ['voided','ride','driver','overnight']){guests[0].status=status;assert.equal(parkingLots(guests)[0].state,'locked');}
guests[0].status='released';lots=parkingLots(guests);assert.equal(lots[0].state,'open');assert.equal(lots[0].guest,undefined);assert.equal(lots[1].guest.id,2);
guests[1].parking_bay='F16';lots=parkingLots(guests);assert.equal(lots.find(l=>l.id==='F16').guest.id,2);assert.equal(lots.find(l=>l.id==='A02').state,'open');
assert.ok(parkingLots([]).every(l=>l.state==='open'));
assert.ok(parkingBays.every(b=>b.x>0&&b.y>0&&b.x+b.width<100&&b.y+b.height<100));
console.log('PASS: 106 aligned bay bounds, occupied/locked/free states, held alternatives, release, stable legacy assignments and server bay assignment.');
