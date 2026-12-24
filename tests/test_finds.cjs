// Finds modules (static/finds-*.js, docs/FINDS.md): each is a kind, an enricher, the chart layout or an empty stub,
// is loaded by the page before explorer.js, and runs on its real published data.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const SRC=path.join(__dirname,'../src/swath_observatory'), STATIC=path.join(SRC,'static');
const files=fs.readdirSync(STATIC).filter(f=>/^finds-.*\.js$/.test(f)).sort();
const modules=Object.fromEntries(files.map(f=>[f,require(path.join(STATIC,f))]));
const exists=rel=>fs.existsSync(path.join(SRC,rel));
const read=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const isKind=m=>typeof m.row==='function'&&typeof m.mark==='function';
const isEnricher=m=>typeof m.apply==='function'&&typeof m.sidecar==='function';
const isTimeline=m=>typeof m.layout==='function';
const kinds=Object.values(modules).filter(isKind), enrichers=Object.values(modules).filter(isEnricher);
const timeline=Object.values(modules).find(isTimeline);
const placesOf=k=>exists(k.index)?k.places(read(k.index)):[];
const ctxOf=(ds,passIndex=0)=>({total:ds.passes.length,word:ds.pass_label||'image',passIndex});
const MODIFIERS=new Set(['steady','attention']), TONES=new Set(['plain','attention']), CARD_TONES=new Set(['plain','hint','caveat']);

function checkCard(blocks,where){
  assert.ok(Array.isArray(blocks),`${where}: card returns an array of blocks`);
  for(const b of blocks){
    if(b.table){assert.ok(b.table.head.length>0);for(const row of b.table.rows)assert.equal(row.length,b.table.head.length,`${where}: table row width`);}
    else{assert.equal(typeof b.text,'string',`${where}: block text`);assert.ok(CARD_TONES.has(b.tone),`${where}: tone ${b.tone}`);}
  }
}
function checkMark(m,where){
  assert.ok(['ring','area'].includes(m.shape),`${where}: shape`);
  assert.ok(m.ring.length===4||(m.shape==='area'&&m.ring.length>=3),`${where}: ring`);
  assert.ok(m.ring.every(p=>p.length===2&&p.every(Number.isFinite)),`${where}: ring points are [lon, lat]`);
  assert.ok((m.modifiers||[]).every(x=>MODIFIERS.has(x)),`${where}: modifiers`);
}

test('every finds module is loaded before explorer.js and is a kind, an enricher, the chart layout or an empty stub',()=>{
  const html=fs.readFileSync(path.join(STATIC,'explorer.html'),'utf8'), core=html.indexOf('<script defer src="static/explorer.js">');
  assert.ok(core>0);
  for(const f of files){
    const at=html.indexOf(`<script defer src="static/${f}"></script>`);
    assert.ok(at>0&&at<core,`${f} needs a defer script tag before explorer.js`);
    const m=modules[f];
    assert.ok(isKind(m)||isEnricher(m)||isTimeline(m)||Object.keys(m).length===0,`${f} exports neither a kind, an enricher, a layout nor nothing`);
  }
  assert.ok(kinds.some(k=>k.id==='ships'));
  assert.equal(new Set(kinds.map(k=>k.id)).size,kinds.length,'kind ids are unique');
});

for(const k of kinds)test(`kind ${k.id}: interface on every published place`,()=>{
  for(const key of ['id','label','heading','icon','index'])assert.equal(typeof k[key],'string',key);
  assert.ok(k.index.startsWith('data/'),'index path is relative');
  assert.equal(typeof k.order,'number');
  assert.ok(Array.isArray(k.noun)&&k.noun.length===2&&k.noun.every(n=>typeof n==='string'));
  for(const fn of ['places','filters','intro','row','tooltip','mark','card'])assert.equal(typeof k[fn],'function',fn);
  if(k.load!==undefined)assert.equal(typeof k.load,'function');
  assert.ok(k.bubble===null||(typeof k.bubble.title==='string'&&k.bubble.steps.every(s=>s.length===2&&s.every(x=>typeof x==='string'))));
  if(!exists(k.index))return;   // registered before its data exists: nothing to run on yet
  const index=read(k.index), places=placesOf(k), ids=places.map(p=>p.id);
  assert.ok(places.length>0&&new Set(ids).size===ids.length,'places are listed once each');
  assert.ok(ids.includes(index.featured),'featured place is listed');
  for(const place of places){
    for(const key of ['id','name','country','data','bounds','passes','pass_label'])assert.ok(key in place,`${place.id} lacks ${key}`);
    assert.ok(place.data.startsWith('data/'));
    const ds=read(place.data), ctx=ctxOf(ds);
    assert.equal(place.passes,ds.passes.length);
    assert.equal(typeof k.intro(ds,ctx),'string');
    const filters=k.filters(ds);
    for(const f of filters){assert.equal(typeof f.id,'string');assert.equal(typeof f.label,'string');assert.equal(typeof f.test,'function');}
    checkCard(k.card(ds),`${k.id}/${place.id}`);
    ds.passes.forEach((p,n)=>p.detections.forEach((d,i)=>{
      const where=`${k.id}/${place.id} pass ${n} #${i}`, c=ctxOf(ds,n), r=k.row(d,c);
      assert.equal(typeof r.text,'string',where);
      assert.ok(Array.isArray(r.badges)&&r.badges.every(b=>typeof b.text==='string'&&TONES.has(b.tone)),`${where}: badges`);
      assert.equal(typeof k.tooltip(d,c),'string',where);
      checkMark(k.mark(d,c),where);
      for(const f of filters)assert.equal(typeof f.test(d),'boolean',`${where}: filter ${f.id}`);
    }));
  }
});

test('ships kind wording on the published places: "-like" heading and hover, confidence capped at 99%',()=>{
  const k=kinds.find(x=>x.id==='ships');
  const panama=read('data/ships/panama-ships.json'), ras=read('data/ships/raslaffan-ships.json'), ten=read('data/ships/tenerife-ships.json');
  const p0=panama.passes[0].detections[0];
  // Rows sit under the "Minimum confidence" slider: the bare % is labelled there; a map tooltip keeps the word.
  assert.equal(k.row(p0,ctxOf(panama)).text,'99% · ~200 m box');
  assert.equal(k.tooltip(p0,ctxOf(panama)),'99% confidence · ~200 m box · seen 1 of 2 images');
  assert.equal(k.heading,'Ship-like objects','the heading carries the honesty noun');
  for(const ds of [panama,ras])assert.equal(k.intro(ds,ctxOf(ds)),'','no intro: the heading says what the rings are');
  assert.equal(k.row(ras.passes[0].detections[0],ctxOf(ras)).text,'99% · ~92 m box');
  const n=ten.passes.findIndex(p=>p.datetime.startsWith('2026-02-23')), dets=ten.passes[n].detections;
  assert.equal(k.row(dets[0],ctxOf(ten,n)).text,'89% · ~69 m box','one night is the default: not said');
  assert.equal(k.row(dets[1],ctxOf(ten,n)).text,'76% · ~36 m box · seen 4 of 19 nights');
  assert.deepEqual(k.mark(dets[1],ctxOf(ten,n)),{shape:'ring',ring:dets[1].box,modifiers:['steady']});
  assert.deepEqual(k.mark(p0,ctxOf(panama)).modifiers,[]);
  const card=k.card(panama);
  assert.equal(card[0].text.indexOf('In plain terms'),-1,'no filler');
  assert.equal(card[1].text,'Not checked here. Hand-checked on Tenerife only: 5 of 11 small boats found, 1 false alarm.');
  assert.equal(card.filter(b=>/Tenerife only|one place checked/.test(b.text||'')).length,1,'only Tenerife was checked by hand: said once');
  for(const ds of [panama,ras])for(const text of [k.heading,k.status,k.hover,k.intro(ds,ctxOf(ds))])
    assert.ok(!/\bships?\b(?!-like)/i.test(text.replace(ds.blurb,'')),`finds are ship-like objects, never ships: ${text}`);
  assert.equal(card[1].tone,'caveat');
  // Every place nobody checked by hand says so exactly once (site_check is null there; the limitation moved from the
  // place file into this line); Tenerife, the one checked place, gives its own check instead.
  for(const place of placesOf(k)){
    const ds=read(place.data), said=k.card(ds).filter(b=>/Not checked here/.test(b.text||'')).length;
    assert.equal(said,ds.site_check===null?1:0,`${place.id}: "Not checked here" said ${said} times`);
    if(ds.site_check)assert.ok(k.card(ds).some(b=>/^Hand check here: /.test(b.text||'')),`${place.id}: its hand check is shown`);
  }
  assert.deepEqual(card[3].table.head,['Unseen test images','Score','Marks right','Ships found']);
  assert.equal(card[3].table.rows.length,4);
  assert.deepEqual(card.at(-1),{text:panama.attribution,tone:'hint',links:[{text:'CC BY 4.0',href:'https://creativecommons.org/licenses/by/4.0/'},{text:'OpenStreetMap contributors',href:'https://www.openstreetmap.org/copyright'}]},'licences linked');
  assert.equal(k.card(ten)[1].text,'Hand check here: 5 of 11 small boats found, 1 false alarm in 15 km² of water (small sample, labeled before the model ran).');
});

for(const e of enrichers)test(`enricher ${e.kind}/${e.id}: interface, and its sidecars join only the file they were made from`,()=>{
  const k=kinds.find(x=>x.id===e.kind);
  assert.ok(k,`no kind ${e.kind}`);
  assert.equal(typeof e.id,'string');
  for(const fn of ['filters','badges','modifiers','ring','card','note','tooltip'])if(e[fn]!==undefined)assert.equal(typeof e[fn],'function',fn);
  for(const place of placesOf(k)){
    const rel=e.sidecar(place);
    if(rel===null)continue;   // no sidecar for this place: the core never fetches (a 404 would be a console error)
    assert.equal(rel,`data/finds/${e.kind}/${e.id}/${place.id}.json`);
    assert.ok(exists(rel),`${rel} is returned but missing (the browser would log a 404)`);
    const ds=read(place.data), side=read(rel);
    assert.equal(e.apply(structuredClone(ds),{...side,based_on:{...side.based_on,generated_at:'1970-01-01T00:00:00+00:00'}}),false,'a stale sidecar is refused');
    assert.equal(e.apply(ds,side),true,`${rel} applies`);
    const filters=e.filters?.(ds)||[];
    ds.passes.forEach((p,n)=>p.detections.forEach(d=>{
      const c=ctxOf(ds,n);
      assert.ok((e.badges?.(d,c)||[]).every(b=>typeof b.text==='string'&&TONES.has(b.tone)));
      assert.ok((e.modifiers?.(d)||[]).every(x=>MODIFIERS.has(x)));
      const ring=e.ring?.(d);if(ring)assert.ok(ring.length>=3&&ring.every(q=>q.length===2));
      for(const f of filters)assert.equal(typeof f.test(d),'boolean');
      const tip=e.tooltip?.(d,c);if(tip!==undefined)assert.ok(tip===null||(typeof tip==='string'&&tip.length>0),'tooltip suffix is text or null');
    }));
    if(e.note)ds.passes.forEach((_,n)=>{const x=e.note(ds,n);assert.ok(x===null||typeof x==='string','note is text or null');});
    if(e.card)checkCard(e.card(ds,side),rel);
  }
});

test('chart layout covers every image once, in order; Tenerife, Panama, Rotterdam, Ras Laffan and Los Angeles keep one bar per image',()=>{
  if(!timeline)return;
  for(const k of kinds)for(const place of placesOf(k)){
    const times=read(place.data).passes.map(p=>p.datetime);
    for(const width of [309,352,384,682]){
      const {items}=timeline.layout(times,width);
      assert.deepEqual(items.filter(i=>i.type==='bar').flatMap(i=>i.passes),times.map((_,n)=>n),`${place.id} at ${width}px`);
      assert.ok(items.every(i=>i.type==='bar'||(i.type==='gap'&&typeof i.label==='string')));
    }
  }
  // Los Angeles: two images of one UTC day stay two bars (one day bar would read "Play 1 day"); Rotterdam's two images
  // 712 days apart stay two bars with no marker, as Panama's.
  for(const id of ['tenerife','panama','rotterdam','raslaffan','losangeles']){
    const times=read(`data/ships/${id}-ships.json`).passes.map(p=>p.datetime);
    for(const width of [309,352,384,682])assert.equal(timeline.layout(times,width).items.length,times.length,`${id} at ${width}px`);
  }
});

test('ships rows and tooltips print the measured size when the shape enricher gives one, and the box otherwise',()=>{
  const k=kinds.find(x=>x.id==='ships'), panama=read('data/ships/panama-ships.json'), c=ctxOf(panama);
  const d={...panama.passes[0].detections[0],shape:{text:'~180 m',axis:'040° / 220°'}};
  assert.equal(k.row(d,c).text,'99% · ~180 m');
  assert.equal(k.tooltip(d,c),'99% confidence · ~180 m · axis 040°/220° · seen 1 of 2 images');
  assert.equal(k.tooltip({...d,shape:{text:'under 25 m',axis:null}},c),'99% confidence · under 25 m · seen 1 of 2 images');
});

test('one badge per row: "No AIS match" outranks a zone badge, a zone badge outranks "Near shore"',()=>{
  const C=require(path.join(STATIC,'explorer-core.js')), by=id=>enrichers.find(e=>e.id===id);
  const html=fs.readFileSync(path.join(STATIC,'explorer.html'),'utf8'), at=f=>html.indexOf(`static/${f}`);
  assert.ok(at('finds-ships-ais.js')<at('finds-ships-shape.js')&&at('finds-ships-shape.js')<at('finds-timeline.js'),'enrichers load AIS, shape, timeline');
  const c={total:45,word:'image',passIndex:0}, badges=d=>[...['ais','shape','timeline'].flatMap(id=>by(id)?.badges?.(d,c)||[])];
  const zone={timeline:{zone:'Intertidal'}};
  assert.equal(C.rowBadge(badges({...zone,ais:{state:'unmatched'}})).text,'No AIS match');
  assert.equal(C.rowBadge(badges({...zone,ais:{state:'fixed',near:'shore'}})).text,'Intertidal');
  assert.equal(C.rowBadge(badges({ais:{state:'fixed',near:'shore'}})).text,'Near shore');
  assert.equal(C.rowBadge(badges({ais:{state:'matched'}})),null);
});
