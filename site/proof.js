// All headings of the first test as strips of paper: yellow ones were found, hollow ones were missed.
const YELLOW = "#ffd43b";
const HOLLOW = "#8ea3bd";

export class Proof {
  constructor(canvas, documents, still, tell) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.tell = tell;
    this.still = still;
    this.strips = documents.flatMap(({ name, headings }) => headings.map(([page, level, text, found]) => ({ name, page, level, text, found })));
    this.share = still ? 1 : 0;
    this.chosen = null;
    new ResizeObserver(() => this.arrange()).observe(canvas);
    new IntersectionObserver(([entry]) => {
      this.visible = entry.isIntersecting;
      if (entry.isIntersecting) this.wake();
    }, { threshold: 0.2 }).observe(canvas);
    canvas.addEventListener("pointermove", (event) => this.choose(this.at(event)));
    canvas.addEventListener("pointerdown", (event) => this.choose(this.at(event)));
    canvas.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = this.strips.indexOf(this.chosen) + step;
      this.choose(this.strips[(next + this.strips.length) % this.strips.length]);
    });
  }

  /** Lay the strips in rows like words, as long as their text. */
  arrange() {
    const { clientWidth: width } = this.canvas;
    if (!width || width === this.width) return;
    this.width = width;
    const letters = this.strips.reduce((sum, { text }) => sum + Math.min(48, text.length + 4), 0);
    const tall = width > 900 ? 15 : 9;
    const gap = width > 900 ? 5 : 3;
    const rows = Math.round((width > 900 ? 520 : 560) / (tall + gap));
    const unit = (width * rows * 0.93) / letters - (gap * this.strips.length) / letters;
    let x = 0;
    let y = 0;
    let row = [];
    const close = (last) => {
      const spare = last ? 0 : (width - (row.at(-1).x + row.at(-1).width)) / Math.max(1, row.length - 1);
      row.forEach((strip, index) => { strip.x += index * spare; });
      row = [];
    };
    for (const strip of this.strips) {
      strip.width = Math.min(48, strip.text.length + 4) * unit;
      strip.height = tall;
      if (x + strip.width > width) {
        close(false);
        x = 0;
        y += tall + gap;
      }
      Object.assign(strip, { x, y });
      row.push(strip);
      x += strip.width + gap;
      // Where it comes from: above, scattered, the later ones from higher up.
      const throwOf = Math.sin((strip.x + 1) * 12.9898 + y * 78.233) * 43758.5453;
      strip.chance = throwOf - Math.floor(throwOf);
    }
    close(true);
    this.height = y + tall + 4;
    this.canvas.style.height = `${this.height}px`;
    const dense = Math.min(devicePixelRatio, 2);
    this.canvas.width = width * dense;
    this.canvas.height = this.height * dense;
    this.context.setTransform(dense, 0, 0, dense, 0, 0);
    this.draw();
  }

  wake() {
    if (this.frame || this.share === 1) return;
    let last = performance.now();
    const step = (now) => {
      this.share = Math.min(1, this.share + Math.min(0.05, (now - last) / 1000) / 2.4);
      last = now;
      this.draw();
      this.frame = this.share < 1 && this.visible ? requestAnimationFrame(step) : null;
    };
    this.frame = requestAnimationFrame(step);
  }

  draw() {
    const { context, width, height, share } = this;
    context.clearRect(0, 0, width, height);
    for (const strip of this.strips) {
      const late = 0.55 * (0.75 * (strip.y / height) + 0.25 * strip.chance);
      const own = Math.min(1, Math.max(0, (share - late) / 0.45));
      if (!own) continue;
      const come = 1 - (1 - own) ** 4;
      const chosen = strip === this.chosen;
      context.save();
      context.globalAlpha = Math.min(1, own * 3);
      context.translate(strip.x + strip.width / 2, strip.y + 2 + strip.height / 2 - (1 - come) * (180 + 260 * strip.chance));
      context.rotate((1 - come) * (strip.chance - 0.5) * 2.4);
      if (strip.found) {
        context.fillStyle = chosen ? "#fff" : YELLOW;
        context.fillRect(-strip.width / 2, -strip.height / 2, strip.width, strip.height);
      } else {
        context.strokeStyle = chosen ? "#fff" : HOLLOW;
        context.lineWidth = chosen ? 2.5 : 1.25;
        context.strokeRect(-strip.width / 2 + 0.75, -strip.height / 2 + 0.75, strip.width - 1.5, strip.height - 1.5);
      }
      context.restore();
    }
  }

  at(event) {
    const box = this.canvas.getBoundingClientRect();
    const x = event.clientX - box.left;
    const y = event.clientY - box.top - 2;
    return this.strips.find((strip) => x >= strip.x - 2 && x <= strip.x + strip.width + 3 && y >= strip.y - 2 && y <= strip.y + strip.height + 3) ?? null;
  }

  choose(strip) {
    if (!strip || strip === this.chosen) return;
    this.chosen = strip;
    this.tell(strip);
    if (this.share === 1) this.draw();
  }
}
