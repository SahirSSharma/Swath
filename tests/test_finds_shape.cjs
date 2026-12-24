// Ship size and heading enricher (static/finds-ships-shape.js, docs/FINDS-SHAPE.md) on every published sidecar.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const SRC=path.join(__dirname,'../src/swath_observatory');
const e=require(path.join(SRC,'static/finds-ships-shape.js'));
const read=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const sites=read('data/ships/sites.json').sites;
const sidecars=fs.readdirSync(path.join(SRC,'data/finds/ships/shape')).filter(f=>f.endsWith('.json')).map(f=>f.slice(0,-5)).sort();
const LABELS=new Set(['Over 100 m','25–100 m','Under 25 m']);
const metres=(a,b)=>Math.hypot((a[0]-b[0])*111320*Math.cos(a[1]*Math.PI/180),(a[1]-b[1])*110570);
// Measured pixels lie inside the detector box grown by GROW px (scripts/finds/shape.py), so the outline must too;
// its ends may lie 3 px further (the +1 px and the two thresholds' axes; worst published 2.1 px).
const GROW=Number(fs.readFileSync(path.join(__dirname,'../scripts/finds/shape.py'),'utf8').match(/^GROW = (\d+)/m)[1]), ENDS_PX=3;
// The ships kind as published, and with the row and tooltip change requested of the integrator (docs/FINDS-SHAPE.md).
const shipsSrc=fs.readFileSync(path.join(SRC,'static/finds-ships.js'),'utf8');
const loadKind=src=>{const m={exports:{}};new Function('module','exports',src)(m,m.exports);return m.exports;};
const ROW=['text: `${conf(d.score)} confident · ~${d.extent_m} m box${','text: `${conf(d.score)} confident · ${d.shape ? d.shape.text : `~${d.extent_m} m box`}${'];
const TIP=['tooltip: (d, ctx) => `${conf(d.score)} confidence · ~${d.extent_m} m box${',"tooltip: (d, ctx) => `${conf(d.score)} confidence · ${d.shape ? d.shape.text : `~${d.extent_m} m box`}${d.shape?.axis ? ` · axis ${d.shape.axis}` : ''}${"];
const published=loadKind(shipsSrc), requested=shipsSrc.includes(ROW[0])?loadKind(shipsSrc.replace(...ROW).replace(...TIP)):published;
// A chip's rows agree with its label: they print the measured size, and that size is in the class (within the 10 m rounding).
const agrees=(t,label)=>{const m=/^~(\d+) m$/.exec(t), n=m&&Number(m[1]);
  return label==='Under 25 m'?t==='under 25 m':label==='25–100 m'?!!m&&n+5>=25&&n-5<=100:label==='Over 100 m'?t==='over 100 m'||!!m&&n>100:false;};
const SIDE_KEYS=['based_on','classes','limitations','method','passes','reasons','schema_version','site','validation'];
const ENTRY_KEYS=['heading_deg','i','length_m','size_class','width_m'];
function* leaves(v){if(v&&typeof v==='object'){for(const x of Object.values(v))yield* leaves(x);}else yield v;}
function* keysOf(v){if(v&&typeof v==='object'){if(!Array.isArray(v))yield* Object.keys(v);for(const x of Object.values(v))yield* keysOf(x);}}
// The sidecar as if the AIS check had measured 12 stationary ships with a 14 m median error (the card's MIN_N is 10).
const scored=side=>({...side,validation:{...side.validation,ais:{...side.validation.ais,stationary:{...side.validation.ais.stationary,measured:12,median_abs_error_m:14}}}});
const beyond=(d,q,px)=>{const k=111320*Math.cos(d.lat*Math.PI/180), xs=d.box.map(b=>(b[0]-d.lon)*k), ys=d.box.map(b=>(b[1]-d.lat)*110570), x=(q[0]-d.lon)*k, y=(q[1]-d.lat)*110570;
  return Math.max(Math.min(...xs)-x,x-Math.max(...xs),Math.min(...ys)-y,y-Math.max(...ys))/px;};

test('the enricher asks only for sidecars that exist, so no visitor sees a 404',()=>{
  for(const site of sites){
    const rel=e.sidecar(site);
    if(sidecars.includes(site.id))assert.equal(rel,`data/finds/ships/shape/${site.id}.json`);
    else assert.equal(rel,null,`${site.id} has no sidecar yet: run scripts/finds/shape.py --site ${site.id}`);
  }
  assert.equal(e.sidecar({id:'nowhere'}),null);
});

for(const id of sidecars)test(`shape sidecar ${id}: public file, row text, axis, outline, chips and card`,()=>{
  const ds=read(`data/ships/${id}-ships.json`), side=read(`data/finds/ships/shape/${id}.json`);
  // the sidecar is served as is: known keys only, and nothing shaped like an AIS identity (MMSI 9 digits, IMO 7)
  assert.deepEqual(Object.keys(side).sort(),SIDE_KEYS);
  side.passes.forEach(p=>p.detections.forEach(x=>{const extra=Object.keys(x).filter(k=>!ENTRY_KEYS.includes(k));
    assert.ok(ENTRY_KEYS.every(k=>k in x)&&(extra.length===0||(extra.length===1&&['center','reason'].includes(extra[0]))),Object.keys(x).join());}));
  assert.ok(![...keysOf(side)].some(k=>/^(mmsi|imo|name|callsign|call_sign|shipname|ship_name|vessel_name)$/i.test(k)));
  for(const v of leaves(side))assert.ok(typeof v==='string'?!/\d{7,}/.test(v):typeof v!=='number'||Math.abs(v)<1e6,`identity-shaped value ${v}`);
  assert.equal(e.apply(ds,side),true);
  let measured=0;
  side.passes.forEach((p,n)=>p.detections.forEach(entry=>{
    const d=ds.passes[n].detections[entry.i], s=d.shape;
    if(entry.length_m==null){assert.equal(s,undefined,'an unmeasured detection keeps its box text');return;}
    measured++;
    assert.match(s.text,/^(~[1-9]\d*0 m|under 25 m|under 30 m|over 100 m)$/);
    if(s.text==='under 25 m')assert.equal(entry.size_class,'under 25 m');
    else if(s.text==='over 100 m')assert.ok(entry.size_class==='over 100 m'&&entry.length_m>100&&entry.length_m<105,'the class, where ~10 m rounding would print ~100 m');
    else if(s.text==='under 30 m')assert.ok(entry.length_m<25&&entry.size_class===null,'no number below 25 m');
    else assert.ok(entry.length_m>=25&&Math.abs(Number(s.text.slice(1,-2))-entry.length_m)<=5,'shown to the nearest 10 m');
    const ring=e.ring(d);
    if(entry.heading_deg==null){assert.equal(s.axis,null);assert.equal(ring,null,'no axis, no outline: the box stays');return;}
    const [a,b]=s.axis.split(' / ').map(x=>Number(x.replace('°','')));
    assert.match(s.axis,/^\d{3}° \/ \d{3}°$/);assert.equal(b-a,180);assert.equal(a,entry.heading_deg);
    assert.equal(ring.length,4);
    const mid=(p,q)=>[(p[0]+q[0])/2,(p[1]+q[1])/2], bow=mid(ring[0],ring[1]), stern=mid(ring[2],ring[3]);
    assert.ok(Math.abs(metres(bow,stern)-entry.length_m)<=1,`outline length ${metres(bow,stern)} vs ${entry.length_m}`);
    assert.ok(Math.abs(metres(ring[0],ring[1])-entry.length_m/4)<=1,'drawn a quarter as wide as long (the width is not measured)');
    assert.ok(beyond(d,mid(bow,stern),ds.pixel_m)<=GROW,`outline centre ${beyond(d,mid(bow,stern),ds.pixel_m).toFixed(1)} px outside its detector box`);
    assert.ok(Math.max(beyond(d,bow,ds.pixel_m),beyond(d,stern,ds.pixel_m))<=GROW+ENDS_PX,'outline ends inside the detector box');
    const along=(Math.atan2((bow[0]-stern[0])*Math.cos(bow[1]*Math.PI/180),bow[1]-stern[1])*180/Math.PI+360)%180;
    assert.ok(Math.min(Math.abs(along-entry.heading_deg),180-Math.abs(along-entry.heading_deg))<=1,'outline along the axis');
  }));
  assert.ok(measured>0);
  for(const kind of new Set([published,requested])){
    globalThis.SwathFindKinds=[kind];
    const filters=e.filters(ds);
    assert.ok(filters.length===0||filters.length>=2,'chips only when there is a choice');
    for(const f of filters){
      assert.ok(LABELS.has(f.label),f.label);
      ds.passes.forEach((p,n)=>{   // chip counts are per image: none may read 0 at the default confidence
        const hits=p.detections.filter(d=>d.score>=ds.default_score&&f.test(d)), c={total:ds.passes.length,word:ds.pass_label||'image',passIndex:n};
        assert.ok(hits.length>0,`${f.label} chip with nothing behind it on image ${n+1}`);
        for(const d of hits){
          assert.equal(d.shape.size_class.replace('over','Over').replace('under','Under'),f.label);
          for(const shown of [kind.row(d,c).text,kind.tooltip(d,c)])
            assert.ok(shown.includes(d.shape.text)&&agrees(d.shape.text,f.label),`'${shown}' under the '${f.label}' chip`);
        }
      });
    }
    if(kind===requested&&id==='panama')assert.deepEqual(filters.map(f=>f.label),['Over 100 m','25–100 m'],'size chips once rows print the size');
  }
  delete globalThis.SwathFindKinds;
  const card=e.card(ds,side), v=side.validation;
  assert.ok(card.every(b=>typeof b.text==='string'&&['plain','hint','caveat'].includes(b.tone)));
  assert.deepEqual(card[0],{text:'Size: radar-return length, not a measured hull; outline width not measured.',tone:'caveat'},'the honesty caveat comes first');
  const at=v.repeat.places;assert.ok(at.length>=1&&at.every(x=>typeof x==='string'&&x),'the repeat check names where it ran');
  assert.ok(card.some(b=>b.text===`Repeat check (${at.join(', ')}): ${v.repeat.pairs} finds measured twice, median ${v.repeat.median_abs_diff_m} m apart.`));
  // The AIS length check has too few stationary ships for an error figure (published: 1 measurable, a moving ship), so it
  // says nothing the size caveat does not: no line, and no AIS credit with nothing from AIS to credit.
  const a=v.ais, sum=k=>a.stationary[k]+a.moving[k], where=[...new Set(a.images.map(i=>i.place))];
  assert.deepEqual([where.length,sum('classed'),a.stationary.measured<10],[2,0,true],'the published check has no error figure');
  assert.ok(!card.some(b=>/AIS/.test(b.text)),card.map(b=>b.text).join('\n'));
  assert.ok(!card.some(b=>/dark|identif|type|tanker|warship|!/i.test(b.text)),'no identification or type words in the card');
  // With enough stationary ships the line gives the figure, and the card credits every AIS source behind it.
  const card2=e.card(ds,scored(side)), s2={...a.stationary,measured:12};
  assert.ok(card2.some(b=>b.tone==='caveat'&&b.text===`AIS length check (${where[0]}, ${where[1]}): ${s2.measured+a.moving.measured} measurable, `+
    `${a.stationary.longer+a.moving.longer} of ${s2.measured+a.moving.measured} longer than AIS; median error 14 m.`),card2.map(b=>b.text).join('\n'));
  assert.ok(card2.some(b=>b.tone==='hint'&&b.text===`AIS lengths: ${a.sources.map(x=>x.credit).join('; ')}.`),'every AIS source credited (no AIS card here)');
});

test('a sidecar made from another publish, another image or past the last detection is refused and changes nothing',()=>{
  const ds=read('data/ships/panama-ships.json'), side=read('data/finds/ships/shape/panama.json');
  const before=JSON.stringify(ds);
  const stale={...side,based_on:{...side.based_on,generated_at:'1970-01-01T00:00:00+00:00'}};
  const moved={...side,passes:side.passes.map((p,n)=>n?p:{...p,datetime:'2020-01-01T00:00:00Z'})};
  const past={...side,passes:side.passes.map((p,n)=>n?p:{...p,detections:[...p.detections,{...p.detections[0],i:p.detections.length}]})};
  for(const bad of [stale,moved,past,null]){assert.equal(e.apply(ds,bad),false);assert.equal(JSON.stringify(ds),before);}
});

test('wording: ~10 m steps, no number below 25 m, axis both ways',()=>{
  const ds={generated_at:'g',default_score:.6,passes:[{datetime:'t',detections:[{score:.9},{score:.9},{score:.9},{score:.9}]}]};
  const side={based_on:{generated_at:'g'},validation:{},passes:[{datetime:'t',detections:[
    {i:0,length_m:183,width_m:null,heading_deg:40,size_class:'over 100 m',center:[0,0]},
    {i:1,length_m:14,width_m:null,heading_deg:null,size_class:'under 25 m'},
    {i:2,length_m:24,width_m:null,heading_deg:null,size_class:null},
    {i:3,length_m:null,width_m:null,heading_deg:null,size_class:null,reason:'faint'}]}]};
  assert.equal(e.apply(ds,side),true);
  const [a,b,c,d]=ds.passes[0].detections;
  assert.deepEqual([a.shape.text,a.shape.axis],['~180 m','040° / 220°']);
  assert.deepEqual([b.shape.text,c.shape.text,d.shape],['under 25 m','under 30 m',undefined]);
  const round=(length_m,size_class)=>{const x={generated_at:'g',passes:[{datetime:'t',detections:[{score:.9}]}]};
    e.apply(x,{based_on:{generated_at:'g'},passes:[{datetime:'t',detections:[{i:0,length_m,width_m:null,heading_deg:null,size_class}]}]});return x.passes[0].detections[0].shape.text;};
  assert.deepEqual([round(104,'over 100 m'),round(105,'over 100 m'),round(96,'25–100 m'),round(104,null)],['over 100 m','~110 m','~100 m','~100 m'],
    'a find over 100 m never reads ~100 m under the Over 100 m chip');
  globalThis.SwathFindKinds=[requested];assert.deepEqual(e.filters(ds).map(f=>f.label),['Over 100 m','Under 25 m']);delete globalThis.SwathFindKinds;
  assert.equal(e.card(ds,side).length,1,'no check numbers, no check lines');
});

test('no size chips while the rows print the detector box: a chip would contradict its rows',()=>{
  const ds=read('data/ships/panama-ships.json');e.apply(ds,read('data/finds/ships/shape/panama.json'));
  // no ships kind, a broken one, or the published one while it prints the box (skipped once the row change lands)
  for(const kinds of [undefined,[],[{...requested,row:()=>{throw Error('broken');}}],...(published===requested?[]:[[published]])]){
    globalThis.SwathFindKinds=kinds;assert.deepEqual(e.filters(ds),[]);
  }
  globalThis.SwathFindKinds=[requested];assert.ok(e.filters(ds).length>=2);delete globalThis.SwathFindKinds;
});

test('a size chip is offered only when its class is on every image at the default confidence',()=>{
  globalThis.SwathFindKinds=[requested];
  const det=(score,size_class)=>({score,shape:{size_class}});
  const ds={default_score:.6,passes:[{detections:[det(.9,'over 100 m'),det(.9,'25–100 m'),det(.9,'under 25 m')]},
    {detections:[det(.9,'over 100 m'),det(.4,'25–100 m'),det(.9,'under 25 m')]}]};
  assert.deepEqual(e.filters(ds).map(f=>f.label),['Over 100 m','Under 25 m'],'25–100 m is below the default on image 2');
  ds.passes[1].detections.pop();
  assert.deepEqual(e.filters(ds),[],'one class left: no choice, no chips');
  delete globalThis.SwathFindKinds;
});

test('each AIS source is credited once per card where the AIS card credits its own place',()=>{
  const ais=require(path.join(SRC,'static/finds-ships-ais.js'));
  for(const id of ['goldengate','oresund']){
    // As published the size card has no AIS line, so the AIS card's credit for this place is the only one.
    const ds0=read(`data/ships/${id}-ships.json`), side0=read(`data/finds/ships/shape/${id}.json`), aside0=read(`data/finds/ships/ais/${id}.json`);
    assert.equal(ais.apply(ds0,aside0),true);assert.equal(e.apply(ds0,side0),true);
    const text0=[...ais.card(ds0,aside0),...e.card(ds0,side0)].filter(b=>b.text).map(b=>b.text).join('\n');
    assert.ok(aside0.credit&&text0.split(aside0.credit).length-1===1,`${id}: ${aside0.credit} credited once\n${text0}`);
    // With an error figure, every source behind it is credited once across both cards.
    const ds=read(`data/ships/${id}-ships.json`), side=scored(read(`data/finds/ships/shape/${id}.json`)), aside=read(`data/finds/ships/ais/${id}.json`);
    assert.equal(ais.apply(ds,aside),true);assert.equal(e.apply(ds,side),true);
    const text=[...ais.card(ds,aside),...e.card(ds,side)].filter(b=>b.text).map(b=>b.text).join('\n'), a=side.validation.ais;
    for(const x of a.sources)assert.equal(text.split(x.credit).length-1,1,`${id}: ${x.credit} credited once\n${text}`);
    const other=a.images.find(i=>i.site!==id).place, rest=a.sources.map(x=>x.credit).filter(c=>c!==aside.credit);
    assert.ok(text.includes(`\nAIS, ${other}: ${rest.join('; ')}.`),text);
    // An AIS sidecar with no covered image prints no AIS card, so the size card credits every source itself.
    const ds2=read(`data/ships/${id}-ships.json`), deaf={...aside,passes:aside.passes.map(p=>({...p,coverage:false}))};
    assert.equal(ais.apply(ds2,deaf),true);assert.equal(e.apply(ds2,side),true);
    const text2=[...ais.card(ds2,deaf),...e.card(ds2,side)].filter(b=>b.text).map(b=>b.text).join('\n');
    for(const x of a.sources)assert.equal(text2.split(x.credit).length-1,1,`${id} without coverage: ${x.credit} credited once\n${text2}`);
  }
});
