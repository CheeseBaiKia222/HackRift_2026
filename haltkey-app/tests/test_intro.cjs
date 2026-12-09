const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync(path.join(__dirname,'../static/intro.js'),'utf8');
function setup({seen=false,reduced=false,blocked=false}={}) {
  const stored=new Map(seen?[['haltkey-intro-seen-v1','yes']]:[]);
  const elements={};
  for(const id of ['guestIntro','guestIntroVideo','phone','introPlay','introSkip','introReplay','demoStart']) elements[id]={hidden:id==='guestIntro'||id==='introPlay',inert:false,handlers:{},plays:0,pauses:0,currentTime:9,contains:()=>false,focus(){this.focused=true},addEventListener(k,f){this.handlers[k]=f},pause(){this.pauses++},play(){this.plays++;return blocked?Promise.reject(new Error('Autoplay blocked')):Promise.resolve()},querySelector(){return source}};
  const source={handlers:{},addEventListener(k,f){this.handlers[k]=f}};
  let onAudienceChange;
  const document={body:{dataset:{audience:'guest'}},activeElement:null,getElementById:id=>elements[id]};
  const context={document,sessionStorage:{getItem:k=>stored.get(k),setItem:(k,v)=>stored.set(k,v)},window:{matchMedia:()=>({matches:reduced})},MutationObserver:class{constructor(callback){onAudienceChange=callback}observe(){}}};
  vm.runInNewContext(code,context);
  return {elements,source,stored,document,onAudienceChange};
}
(async()=>{
  let state=setup(),e=state.elements;
  assert.equal(e.guestIntro.hidden,false);assert.equal(e.guestIntroVideo.muted,true);assert.equal(e.guestIntroVideo.currentTime,0);assert.equal(e.phone.inert,true);
  e.guestIntroVideo.handlers.ended();assert.equal(e.guestIntro.hidden,true);assert.equal(e.phone.inert,false);assert.equal(state.stored.get('haltkey-intro-seen-v1'),'yes');
  e.introReplay.handlers.click();assert.equal(e.guestIntro.hidden,false);assert.ok(e.introSkip.focused);
  e.introSkip.handlers.click();assert.equal(e.guestIntro.hidden,true);assert.equal(e.phone.inert,false);
  assert.equal(setup({seen:true}).elements.guestIntroVideo.plays,0);
  assert.equal(setup({reduced:true}).elements.guestIntroVideo.plays,0);
  state=setup({blocked:true});await Promise.resolve();assert.equal(state.elements.introPlay.hidden,false);
  state=setup();state.document.body.dataset.audience='security';state.onAudienceChange();assert.equal(state.elements.guestIntro.hidden,true);assert.equal(state.elements.phone.inert,false);
  state=setup();state.source.handlers.error();assert.equal(state.elements.guestIntro.hidden,true);assert.equal(state.elements.phone.inert,false);
  state=setup();state.elements.demoStart.handlers.click();assert.equal(state.elements.guestIntro.hidden,true);
  const html=fs.readFileSync(path.join(__dirname,'../static/index.html'),'utf8');
  assert.ok(html.includes('guest-startup.mp4'));assert.ok(html.includes('guest-startup-poster.png'));assert.ok(html.includes('Skip intro'));assert.ok(html.includes('Replay intro'));
  console.log('PASS: muted startup, finish/skip/replay, once per session, reduced motion, autoplay fallback, security/demo exit and missing-video recovery.');
})().catch(error=>{console.error(error);process.exitCode=1});
