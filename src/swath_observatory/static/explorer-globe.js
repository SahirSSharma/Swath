import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// Reuses the console's Earth texture and coordinate projection, without its simulated fleet.
// A click drops a pin and offers "Explore here" instead of leaving the globe at once; places with
// finds (ships, planes, slicks) are amber dots that open their results directly.
export async function createExplorerGlobe(canvas, onPick, onSite) {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const coarse = matchMedia('(pointer: coarse)').matches;
  const renderer = new THREE.WebGLRenderer({canvas, antialias:true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setClearColor(0x091019);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, .1, 100);
  camera.position.set(0, .3, 3.4);
  const controls = new OrbitControls(camera, canvas);
  controls.enablePan = false; controls.minDistance = 1.6; controls.maxDistance = 4.2;
  controls.enableDamping = !reduced; controls.dampingFactor = .12;
  controls.zoomSpeed = .5; controls.rotateSpeed = .45;
  controls.autoRotate = !reduced; controls.autoRotateSpeed = .35;
  // On phones a vertical swipe scrolls the page; sideways drags turn the globe, two fingers zoom.
  if (coarse) canvas.style.touchAction = 'pan-y';
  const earth = new THREE.Mesh(new THREE.SphereGeometry(1, 64, 64), new THREE.MeshBasicMaterial({color:0x354b61, wireframe:true}));
  scene.add(earth);
  const status = document.querySelector('#globe-status'), go = document.querySelector('#globe-go');
  // No instructions for the obvious gestures: the line shows only a hovered dot's name or the picked place.
  const hint = '';
  new THREE.TextureLoader().load('https://cdn.jsdelivr.net/npm/three-globe@2.41.12/example/img/earth-night.jpg', texture => {
    texture.colorSpace=THREE.SRGBColorSpace;
    earth.material = new THREE.MeshBasicMaterial({map:texture});
    status.textContent=hint;
  },undefined,()=>{status.textContent='Globe image unavailable.';});

  // Dots, pins and picks use the texture's own longitudes (ExplorerCore.globeVector; tests/test_explorer.cjs).
  const C = window.ExplorerCore;
  const toVector = (lat, lon, r=1) => new THREE.Vector3(...C.globeVector(lat, lon)).multiplyScalar(r);
  const toLatLon = p => C.globeLatLon(p.x, p.y, p.z);

  // Rotation slows as you zoom in, so a small drag never flings the globe half a turn.
  const distance = () => camera.position.length();
  const pin = new THREE.Mesh(new THREE.SphereGeometry(.014, 16, 16), new THREE.MeshBasicMaterial({color:0x91cbd8}));
  pin.visible = false; scene.add(pin);
  const places = new THREE.Group(); scene.add(places);
  // Every kind's places from the explorer's Finds core; one dot per place id, whatever kinds it has.
  const finds = window.SwathFinds?.ready || fetch('data/ships/sites.json').then(r => r.ok ? r.json() : null)
    .then(index => (index?.sites || []).map(site => ({...site, kind:'ships', label:'Ships', hover:'Ship-like objects'})));
  if (onSite) finds.then(list => {
    const byId = new Map();
    for (const place of list || []) byId.set(place.id, [...(byId.get(place.id) || []), place]);
    for (const [id, group] of byId) {
      const [w, s, e, n] = group[0].bounds;
      const dot = new THREE.Mesh(new THREE.SphereGeometry(.016, 16, 16), new THREE.MeshBasicMaterial({color:0xd9bc81}));
      dot.position.copy(toVector((s + n) / 2, (w + e) / 2, 1.004));
      dot.userData = {id, kind: group[0].kind, text: `${group[0].name} · ${group.map(p => p.hover).join(' · ')}`};
      places.add(dot);
    }
  }).catch(() => {});

  const ray = new THREE.Raycaster(); let down, picked;
  function cast(e) {
    const rect = canvas.getBoundingClientRect(), x = e.clientX - rect.left, y = e.clientY - rect.top;
    ray.setFromCamera(new THREE.Vector2(x/rect.width*2-1, 1-y/rect.height*2), camera);
    const earthHit = ray.intersectObject(earth)[0];
    // Nearest place dot on the visible side, within a finger's (or cursor's) reach on screen.
    let site = null, best = coarse ? 24 : 14;
    for (const dot of places.children) {
      if (dot.position.dot(camera.position) <= 1.05) continue;
      const p = dot.position.clone().project(camera), d = Math.hypot((p.x+1)/2*rect.width - x, (1-p.y)/2*rect.height - y);
      if (d < best) { best = d; site = dot.userData; }
    }
    return {earthHit, site};
  }
  const stopSpin = () => { controls.autoRotate = false; };
  controls.addEventListener('start', stopSpin);
  canvas.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY, performance.now()]; stopSpin(); });
  canvas.addEventListener('pointermove', e => {
    if (e.pointerType !== 'mouse' || e.buttons) return;
    const {earthHit, site} = cast(e);
    canvas.style.cursor = site || earthHit ? 'pointer' : 'grab';
    if (!picked) status.textContent = site ? site.text : hint;
  });
  canvas.addEventListener('pointerup', e => {
    // Only a short, nearly still press is a click; anything else was a drag.
    if (!down || Math.hypot(e.clientX-down[0], e.clientY-down[1]) > (coarse ? 10 : 6) || performance.now()-down[2] > 600) return;
    const {earthHit, site} = cast(e);
    if (site) { onSite(site.id, site.kind); return; }
    if (!earthHit) return;
    const [lat, lon] = toLatLon(earthHit.point); picked = [lat, lon];
    pin.position.copy(toVector(lat, lon, 1.006)); pin.visible = true;
    status.textContent = `${Math.abs(lat).toFixed(2)}°${lat>=0?'N':'S'}, ${Math.abs(lon).toFixed(2)}°${lon>=0?'E':'W'}`;
    go.hidden = false;
  });
  canvas.addEventListener('dblclick', () => { if (picked) onPick(...picked); });
  go.addEventListener('click', () => { if (picked) onPick(...picked); });
  new ResizeObserver(()=>{const r=canvas.getBoundingClientRect();if(!r.width||!r.height)return;renderer.setSize(r.width,r.height,false);camera.aspect=r.width/r.height;camera.updateProjectionMatrix();}).observe(canvas);
  function frame(){
    requestAnimationFrame(frame);
    if(!canvas.offsetParent)return;
    controls.rotateSpeed = .18 + .32 * (distance() - controls.minDistance) / (controls.maxDistance - controls.minDistance);
    controls.update(); renderer.render(scene,camera);
  }
  frame();
}
