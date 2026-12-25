const _br = (typeof browser !== "undefined" ? browser : chrome);
"use strict";

const SAFE_ARTWORK_HOSTS = ["ytimg.com", "googleusercontent.com", "ggpht.com", "gstatic.com"];
const MIN_BRIDGE_VERSION = "1.5.2";

function isValidCustomTunnelUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  const s = rawUrl.trim().replace(/\/+$/, "");
  if (!s || s.length > 128) return false;
  try {
    const u = new URL(s);
    const h = (u.hostname || "").toLowerCase();
    if (u.protocol !== "https:" || !h || u.username || u.password || u.port) return false;
    if ((u.pathname && u.pathname !== "/") || u.search || u.hash) return false;
    if (!/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/.test(h)) return false;
    if (h === "localhost" || h.endsWith(".local") || h.endsWith(".internal")) return false;
    return true;
  } catch (_) {
    return false;
  }
}

function isVersionOlder(current, required) {
  if (!current || typeof current !== "string") return true;
  const a = current.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
  const b = required.replace(/^v/i, "").split(".").map((n) => parseInt(n, 10) || 0);
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const av = a[i] || 0, bv = b[i] || 0;
    if (av < bv) return true;
    if (av > bv) return false;
  }
  return false;
}

function isSafeArtworkUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string" || rawUrl.length > 512) return false;
  try {
    const u = new URL(rawUrl);
    if (u.protocol !== "https:") return false;
    const h = u.hostname.toLowerCase();
    return SAFE_ARTWORK_HOSTS.some((d) => h === d || h.endsWith("." + d));
  } catch (_) {
    return false;
  }
}

// DOM refs
const root      = document.getElementById("root");
const dot       = document.getElementById("dot");
const hdrSub    = document.getElementById("hdr-sub");
const footerTxt = document.getElementById("footer-txt");

// Helpers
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
  eye:    "M12 4.5C7 4.5 2.73 7.61 1 12c1.73 4.39 6 7.5 11 7.5s9.27-3.11 11-7.5c-1.73-4.39-6-7.5-11-7.5zM12 17c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.66 0-3 1.34-3 3s1.34 3 3 3 3-1.34 3-3-1.34-3-3-3z",
  music:  "M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z",
  plug:   "M16.01 7L16 3h-2v4h-4V3H8v4h-.01C7 6.99 6 7.99 6 8.99v5.49L9.5 18v3h5v-3l3.5-3.51v-5.5c0-1-1-2-1.99-1.99z",
  warn:   "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z",
  listen: "M12 3a9 9 0 0 0-9 9v7c0 1.1.9 2 2 2h4v-8H5v-1c0-3.87 3.13-7 7-7s7 3.13 7 7v1h-4v8h4c1.1 0 2-.9 2-2v-7a9 9 0 0 0-9-9z",
};

function makeArtPlaceholder() {
  const ph = el("div", "art-ph");
  ph.appendChild(makeSVG("music", 26));
  return ph;
}

function copyTextSafe(text, onDone) {
  const fallback = () => {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(ta);
      if (ok && onDone) onDone();
    } catch (_) {}
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => { if (onDone) onDone(); }).catch(fallback);
  } else {
    fallback();
  }
}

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
  if (tag === "a") e.draggable = false;
  return e;
}

function clearRoot() {
  while (root.firstChild) root.removeChild(root.firstChild);
}

// State
let snapshot = null, snapshotAt = 0, manuallyClear = false, progTimer = null;
let bridgeConnected = true, bridgeError = null, bridgeVersion = null;
let bridgeStatus = {
  discordConnected: null,
  tunnelStatus: "off",
  tunnelUrl: null,
  tunnelError: null,
  listenerCount: 0,
  listenMode: "youtube",
  rtcBitrate: 128,
  maxListeners: 100,
};
let settings = {
  listenAlong: false,
  listenAlongMode: "youtube",
  rtcBitrate: 128,
  maxListeners: 100,
  youtubeEnabled: false,
  roomPasswordEnabled: false,
  roomPassword: "",
  showSessionTimer: true,
  showPaused: false,
  showLyricsButton: false,
  showPlaybackRate: true,
  statusDisplayType: "details",
  cleanTitles: false,
  ytmApp: "ytmusic",
  youtubeUseApp: true,
  youtubeActivityType: "watching",
  showHostReactions: true,
  hostName: "",
  customTunnelEnabled: false,
  customTunnelUrl: "",
  customTunnelToken: "",
};
let showSettings = false;
let renderedView = null;

function liveTime() {
  if (!snapshot || snapshot.paused || snapshot.isLive) return snapshot ? snapshot.currentTime : 0;
  const rate = Number(snapshot.playbackRate) || 1;
  return Math.min(snapshot.currentTime + ((Date.now() - snapshotAt) / 1000) * rate,
                  snapshot.duration || 9999);
}

let fastPollTimers = [];

function scheduleFastBridgePoll() {
  for (const id of fastPollTimers) clearTimeout(id);
  fastPollTimers = [500, 1500, 2600].map((ms) => setTimeout(() => {
    if (!bridgeConnected) poll();
  }, ms));
}

function retryBridgeConnection(btn) {
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Retrying…";
  }
  try {
    _br.runtime.sendMessage({ type: "POPUP_RECONNECT" }, () => {
      if (_br.runtime.lastError) {}
    });
  } catch (_) {}
  scheduleFastBridgePoll();
}

function makeBridgeNotice(compact) {
  if (compact) {
    const banner = el("div", "bridge-banner");
    const txt = el("div", "bridge-banner-text", "Companion app offline (Discord RPC inactive)");
    const actions = el("div", "bridge-banner-actions");
    const dlLink = el("a", "btn-download", "Download");
    dlLink.href = "https://github.com/Rikaremu/ytm-rpc/releases/latest";
    dlLink.target = "_blank";
    dlLink.rel = "noopener noreferrer";
    const retryBtn = el("button", "btn-retry", "Retry");
    retryBtn.addEventListener("click", () => retryBridgeConnection(retryBtn));
    actions.appendChild(dlLink);
    actions.appendChild(retryBtn);
    banner.appendChild(txt);
    banner.appendChild(actions);
    return banner;
  }

  const card = el("div", "bridge-card");
  const iconBox = el("div", "bridge-card-icon");
  iconBox.appendChild(makeSVG("plug", 22));
  card.appendChild(iconBox);
  card.appendChild(el("div", "bridge-card-title", "Companion App Required"));
  card.appendChild(el(
    "div",
    "bridge-card-desc",
    "This extension communicates with Discord desktop Rich Presence over local Native Messaging using the desktop companion bridge."
  ));
  const actions = el("div", "bridge-actions");
  const dlLink = el("a", "btn-download", "Download Companion");
  dlLink.href = "https://github.com/Rikaremu/ytm-rpc/releases/latest";
  dlLink.target = "_blank";
  dlLink.rel = "noopener noreferrer";
  const retryBtn = el("button", "btn-retry", "Retry Connection");
  retryBtn.addEventListener("click", () => retryBridgeConnection(retryBtn));
  actions.appendChild(dlLink);
  actions.appendChild(retryBtn);
  card.appendChild(actions);
  card.appendChild(el(
    "div",
    "bridge-card-hint",
    "Install the companion app, then open YouTube Music and play a track."
  ));
  return card;
}

function makeUpdateNotice() {
  const banner = el("div", "update-banner");
  const verInfo = bridgeVersion ? ` (v${bridgeVersion} -> v${MIN_BRIDGE_VERSION})` : ` (v${MIN_BRIDGE_VERSION})`;
  banner.appendChild(el("div", "bridge-banner-text", "Companion app update available" + verInfo));
  const link = el("a", "btn-update", "Update");
  link.href = "https://github.com/Rikaremu/ytm-rpc/releases/latest";
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  banner.appendChild(link);
  return banner;
}

function makeListenAlongBar() {
  if (!bridgeConnected) return null;
  const st = bridgeStatus.tunnelStatus || "off";
  if (!settings.listenAlong && st === "off") return null;
  const url = bridgeStatus.tunnelUrl;
  if (st === "ready" && url && url.startsWith("https://")) {
    const bar = el("div", "la-bar");
    const cnt = bridgeStatus.listenerCount || 0;
    const isLiveAudio = bridgeStatus.listenMode === "webrtc";
    const prefix = isLiveAudio ? "Live Audio" : "Listen Along";
    const label = cnt > 0
      ? `${prefix} \u00b7 ${cnt} listening`
      : `${prefix} live`;
    const info = el("div", "la-info");
    info.title = url;
    info.appendChild(makeSVG("listen", 13));
    info.appendChild(el("span", "la-info-txt", label));
    const actions = el("div", "la-actions");
    const copyBtn = el("button", "la-btn", "Copy Link");
    copyBtn.type = "button";
    copyBtn.addEventListener("click", () => {
      copyTextSafe(url, () => {
        copyBtn.textContent = "Copied";
        copyBtn.classList.add("copied");
        setTimeout(() => {
          copyBtn.textContent = "Copy Link";
          copyBtn.classList.remove("copied");
        }, 1600);
      });
    });
    const openLink = el("a", "la-btn");
    openLink.href = url;
    openLink.target = "_blank";
    openLink.rel = "noopener noreferrer";
    openLink.title = "Open Listen Along page";
    openLink.setAttribute("aria-label", "Open Listen Along page");
    openLink.appendChild(makeSVG("link", 12));
    actions.appendChild(copyBtn);
    actions.appendChild(openLink);
    bar.appendChild(info);
    bar.appendChild(actions);
    return bar;
  }
  if (st === "starting") {
    const bar = el("div", "la-bar starting");
    const info = el("div", "la-info");
    info.appendChild(el("span", "la-dot"));
    info.appendChild(el("span", "la-info-txt", "Starting Listen Along tunnel\u2026"));
    bar.appendChild(info);
    return bar;
  }
  if (st === "error") {
    const bar = el("div", "la-bar error");
    const msg = bridgeStatus.tunnelError || "Listen Along tunnel unavailable";
    const info = el("div", "la-info");
    info.title = msg;
    info.appendChild(makeSVG("warn", 13));
    info.appendChild(el("span", "la-info-txt", msg));
    const actions = el("div", "la-actions");
    const retryBtn = el("button", "la-btn", "Retry");
    retryBtn.type = "button";
    retryBtn.addEventListener("click", () => {
      retryBtn.disabled = true;
      retryBtn.textContent = "Retrying\u2026";
      try {
        _br.runtime.sendMessage({ type: "POPUP_RETRY_TUNNEL" }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
      setTimeout(poll, 450);
    });
    actions.appendChild(retryBtn);
    bar.appendChild(info);
    bar.appendChild(actions);
    return bar;
  }
  return null;
}

// Settings panel
function makeToggle(checked, onChange) {
  const tog = el("label", "toggle");
  tog.draggable = false;
  const inp = document.createElement("input");
  inp.type = "checkbox";
  inp.checked = Boolean(checked);
  inp.addEventListener("change", () => onChange(inp.checked));
  // Never eat a click if the pointer drifts slightly off the 38px switch before mouseup
  tog.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    const startX = ev.clientX;
    const startY = ev.clientY;
    const startChecked = inp.checked;
    const onUp = (upEv) => {
      window.removeEventListener("pointerup", onUp, true);
      window.removeEventListener("pointercancel", onCancel, true);
      if (tog.contains(upEv.target)) return; // native label click will handle it
      const dx = upEv.clientX - startX;
      const dy = upEv.clientY - startY;
      if (Math.abs(dy) <= 24 && Math.abs(dx) <= 44) {
        const next = dx >= 10 ? true : (dx <= -10 ? false : !startChecked);
        if (next !== inp.checked) {
          inp.checked = next;
          inp.dispatchEvent(new Event("change"));
        }
      }
    };
    const onCancel = () => {
      window.removeEventListener("pointerup", onUp, true);
      window.removeEventListener("pointercancel", onCancel, true);
    };
    window.addEventListener("pointerup", onUp, true);
    window.addEventListener("pointercancel", onCancel, true);
  });
  tog.appendChild(inp);
  tog.appendChild(el("span", "slider"));
  return tog;
}

function makeToggleRow(title, desc, checked, onChange) {
  const row = el("div", "setting-row");
  const lbl = el("div", "setting-label");
  lbl.appendChild(el("div", "setting-name", title));
  lbl.appendChild(el("div", "setting-desc", desc));
  row.appendChild(lbl);
  row.appendChild(makeToggle(checked, onChange));
  return row;
}

function sendRpcSettings() {
  _br.runtime.sendMessage({
    type: "POPUP_SET_RPC_SETTINGS",
    showSessionTimer: settings.showSessionTimer !== false,
    showPaused: Boolean(settings.showPaused),
    showLyricsButton: Boolean(settings.showLyricsButton),
    showPlaybackRate: settings.showPlaybackRate !== false,
    statusDisplayType: settings.statusDisplayType || "details",
    cleanTitles: Boolean(settings.cleanTitles),
    ytmApp: settings.ytmApp === "youtube" ? "youtube" : "ytmusic",
    youtubeUseApp: settings.youtubeUseApp !== false,
    youtubeActivityType: settings.youtubeActivityType === "listening" ? "listening" : "watching",
  });
}

function makeSegmentedRow(title, desc, value, options, onChange) {
  const row = el("div", "setting-row");
  const lbl = el("div", "setting-label");
  lbl.appendChild(el("div", "setting-name", title));
  lbl.appendChild(el("div", "setting-desc", desc));
  const grp = el("div", "seg-group");
  const btns = [];
  for (const opt of options) {
    const isSel = opt.value === value;
    const b = el("button", "seg-btn" + (isSel ? " active" : ""), opt.label);
    b.type = "button";
    b.setAttribute("aria-pressed", isSel ? "true" : "false");
    b.addEventListener("click", () => {
      for (const other of btns) {
        other.classList.remove("active");
        other.setAttribute("aria-pressed", "false");
      }
      b.classList.add("active");
      b.setAttribute("aria-pressed", "true");
      onChange(opt.value);
    });
    btns.push(b);
    grp.appendChild(b);
  }
  row.appendChild(lbl);
  row.appendChild(grp);
  return row;
}

function flashSavedBtn(btn, label) {
  if (!btn) return;
  const orig = btn.dataset.origText || btn.textContent || "Save";
  btn.dataset.origText = orig;
  btn.textContent = label || "Saved";
  btn.classList.add("saved");
  if (btn._saveTimer) clearTimeout(btn._saveTimer);
  btn._saveTimer = setTimeout(() => {
    btn._saveTimer = null;
    btn.classList.remove("saved");
    btn.textContent = orig;
  }, 1300);
}

function renderSettings(scrollTargetId) {
  renderedView = "settings";
  const prevPanel = root.querySelector(".settings-panel");
  const prevScroll = prevPanel ? prevPanel.scrollTop : 0;

  clearRoot();
  dot.className      = bridgeConnected ? "dot" : "dot warn";
  hdrSub.textContent = "Settings";

  const wrap = el("div", "settings-wrap");
  const panel = el("div", "settings-panel");

  // Discord Status section
  panel.appendChild(el("div", "setting-section", "Discord Status"));
  panel.appendChild(makeSegmentedRow(
    "App Name",
    "Discord header ('YouTube' adds the icon)",
    settings.ytmApp === "youtube" ? "youtube" : "ytmusic",
    [
      { value: "ytmusic", label: "YT Music" },
      { value: "youtube", label: "YouTube" },
    ],
    (v) => { settings.ytmApp = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeSegmentedRow(
    "Sidebar Display",
    "Shown next to 'Listening to' in Discord",
    settings.statusDisplayType || "details",
    [
      { value: "details", label: "Song" },
      { value: "state",   label: "Artist" },
      { value: "name",    label: "App" },
    ],
    (v) => { settings.statusDisplayType = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeToggleRow(
    "Session Timer",
    "Show elapsed listening time on Discord",
    settings.showSessionTimer !== false,
    (v) => { settings.showSessionTimer = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeToggleRow(
    "Show When Paused",
    "Keep Paused badge on Discord (auto-hides after 10m)",
    Boolean(settings.showPaused),
    (v) => { settings.showPaused = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeToggleRow(
    "Playback Speed Badge",
    "Show 1.25x speed tag on Discord when not at 1x",
    settings.showPlaybackRate !== false,
    (v) => { settings.showPlaybackRate = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeToggleRow(
    "Clean Track Titles",
    "Strip (Official Video) and upload tags on Discord",
    Boolean(settings.cleanTitles),
    (v) => { settings.cleanTitles = v; sendRpcSettings(); }
  ));
  panel.appendChild(makeToggleRow(
    "Search Lyrics Button",
    "Add lyrics search link when Listen Along is off",
    Boolean(settings.showLyricsButton),
    (v) => { settings.showLyricsButton = v; sendRpcSettings(); }
  ));

  // Listen Along section
  panel.appendChild(el("div", "setting-section", "Listen Along"));
  panel.appendChild(makeToggleRow(
    "Listen Along",
    "Share live stream link via Cloudflare",
    Boolean(settings.listenAlong),
    (v) => {
      settings.listenAlong = v;
      _br.runtime.sendMessage({ type: "POPUP_SET_LISTEN_ALONG", value: v });
      renderSettings(v ? "sec-sync-mode" : null);
    }
  ));

  // Sub-sections shown when Listen Along is enabled
  if (settings.listenAlong) {
    // Sync Mode (YouTube Sync 0.05x+PLL vs Live Audio P2P WebRTC) - updates in-place with zero scroll jump!
    const modeSec = el("div", "pw-settings sub-reveal");
    modeSec.id = "sec-sync-mode";
    const modeDetails = el("div");
    const renderModeDetails = (animate) => {
      while (modeDetails.firstChild) modeDetails.removeChild(modeDetails.firstChild);
      const curMode = settings.listenAlongMode === "webrtc" ? "webrtc" : "youtube";
      const curBitrate = (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128;
      const infoBox = el("div", "info-box" + (curMode === "webrtc" ? " webrtc" : "") + (animate ? " sub-reveal" : ""));
      if (curMode === "webrtc") {
        const titleRow = el("div", "info-box-title");
        titleRow.appendChild(el("span", "info-box-dot"));
        titleRow.appendChild(el("span", null, "Live Audio Stream (WebRTC P2P \u00b7 Beta)"));
        infoBox.appendChild(titleRow);
        infoBox.appendChild(el(
          "div",
          null,
          `Captures your tab's audio and streams ${curBitrate} kbps Hi-Fi stereo Opus via a 1\u21924\u219216 peer relay tree. Syncs any speed (>2x), pitch/EQ, embed-blocked tracks, and skips listener ads.`
        ));
        infoBox.appendChild(el(
          "div",
          "info-box-note",
          `Needs: ~${curBitrate}-${curBitrate * 4} kbps host upload while playing + public STUN (direct P2P shares IP with room peers). Strict CGNAT/mobile listeners auto-fall back to YT Sync.`
        ));
      } else {
        const titleRow = el("div", "info-box-title");
        titleRow.appendChild(el("span", "info-box-dot"));
        titleRow.appendChild(el("span", null, "YouTube Sync (0.05x + Smooth PLL \u00b7 Recommended)"));
        infoBox.appendChild(titleRow);
        infoBox.appendChild(el(
          "div",
          null,
          "Friends load the track in YouTube's embed synced to your clock with ping compensation. Natively locks 0.05x speeds (1.15x, 1.65x) and smoothly nudges in-between speeds (e.g. 1.69x)."
        ));
        infoBox.appendChild(el(
          "div",
          "info-box-note",
          "Needs: zero host upload bandwidth; works reliably behind any ISP/CGNAT. Uploader-blocked tracks show synced progress only."
        ));
      }
      modeDetails.appendChild(infoBox);

      if (curMode === "webrtc") {
        const brWrap = el("div", "sub-seg-wrap" + (animate ? " sub-reveal" : ""));
        const brRow = makeSegmentedRow(
          "Audio Quality",
          "Opus stereo bitrate (higher uses more upload)",
          String(curBitrate),
          [
            { value: "96",  label: "96k" },
            { value: "128", label: "128k" },
            { value: "192", label: "192k" },
          ],
          (v) => {
            const n = Number(v);
            settings.rtcBitrate = (n === 96 || n === 192) ? n : 128;
            _br.runtime.sendMessage({
              type: "POPUP_SET_LISTEN_MODE",
              mode: "webrtc",
              bitrate: settings.rtcBitrate,
              maxListeners: settings.maxListeners || 100,
            });
            renderModeDetails(false);
          }
        );
        brRow.style.padding = "0";
        brRow.style.borderBottom = "none";
        brWrap.appendChild(brRow);
        modeDetails.appendChild(brWrap);
      }

      // Editable Max Listeners (auto-capped at 200 in YT Sync on Cloudflare; custom higher limit in Live Audio)
      const limWrap = el("div", "sub-seg-wrap");
      limWrap.appendChild(el("div", "setting-name", "Max Listeners"));
      limWrap.appendChild(el(
        "div",
        "setting-desc",
        curMode === "webrtc"
          ? "Custom room limit (as high as your PC & peers can handle)"
          : "Concurrent room limit (auto-capped at 200 on Cloudflare YT Sync)"
      ));
      const rawLim = Math.floor(Number(settings.maxListeners)) || 100;
      const effLim = curMode === "webrtc" ? Math.max(1, Math.min(10000, rawLim)) : Math.max(1, Math.min(200, rawLim));
      const limRow = el("div", "pw-input-row");
      const limInput = document.createElement("input");
      limInput.type = "number";
      limInput.className = "pw-field";
      limInput.min = "1";
      limInput.max = curMode === "webrtc" ? "10000" : "200";
      limInput.step = "1";
      limInput.value = String(effLim);
      limInput.setAttribute("aria-label", "Maximum concurrent listeners");
      const limSave = el("button", "pw-save", "Save");
      limSave.type = "button";
      const limStatus = el("div", "pw-status");
      const updateLimStatus = (val, wasClamped) => {
        if (wasClamped) {
          limStatus.className = "pw-status warn";
          limStatus.textContent = "Auto-adjusted to 200 (max for YT Sync on Cloudflare)";
        } else if (curMode === "webrtc" && val > 200) {
          limStatus.className = "pw-status warn";
          limStatus.textContent = `Limit set to ${val} - higher rooms add relay hops & signaling load`;
        } else if (curMode === "youtube" && rawLim > 200) {
          limStatus.className = "pw-status warn";
          limStatus.textContent = "Capped at 200 while in YT Sync mode";
        } else {
          limStatus.className = "pw-status active";
          limStatus.textContent = `Allowing up to ${val} listener${val === 1 ? "" : "s"}`;
        }
      };
      updateLimStatus(effLim, false);
      const applyMaxListeners = () => {
        const parsed = Math.floor(Number(limInput.value));
        if (!Number.isFinite(parsed) || parsed < 1) {
          limStatus.className = "pw-status err";
          limStatus.textContent = "Enter a number of at least 1";
          return;
        }
        const cap = curMode === "webrtc" ? 10000 : 200;
        const clamped = Math.min(cap, parsed);
        const wasClamped = (curMode !== "webrtc" && parsed > 200);
        limInput.value = String(clamped);
        settings.maxListeners = clamped;
        _br.runtime.sendMessage({
          type: "POPUP_SET_LISTEN_MODE",
          mode: curMode,
          bitrate: curBitrate,
          maxListeners: clamped,
        });
        updateLimStatus(clamped, wasClamped);
        flashSavedBtn(limSave, wasClamped ? "Capped" : "Saved");
      };
      limSave.addEventListener("click", applyMaxListeners);
      limInput.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); applyMaxListeners(); }
      });
      limInput.addEventListener("change", () => {
        const parsed = Math.floor(Number(limInput.value));
        if (curMode !== "webrtc" && Number.isFinite(parsed) && parsed > 200) {
          limInput.value = "200";
        }
      });
      limRow.appendChild(limInput);
      limRow.appendChild(limSave);
      limWrap.appendChild(limRow);
      limWrap.appendChild(limStatus);
      modeDetails.appendChild(limWrap);
    };

    const modeRow = makeSegmentedRow(
      "Sync Mode",
      "How listeners hear your music",
      settings.listenAlongMode === "webrtc" ? "webrtc" : "youtube",
      [
        { value: "youtube", label: "YT Sync" },
        { value: "webrtc",  label: "Live Audio" },
      ],
      (v) => {
        settings.listenAlongMode = v;
        const rawLim = Math.floor(Number(settings.maxListeners)) || 100;
        const sendLim = v === "webrtc" ? Math.max(1, Math.min(10000, rawLim)) : Math.max(1, Math.min(200, rawLim));
        _br.runtime.sendMessage({
          type: "POPUP_SET_LISTEN_MODE",
          mode: v,
          bitrate: (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128,
          maxListeners: sendLim,
        });
        renderModeDetails(true);
        modeSec.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    );
    modeRow.style.padding = "0";
    modeRow.style.borderBottom = "none";
    modeSec.appendChild(modeRow);
    renderModeDetails(false);
    modeSec.appendChild(modeDetails);
    panel.appendChild(modeSec);

    // On-Screen Host Reactions toggle
    const reactSec = el("div", "pw-settings");
    const reactTop = el("div", "pw-toggle-row");
    const reactLbl = el("div");
    reactLbl.appendChild(el("div", "setting-name", "On-Screen Reactions"));
    reactLbl.appendChild(el("div", "setting-desc", "Show friends' emoji reactions on YouTube Music"));
    const reactTog = makeToggle(settings.showHostReactions !== false, (v) => {
      settings.showHostReactions = v;
      _br.runtime.sendMessage({ type: "POPUP_SET_HOST_REACTIONS", value: settings.showHostReactions });
    });
    reactTop.appendChild(reactLbl);
    reactTop.appendChild(reactTog);
    reactSec.appendChild(reactTop);
    panel.appendChild(reactSec);

    // Optional Host Display Name
    const hnSec = el("div", "pw-settings");
    hnSec.appendChild(el("div", "setting-name", "Host Display Name"));
    hnSec.appendChild(el("div", "setting-desc", "Optional name shown to listeners (leave blank for anonymous)"));
    const hnRow = el("div", "pw-input-row");
    const hnInput = document.createElement("input");
    hnInput.type = "text";
    hnInput.className = "pw-field";
    hnInput.maxLength = 32;
    hnInput.autocomplete = "off";
    hnInput.placeholder = "e.g. Rika";
    hnInput.value = settings.hostName || "";
    const hnSave = el("button", "pw-save", "Save");
    hnSave.type = "button";
    const hnStatus = el(
      "div",
      "pw-status" + (settings.hostName ? " active" : ""),
      settings.hostName ? ("Showing as: with " + settings.hostName) : "No display name set"
    );
    const applyHostName = () => {
      const val = hnInput.value.trim().slice(0, 32);
      settings.hostName = val;
      _br.runtime.sendMessage({ type: "POPUP_SET_HOST_NAME", hostName: val });
      if (val) {
        hnStatus.className = "pw-status active";
        hnStatus.textContent = "Saved! Showing as: with " + val;
      } else {
        hnStatus.className = "pw-status";
        hnStatus.textContent = "Cleared (anonymous room)";
      }
      flashSavedBtn(hnSave, val ? "Saved" : "Cleared");
    };
    hnSave.addEventListener("click", applyHostName);
    hnInput.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); applyHostName(); }
    });
    hnRow.appendChild(hnInput);
    hnRow.appendChild(hnSave);
    hnSec.appendChild(hnRow);
    hnSec.appendChild(hnStatus);
    panel.appendChild(hnSec);
    // Room Password
    const pwSec = el("div", "pw-settings");
    pwSec.id = "sec-room-pw";
    const pwTop = el("div", "pw-toggle-row");
    const pwLbl = el("div");
    pwLbl.appendChild(el("div", "setting-name", "Room Password"));
    pwLbl.appendChild(el("div", "setting-desc", "Require a password to join Listen Along"));
    const pwTog = makeToggle(Boolean(settings.roomPasswordEnabled), (v) => {
      settings.roomPasswordEnabled = v;
      _br.runtime.sendMessage({
        type: "POPUP_SET_ROOM_PASSWORD",
        enabled: settings.roomPasswordEnabled,
        password: settings.roomPassword || "",
      });
      renderSettings(settings.roomPasswordEnabled ? "sec-room-pw" : null);
    });
    pwTop.appendChild(pwLbl);
    pwTop.appendChild(pwTog);
    pwSec.appendChild(pwTop);

    if (settings.roomPasswordEnabled) {
      const inputRow = el("div", "pw-input-row");
      const pwInput = document.createElement("input");
      pwInput.type = "password";
      pwInput.className = "pw-field";
      pwInput.maxLength = 64;
      pwInput.autocomplete = "off";
      pwInput.placeholder = "Enter room password...";
      pwInput.value = settings.roomPassword || "";

      const eyeBtn = el("button", "pw-eye");
      eyeBtn.type = "button";
      eyeBtn.title = "Show or hide password";
      eyeBtn.appendChild(makeSVG("eye", 14));
      eyeBtn.addEventListener("click", () => {
        pwInput.type = pwInput.type === "password" ? "text" : "password";
      });

      const saveBtn = el("button", "pw-save", "Save");
      saveBtn.type = "button";

      const statusEl = el(
        "div",
        "pw-status" + (settings.roomPassword ? " active" : ""),
        settings.roomPassword
          ? "Password active (saved locally)"
          : "Enter a password and click Save to lock the room"
      );

      const applyPassword = () => {
        const val = pwInput.value.slice(0, 64);
        settings.roomPassword = val;
        _br.runtime.sendMessage({
          type: "POPUP_SET_ROOM_PASSWORD",
          enabled: true,
          password: val,
        });
        if (val) {
          statusEl.className = "pw-status active";
          statusEl.textContent = "Password saved (active listeners must re-enter)";
        } else {
          statusEl.className = "pw-status";
          statusEl.textContent = "Empty password: room is currently unlocked";
        }
        flashSavedBtn(saveBtn, val ? "Saved" : "Cleared");
      };

      saveBtn.addEventListener("click", applyPassword);
      pwInput.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          applyPassword();
        }
      });

      inputRow.appendChild(pwInput);
      inputRow.appendChild(eyeBtn);
      inputRow.appendChild(saveBtn);
      pwSec.appendChild(inputRow);
      pwSec.appendChild(statusEl);
    }
    panel.appendChild(pwSec);

    // Custom Cloudflare Tunnel
    const ctSec = el("div", "pw-settings");
    ctSec.id = "sec-custom-tunnel";
    const ctTop = el("div", "pw-toggle-row");
    const ctLbl = el("div");
    ctLbl.appendChild(el("div", "setting-name", "Custom Tunnel"));
    ctLbl.appendChild(el("div", "setting-desc", "Use your own Cloudflare Tunnel & permanent domain"));
    const ctTog = makeToggle(Boolean(settings.customTunnelEnabled), (v) => {
      settings.customTunnelEnabled = v;
      _br.runtime.sendMessage({
        type: "POPUP_SET_TUNNEL_CONFIG",
        enabled: settings.customTunnelEnabled,
        url: settings.customTunnelUrl || "",
        token: settings.customTunnelToken || "",
      });
      renderSettings(settings.customTunnelEnabled ? "sec-custom-tunnel" : null);
    });
    ctTop.appendChild(ctLbl);
    ctTop.appendChild(ctTog);
    ctSec.appendChild(ctTop);

    if (settings.customTunnelEnabled) {
      const stack = el("div", "pw-stack");

      const urlInput = document.createElement("input");
      urlInput.type = "url";
      urlInput.className = "pw-field";
      urlInput.maxLength = 128;
      urlInput.autocomplete = "off";
      urlInput.placeholder = "https://listen.yourdomain.com";
      urlInput.value = settings.customTunnelUrl || "";

      const tokRow = el("div", "pw-input-row");
      tokRow.style.marginTop = "0";
      const tokInput = document.createElement("input");
      tokInput.type = "password";
      tokInput.className = "pw-field";
      tokInput.maxLength = 1024;
      tokInput.autocomplete = "off";
      tokInput.placeholder = "Cloudflare Tunnel token...";
      tokInput.value = settings.customTunnelToken || "";

      const tokEye = el("button", "pw-eye");
      tokEye.type = "button";
      tokEye.title = "Show or hide token";
      tokEye.appendChild(makeSVG("eye", 14));
      tokEye.addEventListener("click", () => {
        tokInput.type = tokInput.type === "password" ? "text" : "password";
      });

      const ctSave = el("button", "pw-save", "Save");
      ctSave.type = "button";

      const isConfigured = isValidCustomTunnelUrl(settings.customTunnelUrl) && Boolean(settings.customTunnelToken);
      const ctStatus = el(
        "div",
        "pw-status" + (isConfigured ? " active" : ""),
        isConfigured
          ? "Custom tunnel configured (point hostname to http://127.0.0.1:28452)"
          : "Point your Cloudflare Tunnel hostname to http://127.0.0.1:28452"
      );

      const applyTunnel = () => {
        const u = urlInput.value.trim().replace(/\/+$/, "").slice(0, 128);
        const t = tokInput.value.trim().slice(0, 1024);
        if (!isValidCustomTunnelUrl(u)) {
          ctStatus.className = "pw-status err";
          ctStatus.textContent = "Enter a valid https:// domain (e.g. https://listen.example.com)";
          return;
        }
        if (!t) {
          ctStatus.className = "pw-status err";
          ctStatus.textContent = "Enter your Cloudflare Tunnel token";
          return;
        }
        settings.customTunnelUrl = u;
        settings.customTunnelToken = t;
        _br.runtime.sendMessage({
          type: "POPUP_SET_TUNNEL_CONFIG",
          enabled: true,
          url: u,
          token: t,
        });
        ctStatus.className = "pw-status active";
        ctStatus.textContent = "Saved! Restarting tunnel with " + u;
        flashSavedBtn(ctSave, "Saved");
      };

      ctSave.addEventListener("click", applyTunnel);
      tokInput.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); applyTunnel(); }
      });

      tokRow.appendChild(tokInput);
      tokRow.appendChild(tokEye);
      tokRow.appendChild(ctSave);
      stack.appendChild(urlInput);
      stack.appendChild(tokRow);
      ctSec.appendChild(stack);
      ctSec.appendChild(ctStatus);
    }
    panel.appendChild(ctSec);
  }

  // General section
  panel.appendChild(el("div", "setting-section", "General"));
  panel.appendChild(makeToggleRow(
    "YouTube.com Support",
    "Enable Rich Presence on regular YouTube videos",
    Boolean(settings.youtubeEnabled),
    (v) => {
      settings.youtubeEnabled = v;
      _br.runtime.sendMessage({ type: "POPUP_SET_YOUTUBE", value: v });
      renderSettings(v ? "sec-yt-support" : null);
    }
  ));
  if (settings.youtubeEnabled) {
    const ytAppSec = el("div", "pw-settings sub-reveal");
    ytAppSec.id = "sec-yt-support";
    const ytAppRow = makeSegmentedRow(
      "App Name",
      "Discord header for youtube.com",
      settings.youtubeUseApp !== false ? "youtube" : "ytmusic",
      [
        { value: "youtube", label: "YouTube" },
        { value: "ytmusic", label: "YT Music" },
      ],
      (v) => { settings.youtubeUseApp = (v === "youtube"); sendRpcSettings(); }
    );
    ytAppRow.style.padding = "0";
    ytAppRow.style.borderBottom = "none";
    ytAppSec.appendChild(ytAppRow);
    panel.appendChild(ytAppSec);

    const ytActSec = el("div", "pw-settings sub-reveal");
    const ytActRow = makeSegmentedRow(
      "Activity Type",
      "Status verb for YouTube videos",
      settings.youtubeActivityType === "listening" ? "listening" : "watching",
      [
        { value: "watching",  label: "Watching" },
        { value: "listening", label: "Listening" },
      ],
      (v) => { settings.youtubeActivityType = v; sendRpcSettings(); }
    );
    ytActRow.style.padding = "0";
    ytActRow.style.borderBottom = "none";
    ytActSec.appendChild(ytActRow);
    panel.appendChild(ytActSec);
  }
  panel.appendChild(el(
    "div",
    "setting-hint",
    "Tip: You can bind Play/Pause, Skip & Toggle RPC hotkeys in your browser's extension shortcuts."
  ));

  const bar = el("div", "settings-bar");
  const backBtn = el("button", "ctrl-btn ctrl-small", "\u2190 Back");
  backBtn.type = "button";
  backBtn.addEventListener("click", () => {
    showSettings = false;
    redraw();
  });
  bar.appendChild(backBtn);
  bar.appendChild(el("span", "settings-esc", "Esc to close"));

  wrap.appendChild(panel);
  wrap.appendChild(bar);
  root.appendChild(wrap);

  // Restore exact scroll offset so toggling sections never throws the user back to the top
  panel.scrollTop = prevScroll;
  if (scrollTargetId) {
    const targetEl = document.getElementById(scrollTargetId);
    if (targetEl) {
      targetEl.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }
}

// Render helpers
function makeQuickListenAlongBtn() {
  const on = Boolean(settings.listenAlong);
  const btn = el("button", "ctrl-btn la-quick-btn" + (on ? " on" : ""));
  btn.type = "button";
  btn.title = on ? "Turn off Listen Along" : "Start Listen Along";
  btn.setAttribute("aria-label", btn.title);
  btn.appendChild(makeSVG("listen", 14));
  btn.addEventListener("click", () => {
    settings.listenAlong = !settings.listenAlong;
    _br.runtime.sendMessage({ type: "POPUP_SET_LISTEN_ALONG", value: settings.listenAlong });
    redraw();
    setTimeout(poll, 450);
  });
  return btn;
}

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

function stopProgTimer() {
  if (progTimer !== null) {
    clearInterval(progTimer);
    progTimer = null;
  }
}

// Render: empty
function renderEmpty(cleared) {
  renderedView = "empty";
  stopProgTimer();
  clearRoot();

  if (!bridgeConnected) {
    dot.className         = "dot warn";
    hdrSub.textContent    = "Companion app required";
    footerTxt.textContent = "Bridge disconnected";
    root.appendChild(makeBridgeNotice(false));
  } else {
    if (bridgeStatus.discordConnected === false) {
      dot.className         = "dot warn";
      hdrSub.textContent    = "Discord not running";
      footerTxt.textContent = "Waiting for Discord";
    } else {
      dot.className         = "dot off";
      hdrSub.textContent    = "Not playing";
      footerTxt.textContent = "Idle";
    }
    if (bridgeVersion && isVersionOlder(bridgeVersion, MIN_BRIDGE_VERSION)) {
      root.appendChild(makeUpdateNotice());
    }
    const laBar = makeListenAlongBar();
    if (laBar) root.appendChild(laBar);
    const wrap = el("div", "empty");
    const emptyIcon = el("div", "empty-icon");
    emptyIcon.appendChild(makeSVG("music", 22));
    wrap.appendChild(emptyIcon);
    wrap.appendChild(el("div", null, "No song playing"));
    const hint = el("div", null, "Open YouTube Music and play a track");
    hint.style.marginTop = "5px"; hint.style.fontSize = "11px"; hint.style.color = "#8e8e8e";
    wrap.appendChild(hint);
    root.appendChild(wrap);
  }

  const ctrl = el("div", "controls");
  if (cleared) {
    const btn = el("button", "ctrl-btn ctrl-small", "Resume RPC");
    btn.addEventListener("click", () => {
      manuallyClear = false;
      _br.runtime.sendMessage({ type: "POPUP_RESUME" });
      redraw();
    });
    ctrl.appendChild(btn);
  }
  ctrl.appendChild(el("div", "ctrl-spacer"));
  if (bridgeConnected) ctrl.appendChild(makeQuickListenAlongBtn());
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);
}

// Render: error
function renderError() {
  renderedView = "error";
  stopProgTimer();
  dot.className         = "dot off";
  hdrSub.textContent    = "Extension disconnected";
  footerTxt.textContent = "Unavailable";
  clearRoot();
  const wrap = el("div", "empty");
  const errIcon = el("div", "empty-icon");
  errIcon.appendChild(makeSVG("warn", 22));
  wrap.appendChild(errIcon);
  wrap.appendChild(el("div", null, "Background service unavailable"));
  const hint = el("div", null, "Reload the extension or click Retry below");
  hint.style.marginTop = "5px"; hint.style.fontSize = "11px"; hint.style.color = "#8e8e8e";
  wrap.appendChild(hint);
  root.appendChild(wrap);
  const ctrl = el("div", "controls");
  const retryBtn = el("button", "btn-retry", "Retry");
  retryBtn.addEventListener("click", () => retryBridgeConnection(retryBtn));
  ctrl.appendChild(retryBtn);
  ctrl.appendChild(el("div", "ctrl-spacer"));
  if (bridgeConnected) ctrl.appendChild(makeQuickListenAlongBtn());
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);
}

// Render: player
function renderPlayer(state, cleared) {
  renderedView = "player";
  if (!bridgeConnected) {
    dot.className         = "dot warn";
    hdrSub.textContent    = state.paused ? "Paused (No bridge)" : "Playing (No bridge)";
    footerTxt.textContent = "Bridge disconnected";
  } else if (bridgeStatus.discordConnected === false) {
    dot.className         = "dot warn";
    hdrSub.textContent    = "Discord not running";
    footerTxt.textContent = "Waiting for Discord";
  } else {
    dot.className         = state.paused ? "dot" : "dot on";
    hdrSub.textContent    = state.paused ? "Paused" : "Listening";
    footerTxt.textContent = cleared ? "RPC stopped" : (state.paused ? "Paused" : "Active");
  }
  clearRoot();

  if (!bridgeConnected) {
    root.appendChild(makeBridgeNotice(true));
  } else if (bridgeVersion && isVersionOlder(bridgeVersion, MIN_BRIDGE_VERSION)) {
    root.appendChild(makeUpdateNotice());
  }
  const laBar = makeListenAlongBar();
  if (laBar) root.appendChild(laBar);

  // Art
  const artWrap = el("div", "art-wrap");
  if (isSafeArtworkUrl(state.artworkUrl)) {
    const img = document.createElement("img");
    img.className = "art"; img.alt = "art";
    img.setAttribute("src", state.artworkUrl);
    img.addEventListener("error", function() { img.replaceWith(makeArtPlaceholder()); });
    artWrap.appendChild(img);
  } else {
    artWrap.appendChild(makeArtPlaceholder());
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
    const btnOpen = el("button", "ctrl-btn ctrl-small");
    btnOpen.title = state.source === "youtube" ? "Open in YouTube" : "Open in YouTube Music";
    btnOpen.appendChild(makeSVG("link", 14));
    btnOpen.appendChild(document.createTextNode(" Open"));
    btnOpen.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_OPEN_TAB" }));
    ctrl.appendChild(btnOpen);
  }

  // Stop / Resume RPC button (updates immediately without waiting for poll)
  const rpcLabel = cleared ? "Resume RPC" : "Stop RPC";
  const btnRpc = el("button", "ctrl-btn ctrl-small" + (cleared ? "" : " danger"), rpcLabel);
  btnRpc.addEventListener("click", () => {
    if (cleared) {
      manuallyClear = false;
      _br.runtime.sendMessage({ type: "POPUP_RESUME" });
    } else {
      manuallyClear = true;
      _br.runtime.sendMessage({ type: "POPUP_CLEAR" });
    }
    redraw();
  });
  ctrl.appendChild(btnRpc);
  if (bridgeConnected) ctrl.appendChild(makeQuickListenAlongBtn());
  ctrl.appendChild(makeGearBtn());
  root.appendChild(ctrl);

  // Events
  btnPrev.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_PREV" }));
  btnNext.addEventListener("click", () => _br.runtime.sendMessage({ type: "POPUP_NEXT" }));
  btnPlay.addEventListener("click", () => {
    _br.runtime.sendMessage({ type: "POPUP_PLAYPAUSE" });
    snapshot.currentTime = liveTime();
    snapshotAt = Date.now();
    snapshot.paused = !snapshot.paused;
    while (btnPlay.firstChild) btnPlay.removeChild(btnPlay.firstChild);
    btnPlay.appendChild(makeSVG(snapshot.paused ? "play" : "pause"));
    const sp = document.getElementById("spin");
    if (sp) sp.className = "spin-ring" + (snapshot.paused ? "" : " playing");
    updateProgressUI();
    if (snapshot.paused) stopProgTimer();
    else startProgTimer();
  });
  progWrap.addEventListener("click", function(e) {
    if (!state.duration || state.isLive) return;
    const rect = progWrap.getBoundingClientRect();
    snapshot.currentTime = Math.floor(Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * state.duration);
    snapshotAt = Date.now();
    _br.runtime.sendMessage({ type: "POPUP_SEEK", time: snapshot.currentTime });
    updateProgressUI();
  });

  // Throttled progress updates (250ms while playing, 0 timers when paused or live)
  function updateProgressUI() {
    const fill = document.getElementById("prog-fill"), thumb = document.getElementById("prog-thumb");
    const tC   = document.getElementById("t-cur");
    if (!fill) { stopProgTimer(); return; }
    if (snapshot && snapshot.isLive) {
      fill.style.width = "100%";
      if (thumb) thumb.style.left = "100%";
      if (tC) tC.textContent = "\u25cf LIVE";
      stopProgTimer();
      return;
    }
    const cur = liveTime(), pct = Math.min(100, cur / ((snapshot && snapshot.duration) || 1) * 100);
    fill.style.width = pct + "%";
    if (thumb) thumb.style.left = pct + "%";
    if (tC)    tC.textContent   = fmt(cur);
  }
  function startProgTimer() {
    stopProgTimer();
    if (snapshot && !snapshot.paused && !snapshot.isLive) {
      progTimer = setInterval(updateProgressUI, 250);
    }
  }
  updateProgressUI();
  startProgTimer();
}

// Central redraw using local state
function redraw() {
  if (showSettings) { stopProgTimer(); renderSettings(); return; }
  if (snapshot && snapshot.type === "STATE") {
    renderPlayer(snapshot, manuallyClear);
  } else {
    renderEmpty(manuallyClear);
  }
}

document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && showSettings) {
    showSettings = false;
    redraw();
  }
});

// Poll loop
function poll() {
  try {
    _br.runtime.sendMessage({ type: "POPUP_GET_STATE" }, function(resp) {
      if (_br.runtime.lastError || !resp) {
        renderError();
        return;
      }
      const state = resp.state, mc = Boolean(resp.manuallyClear);
      const prevBridge = bridgeConnected;
      const prevBridgeVer = bridgeVersion;
      const prevMc = manuallyClear;
      const prevStatusSig = JSON.stringify(bridgeStatus);
      if (resp.settings) settings = Object.assign(settings, resp.settings);
      if (resp.bridgeStatus) bridgeStatus = Object.assign(bridgeStatus, resp.bridgeStatus);
      bridgeConnected = Boolean(resp.bridgeConnected);
      bridgeError = resp.bridgeError || null;
      bridgeVersion = typeof resp.bridgeVersion === "string" ? resp.bridgeVersion : null;
      manuallyClear = mc;
      if (!bridgeConnected && fastPollTimers.length === 0) {
        scheduleFastBridgePoll();
      } else if (bridgeConnected && fastPollTimers.length > 0) {
        for (const id of fastPollTimers) clearTimeout(id);
        fastPollTimers = [];
      }
      const bridgeChanged = prevBridge !== bridgeConnected ||
        prevBridgeVer !== bridgeVersion ||
        prevMc !== mc ||
        prevStatusSig !== JSON.stringify(bridgeStatus);

      if (state && state.type === "STATE") {
        const changed = renderedView !== "player" || bridgeChanged || !snapshot ||
          snapshot.title !== state.title ||
          snapshot.artist !== state.artist ||
          snapshot.paused !== state.paused ||
          Boolean(snapshot.isLive) !== Boolean(state.isLive);
        snapshot = state;
        snapshotAt = Date.now();
        if (changed && !showSettings) renderPlayer(state, mc);
      } else {
        const hadPlayer = snapshot !== null;
        snapshot = null;
        if (!showSettings && (renderedView !== "empty" || hadPlayer || bridgeChanged)) renderEmpty(mc);
      }
    });
  } catch (e) {
    renderError();
  }
}

poll();
setTimeout(poll, 350);
setInterval(poll, 3000);
