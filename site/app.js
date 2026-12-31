import { Desk } from "./desk.js";
import { FlatDesk } from "./flat-desk.js";
import { Proof } from "./proof.js";

const GUIDE = "nist-sp-800-207"; // the document of the start page, read when the page was built
const SAMPLES = {
  [GUIDE]: "NIST SP 800-207, Zero Trust Architecture.pdf",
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
const LOADING = "Loading the PDF reader, about 10 MB";
const LONG_WAIT = 60_000;
const LONGEST_SHOW = 40; // pages of an own PDF that pass under the light, the others are only listed

const element = (id) => document.getElementById(id);
const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;
const still = matchMedia("(prefers-reduced-motion: reduce)");
const wide = matchMedia("(min-width: 1024px)");

let worker, waiting, nextId, engineSize, engineLoaded, engineReady, engineFailure;
let current = null; // the open document: name, answer, pages, picture(), selected heading, page
let locked = null; // name and bytes of a PDF that waits for its password
let guide = null;
let desk = null;
let searching = false; // the light goes over an empty sheet

// The reader: Python in a worker. It is 10 MB, so a phone loads it only when somebody touches the button or brings a file.
// A computer loads it as soon as the first show is over.

function startEngine() {
  worker?.terminate();
  waiting = new Map();
  nextId = 1;
  engineSize = 0;
  engineLoaded = false;
  engineReady = false;
  engineFailure = null;
  worker = new Worker("worker.js", { type: "module" });
  worker.onmessage = ({ data }) => {
    if (data.type === "progress") waiting.get(data.id)?.progress?.(data.done, data.all);
    if (data.type === "answer") {
      waiting.get(data.id)?.resolve(data.answer);
      waiting.delete(data.id);
    }
    if (data.type === "loading") {
      engineSize = data.size;
      if (current?.bytes && !current.answer) showReading(LOADING, engineSize, guide.engineSize);
    }
    if (data.type === "loaded") {
      engineLoaded = true;
      if (current?.bytes && !current.answer) showReading("Starting the PDF reader");
    }
    if (data.type === "ready") {
      engineReady = true;
      if (current?.bytes && !current.answer) showReading(`Reading ${current.name}`);
    }
    if (data.type === "failed") stopWaiting(data.text);
  };
  worker.onerror = (event) => stopWaiting(event.message || "the browser stopped it");
}

function startEngineAhead() {
  const { saveData, type, effectiveType } = navigator.connection ?? {};
  const costs = saveData || type === "cellular" || (effectiveType && effectiveType !== "4g");
  if (worker || costs || !matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  (window.requestIdleCallback ?? setTimeout)(() => { if (!worker) startEngine(); });
}

function stopWaiting(text) {
  engineFailure = { problem: "engine", text };
  for (const { resolve } of waiting.values()) resolve(engineFailure);
  waiting.clear();
}

function ask(message, progress) {
  if (!worker) startEngine();
  if (engineFailure) return Promise.resolve(engineFailure);
  return new Promise((resolve) => {
    const id = nextId++;
    waiting.set(id, { resolve, progress });
    worker.postMessage({ ...message, id });
  });
}

// What the left side shows

function show(state) {
  for (const name of ["start", "reading", "result"]) element(name).hidden = name !== state;
  document.body.dataset.state = state;
}

function showProblem(problem) {
  element("problem").textContent = problem;
  element("problem").hidden = !problem;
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

function backToStart(problem = "") {
  element("file").value = "";
  element("password-form").hidden = true;
  showProblem(problem);
  show("start");
  if (current?.name !== guide.name) openGuide(false);
}

function askForPassword(name, bytes, wrong) {
  backToStart(wrong ? `This password doesn't open ${name}.` : "");
  locked = { name, bytes };
  element("locked-name").textContent = name;
  element("password").value = "";
  element("password-form").hidden = false;
  element("password").focus();
}

// Opening

function emptyDesk() {
  if (!searching) desk.search();
  searching = true;
  listOutline([], "");
  window.scrollTo(0, 0);
}

async function read(name, bytes, password = "") {
  const job = { name, bytes };
  current = job;
  emptyDesk();
  if (!worker) startEngine();
  if (engineReady) showReading(`Reading ${name}`);
  else if (engineLoaded) showReading("Starting the PDF reader");
  else showReading(LOADING, engineSize, guide.engineSize);
  element("slow").hidden = true;
  setTimeout(() => { if (current === job && !job.answer) element("slow").hidden = false; }, LONG_WAIT);
  const answer = await ask({ type: "read", bytes, password }, (done, all) => {
    if (current === job) showReading(`Reading ${name}, page ${done} of ${all}`, done, all);
  });
  if (current !== job) return;
  job.answer = answer;
  if (answer.problem === "password") return askForPassword(name, bytes, Boolean(password));
  if (answer.problem) {
    if (answer.problem === "crashed") startEngine();
    return backToStart(PROBLEMS[answer.problem](name, answer.text));
  }
  element("file-name").textContent = name;
  element("facts").textContent = `${count(answer.pages, "page")}, ${count(answer.json.outline.length, "heading")}, read in ${answer.seconds < 0.1 ? "less than 0.1" : answer.seconds.toFixed(1)} s`;
  const note = noteAbout(answer);
  element("note").textContent = note;
  element("note").hidden = !note;
  show("result");
  element("file-name").focus({ preventScroll: true });
  open({ name, answer, picture: drawnByReader() });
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
  emptyDesk();
  showReading(`Loading ${name}`);
  const response = await fetch(`samples/${key}.sample`).catch(() => null);
  if (current !== job) return;
  if (response?.status !== 200) return backToStart(PROBLEMS.sample(name)); // 204 comes from download managers that take the file
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (current === job) read(name, bytes);
}

function openFromAddress() {
  const key = location.hash.slice(1);
  if (key === GUIDE) openGuide(true);
  else if (Object.hasOwn(SAMPLES, key)) openSample(key);
  else if (!key) backToStart();
}

/** Pictures of the pages of the PDF that the reader has open. */
function drawnByReader() {
  const kept = new Map();
  return (number, width = 640) => {
    const key = `${number} ${width}`;
    if (!kept.has(key)) {
      kept.set(key, ask({ type: "draw", page: number, width }).then(async (drawn) => {
        if (drawn.problem) return null;
        const pixels = new Uint8ClampedArray(drawn.pixels.buffer, drawn.pixels.byteOffset, drawn.pixels.length);
        return { source: await createImageBitmap(new ImageData(pixels, drawn.pixelWidth, drawn.pixelHeight)) };
      }));
      if (kept.size > 12) kept.delete(kept.keys().next().value);
    }
    return kept.get(key);
  };
}

async function loadPicture(address) {
  const response = await fetch(address);
  if (!response.ok) throw new Error(`${address}: ${response.status}`);
  return createImageBitmap(await response.blob());
}

/** Pictures of the guide: one page is there in full size, the others lie on three large sheets. */
function savedPictures({ opening, atlas, first }) {
  const sheets = new Map([["show/opening.webp", first]]);
  const get = (address) => {
    if (!sheets.has(address)) sheets.set(address, loadPicture(address));
    return sheets.get(address);
  };
  let reader = null;
  return async (number, width) => {
    if (number === opening) return { source: await get("show/opening.webp") };
    if (width) {
      reader ??= fetch(`samples/${GUIDE}.sample`)
        .then((response) => response.arrayBuffer())
        .then((bytes) => ask({ type: "read", bytes: new Uint8Array(bytes), password: "" }))
        .then((answer) => (answer.problem ? null : drawnByReader()));
      const draw = await reader;
      return draw && draw(number, width);
    }
    const index = number - 1;
    const each = atlas.columns * atlas.rows;
    const place = index % each;
    return {
      source: await get(`show/pages-${Math.floor(index / each)}.webp`),
      cell: [(place % atlas.columns) / atlas.columns, Math.floor(place / atlas.columns) / atlas.rows, 1 / atlas.columns, 1 / atlas.rows],
    };
  };
}

function openGuide(play) {
  element("password-form").hidden = true;
  show("start");
  return open({ ...guide, picture: guide.picture ??= savedPictures(guide) }, play);
}

// The outline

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

function listOutline(headings, title) {
  element("document-title").textContent = title;
  element("document-title").hidden = !title;
  element("outline-view").hidden = !title && !headings.length;
  element("copy").textContent = "Copy JSON";
  element("outline").replaceChildren(...headings.map((heading) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    const text = document.createElement("span");
    const page = document.createElement("span");
    item.className = `${heading.level.toLowerCase()} waiting`;
    text.textContent = heading.text;
    page.textContent = heading.number;
    page.className = "page";
    button.append(text, page);
    button.addEventListener("click", () => selectHeading(heading));
    button.addEventListener("pointerenter", () => { if (current.page === heading.number && !current.playing) desk.raise(heading); });
    item.append(button);
    heading.item = item;
    heading.label = text;
    return item;
  }));
  element("outline").scrollTop = 0;
}

function countLanded() {
  const { landed, headings, answer, playing } = current;
  element("count").textContent = playing ? `${landed} of ${count(headings.length, "heading")}` : `${count(headings.length, "heading")} on ${count(answer.pages, "page")}`;
}

function land(heading) {
  if (!heading.item.classList.contains("waiting")) return;
  heading.item.classList.remove("waiting");
  if (current.playing) heading.item.classList.add("fresh");
  current.landed++;
  countLanded();
}

/** Keep the entries of the page under the light in view. */
function followOutline(heading) {
  const list = element("outline");
  current.scrollTo = Math.max(0, heading.item.offsetTop - list.clientHeight * 0.55);
  if (current.following) return;
  const job = current;
  job.following = true;
  let last = performance.now();
  const step = (now) => {
    if (current !== job || !job.playing) return;
    list.scrollTop += (job.scrollTo - list.scrollTop) * (1 - Math.exp(-(now - last) / 90));
    last = now;
    requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/** Mark the entries of the page that lies on the desk, and bring them into view. */
function showEntries(number, near) {
  const list = element("outline");
  const here = current.headings.filter((heading) => heading.number === number);
  for (const item of list.querySelectorAll(".here")) item.classList.remove("here");
  for (const { item } of here) item.classList.add("here");
  const item = (near ?? here[0])?.item;
  if (!item || (item.offsetTop > list.scrollTop + 24 && item.offsetTop + item.offsetHeight < list.scrollTop + list.clientHeight - 24)) return;
  list.scrollTo({ top: item.offsetTop - list.clientHeight * 0.3, behavior: still.matches ? "auto" : "smooth" });
}

/** Where a heading lands: its entry on the screen, at the edge of the list if that is still scrolling. */
function landingOf(heading) {
  const list = element("outline").getBoundingClientRect();
  const box = heading.label.getBoundingClientRect();
  const top = Math.min(list.bottom - box.height, Math.max(list.top, box.top));
  return { left: box.left, top, width: box.width, height: box.height };
}

// The desk

async function open({ name, answer, picture, opening, lines }, play = true) {
  const headings = answer.json.outline.map(({ level, text, page }, index) => ({ level, text, number: page, box: answer.boxes[index] }));
  const pages = answer.sizes.map(([width, height], index) => ({ number: index + 1, size: [(width || 612) / 100, (height || 792) / 100], headings: [] }));
  for (const heading of headings) pages[heading.number - 1].headings.push(heading);
  const job = { name, answer, picture, headings, pages, landed: 0, playing: false, page: null };
  current = job;
  searching = false;
  listOutline(headings, answer.json.title);
  const used = pages.filter((page) => page.headings.length);
  const most = Math.min(3, Math.max(0, ...used.map((page) => page.headings.length)));
  const first = opening ? pages[opening - 1] : used.find((page) => page.headings.length >= most) ?? pages[0];
  job.opening = first;
  desk.setLines([]);
  element("again").hidden = true;
  if (play && !still.matches && !desk.still && headings.length) {
    job.playing = true;
    countLanded();
    element("page-number").textContent = "";
    const queue = opening ? used : [first, ...used.filter((page) => page !== first).slice(0, LONGEST_SHOW)];
    desk.size = first.size;
    const finished = await desk.play({
      pages: queue,
      opening: first,
      picture: (number) => picture(number),
      landing: landingOf,
      landed: land,
      turned: (number) => {
        job.page = number;
        element("page-number").textContent = `Page ${number} of ${answer.pages}`;
        followOutline(pages[number - 1].headings[0]);
      },
    });
    if (!finished || current !== job) return;
  }
  finish(job);
  job.lines = lines;
  await showPage(first.number, null);
  if (lines && current === job) desk.setLines(lines);
  relieve();
  startEngineAhead();
}

/** End the show: everything that is still on its way has landed. */
function finish(job) {
  job.playing = false;
  job.headings.forEach(land);
  countLanded();
  element("again").hidden = !job.headings.length || desk.still;
}

function selectHeading(heading) {
  const job = current;
  const other = job.playing || job.page !== heading.number;
  if (job.playing) finish(job);
  job.heading = heading;
  for (const { item } of job.headings) item.firstChild.toggleAttribute("aria-current", item === heading.item);
  if (other) showPage(heading.number, heading);
  else desk.raise(heading);
  if (!wide.matches) element("view").scrollIntoView();
}

async function showPage(number, heading) {
  const job = current;
  if (job.playing) finish(job);
  job.page = number;
  element("page-number").textContent = `Page ${number} of ${job.answer.pages}`;
  element("previous").disabled = number === 1;
  element("next").disabled = number === job.pages.length;
  element("stage").removeAttribute("data-page");
  showEntries(number, heading);
  const page = job.pages[number - 1];
  const picture = await job.picture(number);
  if (current !== job || job.page !== number) return;
  if (!picture) {
    element("page-number").textContent = `Page ${number} could not be drawn`;
    return;
  }
  desk.show(page, picture).then(() => { if (heading) desk.raise(heading); });
  if (number !== job.opening.number) desk.setLines([]);
  else if (job.lines) desk.setLines(job.lines);
  element("stage").dataset.page = number;
  if (job.lines && number === job.opening.number) return;
  const sharp = await job.picture(number, 1500);
  if (current === job && job.page === number && sharp) desk.sharpen(sharp);
}

// The relief: scrolling lays the sheet down and lifts its lines

function relieve() {
  const stage = element("stage");
  const room = stage.offsetHeight - innerHeight;
  const share = room > 10 && document.body.dataset.state === "start" ? Math.min(1, Math.max(0, (scrollY - stage.offsetTop) / room / 0.86)) : 0;
  const early = Math.max(0, 1 - share * 5);
  const late = Math.min(1, Math.max(0, share * 5 - 2));
  for (const [id, shown, way] of [["headline", early, -4], ["front", early, 0], ["relief", late, 5]]) {
    element(id).style.opacity = shown;
    element(id).style.transform = `translateY(${still.matches ? 0 : (1 - shown) * way}rem)`;
  }
  element("view").toggleAttribute("data-relief", share > 0.3);
  if (share > 0.03 && current?.lines === undefined && current?.playing) {
    finish(current);
    current.lines = guide.lines;
    showPage(current.opening.number, null);
  } else if (share > 0.03 && current?.lines && current.page !== current.opening.number) {
    showPage(current.opening.number, null);
  }
  desk?.setRelief(share);
}

function measure(line) {
  element("measured").replaceChildren();
  if (!line) {
    element("measured").textContent = wide.matches ? "Point at a line to see what is measured." : "Touch a line to see what is measured.";
    return;
  }
  const text = document.createElement("strong");
  text.textContent = line.text;
  const steps = line.steps.length ? `: ${line.steps.join(", ")}` : "";
  element("measured").append(text, ` ${line.font}, ${line.size} pt${steps}. ${line.verdict}`);
}

// Buttons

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

function leaveResult() {
  if (location.hash) history.pushState(null, "", location.pathname);
  backToStart();
}

function pointAt(event) {
  if (!desk || !current?.pages) return;
  if (element("view").hasAttribute("data-relief")) return measure(desk.lineAt(event.clientX, event.clientY));
  const at = desk.point(event.clientX, event.clientY);
  const onSheet = at && !event.target.closest?.(".lead, .outline, .turn, .bar");
  const heading = onSheet && !current.playing && current.page
    ? current.pages[current.page - 1].headings.find(({ box: [left, top, right, bottom] }) => at[0] >= left - 4 && at[0] <= right + 4 && at[1] >= top - 6 && at[1] <= bottom + 6)
    : null;
  element("view").toggleAttribute("data-over", Boolean(onSheet && !current.playing));
  if (onSheet && !current.playing) desk.raise(heading ?? current.heading ?? null);
  return { onSheet, heading };
}

element("file").addEventListener("change", (event) => openFile(event.target.files[0]));
for (const sign of ["pointerenter", "pointerdown", "focusin"]) {
  document.querySelector(".lead").addEventListener(sign, () => { if (!worker) startEngine(); });
}
element("password-form").addEventListener("submit", (event) => {
  event.preventDefault();
  read(locked.name, locked.bytes, element("password").value);
});
element("cancel").addEventListener("click", () => {
  startEngine();
  current = null;
  leaveResult();
});
element("another").addEventListener("click", () => {
  element("file").value = "";
  element("file").click();
});
element("back").addEventListener("click", () => {
  leaveResult();
  element("cases").scrollIntoView();
});
element("download").addEventListener("click", download);
element("copy").addEventListener("click", copy);
element("again").addEventListener("click", () => open({ ...current, opening: current.name === guide.name ? guide.opening : undefined, lines: current.lines }));
element("previous").addEventListener("click", () => showPage(current.page - 1, null));
element("next").addEventListener("click", () => showPage(current.page + 1, null));
element("view").addEventListener("pointermove", pointAt);
element("view").addEventListener("pointerleave", () => desk?.setZoom(false));
element("view").addEventListener("click", (event) => {
  const { onSheet, heading } = pointAt(event) ?? {};
  if (!onSheet || current.playing) return;
  if (heading) selectHeading(heading);
  else desk.setZoom(!desk.zoom?.to);
});
addEventListener("scroll", relieve, { passive: true });
addEventListener("resize", relieve);
addEventListener("popstate", openFromAddress);

let dragDepth = 0;
const markDrop = (on) => document.body.toggleAttribute("data-over", on);
addEventListener("dragenter", () => {
  if (!worker) startEngine();
  markDrop(++dragDepth > 0);
});
addEventListener("dragleave", () => markDrop(--dragDepth > 0));
addEventListener("dragover", (event) => event.preventDefault());
addEventListener("drop", (event) => {
  event.preventDefault();
  dragDepth = 0;
  markDrop(false);
  openFile(event.dataTransfer.files[0]);
});

function makeDesk() {
  const hasWebGL = document.createElement("canvas").getContext("webgl2");
  return hasWebGL ? new Desk(element("desk"), element("place"), still.matches) : new FlatDesk(element("desk"), element("place"));
}

async function start() {
  measure(null);
  desk = makeDesk();
  const first = loadPicture("show/opening.webp");
  const response = await fetch(`show/${GUIDE}.json`);
  guide = { ...(await response.json()), name: SAMPLES[GUIDE], first };
  if (location.hash.slice(1) in SAMPLES) openFromAddress();
  else openGuide(true);
  const documents = await (await fetch("first-look.json")).json();
  new Proof(element("strips"), documents, still.matches, ({ name, page, text, found }) => {
    const said = document.createElement("strong");
    said.textContent = text;
    element("strip").replaceChildren(said, ` ${name}, page ${page}, ${found ? "found" : "missed"}`);
  });
}

start().catch(() => showProblem("The page could not be loaded completely. Check the connection and reload it."));
