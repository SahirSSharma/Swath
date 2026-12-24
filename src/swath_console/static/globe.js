import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const EARTH_R = 1;
const SAT_R = 1.18;
const NIGHT =
  "https://cdn.jsdelivr.net/npm/three-globe@2.41.12/example/img/earth-night.jpg";

function latLonToVec(lat, lon, r = EARTH_R) {
  const phi = (90 - lat) * (Math.PI / 180);
  const theta = (lon + 180) * (Math.PI / 180);
  return new THREE.Vector3(
    -r * Math.sin(phi) * Math.cos(theta),
    r * Math.cos(phi),
    r * Math.sin(phi) * Math.sin(theta)
  );
}

function vecToLatLon(v) {
  const r = v.length();
  const lat = 90 - (Math.acos(v.y / r) * 180) / Math.PI;
  const lon = (Math.atan2(v.z, -v.x) * 180) / Math.PI;
  return { lat, lon };
}

function speckleTexture() {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d");
  const img = ctx.createImageData(size, size);
  for (let i = 0; i < img.data.length; i += 4) {
    const n = Math.random();
    const g = Math.pow(n, 2.2) * 220;
    const bright = n > 0.97 ? 255 : g;
    img.data[i] = bright;
    img.data[i + 1] = bright * 0.95;
    img.data[i + 2] = bright * 0.85;
    img.data[i + 3] = n > 0.15 ? 200 : 0;
  }
  ctx.putImageData(img, 0, 0);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function fallbackEarthTexture() {
  const size = 1024;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#071018";
  ctx.fillRect(0, 0, size, size);
  for (let i = 0; i < 18000; i++) {
    const x = Math.random() * size;
    const y = Math.random() * size;
    ctx.fillStyle = `rgba(40, 70, 90, ${Math.random() * 0.5})`;
    ctx.fillRect(x, y, 2 + Math.random() * 6, 1 + Math.random() * 3);
  }
  for (let i = 0; i < 4000; i++) {
    ctx.fillStyle = `rgba(220, 200, 140, ${Math.random() * 0.9})`;
    ctx.fillRect(Math.random() * size, Math.random() * size, 1, 1);
  }
  return new THREE.CanvasTexture(canvas);
}

function loadEarthTexture() {
  return new Promise((resolve) => {
    const loader = new THREE.TextureLoader();
    loader.load(
      NIGHT,
      (tex) => {
        tex.colorSpace = THREE.SRGBColorSpace;
        tex.anisotropy = 8;
        resolve(tex);
      },
      undefined,
      () => resolve(fallbackEarthTexture())
    );
  });
}

function makeStars() {
  const count = 3500;
  const pos = new Float32Array(count * 3);
  for (let i = 0; i < count; i++) {
    const r = 40 + Math.random() * 80;
    const u = Math.random();
    const v = Math.random();
    const theta = 2 * Math.PI * u;
    const phi = Math.acos(2 * v - 1);
    pos[i * 3] = r * Math.sin(phi) * Math.cos(theta);
    pos[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
    pos[i * 3 + 2] = r * Math.cos(phi);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  return new THREE.Points(
    geo,
    new THREE.PointsMaterial({ color: 0xeaeaea, size: 0.08, sizeAttenuation: true })
  );
}

function makeAtmosphere() {
  const geo = new THREE.SphereGeometry(EARTH_R * 1.08, 64, 64);
  const mat = new THREE.ShaderMaterial({
    vertexShader: `
      varying vec3 vNormal;
      void main() {
        vNormal = normalize(normalMatrix * normal);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      varying vec3 vNormal;
      void main() {
        float intensity = pow(0.62 - dot(vNormal, vec3(0.0, 0.0, 1.0)), 3.0);
        gl_FragColor = vec4(0.25, 0.55, 1.0, 1.0) * intensity;
      }
    `,
    blending: THREE.AdditiveBlending,
    side: THREE.BackSide,
    transparent: true,
    depthWrite: false,
  });
  return new THREE.Mesh(geo, mat);
}

function makeConstellation() {
  const group = new THREE.Group();
  const sats = [];
  const satGeo = new THREE.BoxGeometry(0.018, 0.01, 0.028);
  const satMat = new THREE.MeshBasicMaterial({ color: 0xeaeaea });
  const lineMat = new THREE.LineBasicMaterial({
    color: 0x2a2a2a,
    transparent: true,
    opacity: 0.55,
  });
  const planes = 8;
  const perPlane = 6;
  for (let p = 0; p < planes; p++) {
    const raan = (p / planes) * Math.PI;
    const inc = (97.4 * Math.PI) / 180;
    const orbitPts = [];
    for (let s = 0; s <= 128; s++) {
      const nu = (s / 128) * Math.PI * 2;
      orbitPts.push(orbitToVec(SAT_R, inc, raan, nu));
    }
    const oGeo = new THREE.BufferGeometry().setFromPoints(orbitPts);
    group.add(new THREE.Line(oGeo, lineMat));
    for (let k = 0; k < perPlane; k++) {
      const mesh = new THREE.Mesh(satGeo, satMat);
      const phase = (k / perPlane) * Math.PI * 2;
      group.add(mesh);
      sats.push({ mesh, inc, raan, phase, id: `X-${String(p * perPlane + k + 1).padStart(2, "0")}` });
    }
  }
  return { group, sats };
}

function orbitToVec(r, inc, raan, nu) {
  const x = r * Math.cos(nu);
  const y = r * Math.sin(nu) * Math.cos(inc);
  const z = r * Math.sin(nu) * Math.sin(inc);
  const cr = Math.cos(raan);
  const sr = Math.sin(raan);
  return new THREE.Vector3(x * cr - z * sr, y, x * sr + z * cr);
}

export async function createGlobe(canvas, onPick) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.setClearColor(0x0d0d0d, 1);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(42, window.innerWidth / window.innerHeight, 0.1, 200);
  camera.position.set(0, 0.6, 3.4);

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.minDistance = 1.4;
  controls.maxDistance = 8;
  controls.enablePan = false;

  const earthTex = await loadEarthTexture();
  const earth = new THREE.Mesh(
    new THREE.SphereGeometry(EARTH_R, 96, 96),
    new THREE.MeshBasicMaterial({ map: earthTex })
  );
  scene.add(earth);
  scene.add(makeAtmosphere());
  scene.add(makeStars());

  const { group: constellation, sats } = makeConstellation();
  scene.add(constellation);

  const poiMarker = new THREE.Mesh(
    new THREE.RingGeometry(0.018, 0.028, 32),
    new THREE.MeshBasicMaterial({ color: 0xe61919, side: THREE.DoubleSide })
  );
  poiMarker.visible = false;
  scene.add(poiMarker);

  const beamMat = new THREE.LineBasicMaterial({
    color: 0x4af626,
    transparent: true,
    opacity: 0.9,
  });
  const beamGeo = new THREE.BufferGeometry();
  const beam = new THREE.Line(beamGeo, beamMat);
  beam.visible = false;
  scene.add(beam);

  const sarMesh = new THREE.Mesh(
    new THREE.PlaneGeometry(0.16, 0.16),
    new THREE.MeshBasicMaterial({
      map: speckleTexture(),
      transparent: true,
      opacity: 0,
      depthWrite: false,
    })
  );
  sarMesh.visible = false;
  scene.add(sarMesh);

  const atrGroup = new THREE.Group();
  scene.add(atrGroup);

  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let activeSat = null;
  let poi = null;
  let reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  canvas.addEventListener("pointerdown", (ev) => {
    pointer.x = (ev.clientX / window.innerWidth) * 2 - 1;
    pointer.y = -(ev.clientY / window.innerHeight) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObject(earth)[0];
    if (!hit) return;
    const ll = vecToLatLon(hit.point);
    setPOI(ll.lat, ll.lon);
    onPick(ll.lat, ll.lon);
  });

  function setPOI(lat, lon) {
    poi = { lat, lon };
    const p = latLonToVec(lat, lon, EARTH_R + 0.002);
    poiMarker.position.copy(p);
    poiMarker.lookAt(0, 0, 0);
    poiMarker.visible = true;
  }

  function nearestSat() {
    if (!poi) return sats[0];
    const target = latLonToVec(poi.lat, poi.lon, SAT_R);
    let best = sats[0];
    let d = 1e9;
    for (const s of sats) {
      const dist = s.mesh.position.distanceTo(target);
      if (dist < d) {
        d = dist;
        best = s;
      }
    }
    return best;
  }

  function setBeam(sat, color, visible) {
    activeSat = sat;
    beamMat.color.set(color);
    beam.visible = visible;
    if (!visible || !poi) return;
    const a = sat.mesh.position.clone();
    const b = latLonToVec(poi.lat, poi.lon, EARTH_R);
    beamGeo.setFromPoints([a, b]);
  }

  function placeSar(opacity) {
    if (!poi) return;
    const p = latLonToVec(poi.lat, poi.lon, EARTH_R + 0.004);
    sarMesh.position.copy(p);
    sarMesh.lookAt(0, 0, 0);
    sarMesh.visible = opacity > 0;
    sarMesh.material.opacity = opacity;
  }

  function setAtr(features) {
    atrGroup.clear();
    if (!features) return;
    for (const f of features) {
      const [lon, lat] = f.geometry.coordinates;
      const m = new THREE.Mesh(
        new THREE.SphereGeometry(0.006, 8, 8),
        new THREE.MeshBasicMaterial({ color: 0x4af626 })
      );
      m.position.copy(latLonToVec(lat, lon, EARTH_R + 0.008));
      atrGroup.add(m);
    }
  }

  function flyTo(lat, lon) {
    const dest = latLonToVec(lat, lon, 2.4);
    camera.position.lerp(dest, reduced ? 1 : 0.12);
    controls.target.set(0, 0, 0);
  }

  function onTask(task, extras = {}) {
    const sat =
      sats.find((s) => s.id === task.fleetVisualization?.craft) || nearestSat();
    const status = task.status;
    if (status === "RECEIVED" || status === "ACTIVE") {
      setBeam(sat, 0x4af626, true);
      placeSar(0);
    } else if (status === "FULFILLED") {
      setBeam(sat, 0x4af626, true);
      placeSar(0.85);
    } else if (status === "DONE") {
      setBeam(sat, 0x4af626, true);
      placeSar(0.95);
      const fc = extras.derivatives?.data?.[0]?.featureCollection;
      if (fc) setAtr(fc.features);
    } else if (status === "REJECTED" || status === "FAILED" || status === "CANCELED") {
      setBeam(sat, 0xe61919, true);
      placeSar(0);
      setAtr(null);
    }
  }

  const clock = new THREE.Clock();
  let running = true;
  function tick() {
    if (!running) return;
    requestAnimationFrame(tick);
    const t = clock.getElapsedTime();
    const speed = reduced ? 0.02 : 0.12;
    for (const s of sats) {
      const nu = s.phase + t * speed;
      s.mesh.position.copy(orbitToVec(SAT_R, s.inc, s.raan, nu));
      s.mesh.lookAt(0, 0, 0);
    }
    if (beam.visible && activeSat && poi) {
      beamGeo.setFromPoints([
        activeSat.mesh.position.clone(),
        latLonToVec(poi.lat, poi.lon, EARTH_R),
      ]);
    }
    controls.update();
    renderer.render(scene, camera);
  }
  tick();

  window.addEventListener("resize", () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  return { setPOI, onTask, flyTo, nearestSat, setAtr };
}
