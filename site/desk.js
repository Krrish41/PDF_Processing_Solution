// A desk at night with a stack of pages. A strip of light reads them, and headings come loose and fly to the outline.
// Sheets are measured in hundredths of a point: a letter page is 6.12 wide and 7.92 high, its middle is 0, 0.
import {
  BoxGeometry, CanvasTexture, CustomBlending, DoubleSide, Group, LinearFilter, LinearMipmapLinearFilter, Matrix4, Mesh,
  OneFactor, OneMinusSrcAlphaFactor, PerspectiveCamera, PlaneGeometry, Quaternion, Raycaster, Scene, ShaderMaterial,
  Vector2, Vector3, Vector4, WebGLRenderer,
} from "./vendor/three.min.js";

const EYE = 30; // distance of the camera
const VIEW = 2 * EYE * Math.tan((15 * Math.PI) / 180); // height of the picture at distance 0
const MARKS = 24; // headings that can be marked on one sheet
const WIDE = 1024; // from here on the text stands beside the sheet
const LEAF = 0.011; // thickness of a sheet in the stack

const clamp = (value) => Math.min(1, Math.max(0, value));
const mix = (from, to, share) => from + (to - from) * share;
const settle = (share) => 1 - (1 - share) ** 4; // starts fast, ends slowly
const swing = (share) => (share < 0.5 ? 4 * share ** 3 : 1 - (2 - 2 * share) ** 3 / 2);
const same = (share) => share;

const PAPER_SHAPE = `
  uniform vec2 uSize;
  uniform float uCurl, uWave, uTime;
  varying vec2 vUv;
  varying vec3 vWorld, vNormal, vSide;
  varying float vY, vHigh;
  void main() {
    vUv = uv;
    vHigh = position.z;
    vSide = normal;
    vec3 place = vec3(position.xy * uSize, position.z);
    float up = position.y + 0.5;
    place.z += uCurl * up * up * uSize.y * 0.3;
    float phase = position.x * 6.0 - uTime * 11.0;
    place.z += uWave * sin(phase) * 0.14;
    vec3 bent = normalize(vec3(-uWave * cos(phase) * 0.84 / uSize.x, -uCurl * up * 0.6, 1.0));
    vec4 world = modelMatrix * vec4(place, 1.0);
    vWorld = world.xyz;
    vNormal = normalize(mat3(modelMatrix) * (abs(normal.z) > 0.5 ? bent : normal));
    vY = place.y;
    gl_Position = projectionMatrix * viewMatrix * world;
  }`;

const PAPER_COLOR = `
  uniform sampler2D uMap;
  uniform vec4 uCell, uCrop;
  uniform vec2 uSize;
  uniform float uRead, uYellow, uGlow, uOpacity, uLit, uSteps;
  uniform vec3 uStrip, uAlong;
  uniform float uPower;
  uniform vec4 uMarks[${MARKS}];
  uniform vec3 uMarked[${MARKS}]; // how much ink, how high the heading floats, how much of it is cut out
  uniform int uCount;
  varying vec2 vUv;
  varying vec3 vWorld, vNormal, vSide;
  varying float vY, vHigh;
  const vec3 INK = vec3(1.0, 0.83, 0.2);
  float box(vec2 at, vec4 edges, float soft) {
    vec2 low = smoothstep(edges.xy - soft, edges.xy + soft, at);
    vec2 high = 1.0 - smoothstep(edges.zw - soft, edges.zw + soft, at);
    return low.x * low.y * high.x * high.y;
  }
  void main() {
    vec2 at = uCrop.xy + vec2(vUv.x, 1.0 - vUv.y) * uCrop.zw;
    vec2 cell = uCell.xy + at * uCell.zw;
    vec3 paper = texture2D(uMap, cell).rgb;
    if (abs(vSide.z) < 0.5) {
      float step_ = vHigh * uSteps; // the sides show one layer for each difference
      paper = vec3(0.84 - 0.62 * smoothstep(0.045, 0.02, abs(step_ - floor(step_ + 0.5))) * step(0.5, step_) * step(step_, uSteps - 0.5));
    }
    paper = mix(vec3(0.055, 0.08, 0.12), vec3(1.0, 0.985, 0.95), paper);
    float shadow = 0.0;
    float ink = uYellow;
    float gone = 0.0;
    for (int i = 0; i < ${MARKS}; i++) {
      if (i >= uCount) break;
      float lift = uMarked[i].y;
      float inside = box(at, uMarks[i], 0.0008);
      ink = max(ink, uMarked[i].x * inside);
      gone = max(gone, uMarked[i].z * inside);
      shadow = max(shadow, uMarked[i].z * inside * 0.4 * (1.0 - box(at - vec2(0.003, 0.004), uMarks[i], 0.002)));
      shadow = max(shadow, min(1.0, lift * 3.0) * 0.55 * box(at - vec2(0.012, 0.016) * lift, uMarks[i], 0.004 + 0.016 * lift));
    }
    paper = mix(paper, vec3(0.74, 0.72, 0.68), gone) * mix(vec3(1.0), INK, ink);
    vec3 off = vWorld - uStrip;
    float apart = length(off - uAlong * dot(off, uAlong));
    float strip = uPower / (1.0 + 2.6 * apart * apart);
    float facing = 0.62 + 0.38 * abs(dot(normalize(vNormal), normalize(vec3(-0.35, 0.5, 0.8))));
    float seen = mix(0.085, 1.0, smoothstep(uRead - 0.15, uRead + 0.5, vY));
    vec3 light = facing * seen * uLit * vec3(0.95, 0.97, 1.0) * (1.0 - shadow) + strip * vec3(1.0, 0.92, 0.76) * (1.0 - 0.6 * shadow);
    vec3 color = paper * min(light, vec3(1.08, 1.05, 0.98)) + paper * uGlow * vec3(1.0, 0.8, 0.3) * 0.5; // more light would burn the letters away
    gl_FragColor = vec4(min(color, vec3(1.0)), uOpacity);
  }`;

const GLOW_SHAPE = `
  varying vec2 vAt;
  void main() { vAt = position.xy * 2.0; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

const FLOOR_COLOR = `
  uniform vec2 uSheet;
  uniform float uDepth, uPower, uStripY;
  uniform vec2 uFloor;
  varying vec2 vAt;
  void main() {
    vec2 at = vAt * uFloor * 0.5;
    vec2 out_ = max(abs(at - vec2(0.25, -0.3)) - uSheet * 0.5, 0.0);
    float shadow = 0.62 * exp(-length(out_) * 1.15);
    vec2 bar = vec2(max(abs(at.x) - uSheet.x * 0.5, 0.0), at.y - uStripY);
    float light = uPower * 0.3 / (1.0 + 1.1 * dot(bar, bar)) * smoothstep(1.0, 0.55, length(vAt));
    gl_FragColor = vec4(vec3(1.0, 0.86, 0.62) * light, max(shadow, light * 0.5) * smoothstep(1.0, 0.7, length(vAt)));
  }`;

const HALO_COLOR = `
  uniform float uPower;
  varying vec2 vAt;
  void main() {
    float along = smoothstep(1.0, 0.72, abs(vAt.x));
    float core = exp(-abs(vAt.y) * 46.0) * 1.5;
    float halo = exp(-abs(vAt.y) * 7.0) * 0.32;
    float light = (core + halo * smoothstep(1.0, 0.3, abs(vAt.x))) * along * uPower;
    gl_FragColor = vec4(vec3(1.0, 0.94, 0.8) * light, min(1.0, light * 0.6));
  }`;

const sheetForm = new PlaneGeometry(1, 1, 20, 28);
const stripForm = new PlaneGeometry(1, 1, 28, 1);
const blockForm = new BoxGeometry(1, 1, 1).translate(0, 0, 0.5);
const flatForm = new PlaneGeometry(1, 1);

export class Desk {
  /** `place` is the element that keeps room for the sheet, `still` shows everything without motion. */
  constructor(canvas, place, still) {
    this.canvas = canvas;
    this.place = place;
    this.still = still;
    this.renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "high-performance" });
    if (this.isSoftware()) this.still = true;
    this.scene = new Scene();
    this.camera = new PerspectiveCamera(30, 1, 12, 60);
    this.camera.position.z = EYE;
    this.group = new Group();
    this.scene.add(this.group);
    this.light = { uStrip: { value: new Vector3() }, uAlong: { value: new Vector3(1, 0, 0) }, uPower: { value: 0 }, uTime: { value: 0 } };
    this.stripAt = { y: 5, z: 1.1, power: 0 };
    this.size = [6.12, 7.92];
    this.leaves = 0;
    this.spare = []; // pieces of paper that can be used again
    this.tweens = new Set();
    this.flights = new Set();
    this.raised = []; // the headings that float above the resting sheet
    this.blocks = []; // the lines of the relief
    this.relief = 0;
    this.pointer = { x: 0, y: 0 };
    this.tilt = { x: 0, y: 0 };
    this.zoom = { now: 0, to: 0 };
    this.run = 0;
    this.detail = 1; // share of the full resolution
    this.pace = 0;
    this.visible = true;
    this.build();
    this.resize();
    new ResizeObserver(() => this.resize()).observe(canvas);
    new ResizeObserver(() => this.wake()).observe(place);
    document.addEventListener("visibilitychange", () => this.wake());
    new IntersectionObserver(([entry]) => {
      this.visible = entry.isIntersecting;
      this.wake();
    }).observe(canvas);
  }

  /** True if the processor draws in place of a graphics card. A scene in motion would freeze the page then. */
  isSoftware() {
    const gl = this.renderer.getContext();
    const about = gl.getExtension("WEBGL_debug_renderer_info");
    return /swiftshader|llvmpipe|basic render/i.test(gl.getParameter(about ? about.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
  }

  /** True if this computer draws the scene fast enough for motion. The time between frames would not tell: a busy browser delays single ones. */
  isFast() {
    const gl = this.renderer.getContext();
    const times = [0, 1, 2, 3].map(() => {
      const start = performance.now();
      this.renderer.render(this.scene, this.camera);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4)); // waits until the drawing is done
      return performance.now() - start;
    });
    return Math.min(...times.slice(1)) < 80; // the first one builds the shaders
  }

  build() {
    this.floor = this.glow(FLOOR_COLOR, { uSheet: { value: new Vector2(...this.size) }, uStripY: { value: 0 }, uFloor: { value: new Vector2(26, 22) } });
    this.floor.scale.set(26, 22, 1);
    this.halo = this.glow(HALO_COLOR, {});
    this.halo.scale.set(8, 5, 1);
    this.stack = this.paper(blockForm, null);
    this.sheet = this.paper(sheetForm, null);
    this.group.add(this.floor, this.stack, this.sheet, this.halo);
    this.floor.visible = this.stack.visible = this.sheet.visible = false;
  }

  glow(fragmentShader, uniforms) {
    return new Mesh(flatForm, new ShaderMaterial({
      uniforms: { ...uniforms, uPower: this.light.uPower },
      vertexShader: GLOW_SHAPE,
      fragmentShader,
      transparent: true,
      depthWrite: false,
      blending: CustomBlending,
      blendSrc: OneFactor,
      blendDst: OneMinusSrcAlphaFactor,
    }));
  }

  /** A piece of paper that shows `crop` of a picture, both given as left, top, width and height from 0 to 1. */
  paper(form, picture, crop = [0, 0, 1, 1]) {
    const used = this.spare.pop();
    if (used) {
      used.geometry = form;
      used.position.set(0, 0, 0);
      used.rotation.set(0, 0, 0);
      used.scale.setScalar(1);
      used.renderOrder = 0;
      used.visible = true;
      used.tell({ uMap: picture?.texture ?? null, uCurl: 0, uWave: 0, uRead: -99, uYellow: 0, uGlow: 0, uOpacity: 1, uLit: 1.02, uSteps: 1, uCount: 0 });
      const { uCell, uCrop, uSize } = used.material.uniforms;
      uCell.value.set(...(picture?.cell ?? [0, 0, 1, 1]));
      uCrop.value.set(...crop);
      uSize.value.set(this.size[0] * crop[2], this.size[1] * crop[3]);
      return used;
    }
    const material = new ShaderMaterial({
      uniforms: {
        ...this.light,
        uMap: { value: picture?.texture ?? null },
        uCell: { value: new Vector4(...(picture?.cell ?? [0, 0, 1, 1])) },
        uCrop: { value: new Vector4(...crop) },
        uSize: { value: new Vector2(this.size[0] * crop[2], this.size[1] * crop[3]) },
        uCurl: { value: 0 }, uWave: { value: 0 }, uRead: { value: -99 }, uYellow: { value: 0 },
        uGlow: { value: 0 }, uOpacity: { value: 1 }, uLit: { value: 1.02 }, uSteps: { value: 1 }, uCount: { value: 0 },
        uMarks: { value: Array.from({ length: MARKS }, () => new Vector4()) },
        uMarked: { value: Array.from({ length: MARKS }, () => new Vector3()) },
      },
      vertexShader: PAPER_SHAPE,
      fragmentShader: PAPER_COLOR,
      side: DoubleSide,
      transparent: true,
    });
    const mesh = new Mesh(form, material);
    mesh.frustumCulled = false;
    mesh.tell = (values) => {
      for (const [name, value] of Object.entries(values)) material.uniforms[name].value = value;
    };
    return mesh;
  }

  /** Make a picture usable for paper(). Keeps the pages of one large picture in one texture. */
  picture({ source, cell = [0, 0, 1, 1] }) {
    this.textures ??= new WeakMap();
    let texture = this.textures.get(source);
    if (!texture) {
      texture = new CanvasTexture(source);
      texture.flipY = false; // the shader counts from the top, and a bitmap can only be used as it is
      const alone = cell[2] === 1;
      texture.generateMipmaps = alone;
      texture.minFilter = alone ? LinearMipmapLinearFilter : LinearFilter;
      texture.anisotropy = alone ? 8 : 1;
      this.textures.set(source, texture);
      this.renderer.initTexture(texture);
    }
    return { texture, cell };
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    this.renderer.setSize(width, height, false);
    this.sharpness(this.detail);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.wake();
  }

  // Time

  wake() {
    if (this.frame || !this.visible || document.hidden) return;
    this.last = performance.now();
    this.frame = requestAnimationFrame((now) => this.tick(now));
  }

  tick(now) {
    this.frame = null;
    if (!this.visible) return;
    if (now - this.last < 7) { // 120 pictures in a second are enough, also on faster screens
      this.frame = requestAnimationFrame((next) => this.tick(next));
      return;
    }
    const passed = Math.min(0.1, Math.max(0.001, (now - this.last) / 1000));
    this.last = now;
    this.slowDown(passed);
    this.sharpness(this.detail);
    this.light.uTime.value = (now / 1000) % 1000;
    for (const tween of this.tweens) tween(passed);
    const moving = this.pose(passed);
    this.shine();
    const view = this.flights.size ? this.canvas.getBoundingClientRect() : null;
    for (const flight of this.flights) this.fly(flight, passed, view);
    this.renderer.render(this.scene, this.camera);
    for (const flight of this.flights) if (flight.arrived) this.land(flight); // only now, so that the layout is read once
    if (moving || this.tweens.size || this.flights.size) {
      this.frame = requestAnimationFrame((next) => this.tick(next));
    } else if (this.detail < 1) { // the picture that stays is a sharp one
      this.sharpness(1);
      this.renderer.render(this.scene, this.camera);
    }
  }

  /** Draw fewer pixels if the graphics can't keep up. */
  slowDown(passed) {
    if (passed > 0.09) return; // a covered window or a busy computer, not slow graphics
    this.pace += (passed - this.pace) * 0.06;
    if (this.pace < 0.03 || this.detail < 0.5) return;
    this.detail *= 0.75;
    this.pace = 0;
  }

  sharpness(share) {
    const ratio = Math.min(devicePixelRatio, 1.5) * share;
    if (this.renderer.getPixelRatio() !== ratio) this.renderer.setPixelRatio(ratio);
  }

  /** Call `step` with a share from 0 to 1 until `seconds` have passed. What an older show has started stops with it. */
  tween(seconds, step, ease = settle) {
    const { run } = this;
    return new Promise((resolve) => {
      let time = 0;
      const tween = (passed) => {
        if (run !== this.run) return this.tweens.delete(tween);
        time += passed;
        const share = seconds ? clamp(time / seconds) : 1;
        step(ease(share));
        if (share === 1) {
          this.tweens.delete(tween);
          resolve();
        }
      };
      this.tweens.add(tween);
      this.wake();
    });
  }

  wait(seconds) {
    return this.tween(seconds, () => {}, same);
  }

  // Place

  /** Where the sheet lies: middle and height on the screen, and its turn. */
  target() {
    const view = this.canvas.getBoundingClientRect();
    const box = this.place.getBoundingClientRect();
    const height = Math.min(box.height, (0.94 * box.width * this.size[1]) / this.size[0]); // it is wider in front
    const rest = {
      x: box.left - view.left + box.width / 2, y: box.top - view.top + box.height / 2, height,
      turnX: -0.42, turnY: 0.2, turnZ: 0.07,
    };
    const lying = {
      x: view.width * (view.width >= WIDE ? 0.7 : 0.54), y: view.height * (view.width >= WIDE ? 0.56 : 0.71),
      height: view.width >= WIDE ? Math.min(view.height * 0.86, view.width * 0.56) : view.width * 1.05, turnX: -0.88, turnY: 0, turnZ: -0.46,
    };
    const share = swing(clamp(this.relief / 0.6));
    return Object.fromEntries(Object.keys(rest).map((key) => [key, mix(rest[key], lying[key], share)]));
  }

  pose(passed) {
    const follow = 1 - Math.exp(-passed * 7);
    const wanted = this.still ? { x: 0, y: 0 } : this.pointer;
    this.tilt.x += (wanted.x - this.tilt.x) * follow;
    this.tilt.y += (wanted.y - this.tilt.y) * follow;
    this.zoom.now += (this.zoom.to - this.zoom.now) * (this.still ? 1 : follow);
    const { now: near } = this.zoom;
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const unit = VIEW / height;
    const to = this.target();
    const group = this.group;
    const scale = ((to.height * unit) / this.size[1]) * mix(1, 1.9, near);
    group.scale.setScalar(scale);
    group.position.set(
      (to.x - width / 2) * unit - near * this.tilt.x * this.size[0] * scale * 0.42,
      (height / 2 - to.y) * unit + near * this.tilt.y * this.size[1] * scale * 0.42,
      0,
    );
    const loose = 1 - near * 0.9;
    group.rotation.set((to.turnX + this.tilt.y * 0.12) * loose, (to.turnY + this.tilt.x * 0.2) * loose, to.turnZ * loose);
    group.updateMatrixWorld();
    const depth = this.leaves * LEAF;
    this.stack.position.z = -depth - 0.012;
    this.stack.scale.set(1, 1, Math.max(0.001, depth));
    this.floor.position.z = -depth - 0.03;
    return Math.abs(wanted.x - this.tilt.x) + Math.abs(wanted.y - this.tilt.y) + Math.abs(this.zoom.to - near) > 0.002;
  }

  shine() {
    const { y, z, power } = this.stripAt;
    this.halo.position.set(0, y, z);
    this.halo.visible = power > 0.01;
    this.light.uPower.value = power;
    this.light.uStrip.value.set(0, y, z).applyMatrix4(this.group.matrixWorld);
    this.light.uAlong.value.set(1, 0, 0).applyQuaternion(this.group.quaternion);
    this.floor.material.uniforms.uStripY.value = y;
  }

  /** Middle and size of a box, given in points from the top left corner of the page. */
  onSheet([left, top, right, bottom]) {
    const [width, height] = this.size;
    return {
      x: (left + right) / 200 - width / 2, y: height / 2 - (top + bottom) / 200, width: (right - left) / 100, height: (bottom - top) / 100,
      crop: [left / 100 / width, top / 100 / height, (right - left) / 100 / width, (bottom - top) / 100 / height],
    };
  }

  // Sheets

  /** Put a page on the stack. Its headings are marked at once, or only when the light has passed. */
  lay(page, picture, { read = true, marked = true } = {}) {
    if (page.size) this.size = page.size;
    this.page = page;
    this.shownPicture = picture;
    const { width, height } = { width: this.size[0], height: this.size[1] };
    this.floor.visible = this.sheet.visible = this.stack.visible = true;
    this.sheet.position.set(0, 0, 0);
    this.sheet.rotation.set(0, 0, 0);
    this.sheet.tell({ uMap: picture.texture, uRead: read ? -99 : 99, uCurl: 0, uOpacity: 1 });
    this.sheet.material.uniforms.uCell.value.set(...picture.cell);
    this.sheet.material.uniforms.uSize.value.set(width, height);
    this.stack.material.uniforms.uSize.value.set(width, height);
    this.stack.material.uniforms.uMap.value = picture.texture;
    this.stack.material.uniforms.uLit.value = 0.55;
    this.floor.material.uniforms.uSheet.value.set(width, height);
    this.mark(this.sheet, page, marked ? 1 : 0);
    this.wake();
  }

  mark(sheet, page, ink) {
    const { uMarks, uMarked, uCount } = sheet.material.uniforms;
    uCount.value = Math.min(MARKS, page.headings.length);
    page.headings.slice(0, MARKS).forEach(({ box }, index) => {
      const [left, top, width, height] = this.onSheet(box).crop;
      uMarks.value[index].set(left, top, left + width, top + height);
      uMarked.value[index].set(ink, 0, 0);
    });
  }

  /** Take the sheet away upwards. A copy of it flies, so that the next one can lie down at once. */
  async lift(seconds) {
    const leaving = this.paper(sheetForm, { texture: this.sheet.material.uniforms.uMap.value, cell: this.sheet.material.uniforms.uCell.value.toArray() });
    this.sheet.material.uniforms.uMarks.value.forEach((mark, index) => leaving.material.uniforms.uMarks.value[index].copy(mark));
    this.sheet.material.uniforms.uMarked.value.forEach((mark, index) => leaving.material.uniforms.uMarked.value[index].set(mark.x, 0, mark.z));
    leaving.material.uniforms.uCount.value = this.sheet.material.uniforms.uCount.value;
    this.group.add(leaving);
    this.leaving ??= new Set();
    this.leaving.add(leaving);
    const side = Math.random() * 0.2 - 0.04; // rather to the left, the outline is on the right
    await this.tween(seconds, (share) => {
      leaving.position.set(-side * 8 * share, 13.5 * share, 0.03 + 3.4 * Math.sin(share * 2.2));
      leaving.rotation.set(0.5 * share, 0, side * share);
      leaving.tell({ uCurl: 0.9 * Math.sin(Math.PI * Math.min(1, share * 1.3)) });
    }, (share) => share * share * (1.6 - 0.6 * share));
    this.drop(leaving);
    this.leaving.delete(leaving);
  }

  drop(mesh) {
    mesh.removeFromParent();
    this.spare.push(mesh);
  }

  clear() {
    this.run++;
    this.tweens.clear();
    for (const flight of this.flights) this.drop(flight.mesh);
    this.flights.clear();
    for (const sheet of this.leaving ?? []) this.drop(sheet);
    this.leaving?.clear();
    this.lower();
  }

  lower() {
    for (const { mesh } of this.raised) this.drop(mesh);
    this.raised = [];
  }

  // Headings

  /** Cut a heading out of the page and send it to `landing()`, a box on the screen. */
  release(heading, order, { landing, landed }, haste) {
    const place = this.onSheet(heading.box);
    const mesh = this.paper(stripForm, this.shownPicture, place.crop);
    mesh.tell({ uYellow: 1, uGlow: 1 });
    mesh.renderOrder = 2;
    this.scene.add(mesh);
    if (order < MARKS) this.sheet.material.uniforms.uMarked.value[order].z = 1;
    this.flights.add({ mesh, place, order, sheet: this.page, landing, landed, time: 0, rise: mix(0.5, 0.16, haste), travel: mix(0.95, 0.6, haste) });
    this.wake();
  }

  land(flight) {
    this.flights.delete(flight);
    this.drop(flight.mesh);
    flight.landed();
  }

  fly(flight, passed, view) {
    const { mesh, place, rise, travel } = flight;
    flight.time += passed;
    const up = settle(clamp(flight.time / rise));
    const away = clamp((flight.time - rise) / travel);
    const share = swing(away);
    const from = new Vector3(place.x, place.y, 0.03 + up * 1.15).applyMatrix4(this.group.matrixWorld);
    const size = this.group.scale.x;
    if (this.page === flight.sheet && flight.order < MARKS) this.sheet.material.uniforms.uMarked.value[flight.order].y = up * (1 - away);
    const box = away > 0 ? flight.landing() : null;
    if (box) {
      const depth = 3;
      const unit = (VIEW / view.height) * ((EYE - depth) / EYE);
      const small = Math.min((box.width * unit) / place.width, (box.height * unit) / place.height);
      const width = place.width * small;
      const to = new Vector3(
        (box.left - view.left - view.width / 2) * unit + width / 2,
        (view.height / 2 - (box.top - view.top) - box.height / 2) * unit,
        depth,
      );
      const over = new Vector3().lerpVectors(from, to, 0.42).add(new Vector3(0, 0.9, 4.2));
      const first = new Vector3().lerpVectors(from, over, share);
      mesh.position.lerpVectors(first, new Vector3().lerpVectors(over, to, share), share);
      mesh.quaternion.slerpQuaternions(this.group.quaternion, new Quaternion(), settle(share));
      mesh.scale.setScalar(mix(size, small, share));
    } else {
      mesh.position.copy(from);
      mesh.quaternion.copy(this.group.quaternion);
      mesh.scale.setScalar(size);
    }
    mesh.tell({ uWave: Math.sin(Math.PI * share) * 0.9, uGlow: mix(1, 0.7, share), uOpacity: 1 - clamp((away - 0.93) / 0.07) });
    flight.arrived = away === 1;
  }

  /** Read a document: one sheet slowly, the others faster and faster. */
  async play({ pages, opening, picture, landing, landed, turned }) {
    this.clear();
    const { run } = this;
    const others = pages.filter((page) => page !== opening);
    const goal = (heading) => ({ landing: () => landing(heading), landed: () => landed(heading) });
    this.leaves = pages.length;
    this.lay(opening, this.picture(await picture(opening.number)), { read: false, marked: false });
    if (run !== this.run) return false;
    this.pose(1);
    this.stripAt.power = 1;
    this.shine();
    this.fast ??= this.isFast();
    this.stripAt.power = 0;
    if (!this.fast) {
      this.still = true;
      return true;
    }
    turned(opening.number);

    let coming = others.length ? picture(others[0].number) : null;
    const { stripAt } = this;
    const [, height] = this.size;
    const waiting = opening.headings.map((heading, order) => ({ heading, order, y: this.onSheet(heading.box).y }));
    this.tween(0.3, (share) => { stripAt.power = share * 1.15; });
    await this.tween(2, (share) => {
      stripAt.y = mix(height / 2 + 0.6, -height / 2 - 0.4, share);
      this.sheet.tell({ uRead: stripAt.y });
      while (waiting.length && waiting[0].y > stripAt.y) {
        const { heading, order } = waiting.shift();
        this.release(heading, order, goal(heading), 0);
      }
    }, (share) => mix(share, swing(share), 0.35));
    this.sheet.tell({ uRead: -99 });
    await this.wait(0.55);

    // The light stays where it is now and the pages run through it. A light that jumps this fast would flash.
    this.tween(0.8, (share) => { stripAt.y = mix(-height / 2 - 0.4, 0.4, share); }, swing);
    for (const [index, page] of others.entries()) {
      const ready = this.picture(await coming);
      if (run !== this.run) return false;
      coming = others[index + 1] && picture(others[index + 1].number);
      const haste = clamp(Math.min(index / 9, (others.length - 1 - index) / 4));
      this.lift(mix(0.95, 0.5, haste));
      this.leaves = others.length - index;
      this.lay(page, ready, { marked: false });
      turned(page.number);
      page.headings.forEach((heading, order) => this.release(heading, order, goal(heading), haste));
      await this.wait(mix(0.55, 0.115, haste));
    }
    await this.wait(0.9);
    this.tween(1.4, (share) => { stripAt.power = mix(1.15, 0.3, share); stripAt.y = mix(0.4, height / 2 + 0.7, share); }, swing);
    return run === this.run;
  }

  /** A document is being read: the light goes up and down an empty sheet until the next scene. */
  async search() {
    this.clear();
    if (this.sheet.visible && !this.still) this.lift(0.7);
    if (!this.empty) {
      this.empty = document.createElement("canvas");
      this.empty.width = this.empty.height = 4;
      const context = this.empty.getContext("2d");
      context.fillStyle = "#fff";
      context.fillRect(0, 0, 4, 4);
    }
    this.leaves = 1;
    this.lay({ headings: [], size: this.size }, this.picture({ source: this.empty }));
    const { run, stripAt } = this;
    const end = this.size[1] / 2 + 0.5;
    if (this.still) {
      stripAt.y = end;
      stripAt.power = 0.3;
      return;
    }
    const power = stripAt.power;
    this.tween(0.4, (share) => { stripAt.power = mix(power, 1, share); });
    const from = stripAt.y;
    await this.tween(0.8, (share) => { stripAt.y = mix(from, end, share); }, swing);
    for (let side = -1; run === this.run; side = -side) {
      await this.tween(1.5, (share) => { stripAt.y = mix(-side, side, share) * end; }, swing);
    }
  }

  /** Let a page rest on the desk, with its headings floating above it. */
  async show(page, ready, { from = "top", leaves = 4 } = {}) {
    this.clear();
    const { run } = this;
    const picture = this.picture(ready);
    if (this.page && this.sheet.visible && !this.still && from) this.lift(0.7);
    this.leaves = leaves;
    this.lay(page, picture, { marked: false });
    this.stripAt.power = Math.max(this.stripAt.power, 0.3);
    this.stripAt.y = this.size[1] / 2 + 0.7;
    this.raised = page.headings.map((heading, order) => {
      const place = this.onSheet(heading.box);
      const mesh = this.paper(stripForm, picture, place.crop);
      mesh.tell({ uYellow: 1, uGlow: 0.12 });
      mesh.position.set(place.x, place.y, 0.02);
      this.group.add(mesh);
      return { mesh, place, heading, order, now: 0 };
    });
    this.lifted = null;
    await this.tween(this.still ? 0 : 0.8, (share) => this.float(share));
    return run === this.run;
  }

  /** Replace the picture of the resting page by a sharper one. */
  sharpen(ready) {
    const picture = this.picture(ready);
    this.shownPicture = picture;
    for (const mesh of [this.sheet, ...this.raised.map(({ mesh }) => mesh), ...this.blocks.map(({ mesh }) => mesh)]) {
      mesh.tell({ uMap: picture.texture });
      mesh.material.uniforms.uCell.value.set(...picture.cell);
    }
    this.wake();
  }

  float(share = 1) {
    for (const strip of this.raised) {
      const height = (strip.heading === this.lifted ? 0.62 : 0.16) * share * (1 - clamp(this.relief * 6));
      strip.now = height;
      strip.mesh.position.z = 0.02 + height;
      strip.mesh.visible = this.relief < 0.17;
      strip.mesh.tell({ uGlow: strip.heading === this.lifted ? 0.5 : 0.12 });
      if (strip.order < MARKS) this.sheet.material.uniforms.uMarked.value[strip.order].set(0, height, strip.mesh.visible ? 1 : 0);
    }
  }

  /** Raise one heading of the resting page higher than the others. */
  raise(heading) {
    if (heading === this.lifted || !this.raised.length) return;
    this.lifted = heading;
    const before = this.raised.map(({ now }) => now);
    this.tween(this.still ? 0 : 0.35, (share) => {
      this.raised.forEach((strip, index) => {
        const height = mix(before[index], (strip.heading === this.lifted ? 0.62 : 0.16) * (1 - clamp(this.relief * 6)), share);
        strip.now = height;
        strip.mesh.position.z = 0.02 + height;
        strip.mesh.tell({ uGlow: strip.heading === this.lifted ? 0.5 : 0.12 });
        if (strip.order < MARKS) this.sheet.material.uniforms.uMarked.value[strip.order].y = height;
      });
    });
  }

  // Relief

  /** Lines of the resting page as blocks. Each one is as high as the number of its differences. */
  setLines(lines) {
    for (const { mesh } of this.blocks) this.drop(mesh);
    this.blocks = lines.map((line) => {
      const place = this.onSheet(line.box);
      const mesh = this.paper(blockForm, this.shownPicture, place.crop);
      mesh.material.uniforms.uSize.value.set(1, 1);
      mesh.tell({ uSteps: line.steps.length });
      mesh.scale.set(place.width, place.height * 0.86, 0.001); // neighbouring lines must not touch
      mesh.position.set(place.x, place.y, 0.01);
      mesh.visible = false;
      this.group.add(mesh);
      return { mesh, place, line };
    });
  }

  /** 0: the sheet rests. 1: it lies flat and its lines stand as high as they stand out. */
  setRelief(wanted) {
    const share = this.still ? Math.round(wanted) : wanted;
    if (share === this.relief) return;
    this.relief = share;
    for (const { mesh, place, line } of this.blocks) {
      const late = 0.45 + 0.17 * (0.5 - place.y / this.size[1]);
      const grown = settle(clamp((share - late) / 0.38));
      mesh.visible = grown > 0.001 && line.steps.length > 0;
      mesh.scale.z = Math.max(0.001, grown * line.steps.length * 0.36);
      mesh.tell({ uYellow: line.heading ? clamp((share - 0.74) / 0.12) : 0 });
    }
    if (this.blocks.length && share > 0.17) {
      this.mark(this.sheet, { headings: this.blocks.filter(({ line }) => line.steps.length).map(({ line }) => line) }, 0);
      const grown = clamp((share - 0.5) * 8);
      for (const mark of this.sheet.material.uniforms.uMarked.value) mark.z = grown;
    } else if (this.page) {
      this.mark(this.sheet, this.page, 0);
      this.float();
    }
    for (const { mesh } of this.raised) mesh.visible = share < 0.17;
    this.wake();
  }

  // Pointer

  /** Remember where the pointer is, and return what lies under it: a point on the page, or null. */
  point(clientX, clientY) {
    const view = this.canvas.getBoundingClientRect();
    this.pointer = { x: clamp((clientX - view.left) / view.width) * 2 - 1, y: clamp((clientY - view.top) / view.height) * 2 - 1 };
    this.wake();
    if (!this.sheet.visible) return null;
    this.rays ??= new Raycaster();
    this.rays.setFromCamera(new Vector2(this.pointer.x, -this.pointer.y), this.camera);
    const back = new Matrix4().copy(this.group.matrixWorld).invert();
    const from = this.rays.ray.origin.clone().applyMatrix4(back);
    const along = this.rays.ray.direction.clone().transformDirection(back);
    const [width, height] = this.size;
    const reach = -from.z / along.z;
    const x = from.x + along.x * reach + width / 2;
    const y = height / 2 - (from.y + along.y * reach);
    return x >= 0 && x <= width && y >= 0 && y <= height ? [x * 100, y * 100] : null;
  }

  /** The line of the relief under the pointer. */
  lineAt(clientX, clientY) {
    const at = this.point(clientX, clientY);
    const [hit] = this.rays?.intersectObjects(this.blocks.map(({ mesh }) => mesh).filter((mesh) => mesh.visible), false) ?? [];
    const block = hit
      ? this.blocks.find(({ mesh }) => mesh === hit.object)
      : at && this.blocks.find(({ line: { box: [left, top, right, bottom] } }) => at[0] >= left && at[0] <= right && at[1] >= top - 2 && at[1] <= bottom + 2);
    for (const { mesh } of this.blocks) mesh.tell({ uGlow: mesh === block?.mesh ? 0.6 : 0 });
    return block?.line ?? null;
  }

  setZoom(near) {
    this.zoom.to = near ? 1 : 0;
    this.wake();
  }
}
