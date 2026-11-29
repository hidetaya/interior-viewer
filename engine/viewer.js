// interior-viewer 共通エンジン
// build.py が作ったデータ（#project-data）を読んで、部屋・開口・物・照明を組み立てて表示する。
// 単位：データは mm、three.js の中は m。平面の (x, y) → three の (X, Z)、高さ → Y。
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const P = JSON.parse(document.getElementById('project-data').textContent);
const mm = v => v / 1000;
const $ = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };

// ───────── 画面の土台 ─────────
const stage = document.getElementById('stage');
const loading = document.getElementById('loading');
let renderer;
try { renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true }); }
catch (e) { if (loading) loading.textContent = '表示できません。このブラウザ（または端末）は 3D の表示に対応していません。別のブラウザで開いてみてください。'; throw e; }
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.toneMapping = THREE.NeutralToneMapping;      // 色をなるべく変えないトーンマッピング
stage.prepend(renderer.domElement);
const scene = new THREE.Scene();
const BG_DAY = new THREE.Color(0xe3e6e9), BG_NIGHT = new THREE.Color(0x17191c);
scene.background = BG_DAY.clone();
const camera = new THREE.PerspectiveCamera(60, 1, 0.05, 200);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true; controls.dampingFactor = 0.12;
const el = renderer.domElement;
const G = { floors: new THREE.Group(), walls: new THREE.Group(), ceilings: new THREE.Group(), openings: new THREE.Group(), objects: new THREE.Group(), lights: new THREE.Group() };
for (const g of Object.values(G)) scene.add(g);

// ───────── 仕上げ（材質） ─────────
let pending = 0, ready = false;
const manager = new THREE.LoadingManager(() => { ready = true; });
const texLoader = new THREE.TextureLoader(manager);

// 繰り返しを目立たなくするための、ゆるい雲模様（上下左右がつながる）
const cloud = (() => {
  const n = 128, c = document.createElement('canvas'); c.width = c.height = n;
  const x = c.getContext('2d'), im = x.createImageData(n, n);
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const lattice = k => Array.from({ length: k * k }, rnd);
  const smp = (L, k, u, v) => { const fx = u * k, fy = v * k, x0 = Math.floor(fx), y0 = Math.floor(fy), tx = fx - x0, ty = fy - y0, s = t => t * t * (3 - 2 * t);
    const at = (i, j) => L[((j % k + k) % k) * k + ((i % k + k) % k)];
    const a = at(x0, y0), b = at(x0 + 1, y0), cc = at(x0, y0 + 1), d = at(x0 + 1, y0 + 1);
    return a + (b - a) * s(tx) + (cc - a) * s(ty) + (a - b - cc + d) * s(tx) * s(ty); };
  for (const ch of [0, 1]) { const A = lattice(4), B = lattice(8), C = lattice(16);
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) im.data[(j * n + i) * 4 + ch] = 255 * (smp(A, 4, i / n, j / n) * .55 + smp(B, 8, i / n, j / n) * .3 + smp(C, 16, i / n, j / n) * .15); }
  for (let i = 3; i < im.data.length; i += 4) im.data[i] = 255;
  x.putImageData(im, 0, 0);
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; return t;
})();

// 同じ柄を 3通りの大きさ・向きで読み、場所ごとに混ぜ方を変える（タイルの繰り返しが見えなくなる）
function applyMix(m) {
  m.onBeforeCompile = sh => { sh.uniforms.cloudMix = { value: cloud };
    sh.fragmentShader = sh.fragmentShader.replace('#include <map_pars_fragment>', '#include <map_pars_fragment>\nuniform sampler2D cloudMix;')
      .replace('#include <map_fragment>', `{ vec2 u0 = vMapUv, u1 = mat2(.80,-.60,.60,.80)*vMapUv*1.27 + vec2(.37,.71), u2 = mat2(-.28,.96,-.96,-.28)*vMapUv*.79 + vec2(.13,.52);
        float w1 = smoothstep(.38,.62, texture2D(cloudMix, vMapUv*.41 + vec2(.21,.67)).r), w2 = smoothstep(.40,.60, texture2D(cloudMix, vMapUv*.29 + vec2(.59,.08)).g);
        diffuseColor *= mix(mix(texture2D(map, u0), texture2D(map, u1), w1), texture2D(map, u2), w2*.6); }`); };
  m.customProgramCacheKey = () => 'mix';
}

const MATS = {};
function mat(id) {
  if (MATS[id]) return MATS[id];
  const f = P.finishes[id];
  const m = new THREE.MeshStandardMaterial({ color: new THREE.Color(f.color), roughness: f.roughness, metalness: f.metalness });
  if (f.opacity < 1) { m.transparent = true; m.opacity = f.opacity; m.depthWrite = false; }
  if (f.image) { pending++;
    const t = texLoader.load(f.image); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; if (f.rotate === 90) { t.rotation = Math.PI / 2; t.repeat.set(1 / f.tile[1], 1 / f.tile[0]); } else t.repeat.set(1 / f.tile[0], 1 / f.tile[1]);   // rotate: 90 で柄を90度回す
    m.map = t; if (f.bump) { m.bumpMap = t; m.bumpScale = f.bump; }
    if (f.mix) applyMix(m); }
  return (MATS[id] = m);
}

for (const id of Object.keys(P.finishes)) mat(id);   // 画像を先に全部読み込んでおく（案を切り替えた直後に黒く映らないように）

// 面の登録（案の切り替えで材質を差し替えるため）
const SURF = {};   // key → { base: 仕上げid, meshes: [] }
function regSurf(key, finish, mesh) { mesh.userData.surf = key; (SURF[key] || (SURF[key] = { base: finish, now: finish, meshes: [] })).meshes.push(mesh); mesh.material = mat(SURF[key].now); return mesh; }
function addSurf(key, finish, geo, group) { const mesh = new THREE.Mesh(geo, mat(finish)); group.add(mesh); return regSurf(key, finish, mesh); }
function setSurf(key, finish) { const s = SURF[key]; if (!s) return; s.now = finish; for (const m of s.meshes) m.material = mat(finish); }

// ───────── 形の部品 ─────────
// 長方形の面。uv は実寸（m）なので、柄の大きさが面の大きさに関係なくそろう
function rect(origin, du, dv, w, h, u0 = 0, v0 = 0) {
  const p1 = origin.clone().addScaledVector(du, w), p2 = p1.clone().addScaledVector(dv, h), p3 = origin.clone().addScaledVector(dv, h), n = new THREE.Vector3().crossVectors(du, dv);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute([origin, p1, p2, p3].flatMap(v => [v.x, v.y, v.z]), 3));
  g.setAttribute('normal', new THREE.Float32BufferAttribute([0, 1, 2, 3].flatMap(() => [n.x, n.y, n.z]), 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute([u0, v0, u0 + w, v0, u0 + w, v0 + h, u0, v0 + h], 2));
  g.setIndex([0, 1, 2, 0, 2, 3]); return g;
}
// 箱。uv は実寸（m）
function boxGeo(w, h, d) {
  const g = new THREE.BoxGeometry(w, h, d), uv = g.attributes.uv, dims = [[d, h], [d, h], [w, d], [w, d], [w, h], [w, h]];
  for (let f = 0; f < 6; f++) for (let k = 0; k < 4; k++) { const i = f * 4 + k; uv.setXY(i, uv.getX(i) * dims[f][0], uv.getY(i) * dims[f][1]); }
  return g;
}
const X = new THREE.Vector3(1, 0, 0), Y = new THREE.Vector3(0, 1, 0), Z = new THREE.Vector3(0, 0, 1), NZ = new THREE.Vector3(0, 0, -1), V = (x, y, z) => new THREE.Vector3(x, y, z);
// 床の面。見本画像の横が東西（x）、縦が南北（y）にそろう
const floorGeo = (x, z, w, d) => rect(V(x, 0, z + d), X, NZ, w, d, x, -(z + d));

// ───────── 部屋（床・天井・壁） ─────────
const bounds = new THREE.Box3();
let minCeil = Infinity;
for (const r of P.rooms) {
  const x = mm(r.x), z = mm(r.y), w = mm(r.w), d = mm(r.d), h = mm(r.h);
  bounds.expandByPoint(V(x, 0, z)); bounds.expandByPoint(V(x + w, h, z + d)); minCeil = Math.min(minCeil, h);
  addSurf(`${r.id}.floor`, r.surf.floor, floorGeo(x, z, w, d), G.floors).userData.floor = true;
  addSurf(`${r.id}.ceiling`, r.surf.ceiling, rect(V(x, h, z), X, Z, w, d, x, z), G.ceilings);
  const WALLS = {   // 壁の長さ L、s（壁の始点からの距離）→ 位置、s が増える向き、面の向きを室内に向けるための反転
    n: { L: w, at: s => V(x + s, 0, z), dir: X, flip: false },
    s: { L: w, at: s => V(x + s, 0, z + d), dir: X, flip: true },
    w: { L: d, at: s => V(x, 0, z + s), dir: Z, flip: true },
    e: { L: d, at: s => V(x + w, 0, z + s), dir: Z, flip: false },
  };
  for (const side of ['n', 'e', 's', 'w']) {
    const W = WALLS[side], key = `${r.id}.wall.${side}`, fin = r.surf[side];
    const piece = (s0, s1, v0, v1) => { if (s1 - s0 < 1e-4 || v1 - v0 < 1e-4) return;
      const o = W.at(W.flip ? s1 : s0); o.y = v0;
      addSurf(key, fin, rect(o, W.flip ? W.dir.clone().negate() : W.dir, Y, s1 - s0, v1 - v0, W.flip ? W.L - s1 : s0, v0), G.walls); };
    let cur = 0;
    for (const [a, b, v0, v1] of r.holes[side].map(q => q.map(mm))) { piece(cur, a, 0, h); piece(a, b, 0, v0); piece(a, b, v1, h); cur = Math.max(cur, b); }
    piece(cur, W.L, 0, h);
  }
}

// ───────── 開口（ドア・窓・扉なしの開口） ─────────
const doors = [], glassMats = [];
for (const o of P.openings) {
  const ax = o.axis === 'x', c = mm(o.c), a0 = mm(o.a0), a1 = mm(o.a1), v0 = mm(o.v0), v1 = mm(o.v1), t = mm(o.t), out = o.out;
  // 壁に沿った範囲 [al0, al1]・高さ [h0, h1]・壁の面から外への奥行 [d0, d1] で箱を置く
  const obox = (al0, al1, h0, h1, d0, d1, material, parent = G.openings) => { const sa = al1 - al0, sd = d1 - d0, cd = c + out * (d0 + d1) / 2, ca = (al0 + al1) / 2;
    const m = new THREE.Mesh(boxGeo(ax ? sa : sd, h1 - h0, ax ? sd : sa), material); m.position.set(ax ? ca : cd, (h0 + h1) / 2, ax ? cd : ca); parent.add(m); return m; };
  const isOpen = o.type === 'opening', fw = isOpen ? 0.012 : 0.028, e = isOpen ? 0 : 0.008, owner = P.rooms.find(r => r.id === o.room);
  const d0 = -e, d1 = t + (o.neighbor ? e : 0), fm = mat(isOpen ? owner.surf[o.side] : o.frame);
  // 枠。扉なしの開口では、壁の厚みの面をその壁と同じ仕上げにする（案の切り替えにもついていく）
  const fbox = (...q) => { const m = obox(...q, d0, d1, fm); if (isOpen) regSurf(`${o.room}.wall.${o.side}`, owner.surf[o.side], m); };
  if (t < 0.001) continue;   // すき間なく接した部屋どうしの開口（L字の空間など）は、枠も床の継ぎ足しも要らない
  fbox(a0, a0 + fw, v0, v1); fbox(a1 - fw, a1, v0, v1); fbox(a0 + fw, a1 - fw, v1 - fw, v1);
  if (v0 > 0.001) fbox(a0 + fw, a1 - fw, v0, v0 + fw);
  else {   // 床まである開口は、壁の厚みの分の床を足す（足元に穴があかないように）
    const lo = Math.min(c, c + out * t);
    addSurf(`${o.room}.floor`, owner.surf.floor, ax ? floorGeo(a0, lo, a1 - a0, t) : floorGeo(lo, a0, t, a1 - a0), G.floors).userData.floor = true; }
  if (o.type === 'window') {
    const gm = new THREE.MeshStandardMaterial({ color: 0xf2f6f8, emissive: 0xffffff, emissiveIntensity: .6, roughness: .15, transparent: true, opacity: .9 }); glassMats.push(gm);
    obox(a0 + fw, a1 - fw, v0 + fw, v1 - fw, t * .5 - .004, t * .5 + .004, gm);
    for (let k = 1; k < o.panes; k++) { const p = a0 + (a1 - a0) * k / o.panes; obox(p - .015, p + .015, v0 + fw, v1 - fw, t * .5 - .02, t * .5 + .02, fm); }
  }
  if (o.type === 'sliding') {   // 引き戸：壁の面の手前を、壁に沿って動く板
    const sg = o.hinge !== 'end' ? -1 : 1, w = a1 - a0, lh = v1 - v0 - .006, th = .03, dp = o.swing === 'out' ? t + .012 + th / 2 : -.012 - th / 2;
    const pivot = new THREE.Group(), base = (a0 + a1) / 2, pos = c + out * dp; pivot.position.set(ax ? base : pos, 0, ax ? pos : base); G.openings.add(pivot);
    const leaf = new THREE.Mesh(boxGeo(ax ? w + .03 : th, lh, ax ? th : w + .03), mat(o.finish)); leaf.position.y = v0 + .003 + lh / 2; pivot.add(leaf);
    const hm = new THREE.MeshStandardMaterial({ color: 0x3a3d40, roughness: .4, metalness: .6 });
    for (const side of [-1, 1]) { const hd = new THREE.Mesh(new THREE.BoxGeometry(ax ? .03 : .008, .16, ax ? .008 : .03), hm);
      hd.position.set(ax ? -sg * (w / 2 - .07) : side * (th / 2 + .003), 1.0, ax ? side * (th / 2 + .003) : -sg * (w / 2 - .07)); pivot.add(hd); }
    const door = { pivot, t: 0, target: 0, slide: ax ? 'x' : 'z', base, max: sg * (w - .06) }; pivot.userData.door = door; doors.push(door);
  }
  if (o.type === 'door') {
    const start = o.hinge !== 'end', lw = (a1 - a0) - 2 * fw - .004, lh = (v1 - v0) - fw - .008, th = .036, sg = start ? 1 : -1;
    const pivot = new THREE.Group(), hinge = start ? a0 + fw + .002 : a1 - fw - .002, mid = c + out * t / 2;
    pivot.position.set(ax ? hinge : mid, 0, ax ? mid : hinge); G.openings.add(pivot);
    const leaf = new THREE.Mesh(boxGeo(ax ? lw : th, lh, ax ? th : lw), mat(o.finish)); leaf.position.set(ax ? sg * lw / 2 : 0, v0 + .004 + lh / 2, ax ? 0 : sg * lw / 2); pivot.add(leaf);
    const hm = new THREE.MeshStandardMaterial({ color: 0x3a3d40, roughness: .4, metalness: .6 });
    for (const side of [-1, 1]) { const hd = new THREE.Mesh(new THREE.BoxGeometry(ax ? .12 : .02, .022, ax ? .02 : .12), hm);
      hd.position.set(ax ? sg * (lw - .09) : side * (th / 2 + .01), 1.0, ax ? side * (th / 2 + .01) : sg * (lw - .09)); pivot.add(hd); }
    const max = (ax ? 1 : -1) * out * sg * (o.swing === 'out' ? -1 : 1) * 1.55;
    const door = { pivot, t: 0, target: 0, max }; pivot.userData.door = door; doors.push(door);
  }
}

const placeDoor = d => { if (d.slide) d.pivot.position[d.slide] = d.base + d.max * d.t; else d.pivot.rotation.y = d.max * d.t; };

// ───────── 物（箱） ─────────
for (const o of P.objects) {
  const [x, y, w, d] = o.box.map(mm), [z0, z1] = o.z.map(mm);
  const m = addSurf(`obj.${o.id}`, o.finish, boxGeo(w, z1 - z0, d), G.objects); m.position.set(x + w / 2, (z0 + z1) / 2, y + d / 2);
}

// ───────── 照明 ─────────
function kelvin(K) {   // 色温度 → 光の色（近似）
  const t = K / 100; let r, g, b;
  r = t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592);
  g = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492);
  b = t >= 66 ? 255 : t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
  const c = v => Math.min(255, Math.max(0, v)) / 255;
  return new THREE.Color().setRGB(c(r), c(g), c(b), THREE.SRGBColorSpace).lerp(new THREE.Color(1, 1, 1), .55);   // 目は照明の色に慣れるので、色みは控えめにする
}
const hemi = new THREE.HemisphereLight(0xffffff, 0xeeeeee, 2.1), sun = new THREE.DirectionalLight(0xffffff, .7); sun.position.set(3, 6, 4);
const flat = new THREE.AmbientLight(0xffffff, 0);
scene.add(hemi, sun, flat);
const lamps = [];
for (const l of P.lights) {
  const x = mm(l.at[0]), z = mm(l.at[1]), ceil = mm(l.ceil), col = kelvin(l.kelvin), k = l.lumen / 500;
  const em = new THREE.MeshStandardMaterial({ color: 0xffffff, emissive: col, emissiveIntensity: 1.6 });
  if (l.type === 'downlight') {
    const rim = new THREE.Mesh(new THREE.CircleGeometry(.045, 32), new THREE.MeshStandardMaterial({ color: 0xf2f2f0, roughness: .5 })); rim.rotation.x = Math.PI / 2; rim.position.set(x, ceil - .002, z);
    const disc = new THREE.Mesh(new THREE.CircleGeometry(.03, 32), em); disc.rotation.x = Math.PI / 2; disc.position.set(x, ceil - .003, z); G.lights.add(rim, disc);
    const sp = new THREE.SpotLight(col, 3.2 * k, 0, .62, .7, 1.6); sp.position.set(x, ceil - .02, z); sp.target.position.set(x, 0, z); scene.add(sp, sp.target); lamps.push(sp);
  } else {
    const y = l.type === 'pendant' ? ceil - mm(l.drop) : mm(l.h);
    if (l.type === 'pendant') { const cord = new THREE.Mesh(new THREE.CylinderGeometry(.003, .003, mm(l.drop) - .06, 8), new THREE.MeshStandardMaterial({ color: 0x222222 })); cord.position.set(x, ceil - (mm(l.drop) - .06) / 2, z); G.lights.add(cord); }
    const bulb = new THREE.Mesh(new THREE.SphereGeometry(.06, 24, 16), em); bulb.position.set(x, y, z); G.lights.add(bulb);
    const pl = new THREE.PointLight(col, 1.3 * k, 0, 1.6); pl.position.set(x, y - .02, z); scene.add(pl); lamps.push(pl);
  }
}
for (const l of lamps) l.userData.base = l.intensity;

// 表示モード：ふつう／夜（照明だけ）／色確認（照明の影響なしで、仕上げの色そのまま）
const mode = { night: false, flat: false };
function applyMode() {
  const f = mode.flat, n = mode.night && !f;
  renderer.toneMapping = f ? THREE.NoToneMapping : THREE.NeutralToneMapping;
  flat.intensity = f ? Math.PI : 0; hemi.intensity = f ? 0 : n ? .16 : 2.1; sun.intensity = f || n ? 0 : .7;
  for (const l of lamps) l.intensity = f ? 0 : l.userData.base * (n ? 1.5 : 1);
  for (const g of glassMats) { g.emissiveIntensity = f ? .3 : n ? .02 : .6; g.color.set(n ? 0x20262c : 0xf2f6f8); }
  scene.background.copy(n ? BG_NIGHT : BG_DAY);
  for (const m of Object.values(MATS)) m.needsUpdate = true;
}

// ───────── 視点 ─────────
// 「全体」は OrbitControls で回す。室内は、立った位置を動かさずに首を振る（yaw：左右、pitch：上下）
const size = bounds.getSize(new THREE.Vector3()), center = bounds.getCenter(new THREE.Vector3()), span = Math.max(size.x, size.z);
const look = { yaw: 0, pitch: 0 }, touch = matchMedia('(pointer: coarse)').matches;
let indoor = false, current = -1, fitK = 1;
const viewButtons = [];
const fit = () => Math.min(2.6, camera.aspect < 1 ? 1 / camera.aspect : 1);   // 縦長の画面では、全体が入るように離れる
const applyLook = () => camera.rotation.set(look.pitch, look.yaw, 0, 'YXZ');
function lookAlong(d) { look.yaw = Math.atan2(-d.x, -d.z); look.pitch = Math.asin(THREE.MathUtils.clamp(d.y, -1, 1)); applyLook(); }
function afterMove() {
  controls.enabled = !indoor; camera.updateProjectionMatrix(); if (!indoor) controls.update();
  viewButtons.forEach((b, k) => b.classList.toggle('on', k - 1 === current));
  hint.textContent = indoor ? (touch ? 'なぞる：見回す ／ 床を2回タップ：そこへ移動 ／ ドアをタップ：開け閉め' : 'ドラッグ：見回す ／ 床をダブルクリック：そこへ移動 ／ 矢印キー：歩く ／ ドアをクリック：開け閉め ／ ホイール：画角')
    : (touch ? 'なぞる：回す ／ 2本指：拡大 ／ 床を2回タップ：そこに立つ' : 'ドラッグ：回す ／ ホイール：拡大 ／ 床をダブルクリック：そこに立つ');
}
function setView(i) {
  current = i; indoor = i >= 0;
  if (i < 0) { fitK = fit(); camera.fov = 45; controls.target.set(center.x, 0, center.z);
    camera.position.set(span * .35, size.y + span * 1.15, span * .95).multiplyScalar(fitK).add(controls.target); camera.up.set(0, 1, 0); }
  else { const v = P.views[i], p = V(mm(v.from[0]), mm(v.from[2]), mm(v.from[1])), q = V(mm(v.to[0]), mm(v.to[2]), mm(v.to[1]));
    camera.fov = v.fov; camera.position.copy(p); doors.forEach(d => { d.target = v.open ? 1 : 0; }); q.sub(p); if (q.lengthSq() < 1e-8) q.set(0, 0, -1); lookAlong(q.normalize()); }
  afterMove();
}
function standAt(p) {   // 床の点に立つ（今見ている向きのまま）
  if (!indoor) { const dir = camera.getWorldDirection(new THREE.Vector3()); dir.y = 0; if (dir.lengthSq() < 1e-6) dir.set(0, 0, -1); lookAlong(dir.normalize()); camera.fov = 70; }
  indoor = true; current = -2; camera.position.set(p.x, mm(P.eye), p.z); afterMove();
}

// ───────── 案の切り替え ─────────
const chosen = P.variants.map(() => 0), optButtons = [];
function setVariant(gi, oi) {
  chosen[gi] = oi;
  // 全部の面をいったん標準に戻してから、各グループで選ばれている案を上から順に当てる（同じ面を2つのグループが変えていても、表示が食い違わない）
  for (const g of P.variants) for (const op of g.options) for (const key of Object.keys(op.set)) if (SURF[key]) setSurf(key, SURF[key].base);
  P.variants.forEach((g, k) => { for (const [key, fin] of Object.entries(g.options[chosen[k]].set)) setSurf(key, fin); });
  (optButtons[gi] || []).forEach((b, k) => b.classList.toggle('on', k === oi));
}

// ───────── 画像の保存 ─────────
function download(url, name) { const a = $('a', { href: url, download: name }); document.body.append(a); a.click(); a.remove(); }
const safe = s => s.replace(/[\\/:*?"<>|\s]+/g, '_');
function savePng() { renderer.render(scene, camera); download(el.toDataURL('image/png'), safe(`${P.name}_${P.variants.map((g, i) => g.options[chosen[i]].name).join('_') || '画像'}`) + '.png'); }
function saveCompare(gi) {   // 今の視点のまま、案を横に並べた1枚の画像を作る
  const g = P.variants[gi], src = el, tw = Math.min(900, src.width), th = Math.round(tw * src.height / src.width), bar = 44, keep = chosen[gi];
  const c = $('canvas', { width: tw * g.options.length + 8 * (g.options.length - 1), height: th + bar }), x = c.getContext('2d');
  x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.font = '600 20px "Hiragino Sans","Yu Gothic UI","Noto Sans JP",sans-serif'; x.textBaseline = 'middle';
  g.options.forEach((op, k) => { setVariant(gi, k); renderer.render(scene, camera); const ox = k * (tw + 8); x.drawImage(src, ox, bar, tw, th); x.fillStyle = '#1f2933'; x.fillText(`${g.name}：${op.name}`, ox + 10, bar / 2, tw - 20); });
  setVariant(gi, keep); download(c.toDataURL('image/png'), safe(`${P.name}_比較_${g.name}`) + '.png');
}

// ───────── 操作パネル ─────────
const panel = document.getElementById('panel'), hint = document.getElementById('hint');
panel.append($('h1', { textContent: P.name }));
if (P.note) panel.append($('p', { className: 'note', textContent: P.note }));
panel.append($('h2', { textContent: '視点' }));
{ const grid = $('div', { className: 'grid' });
  [['全体', -1], ...P.views.map((v, i) => [v.name, i])].forEach(([name, i]) => { const b = $('button', { textContent: name, onclick: () => { setView(i); closePanel(); } }); viewButtons.push(b); grid.append(b); });
  panel.append(grid); }
if (P.variants.length) { panel.append($('h2', { textContent: '仕上げの案' }));
  P.variants.forEach((g, gi) => { const opts = $('div', { className: 'opts' }); optButtons[gi] = g.options.map((op, oi) => { const b = $('button', { textContent: op.name, onclick: () => { setVariant(gi, oi); closePanel(); } }); opts.append(b); return b; });
    panel.append($('div', { className: 'group' }, $('div', { className: 'gname' }, $('span', { textContent: g.name }), $('button', { textContent: '並べて保存', title: '今の視点で、案を横に並べた画像を保存', onclick: () => saveCompare(gi) })), opts)); }); }
const modeBoxes = {}, modeRow = (key, label) => { const cb = $('input', { type: 'checkbox', onchange: () => { mode[key] = cb.checked; applyMode(); } }); modeBoxes[key] = cb; return $('label', { className: 'chk' }, cb, label); };
panel.append($('h2', { textContent: '表示' }), modeRow('night', '夜（照明だけ）'));
panel.append($('button', { className: 'wide', textContent: 'この画面を画像で保存', onclick: savePng }));

// 作る人用：図面との照合と、project.yaml に書く数字を調べる道具
const planBox = document.getElementById('plan'), planPos = $('div', { className: 'pos', textContent: '図の上にマウスを置くと、その場所の座標（mm）が出ます' });
planBox.innerHTML = P.plan; const svg = planBox.querySelector('svg');
planBox.prepend($('div', { className: 'bar' }, $('b', { textContent: '平面図（上が北）' }), $('span', { textContent: '赤：ドア・引き戸　青：窓　灰：扉なしの開口　黄：照明　緑：視点　茶：物　番号は openings の順番　橙の点線と ?：確かでない寸法がある所' }), $('button', { textContent: '閉じる', onclick: () => planBox.classList.remove('open') })), planPos);
svg.addEventListener('pointermove', e => { const pt = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse()), x = Math.round(pt.x / 10) * 10, y = Math.round(pt.y / 10) * 10;
  const r = P.rooms.find(r => x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.d);
  planPos.textContent = `図面全体で x=${x}, y=${y}` + (r ? ` ／ ${r.name}（room: ${r.id}）の左上の角から x=${Math.round(x - r.x)}, y=${Math.round(y - r.y)} ／ 壁まで 北${Math.round(y - r.y)}・東${Math.round(r.x + r.w - x)}・南${Math.round(r.y + r.d - y)}・西${Math.round(x - r.x)}` : ' ／ 部屋の外'); });
const viewOut = $('textarea', { readOnly: true, rows: 3, className: 'copy', placeholder: '室内に立ってから押すと、今の立ち位置と向きが、project.yaml の views に貼れる形で出ます' });
function copyView() {
  if (!indoor) { viewOut.value = '先に、床をダブルクリックして室内に立ってください（または視点のボタンを押してください）。'; return; }
  const d = camera.getWorldDirection(new THREE.Vector3()), p = camera.position, r10 = v => Math.round(v * 100) * 10;
  viewOut.value = `  - { name: 新しい視点, from: [${r10(p.x)}, ${r10(p.z)}, ${r10(p.y)}], to: [${r10(p.x + d.x)}, ${r10(p.z + d.z)}, ${r10(p.y + d.y)}], fov: ${Math.round(camera.fov)} }`;
  viewOut.select(); if (navigator.clipboard) navigator.clipboard.writeText(viewOut.value).catch(() => {});
}
const U = P.unsure || [], unsureBox = $('details', { className: 'unsure' }, $('summary', { textContent: `確かでない寸法：${U.length} 件` }),
  $('p', { textContent: U.length ? '現場や図面で確かめる所です。確かめた値を project.yaml に書いて ? を消すと、ここから消えます。' : '? を付けた値も、書いていない寸法もありません。' }),
  $('ul', {}, ...(P.unsure_groups || []).map(g => $('li', {}, $('b', { textContent: g.where }), $('ul', {}, ...g.items.map(it => $('li', { textContent: it })))))));
panel.append($('details', { className: 'maker' }, $('summary', { textContent: '作る人用（確認の道具）' + (U.length ? `・確かでない寸法 ${U.length} 件` : '') }), unsureBox,
  $('button', { className: 'wide', textContent: '平面図で確かめる', onclick: () => { planBox.classList.add('open'); closePanel(); } }),
  $('button', { className: 'wide', textContent: '今の立ち位置を視点としてコピー', onclick: copyView }), viewOut,
  modeRow('flat', '色の確認（照明の影響なし）')));
panel.append($('h2', { textContent: '仕上げ' }));
for (const f of Object.values(P.finishes)) { const sw = $('div', { className: 'sw' }); sw.style.background = f.image ? `url(${f.image}) center/cover` : f.color;
  panel.append($('div', { className: 'fin' }, sw, $('div', {}, $('b', { textContent: f.name }), $('span', { textContent: [f.memo, f.image ? `見本の平均色 ${f.avg}` : f.color].filter(Boolean).join(' ／ ') })))); }
panel.append($('p', { className: 'foot', textContent: `interior-viewer v${P.version} ／ 3D の表示に three.js（MIT License）を使っています` }));
const menu = document.getElementById('menu');
function closePanel() { panel.classList.remove('open'); menu.textContent = 'メニュー'; }
menu.onclick = () => { menu.textContent = panel.classList.toggle('open') ? '閉じる' : 'メニュー'; };

// ───────── マウス・タッチ・キーの操作 ─────────
const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(); let drag = null, lastTap = null;
const pick = ev => { const r = el.getBoundingClientRect(); ndc.set((ev.clientX - r.left) / r.width * 2 - 1, -(ev.clientY - r.top) / r.height * 2 + 1); ray.setFromCamera(ndc, camera);
  return ray.intersectObjects([G.floors, G.walls, G.objects, G.openings], true)[0]; };   // いちばん手前に当たった物だけを見る（壁の向こうの床やドアには反応しない）
function tap(ev) {
  const now = performance.now(), dbl = lastTap && now - lastTap.t < 350 && Math.hypot(ev.clientX - lastTap.x, ev.clientY - lastTap.y) < 30;
  lastTap = dbl ? null : { t: now, x: ev.clientX, y: ev.clientY };
  const h = pick(ev); if (!h) return;
  let door = null; for (let n = h.object; n && !door; n = n.parent) door = n.userData.door;
  if (door) door.target = door.target ? 0 : 1;
  else if (dbl && h.object.userData.floor) standAt(h.point);
}
el.addEventListener('pointerdown', e => { closePanel(); if (!e.isPrimary) { drag = null; return; }
  drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: false }; if (indoor) el.setPointerCapture(e.pointerId); });
el.addEventListener('pointermove', e => { if (!drag || !e.isPrimary) return;
  if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) > 6) drag.moved = true;
  if (indoor && drag.moved) { const k = THREE.MathUtils.degToRad(camera.fov) / el.clientHeight;   // つかんだ景色が指についてくる速さ
    look.yaw += (e.clientX - drag.x) * k; look.pitch = THREE.MathUtils.clamp(look.pitch + (e.clientY - drag.y) * k, -1.45, 1.45); }
  drag.x = e.clientX; drag.y = e.clientY; });
el.addEventListener('pointerup', e => { const d = drag; drag = null; if (d && e.isPrimary && !d.moved) tap(e); });
el.addEventListener('pointercancel', () => { drag = null; });
el.addEventListener('wheel', e => { if (!indoor) return; e.preventDefault(); camera.fov = Math.min(95, Math.max(30, camera.fov + Math.sign(e.deltaY) * 3)); camera.updateProjectionMatrix(); }, { passive: false });
const keys = new Set();
addEventListener('keydown', e => { if (['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].includes(e.key) && !/^(INPUT|BUTTON|SELECT|TEXTAREA)$/.test(e.target.tagName || '')) { keys.add(e.key); e.preventDefault(); } });
addEventListener('keyup', e => keys.delete(e.key));
addEventListener('blur', () => { keys.clear(); drag = null; });   // 別の窓に移ったら、歩き続けないように止める

// ───────── 描画 ─────────
function resize() { const w = Math.max(1, stage.clientWidth), h = Math.max(1, stage.clientHeight); renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
  if (!indoor) { const k = fit(); camera.position.sub(controls.target).multiplyScalar(k / fitK).add(controls.target); fitK = k; } }   // 画面の形が変わったら、全体が入る距離に合わせ直す
new ResizeObserver(resize).observe(stage); resize();
const clock = new THREE.Clock();
function frame() {
  const dt = Math.min(clock.getDelta(), .1);
  if (indoor && keys.size) { const f = camera.getWorldDirection(new THREE.Vector3()); f.y = 0; f.normalize(); const s = new THREE.Vector3(-f.z, 0, f.x), mv = new THREE.Vector3();
    if (keys.has('ArrowUp')) mv.add(f); if (keys.has('ArrowDown')) mv.sub(f); if (keys.has('ArrowRight')) mv.add(s); if (keys.has('ArrowLeft')) mv.sub(s);
    mv.multiplyScalar(1.4 * dt); camera.position.add(mv); }
  for (const d of doors) { d.t += (d.target - d.t) * Math.min(1, dt * 7); placeDoor(d); }
  if (indoor) applyLook(); else controls.update();
  const above = camera.position.y > minCeil - .01; G.ceilings.visible = !above; G.lights.visible = !above;
  renderer.render(scene, camera);
  requestAnimationFrame(frame);
}
P.variants.forEach((_, gi) => setVariant(gi, 0));
applyMode(); setView(-1); if (!pending) ready = true; frame();
if (loading) loading.remove();

// 外から操作するための入口（tools/shot.py などが使う）
function viewIndex(n) { const i = typeof n === 'number' ? n : n === '全体' ? -1 : P.views.findIndex(v => v.name === n);
  if (!Number.isInteger(i) || i < -1 || i >= P.views.length || (i < 0 && n !== '全体' && n !== -1)) throw new Error(`視点が見つかりません: ${n}（使える名前: 全体, ${P.views.map(v => v.name).join(', ')}）`); return i; }
window.viewer = { get ready() { return ready; }, project: P, setView: n => setView(viewIndex(n)),
  setVariant: (g, o) => { const gi = P.variants.findIndex(v => v.name === g); if (gi < 0) throw new Error(`案のグループが見つかりません: ${g}（使える名前: ${P.variants.map(v => v.name).join(', ')}）`);
    const oi = P.variants[gi].options.findIndex(v => v.name === o); if (oi < 0) throw new Error(`案が見つかりません: ${g} = ${o}（使える名前: ${P.variants[gi].options.map(v => v.name).join(', ')}）`); setVariant(gi, oi); },
  setMode: m => { for (const k of ['night', 'flat']) if (k in m) { mode[k] = !!m[k]; modeBoxes[k].checked = mode[k]; } applyMode(); },
  openDoors: (on = true) => doors.forEach(d => { d.target = d.t = on ? 1 : 0; placeDoor(d); }),
  render: () => { if (indoor) applyLook(); else controls.update(); renderer.render(scene, camera); } };
