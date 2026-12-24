const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const C=require('../src/swath_observatory/static/explorer-core.js');
const manifest=JSON.parse(fs.readFileSync(path.join(__dirname,'../src/swath_observatory/data/evidence-site.json'),'utf8'));
test('area selection rejects oversized, reversed, polar and date-line bounds',()=>{
  assert.deepEqual(C.areaAt(28,-16),[-16.05,27.95,-15.95,28.05]);
  for(const bbox of [[170,0,-170,1],[0,84,1,86],[0,0,5,1],[0,0,1,0],[NaN,0,1,1]])assert.throws(()=>C.validateArea(bbox));
  assert.throws(()=>C.validateDates('2026-03-01','2026-02-01'));
  assert.throws(()=>C.validateDates('2024-01-01','2026-01-01'));
});
test('globe dots and picks sit at the texture\'s own longitudes, not their antipodes',()=>{
  // three.js SphereGeometry: texture u runs from 180°W (u=0) to 180°E, v from the north pole;
  // vertex = (-cos 2πu · sin πv, cos πv, sin 2πu · sin πv). Before the fix every dot sat 180° of longitude off.
  const texel=(lat,lon)=>{const u=(lon+180)/360,v=(90-lat)/180;return [-Math.cos(2*Math.PI*u)*Math.sin(Math.PI*v),Math.cos(Math.PI*v),Math.sin(2*Math.PI*u)*Math.sin(Math.PI*v)];};
  for(const [lat,lon] of [[1.2,103.8],[22.35,114.1],[55.7,12.7],[28.05,-16.71],[-33.9,151.2],[0,0],[0,179.9],[0,-179.9],[60,-150]]){
    const v=C.globeVector(lat,lon), t=texel(lat,lon);
    v.forEach((c,i)=>assert.ok(Math.abs(c-t[i])<1e-9,`${lat},${lon}: ${v} vs texture ${t}`));
    const [la,lo]=C.globeLatLon(...v.map(c=>c*1.006));
    assert.ok(Math.abs(la-lat)<1e-9&&Math.abs(lo-lon)<1e-9,`${lat},${lon} picked back as ${la},${lo}`);
  }
});
test('static demo preserves six distinct acquisitions and valid geographic previews',()=>{
  const demo=C.demo(manifest);
  assert.equal(demo.sar.length,6);assert.equal(demo.optical.length,0);
  for(const scene of demo.sar){assert.deepEqual(scene.preview_bbox,manifest.bbox);assert.ok(scene.source_url.startsWith('https://iceye-open-data-catalog.'));assert.ok(fs.existsSync(path.join(__dirname,'../src/swath_observatory',scene.preview_url)));}
});
test('analysis prevents cross-sensor, reversed and unmatched pairs',()=>{
  const [before,after,other]=C.demo(manifest).sar;
  assert.equal(C.comparison(before,after),null);
  assert.match(C.comparison(after,before),/earlier/);
  assert.match(C.comparison({...before,sensor:'optical'},{...after,sensor:'optical'}),/Tenerife example pairs/);
  assert.match(C.comparison(before,{...after,sensor:'optical'}),/same sensor/);
  assert.match(C.comparison(before,other),/Tenerife example pairs/);
  assert.match(C.comparison(before,{...after,origin:'live'}),/Tenerife example pairs/);
  // Given the listed images, the refusal names the pairs to pick (a reviewer chose Feb 11 → Feb 19 and was told nothing).
  const demo=C.demo(manifest).sar;
  assert.equal(C.comparison(demo[0],demo[3],demo),'Pick an example pair: Feb 11→12, Feb 18→19 or Feb 25→26.');
  assert.equal(C.comparison(demo[0],demo[1],demo),null);
  assert.deepEqual(C.examplePairs([{id:'x:before',sensor:'sar',origin:'bundled',datetime:'2026-02-28T02:00:00Z'},{id:'x:after',sensor:'sar',origin:'bundled',datetime:'2026-03-01T02:00:00Z'}]),['Feb 28→Mar 1']);
});
test('Compare opens on a pair it accepts, never on a refused one, after a live search too',()=>{
  const demo=C.demo(manifest).sar;
  assert.deepEqual(C.defaultPair(demo),demo.slice(0,2));
  // A live Tenerife search: live ICEYE rows newest first (the same acquisitions as the examples, and newer ones), the
  // example rows appended, then optical. The first two rows (Mar 1 → Feb 28) are reversed; the preset is example pair 1.
  const live=[{datetime:'2026-03-01T02:13:00Z'},{datetime:'2026-02-28T02:13:00Z'},...demo.map(s=>({datetime:s.datetime}))]
    .map((s,i)=>({...s,id:`iceye:${i}`,sensor:'sar',origin:'live'})).sort((a,b)=>b.datetime.localeCompare(a.datetime));
  const optical={id:'optical:x',sensor:'optical',origin:'live',datetime:'2026-02-20T11:00:00Z'};
  assert.ok(C.comparison(live[0],live[1]));
  assert.deepEqual(C.defaultPair([...live,...demo,optical]),demo.slice(0,2));
  assert.equal(C.defaultPair([...live,optical]),null,'nothing comparable: both selects stay on "Choose image"');
});
test('exports preserve evidence, human reviews and limits, and source links reject scripts',()=>{
  const analysis={findings:[{id:'a',review_status:'needs corroboration'}]};
  const result=C.investigation({bbox:manifest.bbox,scenes:C.demo(manifest).sar,analysis,notes:'Check another source.',limitations:['Display imagery.']});
  assert.equal(result.schema_version,1);assert.equal(result.analysis,analysis);assert.equal(result.sources.length,6);assert.deepEqual(result.limitations,['Display imagery.']);
  assert.equal(C.safeURL('javascript:alert(1)'),null);assert.equal(C.safeURL('//unknown.test/a'),null);assert.equal(C.safeURL('/api/explorer/preview/abc'),'/api/explorer/preview/abc');
});
test('static explorer is included and states delivery mode without changing local service mode',()=>{
  const output=fs.readFileSync(path.join(__dirname,'../dist/explorer.html'),'utf8');
  assert.ok(output.includes('data-delivery="static"'));assert.ok(!/(?:src|href)="\//.test(output));
  const local=fs.readFileSync(path.join(__dirname,'../src/swath_observatory/static/explorer.html'),'utf8');
  assert.ok(!local.includes('data-delivery="static"'));
});
test('every element the explorer script looks up exists in the page, including all four steps',()=>{
  const dir=path.join(__dirname,'../src/swath_observatory/static');
  const html=fs.readFileSync(path.join(dir,'explorer.html'),'utf8');
  const script=['explorer.js',...fs.readdirSync(dir).filter(f=>/^finds-.*\.js$/.test(f))].map(f=>fs.readFileSync(path.join(dir,f),'utf8')).join('\n');
  const ids=new Set([...script.matchAll(/\$\('([\w-]+)'\)/g)].map(m=>m[1]));
  for(const n of [1,2,3,4,5]){ids.add(`step-${n}`);ids.add(`summary-${n}`);assert.ok(html.includes(`data-step="${n}"`));}
  for(const id of ids)assert.ok(html.includes(`id="${id}"`),`missing #${id}`);
});
test('Finds slider range comes from the place file: min, top score down to a 5-point step (never below the default), default',()=>{
  const ds=(min,def,scores)=>({min_score:min,default_score:def,passes:[{detections:scores.map(score=>({score}))},{detections:[]}]});
  assert.deepEqual(C.scoreRange(ds(.3,.6,[.31,.999])),{min:30,max:95,value:60});
  assert.deepEqual(C.scoreRange(ds(.3,.3,[.595,.4])),{min:30,max:55,value:30},'slicks at Tenerife: top score 0.595');
  assert.deepEqual(C.scoreRange(ds(.3,.6,[.933])),{min:30,max:90,value:60});
  assert.deepEqual(C.scoreRange(ds(.3,.6,[.95,.7])),{min:30,max:95,value:60},'a top score on a step keeps that step');
  assert.deepEqual(C.scoreRange(ds(.3,.6,[.45])),{min:30,max:60,value:60},'never below the default');
  assert.deepEqual(C.scoreRange(ds(.3,.6,[])),{min:30,max:60,value:60});
});
test('one badge per Finds row: attention before plain, otherwise the order given',()=>{
  const a=(text,tone)=>({text,tone});
  assert.equal(C.rowBadge([]),null);
  assert.deepEqual(C.rowBadge([a('Near shore','plain'),a('Intertidal','attention')]),a('Intertidal','attention'));
  assert.deepEqual(C.rowBadge([a('No AIS match','attention'),a('Intertidal','attention')]),a('No AIS match','attention'));
  assert.deepEqual(C.rowBadge([a('Near shore','plain'),a('Same spot both images','plain')]),a('Near shore','plain'));
});

// The Finds core's logic (explorer-core.js) on published places, with the real kind and enricher modules applied in the
// page's load order (AIS, shape, timeline), as explorer.js load() does.
const SRC=path.join(__dirname,'../src/swath_observatory');
const readData=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const ships=require(path.join(SRC,'static/finds-ships.js'));
const enrichers=['finds-ships-ais.js','finds-ships-shape.js','finds-timeline.js'].map(f=>require(path.join(SRC,'static',f)));
function place(id){
  globalThis.SwathFindKinds=[ships];   // the shape enricher probes the ships kind before offering size chips
  const ds=readData(`data/ships/${id}-ships.json`), used=[];
  for(const e of enrichers){const rel=e.sidecar({id});if(rel){const side=readData(rel);if(e.apply(ds,side))used.push({e,side});}}
  const filters=[...ships.filters(ds),...used.flatMap(({e})=>e.filters?.(ds)||[])];
  return {ds,used,filters,ctx:n=>({total:ds.passes.length,word:ds.pass_label||'image',passIndex:n})};
}
test('Finds filters AND with the score, and each chip counts as if pressed with the others it would join',()=>{
  const {ds,filters}=place('goldengate'), dets=ds.passes[0].detections, t=ds.default_score, by=id=>filters.find(f=>f.id===id);
  // a size chip that drops some unmatched finds and holds some matched ones, so its count with No AIS match pressed
  // differs from its count alone
  const noAis=by('no-ais'), size=filters.find(f=>f.id.startsWith('size-')&&dets.some(d=>d.score>=t&&noAis.test(d)&&!f.test(d))&&dets.some(d=>d.score>=t&&f.test(d)&&!noAis.test(d)));
  assert.ok(noAis&&size,'Golden Gate has the No AIS match chip and a size chip that only partly overlaps it');
  const both=C.findsVisible(dets,t,[noAis,size]);
  assert.deepEqual(both,dets.filter(d=>d.score>=t&&noAis.test(d)&&size.test(d)),'active chips AND');
  assert.ok(both.length<C.findsVisible(dets,t,[noAis]).length);
  const chips=C.chips(filters,new Set(['no-ais']),dets,t), chip=x=>chips.find(c=>c.f.id===x.id);
  assert.equal(chip(noAis).n,C.findsVisible(dets,t,[noAis]).length);assert.equal(chip(noAis).on,true);
  assert.equal(chip(size).n,both.length,'an unpressed chip counts what pressing it would show');
  assert.ok(chip(size).n<C.findsVisible(dets,t,[size]).length,'with No AIS match pressed, not the size chip alone');
  // pressing one size chip disables the others: no find is in two size classes
  const pan=place('panama'), pdets=pan.ds.passes[0].detections, sizes=pan.filters.filter(f=>f.id.startsWith('size-'));
  assert.ok(sizes.length>=2);
  for(const on of sizes)for(const c of C.chips(pan.filters,new Set([on.id]),pdets,pan.ds.default_score))
    if(c.f!==on)assert.deepEqual([c.n,c.disabled],[0,true],`${on.label} pressed: ${c.f.label}`);
  assert.ok(C.chips(filters,new Set(),dets,t).every(c=>c.n===C.findsVisible(dets,t,[c.f]).length&&c.n<C.findsVisible(dets,t,[]).length));
});
test('Finds chips never leave the row: an unpressed chip at 0 is disabled, so the controls below stay put',()=>{
  const {ds,filters}=place('oban'), t=ds.default_score, rows=ds.passes.map(p=>C.chips(filters,new Set(),p.detections,t));
  assert.ok(rows.every(r=>r.length===filters.length&&r.length===1),'New on every Oban image');
  assert.ok(rows[0][0].n===0&&rows[0][0].disabled,'the first image of a burst has no New find: the chip stays, disabled');
  assert.ok(rows.some(r=>r[0].n>0&&!r[0].disabled));
  assert.deepEqual(C.chips(filters,new Set(['new']),ds.passes[0].detections,t).map(c=>[c.on,c.n,c.disabled]),[[true,0,false]],'a pressed chip at 0 can be released');
  for(const score of [.3,.95])assert.equal(C.chips(filters,new Set(),ds.passes[5].detections,score).length,1,'the slider never removes a chip');
});
test('Finds chart bars and Play: a day bar stands for its busiest image; Play starts at the first bar after an automatic pick or from the end',()=>{
  assert.equal(C.lead([0,1,2],[3,9,1]),1);assert.equal(C.lead([4,5],[0,0,0,0,2,2,7]),4,'the first on a tie');
  const {ds}=place('oban'), counts=ds.passes.map(p=>C.findsVisible(p.detections,ds.default_score,[]).length);
  const bars=require(path.join(SRC,'static/finds-timeline.js')).layout(ds.passes.map(p=>p.datetime),352).items.filter(i=>i.type==='bar');
  for(const b of bars)assert.equal(counts[C.lead(b.passes,counts)],Math.max(...b.passes.map(n=>counts[n])));
  const last=bars.at(-1).passes[0], mid=bars[4].passes[0];
  assert.deepEqual([C.playStart(bars,mid,true),C.playStart(bars,last,false),C.playStart(bars,mid,false),C.playStart(bars,0,false)],[0,0,4,0]);
});
test('Finds: only pressed chips filter, and a new place keeps only the pressed chips it has',()=>{
  const oban=place('oban'), gg=place('goldengate'), dets=oban.ds.passes.find(p=>p.detections.some(d=>d.timeline?.status==='new')).detections, t=oban.ds.default_score;
  assert.deepEqual(C.activeFilters(oban.filters,new Set()),[]);
  assert.deepEqual(C.findsVisible(dets,t,C.activeFilters(oban.filters,new Set())),C.findsVisible(dets,t,[]),'no chip pressed: the score alone');
  assert.ok(C.findsVisible(dets,t,C.activeFilters(oban.filters,new Set(['new']))).length<C.findsVisible(dets,t,[]).length);
  const active=new Set(['new']);
  assert.deepEqual([...C.pruneActive(active,oban.filters)],['new'],'Oban keeps New');
  assert.deepEqual([...C.pruneActive(active,gg.filters)],[],'Golden Gate has no New chip: dropped, so it is not pressed back at Oban');
});
test('Finds chips reserve the width of their largest count, so the row never rewraps as counts change',()=>{
  for(const id of ['losangeles','oban','goldengate','singapore']){
    const {ds,filters}=place(id), digits=C.chipDigits(ds,filters);
    for(const f of filters)for(const p of ds.passes)for(const score of [ds.min_score,ds.default_score,.95])
      for(const c of C.chips(filters,new Set([f.id]),p.detections,score))
        assert.ok(String(c.n).length<=digits.get(c.f.id),`${id} ${c.f.label}: ${c.n} fits ${digits.get(c.f.id)} digits`);
  }
});
test('Finds: a bar shows the image on screen when it holds it, otherwise its busiest',()=>{
  const {ds}=place('oban'), counts=ds.passes.map(p=>C.findsVisible(p.detections,ds.default_score,[]).length);
  const bars=require(path.join(SRC,'static/finds-timeline.js')).layout(ds.passes.map(p=>p.datetime),352).items.filter(i=>i.type==='bar');
  const deep=bars.find(b=>b.passes.length>2&&b.passes.some(n=>counts[n]<Math.max(...b.passes.map(m=>counts[m]))));
  const quiet=deep.passes.find(n=>counts[n]<Math.max(...deep.passes.map(m=>counts[m])));
  assert.equal(C.barPass(deep.passes,quiet,counts),quiet,'the image on screen');
  assert.equal(C.barPass(deep.passes,-1,counts),C.lead(deep.passes,counts),'otherwise the busiest');
});
test('Finds kind switch: the user\'s place carries over, else the place that kind last showed, else the place on screen, else featured',()=>{
  const ships=JSON.parse(fs.readFileSync(path.join(SRC,'data/ships/sites.json'),'utf8')).sites.map(s=>s.id);
  const slicks=JSON.parse(fs.readFileSync(path.join(SRC,'data/finds/slicks/index.json'),'utf8')).sites.map(s=>s.id);
  // Oban (picked) → Slicks → Ships: Tenerife, then Oban again
  assert.equal(C.kindPlace(slicks,'oban',undefined,'oban','tenerife'),'tenerife');
  assert.equal(C.kindPlace(ships,null,'oban','tenerife','panama'),'oban');
  // Panama (shown by the globe's button, not picked) → Slicks → Ships: Panama, not Tenerife
  assert.equal(C.kindPlace(slicks,null,undefined,'panama','tenerife'),'tenerife');
  assert.equal(C.kindPlace(ships,null,'panama','tenerife','panama'),'panama');
  // Tenerife picked in Ships carries to Slicks; the Tenerife example (not picked) shows Tenerife in a kind not yet shown
  assert.equal(C.kindPlace(slicks,'tenerife','tenerife','tenerife','tenerife'),'tenerife');
  assert.equal(C.kindPlace(ships,null,undefined,'tenerife','panama'),'tenerife');
  assert.equal(C.kindPlace(ships,null,undefined,undefined,'nowhere'),ships[0]);
  // Tenerife picked with the Slicks map dot, after Ships last showed Oban: Ships carries Tenerife
  assert.equal(C.kindPlace(ships,'tenerife','oban','tenerife','panama'),'tenerife');
});
test('Finds rows and tooltips carry the enrichers: the AIS badge outranks, the zone names itself in the tooltip',()=>{
  const ore=place('oresund');let unmatched=0;
  ore.ds.passes.forEach((p,n)=>p.detections.forEach(d=>{if(d.ais?.state!=='unmatched')return;unmatched++;
    assert.deepEqual(C.findRow(ships,ore.used,d,ore.ctx(n)).badge,{text:'No AIS match',tone:'attention'});
    assert.ok(C.findMark(ships,ore.used,d,ore.ctx(n)).modifiers.has('attention'));}));
  assert.ok(unmatched>0);
  const oban=place('oban'), k=oban.ds.passes.findIndex(p=>p.datetime.startsWith('2024-05-06T10:26')), d=oban.ds.passes[k].detections[0], c=oban.ctx(k);
  assert.deepEqual(C.findRow(ships,oban.used,d,c).badge,{text:'Inland water',tone:'attention'});
  assert.equal(C.findTip(ships,oban.used,d,c),`${ships.tooltip(d,c)} · Inland water`);
  assert.ok(C.findMark(ships,oban.used,d,c).modifiers.has('attention'));
  const measured=oban.ds.passes.flatMap(p=>p.detections).find(x=>x.shape?.heading_deg!=null&&x.shape.center);
  assert.notDeepEqual(C.findMark(ships,oban.used,measured,c).ring,measured.box,'the shape enricher\'s outline replaces the box');
  delete globalThis.SwathFindKinds;
});
