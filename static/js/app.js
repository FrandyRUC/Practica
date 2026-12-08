const SEGMENTS = APP_CONFIG.segments;
const CHAPTERS = APP_CONFIG.chapters || [];
const API_BASE = APP_CONFIG.apiBaseUrl;

let state = { done: {}, review: {}, drop: {}, attempts: {} };
let cycles = APP_CONFIG.cycles || 0;
let currentTab = "pending";
let currentIndex = 0;
const CHAPTER_KEY = "chapter:" + APP_CONFIG.slug;
let currentChapter = (() => {   // -1 = all; remembered per movie
  const v = parseInt(localStorage.getItem(CHAPTER_KEY), 10);
  return Number.isInteger(v) && v >= 0 && v < CHAPTERS.length ? v : -1;
})();
let textVisible = true;
let loopMode = true;

const player = document.getElementById("player");
const subBlur = document.getElementById("subBlur");
const blurCtx = subBlur.getContext("2d");
const STRIP_W = 480;
let subTop = parseFloat(localStorage.getItem("blurSubTop")) || 0.83;
const SUB_BOT = 1.00;
const hasRVFC = "requestVideoFrameCallback" in HTMLVideoElement.prototype;
let blurOn = true;
let blurRafId = null;
let draggingBlur = false;

async function loadState() {
  try {
    const resp = await fetch(API_BASE + "/progress");
    if (resp.ok) {
      const data = await resp.json();
      state = { done: {}, review: {}, drop: {}, attempts: {} };
      for (const [segId, info] of Object.entries(data)) {
        if (info.status === "done") state.done[segId] = true;
        else if (info.status === "review") state.review[segId] = true;
        else if (info.status === "drop") state.drop[segId] = true;
        state.attempts[segId] = info.attempts || 0;
      }
    }
  } catch (e) {
    console.warn("Failed to load progress:", e);
    state = { done: {}, review: {}, drop: {}, attempts: {} };
  }
}

function saveSegmentStatus(segmentId, status) {
  const plays = state.attempts[segmentId] || 0;
  fetch(API_BASE + "/progress/" + segmentId, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status: status, plays: plays }),
  }).catch(e => console.warn("Failed to save:", e));
}

document.querySelectorAll(".tab").forEach(t => {
  t.addEventListener("click", () => {
    currentTab = t.dataset.tab;
    document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
    t.classList.add("active");
    updateUI();
    const filtered = getFilteredSegments();
    if (filtered.length > 0) playSegment(filtered[0].id);
  });
});

function isInChapter(i) {
  if (currentChapter < 0 || !CHAPTERS.length) return true;
  const ch = CHAPTERS[currentChapter];
  return i >= ch.start && i <= ch.end;
}

function findFirstUnfinished() {
  for (let i = 0; i < SEGMENTS.length; i++) {
    if (isInChapter(i) && !state.done[i] && !state.drop[i]) return i;
  }
  if (currentChapter >= 0 && CHAPTERS.length) return CHAPTERS[currentChapter].start;
  return 0;
}

function getFilteredSegments() {
  if (currentTab === "review") return SEGMENTS.filter((s, i) => isInChapter(i) && state.review[i]);
  if (currentTab === "done") return SEGMENTS.filter((s, i) => isInChapter(i) && state.done[i]);
  if (currentTab === "drop") return SEGMENTS.filter((s, i) => isInChapter(i) && state.drop[i]);
  return SEGMENTS.filter((s, i) => isInChapter(i) && !state.done[i] && !state.review[i] && !state.drop[i]);
}

function fmtTime(sec) {
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0");
}

function playSegment(index) {
  if (index < 0 || index >= SEGMENTS.length) return;
  currentIndex = index;
  const seg = SEGMENTS[index];

  state.attempts[index] = (state.attempts[index] || 0) + 1;

  document.getElementById("segmentLabel").textContent =
    "Segment " + (index + 1) + " / " + SEGMENTS.length;
  document.getElementById("segmentTime").textContent =
    fmtTime(seg.start) + " - " + fmtTime(seg.end) + " (" + seg.duration + "s)";
  document.getElementById("segmentText").textContent = seg.text;
  const zhEl = document.getElementById("segmentZh");
  if (zhEl) zhEl.textContent = seg.zh || "";

  document.getElementById("segmentText").className =
    "segment-text" + (textVisible ? "" : " blurred");

  player.currentTime = seg.start;
  player.play();

  updateUI();
  scrollToSegment(index);
}

player.addEventListener("click", (e) => {
  e.preventDefault();
  togglePause();
});

player.addEventListener("timeupdate", () => {
  const seg = SEGMENTS[currentIndex];
  if (!seg) return;
  if (player.currentTime >= seg.end) {
    if (loopMode) {
      player.currentTime = seg.start;
    } else {
      player.pause();
    }
  }
});

function togglePause() {
  if (player.paused) {
    player.play();
  } else {
    player.pause();
  }
}

function replayFromStart() {
  const seg = SEGMENTS[currentIndex];
  player.currentTime = seg.start;
  player.play();
}

function markDone() {
  const wasComplete = chapterComplete(currentChapter);
  state.done[currentIndex] = true;
  delete state.review[currentIndex];
  delete state.drop[currentIndex];
  saveSegmentStatus(currentIndex, "done");
  renderChapterBar();
  if (!wasComplete && chapterComplete(currentChapter)) advanceChapter();
  else playNext();
}

function markReview() {
  state.review[currentIndex] = true;
  saveSegmentStatus(currentIndex, "review");
  renderChapterBar();
  playNext();
}

function markDrop() {
  const wasComplete = chapterComplete(currentChapter);
  state.drop[currentIndex] = true;
  delete state.done[currentIndex];
  delete state.review[currentIndex];
  saveSegmentStatus(currentIndex, "drop");
  renderChapterBar();
  if (!wasComplete && chapterComplete(currentChapter)) advanceChapter();
  else playNext();
}

// A chapter is complete when every sentence that isn't dropped is done.
function chapterComplete(idx) {
  if (idx < 0 || idx >= CHAPTERS.length) return false;
  const { total, pct } = rangeStats(CHAPTERS[idx].start, CHAPTERS[idx].end);
  return total > 0 && pct === 100;
}

function pendingCount(idx) {
  const ch = CHAPTERS[idx];
  let n = 0;
  for (let j = ch.start; j <= ch.end; j++) {
    if (!state.done[j] && !state.review[j] && !state.drop[j]) n++;
  }
  return n;
}

// Called at the end of a chapter (or the moment it reaches 100%): move on to the
// next chapter in story order that still has sentences to study, wrapping around.
// Sentences skipped in this chapter stay pending and can be picked up later.
function advanceChapter() {
  const cur = currentChapter;
  const name = escapeHtml(CHAPTERS[cur].name);
  const left = pendingCount(cur);
  let next = -1;
  for (let k = 1; k < CHAPTERS.length; k++) {
    const i = (cur + k) % CHAPTERS.length;
    if (pendingCount(i) > 0) { next = i; break; }
  }
  setTab("pending");
  const head = chapterComplete(cur)
    ? "&#127881; " + name + " complete!"
    : "&#10003; End of " + name + (left ? " (" + left + " left for later)" : "") + ".";
  if (next >= 0) {
    showToast(head + " Next: " + escapeHtml(CHAPTERS[next].name));
    selectChapter(next);
  } else if (left > 0) {
    showToast(head + " Back to the sentences you skipped.");
    selectChapter(cur);
  } else {
    showToast(head + " All chapters done.");
    selectChapter(-1);
  }
}

function setTab(tab) {
  currentTab = tab;
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("active", x.dataset.tab === tab));
}

let toastTimer = null;
function showToast(html) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.innerHTML = html;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 3500);
}

function startNewCycle() {
  fetch(API_BASE + "/cycle", { method: "POST" })
    .then(r => r.json())
    .then(data => {
      cycles = data.cycles;
      state.done = {};
      state.review = {};
      currentTab = "pending";
      document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
      document.querySelector('.tab[data-tab="pending"]').classList.add("active");
      updateUI();
      currentIndex = findFirstUnfinished();
      playSegment(currentIndex);
    });
}

function playNext() {
  const ids = getFilteredSegments().map(s => s.id);
  // Keep moving forward: the next sentence after the current one, never back to a skipped one.
  const after = ids.find(id => id > currentIndex);
  if (after !== undefined) {
    playSegment(after);
    return;
  }
  // Reached the end of the chapter while studying: go straight on to the next chapter.
  if (currentTab === "pending" && currentChapter >= 0) {
    advanceChapter();
    return;
  }
  if (ids.length === 0) {
    player.pause();
    updateUI();
    return;
  }
  playSegment(ids[0]);
}

function playPrev() {
  const filtered = getFilteredSegments();
  const ids = filtered.map(s => s.id);
  if (ids.length === 0) return;
  const pos = ids.indexOf(currentIndex);
  if (pos >= 0) {
    playSegment(ids[(pos - 1 + ids.length) % ids.length]);
  } else {
    playSegment(ids[ids.length - 1]);
  }
}

function toggleText() {
  textVisible = !textVisible;
  document.getElementById("segmentText").className =
    "segment-text" + (textVisible ? "" : " blurred");
}

function toggleFullscreen() {
  const container = document.querySelector(".video-container");
  if (document.fullscreenElement) {
    document.exitFullscreen();
  } else {
    container.requestFullscreen();
  }
}

function sizeBlurCanvas() {
  const vw = player.videoWidth, vh = player.videoHeight;
  if (!vw) return;
  const stripH = SUB_BOT - subTop;
  subBlur.width = STRIP_W;
  subBlur.height = Math.round(STRIP_W * (vh * stripH) / vw);
  positionBlur();
}

function positionBlur() {
  const vw = player.videoWidth, vh = player.videoHeight;
  if (!vw || !vh) return;
  const container = document.querySelector(".video-container");
  const cw = container.clientWidth;
  const ch = container.clientHeight;
  const stripH = SUB_BOT - subTop;
  const bottomMargin = 1 - SUB_BOT;

  const handle = document.getElementById("blurHandle");
  if (document.fullscreenElement) {
    const scale = Math.min(cw / vw, ch / vh);
    const renderW = vw * scale;
    const renderH = vh * scale;
    const offsetX = (cw - renderW) / 2;
    const offsetY = (ch - renderH) / 2;
    subBlur.style.left = offsetX + "px";
    subBlur.style.width = renderW + "px";
    subBlur.style.height = (renderH * stripH) + "px";
    subBlur.style.bottom = (offsetY + renderH * bottomMargin) + "px";
    if (handle) handle.style.display = "none";
  } else {
    const renderW = player.clientWidth;
    const renderH = player.clientHeight;
    subBlur.style.left = "0";
    subBlur.style.width = renderW + "px";
    subBlur.style.height = (renderH * stripH) + "px";
    subBlur.style.bottom = (renderH * bottomMargin) + "px";
    if (handle && blurOn) {
      handle.style.display = "block";
      handle.style.width = renderW + "px";
      handle.style.bottom = (renderH * bottomMargin + renderH * stripH - 4) + "px";
    }
  }
}

function drawBlurStrip() {
  const vw = player.videoWidth, vh = player.videoHeight;
  if (vw) {
    const srcY = Math.round(vh * subTop);
    const srcH = Math.round(vh * (SUB_BOT - subTop));
    blurCtx.drawImage(player, 0, srcY, vw, srcH, 0, 0, subBlur.width, subBlur.height);
  }
  if (blurOn && !player.paused) scheduleBlur();
}

function scheduleBlur() {
  blurRafId = hasRVFC
    ? player.requestVideoFrameCallback(drawBlurStrip)
    : requestAnimationFrame(drawBlurStrip);
}

function cancelBlur() {
  if (blurRafId == null) return;
  if (hasRVFC) player.cancelVideoFrameCallback(blurRafId);
  else cancelAnimationFrame(blurRafId);
  blurRafId = null;
}

function setBlur(on) {
  blurOn = on;
  subBlur.classList.toggle("on", on);
  const handle = document.getElementById("blurHandle");
  if (on) {
    sizeBlurCanvas();
    drawBlurStrip();
  } else {
    cancelBlur();
    if (handle) handle.style.display = "none";
  }
}

player.addEventListener("loadedmetadata", sizeBlurCanvas);
player.addEventListener("play", () => { if (blurOn) scheduleBlur(); });
player.addEventListener("pause", () => { if (blurOn) drawBlurStrip(); });
player.addEventListener("seeked", () => { if (blurOn) drawBlurStrip(); });
document.addEventListener("fullscreenchange", positionBlur);
window.addEventListener("resize", positionBlur);

(function initBlurHandle() {
  const handle = document.getElementById("blurHandle");
  if (!handle) return;
  function onDown(e) {
    if (document.fullscreenElement) return;
    e.preventDefault();
    draggingBlur = true;
    document.body.style.cursor = "ns-resize";
    document.body.style.userSelect = "none";
  }
  function onMove(e) {
    if (!draggingBlur) return;
    const clientY = e.touches ? e.touches[0].clientY : e.clientY;
    const rect = player.getBoundingClientRect();
    const relY = (clientY - rect.top) / rect.height;
    subTop = Math.max(0.3, Math.min(0.95, relY));
    sizeBlurCanvas();
    if (blurOn) drawBlurStrip();
  }
  function onUp() {
    if (!draggingBlur) return;
    draggingBlur = false;
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    localStorage.setItem("blurSubTop", subTop);
  }
  handle.addEventListener("mousedown", onDown);
  handle.addEventListener("touchstart", onDown, { passive: false });
  document.addEventListener("mousemove", onMove);
  document.addEventListener("touchmove", onMove, { passive: false });
  document.addEventListener("mouseup", onUp);
  document.addEventListener("touchend", onUp);
})();

function toggleSubtitleBlur() {
  setBlur(!blurOn);
  const badge = document.getElementById("blurBadge");
  badge.className = "loop-indicator " + (blurOn ? "on" : "off");
  badge.textContent = blurOn ? "ON" : "";
}

function toggleLoop() {
  loopMode = !loopMode;
  const badge = document.getElementById("loopBadge");
  badge.className = "loop-indicator " + (loopMode ? "on" : "off");
  badge.textContent = loopMode ? "ON" : "";
}

function setSpeed(speed) {
  player.playbackRate = speed;
  document.querySelectorAll(".speed-btn").forEach(b => {
    b.classList.toggle("active", b.textContent.trim() === speed + "x");
  });
}

function seekProgress(event) {
  const rect = event.target.getBoundingClientRect();
  const pct = (event.clientX - rect.left) / rect.width;
  const idx = Math.floor(pct * SEGMENTS.length);
  playSegment(Math.max(0, Math.min(idx, SEGMENTS.length - 1)));
}

function scrollToSegment(index) {
  const el = document.querySelector('.segment-item[data-id="' + index + '"]');
  if (el) el.scrollIntoView({ block: "nearest" });
}

function escapeHtml(str) {
  return String(str).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function rangeStats(start, end) {
  let done = 0, total = 0;
  for (let j = start; j <= end; j++) {
    if (state.drop[j]) continue;
    total++;
    if (state.done[j]) done++;
  }
  return { total, pct: total > 0 ? Math.round(done / total * 100) : 0 };
}

function chapterRow(idx, name, summary, start, end, count) {
  const { pct } = rangeStats(start, end);
  const cls = "chapter-row" + (currentChapter === idx ? " active" : "") + (pct === 100 ? " done" : "");
  return '<button class="' + cls + '" onclick="pickChapter(' + idx + ')">' +
    '<div class="chapter-row-top">' +
      '<span class="chapter-row-name">' + escapeHtml(name) + '</span>' +
      '<span class="chapter-row-count">' + count + ' sentences</span>' +
      '<span class="chapter-row-pct">' + pct + '%' + (pct === 100 ? ' &#10003;' : '') + '</span>' +
    '</div>' +
    '<div class="chapter-row-bar"><div style="width:' + pct + '%"></div></div>' +
    (summary ? '<div class="chapter-row-summary">' + escapeHtml(summary) + '</div>' : '') +
    '</button>';
}

// Keeps the header button and the chapter panel in sync with progress.
function renderChapterBar() {
  if (!CHAPTERS.length) return;
  const last = SEGMENTS.length - 1;
  const ch = currentChapter >= 0 ? CHAPTERS[currentChapter] : null;
  const { pct } = ch ? rangeStats(ch.start, ch.end) : rangeStats(0, last);
  document.getElementById("chapterTriggerName").textContent = ch ? ch.name : "All chapters";
  document.getElementById("chapterTriggerPct").textContent = pct + "%";

  // Unfinished chapters first in story order; 100% chapters sink to the bottom.
  const row = i => chapterRow(i, CHAPTERS[i].name, CHAPTERS[i].summary,
    CHAPTERS[i].start, CHAPTERS[i].end, CHAPTERS[i].end - CHAPTERS[i].start + 1);
  const isComplete = i => rangeStats(CHAPTERS[i].start, CHAPTERS[i].end).pct === 100;
  const idxs = CHAPTERS.map((_, i) => i);
  const open = idxs.filter(i => !isComplete(i));
  const finished = idxs.filter(isComplete);

  let html = chapterRow(-1, "All chapters", "", 0, last, SEGMENTS.length);
  html += open.map(row).join("");
  if (finished.length) {
    html += '<div class="chapter-list-divider">Completed</div>' + finished.map(row).join("");
  }
  document.getElementById("chapterList").innerHTML = html;
}

function openChapterPanel() {
  if (!CHAPTERS.length) return;
  renderChapterBar();
  document.body.classList.add("chapter-panel-open");
  const active = document.querySelector(".chapter-row.active");
  if (active) active.scrollIntoView({ block: "nearest" });
}

function closeChapterPanel() {
  document.body.classList.remove("chapter-panel-open");
}

// Choosing a chapter from the panel always starts studying it: back to Pending.
function pickChapter(idx) {
  setTab("pending");
  selectChapter(idx);
}

function selectChapter(idx) {
  currentChapter = idx;
  localStorage.setItem(CHAPTER_KEY, idx);
  closeChapterPanel();
  renderChapterBar();
  updateUI();
  const filtered = getFilteredSegments();
  if (filtered.length > 0) {
    playSegment(filtered[0].id);
  } else if (currentChapter >= 0) {
    playSegment(CHAPTERS[currentChapter].start);
  }
}

function updateUI() {
  let dc = 0, rc = 0, drc = 0, total = 0;
  for (let i = 0; i < SEGMENTS.length; i++) {
    if (!isInChapter(i)) continue;
    total++;
    if (state.done[i]) dc++;
    if (state.review[i]) rc++;
    if (state.drop[i]) { drc++; total--; }
  }
  const active = total;
  const pending = active - dc - rc;

  document.getElementById("reviewCount").textContent = rc;
  document.getElementById("dropCount").textContent = drc;
  document.getElementById("cycleCount").textContent = cycles;
  document.getElementById("pendingBadge").textContent = pending;
  document.getElementById("reviewBadge").textContent = rc;
  document.getElementById("doneBadge").textContent = dc;
  document.getElementById("dropBadge").textContent = drc;

  const cycleBar = document.getElementById("cycleBar");
  if (cycleBar) {
    cycleBar.style.display = (pending === 0 && rc === 0 && dc > 0) ? "flex" : "none";
  }

  const pct = active > 0 ? Math.round(dc / active * 100) : 0;
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("progressText").textContent = dc + " / " + active + " completed";
  document.getElementById("progressPct").textContent = pct + "%";

  const filtered = getFilteredSegments();
  const listEl = document.getElementById("segmentList");
  listEl.innerHTML = filtered.map(seg => {
    const isDone = state.done[seg.id], isReview = state.review[seg.id], isDrop = state.drop[seg.id];
    const isCurrent = seg.id === currentIndex;
    const attempts = state.attempts[seg.id] || 0;
    let icon = isDrop ? "&#128683;" : isDone ? "&#9989;" : isReview ? "&#128260;" : "";
    return '<div class="segment-item ' + (isCurrent ? "current " : "") + (isDone ? "done" : "") +
      '" data-id="' + seg.id + '" onclick="playSegment(' + seg.id + ')">' +
      '<span class="idx">#' + (seg.id + 1) + '</span>' +
      '<span class="time">' + fmtTime(seg.start) + '</span>' +
      '<span class="txt">' + seg.text + (seg.zh ? '<span class="zh">' + seg.zh + '</span>' : '') + '</span>' +
      (attempts > 0 ? '<span style="color:#888;font-size:0.75em">' + attempts + 'x</span>' : '') +
      '<span class="status">' + icon + '</span></div>';
  }).join("");

  if (!filtered.length) {
    const label = { pending: "Pending", review: "Review", done: "Completed", drop: "Dropped" }[currentTab];
    const where = currentChapter >= 0 ? " in " + escapeHtml(CHAPTERS[currentChapter].name) : "";
    const btn = currentTab !== "pending" && pending > 0
      ? ' <button class="btn btn-small btn-primary" onclick="showPendingTab()">Show ' + pending + ' pending</button>'
      : "";
    listEl.innerHTML = '<div class="segment-empty">No ' + label + ' sentences' + where + '.' + btn + '</div>';
  }
}

function showPendingTab() {
  setTab("pending");
  updateUI();
  const ids = getFilteredSegments().map(s => s.id);
  if (ids.length) playSegment(ids[0]);
}

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
  if (document.body.classList.contains("chapter-panel-open")) {
    if (e.key === "Escape" || e.key === "c" || e.key === "C") closeChapterPanel();
    return;   // don't mark/skip sentences while the panel is open
  }
  switch (e.key) {
    case "c": case "C": openChapterPanel(); break;
    case " ": e.preventDefault(); togglePause(); break;
    case "p": case "P": replayFromStart(); break;
    case "Enter": e.preventDefault(); markDone(); break;
    case "r": case "R": if (!e.ctrlKey && !e.metaKey) markReview(); break;
    case "ArrowRight": playNext(); break;
    case "ArrowLeft": playPrev(); break;
    case "t": case "T": toggleText(); break;
    case "f": case "F": toggleFullscreen(); break;
    case "d": case "D": markDrop(); break;
    case "b": case "B": toggleSubtitleBlur(); break;
    case "l": case "L": toggleLoop(); break;
    case "1": setSpeed(0.5); break;
    case "2": setSpeed(0.75); break;
    case "3": setSpeed(1); break;
    case "4": setSpeed(1.25); break;
  }
});

document.querySelector("h1").addEventListener("dblclick", () => {
  if (confirm("Reset all progress?")) {
    fetch(API_BASE + "/progress", { method: "DELETE" })
      .then(() => {
        state = { done: {}, review: {}, attempts: {} };
        currentIndex = 0;
        updateUI();
        playSegment(0);
      });
  }
});

async function init() {
  await loadState();
  renderChapterBar();
  currentIndex = findFirstUnfinished();
  updateUI();
  playSegment(currentIndex);
  if (blurOn) setBlur(true);
}

init();
