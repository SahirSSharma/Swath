'use strict';
(() => {
  const core = window.SwathEvidence, $ = s => document.querySelector(s);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const date = v => new Intl.DateTimeFormat('en-GB', {day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(v));
  const link = (url, label) => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
  // Times as people read them: "9 Oct 2026, 00:52 UTC", "11 Feb 02:13", "10:00 UTC"; exact ISO values stay in the export.
  const utc = (v, opts) => new Intl.DateTimeFormat('en-GB', {...opts, timeZone:'UTC'}).format(new Date(v));
  const stamp = v => `${utc(v,{day:'numeric',month:'short',year:'numeric'})}, ${utc(v,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'})} UTC`;
  const clock = v => `${utc(v,{hour:'2-digit',minute:'2-digit',hourCycle:'h23'})} UTC`;
  // "11 → 12 Feb 2026": the shared month and year once.
  const span = (a, b) => { const x = date(a).split(' '), y = date(b).split(' '); return x[1] === y[1] && x[2] === y[2] ? `${x[0]} → ${date(b)}` : `${date(a)} → ${date(b)}`; };
  // CC BY asks for a link to the licence wherever it is credited.
  const ccby = (text, url = 'https://creativecommons.org/licenses/by/4.0/') => esc(text).replace('CC BY 4.0', `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>`);
  const ICEYE_CREDIT = `© ICEYE · ${ccby('CC BY 4.0')} · modified preview`;
  const labels = {'unresolved':'Unresolved','meaningful-change':'Meaningful change','likely-artifact':'Likely artifact','plausible-match':'Plausible match','needs-more-evidence':'Needs more evidence',plausible:'Plausible',ambiguous:'Ambiguous','no-match':'No match','no-ais-data':'No AIS data'};
  const palette = getComputedStyle(document.documentElement);
  const mapColor = name => palette.getPropertyValue(name).trim();
  const rootPath = new URL('./', location.href).pathname;
  const reviewKey = `swath-evidence-reviews-v1:${rootPath}`, maritimeKey = `swath-evidence-maritime-v1:${rootPath}`;
  const state = {workspace:'site', layer:'compare', reviews:[], gates:{radius_m:500,minutes:15}, gatesValid:true, plan:null};
  let siteMap, maritimeMap, cryoMap, siteLayers = [], marineLayers, cryoLayers, beforeOverlay, sitePin, cryoPin, selectedDetection, activeCryo, reviewReadError;
  function message(text, error=false) { $('#workspace-message').textContent=text; $('#workspace-message').classList.toggle('error',error); }
  async function json(url) { const r=await fetch(url); if(!r.ok) throw new Error("Couldn't load data. Reload."); return r.json(); }
  function download(name, content, mime='application/json') {
    const url=URL.createObjectURL(new Blob([typeof content==='string'?content:JSON.stringify(content,null,2)],{type:mime}));
    const a=document.createElement('a'); a.href=url; a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  // Credits only, no library prefix (Leaflet's BSD-2 notice stays in static/vendor/leaflet.js); the maritime map shows
  // no imagery, so it has no attribution line at all.
  function makeMap(id, credits=true) {
    const m=L.map(id,{zoomControl:false,attributionControl:credits,zoomSnap:0.1,minZoom:3,maxZoom:19,zoomAnimation:false,fadeAnimation:false});
    if(credits) m.attributionControl.setPrefix(false);
    L.control.zoom({position:'topright'}).addTo(m); L.control.scale({imperial:false,position:'bottomright'}).addTo(m);
    return m;
  }
  function bind(fn) { return async event => { try { await fn(event); } catch(e) { message(e.message,true); } }; }
  function currentScope() {
    return state.workspace==='site' ? state.pair?.id : state.workspace==='maritime' ? `${state.maritimeFingerprint}:${selectedDetection?.id || ''}` : activeCryo?.id;
  }
  function selectPoint(lat,lon) {
    $('#review-lat').value=lat.toFixed(6); $('#review-lon').value=lon.toFixed(6);
    if(state.workspace==='site') { if(sitePin) sitePin.remove(); sitePin=L.circleMarker([lat,lon],{radius:7,color:mapColor('--ink'),weight:2,fillColor:mapColor('--panel'),fillOpacity:0.5}).addTo(siteMap); }
    if(state.workspace==='cryosphere') { if(cryoPin) cryoPin.remove(); cryoPin=L.circleMarker([lat,lon],{radius:7,color:mapColor('--ink'),weight:2,fillColor:mapColor('--panel'),fillOpacity:0.5}).addTo(cryoMap); }
  }
  function resetReview() {
    $('#review-form').reset(); $('#review-feedback').textContent=''; $('#review-feedback').classList.remove('error');
    const marine=state.workspace==='maritime';
    const options=marine?['unresolved','plausible-match','needs-more-evidence']:state.workspace==='cryosphere'?['unresolved','likely-artifact','needs-more-evidence']:['unresolved','meaningful-change','likely-artifact'];
    $('#review-outcome').innerHTML=options.map(v=>`<option value="${v}">${labels[v]}</option>`).join('');
    $('#review-lat').readOnly=marine; $('#review-lon').readOnly=marine;
    // Clicking the map drops the review pin, which is not obvious: the empty fields say so (maritime fills them from the row).
    for(const id of ['#review-lat','#review-lon']) $(id).placeholder=marine?'':'Pick on map';
    $('.review-panel').hidden=state.workspace==='planning';
    if(marine && selectedDetection) selectPoint(selectedDetection.lat,selectedDetection.lon);
    // Site and glacier: the Dates and Area selects already name what is reviewed, so the line stays empty (hidden).
    $('#review-subject').textContent=marine ? (selectedDetection ? selectedDetection.id : 'Pick an observation') : '';
    renderHistory();
  }
  function renderHistory() {
    const scoped=state.reviews.filter(r=>r.scope===currentScope());
    $('#review-history').innerHTML=scoped.length?scoped.slice().reverse().map(r=>`<article class="review-entry"><strong>${esc(labels[r.disposition])}</strong><p>${esc(r.reason)}</p><small>${esc(stamp(r.created_at))} · ${r.lat.toFixed(5)}, ${r.lon.toFixed(5)}</small></article>`).join(''):'<p class="empty">No reviews yet.</p>';
  }
  function clipSite() {
    if(!beforeOverlay?.getElement()) return;
    const el=beforeOverlay.getElement(), m=siteMap.getContainer().getBoundingClientRect(), box=el.getBoundingClientRect();
    const ratio=Number($('#site-swipe').value)/100;
    const x=Math.max(0,Math.min(box.width,m.left+m.width*ratio-box.left));
    el.style.clipPath=`inset(0 ${Math.max(0,box.width-x)}px 0 0)`;
    $('#site-divider').style.left=`${ratio*100}%`;
  }
  function showSite() {
    siteLayers.forEach(l=>l.remove()); siteLayers=[]; beforeOverlay=null;
    if(sitePin) {sitePin.remove();sitePin=null;}
    const p=state.pair;
    function layer(role) {
      const l=L.imageOverlay(p.assets[role].preview,p.bounds,{opacity:1,attribution:ICEYE_CREDIT}).addTo(siteMap);
      l.on('load',clipSite); l.on('error',()=>message('Image failed to load. Reload.',true)); siteLayers.push(l);return l;
    }
    if(state.layer==='compare') {layer('after');beforeOverlay=layer('before');} else layer(state.layer);
    // Swipe mode labels the map's sides (the before image is clipped to the left); other layers need no caption.
    for(const id of ['#site-swipe-control','#site-divider','#site-before-label','#site-after-label']) $(id).hidden=state.layer!=='compare';
    // Each layer's limit, under "How reliable is this?" with the alignment line every layer shares.
    const explanations={compare:'Differences can be geometry, surface or processing, not only change.',change:'Colour shows difference, not its cause. Check Before and After.',coherence:'Bright = similar on both dates. Dark = water, vegetation, noise or change. Not displacement.',before:'Reduced preview; not calibrated backscatter.',after:'Reduced preview; not calibrated backscatter.'};
    $('#layer-explanation').textContent=explanations[state.layer];
    // The processing line in short (the manifest and the export keep the full method).
    $('#site-source').innerHTML=`<dl class="source-dl"><dt>Provider</dt><dd>${esc(state.site.attribution)}</dd><dt>Processing</dt><dd>ICEYE display products, 900 × 900. Shifted ~5 km to fit the coastline. No calibration or change detection added.</dd><dt>Coastline</dt><dd>© ${link('https://www.openstreetmap.org/copyright','OpenStreetMap contributors')}</dd><dt>Files</dt><dd>${Object.entries(p.assets).map(([k,v])=>link(v.source_url,k)).join(' · ')}</dd><dt>Catalog</dt><dd>${link(state.site.catalog_url,'Tenerife open stack')} · ${link(state.site.license_url,'License')}</dd></dl>`;
    if(state.workspace==='site') resetReview();
    clipSite();
  }
  async function fingerprint(data) {
    const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(data)));
    return Array.from(new Uint8Array(hash),x=>x.toString(16).padStart(2,'0')).join('');
  }
  async function useMaritime(data, persist=false) {
    const valid=core.validateMaritime(data), hash=await fingerprint(valid);
    if(persist) localStorage.setItem(maritimeKey,JSON.stringify(valid));
    state.maritime=valid;state.maritimeFingerprint=hash;selectedDetection=null;
    $('#maritime-origin').textContent=valid.origin==='synthetic'?'Synthetic demo':`${valid.origin} · unverified`;
    // The demo's fixture note in short; an import shows its own provenance as given.
    $('#maritime-provenance').textContent=valid.origin==='synthetic'?'Not from ICEYE imagery.':valid.provenance;
    renderMaritime();
  }
  function renderMaritime() {
    // An invalid limit is said once, right under the two fields; the greyed Export says why on hover.
    const exportButton=$('#export-evidence'), fix='Fix max distance or time first.';
    try { state.gates={radius_m:Number($('#distance-gate').value),minutes:Number($('#time-gate').value)};state.matches=core.matchMaritime(state.maritime,state.gates);state.gatesValid=true;exportButton.disabled=false;exportButton.title='Export evidence dossier (JSON)';$('#gate-error').textContent=''; }
    catch(e) {state.gatesValid=false;exportButton.disabled=true;exportButton.title=fix;$('#match-table tbody').innerHTML='';marineLayers.clearLayers();$('#match-detail').textContent='';$('#gate-error').textContent=e.message;return;}
    $('#match-table tbody').innerHTML=state.matches.map(r=>`<tr data-detection="${esc(r.detection.id)}" class="${selectedDetection?.id===r.detection.id?'selected':''}"><td>${esc(r.detection.id)}<br><small>${esc(clock(r.detection.time))}</small></td><td>${labels[r.status]}</td><td${r.nearby_stale_reports?' title="nearby AIS outside the time gap"':''}>${r.candidates.length}${r.nearby_stale_reports?` · ${r.nearby_stale_reports} stale`:''}</td><td><button data-review="${esc(r.detection.id)}" aria-label="Review ${esc(r.detection.id)}">Review</button></td></tr>`).join('');
    marineLayers.clearLayers();
    for(const d of state.maritime.detections) L.circleMarker([d.lat,d.lon],{radius:7,color:mapColor('--ice'),weight:2,fillOpacity:0.35}).bindTooltip(esc(d.id),{className:'map-point-label'}).on('click',()=>selectDetection(d.id)).addTo(marineLayers);
    for(const a of state.maritime.ais) L.circleMarker([a.lat,a.lon],{radius:3,color:mapColor('--gold'),fillOpacity:1}).bindTooltip(esc(`${a.vessel} · ${clock(a.time)}`),{className:'map-point-label'}).addTo(marineLayers);
    $('#match-table tbody').querySelectorAll('[data-review]').forEach(b=>b.addEventListener('click',()=>selectDetection(b.dataset.review)));
    if(selectedDetection) showMatchDetail(); else $('#match-detail').textContent='';
    if(state.workspace==='maritime') renderHistory();
  }
  function selectDetection(id) {
    selectedDetection=state.maritime.detections.find(d=>d.id===id);
    renderMaritime();resetReview();showMatchDetail();
  }
  function showMatchDetail() {
    const r=state.matches.find(m=>m.detection.id===selectedDetection.id);
    // The demo's notes are fixture captions; an import's own note still shows. "after/before" replaces a signed offset.
    const note=state.maritime.origin!=='synthetic'&&selectedDetection.note?`<p>${esc(selectedDetection.note)}</p>`:'';
    const gap=m=>m>0?`${m} min after`:m<0?`${-m} min before`:'same time';
    $('#match-detail').innerHTML=`<h3>${esc(selectedDetection.id)} · ${labels[r.status]}</h3>${note}<ul>${r.candidates.map(c=>`<li><b>${esc(c.vessel)}</b> · ${c.distance_m} m · ${gap(c.offset_minutes)}${r.shared_vessels.includes(c.vessel)?' · also fits another observation':''}</li>`).join('')||'<li>None within limits.</li>'}</ul>`;
  }
  function fitMaritime() {
    const points=state.maritime.detections.map(d=>[d.lat,d.lon]);
    maritimeMap.fitBounds(points,{padding:[35,35],maxZoom:14,animate:false});
  }
  function renderCryosphere() {
    cryoLayers.clearLayers();if(cryoPin){cryoPin.remove();cryoPin=null;}
    const s=activeCryo;
    L.imageOverlay(s.preview,s.bounds,{attribution:ICEYE_CREDIT}).on('error',()=>message('Image failed to load. Reload.',true)).addTo(cryoLayers);
    const inventory=state.inventories[s.region],latest=new Map();
    for(const f of inventory.features) {
      const p=f.properties,old=latest.get(p.glac_id);
      if(p.src_date && p.src_date.slice(0,10)<='2024-12-31' && (!old || old.properties.src_date<p.src_date)) latest.set(p.glac_id,f);
    }
    const overlapping=[...latest.values()].filter(f=>{
      const coords=f.geometry.type==='Polygon'?f.geometry.coordinates.flat():f.geometry.coordinates.flat(2);
      const xs=coords.map(c=>c[0]),ys=coords.map(c=>c[1]);
      return Math.max(...xs)>=s.bbox[0] && Math.min(...xs)<=s.bbox[2] && Math.max(...ys)>=s.bbox[1] && Math.min(...ys)<=s.bbox[3];
    });
    if($('#cryo-outlines').checked) L.geoJSON(overlapping,{style:{color:mapColor('--ice'),weight:1,fillOpacity:0.03},onEachFeature:(f,l)=>l.bindPopup(`<b>GLIMS ${esc(f.properties.glac_id)}</b> · mapped ${esc(date(f.properties.src_date))}`)}).addTo(cryoLayers);
    const years=[...new Set(overlapping.map(f=>f.properties.src_date.slice(0,4)))].sort();
    // The outlines are dated and older than the 2025 image under them: said where the count is.
    $('#cryo-quality').textContent=overlapping.length?`${overlapping.length} GLIMS outline${overlapping.length===1?'':'s'}, mapped ${years.join(', ')}; not the 2025 edge.`:'No GLIMS outlines here.';
    $('#cryo-source').innerHTML=`<dl class="source-dl"><dt>Acquired</dt><dd>${esc(stamp(s.datetime))}</dd><dt>Mode</dt><dd>${esc(s.mode)}</dd><dt>Files</dt><dd>${link(s.metadata_url,'ICEYE metadata')} · ${link(s.source_url,'quicklook')}</dd><dt>Preview</dt><dd>ICEYE quicklook · ${(s.valid_fraction*100).toFixed(1)}% coverage</dd><dt>License</dt><dd>${ccby(state.cryosphere.attribution,state.cryosphere.license_url)}</dd><dt>Inventory</dt><dd>${link('https://www.glims.org/glacierdata/','GLIMS / NSIDC')} · to 2024</dd></dl>`;
    cryoMap.fitBounds(s.bounds,{padding:[12,12],animate:false});
    if(state.workspace==='cryosphere') resetReview();
  }
  function switchWorkspace(name) {
    state.workspace=name;
    $('.evidence-shell').classList.toggle('planning',name==='planning');
    document.querySelectorAll('[data-panel]').forEach(p=>p.hidden=p.dataset.panel!==name);
    document.querySelectorAll('[data-workspace]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.workspace===name)));
    resetReview();
    requestAnimationFrame(()=>{
      if(name==='site') {siteMap.invalidateSize();siteMap.fitBounds(state.pair.bounds,{padding:[10,10],animate:false});clipSite();}
      if(name==='maritime') {maritimeMap.invalidateSize();fitMaritime();}
      if(name==='cryosphere') {cryoMap.invalidateSize();cryoMap.fitBounds(activeCryo.bounds,{padding:[10,10],animate:false});}
    });
    // The bar speaks only for loading, errors and an export; an unreadable review store stays said.
    if(!$('#workspace-message').classList.contains('error')) message('');
  }
  function evaluatePlan(event) {
    event?.preventDefault(); state.plan=null;
    try {
      const f=new FormData($('#plan-form')),request={};
      for(const key of ['capacity','scenes','minutes_before','delivery_minutes']) request[key]=Number(f.get(key));
      for(const key of ['pass_time','decision_time']) request[key]=`${f.get(key)}:00Z`;
      request.delivery=f.get('delivery');state.plan=core.plan(request);
      // The reason is the headline when it does not fit; the limitation and reason stay in the plan for the export.
      $('#plan-result').innerHTML=`<h2>${state.plan.eligible?'Fits your inputs':esc(state.plan.reason)}</h2><dl class="source-dl"><dt>Cutoff</dt><dd>${esc(stamp(state.plan.cutoff))}</dd><dt>Delivery</dt><dd>${esc(stamp(state.plan.expected_delivery))}</dd></dl>`;
    } catch(e) {$('#plan-result').textContent=e.message;}
  }
  async function start() {
    const [site,demo,cryo,siachen,ladakh]=await Promise.all(['data/evidence-site.json','data/evidence-maritime-demo.json','data/evidence-cryosphere.json','data/glaciers-siachen.geojson','data/glaciers-ladakh.geojson'].map(json));
    state.site=site;state.demo=demo;state.cryosphere=cryo;state.inventories={siachen,ladakh};state.pair=site.pairs[0];activeCryo=cryo.scenes[0];
    try {state.reviews=core.loadHistory(localStorage,reviewKey);} catch(e) {reviewReadError=e;message(e.message,true);$('#recover-reviews').hidden=false;}
    siteMap=makeMap('site-map');maritimeMap=makeMap('maritime-map',false);cryoMap=makeMap('cryo-map');
    marineLayers=L.layerGroup().addTo(maritimeMap);cryoLayers=L.layerGroup().addTo(cryoMap);
    siteMap.on('move zoomend resize',clipSite);siteMap.on('click',e=>selectPoint(e.latlng.lat,e.latlng.lng));cryoMap.on('click',e=>selectPoint(e.latlng.lat,e.latlng.lng));
    $('#pair-select').innerHTML=site.pairs.map(p=>`<option value="${p.id}">${span(p.before,p.after)}</option>`).join('');
    // Platform and mode once above the list (they are the same on every acquisition); each row is its linked date and time.
    const one=(k)=>[...new Set(site.timeline.map(t=>t[k]))].join(' / ');
    $('#timeline-head').textContent=`${one('platform')} · ${one('mode')} · UTC`;
    $('#acquisition-timeline').innerHTML=site.timeline.map(t=>`<li>${link(t.metadata_url,`${utc(t.datetime,{day:'numeric',month:'short'})} ${t.datetime.slice(11,16)}`)}</li>`).join('');
    $('#cryo-select').innerHTML=cryo.scenes.map(s=>`<option value="${s.id}">${s.region==='siachen'?'Siachen':'Ladakh'} · ${date(s.datetime)}</option>`).join('');
    let imported;
    // Said in the top bar: the import block is collapsed, so a returning visitor would only see the demo.
    let importError='';
    try {const raw=localStorage.getItem(maritimeKey);if(raw) imported=core.validateMaritime(JSON.parse(raw));} catch(e) {importError=`Saved import unreadable; showing demo. ${e.message}`;}
    await useMaritime(imported||demo);showSite();renderCryosphere();evaluatePlan();switchWorkspace('site');
    if(importError) message(importError,true);
    document.querySelectorAll('[data-workspace]').forEach(b=>b.addEventListener('click',()=>switchWorkspace(b.dataset.workspace)));
    $('#pair-select').addEventListener('change',()=>{state.pair=site.pairs.find(p=>p.id===$('#pair-select').value);showSite();});
    $('#layer-select').addEventListener('change',()=>{state.layer=$('#layer-select').value;showSite();});
    $('#site-swipe').addEventListener('input',clipSite);
    $('#site-fit').addEventListener('click',()=>siteMap.fitBounds(state.pair.bounds,{padding:[10,10],animate:false}));
    $('#cryo-fit').addEventListener('click',()=>cryoMap.fitBounds(activeCryo.bounds,{padding:[10,10],animate:false}));
    $('#cryo-select').addEventListener('change',()=>{activeCryo=cryo.scenes.find(s=>s.id===$('#cryo-select').value);renderCryosphere();});
    $('#cryo-outlines').addEventListener('change',renderCryosphere);
    for(const id of ['distance-gate','time-gate']) $(`#${id}`).addEventListener('input',renderMaritime);
    $('#maritime-import').addEventListener('change',bind(async event=>{
      const file=event.target.files[0];if(!file)return;
      try {if(file.size>1024*1024)throw new Error('File is over 1 MB.');await useMaritime(JSON.parse(await file.text()),true);fitMaritime();resetReview();$('#import-status').textContent=`Loaded ${state.maritime.detections.length} observations, ${state.maritime.ais.length} AIS reports.`;}
      catch(e){$('#import-status').textContent=`Rejected: ${e.message}`;}
      finally {event.target.value='';}
    }));
    $('#reset-maritime').addEventListener('click',bind(async()=>{await useMaritime(state.demo,true);fitMaritime();resetReview();$('#import-status').textContent='Demo restored.';}));
    $('#download-demo').addEventListener('click',()=>download('swath-maritime-example.json',state.demo));
    $('#plan-form').addEventListener('submit',evaluatePlan);
    $('#plan-form').addEventListener('input',()=>{state.plan=null;$('#plan-result').textContent='Inputs changed.';});
    $('#plan-delivery').addEventListener('change',()=>{$('#delivery-minutes').value={cloud:180,edge:60,antenna:15}[$('#plan-delivery').value];state.plan=null;});
    $('#review-form').addEventListener('submit',event=>{
      event.preventDefault();
      try {
        if(reviewReadError) throw reviewReadError;
        if(state.workspace==='maritime' && (!selectedDetection||!state.gatesValid))throw new Error('Pick an observation first.');
        const f=new FormData(event.target),value={kind:state.workspace,scope:currentScope(),lat:Number(f.get('lat')),lon:Number(f.get('lon')),disposition:f.get('disposition'),reason:f.get('reason')};
        if(state.workspace!=='maritime') {
          const b=state.workspace==='site'?state.site.bbox:activeCryo.bbox;
          if(value.lon<b[0]||value.lon>b[2]||value.lat<b[1]||value.lat>b[3])throw new Error('Not saved: point is outside the image.');
        }
        value.evidence=state.workspace==='site'?{pair:state.pair.id,source_images:state.pair.source_images,layer:state.layer}:state.workspace==='maritime'?{origin:state.maritime.origin,provenance:state.maritime.provenance,gates:{...state.gates},result:state.matches.find(r=>r.detection.id===selectedDetection.id)}:{scene:activeCryo.id,datetime:activeCryo.datetime,metadata_url:activeCryo.metadata_url};
        state.reviews=core.saveReview(localStorage,reviewKey,value,new Date().toISOString(),crypto.randomUUID());renderHistory();
        $('#review-feedback').textContent='Saved.';$('#review-feedback').classList.remove('error');event.target.elements.reason.value='';
      }catch(e){$('#review-feedback').textContent=e.message;$('#review-feedback').classList.add('error');}
    });
    $('#recover-reviews').addEventListener('click',()=>download('swath-saved-reviews-recovery.txt',localStorage.getItem(reviewKey)||'','text/plain'));
    $('#export-evidence').addEventListener('click',bind(()=>{
      if(!state.gatesValid)throw new Error('Fix max distance or time first.');
      if(reviewReadError)throw new Error('Saved reviews unreadable. Download them first.');
      const result=core.dossier(state);result.selected_cryosphere_scene=activeCryo.id;result.active_workspace=state.workspace;
      download('swath-evidence-dossier.json',result);message('Dossier downloaded.');
    }));
    $('#export-evidence').disabled=false;
    $('#review-form button[type="submit"]').disabled=false;
    if(reviewReadError)message(reviewReadError.message,true);
  }
  start().catch(e=>message(e.message,true));
})();
