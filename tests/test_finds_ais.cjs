// AIS enricher (static/finds-ships-ais.js, docs/FINDS-AIS.md) on its real sidecars: what a visitor sees (chip, amber
// marks, badges, card numbers) is computed from the data, carries no identity and never says more than the data does.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const SRC=path.join(__dirname,'../src/swath_observatory');
const read=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const ais=require(path.join(SRC,'static/finds-ships-ais.js'));
const ships=require(path.join(SRC,'static/finds-ships.js'));
const places=ships.places(read(ships.index));
const ctxOf=(ds,n)=>({total:ds.passes.length,word:ds.pass_label,passIndex:n});
const pct=v=>`${Math.round(v*100)}%`;

const median=xs=>{const v=[...xs].sort((a,b)=>a-b),h=v.length>>1;return v.length%2?v[h]:(v[h-1]+v[h])/2;};

// What the card and the chip show must follow from the joined detections, not only from the sidecar's own summary.
function checkShown(ds,side){
  const at=ds.default_score, count={matched:0,unmatched:0,fixed:0}, metres=[];
  ds.passes.forEach(p=>p.detections.forEach(d=>{if(d.ais&&d.score>=at){count[d.ais.state]++;if(d.ais.state==='matched')metres.push(d.ais.m);}}));
  const card=ais.card(ds,side), text=card.filter(b=>b.text).map(b=>b.text);
  const med=!metres.length?'':metres.length===1?` (${metres[0]} m)`:` (median ${Math.round(median(metres))} m)`;   // over the matched finds shown
  assert.ok(text.includes(`Finds at ≥${pct(at)}: ${count.matched} AIS match${med} · ${count.unmatched} no AIS match · ${count.fixed} near shore or fixed objects.`),`card counts ${JSON.stringify(count)} ${metres}`);
  for(const p of side.passes)   // the card is shown only for passes the receivers were hearing ships around
    assert.equal(p.coverage,p.tiles.some(t=>t.vessels_reporting>=side.match_rule.coverage.vessels),'coverage from vessels reporting');
  const s=side.summary, bands=card.find(b=>b.table);
  assert.equal(text[0],`AIS ships on the water: ${s.vessels_seen} of ${s.vessels_on_water} seen.`);
  assert.equal(Boolean(bands),s.by_length.length>1,'a length table only when it adds a second band');
  if(bands){
    for(const r of bands.table.rows)assert.match(r[0],/^(under 20 m|\d+–\d+ m|200 m and over|unknown)$/);
    assert.deepEqual(bands.table.rows.map(r=>[Number(r[1]),Number(r[2])]),s.by_length.map(b=>[b.on_water,b.seen]));
    assert.equal(bands.table.rows.reduce((a,r)=>a+Number(r[1]),0),s.vessels_on_water);
    assert.equal(bands.table.rows.reduce((a,r)=>a+Number(r[2]),0),s.vessels_seen);
  }
  const all=JSON.stringify(card)+JSON.stringify(ais.filters(ds));
  assert.ok(!/dark|mmsi|imo\b|call ?sign/i.test(all),'card and chip carry no identity and never say dark');
  return card;
}

test('the enricher asks only for sidecars that exist and joins only the file they were made from',()=>{
  for(const place of places){
    const rel=ais.sidecar(place);
    if(rel===null)continue;
    assert.equal(rel,`data/finds/ships/ais/${place.id}.json`);
    assert.ok(fs.existsSync(path.join(SRC,rel)),rel);
    const ds=read(place.data), before=JSON.stringify(ds), side=read(rel);
    assert.equal(ais.apply(ds,{...side,based_on:{...side.based_on,generated_at:'1970-01-01T00:00:00+00:00'}}),false);
    assert.equal(ais.apply(ds,{...side,passes:side.passes.slice(1)}),false,'a pass missing');
    assert.equal(ais.apply(ds,{...side,passes:side.passes.map((p,n)=>n?p:{...p,datetime:'2020-01-01T00:00:00Z'})}),false,'a pass of another time');
    assert.equal(JSON.stringify(ds),before,'a refused sidecar changes nothing');
  }
  assert.deepEqual(places.filter(p=>ais.sidecar(p)).map(p=>p.id).sort(),['goldengate','oresund']);
});

for(const id of ['oresund','goldengate'])test(`${id}: chip, marks, badges and card follow the data`,()=>{
  const place=places.find(p=>p.id===id), ds=read(place.data), side=read(ais.sidecar(place));
  assert.equal(ais.apply(ds,side),true);
  const [chip]=ais.filters(ds);
  assert.equal(chip.label,'No AIS match');
  side.passes.forEach((p,n)=>{
    const unmatched=new Set(p.detections.filter(e=>e.ais==='unmatched').map(e=>e.i));
    assert.ok(p.coverage||unmatched.size===0,'no coverage, no missing match');
    ds.passes[n].detections.forEach((d,i)=>{
      const badges=ais.badges(d,ctxOf(ds,n)), mods=ais.modifiers(d), state=d.ais&&d.ais.state;
      assert.equal(chip.test(d),unmatched.has(i));
      assert.deepEqual(mods,unmatched.has(i)?['attention']:[]);
      if(state==='unmatched')assert.deepEqual(badges,[{text:'No AIS match',tone:'attention'}]);
      else if(state==='fixed'){assert.equal(badges.length,1);assert.equal(badges[0].tone,'plain');assert.match(badges[0].text,/^(Near |Same spot)/);}
      else assert.deepEqual(badges,[],'no badge for a match or for no data');
    });
  });
  const card=checkShown(ds,side);
  assert.deepEqual(card.at(-1),{text:`AIS: ${side.credit}. Shore and structures © OpenStreetMap contributors.`,tone:'hint',
    links:[{text:'OpenStreetMap contributors',href:'https://www.openstreetmap.org/copyright'}]},'the fixed objects come from OpenStreetMap: credited, licence page linked');
  assert.equal(ds.ais.credit,side.credit,'the shape card reads this credit to name each AIS source once');
  assert.ok(card.some(b=>b.tone==='caveat'));
});

test('a sidecar whose summary disagrees with its detections is caught',()=>{
  const place=places.find(p=>p.id==='oresund'), ds=read(place.data), side=read(ais.sidecar(place));
  ais.apply(ds,side);
  checkShown(ds,side);
  const wrong=structuredClone(side);wrong.summary.unmatched+=1;
  assert.throws(()=>checkShown(ds,wrong));
  const named=structuredClone(side);named.credit='MMSI 219000000';
  assert.throws(()=>checkShown(ds,named));
  const far=structuredClone(side);far.summary.match_distance_m.median=9999;
  assert.throws(()=>checkShown(ds,far));
  const band=structuredClone(side);band.summary.by_length[0].band='large ships';
  assert.throws(()=>checkShown(ds,band));
  const deaf=structuredClone(side);deaf.passes[1].tiles[0].vessels_reporting=2;
  assert.throws(()=>checkShown(ds,deaf));
});

test('goldengate: one length band, so no table repeating the line above it',()=>{
  const place=places.find(p=>p.id==='goldengate'), ds=read(place.data), side=read(ais.sidecar(place));
  ais.apply(ds,side);
  assert.equal(side.summary.by_length.length,1);
  assert.equal(checkShown(ds,side).find(b=>b.table),undefined);
});

test('fixed finds name what they are near, in the words of docs/FINDS-AIS.md',()=>{
  const fixed=near=>ais.badges({ais:{state:'fixed',near}},{total:3,word:'image',passIndex:0});
  const words={mark:'Near sea mark',structure:'Near structure',bridge:'Near bridge',islet:'Near islet or rock',shore:'Near shore'};
  for(const [near,text] of Object.entries(words))assert.deepEqual(fixed(near),[{text,tone:'plain'}],near);
  assert.deepEqual(fixed('repeat'),[{text:'Same spot, other images',tone:'plain'}]);
  assert.deepEqual(ais.badges({ais:{state:'fixed',near:'repeat'}},{total:2,word:'image',passIndex:0}),[{text:'Same spot both images',tone:'plain'}]);
  const used=new Set(['oresund','goldengate'].flatMap(id=>read(`data/finds/ships/ais/${id}.json`).passes.flatMap(p=>p.detections.filter(e=>e.ais==='fixed').map(e=>e.near))));
  assert.ok([...used].every(n=>n in words||n==='repeat'),'every published near value has its words');
});
