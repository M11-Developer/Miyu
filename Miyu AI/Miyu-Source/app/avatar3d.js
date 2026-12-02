// Miyu 3D — real-time character stage (three.js).
// The model (public/assets/miyu.glb) is generated procedurally in Blender by tools/blender/build_miyu.py:
// rigged, skinned, with expression shape keys and 13 animation clips. Everything here runs locally.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const MODEL_URL = './assets/miyu.glb';
const OUTLINE = 0x3a2a33;
const PALETTES = {
  rose: { cardigan: '#f4b4c1', ribbon: '#ef86a2' },
  lilac: { cardigan: '#c9b6e6', ribbon: '#a98be0' },
  peach: { cardigan: '#f6c6a8', ribbon: '#f09a6a' },
};
const LIGHTS = {
  room: { key: 0xfff1e2, keyI: 2.0, sky: 0xffffff, ground: 0xf4d8cd, hemiI: 0.9, fill: 0xffe1ea, fillI: 0.5, rim: 0xffc4d2, rimI: 0.3 },
  garden: { key: 0xd6dcff, keyI: 1.9, sky: 0xc6ceff, ground: 0x7a7fa8, hemiI: 0.85, fill: 0xb9c6ff, fillI: 0.6, rim: 0xa9bcff, rimI: 0.7 },
  studio: { key: 0xfff6f9, keyI: 2.0, sky: 0xffffff, ground: 0xf3d5e0, hemiI: 0.95, fill: 0xffd9e6, fillI: 0.5, rim: 0xffd2e2, rimI: 0.4 },
};
const NO_OUTLINE = new Set(['eye_white', 'iris', 'pupil', 'lash', 'brow', 'mouth_line', 'mouth_in', 'tongue', 'blush', 'Material_0']);
// expression presets: [group, key, weight]
const EXPR = {
  neutral: [],
  happy: [['eyes', 'Happy', 1], ['mouth', 'Smile', 0.7], ['mouth', 'Open', 0.25], ['brows', 'Up', 0.4]],
  pat: [['eyes', 'Happy', 1], ['mouth', 'Smile', 1], ['mouth', 'Open', 0.12], ['brows', 'Up', 0.3]],
  cheer: [['eyes', 'Happy', 1], ['mouth', 'Open', 0.85], ['mouth', 'Smile', 0.6], ['brows', 'Up', 0.8]],
  dance: [['mouth', 'Open', 0.45], ['mouth', 'Smile', 0.9], ['brows', 'Up', 0.5]],
  rest: [['eyes', 'Blink', 1], ['mouth', 'Smile', 0.3]],
  sleep: [['eyes', 'Blink', 1], ['mouth', 'Smile', 0.15]],
  sad: [['eyes', 'LookDown', 0.8], ['brows', 'Sad', 1], ['mouth', 'Frown', 1]],
  think: [['eyes', 'LookUp', 0.6], ['eyes', 'LookRight', 0.5], ['brows', 'Up', 0.6], ['mouth', 'Round', 0.2]],
  surprise: [['eyes', 'Wide', 1], ['brows', 'Up', 1], ['mouth', 'Round', 0.9], ['mouth', 'Open', 0.35]],
  focus: [['eyes', 'LookDown', 0.3], ['mouth', 'Smile', 0.25]],
  hold: [['mouth', 'Open', 0.45], ['mouth', 'Smile', 0.8], ['brows', 'Up', 0.5], ['eyes', 'Wide', 0.25]],
  talk: [['brows', 'Up', 0.25], ['mouth', 'Smile', 0.45]],
};
const REACTION = {
  hello: ['Hello', 'happy'], pat: ['Pat', 'pat'], cheer: ['Cheer', 'cheer'], dance: ['Dance', 'dance'], rest: ['Rest', 'rest'], hold: ['Hold', 'hold'],
  sad: ['Sad', 'sad'], sleep: ['Sleep', 'sleep'], think: ['Think', 'think'], surprise: ['Surprise', 'surprise'], focus: ['Focus', 'focus'],
};
const ONE_SHOT = new Set(['Hello', 'Pat', 'Cheer', 'Surprise', 'Sad', 'Think', 'Focus']);
const SPRING = { back: [7, 0.22, 0.32], side: [8, 0.18, 0.32], bang: [16, 0.06, 0.42], ear: [22, 0.0, 0.25] };

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const damp = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));

export class MiyuAvatar3D {
  constructor(canvas, options = {}) {
    this.canvas = canvas;
    this.options = { motion: 0.65, zoom: 1.88, animate: true, tracking: true, reduced: false, palette: 'rose', scene: 'room', modelUrl: MODEL_URL, ...options };
    this.mode = '3d';
    this.pointer = { x: 0, y: 0 }; this.look = { x: 0, y: 0 }; this.focus = { x: 0, y: 0 };
    this.speaking = false; this.speechLevel = 0; this.mouthLevel = 0; this.typing = false; this.toyEmoji = null;
    this.loaded = false; this.visible = true; this.lastFrame = 0; this.timer = new THREE.Timer(); this.timer.connect(document);
    this.expression = 'neutral'; this.action = ''; this.idleAt = performance.now();
    this.blinkAt = performance.now() + 2400; this.blinkStart = -1; this.twitchAt = performance.now() + 5000; this.twitch = null;
    this.smileAt = performance.now() + 7000; this.smileUntil = 0;
    this.yaw = 0; this.yawTarget = 0; this.dragging = false; this.yawReturnAt = 0;
    this.morph = { eyes: [], brows: [], mouth: [] };
    this.expr = {}; this.exprTarget = {};
    this.onPat = null; this.onWake = null;
    this.disposed = false;
    this.ready = this.init();
  }

  async init() {
    const renderer = this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, alpha: true, antialias: true, powerPreference: 'high-performance' });
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(20, 1, 0.05, 30);
    this.hemi = new THREE.HemisphereLight(0xffffff, 0xf4d8cd, 0.9);
    this.key = new THREE.DirectionalLight(0xfff1e2, 2.0); this.key.position.set(-1.4, 2.2, 3.2);
    this.fill = new THREE.DirectionalLight(0xffe1ea, 0.5); this.fill.position.set(2.2, 0.6, 1.5);
    this.scene.add(this.hemi, this.key, this.fill);
    this.rimColor = { value: new THREE.Color(0xffc4d2) }; this.rimPower = { value: 0.3 };
    this.gradient = new THREE.DataTexture(new Uint8Array([150, 150, 172, 232, 255]), 5, 1, THREE.RedFormat);
    this.gradient.minFilter = this.gradient.magFilter = THREE.NearestFilter; this.gradient.needsUpdate = true;

    const gltf = await new GLTFLoader().loadAsync(this.options.modelUrl);
    if (this.disposed) return this;
    this.gltf = gltf;
    const model = this.model = gltf.scene;
    this.scene.add(model);
    this.outlineMaterial = this.makeOutlineMaterial();
    this.materials = {};
    const meshes = [];
    model.traverse(o => { if (o.isMesh) meshes.push(o); });
    for (const mesh of meshes) {
      const name = mesh.material?.name || '';
      mesh.material = this.toon(name, mesh.material, mesh.geometry);
      mesh.frustumCulled = false;
      const dict = mesh.morphTargetDictionary;
      if (dict) {
        if ('Blink' in dict) this.morph.eyes.push(mesh);
        if ('Sad' in dict && 'Angry' in dict) this.morph.brows.push(mesh);
        if ('Open' in dict && 'Smile' in dict) this.morph.mouth.push(mesh);
      }
      if (!NO_OUTLINE.has(name)) {
        const outline = new THREE.SkinnedMesh(mesh.geometry, this.outlineMaterial);
        outline.bind(mesh.skeleton, mesh.bindMatrix);
        outline.frustumCulled = false; outline.name = mesh.name + '_outline';
        if (mesh.morphTargetInfluences) { outline.updateMorphTargets(); outline.morphTargetInfluences = mesh.morphTargetInfluences; }
        mesh.parent.add(outline);
      }
    }
    this.bones = {};
    model.traverse(o => { if (o.isBone) this.bones[o.name] = o; });
    this.mixer = new THREE.AnimationMixer(model);
    this.actions = {};
    for (const clip of gltf.animations) this.actions[clip.name] = this.mixer.clipAction(clip);
    this.mixer.addEventListener('finished', e => {
      if (e.action !== this.current || !this.currentOnce) return;
      const finished = this.onceName; this.currentOnce = false; this.onceName = '';
      if (finished === 'Sleep') { this.current = e.action; this.setExpression('sleep'); return; }
      this.play(this.autoIdle ? 'Rest' : 'Idle', 0.45);
      if (!this.autoIdle) this.setExpression('neutral');
    });
    model.updateMatrixWorld(true);
    this.box = new THREE.Box3().setFromObject(model, true);
    this.buildSprings();
    // soft contact shadow
    const shadowTex = (() => {
      const c = document.createElement('canvas'); c.width = c.height = 128; const g = c.getContext('2d');
      const grad = g.createRadialGradient(64, 64, 4, 64, 64, 62); grad.addColorStop(0, 'rgba(60,40,50,0.42)'); grad.addColorStop(1, 'rgba(60,40,50,0)');
      g.fillStyle = grad; g.fillRect(0, 0, 128, 128); return new THREE.CanvasTexture(c);
    })();
    this.shadow = new THREE.Mesh(new THREE.PlaneGeometry(0.62, 0.42), new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, depthWrite: false }));
    this.shadow.rotation.x = -Math.PI / 2; this.shadow.position.set(0, this.box.min.y + 0.004, 0.01); this.shadow.renderOrder = -1;
    this.scene.add(this.shadow);
    // toy prop
    this.toy = new THREE.Sprite(new THREE.SpriteMaterial({ transparent: true, depthTest: false, opacity: 0 }));
    this.toy.scale.set(0.16, 0.16, 1); this.toy.visible = false; this.toy.renderOrder = 10;
    this.scene.add(this.toy); this.toyAlpha = 0;
    if (this.toyEmoji) { const emoji = this.toyEmoji; this.toyEmoji = null; this.setToy(emoji); }
    this.play('Idle', 0);
    this.setScene(this.options.scene); this.setPalette(this.options.palette);
    this.bindEvents();
    this.loaded = true;
    this.resize();
    this.frame = this.frame.bind(this); this.raf = requestAnimationFrame(this.frame);
    return this;
  }

  toon(name, source, geometry) {
    if (this.materials[name]) return this.materials[name];
    const m = new THREE.MeshToonMaterial({
      name, color: source?.color ? source.color.clone() : new THREE.Color(0xffffff),
      map: source?.map || null, alphaMap: source?.alphaMap || null,
      vertexColors: !!geometry?.attributes?.color, gradientMap: this.gradient,
      side: source?.side ?? THREE.DoubleSide, transparent: !!source?.transparent,
      opacity: source?.opacity ?? 1, alphaTest: source?.alphaTest ?? 0,
    });
    if (name === 'blush') { m.transparent = true; m.opacity = 0.5; m.depthWrite = false; }
    if (name === 'skin') m.emissive = new THREE.Color(0xffe1d0).multiplyScalar(0.08);
    const rimColor = this.rimColor, rimPower = this.rimPower;
    m.onBeforeCompile = shader => {
      shader.uniforms.uRimColor = rimColor; shader.uniforms.uRimPower = rimPower;
      shader.fragmentShader = shader.fragmentShader
        .replace('#include <common>', '#include <common>\nuniform vec3 uRimColor;\nuniform float uRimPower;')
        .replace('#include <opaque_fragment>', 'float miyuRim = pow(1.0 - saturate(dot(normalize(normal), normalize(vViewPosition))), 3.0);\noutgoingLight += uRimColor * miyuRim * uRimPower;\n#include <opaque_fragment>');
    };
    m.customProgramCacheKey = () => 'miyu-toon';
    this.materials[name] = m;
    return m;
  }

  makeOutlineMaterial() {
    const m = new THREE.MeshBasicMaterial({ color: OUTLINE, side: THREE.BackSide });
    const thickness = this.outlineThickness = { value: 0.003 };
    m.onBeforeCompile = shader => {
      shader.uniforms.uOutline = thickness;
      shader.vertexShader = 'uniform float uOutline;\n' + shader.vertexShader.replace('#include <begin_vertex>', '#include <begin_vertex>\ntransformed += normalize(normal) * uOutline;');
    };
    m.customProgramCacheKey = () => 'miyu-outline';
    return m;
  }

  // ---------------------------------------------------------------- hair / ear physics
  buildSprings() {
    this.chains = [];
    const isSpring = n => n.startsWith('spring_') || n.startsWith('ear_');
    const roots = [];
    for (const name in this.bones) { const b = this.bones[name]; if (isSpring(name) && !(b.parent && isSpring(b.parent.name))) roots.push(b); }
    for (const root of roots) {
      const bones = [root]; let cur = root;
      while (true) { const next = cur.children.find(c => c.isBone && isSpring(c.name)); if (!next) break; bones.push(next); cur = next; }
      const kind = root.name.startsWith('ear_') ? 'ear' : (root.name.split('_')[1] || '').replace(/[0-9]+$/, '').replace(/[LR]$/, '');
      const [stiffness, gravity, drag] = SPRING[kind] || SPRING.back;
      const joints = bones.map((bone, i) => ({ bone, length: bones[i + 1] ? bones[i + 1].position.length() : (i > 0 ? bone.position.length() : 0.06), rest: bone.quaternion.clone(), tail: new THREE.Vector3(), prev: new THREE.Vector3(), init: false }));
      this.chains.push({ joints, stiffness, gravity, drag });
    }
  }

  updateSprings(dt) {
    const h = Math.min(dt, 1 / 30);
    const pq = this._pq || (this._pq = new THREE.Quaternion()), q = this._q || (this._q = new THREE.Quaternion()), qi = this._qi || (this._qi = new THREE.Quaternion());
    const head = this._v1 || (this._v1 = new THREE.Vector3()), restTail = this._v2 || (this._v2 = new THREE.Vector3()), next = this._v3 || (this._v3 = new THREE.Vector3());
    const to = this._v4 || (this._v4 = new THREE.Vector3()), restDir = this._v5 || (this._v5 = new THREE.Vector3()), yAxis = this._v6 || (this._v6 = new THREE.Vector3(0, 1, 0));
    for (const chain of this.chains) {
      for (const j of chain.joints) {
        const parent = j.bone.parent;
        parent.updateWorldMatrix(true, false);
        parent.getWorldQuaternion(pq);
        head.copy(j.bone.position).applyMatrix4(parent.matrixWorld);
        j.rest.copy(j.bone.quaternion); // follow the animated pose, then add inertia
        const restQ = pq.clone().multiply(j.rest);
        restTail.copy(yAxis).applyQuaternion(restQ).multiplyScalar(j.length).add(head);
        if (!j.init) { j.tail.copy(restTail); j.prev.copy(restTail); j.init = true; }
        next.copy(j.tail).sub(j.prev).multiplyScalar(1 - chain.drag).add(j.tail);
        next.y -= chain.gravity * h * h;
        next.lerp(restTail, clamp(chain.stiffness * h, 0, 1));
        to.copy(next).sub(head); if (to.lengthSq() < 1e-10) to.copy(restTail).sub(head);
        to.normalize().multiplyScalar(j.length).add(head);
        j.prev.copy(j.tail); j.tail.copy(to);
        qi.copy(pq).invert();
        to.sub(head).normalize().applyQuaternion(qi);
        restDir.copy(yAxis).applyQuaternion(j.rest);
        q.setFromUnitVectors(restDir, to);
        j.bone.quaternion.copy(q).multiply(j.rest);
        j.bone.updateMatrix(); j.bone.matrixWorld.multiplyMatrices(parent.matrixWorld, j.bone.matrix);
      }
    }
  }

  // ---------------------------------------------------------------- animation
  play(name, fade = 0.3) {
    const next = this.actions[name]; if (!next) return;
    if (this.current === next) { if (this.currentOnce) next.reset(); return; }
    const prev = this.current, once = ONE_SHOT.has(name);
    next.reset(); next.setLoop(once ? THREE.LoopOnce : THREE.LoopRepeat, Infinity); next.clampWhenFinished = once;
    next.setEffectiveWeight(1); next.play();
    if (prev && fade > 0) { prev.crossFadeTo(next, fade, false); setTimeout(() => { if (this.current !== prev) prev.stop(); }, fade * 1000 + 60); }
    else if (prev) prev.stop();
    this.current = next; this.currentOnce = once;
    if (once) { this.onceName = name; this.onceStarted = performance.now(); }
    else { this.onceName = ''; this.onceStarted = 0; }
  }

  setExpression(name) {
    this.expression = name;
    const t = this.exprTarget = {};
    for (const [group, key, w] of EXPR[name] || []) t[group + '.' + key] = w;
  }

  react(action) {
    this.idleAt = performance.now(); this.onWake?.(); this.autoIdle = false;
    this.action = action;
    const [clip, expr] = REACTION[action] || [];
    if (clip) this.play(clip, 0.28);
    this.setExpression(expr || 'neutral');
  }

  setSpeaking(on, level = 0) { this.speaking = !!on; this.speechLevel = level; if (on) { this.idleAt = performance.now(); this.autoIdle = false; } }
  setSpeechLevel(level) { this.speechLevel = level; }
  setTyping(on) { this.typing = !!on; if (on) this.idleAt = performance.now(); }

  setToy(emoji) {
    if (!emoji) { this.toyEmoji = null; return; }
    if (emoji === this.toyEmoji && this.toy?.material.map) return;
    this.toyEmoji = emoji;
    if (!this.toy?.material) return;
    const c = document.createElement('canvas'); c.width = c.height = 256; const g = c.getContext('2d');
    g.font = '180px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillText(emoji, 128, 138);
    if (this.toy.material.map) this.toy.material.map.dispose();
    this.toy.material.map = new THREE.CanvasTexture(c); this.toy.material.needsUpdate = true;
  }

  setPalette(name) {
    const p = PALETTES[name] || PALETTES.rose; this.options.palette = name;
    for (const key of ['cardigan', 'ribbon']) if (this.materials[key]) this.materials[key].color.set(p[key]);
  }

  setScene(name) {
    const l = LIGHTS[name] || LIGHTS.room; this.options.scene = name;
    if (!this.key) return;
    this.key.color.set(l.key); this.key.intensity = l.keyI; this.hemi.color.set(l.sky); this.hemi.groundColor.set(l.ground); this.hemi.intensity = l.hemiI;
    this.fill.color.set(l.fill); this.fill.intensity = l.fillI; this.rimColor.value.set(l.rim); this.rimPower.value = l.rimI;
  }

  configure(options) {
    const prevScene = this.options.scene, prevPalette = this.options.palette;
    Object.assign(this.options, options);
    if (this.options.scene !== prevScene) this.setScene(this.options.scene);
    if (this.options.palette !== prevPalette) this.setPalette(this.options.palette);
    if (options.zoom !== undefined) this.resize();
  }

  bindEvents() {
    this.onPointer = e => {
      if (!this.options.tracking || !this.loaded) { this.pointer.x = 0; this.pointer.y = 0; return; }
      const r = this.canvas.getBoundingClientRect(); if (!r.width) return;
      this.pointer.x = clamp((e.clientX - r.left - this.focus.x) / (r.width / 2), -1, 1);
      this.pointer.y = clamp(-(e.clientY - r.top - this.focus.y) / (r.height / 2), -1, 1);
    };
    window.addEventListener('pointermove', this.onPointer, { passive: true });
    this.onVisibility = () => { this.visible = !document.hidden; this.timer.reset(); };
    document.addEventListener('visibilitychange', this.onVisibility);
    let down = null;
    this.canvas.addEventListener('pointerdown', e => { down = { x: e.clientX, y: e.clientY, yaw: this.yawTarget, moved: false }; this.dragging = true; this.canvas.setPointerCapture?.(e.pointerId); });
    this.canvas.addEventListener('pointermove', e => {
      if (!down) return;
      const dx = e.clientX - down.x, dy = e.clientY - down.y;
      if (Math.abs(dx) + Math.abs(dy) > 8) down.moved = true;
      if (down.moved) this.yawTarget = clamp(down.yaw + dx * 0.006, -0.75, 0.75);
    });
    const up = () => {
      if (!down) return;
      const wasClick = !down.moved; down = null; this.dragging = false; this.yawReturnAt = performance.now() + 1800;
      if (wasClick) { this.idleAt = performance.now(); this.onPat?.(); }
    };
    this.canvas.addEventListener('pointerup', up); this.canvas.addEventListener('pointercancel', up);
  }

  resize() {
    if (!this.loaded) return;
    const r = this.canvas.getBoundingClientRect(); const w = Math.max(1, r.width), h = Math.max(1, r.height);
    this.width = w; this.height = h;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(w, h, false);
    const aspect = w / h, cam = this.camera, box = this.box;
    const H = box.max.y - box.min.y, cx = (box.max.x + box.min.x) / 2;
    const zoom = clamp(this.options.zoom || 1.88, 0.6, 3);
    const t = clamp((zoom - 0.95) / 1.35, 0, 1);
    let viewH = H * 1.25 / (1 + 0.95 * t);
    viewH = Math.max(viewH, (box.max.x - box.min.x) * 1.35 / aspect);
    const top = box.max.y + 0.055 * viewH, cy = top - viewH / 2;
    const fx = aspect > 1.25 ? clamp(0.5 + (aspect - 1.25) * 0.2, 0.5, 0.64) : 0.5;
    const camX = cx - (fx - 0.5) * viewH * aspect;
    const d = viewH / (2 * Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)));
    cam.aspect = aspect; cam.position.set(camX, cy + 0.035 * viewH, d); cam.lookAt(camX, cy, 0); cam.updateProjectionMatrix();
    this.focus = { x: fx * w, y: (top - (box.max.y - 0.16 * H)) / viewH * h };
    this.outlineThickness.value = clamp(viewH * 0.0034, 0.0016, 0.0042);
  }

  setMorph(group, key, value) {
    const list = this.morph[group]; if (!list) return;
    for (const mesh of list) { const i = mesh.morphTargetDictionary[key]; if (i !== undefined) mesh.morphTargetInfluences[i] = value; }
  }

  frame() {
    if (this.disposed) return;
    this.raf = requestAnimationFrame(this.frame);
    const now = performance.now();
    this.timer.update(now);
    if (!this.loaded || !this.visible) return;
    if (now - this.lastFrame < 1000 / 62) return;
    const dt = Math.min(this.timer.getDelta(), 0.1); this.lastFrame = now;
    const o = this.options, motion = o.animate && !o.reduced ? o.motion : 0, time = now / 1000, A = this.actions;

    // idle life: drift into rest, then sleep, when nothing happens for a while
    const idle = (now - this.idleAt) / 1000;
    if (!this.speaking) {
      // Recover gracefully if a one-shot is unusually long or the mixer didn't emit finished.
      if (this.currentOnce && this.onceStarted && now - this.onceStarted > 10000) {
        const ended = this.onceName; this.currentOnce = false; this.onceName = ''; this.onceStarted = 0;
        if (ended === 'Sleep') { this.current = A.Sleep; this.setExpression('sleep'); }
        else { this.play(this.autoIdle ? 'Rest' : 'Idle', 0.45); if (!this.autoIdle) this.setExpression('neutral'); }
      }
      if (!this.currentOnce) {
        if (idle > 150 && this.current !== A.Sleep) { this.autoIdle = true; this.play('Sleep', 1.2); this.setExpression('sleep'); }
        else if (idle > 60 && idle <= 150 && (this.current === A.Idle || this.current === A.Talk)) { this.autoIdle = true; this.play('Rest', 1.0); this.setExpression('rest'); }
        else if (idle <= 60 && this.autoIdle && (this.current === A.Rest || this.current === A.Sleep)) { this.play('Idle', 0.8); this.setExpression('neutral'); this.autoIdle = false; }
      }
    }
    if (now > this.smileAt && this.expression === 'neutral' && !this.speaking) { this.smileUntil = now + 1400; this.smileAt = now + 9000 + Math.random() * 9000; }

    this.mixer.timeScale = motion ? 0.45 + 0.55 * motion : 0;
    this.mixer.update(dt);
    const calm = this.current === A.Idle || this.current === A.Rest || this.current === A.Sleep || this.current === A.Talk || (this.currentOnce && (this.onceName === 'Sleep' || this.onceName === 'Rest'));
    if (this.speaking && calm && this.current !== A.Talk) this.play('Talk', 0.35);
    if (!this.speaking && this.current === A.Talk) { this.play(this.autoIdle ? 'Rest' : 'Idle', 0.45); if (this.expression === 'talk') this.setExpression('neutral'); }

    // head look-at + gentle body turn
    const tracking = o.tracking && !o.reduced;
    const side = document.documentElement.dir === 'rtl' ? 1 : -1;
    const tx = tracking ? (this.typing ? side * 0.75 : this.pointer.x) : 0, ty = tracking ? (this.typing ? -0.12 : this.pointer.y) : 0;
    this.look.x = damp(this.look.x, tx, 5, dt); this.look.y = damp(this.look.y, ty, 5, dt);
    if (!this.dragging && this.yawReturnAt && now > this.yawReturnAt) this.yawTarget = damp(this.yawTarget, 0, 3, dt);
    this.yaw = damp(this.yaw, this.yawTarget, 10, dt);
    this.model.rotation.y = this.yaw + this.look.x * 0.07 * motion;
    this.model.updateMatrixWorld(true);
    const head = this.bones.head;
    if (head && motion) {
      const pq = head.parent.getWorldQuaternion(new THREE.Quaternion());
      const world = new THREE.Quaternion().setFromEuler(new THREE.Euler(-this.look.y * 0.16, this.look.x * 0.3, -this.look.x * 0.05, 'YXZ'));
      head.quaternion.premultiply(pq.clone().invert().multiply(world).multiply(pq));
      head.updateMatrix(); head.matrixWorld.multiplyMatrices(head.parent.matrixWorld, head.matrix);
    }
    // ear twitch
    if (this.twitch) {
      const k = (now - this.twitch.t0) / 420;
      if (k >= 1) this.twitch = null;
      else this.twitch.bone.quaternion.multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(0, 0, Math.sin(k * Math.PI * 3) * 0.24 * (1 - k))));
    } else if (now > this.twitchAt && motion) {
      this.twitchAt = now + 5000 + Math.random() * 8000;
      const bone = this.bones[Math.random() < 0.5 ? 'ear_L' : 'ear_R']; if (bone) this.twitch = { bone, t0: now };
    }
    if (motion) this.updateSprings(dt * (0.4 + 0.6 * motion));

    // blinking
    if (now > this.blinkAt) { this.blinkStart = now; this.blinkAt = now + 2400 + Math.random() * 4300; }
    let blink = 0;
    if (this.blinkStart > 0) { const b = (now - this.blinkStart) / 170; blink = b < 0.4 ? b / 0.4 : b < 1 ? 1 - (b - 0.4) / 0.6 : 0; if (b >= 1) this.blinkStart = -1; }

    // expressions
    const T = this.exprTarget, E = this.expr;
    const get = k => { const v = damp(E[k] || 0, T[k] || 0, 11, dt); E[k] = v; return v; };
    const lx = tracking ? this.look.x : 0, ly = tracking ? this.look.y : 0;
    const presetBlink = get('eyes.Blink'), happy = get('eyes.Happy');
    this.setMorph('eyes', 'Blink', Math.max(presetBlink, blink * (1 - happy)));
    this.setMorph('eyes', 'Happy', happy); this.setMorph('eyes', 'Wide', get('eyes.Wide'));
    const lookScale = 1 - happy;
    this.setMorph('eyes', 'LookLeft', Math.max(get('eyes.LookLeft'), clamp(-lx, 0, 1) * 0.9 * lookScale));
    this.setMorph('eyes', 'LookRight', Math.max(get('eyes.LookRight'), clamp(lx, 0, 1) * 0.9 * lookScale));
    this.setMorph('eyes', 'LookUp', Math.max(get('eyes.LookUp'), clamp(ly, 0, 1) * 0.8 * lookScale));
    this.setMorph('eyes', 'LookDown', Math.max(get('eyes.LookDown'), clamp(-ly, 0, 1) * 0.8 * lookScale));
    this.setMorph('brows', 'Up', get('brows.Up')); this.setMorph('brows', 'Sad', get('brows.Sad')); this.setMorph('brows', 'Angry', get('brows.Angry'));
    // mouth: speech drives the visemes
    const level = this.speaking ? Math.max(this.speechLevel, 0.25 + 0.35 * Math.abs(Math.sin(time * 9.1)) + 0.25 * Math.abs(Math.sin(time * 14.7 + 1))) : 0;
    this.mouthLevel = damp(this.mouthLevel, level, 18, dt);
    const m = this.mouthLevel, shape = Math.sin(time * 5.3) * 0.5 + 0.5, smile = Math.max(get('mouth.Smile'), now < this.smileUntil && this.expression === 'neutral' ? 0.45 : 0);
    this.setMorph('mouth', 'Open', Math.max(get('mouth.Open') * (1 - m), m * (0.55 + 0.35 * shape)));
    this.setMorph('mouth', 'Wide', m * 0.55 * (1 - shape));
    this.setMorph('mouth', 'Round', Math.max(get('mouth.Round') * (1 - m), m * 0.45 * (1 - shape)));
    this.setMorph('mouth', 'Smile', smile * (1 - m * 0.6)); this.setMorph('mouth', 'Frown', get('mouth.Frown'));
    if (this.materials.blush) this.materials.blush.opacity = 0.4 + 0.4 * Math.max(happy, smile * 0.5);

    // toy prop floats between her hands while she holds or dances with it
    const toyOn = !!this.toyEmoji && (this.current === A.Hold || this.current === A.Dance);
    this.toyAlpha = damp(this.toyAlpha, toyOn ? 1 : 0, 7, dt);
    this.toy.material.opacity = this.toyAlpha; this.toy.visible = this.toyAlpha > 0.01;
    if (this.toy.visible && this.bones.hand_L && this.bones.hand_R) {
      const a = this.bones.hand_L.getWorldPosition(new THREE.Vector3()), b = this.bones.hand_R.getWorldPosition(new THREE.Vector3());
      this.toy.position.copy(a).add(b).multiplyScalar(0.5); this.toy.position.y += 0.05 + 0.012 * Math.sin(time * 3.2); this.toy.position.z += 0.07;
      this.toy.material.rotation = 0.12 * Math.sin(time * 2.6);
    }
    this.renderer.render(this.scene, this.camera);
  }

  // Render the current pose into an offscreen-size canvas and return it as a PNG data URL.
  capture(W, H, frame) {
    const cam = new THREE.PerspectiveCamera(18, W / H, 0.05, 30), size = this.renderer.getSize(new THREE.Vector2()), ratio = this.renderer.getPixelRatio();
    frame(cam);
    this.renderer.setPixelRatio(1); this.renderer.setSize(W, H, false); this.renderer.setClearColor(0x000000, 0); this.renderer.clear(); this.renderer.render(this.scene, cam);
    const url = this.canvas.toDataURL('image/png');
    this.renderer.setPixelRatio(ratio); this.renderer.setSize(size.x, size.y, false);
    return url;
  }

  // High-resolution portrait with the current expression, composited over the chosen scenery.
  async portrait(sceneName = 'room') {
    const W = 1400, H = 1050, box = this.box, cx = (box.max.x + box.min.x) / 2, viewH = (box.max.y - box.min.y) * 1.08;
    const url = this.capture(W, H, cam => {
      const d = viewH / (2 * Math.tan(THREE.MathUtils.degToRad(9))), x = cx - 0.15 * viewH * (W / H), y = (box.max.y + box.min.y) / 2;
      cam.position.set(x, y + 0.03, d); cam.lookAt(x, y, 0); cam.updateProjectionMatrix();
    });
    const out = document.createElement('canvas'); out.width = W; out.height = H; const c = out.getContext('2d');
    if (sceneName === 'studio') { const g = c.createLinearGradient(0, 0, W, H); g.addColorStop(0, '#fff5eb'); g.addColorStop(1, '#d5c4d5'); c.fillStyle = g; c.fillRect(0, 0, W, H); }
    else {
      const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = sceneName === 'garden' ? '/assets/garden.webp' : '/assets/room.webp'; });
      const s = Math.max(W / img.width, H / img.height); c.drawImage(img, (W - img.width * s) / 2, (H - img.height * s) / 2, img.width * s, img.height * s);
    }
    const layer = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = url; });
    c.drawImage(layer, 0, 0);
    const g = c.createLinearGradient(0, 650, 0, H); g.addColorStop(0, '#f4e9df00'); g.addColorStop(1, sceneName === 'garden' ? '#272d51dd' : '#efe2d5ee'); c.fillStyle = g; c.fillRect(0, 650, W, 400);
    c.fillStyle = sceneName === 'garden' ? '#fff1ea' : '#625447'; c.font = '16px Manrope'; c.fillText('YOUR EVERYDAY COMPANION', 72, 888);
    c.font = '54px Lora, Georgia'; c.fillText('Miyu Hoshino', 70, 960); c.font = '16px Manrope'; c.fillText('A little company. A little magic.', 74, 997);
    return new Promise(resolve => out.toBlob(resolve, 'image/png'));
  }

  // Upper-body look in a given palette (used by the "Make it yours" preview).
  lookPreview(palette) {
    if (!this.loaded) return null;
    const prev = this.options.palette; if (palette) this.setPalette(palette);
    const W = 560, H = 640, box = this.box, cx = (box.max.x + box.min.x) / 2, viewH = (box.max.y - box.min.y) * 0.66;
    const url = this.capture(W, H, cam => {
      const d = viewH / (2 * Math.tan(THREE.MathUtils.degToRad(9))), y = box.max.y + 0.04 * viewH - viewH / 2;
      cam.position.set(cx, y + 0.02, d); cam.lookAt(cx, y, 0); cam.updateProjectionMatrix();
    });
    if (palette) this.setPalette(prev);
    return url;
  }

  dispose() {
    this.disposed = true; cancelAnimationFrame(this.raf);
    window.removeEventListener('pointermove', this.onPointer); document.removeEventListener('visibilitychange', this.onVisibility);
    this.mixer?.stopAllAction();
    this.timer?.dispose();
    this.renderer?.dispose();
  }
}
