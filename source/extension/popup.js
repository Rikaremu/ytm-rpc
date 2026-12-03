const _br = (typeof browser !== 'undefined' ? browser : chrome);
"use strict";

// ── DOM refs ──────────────────────────────────────────────────────────────────
const root      = document.getElementById("root");
const dot       = document.getElementById("dot");
const hdrSub    = document.getElementById("hdr-sub");
const footerTxt = document.getElementById("footer-txt");

// ── Helpers ───────────────────────────────────────────────────────────────────
function fmt(sec) {
  if (!isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
  return m + ":" + s.toString().padStart(2, "0");
}

const PATHS = {
  prev:   "M6 6h2v12H6zm3.5 6 8.5 6V6z",
  next:   "M6 18l8.5-6L6 6v12zM16 6v12h2V6h-2z",
  play:   "M8 5v14l11-7z",
  pause:  "M6 19h4V5H6v14zm8-14v14h4V5h-4z",
  link:   "M14 3v2h3.59l-9.3 9.29 1.42 1.42L19 6.41V10h2V3h-7zm-1 16H5V7h7V5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2v-4h-2v4z",
  gear:   "M19.14 12.94c.04-.3.06-.61.06-.94s-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.488.488 0 0 0-.59-.22l-2.39.96a7.02 7.02 0 0 0-1.62-.94l-.36-2.54a.484.484 0 0 0-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z",
};

function makeSVG(key, size) {
  const ns  = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("width",   size || 20);
  svg.setAttribute("height",  size || 20);
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill",    "currentColor");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", PATHS[key]);
  svg.appendChild(p);
  return svg;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls  != null) e.className   = cls;
  if (text != null) e.textContent = text;
  return e;
}

function clearRoot() {
  while (root.firstChild) root.removeChild(root.firstChild);
}

// ── State ─────────────────────────────────────────────────────────────────────
let snapshot = null, snapshotAt = 0, manuallyClear = false, rafId = null;
let settings = { listenAlong: true };
let showSettings = false;

function liveTime() {
  if (!snapshot || snapshot.paused || snapshot.isLive) return snapshot ? snapshot.currentTime : 0;
  const rate = Number(snapshot.playbackRate) || 1;
  return Math.min(snapshot.currentTime + ((Date.now() - snapshotAt) / 1000) * rate,
                  snapshot.duration || 9999);
}

// ── Settings panel ────────────────────────────────────────────────────────────
function renderSettings() {
  clearRoot();
  dot.className      = "dot";
  hdrSub.textContent = "Settings";

  const panel = el("div", "settings-panel");

  // Listen Along toggle
  const row = el("div", "setting-row");
  const lbl = el("div", "setting-label");
  lbl.appendChild(el("div", "setting-name", "Listen Along"));
  lbl.appendChild(el("div", "setting-desc", "Share live stream link via Cloudflare"));
  const tog = el("label", "toggle");
  const inp = document.createElement("input");
  inp.type = "checkbox";
  inp.checked = settings.listenAlong;
  inp.addEventListener("change", () => {
    settings.listenAlong = inp.checked;
    _br.runtime.sendMessage({ type: "POPUP_SET_LISTEN_ALONG", value: inp.checked });
  });
  const slider = el("span", "slider");
  tog.appendChild(inp);
  tog.appendChild(slider);
  row.appendChild(lbl);
  row.appendChild(tog);
  panel.appendChild(row);

  const row2 = document.createElement("div");
  row2.className = "setting-row";
  
  const textCol2 = document.createElement("div");
  const name2 = document.createElement("div");
  name2.className = "setting-name";
  name2.textContent = "YouTube.com Support";
  const desc2 = document.createElement("div");
  desc2.className = "setting-desc";
  desc2.textContent = "Enable Rich Presence on regular YouTube videos";
  textCol2.appendChild(name2);
  textCol2.appendChild(desc2);
  
  const label2 = document.createElement("label");
  label2.className = "toggle";
  const cb2 = document.createElement("input");
  cb2.type = "checkbox";
  cb2.checked = settings.youtubeEnabled || false;
  cb2.addEventListener("change", (e) => {
    _br.runtime.sendMessage({ type: "POPUP_SET_YOUTUBE", value: e.target.checked });
  });
  const sl2 = document.createElement("div");
  sl2.className = "slider";
  label2.appendChild(cb2);
  label2.appendChild(sl2);
  
  row2.appendChild(textCol2);
  row2.appendChild(label2);
  panel.appendChild(row2);


  const backBtn = el("button", "ctrl-btn ctrl-small", "\u2190 Back");
  backBtn.style.marginTop = "10px";
  backBtn.addEventListener("click", () => {
    showSettings = false;
    redraw();
  });
  panel.appendChild(backBtn);

  root.appendChild(panel);
}

// ── Render helpers ────────────────────────────────────────────────────────────
function makeGearBtn() {
  const btn = el("button", "ctrl-btn ctrl-small gear-btn");
  btn.title = "Settings";
  btn.appendChild(makeSVG("gear", 14));
  btn.addEventListener("click", () => {
    showSettings = !showSettings;
    redraw();
  });
  return btn;
}

// ── Render: empty ─────────────────────────────────────────────────────────────
function renderEmpty(cleared) {
  cancelAnimationFrame(rafId);
  dot.className         = "dot off";
  hdrSub.textContent    = "Not playing";
  footerTxt.textContent = "Idle";
  clearRoot();
  const wrap = el("div", "empty");
  wrap.appendChild(el("div", "empty-icon", "\uD83C\uDFB5"));
  wrap.appendChild(el("div", null, "No song playing"));
  const hint = el("div", null, "Open YouTube Music and play a track");
  hint.style.marginTop = "5px"; hint.style.fontSize = "10px"; hint.style.color = "#333";
  wrap.appendChild(hint);
  root.appendChild(wrap);
  const ctrl = el("div", "controls");
  if (cleared) {
    const btn = el("button", "ctrl-btn ctrl-small", "\u25B6 Resume RPC");
    btn.addEventListener("click", () => {
      manuallyClear = false;
      _br.runtime.sendMessage({ type: "POPUP_RESUME" });
      redraw();
    });
    ctrl.appendChild(btn);
  }
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);
}

// ── Render: error ─────────────────────────────────────────────────────────────
function renderError() {
  dot.className      = "dot off";
  hdrSub.textContent = "Bridge not connected";
  clearRoot();
  const wrap = el("div", "empty");
  wrap.appendChild(el("div", "empty-icon", "\u26A0\uFE0F"));
  wrap.appendChild(el("div", null, "Native bridge not connected"));
  const hint = el("div", null, "Check ytm_bridge.log and ensure config.json has your Discord App ID");
  hint.style.marginTop = "5px"; hint.style.fontSize = "10px"; hint.style.color = "#333";
  wrap.appendChild(hint);
  root.appendChild(wrap);
  const ctrl = el("div", "controls");
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);
}

// ── Render: player ────────────────────────────────────────────────────────────
function renderPlayer(state, cleared) {
  dot.className         = state.paused ? "dot" : "dot on";
  hdrSub.textContent    = state.paused ? "Paused" : "Listening";
  footerTxt.textContent = cleared ? "RPC stopped" : (state.paused ? "Paused" : "Active");
  clearRoot();

  // Art
  const artWrap = el("div", "art-wrap");
  if (state.artworkUrl) {
    const img = document.createElement("img");
    img.className = "art"; img.alt = "art";
    img.setAttribute("src", state.artworkUrl);
    img.addEventListener("error", function() { img.replaceWith(el("div", "art-ph", "\uD83C\uDFB5")); });
    artWrap.appendChild(img);
  } else {
    artWrap.appendChild(el("div", "art-ph", "\uD83C\uDFB5"));
  }
  const spin = el("div", "spin-ring" + (state.paused ? "" : " playing"));
  spin.id = "spin";
  artWrap.appendChild(spin);

  // Meta
  const meta   = el("div", "meta");
  const songEl = el("div", "song", state.title || "Unknown");
  songEl.title = state.title || "";
  meta.appendChild(songEl);
  meta.appendChild(el("div", "artist", state.artist || "Unknown artist"));
  if (state.album) meta.appendChild(el("div", "album", state.album));
  const player = el("div", "player");
  player.appendChild(artWrap); player.appendChild(meta);
  root.appendChild(player);

  // Progress
  const progFill  = el("div", "prog-bar-fill");  progFill.id  = "prog-fill";
  const progThumb = el("div", "prog-bar-thumb"); progThumb.id = "prog-thumb";
  const progWrap  = el("div", "prog-bar-wrap");  progWrap.id  = "prog-wrap";
  progWrap.appendChild(progFill); progWrap.appendChild(progThumb);
  const tCur = el("span"); tCur.id = "t-cur";
  tCur.textContent = state.isLive ? "\u25cf LIVE" : "0:00";
  if (state.isLive) { tCur.style.color = "#ff3333"; tCur.style.fontWeight = "700"; }
  const tDur = el("span"); tDur.textContent = state.isLive ? "LIVE STREAM" : fmt(state.duration);
  const times = el("div", "times");
  times.appendChild(tCur); times.appendChild(tDur);
  const progSec = el("div", "prog-section");
  progSec.appendChild(progWrap); progSec.appendChild(times);
  root.appendChild(progSec);

  // Controls
  const ctrl = el("div", "controls");
  const btnPrev = el("button", "ctrl-btn"); btnPrev.title = "Previous"; btnPrev.appendChild(makeSVG("prev"));
  const btnPlay = el("button", "ctrl-btn ctrl-play"); btnPlay.id = "btn-play";
  btnPlay.title = state.paused ? "Play" : "Pause";
  btnPlay.appendChild(makeSVG(state.paused ? "play" : "pause"));
  const btnNext = el("button", "ctrl-btn"); btnNext.title = "Next"; btnNext.appendChild(makeSVG("next"));
  ctrl.appendChild(btnPrev); ctrl.appendChild(btnPlay); ctrl.appendChild(btnNext);
  ctrl.appendChild(el("div", "ctrl-spacer"));
  if (state.songUrl) {
    const btnOpen = el("button", "ctrl-btn ctrl-small"); btnOpen.title = "Open in YouTube Music";
    btnOpen.appendChild(makeSVG("link", 14));
    btnOpen.appendChild(document.createTextNode(" Open"));
    btnOpen.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_OPEN_TAB" }));
    ctrl.appendChild(btnOpen);
  }

  // Stop RPC / Resume RPC button — updates immediately, no waiting for poll
  const rpcLabel = cleared ? "\u25B6 Resume RPC" : "\u2715 Stop RPC";
  const btnRpc = el("button", "ctrl-btn ctrl-small" + (cleared ? "" : " danger"), rpcLabel);
  btnRpc.addEventListener("click", () => {
    if (cleared) {
      manuallyClear = false;
      _br.runtime.sendMessage({ type: "POPUP_RESUME" });
    } else {
      manuallyClear = true;
      _br.runtime.sendMessage({ type: "POPUP_CLEAR" });
    }
    // Re-render immediately with flipped cleared state — no waiting for 3s poll
    redraw();
  });
  ctrl.appendChild(btnRpc);
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);

  // Events
  btnPrev.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_PREV" }));
  btnNext.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_NEXT" }));
  btnPlay.addEventListener("click", () => {
    _br.runtime.sendMessage({ type: "POPUP_PLAYPAUSE" });
    snapshot.paused = !snapshot.paused;
    while (btnPlay.firstChild) btnPlay.removeChild(btnPlay.firstChild);
    btnPlay.appendChild(makeSVG(snapshot.paused ? "play" : "pause"));
    const sp = document.getElementById("spin");
    if (sp) sp.className = "spin-ring" + (snapshot.paused ? "" : " playing");
  });
  progWrap.addEventListener("click", function(e) {
    if (!state.duration || state.isLive) return;
    const rect = progWrap.getBoundingClientRect();
    snapshot.currentTime = Math.floor(Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * state.duration);
    snapshotAt = Date.now();
    _br.runtime.sendMessage({ type: "POPUP_SEEK", time: snapshot.currentTime });
    tick();
  });

  // Animated progress
  cancelAnimationFrame(rafId);
  function tick() {
    const fill = document.getElementById("prog-fill"), thumb = document.getElementById("prog-thumb");
    const tC   = document.getElementById("t-cur");
    if (!fill) return;
    if (snapshot && snapshot.isLive) {
      fill.style.width = "100%";
      if (thumb) thumb.style.left = "100%";
      if (tC) tC.textContent = "\u25cf LIVE";
      return;
    }
    const cur = liveTime(), pct = Math.min(100, cur / ((snapshot && snapshot.duration) || 1) * 100);
    fill.style.width = pct + "%";
    if (thumb) thumb.style.left = pct + "%";
    if (tC)    tC.textContent   = fmt(cur);
    rafId = requestAnimationFrame(tick);
  }
  tick();
}

// ── Central redraw (uses current local state, no network round-trip) ──────────
function redraw() {
  if (showSettings) { renderSettings(); return; }
  if (snapshot && snapshot.type === "STATE") {
    renderPlayer(snapshot, manuallyClear);
  } else {
    renderEmpty(manuallyClear);
  }
}

// ── Poll loop ─────────────────────────────────────────────────────────────────
function poll() {
  try {
    _br.runtime.sendMessage({ type: "POPUP_GET_STATE" }, function(resp) {
      if (_br.runtime.lastError || !resp) {
        renderError();
        return;
      }
      const state = resp.state, mc = resp.manuallyClear;
      if (resp.settings) settings = Object.assign(settings, resp.settings);
      manuallyClear = mc;
      if (state && state.type === "STATE") {
        const changed = !snapshot || snapshot.title !== state.title ||
          snapshot.artist !== state.artist || snapshot.paused !== state.paused;
        snapshot = state; snapshotAt = Date.now();
        if (changed && !showSettings) renderPlayer(state, mc);
      } else {
        snapshot = null;
        if (!showSettings) renderEmpty(mc);
      }
    });
  } catch(e) {
    renderError();
  }
}

poll();
setInterval(poll, 3000);
