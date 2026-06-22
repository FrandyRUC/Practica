const SEGMENTS = APP_CONFIG.segments;
const API_BASE = APP_CONFIG.apiBaseUrl;

let state = { done: {}, review: {}, attempts: {} };
let currentTab = "pending";
let currentIndex = 0;
let textVisible = false;
let loopMode = false;

const player = document.getElementById("player");

async function loadState() {
  try {
    const resp = await fetch(API_BASE + "/progress");
    if (resp.ok) {
      const data = await resp.json();
      state = { done: {}, review: {}, attempts: {} };
      for (const [segId, info] of Object.entries(data)) {
        if (info.status === "done") state.done[segId] = true;
        if (info.status === "review") state.review[segId] = true;
        state.attempts[segId] = info.attempts || 0;
      }
    }
  } catch (e) {
    console.warn("Failed to load progress:", e);
    state = { done: {}, review: {}, attempts: {} };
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

function findFirstUnfinished() {
  for (let i = 0; i < SEGMENTS.length; i++) {
    if (!state.done[i]) return i;
  }
  return 0;
}

function getFilteredSegments() {
  if (currentTab === "review") return SEGMENTS.filter((s, i) => state.review[i]);
  if (currentTab === "done") return SEGMENTS.filter((s, i) => state.done[i]);
  return SEGMENTS.filter((s, i) => !state.done[i] && !state.review[i]);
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

  textVisible = false;
  document.getElementById("segmentText").className = "segment-text blurred";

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
  state.done[currentIndex] = true;
  delete state.review[currentIndex];
  saveSegmentStatus(currentIndex, "done");
  playNext();
}

function markReview() {
  state.review[currentIndex] = true;
  saveSegmentStatus(currentIndex, "review");
  playNext();
}

function playNext() {
  const filtered = getFilteredSegments();
  const ids = filtered.map(s => s.id);
  if (ids.length === 0) {
    player.pause();
    updateUI();
    return;
  }
  const pos = ids.indexOf(currentIndex);
  if (pos >= 0) {
    playSegment(ids[(pos + 1) % ids.length]);
  } else {
    playSegment(ids[0]);
  }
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

function toggleSubtitleBlur() {
  const el = document.getElementById("subtitleBlur");
  const badge = document.getElementById("blurBadge");
  el.classList.toggle("active");
  const on = el.classList.contains("active");
  badge.className = "loop-indicator " + (on ? "on" : "off");
  badge.textContent = on ? "ON" : "";
}

// Adjust blur overlay position for fullscreen (video letterboxing)
function updateBlurPosition() {
  const blurEl = document.getElementById("subtitleBlur");
  if (!document.fullscreenElement) {
    blurEl.style.left = "0";
    blurEl.style.right = "0";
    blurEl.style.bottom = "0";
    blurEl.style.height = "18%";
    return;
  }
  const vw = player.videoWidth;
  const vh = player.videoHeight;
  if (!vw || !vh) return;
  const container = document.querySelector(".video-container");
  const cw = container.clientWidth;
  const ch = container.clientHeight;
  const scale = Math.min(cw / vw, ch / vh);
  const renderW = vw * scale;
  const renderH = vh * scale;
  const offsetX = (cw - renderW) / 2;
  const offsetY = (ch - renderH) / 2;
  blurEl.style.left = offsetX + "px";
  blurEl.style.right = offsetX + "px";
  blurEl.style.bottom = offsetY + "px";
  blurEl.style.height = (renderH * 0.18) + "px";
}

document.addEventListener("fullscreenchange", updateBlurPosition);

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

function updateUI() {
  const dc = Object.keys(state.done).length;
  const rc = Object.keys(state.review).length;
  const ac = Object.values(state.attempts).reduce((a, b) => a + b, 0);

  document.getElementById("totalCount").textContent = SEGMENTS.length;
  document.getElementById("doneCount").textContent = dc;
  document.getElementById("reviewCount").textContent = rc;
  document.getElementById("attemptCount").textContent = ac;
  document.getElementById("pendingBadge").textContent = SEGMENTS.length - dc - rc;
  document.getElementById("reviewBadge").textContent = rc;
  document.getElementById("doneBadge").textContent = dc;

  const pct = SEGMENTS.length > 0 ? Math.round(dc / SEGMENTS.length * 100) : 0;
  document.getElementById("progressFill").style.width = pct + "%";
  document.getElementById("progressText").textContent = dc + " / " + SEGMENTS.length + " completed";
  document.getElementById("progressPct").textContent = pct + "%";

  const filtered = getFilteredSegments();
  const listEl = document.getElementById("segmentList");
  listEl.innerHTML = filtered.map(seg => {
    const isDone = state.done[seg.id], isReview = state.review[seg.id];
    const isCurrent = seg.id === currentIndex;
    const attempts = state.attempts[seg.id] || 0;
    let icon = isDone ? "&#9989;" : isReview ? "&#128260;" : "";
    return '<div class="segment-item ' + (isCurrent ? "current " : "") + (isDone ? "done" : "") +
      '" data-id="' + seg.id + '" onclick="playSegment(' + seg.id + ')">' +
      '<span class="idx">#' + (seg.id + 1) + '</span>' +
      '<span class="time">' + fmtTime(seg.start) + '</span>' +
      '<span class="txt">' + seg.text + '</span>' +
      (attempts > 0 ? '<span style="color:#888;font-size:0.75em">' + attempts + 'x</span>' : '') +
      '<span class="status">' + icon + '</span></div>';
  }).join("");
}

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
  switch (e.key) {
    case " ": e.preventDefault(); togglePause(); break;
    case "p": case "P": replayFromStart(); break;
    case "Enter": e.preventDefault(); markDone(); break;
    case "r": case "R": markReview(); break;
    case "ArrowRight": playNext(); break;
    case "ArrowLeft": playPrev(); break;
    case "t": case "T": toggleText(); break;
    case "f": case "F": toggleFullscreen(); break;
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
  currentIndex = findFirstUnfinished();
  updateUI();
  playSegment(currentIndex);
}

init();
