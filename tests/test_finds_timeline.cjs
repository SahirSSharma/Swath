// Timeline module (static/finds-timeline.js) on its real data: Oban's chart, the New chip, the marks and the card.
// New is recomputed here from the published detections, independently of scripts/finds/timeline.py; the card is
// pinned to the figures docs/FINDS-TIMELINE.md quotes.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const SRC=path.join(__dirname,'../src/swath_observatory');
const read=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const timeline=require(process.env.TIMELINE_MODULE||path.join(SRC,'static/finds-timeline.js'));
const ships=require(path.join(SRC,'static/finds-ships.js'));
const SHIPS=read('data/ships/oban-ships.json'), SIDE=read('data/finds/ships/timeline/oban.json');
const fresh=()=>structuredClone(SHIPS);
const SEA_BRIGHT='sea\u00a0brighter\u00a0than\u00a0land';   // no-break spaces: one piece when the date line wraps

// New: no detection at any score within 25 m in an earlier image of the same burst (bursts split at gaps over 30 days),
// on positions with each image's published offset (offset_m) removed. Finds in a published zone take no part.
function expected(ds,side){
  const lat0=(ds.preview_bounds[1]+ds.preview_bounds[3])/2, kx=111320*Math.cos(lat0*Math.PI/180), ky=110570;
  const zone=(k,i)=>side.passes[k].detections[i].zone;
  const pos=ds.passes.map((p,k)=>p.detections.map(d=>[d.lon*kx-side.passes[k].offset_m[0],d.lat*ky-side.passes[k].offset_m[1]]));
  const kept=pos.map((q,k)=>q.filter((_,i)=>!zone(k,i)));
  const burst=[0];for(let k=1;k<ds.passes.length;k++)burst.push(burst[k-1]+((Date.parse(ds.passes[k].datetime)-Date.parse(ds.passes[k-1].datetime))/864e5>30?1:0));
  return pos.map((mine,k)=>{
    const earlier=kept.filter((_,j)=>j<k&&burst[j]===burst[k]);
    return mine.map(([x,y],i)=>{
      if(zone(k,i))return {status:null,n:0};
      const n=earlier.filter(q=>q.some(([u,v])=>Math.hypot(x-u,y-v)<=25)).length;return {status:earlier.length?(n?'seen':'new'):null,n};
    });
  });
}

test('Oban draws as 13 day bars and one "23 months later" marker at every panel width',()=>{
  const times=SHIPS.passes.map(p=>p.datetime);
  assert.equal(times.length,45);
  // 672 px and up would fit 45 bars of 12 px (phones 705-720 px wide); the day bars stay, so the gap never disappears.
  for(const width of [309,352,384,456,560,671,672,682,900,1400]){
    const {items,bars,gaps}=timeline.layout(times,width);
    assert.equal(bars,13,`${width}px`);assert.equal(gaps,1,`${width}px`);
    assert.deepEqual(items.filter(i=>i.type==='gap').map(i=>i.label),['23 months later']);
    assert.equal(items.findIndex(i=>i.type==='gap'),8,'eight May 2024 days, then the gap');
    assert.deepEqual(items.filter(i=>i.type==='bar').flatMap(i=>i.passes),times.map((_,n)=>n));
  }
});

test('a gap marker counts whole months, one month in the singular',()=>{
  const gap=days=>timeline.layout(['2026-01-01T10:00:00Z',new Date(Date.parse('2026-01-01T10:00:00Z')+days*864e5).toISOString()],20).items.find(i=>i.type==='gap')?.label;
  assert.deepEqual([30,31,45,46,705].map(gap),[undefined,'1 month later','1 month later','2 months later','23 months later']);
});

test('the New chip counts exactly the finds with nothing within 25 m earlier in the same burst, zones left out',()=>{
  const ds=fresh();assert.equal(timeline.apply(ds,SIDE),true);
  const [chip]=timeline.filters(ds), want=expected(SHIPS,SIDE), t=ds.default_score;
  assert.deepEqual({id:chip.id,label:chip.label},{id:'new',label:'New'});
  const byBurst=[0,0];
  ds.passes.forEach((p,k)=>{
    const shown=p.detections.filter(d=>d.score>=t&&chip.test(d)).length;
    assert.equal(shown,want[k].filter((m,i)=>m.status==='new'&&p.detections[i].score>=t).length,p.datetime);
    byBurst[SIDE.passes[k].burst]+=shown;
    p.detections.forEach((d,i)=>{
      if(SIDE.passes[k].detections[i].zone)assert.equal(chip.test(d),false,'a zone find is never New');
    });
  });
  assert.deepEqual(byBurst,[28,6],'New at 60% per burst, as docs/FINDS-TIMELINE.md quotes');
  const firsts=[0,SHIPS.passes.findIndex(p=>p.datetime.startsWith('2026'))];
  for(const k of firsts)assert.ok(ds.passes[k].detections.every(d=>!chip.test(d)),'the first image of a burst has no new finds');
});

test('a ring is dashed exactly when its row and tooltip say "seen 3 or more"; amber exactly on zone finds',()=>{
  // Built as the core's markOf() does: the kind's modifiers plus every enricher's. The row and tooltip are the kind's.
  const ds=fresh();timeline.apply(ds,SIDE);
  const ctx={total:ds.passes.length,word:ds.pass_label},bad=[],amber=[];
  ds.passes.forEach((p,k)=>p.detections.forEach((d,i)=>{
    const m=new Set([...ships.mark(d,ctx).modifiers,...timeline.modifiers(d)]), row=ships.row(d,ctx).text, tip=ships.tooltip(d,ctx);
    const said=Number((row.match(/seen (\d+) of/)||[,1])[1]), tipSaid=Number(tip.match(/seen (\d+) of/)[1]);
    if(m.has('steady')!==(said>=3)||tipSaid!==said)bad.push(`${p.datetime.slice(0,16)} #${i}: ${m.has('steady')?'dashed':'solid'} ring, row "${row}"`);
    if(m.has('attention')!==Boolean(SIDE.passes[k].detections[i].zone))amber.push(`${p.datetime.slice(0,16)} #${i}`);
  }));
  assert.deepEqual(bad,[],`${bad.length} rings disagree with their row`);
  assert.deepEqual(amber,[],`${amber.length} rings amber off a zone or plain in one`);
});

test('a sidecar for other detections is refused and changes nothing',()=>{
  const ds=fresh(), shifted=structuredClone(SIDE);shifted.passes[3].datetime=shifted.passes[4].datetime;
  assert.equal(timeline.apply(ds,shifted),false);
  assert.ok(ds.passes.every(p=>p.detections.every(d=>!('timeline' in d))));
  const other=read('data/ships/panama-ships.json');
  assert.equal(timeline.sidecar({id:'panama'}),null);assert.equal(timeline.apply(other,SIDE),false);
});

test('badges and tooltip suffixes only on finds in a zone; the sea-bright flag is one note per image, not a badge per row',()=>{
  const ds=fresh();timeline.apply(ds,SIDE);
  const text={foreshore:'Intertidal',bridge:'Near Connel Bridge',inland:'Inland water'};
  ds.passes.forEach((p,k)=>{
    p.detections.forEach((d,i)=>{const z=SIDE.passes[k].detections[i].zone;assert.deepEqual(timeline.badges(d),z?[{text:text[z],tone:'attention'}]:[],`${p.datetime} #${i}`);
      assert.equal(timeline.tooltip(d),z?text[z]:null,`${p.datetime} #${i}: the tooltip names the zone like the badge`);});
    assert.equal(timeline.note(ds,k),SIDE.passes[k].sea_bright?SEA_BRIGHT:null,p.datetime);
  });
  assert.equal(ds.passes.filter((_,k)=>timeline.note(ds,k)).length,7);
});

test('the card is the geometry table and the caveats docs/FINDS-TIMELINE.md quotes',()=>{
  const ds=fresh();timeline.apply(ds,SIDE);
  assert.deepEqual(timeline.card(ds,SIDE),[
    {text:'Counts from different viewing geometries don\'t compare directly.',tone:'caveat'},
    {table:{head:['Orbit, look','Images','Incidence','Median at 60%'],rows:[
      ['Ascending, right-looking','14','14–45°','11'],
      ['Descending, left-looking','10','16–40°','9'],
      ['Ascending, left-looking','10','11–40°','7.5'],
      ['Descending, right-looking','9','13–45°','9'],
      ['Two looks combined','2','11–40°','6']]}},
    {text:'Sea brighter than land in 7 of 45 images, counts unreliable (UTC): '+['May 4, 2024 15:43','May 6 10:26','May 7 02:35','May 7 10:24','May 9 16:25','May 10 10:11','May 10 16:05'].map(x=>x.replaceAll(' ','\u00a0')).join(' · ')+'.',tone:'caveat'},
    {text:'Amber rings: intertidal, inland water or within 100 m of Connel Bridge; may be false. 31 of 392 finds at 60%: counted, never New.',tone:'caveat'},
    {text:'New: nothing within 25 m in an earlier image of the same burst (May 2024, April 2026). Not proof of an arrival.',tone:'hint'},
    {text:'Intertidal ground: Contains Ordnance Survey data © Crown copyright and database right 2026, Open Government Licence v3.0. Inland water and Connel Bridge: © OpenStreetMap contributors.',tone:'hint',
      links:[{text:'Open Government Licence v3.0',href:'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'},{text:'OpenStreetMap contributors',href:'https://www.openstreetmap.org/copyright'}]},
  ]);
  // The card and the date line say "brighter": true while every flagged image is strictly above 0 dB (the flag is >= 0).
  assert.ok(SIDE.passes.filter(p=>p.sea_bright).every(p=>p.water_minus_land_db>0));
});

test('the Loch Eck find on 6 May 2024 10:26 is amber, badged "Inland water" and not New',()=>{
  const ds=fresh();timeline.apply(ds,SIDE);
  const k=ds.passes.findIndex(p=>p.datetime.startsWith('2024-05-06T10:26')), d=ds.passes[k].detections[0];
  assert.ok(d.score>=0.9);
  assert.deepEqual(timeline.badges(d),[{text:'Inland water',tone:'attention'}]);
  assert.deepEqual(timeline.modifiers(d),['attention']);
  assert.equal(timeline.filters(ds)[0].test(d),false);
  assert.equal(timeline.note(ds,k),SEA_BRIGHT);
});
