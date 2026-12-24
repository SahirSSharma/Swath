(function(root){
  const api = {
    validateArea(bbox){
      if(!Array.isArray(bbox)||bbox.length!==4||!bbox.every(Number.isFinite))throw Error('Pick an area.');
      const [w,s,e,n]=bbox;
      if(w < -180||e > 180||s < -85||n > 85||w>=e||s>=n)throw Error('Stay within ±85° and off the date line.');
      if(e-w>4||n-s>4)throw Error('Area too big: max 4° × 4°.');
      return bbox;
    },
    areaAt(lat,lon){return this.validateArea([Math.max(-180,lon-.05),Math.max(-85,lat-.05),Math.min(180,lon+.05),Math.min(85,lat+.05)]);},
    validateDates(start,end){
      const a=Date.parse(start),b=Date.parse(end);
      if(!Number.isFinite(a)||!Number.isFinite(b)||a>b)throw Error('Earliest date first.');
      if(b-a>366*86400000)throw Error('Dates: max one year.');
    },
    safeURL(url){
      if(typeof url!=='string'||!url.trim())return null;
      if(/^(https?:\/\/|\/?(?:data|api)\/)/.test(url))return url;
      return null;
    },
    // scenes (optional): the listed images, so a refused pick names the example pairs to choose from (in a live list
    // those options carry " · example", hence the word).
    comparison(before,after,scenes){
      if(!before||!after)return 'Pick two images.';
      if(before.id===after.id)return 'Pick two different images.';
      if(before.sensor!==after.sensor)return 'Pick two images from the same sensor.';
      if(Date.parse(before.datetime)>=Date.parse(after.datetime))return 'Before must be earlier than After.';
      if(before.sensor!=='sar'||before.origin!=='bundled'||after.origin!=='bundled'||before.id.split(':')[0]!==after.id.split(':')[0]){
        const pairs=api.examplePairs(scenes||[]);
        return pairs.length?`Pick an example pair: ${pairs.length>1?`${pairs.slice(0,-1).join(', ')} or ${pairs.at(-1)}`:pairs[0]}.`:'Only Tenerife example pairs can be compared.';
      }
      return null;
    },
    // The example pairs among the listed images, as "Feb 11→12" (UTC days; the month repeats only when it changes).
    examplePairs(scenes){
      const day=new Intl.DateTimeFormat('en',{month:'short',day:'numeric',timeZone:'UTC'}), groups=new Map();
      for(const s of scenes)if(s.sensor==='sar'&&s.origin==='bundled'){const key=s.id.split(':')[0];groups.set(key,[...(groups.get(key)||[]),s]);}
      return [...groups.values()].filter(g=>g.length===2).map(g=>g.map(s=>new Date(s.datetime)).sort((x,y)=>x-y))
        .sort(([x],[y])=>x-y).map(([a,b])=>{const [ma,da]=day.format(a).split(' '),[mb,db]=day.format(b).split(' ');return `${ma} ${da}→${mb===ma?'':`${mb} `}${db}`;});
    },
    // Compare's preset: the first Before/After the button accepts, or none (both "Choose image"), never a refused pair.
    defaultPair(scenes){
      for(const before of scenes)for(const after of scenes)if(!api.comparison(before,after))return [before,after];
      return null;
    },
    demo(manifest){
      return {bbox:manifest.bbox,start:'2026-02-01',end:'2026-03-01',sar:manifest.pairs.flatMap(pair=>['before','after'].map(side=>({id:`${pair.id}:${side}`,sensor:'sar',datetime:pair[side],bbox:manifest.bbox,preview_bbox:manifest.bbox,preview_url:pair.assets[side].preview,source_url:pair.assets[side].source_url,collection:'ICEYE',license:manifest.license,attribution:manifest.attribution,origin:'bundled',limitations:['Position and alignment not independently checked. Archived 8-bit preview, not live.']}))),optical:[],providers:[{name:'ICEYE example',status:'bundled',message:'not a live search.'}],limitations:[]};
    },
    // Finds slider, in percent, from the place file: min_score, the highest 5-point step at or below its top score
    // (never below the default), and default_score.
    scoreRange(ds){
      const min=Math.round(ds.min_score*100), value=Math.round(ds.default_score*100), scores=ds.passes.flatMap(p=>p.detections.map(d=>d.score));
      return {min,max:Math.max(value,scores.length?Math.floor(Math.max(...scores)*20+1e-9)*5:value),value};
    },
    // One badge per Finds row: the first attention badge, else the first plain one. The caller passes the kind's badges
    // first, then each enricher's in load order (AIS, shape, timeline), so "No AIS match" outranks a zone badge.
    rowBadge(badges){return badges.find(b=>b.tone==='attention')||badges[0]||null;},
    // Finds core logic, pure so tests/test_explorer.cjs runs it on the published places. `used` is the enrichers whose
    // sidecars applied, in load order: [{e, side}].
    // A find is visible when it clears the score and every given filter (they AND).
    findsVisible(dets,threshold,tests){return dets.filter(d=>d.score>=threshold&&tests.every(f=>f.test(d)));},
    // Every filter of the place is a chip, counted as if pressed; an unpressed chip at 0 is disabled, never removed, so
    // stepping images or moving the slider never moves the chart and the controls below the chips.
    chips(filters,active,dets,threshold){
      return filters.map(f=>{const on=active.has(f.id), n=api.findsVisible(dets,threshold,filters.filter(g=>g.id===f.id||active.has(g.id))).length;return {f,on,n,disabled:!on&&!n};});
    },
    // Digits of each chip's largest count at the place (any image, the lowest score, the chip alone; pressing others
    // only lowers it): the chip reserves that width, so a count gaining a digit never rewraps the chip row.
    chipDigits(ds,filters){return new Map(filters.map(f=>[f.id,String(Math.max(0,...ds.passes.map(p=>api.findsVisible(p.detections,ds.min_score,[f]).length))).length]));},
    // The filters whose chips are pressed; only these AND with the score.
    activeFilters(filters,active){return filters.filter(f=>active.has(f.id));},
    // A new place keeps only the pressed chips it has, so a chip never comes back pressed at another place.
    pruneActive(active,filters){const ids=new Set(filters.map(f=>f.id));for(const id of [...active])if(!ids.has(id))active.delete(id);return active;},
    // The image a chart bar stands for: its busiest (the one Play shows; the first on a tie).
    lead(passes,counts){return passes.reduce((a,b)=>counts[b]>counts[a]?b:a);},
    // The image a bar shows and counts: the image on screen when the bar holds it, otherwise its busiest.
    barPass(passes,pass,counts){return passes.includes(pass)?pass:api.lead(passes,counts);},
    // The bar Play starts on: the first after an automatic pick or from the last bar, else the bar on screen.
    playStart(bars,pass,autoPicked){const at=bars.findIndex(b=>b.passes.includes(pass));return autoPicked||at<0||at>=bars.length-1?0:at;},
    // The place a kind switch opens, of that kind's place ids: the place the user picked (carried over), else the place
    // that kind last showed, else the place on screen when that kind has it, else its featured place.
    kindPlace(ids,carried,last,current,featured){return [carried,last,current,featured].find(x=>x&&ids.includes(x))||ids[0];},
    // The step summary's counts: every image at the place's default score with no chip, so the summary holds still
    // while the slider and the chips move.
    // A list row: the kind's text and one badge from the kind's badges, then each enricher's (rowBadge).
    findRow(kind,used,d,c){const r=kind.row(d,c);return {text:r.text,badge:api.rowBadge([...(r.badges||[]),...used.flatMap(({e})=>e.badges?.(d,c)||[])])};},
    // A map tooltip: the kind's, then each enricher's suffix (e.g. the zone), joined by " · ".
    findTip(kind,used,d,c){return [kind.tooltip(d,c),...used.map(({e})=>e.tooltip?.(d,c)).filter(Boolean)].join(' · ');},
    // A map mark: the kind's shape and ring, the enrichers' modifiers added and the last enricher ring winning.
    findMark(kind,used,d,c){
      const m=kind.mark(d,c), modifiers=new Set(m.modifiers||[]);let ring=m.ring;
      for(const {e} of used){for(const x of e.modifiers?.(d)||[])modifiers.add(x);ring=e.ring?.(d)||ring;}
      return {shape:m.shape,ring,modifiers};
    },
    // The globe's projection (explorer-globe.js), unit sphere. three.js SphereGeometry wraps an equirectangular texture
    // from 180°W at u=0, so longitude λ sits at the sphere's angle λ+180° and 0° faces +x, as in the console's globe.
    globeVector(lat,lon){const a=lat*Math.PI/180,b=(lon+180)*Math.PI/180;return [-Math.cos(a)*Math.cos(b),Math.sin(a),Math.cos(a)*Math.sin(b)];},
    globeLatLon(x,y,z){const r=Math.hypot(x,y,z);return [90-Math.acos(y/r)*180/Math.PI,((Math.atan2(z,-x)*180/Math.PI+360)%360)-180];},
    investigation(state){return {schema_version:1,saved_at:new Date().toISOString(),bbox:state.bbox,start:state.start,end:state.end,sources:state.scenes,layers:state.layers,comparison:{before_id:state.before,after_id:state.after},analysis:state.analysis,notes:state.notes,providers:state.providers,limitations:state.limitations};}
  };
  if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.ExplorerCore=api;
})(typeof window==='undefined'?globalThis:window);
