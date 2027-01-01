// Runs the Python engine next to the page, so that the page stays usable while a long PDF is read.
// scripts/build_site.py puts Pyodide, PDFium and the engine into engine/.
import { loadPyodide } from "./engine/pyodide.mjs";

const PDFIUM = "pypdfium2-5.16.1-py3-none-pyemscripten_2026_0_wasm32.whl";
const LIBRARY = "python_stdlib.pack";
const folder = new URL("./engine/", import.meta.url).href;

let size = 0; // bytes that have arrived

// All files come first, so that the page can say when the loading ends and the start of Python begins.
async function load(name) {
  const response = await fetch(folder + name);
  if (response.status !== 200) throw new Error(`${name}: ${response.status}`); // 204 comes from download managers that take the file
  const parts = [];
  for (let body = response.body.getReader(), part = await body.read(); !part.done; part = await body.read()) {
    parts.push(part.value);
    size += part.value.length;
    self.postMessage({ type: "loading", size });
  }
  return new Blob(parts).arrayBuffer();
}

async function start() {
  const names = ["pyodide.asm.mjs", "pyodide.asm.wasm", LIBRARY, PDFIUM, "pdf-outline.pack"];
  const packed = (await Promise.all(names.map(load))).at(-1);
  self.postMessage({ type: "loaded" });
  const python = await loadPyodide({ indexURL: folder, stdLibURL: folder + LIBRARY });
  await python.loadPackage(folder + PDFIUM, { messageCallback: () => {} });
  python.unpackArchive(packed, "zip");
  return python.pyimport("browser");
}

const engine = start();
engine.then(
  () => self.postMessage({ type: "ready" }),
  (problem) => self.postMessage({ type: "failed", text: problem.message }),
);

async function draw(browser, { page, width }) {
  const drawn = browser.draw(page, width);
  const [pixels, pixelWidth, pixelHeight] = drawn.toJs();
  drawn.destroy();
  const colors = new Uint8ClampedArray(pixels.buffer, pixels.byteOffset, pixels.length);
  return { source: await createImageBitmap(new ImageData(colors, pixelWidth, pixelHeight)) };
}

self.onmessage = async ({ data }) => {
  try {
    const browser = await engine;
    if (data.type === "read") {
      const report = (done, all) => self.postMessage({ type: "progress", id: data.id, done, all });
      const started = performance.now();
      const answer = JSON.parse(browser.read(data.bytes, data.password, report));
      answer.seconds = (performance.now() - started) / 1000;
      self.postMessage({ type: "answer", id: data.id, answer });
    } else {
      const answer = await draw(browser, data);
      self.postMessage({ type: "answer", id: data.id, answer }, [answer.source]);
    }
  } catch (problem) {
    const text = String(problem.message).trim().split("\n").pop();
    self.postMessage({ type: "answer", id: data.id, answer: { problem: "crashed", text } });
  }
};
