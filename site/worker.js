// Runs the Python engine next to the page, so that the page stays usable while a long PDF is read.
// scripts/build_site.py puts Pyodide, PDFium and the engine into engine/.
import { loadPyodide } from "./engine/pyodide.mjs";

const PDFIUM = "pypdfium2-5.16.1-py3-none-pyemscripten_2026_0_wasm32.whl";
const folder = new URL("./engine/", import.meta.url).href;

let size = 0; // bytes that have arrived

// All files come first, so that the page can say when the loading ends and the start of Python begins.
async function load(name) {
  const response = await fetch(folder + name);
  if (!response.ok) throw new Error(`${name}: ${response.status}`);
  const parts = [];
  for (let body = response.body.getReader(), part = await body.read(); !part.done; part = await body.read()) {
    parts.push(part.value);
    size += part.value.length;
    self.postMessage({ type: "loading", size });
  }
  return new Blob(parts).arrayBuffer();
}

async function start() {
  const names = ["pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", PDFIUM, "pdf-outline.zip"];
  const packed = (await Promise.all(names.map(load))).at(-1);
  self.postMessage({ type: "loaded" });
  const python = await loadPyodide({ indexURL: folder });
  await python.loadPackage(folder + PDFIUM, { messageCallback: () => {} });
  python.unpackArchive(packed, "zip");
  return python.pyimport("browser");
}

const engine = start();
engine.then(
  () => self.postMessage({ type: "ready" }),
  (problem) => self.postMessage({ type: "failed", text: problem.message }),
);

function draw(browser, { page, width }) {
  const drawn = browser.draw(page, width);
  const [pixels, pixelWidth, pixelHeight, pointWidth, pointHeight] = drawn.toJs();
  drawn.destroy();
  return { page, pixels, pixelWidth, pixelHeight, pointWidth, pointHeight };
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
      const answer = draw(browser, data);
      self.postMessage({ type: "answer", id: data.id, answer }, [answer.pixels.buffer]);
    }
  } catch (problem) {
    const text = String(problem.message).trim().split("\n").pop();
    self.postMessage({ type: "answer", id: data.id, answer: { problem: "crashed", text } });
  }
};
