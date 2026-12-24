// Slicks kind module (static/finds-slicks.js) on its published data: wording, badges, marks, card and bubble.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const SRC=path.join(__dirname,'../src/swath_observatory');
const kind=require(path.join(SRC,'static/finds-slicks.js'));
const read=rel=>JSON.parse(fs.readFileSync(path.join(SRC,rel),'utf8'));
const index=read(kind.index), places=Object.fromEntries(kind.places(index).map(p=>[p.id,read(p.data)]));
const ctxOf=(ds,n=0)=>({total:ds.passes.length,word:ds.pass_label,passIndex:n});
const all=ds=>ds.passes.flatMap((p,n)=>p.detections.map(d=>({d,n})));

test('slicks kind: label, nouns, bubble and copy rules',()=>{
  assert.equal(kind.label,'Slicks');assert.ok(kind.label.length<=7);
  assert.deepEqual(kind.noun,['possible slick','possible slicks']);
  assert.equal(kind.bubble.title,'How we built this slick finder');
  assert.ok(kind.bubble.steps.length>=3&&kind.bubble.steps.length<=4);
  const copy=JSON.stringify([kind.heading,kind.tag,kind.status,kind.hover,kind.bubble]).toLowerCase();
  for(const word of ['dark','spill','leak','pipeline','platform','!'])assert.ok(!copy.includes(word),`copy says "${word}"`);
  assert.match(kind.bubble.steps.find(([b])=>b==='Shape.')[1],/scored on depth, edges, elongation and size\./,'the bubble names the score terms');
  assert.deepEqual([kind.scoreLabel,kind.scoreNoun,kind.scoreText(0.3)],['Minimum score','score','0.30'],'the score is 0-1, never a percentage');
  assert.equal(kind.status,undefined,'no status line: the heading, the summary and the intro say what is shown');
});

const span=km=>km<1?`${Math.round(km*100)*10} m`:`${km.toFixed(1)} km`;
test('rows read area and end-to-end length, with ≥ for a patch cut by the image edge, and only exception badges',()=>{
  for(const ds of Object.values(places))for(const {d,n} of all(ds)){
    const r=kind.row(d,ctxOf(ds,n));
    assert.match(r.text,/^≥?\d+(\.\d+)? km² · (\d+0 m|\d+\.\d km) long$/);
    assert.ok(r.text.endsWith(` · ${span(d.length_km)} long`));
    assert.equal(r.text.startsWith('≥'),d.clipped);
    assert.deepEqual(r.badges.map(b=>b.text),[...(d.low_wind?['Low wind']:[]),...(d.rain?['Rain']:[]),...(d.passes_seen>=3?[`Same spot ${d.passes_seen} ${ds.pass_label}s`]:[])]);
    assert.ok(r.badges.every(b=>b.tone==='attention'),'badges are exceptions only');
    const m=kind.mark(d,ctxOf(ds,n));
    assert.equal(m.shape,'area');assert.equal(m.ring,d.outline);
    assert.deepEqual(m.modifiers,d.low_wind||d.rain||d.passes_seen>=3?['attention']:[]);
    assert.ok(!m.modifiers.includes('steady'),'recurrence is never drawn as confidence');
  }
  const ten=places.tenerife, big=all(ten).map(x=>x.d).sort((a,b)=>b.area_km2-a.area_km2)[0];
  assert.equal(kind.row(big,ctxOf(ten)).text,`${big.clipped?'≥':''}${big.area_km2.toFixed(2)} km² · ${span(big.length_km)} long`);
  const feb20=ten.passes.find(p=>p.datetime.startsWith('2026-02-20')).detections[0];
  assert.equal(kind.row(feb20,ctxOf(ten)).text,'0.08 km² · 760 m long','the 20 Feb filament spans 760 m end to end');
});

test('intro says how many images were readable; the card lists every image with its readability',()=>{
  const ten=places.tenerife;
  assert.equal(kind.intro(ten,ctxOf(ten)),`Readable sea: ${ten.passes.length} of 19 nights.`,'unreadable nights are said, not counted as clean');
  assert.equal(kind.intro({...ten,excluded_passes:[]},ctxOf(ten)),'','no readability line when every image is readable');
  // dates keep no-break spaces, so "Feb 11 02:13" never wraps in the table's first column; compared here with plain spaces
  const sp=t=>t.replace(/\u00a0/g,' '), card=kind.card(ten), table=card.find(b=>b.table&&b.table.head[0]==='Image (UTC)');
  assert.ok(table.table.rows.every(r=>!r[0].includes(' ')),'no breakable space in a date');
  const rows=table.table.rows.map(r=>r.map(sp));
  assert.equal(rows.length,19);
  assert.equal(rows.filter(r=>r.at(-1)==='No').length,ten.excluded_passes.length);
  assert.deepEqual(rows.map(r=>r[0]).slice(0,2),['Feb 11 02:13','Feb 12 02:13'],'dates as the core writes them; one year: no year');
  const feb22=ten.passes.find(p=>p.datetime.startsWith('2026-02-22'));
  assert.deepEqual(rows.find(r=>r[0]==='Feb 22 02:13'),['Feb 22 02:13',`${feb22.sea.margin_db.toFixed(1)} dB`,`${feb22.wind_ms.toFixed(1)} m/s`,`${feb22.rain_mm.toFixed(1)} mm`,'Yes']);
  const twoYears={...ten,excluded_passes:[...ten.excluded_passes.slice(1),{...ten.excluded_passes[0],datetime:'2025-12-30T02:13:00Z'}]};
  assert.equal(sp(kind.card(twoYears).find(b=>b.table).table.rows[0][0]),'Dec 30, 2025 02:13','two years: the year in each row');
  const score=card.find(b=>b.text&&b.text.startsWith('Score '));
  assert.match(score.text,/^Score 0\.30 or more: \d+% of chips labelled oil, \d+% of the rest\.$/,'the score is shown as 0-1, not a percentage');
  // "oil" only in the denial and as the outside dataset's labels, never as a claim about a find (docs/FINDS.md)
  for(const t of card.flatMap(b=>b.table?b.table.head:[b.text]))
    assert.ok(!/\boil\b/i.test(t.replace(/not an identified oil slick|[Ll]abelled (not )?oil/g,'')),t);
  assert.ok(!card.some(b=>/is chance|is perfect/.test(b.text||'')),'no explainer sentence');
  assert.equal(kind.scoreText(0.35),'0.35');
  assert.equal(card[0].text,ten.limitations[0]);
  const ev=card.find(b=>b.table&&b.table.head[0]==='Chips');
  assert.deepEqual(ev.table.rows.map(r=>r[0]),['All chips','Chips with a patch']);
  assert.ok(card.some(b=>b.text&&b.text.includes('CC BY-SA 4.0')),'outside data credited');
  // the credits sit right under the table of images, wind and rain, with the links the licences ask for
  const credits=card[card.indexOf(table)+1];
  assert.equal(credits.text,ten.attribution);assert.equal(credits.tone,'hint');
  for(const credit of ['ICEYE','OpenStreetMap contributors','Weather data by Open-Meteo.com','Copernicus Climate Change Service information',
    'Neither the European Commission nor ECMWF is responsible for any use that may be made of the Copernicus information or data it contains.',
    'ERA5 hourly data on single levels from 1940 to present'])
    assert.ok(credits.text.includes(credit),`card credits ${credit}`);
  const href=(b,text)=>(b.links||[]).find(l=>l.text===text)?.href;
  assert.equal(href(credits,'Weather data by Open-Meteo.com'),'https://open-meteo.com/');
  assert.equal(href(credits,'CC BY 4.0'),'https://creativecommons.org/licenses/by/4.0/');
  assert.equal(credits.links.filter(l=>l.text==='CC BY 4.0').length,3,'ICEYE\'s, Open-Meteo\'s and Copernicus\'s licence each linked');
  assert.equal(href(credits,'10.24381/cds.adbb2d47'),'https://doi.org/10.24381/cds.adbb2d47','the ERA5 catalogue entry, by its DOI');
  const chips=card.find(b=>b.text&&b.text.startsWith('Chips: '));
  assert.equal(href(chips,'CC BY-SA 4.0'),'https://creativecommons.org/licenses/by-sa/4.0/');
  assert.equal(href(chips,'doi:10.25919/4v55-dn16'),'https://doi.org/10.25919/4v55-dn16');
  for(const b of card.filter(b=>b.links)){
    // in reading order, so a renderer can wrap each one in turn
    let at=0;for(const l of b.links){const i=b.text.indexOf(l.text,at);assert.ok(i>=0&&/^https:\/\//.test(l.href),l.text);at=i+l.text.length;}
  }
});
