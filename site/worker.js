// Runs the Python engine next to the page, so that the page stays usable while a long PDF is read.
// scripts/build_site.py puts Pyodide, PDFium and the engine into engine/.
import { loadPyodide } from "./engine/pyodide.mjs";

const PDFIUM = "pypdfium2-5.16.1-py3-none-pyemscripten_2026_0_wasm32.whl";
const folder = new URL("./engine/", import.meta.url).href;

async function start() {
  const python = await loadPyodide({ indexURL: folder });
  await python.loadPackage(folder + PDFIUM, { messageCallback: () => {} });
  const packed = await fetch(folder + "pdf-outline.zip");
  if (!packed.ok) throw new Error(`pdf-outline.zip: ${packed.status}`);
  python.unpackArchive(await packed.arrayBuffer(), "zip");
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
