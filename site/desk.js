// A desk at night with a stack of pages. A strip of light reads them, and headings come loose and fly to the outline.
// Sheets are measured in hundredths of a point: a letter page is 6.12 wide and 7.92 high, its middle is 0, 0.
import {
  BoxGeometry, CanvasTexture, CustomBlending, DoubleSide, Group, LinearMipmapLinearFilter, Matrix4, Mesh,
  OneFactor, OneMinusSrcAlphaFactor, PerspectiveCamera, PlaneGeometry, Quaternion, Raycaster, Scene, ShaderMaterial,
  Vector2, Vector3, Vector4, WebGLRenderer,
} from "./vendor/three.min.js";

const EYE = 30; // distance of the camera
const VIEW = 2 * EYE * Math.tan((15 * Math.PI) / 180); // height of the picture at distance 0
const MARKS = 24; // headings that can be marked on one sheet
const WIDE = 1024; // from here on the text stands beside the sheet
const LEAF = 0.011; // thickness of a sheet in the stack
const SLANT = [0.2, -0.035]; // a sheet rises with its lower right corner first and becomes straight, or its free end would lie on the headline

// The show, in seconds. All pages have the same pace.
const READ = 1.7; // the light goes over the first page
const PACE = 0.48; // from one page to the next
const TURN = 0.86; // a sheet rolls up and leaves over the upper edge
const RISE = 0.6; // a heading comes loose from its page
const TRAVEL = 1.25; // and floats to the outline
const LANDING = [0.09, 0.22]; // between two headings that arrive beside the sheet, and below it, where all of them take the same way
const AHEAD = 8; // pages whose pictures are on the way before they are needed

const clamp = (value) => Math.min(1, Math.max(0, value));
const mix = (from, to, share) => from + (to - from) * share;
const settle = (share) => 1 - (1 - share) ** 4; // starts fast, ends slowly
const swing = (share) => (share < 0.5 ? 4 * share ** 3 : 1 - (2 - 2 * share) ** 3 / 2);
const same = (share) => share;
const calm = (share) => 0.5 - 0.5 * Math.cos(Math.PI * share);

const PAPER_SHAPE = `
  uniform vec2 uSize;
  uniform float uWave, uTime, uBend;
  uniform vec4 uFold; // where the free end points to, how far along that the fold is, and the radius of the roll
  varying vec2 vUv, vFlat;
  varying vec3 vWorld, vNormal, vSide;
  varying float vY, vHigh;
  void main() {
    vUv = uv;
    vHigh = position.z;
    vSide = normal;
    vec3 place = vec3(position.xy * uSize, position.z);
    vFlat = place.xy;
    float phase = position.x * 5.0 - uTime * 6.0;
    place.z += uWave * sin(phase) * 0.14;
    vec3 bent = normalize(vec3(-uWave * cos(phase) * 0.7 / uSize.x, 0.0, 1.0));
    float past = dot(place.xy, uFold.xy) - uFold.z;
    if (uFold.w > 0.0 && past > 0.0) {
      float angle = min(past / uFold.w, uBend);
      float straight = past - angle * uFold.w;
      place.xy += uFold.xy * (uFold.w * sin(angle) + straight * cos(angle) - past);
      place.z += uFold.w * (1.0 - cos(angle)) + straight * sin(angle);
      bent = vec3(-uFold.xy * sin(angle), cos(angle));
    }
    vec4 world = modelMatrix * vec4(place, 1.0);
    vWorld = world.xyz;
    vNormal = normalize(mat3(modelMatrix) * (abs(normal.z) > 0.5 ? bent : normal));
    vY = place.y;
    gl_Position = projectionMatrix * viewMatrix * world;
  }`;

const PAPER_COLOR = `
  uniform sampler2D uMap;
  uniform vec4 uCrop;
  uniform vec4 uShade; // the roll above this sheet: direction, place and darkness of its shadow
  uniform vec2 uSize;
  uniform float uRead, uYellow, uGlow, uOpacity, uLit, uSteps;
  uniform vec3 uStrip, uAlong;
  uniform float uPower;
  uniform vec4 uMarks[${MARKS}];
  uniform vec3 uMarked[${MARKS}]; // how much ink, how high the heading floats, how much of it is cut out
  uniform int uCount;
  varying vec2 vUv, vFlat;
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
    vec3 paper = texture2D(uMap, at).rgb;
    if (abs(vSide.z) < 0.5) {
      float step_ = vHigh * uSteps; // the sides show one layer for each difference
      paper = vec3(0.84 - 0.62 * smoothstep(0.045, 0.02, abs(step_ - floor(step_ + 0.5))) * step(0.5, step_) * step(step_, uSteps - 0.5));
    }
    paper = mix(vec3(0.055, 0.08, 0.12), vec3(1.0, 0.985, 0.95), paper);
    float shadow = 0.0;
    float ink = uYellow;
    float gone = 0.0;
    if (uShade.w > 0.0) shadow = uShade.w * exp(-max(dot(vFlat, uShade.xy) - uShade.z, 0.0) * 1.3);
    if (!gl_FrontFacing) paper = mix(vec3(0.93, 0.91, 0.86), paper, 0.1); // the back is blank, the print shines through a little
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
    vec3 color = paper * min(light, vec3(1.02, 0.985, 0.98)) + paper * uGlow * vec3(1.0, 0.98, 0.9) * 0.5; // more light would burn the letters away
    gl_FragColor = vec4(color / max(1.0, max(color.r, max(color.g, color.b))), uOpacity); // the same yellow and white as in the outline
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

const sheetForm = new PlaneGeometry(1, 1, 24, 72); // fine enough to roll up
const stripForm = new PlaneGeometry(1, 1, 28, 1);
const blockForm = new BoxGeometry(1, 1, 1).translate(0, 0, 0.5);
const flatForm = new PlaneGeometry(1, 1);

export class Desk {
  /** `place` is the element that keeps room for the sheet, `still` shows everything without motion, `text` stands above the lying sheet on a phone. */
  constructor(canvas, place, still, text) {
    this.canvas = canvas;
    this.place = place;
    this.text = text;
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
    this.leaving = new Set(); // sheets and strips on their way out. They get there, whatever comes next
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
    new ResizeObserver(() => { this.room = null; this.wake(); }).observe(place);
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
    const strips = Array.from({ length: 14 }, () => this.paper(stripForm, null)); // for the headings, so that they are ready when the first one rises
    this.scene.add(...strips);
    const gl = this.renderer.getContext();
    const times = [0, 1, 2, 3].map(() => {
      const start = performance.now();
      this.renderer.render(this.scene, this.camera);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4)); // waits until the drawing is done
      return performance.now() - start;
    });
    for (const strip of strips) this.drop(strip);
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
      used.tell({ uMap: picture, uWave: 0, uRead: -99, uYellow: 0, uGlow: 0, uOpacity: 1, uLit: 1.02, uSteps: 1, uCount: 0 });
      const { uCrop, uSize, uFold, uShade } = used.material.uniforms;
      uFold.value.w = uShade.value.w = 0;
      uCrop.value.set(...crop);
      uSize.value.set(this.size[0] * crop[2], this.size[1] * crop[3]);
      return used;
    }
    const material = new ShaderMaterial({
      uniforms: {
        ...this.light,
        uMap: { value: picture },
        uFold: { value: new Vector4(0, 0, 0, 0) }, uBend: { value: 0 }, uShade: { value: new Vector4(0, 0, 0, 0) },
        uCrop: { value: new Vector4(...crop) },
        uSize: { value: new Vector2(this.size[0] * crop[2], this.size[1] * crop[3]) },
        uWave: { value: 0 }, uRead: { value: -99 }, uYellow: { value: 0 },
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

  /** Make a picture usable for paper(). This sends it to the graphics card. */
  picture({ source }) {
    const texture = new CanvasTexture(source);
    texture.flipY = false; // the shader counts from the top, and a bitmap can only be used as it is
    texture.minFilter = LinearMipmapLinearFilter;
    texture.anisotropy = 8;
    this.renderer.initTexture(texture);
    return texture;
  }

  resize() {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    this.renderer.setSize(width, height, false);
    this.sharpness(this.detail);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.room = null;
    this.wake();
  }

  /** Where the sheet has its place on the canvas. Reading the layout costs time, so it is read four times a second and not for each picture. */
  measure() {
    const now = performance.now();
    if (this.room && now - this.room.at < 250) return this.room;
    const view = this.canvas.getBoundingClientRect();
    const box = this.place.getBoundingClientRect();
    this.room = { at: now, view, left: box.left - view.left, top: box.top - view.top, width: box.width, height: box.height, text: this.text.offsetTop + this.text.offsetHeight };
    return this.room;
  }

  // Time

  /** Draw again. During a picture this only asks for the next one: a second loop beside the first would draw everything twice. */
  wake() {
    this.isAwake = true;
    if (this.frame || !this.visible || document.hidden) return;
    this.last = performance.now();
    this.frame = requestAnimationFrame((now) => this.tick(now));
  }

  tick(now) {
    this.isAwake = false;
    if (!this.visible) {
      this.frame = null;
      return;
    }
    const gap = Math.max(0, now - this.last) / 1000;
    const isCovered = gap > 0.5 && this.gap > 0.5; // such a window gets one picture a second
    const passed = Math.min(gap, isCovered ? 1 : 0.1); // after a pause everything goes on where it was
    this.gap = gap;
    this.last = now;
    this.slowDown(passed);
    this.sharpness(this.detail);
    this.light.uTime.value = (now / 1000) % 1000;
    for (const leave of this.leaving) leave(passed);
    for (const tween of this.tweens) tween(passed);
    const moving = this.pose(passed);
    this.shine();
    for (const flight of this.flights) this.fly(flight, passed);
    this.renderer.render(this.scene, this.camera);
    for (const flight of this.flights) if (flight.arrived) this.land(flight); // only now, so that the layout is read once
    const goesOn = moving || this.isAwake || this.tweens.size || this.flights.size || this.leaving.size;
    this.frame = goesOn ? requestAnimationFrame((next) => this.tick(next)) : null;
    if (!goesOn && this.detail < 1) { // the picture that stays is a sharp one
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

  // Place

  /** Where the sheet lies: middle and height on the screen, and its turn. */
  target() {
    const { view, text, ...box } = this.measure();
    const height = Math.min(box.height, (0.94 * box.width * this.size[1]) / this.size[0]); // it is wider in front
    const rest = {
      x: box.left + box.width / 2, y: box.top + box.height / 2, height,
      turnX: -0.42, turnY: 0.2, turnZ: 0.07,
    };
    const turned = { turnX: -0.88, turnY: 0, turnZ: -0.46 };
    const free = view.height - text;
    const lying = view.width >= WIDE
      ? { x: view.width * 0.7, y: view.height * 0.56, height: Math.min(view.height * 0.86, view.width * 0.56), ...turned }
      : { x: view.width * 0.54, y: text + free * 0.5, height: Math.min(view.width * 1.05, Math.max(free, 200)), ...turned };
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
    const { width, height } = this.measure().view;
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
    this.deep = mix(this.deep ?? this.leaves, this.leaves, follow); // a stack that is put back grows
    const depth = this.deep * LEAF;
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
  onSheet([left, top, right, bottom], [width, height] = this.size) {
    return {
      x: (left + right) / 200 - width / 2, y: height / 2 - (top + bottom) / 200, width: (right - left) / 100, height: (bottom - top) / 100,
      crop: [left / 100 / width, top / 100 / height, (right - left) / 100 / width, (bottom - top) / 100 / height],
    };
  }

  // Sheets

  /** Put a page on the stack, bright or still in the dark. Returns the sheet that lay there. */
  lay(page, picture, read = true) {
    if (page.size) this.size = page.size;
    const before = this.sheet;
    this.page = page;
    this.shownPicture = picture;
    const [width, height] = this.size;
    this.sheet = this.paper(sheetForm, picture);
    this.group.add(this.sheet);
    this.floor.visible = this.stack.visible = true;
    this.sheet.tell({ uRead: read ? -99 : 99 });
    this.stack.material.uniforms.uSize.value.set(width, height);
    this.stack.tell({ uMap: picture, uLit: 0.55 });
    this.floor.material.uniforms.uSheet.value.set(width, height);
    this.mark(this.sheet, page, 0);
    this.wake();
    return before;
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

  /** Roll a sheet up from its lower right corner. 0: it lies flat. 1: it has left over the upper edge. `under` is the sheet below it. */
  roll(sheet, share, under) {
    const { uSize, uFold, uBend } = sheet.material.uniforms;
    const { x: width, y: height } = uSize.value;
    const gone = share * share * (2 - share);
    const aside = mix(...SLANT, settle(gone));
    const along = -Math.sqrt(1 - aside * aside);
    const reach = (width * Math.abs(aside) - height * along) / 2; // from the middle to the corner that rises first
    const radius = mix(0.6, 1.4, gone);
    const fold = mix(reach + 0.05, -reach - 3.2, gone);
    uFold.value.set(aside, along, fold, radius);
    uBend.value = Math.PI * settle(clamp(share / 0.45));
    sheet.position.z = 0.02 + share * 0.05;
    under.material.uniforms.uShade.value.set(aside, along, fold + radius, 0.62 * clamp(share * 6) * clamp((1 - share) * 4));
    return { aside, along, edge: fold + radius };
  }

  /** Let the sheet that lay there before leave. Returns how far it is. */
  turnAway(sheet, time = 0) {
    const leaf = { under: this.sheet };
    const turn = (share) => Object.assign(leaf, this.roll(sheet, share, leaf.under), { share });
    turn(clamp(time / TURN));
    this.leave(sheet, TURN, turn, time);
    return leaf;
  }

  /** Call `step` with a share from 0 to 1 until the piece of paper is gone. */
  leave(mesh, seconds, step, time = 0) {
    const leave = (passed) => {
      time += passed;
      const share = clamp(time / seconds);
      step(share);
      if (share < 1) return;
      this.leaving.delete(leave);
      this.drop(mesh);
    };
    this.leaving.add(leave);
    this.wake();
  }

  /** Let a strip vanish where it is. */
  fade(mesh) {
    const { uOpacity } = mesh.material.uniforms;
    const before = uOpacity.value;
    this.leave(mesh, 0.25, (share) => { uOpacity.value = before * (1 - share); });
  }

  drop(mesh) {
    mesh.removeFromParent();
    this.spare.push(mesh);
  }

  clear() {
    this.run++;
    this.tweens.clear();
    for (const { mesh } of [...this.flights, ...this.raised]) this.fade(mesh);
    this.flights.clear();
    this.raised = [];
  }

  // Headings

  /** Cut a heading out of the page on `sheet` and send it to `landing()`, a box on the canvas. */
  release({ heading, order, sheet, picture, size }, { landing, landed, travel = TRAVEL }) {
    const place = this.onSheet(heading.box, size);
    const mesh = this.paper(stripForm, picture, place.crop);
    mesh.material.uniforms.uSize.value.set(place.width, place.height);
    mesh.tell({ uYellow: 1, uGlow: 1 });
    mesh.renderOrder = 2;
    this.scene.add(mesh);
    const mark = order < MARKS ? sheet.material.uniforms.uMarked.value[order] : null;
    if (mark) mark.z = 1;
    this.flights.add({ mesh, place, mark, landing, landed, travel, time: 0 });
    this.wake();
  }

  land(flight) {
    this.flights.delete(flight);
    this.drop(flight.mesh);
    flight.landed();
  }

  /** Up from the page, then on a long even curve to the entry in the outline. */
  fly(flight, passed) {
    const { mesh, place, mark, travel } = flight;
    flight.time += passed;
    const up = calm(clamp(flight.time / RISE));
    const away = clamp((flight.time - 0.5 * RISE) / travel); // it starts to travel while it still rises, so it never stands still
    const share = calm(away);
    const { from, first, last, to, flat } = this.path ??= { from: new Vector3(), first: new Vector3(), last: new Vector3(), to: new Vector3(), flat: new Quaternion() };
    from.set(place.x, place.y, 0.03 + up * 1.1).applyMatrix4(this.group.matrixWorld);
    const size = this.group.scale.x;
    if (mark) mark.y = up * (1 - away);
    mesh.position.copy(from);
    mesh.quaternion.copy(this.group.quaternion);
    if (away > 0) {
      const box = flight.landing();
      const { view } = this.measure();
      const depth = 3;
      const unit = (VIEW / view.height) * ((EYE - depth) / EYE);
      const small = Math.min((box.width * unit) / place.width, (box.height * unit) / place.height);
      to.set((box.left - view.width / 2) * unit + (place.width * small) / 2, (view.height / 2 - box.top - box.height / 2) * unit, depth);
      first.set(0.3, 0.7, 1.9).add(from);
      const isBeside = view.width >= WIDE; // or the outline is below the sheet
      last.set(isBeside ? -3.2 : 0, isBeside ? 0.5 : 2, 0.9).add(to);
      const [a, b, c, d] = [(1 - share) ** 3, 3 * share * (1 - share) ** 2, 3 * share * share * (1 - share), share ** 3];
      mesh.position.multiplyScalar(a).addScaledVector(first, b).addScaledVector(last, c).addScaledVector(to, d);
      const along = isBeside ? "y" : "x"; // soon in line with its entry. Beside the sheet, it crosses no other one like that
      mesh.position[along] = mix(mesh.position[along], to[along], calm(clamp((share - 0.12) / 0.45)));
      mesh.quaternion.slerp(flat, share);
      mesh.scale.setScalar(mix(size, small, share));
    } else {
      mesh.scale.setScalar(size);
    }
    const { uWave, uGlow, uOpacity } = mesh.material.uniforms;
    uWave.value = Math.sin(Math.PI * share) * 0.35;
    uGlow.value = mix(1, 0.7, share);
    uOpacity.value = 1 - clamp((away - 0.95) / 0.05);
    flight.arrived = away === 1;
  }

  /** Read a document from the front: the light goes over the first page, then one sheet after the other rolls away, all at the same pace. */
  async play({ pages, picture, landing, coming, landed, turned }) {
    this.clear();
    const { run, stripAt } = this;
    const opening = await picture(pages[0].number, true);
    if (run !== this.run) return false;
    const pictures = [this.picture(opening)];
    this.leaves = pages.length;
    const isCovered = this.replace(pages[0], pictures[0], false);
    this.pose(0);
    stripAt.power = 1;
    this.shine();
    this.fast ??= this.isFast();
    stripAt.power = 0;
    if (!this.fast) {
      this.still = true;
      return true;
    }
    turned(pages[0].number);

    // Pictures are asked for in order, a few pages ahead. Each one goes to the graphics card in a picture of its own, see `step`.
    const arrived = [];
    let asked = 1;
    const ask = (until) => {
      for (; asked < Math.min(until, pages.length); asked++) {
        const index = asked;
        picture(pages[index].number).catch(() => null).then((ready) => arrived.push([index, ready]));
      }
    };
    ask(AHEAD);

    const [, height] = this.size;
    const { empty } = this;
    const isBelow = this.measure().view.width < WIDE; // the outline
    const waiting = []; // headings whose page has not been uncovered yet
    const leaves = [];
    let top = 0; // the page that lies there
    let time = isCovered ? -0.7 * TURN : 0; // stands still while a picture is missing
    let clock = 0;
    let free = 0; // when the next heading can land
    const expect = (page, sheet, from) => {
      const headings = page.headings.map((heading, order) => ({ heading, order, sheet, picture: this.shownPicture, size: this.size, place: this.onSheet(heading.box) }));
      if (isBelow && top) headings.reverse(); // a rolling sheet uncovers the lowest one first. If it also lands first, no other has to pass it
      for (const one of headings) {
        free = Math.max(free + LANDING[isBelow ? 1 : 0], clock + from + 0.5 * RISE + TRAVEL);
        waiting.push({ ...one, lands: free });
      }
    };
    const release = (one) => {
      waiting.splice(waiting.indexOf(one), 1);
      const early = isBelow ? one.lands - clock - 0.7 : 0; // the low outline there would be past the entry before its heading lands
      if (early > 0) this.tween(early, () => {}).then(() => coming(one.heading));
      else coming(one.heading);
      this.release(one, {
        landing: () => landing(one.heading), landed: () => landed(one.heading), travel: Math.max(0.9, one.lands - clock - 0.5 * RISE),
      });
    };
    expect(pages[0], this.sheet, 0.1 - time);

    return new Promise((resolve) => {
      const step = (passed) => {
        clock += passed;
        const due = READ + top * PACE;
        if (arrived.length) {
          const [index, ready] = arrived.shift();
          pictures[index] = ready ? this.picture(ready) : empty;
          ready?.source.close(); // the graphics card has it. Fifty of them would make the browser stop and clean up
        }
        if (top === pages.length - 1 || time + passed < due || pictures[top + 1]) time += passed;

        const reading = clamp(time / READ);
        if (top === 0) {
          stripAt.y = mix(height / 2 + 0.6, -height / 2 - 0.5, mix(reading, calm(reading), 0.5));
          stripAt.power = 1.15 * clamp(time / 0.25);
          this.sheet.tell({ uRead: reading < 1 ? stripAt.y : -99 });
          for (const one of [...waiting]) if (one.place.y > stripAt.y) release(one);
        } else { // the light waits above, where the sheets roll up to it
          const back = calm(clamp((time - READ) / 1.1));
          stripAt.y = mix(-height / 2 - 0.5, height / 2 + 0.2, back);
          stripAt.z = mix(1.1, 3.4, clamp(back * 2));
        }

        while (top < pages.length - 1 && time >= READ + top * PACE && pictures[top + 1]) {
          const late = time - READ - top * PACE;
          top++;
          const leaf = this.lay(pages[top], pictures[top]);
          this.leaves = pages.length - top;
          leaves.push(this.turnAway(leaf, late));
          expect(pages[top], this.sheet, 0.72 * TURN);
          ask(top + AHEAD + 1);
          turned(pages[top].number);
          const old = pictures[top - 8];
          if (old && old !== empty) old.dispose(); // its headings have landed
        }
        for (const { under, share, aside, along, edge } of leaves) {
          for (const one of [...waiting]) {
            if (one.sheet === under && (share === 1 || one.place.x * aside - (one.place.width / 2) * Math.abs(aside) + one.place.y * along > edge)) release(one);
          }
        }
        while (leaves[0]?.share === 1) leaves.shift();
        if (top === pages.length - 1 && !leaves.length && !waiting.length && !this.flights.size) {
          this.tweens.delete(step);
          resolve(true);
        }
      };
      this.tweens.add(step);
      this.wake();
    });
  }

  /** A blank sheet. */
  get empty() {
    if (!this.blank) {
      const source = document.createElement("canvas");
      source.width = source.height = 4;
      const context = source.getContext("2d");
      context.fillStyle = "#fff";
      context.fillRect(0, 0, 4, 4);
      this.blank = this.picture({ source });
    }
    return this.blank;
  }

  /** A document is being read: the light goes up and down an empty sheet until the next scene. */
  async search() {
    this.clear();
    this.leaves = 1;
    this.replace({ headings: [], size: this.size }, this.empty);
    this.stripAt.z = 1.1;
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

  /** Put a page there, and let the one before it leave if it is another one. Returns whether there was one. */
  replace(page, picture, read = true) {
    const isOther = this.page !== page && this.sheet.visible && !this.still;
    const before = this.lay(page, picture, read);
    if (isOther) this.turnAway(before);
    else this.drop(before);
    return isOther;
  }

  /** Let a page rest on the desk, with its headings floating above it. */
  async show(page, ready, { leaves = 4 } = {}) {
    this.clear();
    const { run } = this;
    const picture = this.picture(ready);
    this.leaves = leaves;
    const covered = this.replace(page, picture) ? 0.6 * TURN : 0;
    if (!this.still && this.stripAt.z > 1.1) this.tween(0.8, this.sink(), calm);
    else this.stripAt = { y: this.size[1] / 2 + 0.7, z: 1.1, power: Math.max(this.stripAt.power, 0.3) };
    this.raised = page.headings.map((heading, order) => {
      const place = this.onSheet(heading.box);
      const mesh = this.paper(stripForm, picture, place.crop);
      mesh.tell({ uYellow: 1, uGlow: 0.12 });
      mesh.position.set(place.x, place.y, 0.02);
      this.group.add(mesh);
      return { mesh, place, heading, order, now: 0 };
    });
    this.lifted = null;
    const seconds = covered + 0.8;
    await this.tween(this.still ? 0 : seconds, (share) => {
      const up = settle(clamp((share * seconds - covered) / 0.8));
      for (const { mesh } of this.raised) mesh.material.uniforms.uOpacity.value = clamp(up * 8);
      this.float(up);
    }, same);
    return run === this.run;
  }

  /** The light goes back to its place above the resting sheet. */
  sink() {
    const { y, z, power } = this.stripAt;
    return (share) => Object.assign(this.stripAt, { y: mix(y, this.size[1] / 2 + 0.7, share), z: mix(z, 1.1, share), power: mix(power, 0.3, share) });
  }

  /** Replace the picture of the resting page by a sharper one. */
  sharpen(ready) {
    const picture = this.picture(ready);
    this.shownPicture = picture;
    for (const mesh of [this.sheet, ...this.raised.map(({ mesh }) => mesh), ...this.blocks.map(({ mesh }) => mesh)]) {
      mesh.tell({ uMap: picture });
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
      if (strip.order < MARKS) this.sheet.material.uniforms.uMarked.value[strip.order].set(0, height, strip.mesh.visible && share > 0 ? 1 : 0);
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
    const { relief } = this;
    this.relief = null;
    this.setRelief(relief); // somebody may have scrolled already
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
