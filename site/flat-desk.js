// The same as desk.js for browsers without WebGL: the page lies flat, its headings are marked, nothing moves.
export class FlatDesk {
  constructor(canvas, place) {
    canvas.remove();
    this.canvas = document.createElement("canvas");
    this.canvas.className = "flat";
    place.append(this.canvas);
    this.still = true;
  }

  async show(page, ready) {
    this.page = page;
    this.sharpen(ready);
    return true;
  }

  sharpen({ source }) {
    const { canvas, page } = this;
    canvas.width = source.width;
    canvas.height = source.height;
    const context = canvas.getContext("2d");
    context.drawImage(source, 0, 0);
    context.globalCompositeOperation = "multiply";
    context.fillStyle = "#ffd43b";
    const scale = canvas.width / 100 / page.size[0];
    for (const { box: [left, top, right, bottom] } of page.headings) {
      context.fillRect(left * scale, top * scale, (right - left) * scale, (bottom - top) * scale);
    }
  }

  search() {
    this.page = { headings: [], size: [6.12, 7.92] };
    const { canvas } = this;
    canvas.width = 612;
    canvas.height = 792;
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";
    context.fillRect(0, 0, 612, 792);
  }

  point(clientX, clientY) {
    const box = this.canvas.getBoundingClientRect();
    const scale = (100 * this.page.size[0]) / box.width;
    const x = (clientX - box.left) * scale;
    const y = (clientY - box.top) * scale;
    return x >= 0 && y >= 0 && x <= 100 * this.page.size[0] && y <= 100 * this.page.size[1] ? [x, y] : null;
  }

  lineAt() { return null; }
  clear() {}
  raise() {}
  setLines() {}
  setRelief() {}
  setZoom() {}
}
