const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const core = require('../src/swath_observatory/static/evidence-core.js');
const demo = require('../src/swath_observatory/data/evidence-maritime-demo.json');
const gates = {radius_m: 500, minutes: 15};
const clone = x => JSON.parse(JSON.stringify(x));
const request = {pass_time:'2026-10-01T12:00:00Z', decision_time:'2026-10-01T11:20:00Z', minutes_before:40, capacity:15, scenes:15, delivery:'cloud', delivery_minutes:180};
const review = {kind:'site', scope:'pair-1', lat:28.05, lon:-16.7, disposition:'unresolved', reason:'Possible surface moisture; needs a second comparison.', evidence:{pair:'pair-1',layer:'coherence'}};
function storage(value) {
  let raw=value;
  return {getItem:()=>raw, setItem:(_key,v)=>{raw=v;}};
}
test('matching distinguishes timely, ambiguous, stale and absent candidates',()=>{
  const matches=core.matchMaritime(demo,gates);
  assert.deepEqual(matches.map(r=>r.status),['plausible','ambiguous','no-match','no-match','ambiguous','ambiguous']);
  assert.equal(matches[2].nearby_stale_reports,1);
  assert.deepEqual(matches[4].shared_vessels,['DEMO-ECHO']);
  assert.equal(matches[0].candidates[0].offset_minutes,-2);
  assert.equal(matches[1].candidates[0].offset_minutes,2);
  assert.equal(core.matchMaritime({...demo,ais:[]},gates)[0].status,'no-ais-data');
});
test('matching deduplicates vessel reports by precise time and treats gates inclusively',()=>{
  const input={origin:'synthetic',provenance:'Precision test fixture',detections:[{id:'D',lat:0,lon:0,time:'2026-02-11T10:00:00Z'}],ais:[
    {id:'A1',vessel:'V',lat:0,lon:0,time:'2026-02-11T10:01:01Z'},
    {id:'A2',vessel:'V',lat:0,lon:0,time:'2026-02-11T10:01:00Z'}]};
  assert.equal(core.matchMaritime(input,gates)[0].candidates[0].id,'A2');
  input.ais=[{...input.ais[0],time:'2026-02-11T10:15:00Z'}];
  assert.equal(core.matchMaritime(input,gates)[0].status,'plausible');
  input.ais[0].time='2026-02-11T10:15:01Z';
  assert.equal(core.matchMaritime(input,gates)[0].status,'no-match');
});
test('the same vessel observed on separate days does not create a competing identity',()=>{
  const d=demo.detections[0],a=demo.ais[0];
  const input={...demo,detections:[d,{...d,id:'next-day',time:'2026-02-12T10:00:00Z'}],ais:[a,{...a,id:'next-report',time:'2026-02-12T09:58:00Z'}]};
  assert.deepEqual(core.matchMaritime(input,gates).map(r=>r.status),['plausible','plausible']);
});
test('distance handles identical points and the antimeridian',()=>{
  assert.equal(core.distance({lat:0,lon:0},{lat:0,lon:0}),0);
  assert.ok(Math.abs(core.distance({lat:0,lon:179.999},{lat:0,lon:-179.999})-222.39)<1);
});
test('imports reject duplicate IDs, wrong types, invalid dates and missing provenance',()=>{
  const invalid=[{...demo,origin:'verified'}, {...demo,provenance:''}, {...demo,detections:[]}, {...demo,ais:Array(501).fill(demo.ais[0])}];
  const duplicate=clone(demo);duplicate.detections.push(duplicate.detections[0]);invalid.push(duplicate);
  for(const patch of [{lat:'28'},{lat:91},{time:'2026-02-30T10:00:00Z'},{time:'2026-02-11T10:00:00-08:00'}]) {
    const v=clone(demo);Object.assign(v.detections[0],patch);invalid.push(v);
  }
  for(const value of invalid)assert.throws(()=>core.validateMaritime(value));
  for(const g of [{radius_m:0,minutes:15},{radius_m:500,minutes:NaN},{radius_m:500,minutes:121}])assert.throws(()=>core.matchMaritime(demo,g));
  const normalized=core.validateMaritime({...demo,ignored:'extra field'});
  assert.equal(normalized.ignored,undefined);
});
test('planning checks cutoff and capacity without claiming orbital feasibility',()=>{
  const boundary=core.plan(request);
  assert.equal(boundary.eligible,true);assert.equal(boundary.cutoff,'2026-10-01T11:20:00.000Z');
  assert.equal(boundary.expected_delivery,'2026-10-01T15:00:00.000Z');assert.equal(boundary.simulated,true);
  assert.equal(core.plan({...request,decision_time:'2026-10-01T11:20:01Z'}).eligible,false);
  assert.equal(core.plan({...request,scenes:16}).eligible,false);
  for(const patch of [{scenes:1.5},{capacity:0},{delivery:'live'},{delivery_minutes:0},{pass_time:'invalid'}])assert.throws(()=>core.plan({...request,...patch}));
});
test('review history appends and survives reload with evidence intact',()=>{
  const store=storage();
  core.saveReview(store,'key',review,'2026-09-29T10:00:00Z','r1');
  core.saveReview(store,'key',{...review,disposition:'likely-artifact'},'2026-09-29T10:01:00Z','r2');
  const history=core.loadHistory(store,'key');
  assert.equal(history.length,2);assert.equal(history[0].disposition,'unresolved');assert.deepEqual(history[0].evidence,review.evidence);
  assert.throws(()=>core.review({...review,kind:'cryosphere',disposition:'meaningful-change'}));
  assert.throws(()=>core.review({...review,reason:'  '}));
  assert.equal(core.review({...review,scope:'f'.repeat(64)+':'+ 'd'.repeat(120)}).scope.length,185);
});
test('corrupt or full storage never reports a successful save or overwrites history',()=>{
  for(const raw of ['not-json','{}','[{"kind":"site"}]']) {
    const store=storage(raw);assert.throws(()=>core.saveReview(store,'k',review,'2026-09-29T10:00:00Z','r1'));assert.equal(store.getItem(),raw);
  }
  const store=storage('[]');store.setItem=()=>{throw new Error('quota');};
  assert.throws(()=>core.saveReview(store,'k',review,'2026-09-29T10:00:00Z','r1'),/quota/);assert.equal(store.getItem(),'[]');
});
test('export contains reproducible inputs and recomputes candidates from the exported gates',()=>{
  const state={site:{catalog_url:'https://example.com/catalog'},pair:{id:'p1'},layer:'change',maritime:demo,gates,cryosphere:{scenes:[]},plan:core.plan(request),reviews:[review],matches:[]};
  const exported=core.dossier(state);
  assert.equal(exported.schema,'swath-evidence-dossier/v1');assert.deepEqual(exported.maritime.inputs,demo);
  assert.deepEqual(exported.maritime.gates,gates);assert.equal(exported.maritime.matches.length,6);
  assert.deepEqual(exported.reviews,[review]);assert.equal(exported.plan.simulated,true);
});
test('Pages evidence entrypoint and its resources resolve below the project path',()=>{
  const root=path.resolve(__dirname,'../dist'),html=fs.readFileSync(path.join(root,'evidence.html'),'utf8');
  assert.ok(!/(?:src|href)="\//.test(html));
  for(const [,asset] of html.matchAll(/(?:src|href)="((?:static|data)\/[^\"]+)"/g))assert.ok(fs.existsSync(path.join(root,asset)),asset);
  for(const name of ['evidence-site.json','evidence-cryosphere.json','evidence-maritime-demo.json'])assert.ok(fs.existsSync(path.join(root,'data',name)));
});
