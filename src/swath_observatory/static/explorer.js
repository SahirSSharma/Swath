(() => {
  'use strict';
  const $=id=>document.getElementById(id), C=window.ExplorerCore;
  const state={bbox:null,scenes:[],layers:{},analysis:null,providers:[],limitations:[],step:1,savedAt:null};
  const overlays=new Map(), footprints=new Map(); let rectangle, findingsLayer, drawing=false, corner, searchVersion=0;
  const staticMode=document.documentElement.dataset.delivery==='static';
  const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
  const map=L.map('map',{zoomControl:true,worldCopyJump:true,zoomAnimation:false,zoomSnap:.5,wheelPxPerZoomLevel:90}).setView([28,-16],3);
  map.attributionControl.setPrefix(false);   // Leaflet's BSD-2 notice stays in static/vendor/leaflet.js
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',maxZoom:19,className:'reference-tiles'}).addTo(map);

  // Keep the badge above the controls when their buttons wrap.
  const tools=document.querySelector('.map-tools');
  const badgeAboveTools=()=>{
    if(!tools.offsetHeight)return;const top=parseFloat(getComputedStyle(tools).bottom)+tools.offsetHeight, badge=$('map-badge');
    badge.style.bottom=`${top+19}px`;
  };
  const toolsSize=new ResizeObserver(badgeAboveTools);toolsSize.observe(tools);toolsSize.observe($('map-badge'));addEventListener('resize',badgeAboveTools);
  const bounds=b=>[[b[1],b[0]],[b[3],b[2]]];
  const sensorName=scene=>scene.sensor==='sar'?'Radar':'Optical';
  function status(text,error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
  function element(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}

  // Human-readable summaries; exact values stay in the bounds editor, scene details and export.
  const dayFormat=new Intl.DateTimeFormat('en',{month:'short',day:'numeric',year:'numeric',timeZone:'UTC'});
  const shortDay=new Intl.DateTimeFormat('en',{month:'short',day:'numeric',timeZone:'UTC'});
  const day=value=>dayFormat.format(new Date(value.length===10?value+'T00:00:00Z':value));
  const range=(start,end)=>start&&end?`${shortDay.format(new Date(start+'T00:00:00Z'))} – ${day(end)}`:'';
  function areaText(b){
    const lat=(b[1]+b[3])/2, lon=(b[0]+b[2])/2;
    const km=[(b[2]-b[0])*111.32*Math.cos(lat*Math.PI/180),(b[3]-b[1])*110.57].map(v=>v<10?v.toFixed(1):v.toFixed(0));
    return `${Math.abs(lat).toFixed(2)}°${lat>=0?'N':'S'}, ${Math.abs(lon).toFixed(2)}°${lon>=0?'E':'W'} · ${km[0]} × ${km[1]} km`;
  }


  // Finds: precomputed results of several kinds (ships, planes, slicks) for fixed places. Each kind is a pure module
  // (static/finds-*.js, interface in docs/FINDS.md) that describes its data; this core fetches, draws and renders.
  const Finds=(()=>{
    const kinds=(window.SwathFindKinds||[]).slice().sort((a,b)=>a.order-b.order), enrichers=window.SwathFindEnrichers||[];
    const loaded=new Map(), cache=new Map(), applied=new WeakMap(), active=new Set(), preloaded=new Set();
    // onStep: the Finds step is the one shown; a place that finishes loading after the user left it draws nothing.
    // last: the place each kind last showed, so a kind switch and the globe's Ships button return to it. picked: the
    // user picked the place on screen (a place button, a map dot, a globe dot), so a kind switch carries it over.
    // failed: the error line of the last failed load, cleared by the next load that succeeds.
    let kind=null, data=null, pass=0, timer=null, entered=false, fitted=false, autoPicked=false, loading=0, items=[], onStep=false, picked=false, failed=null;
    const last=new Map();
    const layer=L.layerGroup(), sitesLayer=L.layerGroup(), pct=v=>`${Math.round(v*100)}%`;
    // A kind may show its score in its own words (finds-slicks.js: 'Minimum score', '0.30'); the default is a percentage.
    const scoreText=v=>(kind?.scoreText||pct)(v);
    const fetchJSON=url=>fetch(url).then(r=>{if(!r.ok)throw Error(url);return r.json();});
    const threshold=()=>Number($('ship-score').value)/100;
    const many=(n,word)=>`${n} ${word}${n===1?'':'s'}`;
    const finds=n=>`${n} ${kind.noun[n===1?0:1]}`;
    const total=()=>data.passes.length, word=()=>data.pass_label||'image', Word=()=>word()[0].toUpperCase()+word().slice(1);
    const ctx=()=>({total:total(),word:word(),passIndex:pass});
    const overlaps=(b,s)=>b&&b[0]<s[2]&&b[2]>s[0]&&b[1]<s[3]&&b[3]>s[1];
    const centre=b=>[(b[1]+b[3])/2,(b[0]+b[2])/2];
    const places=k=>loaded.get(k.id)?.places||[];
    const enriched=()=>applied.get(data)||[];
    const filtersOf=()=>[...kind.filters(data),...enriched().flatMap(({e})=>e.filters?.(data)||[])];
    const ready=Promise.allSettled(kinds.map(k=>fetchJSON(k.index).then(json=>{
      const list=k.places(json);if(list?.length)loaded.set(k.id,{places:list.map(p=>({...p,kind:k.id})),featured:json.featured});
    }))).then(()=>{
      // With nothing loaded the tab says so where the visitor looks, once (no status line repeating it).
      const first=kinds.find(k=>loaded.has(k.id));if(first){useKind(first);renderKinds();refresh();}else{$('ships-locked').textContent='Couldn\'t load. Reload the page.';}
      return kinds.flatMap(k=>places(k).map(p=>({...p,label:k.label,hover:k.hover||k.label})));
    });
    function renderKinds(){
      const shown=kinds.filter(k=>loaded.has(k.id));
      $('find-kinds').hidden=shown.length<2;
      $('find-kinds').replaceChildren(...shown.map(k=>{
        const button=element('button',undefined), icon=document.createElementNS('http://www.w3.org/2000/svg','svg');
        icon.setAttribute('viewBox','0 0 24 24');icon.setAttribute('aria-hidden','true');icon.innerHTML=k.icon;
        button.type='button';button.dataset.kind=k.id;button.setAttribute('aria-pressed',String(k===kind));button.append(icon,k.label);
        // The place carries over when the user picked it; otherwise the kind returns to the place it last showed, then
        // the place on screen if it has it, then its featured place (C.kindPlace): Oban → Slicks shows Tenerife,
        // Slicks → Ships returns to Oban, and so does Panama when the globe's button showed it.
        button.onclick=()=>{
          if(k===kind)return;const id=data?.id, carried=picked?id:null;select(k.id);entered=true;
          const to=C.kindPlace(places(k).map(p=>p.id),carried,last.get(k.id),id,loaded.get(k.id).featured);
          choose(to,true,to===carried);status(k.status||'');
        };
        return button;
      }));
    }
    function useKind(k){
      kind=k;active.clear();
      document.querySelector('#step-3 h2').textContent=k.heading;
      document.querySelectorAll('#step-3 .model-bubble[data-kind]').forEach(b=>b.hidden=b.dataset.kind!==k.id);
      $('ship-score-label').textContent=k.scoreLabel||'Minimum confidence';
      $('find-bubble').hidden=!k.bubble;
      if(k.bubble){
        $('find-bubble-title').textContent=k.bubble.title;$('find-bubble-note').textContent=k.bubble.note||'';$('find-bubble-note').hidden=!k.bubble.note;
        $('find-bubble-steps').replaceChildren(...k.bubble.steps.map(([bold,text])=>{const li=element('li');li.append(element('b',bold),` ${text}`);return li;}));
      }
      $('ship-chart').setAttribute('aria-label',`${k.noun[1][0].toUpperCase()}${k.noun[1].slice(1)} detected per image`);
      document.querySelectorAll('#find-kinds button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.kind===k.id)));
      renderSites();
    }
    // Switches kind without choosing a place; the next enter() or choose() picks one.
    function select(id){const k=kinds.find(x=>x.id===id&&loaded.has(x.id));if(!k||k===kind)return;stop();layer.clearLayers();useKind(k);data=null;entered=false;blank();}
    // While the new kind's place loads, nothing of the old kind stays on the panel, in the map badge or in the step
    // summary.
    function blank(){
      for(const id of ['ship-intro','ship-night','ship-score-value'])$(id).textContent='';
      for(const id of ['find-filters','ship-chart','ship-list','model-card-body'])$(id).replaceChildren();
      $('find-filters').hidden=true;$('map-badge').hidden=true;$('ship-play').textContent='▶ Play';$('ship-score').disabled=true;release();refresh();
    }
    // The page never gets shorter while one place is shown: a shorter page would clamp the scroll, and the chart, ‹ ›,
    // the chips and the slider would drop under a finger. The date line keeps the tallest height it reached; the list
    // may shrink, and a spacer after Continue makes up the difference, so the card stays right under the list and the
    // blank sits at the end of the step. Measured while the step is visible; reset for each place, kind and panel width.
    // brace() runs before a redraw: the spacer first takes the list's whole tallest height, so no layout read during the
    // redraw (a focus, a Leaflet call) ever sees a shorter page, which would clamp the scroll for good.
    let tallest=0;
    function brace(){if(tallest)$('find-spacer').style.height=`${tallest}px`;}
    function hold(){
      const night=$('ship-night'), list=$('ship-list'), h=el=>el.getBoundingClientRect().height;if(!night.offsetParent)return;   // fractional px
      night.style.minHeight=`${h(night)}px`;tallest=Math.max(tallest,h(list));$('find-spacer').style.height=`${tallest-h(list)}px`;
    }
    function release(){$('ship-night').style.minHeight='';tallest=0;$('find-spacer').style.height='';}
    // Rebuilt buttons keep the keyboard focus: the one with the same key takes it back, or its group when it is disabled
    // (a chip released at 0).
    function rebuild(box,children,key){
      const had=document.activeElement, k=box.contains(had)?had.dataset[key]:undefined;box.replaceChildren(...children);
      if(k===undefined)return;const b=[...box.querySelectorAll('button')].find(x=>x.dataset[key]===k);(b&&!b.disabled?b:box).focus({preventScroll:true});
    }
    let heldWidth=innerWidth;
    addEventListener('resize',()=>{if(innerWidth===heldWidth)return;heldWidth=innerWidth;release();if(data)hold();});
    function renderSites(){
      // A kind with one place (Slicks: Tenerife) shows no picker; the step summary and the intro name the place.
      const list=places(kind);$('ship-sites').hidden=list.length<2;
      $('ship-sites').replaceChildren(...list.map(site=>{
        const button=element('button',undefined,'site');button.dataset.site=site.id;button.setAttribute('aria-pressed','false');
        button.append(element('b',site.name),element('small',`${site.country} · ${many(site.passes,site.pass_label||'image').replace(' ','\u00a0')}`));
        button.onclick=()=>choose(site.id,true,true);return button;
      }));
      sitesLayer.clearLayers();
      list.forEach(site=>L.circleMarker(centre(site.bounds),{radius:7,color:'#d9bc81',weight:2,fillColor:'#d9bc81',fillOpacity:.35,className:'site-dot'})
        .bindTooltip(document.createTextNode(site.name),{direction:'auto',className:'find-tip'}).on('click',()=>{choose(site.id,true,true);reveal($('step-3'));}).addTo(sitesLayer));
    }
    // A find is visible when it clears the score slider and every active filter.
    function visible(n,ids=active){return C.findsVisible(data.passes[n].detections,threshold(),C.activeFilters(filtersOf(),ids));}
    function counts(){return data.passes.map((_,n)=>visible(n).length);}
    // The step summary repeats nothing under it: the pressed place button names the place and its image count, the
    // chart its counts and busiest image, the date line a single image's count. Only a kind with no picker (Slicks: one
    // place) names its place here.
    function summary(){return data&&places(kind).length<2?data.site:'';}
    // A bar is one image, or one day of images on deep stacks (finds-timeline.js); a day bar shows the image on screen
    // when it holds it, otherwise its busiest image (the one Play shows, C.lead).
    function chartWidth(){const s=getComputedStyle($('step-3'));return $('ship-chart').clientWidth||$('controls').clientWidth-parseFloat(s.paddingLeft)-parseFloat(s.paddingRight)-parseFloat(s.borderLeftWidth);}
    function chart(){
      const c=counts(), max=Math.max(1,...c), times=data.passes.map(p=>p.datetime);
      items=window.SwathFindsTimeline?window.SwathFindsTimeline.layout(times,chartWidth()).items:times.map((_,n)=>({type:'bar',passes:[n]}));
      const gaps=items.some(i=>i.type==='gap');
      $('ship-chart').style.setProperty('--n',String(items.length));
      $('ship-chart').style.gridTemplateColumns=gaps?items.map(i=>i.type==='gap'?'24px':'1fr').join(' '):'';
      rebuild($('ship-chart'),items.map(item=>{
        if(item.type==='gap')return element('span',item.label,'gap');
        const on=item.passes.includes(pass), n=C.barPass(item.passes,pass,c), count=c[n], when=shortDay.format(new Date(data.passes[item.passes[0]].datetime));
        const bar=element('button',undefined,`bar${on?' on':''}`);
        bar.style.setProperty('--h',`${Math.max(4,count/max*100)}%`);bar.append(element('span',String(count),'count'));
        bar.setAttribute('aria-label',`${when}: ${finds(count)}`);bar.setAttribute('aria-pressed',String(on));bar.title=`${when}: ${count}`;
        bar.dataset.bar=String(item.passes[0]);bar.onclick=()=>{stop();autoPicked=false;show(n);};return bar;
      }),'bar');
    }
    function preload(n){
      for(let k=Math.max(0,n-2);k<=Math.min(total()-1,n+2);k++){const u=C.safeURL(data.passes[k].preview);if(u&&!preloaded.has(u)){preloaded.add(u);new Image().src=u;}}
    }
    function show(n,fly=false){
      if(!data)return; brace(); pass=n; const passData=data.passes[n], list=visible(n), time=`${passData.datetime.slice(11,16)} UTC`;
      const notes=enriched().map(({e})=>e.note?.(data,n)).filter(Boolean).map(x=>` · ${x}`).join(''), c=counted(list.length);
      // The score threshold is on the slider right below, so the date line gives the count alone.
      $('ship-night').textContent=`${day(passData.datetime)} · ${time} · ${c.text}${notes}`;
      $('map-badge-text').textContent=`${total()>1?`${Word()} ${n+1} of ${total()} · `:''}${shortDay.format(new Date(passData.datetime))} · ${c.short}`;
      $('map-badge').hidden=!onStep||!$('ship-layer').checked;$('map-badge-play').hidden=total()<2;
      preload(n); renderFilters(); chart(); draw(list,passData,fly); renderList(list); refresh(); hold();
      window.dispatchEvent(new CustomEvent('finds-change',{detail:{kind:kind.id,place:data.id,pass:n}}));
    }
    // With a chip pressed, a count names it and gives the image's count at the slider without it ("No AIS match: 1 of 26
    // vessels"; on the map badge "No AIS match: 1 of 26"), so a filtered count is never read as all the image holds.
    function counted(n){
      const names=C.activeFilters(filtersOf(),active).map(f=>f.label).join(' + '), all=names?visible(pass,new Set()).length:0;
      return names&&all?{text:`${names}: ${n} of ${finds(all)}`,short:`${names}: ${n} of ${all}`}:{text:finds(n),short:finds(n)};
    }
    // Every filter of the place is a chip with its count as if pressed; one at 0 is disabled, not removed (C.chips), and
    // each count keeps the width of its largest (C.chipDigits), so stepping images or moving the slider never rewraps
    // the row and moves the chart and the ‹ › buttons below.
    const digits=new WeakMap();
    function renderFilters(){
      const chips=C.chips(filtersOf(),active,data.passes[pass].detections,threshold());
      if(!digits.has(data))digits.set(data,C.chipDigits(data,filtersOf()));
      $('find-filters').hidden=!chips.length;
      rebuild($('find-filters'),chips.map(({f,on,n,disabled})=>{
        const button=element('button',`${f.label} `), count=element('span',String(n),'n');count.style.minWidth=`${digits.get(data).get(f.id)}ch`;button.append(count);
        button.type='button';button.dataset.filter=f.id;button.disabled=disabled;button.setAttribute('aria-pressed',String(on));button.onclick=()=>{if(on)active.delete(f.id);else active.add(f.id);show(pass);};return button;
      }),'filter');
    }
    // Marks use a closed vocabulary: shape ring|area, modifiers steady (dashed) and attention (amber).
    const markOf=(d,c)=>C.findMark(kind,enriched(),d,c);
    // Tooltips sit beside the mark on the side with more room and wrap within half the map, so they never run off it;
    // text nodes, never HTML.
    const tipWidth=()=>map.getContainer().style.setProperty('--tip-max',`${Math.max(120,Math.min(440,Math.floor(map.getSize().x/2)-32))}px`);
    map.on('resize',tipWidth);
    // 'auto' picks only the side and centres the tooltip on the mark, so near the map's top or bottom edge it is moved
    // inside; its arrow moves back by as much (within the tooltip) to stay on the mark.
    map.on('tooltipopen',({tooltip})=>{
      const el=tooltip.getElement();if(!el?.classList.contains('find-tip'))return;el.style.marginTop='';
      const r=el.getBoundingClientRect(), m=map.getContainer().getBoundingClientRect(), dy=Math.max(0,m.top+4-r.top)||Math.min(0,m.bottom-4-r.bottom);
      el.style.marginTop=dy?`${dy}px`:'';el.style.setProperty('--tip-dy',`${Math.max(-r.height/2+8,Math.min(r.height/2-8,-dy))}px`);
    });
    function draw(list,passData,fly){
      layer.clearLayers(); if(!onStep||!$('ship-layer').checked){map.removeLayer(layer);map.removeLayer(sitesLayer);return;}
      const url=C.safeURL(passData.preview); if(!url)return;
      L.imageOverlay(url,bounds(data.preview_bounds),{opacity:.92,interactive:false,className:'ship-radar'}).addTo(layer);
      const c=ctx(), tip=d=>[document.createTextNode(C.findTip(kind,enriched(),d,c)),{direction:'auto',className:'find-tip'}];tipWidth();
      list.forEach(d=>{
        const m=markOf(d,c), steady=m.modifiers.has('steady'), color=m.modifiers.has('attention')?'#d9bc81':'#91cbd8', ring=m.ring.map(([lon,lat])=>[lat,lon]);
        if(m.shape==='area'){L.polygon(ring,{color,weight:1.5,fillOpacity:.08,dashArray:steady?'3 3':null}).bindTooltip(...tip(d)).on('click',()=>focus(d)).addTo(layer);return;}
        L.polygon(ring,{color,weight:1.5,fill:false,dashArray:steady?'3 3':null}).addTo(layer);
        L.circleMarker([d.lat,d.lon],{radius:9,color,weight:1.5,fillOpacity:0,className:`ship-ping${steady?' steady':''}`})
          .bindTooltip(...tip(d)).on('click',()=>focus(d)).addTo(layer);
      });
      layer.addTo(map); sitesLayer.addTo(map); if(fly)map.fitBounds(bounds(data.preview_bounds),{padding:[30,40],animate:false});
    }
    // Locate turns the map layer back on when it was off, so it never zooms to an empty map.
    function focus(d){if(!$('ship-layer').checked){$('ship-layer').checked=true;show(pass);}openMap();map.setView([d.lat,d.lon],16,{animate:!reducedMotion.matches});if(innerWidth<=720)document.querySelector('.visual').scrollIntoView({behavior:reducedMotion.matches?'auto':'smooth'});}
    function renderList(list){
      const c=ctx();
      const shown=Math.min(list.length,6), rows=list.slice(0,shown).map((d,i)=>{
        const row=element('div',undefined,'ship-row'), go=element('button','Locate'), r=C.findRow(kind,enriched(),d,c);go.dataset.row=String(i);go.onclick=()=>focus(d);
        // No rank on screen (the map rings carry no numbers), but rows can read alike ("99% · ~200 m" twice), so each
        // Locate's name carries its place in the list as well as its row and badge.
        go.setAttribute('aria-label',`Locate find ${i+1} of ${shown}: ${r.text}${r.badge?`, ${r.badge.text}`:''}`);row.append(element('span',r.text),go);
        // One badge per row: attention before plain, the kind's before the enrichers' (C.rowBadge).
        if(r.badge){const line=element('div',undefined,'badges');line.append(element('span',r.badge.text,`badge${r.badge.tone==='attention'?' attention':''}`));row.append(line);}
        return row;
      });
      // With a filter chip on, an empty list names the chip, not the score: "New: 0 of 9 vessels."
      const named=counted(0), empty=named.text!==finds(0)?`${named.text}.`:`No ${kind.noun[1]} at this ${kind.scoreNoun||'confidence'}.`;
      rebuild($('ship-list'),rows.length?rows:[element('p',empty,'empty')],'row');
      // Only when a dashed mark is on the map: kinds that never use 'steady' (slicks) never show it, nor does a hidden layer.
      const drawn=$('ship-layer').checked, dashed=drawn&&list.some(d=>markOf(d,c).modifiers.has('steady'))?' Dashed: seen 3+ times.':'';
      if(list.length>6)$('ship-list').append(element('p',`${list.length-6} more${drawn?' on the map':''}.${dashed}`,'hint'));
      else if(list.length&&dashed)$('ship-list').append(element('p',dashed.trim(),'hint'));
    }
    // A card block may carry links: [{text, href}] in reading order; each text is wrapped where it next appears.
    function paragraph(b,cls){
      const p=element('p',undefined,cls);let rest=b.text;
      for(const l of b.links||[]){const i=rest.indexOf(l.text), url=C.safeURL(l.href);if(i<0||!url)continue;const a=element('a',l.text);a.href=url;a.target='_blank';a.rel='noopener';p.append(rest.slice(0,i),a);rest=rest.slice(i+l.text.length);}
      p.append(rest);return p;
    }
    function renderCard(){
      const tones={hint:'hint',caveat:'caveat'}, blocks=[...kind.card(data),...enriched().flatMap(({e,side})=>e.card?.(data,side)||[])];
      $('model-card-body').replaceChildren(...blocks.map(b=>{
        if(!b.table)return paragraph(b,tones[b.tone]);
        const table=element('table'), head=element('tr');head.append(...b.table.head.map(text=>element('th',text)));table.append(head);
        for(const values of b.table.rows){const tr=element('tr');tr.append(...values.map(text=>element('td',text)));table.append(tr);}
        return table;
      }));
    }
    // Sidecars (data/finds/<kind>/<enricher>/<place>.json) join by pass and detection index; a missing or stale one is
    // skipped. They are fetched with the place file and applied in load order (AIS, shape, timeline: C.rowBadge relies
    // on it); `complete` is false when one could not be fetched, so the place is not cached without it.
    async function load(k,site){
      const wanted=enrichers.filter(e=>e.kind===k.id).map(e=>({e,path:e.sidecar(site)})).filter(x=>x.path);
      const [ds,...sides]=await Promise.all([k.load?k.load(site,fetchJSON):fetchJSON(site.data),...wanted.map(x=>fetchJSON(x.path).catch(()=>null))]);
      const used=[];
      wanted.forEach(({e},n)=>{try{if(sides[n]&&e.apply(ds,sides[n]))used.push({e,side:sides[n]});}catch{}});
      applied.set(ds,used);return {ds,complete:sides.every(Boolean)};
    }
    const press=id=>document.querySelectorAll('#ship-sites .site').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.site===id)));
    // user: the place was picked by the user (a place button, a map dot or a globe dot), not filled in by the core.
    // The place, `last` and `picked` change only once it has loaded: a failed load leaves the place on screen pressed.
    async function choose(id,fly=false,user=false){
      const k=kind, site=places(k).find(s=>s.id===id); if(!site)return; const ticket=++loading, key=`${k.id}:${id}`;
      stop();press(id);
      try{
        let ds=cache.get(key);
        if(!ds){const got=await load(k,site);ds=got.ds;if(got.complete)cache.set(key,ds);}
        if(ticket!==loading)return;
        data=ds;picked=user;last.set(k.id,id);release();$('ship-score').disabled=false;
        if(failed&&$('status').textContent===failed)status(k.status||'');failed=null;
        const range=C.scoreRange(data);for(const key of ['max','min','value'])$('ship-score')[key]=String(range[key]);$('ship-score-value').textContent=scoreText(threshold());
        C.pruneActive(active,filtersOf());
        const c=counts();pass=c.indexOf(Math.max(...c));autoPicked=true;
        $('ship-timeline').hidden=total()<2;
        // Off the Finds step the panel still fills, but nothing is drawn; enter() draws it and flies there.
        $('ship-layer').checked=true;renderCard();if(onStep)openMap();show(pass,fly||!fitted);if(onStep)fitted=true;else if(fly)fitted=false;
        $('ship-intro').textContent=k.intro(data,ctx());$('ship-play').textContent='▶ Play';
      }catch{if(ticket===loading){press(data?.id);failed=`${site.name} could not be loaded. ${places(k).length>1?'Try another place.':'Reload the page to try again.'}`;status(failed,true);}}
    }
    // Play steps through the bars: one image each, or one day each on deep stacks. ‹ › always walk single images.
    function play(){
      if(timer){stop();return;} if(!data)return;
      $('ship-play').textContent='❚❚ Pause';$('map-badge-play').textContent='❚❚';
      if(innerWidth<=720&&document.activeElement===$('ship-play'))document.querySelector('.visual').scrollIntoView({behavior:reducedMotion.matches?'auto':'smooth'});
      const bars=items.filter(i=>i.type==='bar');
      let b=C.playStart(bars,pass,autoPicked);autoPicked=false;show(C.lead(bars[b].passes,counts()));
      timer=setInterval(()=>{b++;if(b>=bars.length){stop();return;}show(C.lead(bars[b].passes,counts()));},reducedMotion.matches?1600:1000);
    }
    function stop(){clearInterval(timer);timer=null;$('map-badge-play').textContent='▶';if(data)$('ship-play').textContent='▶ Play';}
    $('map-badge-play').onclick=play;
    $('ship-play').onclick=play;
    // ‹ › do nothing while a kind's first place loads (data is null between the kind switch and the load).
    $('ship-prev').onclick=()=>{if(!data)return;stop();autoPicked=false;show(Math.max(0,pass-1));};
    $('ship-next').onclick=()=>{if(!data)return;stop();autoPicked=false;show(Math.min(total()-1,pass+1));};
    $('ship-score').oninput=()=>{$('ship-score-value').textContent=scoreText(threshold());if(data)show(pass);};
    $('ship-layer').onchange=()=>{if(data)show(pass);};
    $('model-bubble-more').onclick=()=>{$('model-card').open=true;$('model-card').scrollIntoView({behavior:'smooth',block:'nearest'});};
    map.on('zoomend',()=>document.querySelector('.leaflet-container').classList.toggle('zoomed-in',map.getZoom()>=11));
    return {
      ready,
      select,
      available:()=>Boolean(kind),
      seen:()=>entered,
      summary:()=>data&&unlocked(3)?summary():'',
      statusLine:()=>kind?.status||'',
      enter(){
        if(!kind)return; onStep=true; openMap();
        const here=places(kind).find(s=>overlaps(state.bbox,s.bounds));
        if(!entered||(here&&here.id!==data?.id)){entered=true;choose(here?.id||data?.id||last.get(kind.id)||loaded.get(kind.id).featured,true);}
        else if(data){$('ship-layer').checked=true;show(pass,!fitted);fitted=true;}
      },
      open(kindId,id){
        if(!kind)return;
        const k=kinds.find(x=>x.id===kindId&&places(x).some(p=>p.id===id))||kinds.find(x=>places(x).some(p=>p.id===id)); if(!k)return;
        select(k.id);entered=true;onStep=true;openMap();choose(id,true,true);
      },
      // Leaving the Finds tab takes its layer off the map so other steps show their own imagery; a place still loading
      // then draws nothing (onStep).
      hide(){onStep=false;stop();map.removeLayer(layer);map.removeLayer(sitesLayer);$('map-badge').hidden=true;},
      clear(){onStep=false;stop();layer.clearLayers();map.removeLayer(layer);map.removeLayer(sitesLayer);$('map-badge').hidden=true;entered=false;fitted=false;},
    };
  })();

  // Step flow: Place → Imagery → Finds → Compare → Notes. Imagery unlocks after a search, Finds once its results load; later steps need sources.
  const unlocked=n=>n===1||(n===2?state.searched:n===3?Finds.available():state.scenes.length>0);
  function refresh(){
    for(const n of [1,2,3,4,5]){
      // Tabs: only the chosen step is shown. A locked step still opens, to say what unlocks it.
      const section=$(`step-${n}`), open=unlocked(n), done=open&&[state.bbox,state.scenes.length,Finds.seen(),state.analysis,state.savedAt][n-1];
      section.classList.toggle('locked',!open);section.classList.toggle('current',n===state.step);section.hidden=n!==state.step;
      const button=document.querySelector(`.steps button[data-step="${n}"]`);
      button.classList.toggle('locked',!open);button.classList.toggle('done',Boolean(done)&&n!==state.step);button.setAttribute('aria-selected',String(n===state.step));
      if(n===state.step)button.setAttribute('aria-current','step');else button.removeAttribute('aria-current');
    }
    const sar=state.scenes.filter(s=>s.sensor==='sar').length, optical=state.scenes.length-sar, shown=Object.values(state.layers).filter(l=>l.visible).length;
    $('summary-1').textContent=state.bbox?`${areaText(state.bbox)} · ${range($('start').value,$('end').value)}`:'';
    if(state.bbox)$('summary-1').title=`${state.bbox.map(n=>n.toFixed(4)).join(', ')} · W, S, E, N`;else $('summary-1').removeAttribute('title');
    $('summary-2').textContent=state.scenes.length?`${sar} radar · ${optical} optical · ${shown} shown`:'';
    $('summary-3').textContent=Finds.summary();
    // The count is the result's own heading under the button; the summary keeps the interval.
    $('summary-4').textContent=state.analysis?`${day(state.analysis.interval.start)} → ${day(state.analysis.interval.end)}`:'';
    $('summary-5').textContent=state.savedAt?`Saved ${new Date(state.savedAt).toLocaleString([], {dateStyle:'medium',timeStyle:'short'})}`:'';
    $('search').disabled=!state.bbox||staticMode;
    $('search-reason').textContent=!state.bbox?'Pick a place first.':staticMode?'Search runs on the live explorer.':'';
    for(const id of ['export-inline','save'])$(id).disabled=!state.scenes.length;
    document.querySelector('#step-2 .next').textContent=unlocked(3)?'Finds →':'Compare →';
    // A Continue button shows only while a later step is open (Compare stays locked until imagery is loaded).
    document.querySelectorAll('.step [data-goto="next"]').forEach(b=>{const n=Number(b.closest('.step').dataset.step);b.hidden=![1,2,3,4,5].some(k=>k>n&&unlocked(k));});
  }
  const candidates=n=>n===1?'1 candidate area':`${n} candidate areas`;
  function reveal(el){
    // Sticky chrome (header on wide screens, step bar everywhere) covers the top of the column.
    const steps=document.querySelector('.steps'), cover=parseFloat(getComputedStyle(steps).top)+steps.offsetHeight, top=el.getBoundingClientRect().top;
    if(top<cover||top>innerHeight-140)scrollTo({top:scrollY+top-cover-8,behavior:reducedMotion.matches?'auto':'smooth'});
  }
  function goStep(n,scroll=true){state.step=n;if(n===3&&unlocked(3))Finds.enter();else Finds.hide();refresh();if(scroll)reveal($(`step-${n}`));}
  const nextStep=()=>[1,2,3,4,5].find(n=>n>state.step&&unlocked(n));
  document.querySelectorAll('.steps button').forEach(button=>button.onclick=()=>goStep(Number(button.dataset.step)));
  document.querySelectorAll('[data-goto]').forEach(button=>button.onclick=()=>{const n=button.dataset.goto==='next'?nextStep():Number(button.dataset.goto);if(n)goStep(n);});
  function busy(button,text,on){button.classList.toggle('busy',on);button.setAttribute('aria-busy',String(on));if(on)button.dataset.busy=text;}

  function openMap(){ $('globe-view').hidden=true;$('map-view').hidden=false;document.querySelector('.visual').classList.add('map-open');$('view-toggle').textContent='Globe';map.invalidateSize(); }
  function setArea(bbox,fit=true){
    C.validateArea(bbox);clearResults();$('notes').value='';state.bbox=bbox;
    if(rectangle)map.removeLayer(rectangle);
    rectangle=L.rectangle(bounds(bbox),{color:'#91cbd8',weight:1,fillOpacity:.04,interactive:false}).addTo(map);
    ['west','south','east','north'].forEach((id,i)=>$(id).value=bbox[i].toFixed(5));
    $('latitude').value=((bbox[1]+bbox[3])/2).toFixed(5);$('longitude').value=((bbox[0]+bbox[2])/2).toFixed(5);
    $('fit-area').disabled=false;
    if(fit)map.fitBounds(bounds(bbox),{padding:[35,50],animate:false});
    refresh();
  }
  function go(lat,lon){try{openMap();setArea(C.areaAt(lat,lon));status('');}catch(e){status(e.message,true);}}
  $('view-toggle').onclick=()=>{if($('map-view').hidden)openMap();else{$('map-view').hidden=true;$('globe-view').hidden=false;document.querySelector('.visual').classList.remove('map-open');$('view-toggle').textContent='Map';}};
  window.addEventListener('globe-pick',event=>go(event.detail.lat,event.detail.lon));
  function openFind(kind,id){if(!Finds.available())return;Finds.open(kind,id);state.step=3;refresh();reveal($('step-3'));status(Finds.statusLine());}
  window.addEventListener('globe-site',event=>openFind(event.detail.kind,event.detail.id));
  window.SwathFinds={ready:Finds.ready,open:openFind};
  $('location-form').onsubmit=e=>{e.preventDefault();go(Number($('latitude').value),Number($('longitude').value));};
  $('bounds-form').onsubmit=e=>{e.preventDefault();try{const bbox=['west','south','east','north'].map(id=>Number($(id).value));C.validateArea(bbox);openMap();setArea(bbox);status('');}catch(error){status(error.message,true);}};
  function endDrawing(){drawing=false;corner=null;$('draw-area').textContent='Draw area';$('draw-area').setAttribute('aria-pressed','false');map.getContainer().style.cursor='';}
  $('draw-area').onclick=()=>{if(drawing){endDrawing();return;}drawing=true;corner=null;$('draw-area').setAttribute('aria-pressed','true');$('draw-area').textContent='Cancel';map.getContainer().style.cursor='crosshair';status('Click two opposite corners.');};
  document.addEventListener('keydown',e=>{if(e.key==='Escape')endDrawing();});
  map.on('click',e=>{if(!drawing)return;if(!corner){corner=e.latlng;status('Now the opposite corner.');return;}try{const p=e.latlng;setArea([Math.min(corner.lng,p.lng),Math.min(corner.lat,p.lat),Math.max(corner.lng,p.lng),Math.max(corner.lat,p.lat)],false);status('');}catch(error){status(error.message,true);}endDrawing();});
  $('fit-area').onclick=()=>state.bbox&&map.fitBounds(bounds(state.bbox),{padding:[35,50],animate:false});
  $('clear-area').onclick=()=>{endDrawing();if(rectangle)map.removeLayer(rectangle);rectangle=null;state.bbox=null;$('notes').value='';$('fit-area').disabled=true;clearResults();status('');};
  async function request(path,options){const response=await fetch(path,options);let data;try{data=await response.json();}catch{throw Error('Live search unavailable. Try the Tenerife example.');}if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Request failed.');return data;}
  function clearResults(){
    searchVersion++;Finds.clear();overlays.forEach(layer=>map.removeLayer(layer));footprints.forEach(layer=>map.removeLayer(layer));overlays.clear();footprints.clear();if(findingsLayer)map.removeLayer(findingsLayer);
    state.scenes=[];state.layers={};state.analysis=null;state.providers=[];state.limitations=[];state.step=1;state.savedAt=null;state.searched=false;
    $('scenes').replaceChildren();$('providers').replaceChildren();$('analysis').replaceChildren();
    $('before').replaceChildren(new Option('Choose image',''));$('after').replaceChildren(new Option('Choose image',''));$('analyze').disabled=true;
    $('save-status').textContent='';
    refresh();
  }
  function setLayer(scene,visible,opacity=.75){
    visible=Boolean(visible&&C.safeURL(scene.preview_url));
    state.layers[scene.id]={visible,opacity};
    if(!visible){if(overlays.has(scene.id))map.removeLayer(overlays.get(scene.id));refresh();return;}
    let layer=overlays.get(scene.id);
    if(!layer){const url=C.safeURL(scene.preview_url);if(!url)return;layer=L.imageOverlay(url,bounds(scene.preview_bbox||scene.bbox),{opacity,interactive:false});layer.on('error',()=>{status(`No preview for ${day(scene.datetime)}.`,true);});overlays.set(scene.id,layer);}
    layer.setOpacity(opacity);layer.addTo(map);
    refresh();
  }
  function renderScenes(){
    $('scenes').replaceChildren();
    if(!state.scenes.length)$('scenes').append(element('p','No images found.','empty'));
    // Where live rows and the bundled Tenerife examples mix (the same acquisitions can appear twice), the examples say so.
    const mixed=new Set(state.scenes.map(s=>s.origin==='bundled')).size>1, tag=s=>mixed&&s.origin==='bundled'?' · example':'';
    for(const scene of state.scenes){
      const row=element('article',undefined,'scene'), label=element('label',undefined,'scene-title'), check=document.createElement('input');check.type='checkbox';check.disabled=!C.safeURL(scene.preview_url);check.checked=Boolean(state.layers[scene.id]?.visible);
      const when=element('span',undefined,'when');
      when.append(element('b',`${day(scene.datetime)} · ${scene.datetime.slice(11,16)} UTC`),element('small',`${scene.collection}${tag(scene)}${scene.cloud_cover!=null?` · ${Number(scene.cloud_cover).toFixed(0)}% tile cloud`:''}`));
      label.append(check,element('span',sensorName(scene),`chip ${scene.sensor}`),when);row.append(label);
      if(scene.preview_url){
        const opacityLabel=element('label',undefined,'opacity-label'), range=document.createElement('input');range.type='range';range.min='0';range.max='100';range.value=String((state.layers[scene.id]?.opacity??.75)*100);range.setAttribute('aria-label',`Opacity, ${shortDay.format(new Date(scene.datetime))} ${scene.datetime.slice(11,16)}`);
        const output=element('span',`${range.value}%`);opacityLabel.append('Opacity',range,output);opacityLabel.hidden=!check.checked;row.append(opacityLabel);
        check.onchange=()=>{opacityLabel.hidden=!check.checked;setLayer(scene,check.checked,Number(range.value)/100);};
        range.oninput=()=>{output.textContent=`${range.value}%`;setLayer(scene,check.checked,Number(range.value)/100);};
      }else row.append(element('p','No map preview.','limitations'));
      // Details: the source's credit (the ICEYE CC BY 4.0 notice or the Copernicus Sentinel one), its licence linked.
      const detail=element('details');detail.append(element('summary','Details'),credit(scene.attribution||scene.license||''));
      const source=C.safeURL(scene.source_url);if(source){const link=element('a','Source ↗','source-link');link.href=source;link.target='_blank';link.rel='noopener noreferrer';detail.append(link);}
      if(scene.limitations?.length)detail.append(element('p',scene.limitations.join(' '),'limitations'));
      row.append(detail);
      $('scenes').append(row);
      const outline=L.rectangle(bounds(scene.bbox),{color:scene.sensor==='sar'?'#91cbd8':'#d9bc81',weight:1,fill:false,opacity:.25,interactive:false}).addTo(map);footprints.set(scene.id,outline);
      for(const id of ['before','after'])$(id).append(new Option(`${shortDay.format(new Date(scene.datetime))}, ${scene.datetime.slice(11,16)} · ${sensorName(scene)}${tag(scene)}`,scene.id));
    }
  }
  // CC BY asks for a link to the licence wherever it is credited.
  function credit(text){
    const p=element('p'), at=text.indexOf('CC BY 4.0');if(at<0){p.textContent=text;return p;}
    const a=element('a','CC BY 4.0');a.href='https://creativecommons.org/licenses/by/4.0/';a.target='_blank';a.rel='noopener noreferrer';
    p.append(text.slice(0,at),a,text.slice(at+9));return p;
  }
  function receive(data){
    clearResults();state.scenes=[...(data.sar||[]),...(data.optical||[])];state.providers=data.providers||[];state.limitations=data.limitations||[];
    state.start=data.start;state.end=data.end;state.searched=true;state.step=2;renderScenes();
    // A provider speaks only when something is missing (amber) or the rows are not live; the counts are the rows.
    for(const provider of state.providers.filter(p=>p.status!=='ok'))$('providers').append(element('div',`${provider.name}: ${provider.message}`,`provider ${['error','unavailable','partial'].includes(provider.status)?'error':''}`));
    for(const limitation of state.limitations)$('providers').append(element('div',limitation,'provider'));
    status('');
    if(state.scenes.length){const pair=C.defaultPair(state.scenes);$('before').value=pair?.[0].id||'';$('after').value=pair?.[1].id||'';const preview=state.scenes.find(scene=>C.safeURL(scene.preview_url));if(preview)setLayer(preview,true,.75);renderChecked();}
    updateCompare();refresh();
  }
  function renderChecked(){document.querySelectorAll('.scene').forEach((row,i)=>{const layer=state.layers[state.scenes[i].id];row.querySelector('.scene-title input').checked=Boolean(layer?.visible);const range=row.querySelector('input[type=range]');if(range){range.value=String((layer?.opacity??.75)*100);row.querySelector('.opacity-label span').textContent=`${range.value}%`;row.querySelector('.opacity-label').hidden=!layer?.visible;}});}
  $('search-form').onsubmit=async e=>{
    e.preventDefault();const button=$('search');
    try{C.validateArea(state.bbox);C.validateDates($('start').value,$('end').value);if(staticMode)throw Error('Search runs on the live explorer.');clearResults();const version=searchVersion;busy(button,'Searching…',true);status('');const params=new URLSearchParams({bbox:state.bbox.join(','),start:$('start').value,end:$('end').value});const data=await request(`api/explorer/search?${params}`);if(version!==searchVersion)return;receive(data);reveal($('step-2'));}
    catch(error){status(error.message,true);}finally{busy(button,'',false);refresh();}
  };
  for(const id of ['start','end'])$(id).onchange=()=>{const had=state.scenes.length;clearResults();if(had)status('Dates changed. Search again.');};
  async function loadDemo(){
    const buttons=[$('demo')];
    try{clearResults();const version=searchVersion;buttons.forEach(b=>busy(b,'Loading…',true));status('');let data;if(staticMode){const manifest=await request('data/evidence-site.json');data=C.demo(manifest);}else data=await request('api/explorer/demo');if(version!==searchVersion)return;openMap();setArea(data.bbox);$('start').value=data.start;$('end').value=data.end;receive(data);status('');reveal($('step-2'));}
    catch(e){status(e.message,true);}finally{buttons.forEach(b=>busy(b,'',false));}
  }
  // The globe's main button goes straight to the ship results; the Tenerife imagery example stays in step 1. Before the
  // finds load, or when they fail, it opens the Finds tab, which says "Loading…" or "Couldn't load", never other imagery.
  async function showShips(){if(!Finds.available()){openMap();goStep(3);await Finds.ready;if(!Finds.available()||state.step!==3)return;}Finds.select('ships');openMap();goStep(3);status('');}
  $('demo').onclick=loadDemo;$('demo-globe').onclick=showShips;
  function selected(){return ['before','after'].map(id=>state.scenes.find(scene=>scene.id===$(id).value));}
  function updateCompare(){const [before,after]=selected();const error=C.comparison(before,after,state.scenes);$('analyze').disabled=Boolean(error)||staticMode;if(error)$('analysis').replaceChildren(element('p',error,'reason'));else if(staticMode)$('analysis').replaceChildren(element('p','Compare runs on the live explorer.','caveat'));else if(!state.analysis)$('analysis').replaceChildren();}
  for(const id of ['before','after'])$(id).onchange=()=>{state.analysis=null;if(findingsLayer)map.removeLayer(findingsLayer);if(state.step>4)state.step=4;updateCompare();refresh();};
  function renderAnalysis(result){
    if(findingsLayer)map.removeLayer(findingsLayer);
    const findings=result.findings||[];
    $('analysis').replaceChildren(
      element('p',findings.length?`${candidates(findings.length)} to review`:'No candidate areas','result-head'));
    findingsLayer=L.layerGroup().addTo(map);
    findings.forEach((finding,i)=>{
      const row=element('div',undefined,'finding'), actions=element('div',undefined,'finding-actions');row.append(element('b',`Candidate ${i+1}`),element('p',finding.summary));
      if(finding.bbox){const polygon=L.rectangle(bounds(finding.bbox),{color:'#d9bc81',weight:2,fillOpacity:.07}).addTo(findingsLayer);const focus=element('button','Locate');focus.setAttribute('aria-label',`Locate candidate ${i+1}`);focus.onclick=()=>{openMap();map.fitBounds(polygon.getBounds(),{padding:[40,130],animate:false});};actions.append(focus);}
      const review=element('select');review.setAttribute('aria-label',`Review candidate ${i+1}`);for(const value of ['unreviewed','needs corroboration','dismissed','visually supported'])review.append(new Option(value,value));review.value=finding.review_status||'unreviewed';review.onchange=()=>finding.review_status=review.value;actions.append(review);
      row.append(actions);$('analysis').append(row);
    });
    // Every caveat (the service's limitations) is kept, grouped behind one disclosure so the result reads first.
    const limits=element('details',undefined,'limits');limits.append(element('summary','How reliable is this?'),...(result.limitations||[]).map(text=>element('p',text,'caveat')));
    $('analysis').append(limits);
  }
  $('analyze').onclick=async()=>{const [before,after]=selected();const error=C.comparison(before,after,state.scenes);if(error)return;const version=searchVersion;busy($('analyze'),'Comparing…',true);$('analysis').replaceChildren();try{const result=await request('api/explorer/analyze',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({before_id:before.id,after_id:after.id})});if(version!==searchVersion||$('before').value!==before.id||$('after').value!==after.id)return;state.analysis=result;renderAnalysis(result);refresh();status('');}catch(e){$('analysis').replaceChildren(element('p',e.message,'error'));}finally{busy($('analyze'),'',false);$('analyze').disabled=Boolean(C.comparison(...selected(),state.scenes))||staticMode;}};
  const storageKey='swath-explorer-investigation-v1';
  function snapshot(){return C.investigation({...state,start:state.start,end:state.end,before:$('before').value,after:$('after').value,notes:$('notes').value});}
  let savedTimer;
  $('save').onclick=()=>{try{const saved=snapshot();localStorage.setItem(storageKey,JSON.stringify(saved));state.savedAt=saved.saved_at;$('save-status').textContent='';$('save').textContent='Saved ✓';$('save').classList.add('saved');clearTimeout(savedTimer);savedTimer=setTimeout(()=>{$('save').textContent='Save in this browser';$('save').classList.remove('saved');},2200);$('resume').hidden=true;refresh();}catch{$('save-status').textContent='Can\'t save here. Use Export.';}};
  function exportInvestigation(){const blob=new Blob([JSON.stringify(snapshot(),null,2)],{type:'application/json'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`swath-investigation-${new Date().toISOString().slice(0,10)}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  $('export-inline').onclick=exportInvestigation;
  try{const saved=JSON.parse(localStorage.getItem(storageKey)||'null');if(saved){$('resume').hidden=false;if(saved.saved_at)$('resume-detail').textContent=`${new Date(saved.saved_at).toLocaleString([], {dateStyle:'medium',timeStyle:'short'})}${saved.sources?.length?` · ${saved.sources.length} sources`:''}`;}}catch{}
  $('dismiss-resume').onclick=()=>{$('resume').hidden=true;};
  $('restore').onclick=()=>{try{const saved=JSON.parse(localStorage.getItem(storageKey));if(saved.schema_version!==1||!Array.isArray(saved.sources))throw Error('Can\'t restore this save.');C.validateArea(saved.bbox);openMap();setArea(saved.bbox);$('start').value=saved.start;$('end').value=saved.end;receive({...saved,sar:saved.sources.filter(s=>s.sensor==='sar'),optical:saved.sources.filter(s=>s.sensor==='optical')});overlays.forEach(layer=>map.removeLayer(layer));state.layers={};for(const scene of state.scenes){const layer=saved.layers?.[scene.id];if(layer)setLayer(scene,layer.visible,layer.opacity);}renderChecked();$('before').value=saved.comparison?.before_id||'';$('after').value=saved.comparison?.after_id||'';$('notes').value=saved.notes||'';state.analysis=saved.analysis;if(state.analysis)renderAnalysis(state.analysis);updateCompare();state.savedAt=saved.saved_at;state.step=state.analysis?4:2;refresh();$('resume').hidden=true;status('Restored. Sources not refreshed.');}catch(e){status(e.message,true);}};
  if(staticMode)$('hosted-service').hidden=false;
  refresh();
})();
