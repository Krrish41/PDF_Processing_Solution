const SAMPLES = {
  "nist-sp-800-207": "NIST SP 800-207, Zero Trust Architecture.pdf",
  "two-columns": "two-columns.pdf",
  hindi: "hindi.pdf",
  encrypted: "encrypted.pdf",
  scanned: "scanned.pdf",
};
const PROBLEMS = {
  unreadable: (name) => `${name} is not a PDF, or it is damaged. Nothing was read. Choose another file.`,
  crashed: (name, text) => `The reader stopped at ${name}: ${text}. Try a smaller file, or use the command line version.`,
  engine: (name, text) => `The PDF reader could not be loaded: ${text}. Check the connection and reload the page.`,
  sample: (name) => `${name} could not be loaded. Check the connection and open it again.`,
};

const element = (id) => document.getElementById(id);
const views = ["start", "reading", "result"];

let worker, waiting, nextId, engineReady, engineFailure;
let current = null; // the open document: name, bytes, answer, selected heading, page
let locked = null; // name and bytes of a PDF that waits for its password

function startEngine() {
  worker?.terminate();
  waiting = new Map();
  nextId = 1;
  engineReady = false;
  engineFailure = null;
  worker = new Worker("worker.js", { type: "module" });
  worker.onmessage = ({ data }) => {
    if (data.type === "progress") waiting.get(data.id)?.progress?.(data.done, data.all);
    if (data.type === "answer") {
      waiting.get(data.id)?.resolve(data.answer);
      waiting.delete(data.id);
    }
    if (data.type === "ready") {
      engineReady = true;
      if (current?.bytes && !current.answer) showReading(`Reading ${current.name}`);
    }
    if (data.type === "failed") stopWaiting(data.text);
  };
  worker.onerror = (event) => stopWaiting(event.message || "the browser stopped it");
}

function stopWaiting(text) {
  engineFailure = { problem: "engine", text };
  for (const { resolve } of waiting.values()) resolve(engineFailure);
  waiting.clear();
}

function ask(message, progress) {
  if (engineFailure) return Promise.resolve(engineFailure);
  return new Promise((resolve) => {
    const id = nextId++;
    waiting.set(id, { resolve, progress });
    worker.postMessage({ ...message, id });
  });
}

function show(view) {
  for (const name of views) element(name).hidden = name !== view;
  element("about").hidden = view !== "start";
}

function showStart(problem = "") {
  current = null;
  element("problem").textContent = problem;
  element("problem").hidden = !problem;
  element("password-form").hidden = true;
  element("file").value = "";
  show("start");
}

function showReading(text, done, all) {
  element("reading-text").textContent = text;
  const bar = element("reading-bar");
  if (all) {
    bar.max = all;
    bar.value = done;
  } else {
    bar.removeAttribute("value");
  }
  show("reading");
}

function askForPassword(name, bytes, wrong) {
  showStart(wrong ? `This password doesn't open ${name}.` : "");
  locked = { name, bytes };
  element("locked-name").textContent = name;
  element("password").value = "";
  element("password-form").hidden = false;
  element("password").focus();
}

async function read(name, bytes, password = "") {
  const job = { name, bytes };
  current = job;
  showReading(engineReady ? `Reading ${name}` : "Loading the PDF reader, about 9 MB");
  const answer = await ask({ type: "read", bytes, password }, (done, all) => {
    if (current === job) showReading(`Reading ${name}, page ${done} of ${all}`, done, all);
  });
  if (current !== job) return;
  if (answer.problem === "password") return askForPassword(name, bytes, Boolean(password));
  if (answer.problem) {
    if (answer.problem === "crashed") startEngine();
    return showStart(PROBLEMS[answer.problem](name, answer.text));
  }
  current = { ...job, answer, heading: null, page: 1 };
  showResult();
}

async function openFile(file) {
  if (!file) return;
  if (location.hash) history.pushState(null, "", location.pathname);
  read(file.name, new Uint8Array(await file.arrayBuffer()));
}

async function openSample(key) {
  const name = SAMPLES[key];
  const job = {};
  current = job;
  showReading(`Loading ${name}`);
  const response = await fetch(`samples/${key}.pdf`).catch(() => null);
  if (current !== job) return;
  if (!response?.ok) return showStart(PROBLEMS.sample(name));
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (current === job) read(name, bytes);
}

function openFromAddress() {
  const key = location.hash.slice(1);
  if (Object.hasOwn(SAMPLES, key)) openSample(key);
  else if (!key) showStart();
}

const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;

function pageRanges(numbers) {
  const ranges = [];
  for (const number of numbers) {
    const last = ranges.at(-1);
    if (last && number === last[1] + 1) last[1] = number;
    else ranges.push([number, number]);
  }
  return ranges.map(([from, to]) => (from === to ? from : `${from} to ${to}`)).join(", ");
}

function noteAbout({ json, pages, pagesWithoutText }) {
  if (pagesWithoutText.length === pages) {
    return "No page has a text layer, so this is probably a scan. The engine reads letters, not pictures. Run a text recognition over the PDF first.";
  }
  const notes = [];
  if (pagesWithoutText.length) notes.push(`No text on page ${pageRanges(pagesWithoutText)}.`);
  if (!json.outline.length) notes.push("No line stands out from the running text, so there is no outline.");
  return notes.join(" ");
}

function showResult() {
  const { name, answer } = current;
  const { title, outline } = answer.json;
  element("file-name").textContent = name;
  element("facts").textContent = `${count(answer.pages, "page")}, ${count(outline.length, "heading")}, read in ${answer.seconds.toFixed(1)} s`;
  const note = noteAbout(answer);
  element("note").textContent = note;
  element("note").hidden = !note;
  element("document-title").textContent = title;
  element("document-title").hidden = !title;
  element("outline-view").hidden = !title && !outline.length;
  element("copy").textContent = "Copy JSON";
  element("outline").replaceChildren(...outline.map((heading, index) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    const text = document.createElement("span");
    const page = document.createElement("span");
    item.className = heading.level.toLowerCase();
    text.textContent = heading.text;
    page.textContent = heading.page;
    page.className = "page";
    button.append(text, page);
    button.addEventListener("click", () => selectHeading(index, true));
    item.append(button);
    return item;
  }));
  show("result");
  window.scrollTo(0, 0);
  element("file-name").focus({ preventScroll: true });
  if (outline.length) selectHeading(0, false);
  else showPage(1);
}

function selectHeading(index, byHand) {
  current.heading = index;
  for (const [number, item] of [...element("outline").children].entries()) {
    item.firstChild.toggleAttribute("aria-current", number === index);
  }
  showPage(current.answer.json.outline[index].page);
  const besideEachOther = matchMedia("(min-width: 900px)").matches;
  if (byHand && !besideEachOther) element("page-view").scrollIntoView();
}

async function showPage(number) {
  const job = current;
  job.page = number;
  element("page-number").textContent = `Page ${number} of ${job.answer.pages}`;
  element("previous").disabled = number === 1;
  element("next").disabled = number === job.answer.pages;
  const width = Math.round(element("sheet").clientWidth * Math.min(devicePixelRatio, 2));
  const drawn = await ask({ type: "draw", page: number, width });
  if (current !== job || job.page !== number) return;
  if (drawn.problem) {
    element("page-number").textContent = `Page ${number} could not be drawn`;
    return;
  }
  const canvas = element("canvas");
  canvas.width = drawn.pixelWidth;
  canvas.height = drawn.pixelHeight;
  canvas.setAttribute("aria-label", `Page ${number}`);
  const pixels = new Uint8ClampedArray(drawn.pixels.buffer, drawn.pixels.byteOffset, drawn.pixels.length);
  canvas.getContext("2d").putImageData(new ImageData(pixels, drawn.pixelWidth, drawn.pixelHeight), 0, 0);
  markHeadings(job, number, drawn);
}

function markHeadings(job, number, { pointWidth, pointHeight }) {
  for (const old of element("sheet").querySelectorAll(".mark")) old.remove();
  job.answer.json.outline.forEach((heading, index) => {
    if (heading.page !== number) return;
    const [left, top, right, bottom] = job.answer.boxes[index];
    const mark = document.createElement("span");
    mark.className = "mark";
    mark.toggleAttribute("data-selected", index === job.heading);
    mark.style.left = `${(100 * left) / pointWidth}%`;
    mark.style.top = `${(100 * top) / pointHeight}%`;
    mark.style.width = `${(100 * (right - left)) / pointWidth}%`;
    mark.style.height = `${(100 * (bottom - top)) / pointHeight}%`;
    element("sheet").append(mark);
  });
}

const jsonText = () => JSON.stringify(current.answer.json, null, 2);

function download() {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([jsonText()], { type: "application/json" }));
  link.download = `${current.name.replace(/\.pdf$/i, "")}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function copy() {
  try {
    await navigator.clipboard.writeText(jsonText());
    element("copy").textContent = "Copied";
  } catch {
    element("copy").textContent = "Copying is blocked";
  }
  setTimeout(() => { element("copy").textContent = "Copy JSON"; }, 2000);
}

function backToStart() {
  if (location.hash) history.pushState(null, "", location.pathname);
  showStart();
}

element("file").addEventListener("change", (event) => openFile(event.target.files[0]));
element("password-form").addEventListener("submit", (event) => {
  event.preventDefault();
  read(locked.name, locked.bytes, element("password").value);
});
element("cancel").addEventListener("click", () => {
  startEngine();
  backToStart();
});
element("another").addEventListener("click", backToStart);
element("download").addEventListener("click", download);
element("copy").addEventListener("click", copy);
element("previous").addEventListener("click", () => showPage(current.page - 1));
element("next").addEventListener("click", () => showPage(current.page + 1));
addEventListener("popstate", openFromAddress);

let dragDepth = 0;
const markDrop = (on) => element("drop").toggleAttribute("data-over", on);
addEventListener("dragenter", () => markDrop(++dragDepth > 0));
addEventListener("dragleave", () => markDrop(--dragDepth > 0));
addEventListener("dragover", (event) => event.preventDefault());
addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0;
  markDrop(false);
  openFile(event.dataTransfer.files[0]);
});

startEngine();
openFromAddress();
