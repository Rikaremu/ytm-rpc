(function () {
  "use strict";

  if (window.__ytmRpcContentLoaded) return;
  window.__ytmRpcContentLoaded = true;

  const _br = (typeof browser !== 'undefined' ? browser : chrome);

  let lastSent = null;
  let isYoutubeEnabled = false;
  let rtcBitrateKbps = 128;
  let lastKnownVideoId = null;
  let lastKnownTrackKey = "";

  function sanitizeRtcBitrate(v) {
    const n = Number(v);
    return (n === 96 || n === 192) ? n : 128;
  }

  // Initialize settings
  _br.runtime.sendMessage({ type: "GET_SETTINGS" }, (r) => {
    if (r) {
      if (r.youtubeEnabled !== undefined) isYoutubeEnabled = r.youtubeEnabled;
      if (r.rtcBitrate !== undefined) rtcBitrateKbps = sanitizeRtcBitrate(r.rtcBitrate);
    }
  });

  function isNormalYoutube() {
    return window.location.hostname === "www.youtube.com";
  }

  function isYoutubeShort() {
    return isNormalYoutube() && window.location.pathname.startsWith("/shorts/");
  }

  // Pick the actual main/miniplayer <video>, ignoring homepage hover-preview videos
  function getPrimaryVideo() {
    const preferred = document.querySelectorAll(
      "#movie_player video, ytmusic-player video, video.html5-main-video"
    );
    for (const v of preferred) {
      if (!v.paused && v.readyState > 0) return v;
    }
    for (const v of preferred) {
      if (v.currentSrc || v.readyState > 0) return v;
    }
    const all = document.querySelectorAll("video");
    for (const v of all) {
      if (!v.paused && v.readyState > 0) return v;
    }
    return preferred[0] || all[0] || null;
  }

  function extractVideoIdFromUrl(str) {
    if (!str || typeof str !== "string") return null;
    try {
      const u = new URL(str, window.location.origin);
      const v = u.searchParams.get("v");
      if (v && /^[a-zA-Z0-9_-]{11}$/.test(v)) return v;
    } catch (_) {}
    const m = str.match(/[?&]v=([a-zA-Z0-9_-]{11})/);
    if (m) return m[1];
    const thumb = str.match(/\/vi(?:_webp)?\/([a-zA-Z0-9_-]{11})\//);
    if (thumb) return thumb[1];
    return null;
  }

  // Reliably find current videoId even when YouTube Music is minimized (miniplayer on Home/Library)
  function getCurrentVideoId(title, artist, artworkUrl) {
    // 1. Page URL (?v=...)
    let vid = extractVideoIdFromUrl(window.location.href);
    if (vid) return vid;

    // 2. Embedded player / miniplayer links (stay populated while minimized)
    const linkSelectors = [
      '#movie_player a.ytp-title-link[href*="v="]',
      'a.ytp-title-link[href*="v="]',
      'ytmusic-player a[href*="v="]',
      'ytmusic-player-bar a[href*="watch?v="]',
      'ytmusic-player-bar a[href*="v="]',
      'ytmusic-player-queue-item[selected] a[href*="v="]',
      '#movie_player a[href*="v="]',
    ];
    for (const sel of linkSelectors) {
      const el = document.querySelector(sel);
      if (el && el.href) {
        vid = extractVideoIdFromUrl(el.href);
        if (vid) return vid;
      }
    }

    // 3. Custom element attributes / meta tags
    const ytmPlayer = document.querySelector("ytmusic-player[video-id]");
    if (ytmPlayer) {
      const attr = ytmPlayer.getAttribute("video-id");
      if (attr && /^[a-zA-Z0-9_-]{11}$/.test(attr)) return attr;
    }
    if (isNormalYoutube()) {
      const metaId = document.querySelector('meta[itemprop="videoId"]');
      if (metaId && metaId.content && /^[a-zA-Z0-9_-]{11}$/.test(metaId.content)) {
        return metaId.content;
      }
    }

    // 4. Artwork URL (works for all i.ytimg.com/vi/<ID>/... thumbnails)
    vid = extractVideoIdFromUrl(artworkUrl);
    if (vid) return vid;

    const barImg = document.querySelector("ytmusic-player-bar img.image, ytmusic-player-bar #thumbnail img");
    if (barImg && barImg.src) {
      vid = extractVideoIdFromUrl(barImg.src);
      if (vid) return vid;
    }

    // 5. Same-track cache (handles minimizing a Song-mode track without changing tracks)
    const trackKey = `${title}::${artist}`;
    if (trackKey !== "::" && trackKey === lastKnownTrackKey && lastKnownVideoId) {
      return lastKnownVideoId;
    }

    return null;
  }

  function cleanSongUrl(videoId) {
    if (videoId) {
      return window.location.origin + "/watch?v=" + videoId;
    }
    return window.location.href;
  }

  function getExplicitBehindLive() {
    // Only trust an explicit negative DVR readout (e.g. "-5:12:30") from YouTube's player UI.
    // Do NOT use video.seekable.end on YTM because MSE pads it ~1h ahead of the live edge.
    const timeEls = document.querySelectorAll(
      "#movie_player .ytp-time-current, ytmusic-player-bar .time-info"
    );
    for (const el of timeEls) {
      const txt = (el.textContent || "").trim();
      const m = txt.match(/^-(\d+):(\d{2})(?::(\d{2}))?$/);
      if (m) {
        return m[3] !== undefined
          ? parseInt(m[1], 10) * 3600 + parseInt(m[2], 10) * 60 + parseInt(m[3], 10)
          : parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
      }
    }
    return null;
  }

  function detectIsLive(video) {
    if (video && video.duration === Infinity) return true;
    if (document.querySelector("#movie_player.ytp-live, .html5-video-player.ytp-live")) {
      return true;
    }
    const badges = document.querySelectorAll(
      "#movie_player .ytp-live-badge, ytmusic-player-bar .badge-style-type-live-now"
    );
    for (const b of badges) {
      const style = window.getComputedStyle(b);
      if (style.display !== "none" && style.visibility !== "hidden" && b.offsetWidth > 0) {
        return true;
      }
    }
    if (!isNormalYoutube()) {
      const ti = document.querySelector("ytmusic-player-bar .time-info");
      if (ti) {
        const txt = (ti.textContent || "").trim();
        if (/^live$/i.test(txt) || /^-\d+:\d{2}/.test(txt)) return true;
      }
    }
    return false;
  }

  function isHostAdShowing() {
    if (document.querySelector(
      "#movie_player.ad-showing, .html5-video-player.ad-showing, #movie_player.ad-interrupting"
    )) {
      return true;
    }
    const ytmAd = document.querySelector(
      'ytmusic-player-bar[is-advertisement]:not([is-advertisement="false"]), ytmusic-player[is-advertisement]:not([is-advertisement="false"])'
    );
    if (ytmAd) return true;
    const overlays = document.querySelectorAll(".ytp-ad-player-overlay, .ytp-ad-player-overlay-layout");
    for (const ov of overlays) {
      if (ov.offsetWidth > 0 && ov.offsetHeight > 0) return true;
    }
    return false;
  }

  function getUpNextQueue(currentTitle) {
    const items = [];
    try {
      if (!isNormalYoutube()) {
        const nodes = Array.from(document.querySelectorAll("ytmusic-player-queue-item"));
        if (!nodes.length) return items;
        let startIdx = nodes.findIndex((n) => n.hasAttribute("selected"));
        if (startIdx < 0 && currentTitle) {
          startIdx = nodes.findIndex((n) => {
            const t = n.querySelector(".song-title");
            return t && (t.textContent || "").trim() === currentTitle;
          });
        }
        const slice = startIdx >= 0 ? nodes.slice(startIdx + 1, startIdx + 7) : [];
        for (const n of slice) {
          const titleEl = n.querySelector(".song-title");
          const artistEl = n.querySelector(".byline");
          const durEl = n.querySelector(".duration");
          const t = (titleEl && titleEl.textContent || "").trim().slice(0, 100);
          if (!t) continue;
          const a = (artistEl && artistEl.textContent || "").replace(/\s*-\s*Topic$/i, "").trim().slice(0, 80);
          const d = (durEl && durEl.textContent || "").trim().slice(0, 16);
          items.push({ title: t, artist: a, duration: d });
        }
      } else {
        const nodes = Array.from(document.querySelectorAll("#playlist-items ytd-playlist-panel-video-renderer"));
        if (!nodes.length) return items;
        const startIdx = nodes.findIndex((n) => n.hasAttribute("selected"));
        const slice = startIdx >= 0 ? nodes.slice(startIdx + 1, startIdx + 7) : [];
        for (const n of slice) {
          const titleEl = n.querySelector("#video-title");
          const artistEl = n.querySelector("#byline");
          const durEl = n.querySelector(".badge-shape-wiz__text, #text.ytd-thumbnail-overlay-time-status-renderer");
          const t = (titleEl && titleEl.textContent || "").trim().slice(0, 100);
          if (!t) continue;
          const a = (artistEl && artistEl.textContent || "").replace(/\s*-\s*Topic$/i, "").trim().slice(0, 80);
          const d = (durEl && durEl.textContent || "").trim().slice(0, 16);
          items.push({ title: t, artist: a, duration: d });
        }
      }
    } catch (_) {}
    return items;
  }

  function getState() {
    if (isNormalYoutube() && !isYoutubeEnabled) return { type: "EMPTY" };
    if (isYoutubeShort()) return { type: "EMPTY" };
    if (isHostAdShowing()) return { type: "AD_PLAYING" };

    const video = getPrimaryVideo();
    const ms = navigator.mediaSession;
    if (!ms || !ms.metadata) return { type: "EMPTY" };

    const meta = ms.metadata;
    let artworkUrl = null;
    if (meta.artwork && meta.artwork.length > 0) {
      const sorted = [...meta.artwork].sort((a, b) => {
        const aw = parseInt((a.sizes || "0x0").split("x")[0]) || 0;
        const bw = parseInt((b.sizes || "0x0").split("x")[0]) || 0;
        return bw - aw;
      });
      artworkUrl = sorted[0].src || null;
    }

    // Fallback artworks
    if (!artworkUrl && !isNormalYoutube()) {
      const img = document.querySelector("ytmusic-player-bar img.yt-img-shadow, #thumbnail img");
      if (img && img.src) artworkUrl = img.src;
    }

    let title = meta.title || "";
    let artist = meta.artist || "";
    const album = (meta.album || "").trim();

    // On regular YouTube, artist is often empty. Try to get channel name.
    if (isNormalYoutube() && !artist) {
      const channelName = document.querySelector("#upload-info .yt-formatted-string, #text-container.ytd-channel-name");
      if (channelName) {
        artist = channelName.textContent.trim();
      }
    }
    artist = artist.replace(/\s*-\s*Topic$/i, "").trim();

    const videoId = getCurrentVideoId(title, artist, artworkUrl);
    if (videoId) {
      lastKnownVideoId = videoId;
      lastKnownTrackKey = `${title}::${artist}`;
    } else if (`${title}::${artist}` !== lastKnownTrackKey) {
      lastKnownVideoId = null;
      lastKnownTrackKey = `${title}::${artist}`;
    }

    const isLive = detectIsLive(video);
    const explicitBehindLive = getExplicitBehindLive();
    const rawDur = video ? video.duration : 0;
    const duration = (!isLive && Number.isFinite(rawDur) && rawDur > 0) ? Math.floor(rawDur) : 0;
    const curTime = (video && Number.isFinite(video.currentTime))
      ? Number((video.currentTime || 0).toFixed(3))
      : 0;
    const playbackRate = (video && Number.isFinite(video.playbackRate) && video.playbackRate > 0)
      ? Number(video.playbackRate.toFixed(2))
      : 1;

    const upNext = getUpNextQueue(title);

    return {
      type:               "STATE",
      title:              title,
      artist:             artist,
      album:              album,
      artworkUrl,
      currentTime:        curTime,
      duration:           duration,
      paused:             video ? (video.paused || video.ended) : true,
      isLive:             isLive,
      explicitBehindLive: explicitBehindLive,
      playbackRate:       playbackRate,
      source:             isNormalYoutube() ? "youtube" : "ytmusic",
      videoId:            videoId,
      songUrl:            cleanSongUrl(videoId),
      upNext:             upNext,
      timestamp:          Date.now(),
    };
  }

  function queueSig(list) {
    if (!Array.isArray(list) || !list.length) return "";
    return list.map((x) => `${x.title || ""}|${x.artist || ""}|${x.duration || ""}`).join(";;");
  }

  function expectedTime(prev) {
    if (!prev || prev.paused || prev.isLive) return prev ? (prev.currentTime || 0) : 0;
    const elapsed = Math.max(0, (Date.now() - (prev.timestamp || Date.now())) / 1000);
    const rate = Number(prev.playbackRate) || 1;
    const t = (prev.currentTime || 0) + elapsed * rate;
    return prev.duration > 0 ? Math.min(t, prev.duration) : t;
  }

  function sendUpdate(force = false) {
    syncHostAdMute();
    const state = getState();
    if (state.type === "AD_PLAYING") {
      // Ignore host ads so they do not overwrite Discord RPC or broadcast ad durations
      return;
    }
    if (state.type === "EMPTY") {
      if (lastSent && lastSent.type === "STATE") {
        lastSent = state;
        try {
          _br.runtime.sendMessage({ type: "CLEAR" }, () => {
            if (_br.runtime.lastError) {}
          });
        } catch (e) {}
      }
      return;
    }
    const elapsedMs = lastSent ? Math.max(0, Date.now() - (lastSent.timestamp || 0)) : Infinity;
    const seekDrift = lastSent ? Math.abs(expectedTime(lastSent) - state.currentTime) : Infinity;
    const heartbeatDue = !state.paused && elapsedMs >= 60000;
    const sig = force || !lastSent || lastSent.type !== "STATE" ||
      lastSent.title !== state.title || lastSent.artist !== state.artist ||
      lastSent.album !== state.album ||
      lastSent.paused !== state.paused ||
      lastSent.videoId !== state.videoId || lastSent.isLive !== state.isLive ||
      lastSent.playbackRate !== state.playbackRate ||
      lastSent.explicitBehindLive !== state.explicitBehindLive ||
      queueSig(lastSent.upNext) !== queueSig(state.upNext) ||
      (!state.isLive && seekDrift > 3.0) ||
      heartbeatDue;
    const vidChanged = Boolean(lastSent && lastSent.type === "STATE" && state.videoId && state.videoId !== lastSent.videoId);
    if (sig) {
      lastSent = state;
      if (vidChanged && rtcHostPcs.size > 0) {
        markHostTrackNeedsSwap();
      }
      try {
        _br.runtime.sendMessage({ type: "UPDATE", data: state }, () => {
          if (_br.runtime.lastError) {} // Ignore connection errors
        });
      } catch (e) {}
    }
  }

  let _clearTimer = null;

  function hookVideo() {
    const videos = document.querySelectorAll("video");
    videos.forEach(video => {
      if (!video._ytmrpc_hooked) {
        video._ytmrpc_hooked = true;
        const h = () => {
          if (video !== getPrimaryVideo()) return;
          if (_clearTimer) { clearTimeout(_clearTimer); _clearTimer = null; }
          setTimeout(() => sendUpdate(true), 250);
        };
        video.addEventListener("play",           h);
        video.addEventListener("pause",          h);
        video.addEventListener("seeked",         h);
        video.addEventListener("ratechange",     h);
        video.addEventListener("durationchange", () => {
          syncHostAdMute();
          h();
          if (video === getPrimaryVideo() && rtcHostPcs.size > 0 && !rtcAdMuted) {
            const curSrc = video.currentSrc || video.src || "";
            if (curSrc && curSrc !== rtcCapturedSrc) {
              markHostTrackNeedsSwap();
            }
          }
        });
        const onMediaReady = () => {
          syncHostAdMute();
          if (video !== getPrimaryVideo() || rtcHostPcs.size === 0 || rtcAdMuted) return;
          const curSrc = video.currentSrc || video.src || "";
          if (curSrc && curSrc !== rtcCapturedSrc) {
            markHostTrackNeedsSwap();
          }
        };
        video.addEventListener("loadeddata", onMediaReady);
        video.addEventListener("canplay",    onMediaReady);
        video.addEventListener("playing",    onMediaReady);
        video.addEventListener("timeupdate", () => {
          if (video !== getPrimaryVideo()) return;
          syncHostAdMute();
          if (rtcHostPcs.size > 0 && !rtcAdMuted) {
            const curSrc = video.currentSrc || video.src || "";
            if (curSrc && curSrc !== rtcCapturedSrc) {
              markHostTrackNeedsSwap();
            }
            // Wait until the new MSE song is genuinely playing past 0.25s, then do ONE clean recapture + replaceTrack
            if (rtcNeedsTrackSwap && !video.paused && video.readyState >= 3 && (video.currentTime || 0) >= 0.25) {
              rtcNeedsTrackSwap = false;
              scheduleHostAudioRefresh(true, true);
            }
          }
          if (!video.paused && lastSent && lastSent.type === "STATE" && !lastSent.isLive) {
            if (Math.abs((video.currentTime || 0) - expectedTime(lastSent)) > 3.0) {
              sendUpdate(true);
            }
          }
        });
        video.addEventListener("emptied", () => {
          if (video !== getPrimaryVideo()) return;
          syncHostAdMute();
          if (rtcHostPcs.size > 0) {
            rtcNeedsTrackSwap = true;
          }
          if (_clearTimer) clearTimeout(_clearTimer);
          _clearTimer = setTimeout(() => {
            _clearTimer = null;
            // Don't clear if the primary video is already playing again (e.g. hover preview or fast track switch)
            const pv = getPrimaryVideo();
            if (pv && !pv.paused && pv.readyState > 0) return;
            lastSent = null;
            try { _br.runtime.sendMessage({ type: "CLEAR" }, () => { if (_br.runtime.lastError) {} }); } catch (e) {}
          }, 2500);
        });
      }
    });
  }

  let _hookTimer = null;
  let _adObservedEl = null;
  let _adClassObserver = null;

  function attachAdObserver() {
    const mp = document.getElementById("movie_player");
    if (mp === _adObservedEl) return;
    if (_adClassObserver) { try { _adClassObserver.disconnect(); } catch (_) {} _adClassObserver = null; }
    _adObservedEl = mp;
    if (mp) {
      _adClassObserver = new MutationObserver(() => { syncHostAdMute(); });
      _adClassObserver.observe(mp, { attributes: true, attributeFilter: ["class"] });
    }
    syncHostAdMute();
  }

  new MutationObserver(() => {
    if (_hookTimer) return;
    _hookTimer = setTimeout(() => {
      _hookTimer = null;
      hookVideo();
      attachAdObserver();
    }, 250);
  }).observe(document.documentElement, { childList: true, subtree: true });
  hookVideo();
  setInterval(sendUpdate, 3000);
  setTimeout(() => { attachAdObserver(); sendUpdate(true); }, 300);
  setTimeout(() => { attachAdObserver(); sendUpdate(true); }, 2500);

  window.addEventListener("yt-navigate-finish", () => {
    hookVideo();
    attachAdObserver();
    if (rtcHostPcs.size > 0 && !rtcAdMuted) {
      markHostTrackNeedsSwap();
    }
    setTimeout(() => sendUpdate(true), 400);
  });

  // --- Optional Live Audio Stream (WebRTC P2P Host Broadcaster) ---
  // Only activated when host selects Live Audio mode and receives RTC_ASSIGN from the local bridge.
  const RTC_HOST_ICE = {
    iceServers: [{ urls: ["stun:stun.cloudflare.com:3478", "stun:stun.l.google.com:19302"] }],
  };
  const rtcHostPcs = new Map();
  let rtcCapturedVideo = null;
  let rtcCapturedSrc = "";
  let rtcCapturedStream = null;
  let rtcSwappedForSrc = "";
  let rtcRefreshTimers = [];
  let rtcRefreshPendingForce = false;
  let rtcNeedsTrackSwap = false;
  let rtcSilenceTimer = null;
  let rtcAdMuted = false;
  let rtcAdStateSynced = false;
  let rtcAdUnmuteTimer = null;

  function applyHostTracksEnabled(enabled) {
    if (rtcCapturedStream) {
      for (const t of rtcCapturedStream.getAudioTracks()) {
        try { t.enabled = enabled; } catch (_) {}
      }
    }
    for (const pc of rtcHostPcs.values()) {
      try {
        for (const s of pc.getSenders()) {
          if (s && s.track && s.track.kind === "audio") {
            s.track.enabled = enabled;
          }
        }
      } catch (_) {}
    }
  }

  function syncHostAdMute() {
    const adNow = isHostAdShowing();
    if (!rtcAdStateSynced) {
      rtcAdStateSynced = true;
      rtcAdMuted = adNow;
      if (adNow) applyHostTracksEnabled(false);
      try {
        _br.runtime.sendMessage({ type: "HOST_AD_STATE", adPlaying: adNow }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
      return;
    }
    if (adNow === rtcAdMuted) {
      if (rtcAdMuted && rtcHostPcs.size > 0) applyHostTracksEnabled(false);
      return;
    }
    rtcAdMuted = adNow;
    if (rtcAdUnmuteTimer) { clearTimeout(rtcAdUnmuteTimer); rtcAdUnmuteTimer = null; }
    if (adNow) {
      // Instant 0ms WebRTC mute when YouTube starts an ad (keeps P2P tree connected)
      applyHostTracksEnabled(false);
      try {
        _br.runtime.sendMessage({ type: "HOST_AD_STATE", adPlaying: true }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
    } else {
      // Ad ended: let YouTube swap MSE back to the song, recapture cleanly, and unmute
      try {
        _br.runtime.sendMessage({ type: "HOST_AD_STATE", adPlaying: false }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
      rtcAdUnmuteTimer = setTimeout(() => {
        rtcAdUnmuteTimer = null;
        if (rtcAdMuted) return;
        applyHostTracksEnabled(true);
        if (rtcHostPcs.size > 0) markHostTrackNeedsSwap(true);
        sendUpdate(true);
      }, 150);
    }
  }

  function enableHiFiOpus(sdp, bitrateBps) {
    if (!sdp || typeof sdp !== "string") return sdp;
    const m = sdp.match(/a=rtpmap:(\d+)\s+opus\/48000\/2/i);
    if (!m) return sdp;
    const pt = m[1];
    const bps = Number(bitrateBps) || 128000;
    const desired = [
      "stereo=1",
      "sprop-stereo=1",
      "maxaveragebitrate=" + bps,
      "usedtx=0",
      "cbr=0",
      "useinbandfec=1",
    ].join(";");
    const fmtpRe = new RegExp("a=fmtp:" + pt + "\\s+([^\\r\\n]+)");
    if (fmtpRe.test(sdp)) {
      return sdp.replace(fmtpRe, (_match, existing) => {
        const cleaned = existing
          .split(";")
          .map((p) => p.trim())
          .filter((p) => p && !/^(stereo|sprop-stereo|maxaveragebitrate|usedtx|cbr|useinbandfec)=/i.test(p))
          .join(";");
        return "a=fmtp:" + pt + " " + (cleaned ? cleaned + ";" : "") + desired;
      });
    }
    return sdp.replace(
      new RegExp("(a=rtpmap:" + pt + "\\s+opus\\/48000\\/2[^\\r\\n]*)"),
      "$1\r\na=fmtp:" + pt + " " + desired
    );
  }

  function applyHostSenderBitrate(pc) {
    if (!pc || typeof pc.getSenders !== "function") return;
    const maxBitrate = rtcBitrateKbps * 1000;
    for (const sender of pc.getSenders()) {
      if (!sender.track || sender.track.kind !== "audio" || typeof sender.getParameters !== "function") continue;
      try {
        const params = sender.getParameters() || {};
        if (!Array.isArray(params.encodings) || params.encodings.length === 0) {
          params.encodings = [{}];
        }
        params.encodings[0].maxBitrate = maxBitrate;
        sender.setParameters(params).catch(() => {});
      } catch (_) {}
    }
  }

  function clearRtcRefreshTimers() {
    for (const id of rtcRefreshTimers) clearTimeout(id);
    rtcRefreshTimers = [];
    rtcRefreshPendingForce = false;
    if (rtcSilenceTimer) { clearTimeout(rtcSilenceTimer); rtcSilenceTimer = null; }
  }

  function closeAllHostRtc() {
    clearRtcRefreshTimers();
    rtcNeedsTrackSwap = false;
    for (const pc of rtcHostPcs.values()) {
      try { pc.close(); } catch (_) {}
    }
    rtcHostPcs.clear();
    rtcCapturedVideo = null;
    rtcCapturedSrc = "";
    rtcCapturedStream = null;
    rtcSwappedForSrc = "";
  }

  function markHostTrackNeedsSwap(forceEvenIfSameSrc = false) {
    if (rtcHostPcs.size === 0 || rtcAdMuted) return;
    const v = getPrimaryVideo();
    const curSrc = v ? (v.currentSrc || v.src || "") : "";
    if (!forceEvenIfSameSrc && curSrc && curSrc === rtcSwappedForSrc && rtcCapturedStream) {
      return;
    }
    rtcNeedsTrackSwap = true;
    // Arm a single fallback recapture in case timeupdate doesn't fire (e.g. paused/short seek),
    // while avoiding multiple back-to-back replaceTrack() calls that inflate receiver jitter buffers.
    scheduleHostAudioRefresh(true, false);
  }

  function pushTrackToHostPeers(track) {
    if (!track) return;
    try { if ("contentHint" in track) track.contentHint = "music"; } catch (_) {}
    try { track.enabled = !rtcAdMuted; } catch (_) {}
    for (const pc of rtcHostPcs.values()) {
      if (pc._lastTrackId === track.id) continue;
      try {
        let sender = pc._audioSender || null;
        if (!sender && typeof pc.getSenders === "function") {
          sender = pc.getSenders().find((s) => s.track && s.track.kind === "audio") || pc.getSenders()[0] || null;
        }
        if (sender && typeof sender.replaceTrack === "function") {
          pc._audioSender = sender;
          pc._lastTrackId = track.id;
          sender.replaceTrack(track).then(() => applyHostSenderBitrate(pc)).catch(() => {
            pc._lastTrackId = null;
          });
        }
      } catch (_) {}
    }
  }

  function scheduleSilenceWatchdog(attemptNum = 0) {
    if (rtcSilenceTimer) { clearTimeout(rtcSilenceTimer); rtcSilenceTimer = null; }
    if (rtcHostPcs.size === 0 || rtcAdMuted || attemptNum >= 2) return;
    rtcSilenceTimer = setTimeout(() => {
      rtcSilenceTimer = null;
      if (rtcHostPcs.size === 0 || rtcAdMuted) return;
      const video = getPrimaryVideo();
      if (!video || video.paused || video.muted || video.volume <= 0.01 || (video.currentTime || 0) < 1.5) return;
      const firstPc = rtcHostPcs.values().next().value;
      if (
        !firstPc ||
        typeof firstPc.getStats !== "function" ||
        (firstPc.iceConnectionState !== "connected" && firstPc.iceConnectionState !== "completed")
      ) {
        return;
      }
      const readStats = () => firstPc.getStats().then((report) => {
        let energy = null;
        let bytes = null;
        report.forEach((st) => {
          if (st.type === "media-source" && st.kind === "audio" && typeof st.totalAudioEnergy === "number") {
            energy = st.totalAudioEnergy;
          }
          if (st.type === "outbound-rtp" && (st.kind === "audio" || st.mediaType === "audio") && typeof st.bytesSent === "number") {
            bytes = st.bytesSent;
          }
        });
        return { energy, bytes };
      }).catch(() => null);

      readStats().then((s1) => {
        if (!s1 || s1.energy === null || rtcHostPcs.size === 0 || rtcAdMuted) return;
        setTimeout(() => {
          const v2 = getPrimaryVideo();
          if (!v2 || v2.paused || v2.muted || v2.volume <= 0.01 || rtcHostPcs.size === 0 || rtcAdMuted) return;
          readStats().then((s2) => {
            if (!s2 || s2.energy === null) return;
            const dEnergy = s2.energy - s1.energy;
            const dBytes = (s1.bytes !== null && s2.bytes !== null) ? (s2.bytes - s1.bytes) : 0;
            // Only recapture when truly digital zero silence (very low energy AND tiny Opus silence bitrate)
            if (dEnergy < 0.000001 && (s1.bytes === null || dBytes < 1500)) {
              const res = getHostAudioStream(true);
              if (res && res.stream) {
                const t = res.stream.getAudioTracks()[0];
                if (t && t.readyState === "live") pushTrackToHostPeers(t);
              }
              scheduleSilenceWatchdog(attemptNum + 1);
            }
          });
        }, 1100);
      });
    }, 1800);
  }

  function scheduleHostAudioRefresh(forceRecapture = false, immediate = false) {
    if (rtcHostPcs.size === 0 || rtcAdMuted) return;
    if (!forceRecapture && rtcRefreshPendingForce) return;
    const effectiveForce = Boolean(forceRecapture || rtcRefreshPendingForce);
    clearRtcRefreshTimers();
    rtcRefreshPendingForce = effectiveForce;
    const runOnce = () => {
      rtcRefreshPendingForce = false;
      if (rtcHostPcs.size === 0 || rtcAdMuted) return;
      const res = getHostAudioStream(effectiveForce);
      if (res && res.stream) {
        const t = res.stream.getAudioTracks()[0];
        if (t && t.readyState === "live") {
          pushTrackToHostPeers(t);
        }
      }
      scheduleSilenceWatchdog(0);
    };
    if (immediate) {
      // Single clean swap right after MSE playback passes 0.25s
      rtcRefreshTimers.push(setTimeout(runOnce, 120));
    } else {
      // Fallback timer if timeupdate hasn't triggered yet
      rtcRefreshTimers.push(setTimeout(runOnce, 1400));
    }
  }

  function getHostAudioStream(forceRecapture = false) {
    const video = getPrimaryVideo();
    if (!video) return { stream: null, error: "No active video element to capture audio from." };
    const curSrc = video.currentSrc || video.src || "";
    const sameSource = (rtcCapturedVideo === video && rtcCapturedSrc === curSrc);
    if (
      !forceRecapture &&
      sameSource &&
      rtcCapturedStream &&
      rtcCapturedStream.getAudioTracks().some((t) => t.readyState === "live" && !t.muted)
    ) {
      return { stream: rtcCapturedStream, error: null };
    }
    try {
      let raw = null;
      if (typeof video.captureStream === "function") {
        raw = video.captureStream();
      } else if (typeof video.mozCaptureStream === "function") {
        raw = video.mozCaptureStream();
      } else {
        return { stream: null, error: "Browser does not support media element audio capture." };
      }
      const audioTracks = raw.getAudioTracks();
      if (!audioTracks || audioTracks.length === 0) {
        return { stream: null, error: "No audio track available yet - start playing a track first." };
      }
      for (const tr of audioTracks) {
        try { if ("contentHint" in tr) tr.contentHint = "music"; } catch (_) {}
      }
      const audioOnly = new MediaStream(audioTracks);
      rtcCapturedVideo = video;
      rtcCapturedSrc = curSrc;
      rtcSwappedForSrc = curSrc;
      rtcCapturedStream = audioOnly;
      const primaryTrack = audioTracks[0];
      const onTrackStale = () => {
        if (rtcCapturedStream === audioOnly) {
          rtcCapturedStream = null;
          markHostTrackNeedsSwap();
        }
      };
      primaryTrack.addEventListener("ended", onTrackStale, { once: true });
      primaryTrack.addEventListener("mute", () => {
        // Chrome fires mute on the old captureStream track when YouTube swaps MSE MediaSource
        if (rtcCapturedStream === audioOnly && rtcHostPcs.size > 0) {
          const pv = getPrimaryVideo();
          if (pv && !pv.paused && pv.readyState >= 2) {
            markHostTrackNeedsSwap();
          }
        }
      });
      if (typeof raw.addEventListener === "function") {
        raw.addEventListener("addtrack", (ev) => {
          if (ev && ev.track && ev.track.kind === "audio" && rtcHostPcs.size > 0) {
            markHostTrackNeedsSwap();
          }
        });
      }
      // Push fresh track seamlessly to all existing peers via replaceTrack()
      pushTrackToHostPeers(primaryTrack);
      return { stream: audioOnly, error: null };
    } catch (err) {
      return { stream: null, error: (err && err.message) || "Audio capture blocked (DRM or restricted media)." };
    }
  }

  const RTC_HOST_MAX_PCS = 8;
  function handleHostRtcAssign(peerId) {
    if (!peerId || typeof peerId !== "string" || peerId.length > 32 || typeof RTCPeerConnection === "undefined") return;
    if (!rtcHostPcs.has(peerId) && rtcHostPcs.size >= RTC_HOST_MAX_PCS) return;
    if (rtcHostPcs.has(peerId)) {
      try { rtcHostPcs.get(peerId).close(); } catch (_) {}
      rtcHostPcs.delete(peerId);
    }
    // Always capture fresh for the first active peer so stale streams from prior songs are never reused
    const { stream, error } = getHostAudioStream(rtcHostPcs.size === 0);
    if (!stream) {
      try {
        _br.runtime.sendMessage({ type: "HOST_RTC_UNAVAILABLE", reason: error }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
      return;
    }
    const pc = new RTCPeerConnection(RTC_HOST_ICE);
    pc._remoteSet = false;
    pc._pendingIce = [];
    pc._audioSender = null;
    pc._lastTrackId = null;
    rtcHostPcs.set(peerId, pc);
    for (const track of stream.getAudioTracks()) {
      try { if ("contentHint" in track) track.contentHint = "music"; } catch (_) {}
      try { track.enabled = !rtcAdMuted; } catch (_) {}
      try {
        const sender = pc.addTrack(track, stream);
        if (!pc._audioSender) {
          pc._audioSender = sender;
          pc._lastTrackId = track.id;
        }
      } catch (_) {}
    }
    applyHostSenderBitrate(pc);
    pc.onicecandidate = (ev) => {
      if (ev.candidate) {
        const cand = ev.candidate.toJSON
          ? ev.candidate.toJSON()
          : { candidate: ev.candidate.candidate, sdpMid: ev.candidate.sdpMid, sdpMLineIndex: ev.candidate.sdpMLineIndex };
        try {
          _br.runtime.sendMessage({ type: "HOST_RTC_SIGNAL", to: peerId, signal: { candidate: cand } }, () => {
            if (_br.runtime.lastError) {}
          });
        } catch (_) {}
      }
    };
    pc.oniceconnectionstatechange = () => {
      if (pc.iceConnectionState === "connected" || pc.iceConnectionState === "completed") {
        scheduleSilenceWatchdog(0);
      } else if (pc.iceConnectionState === "failed" || pc.iceConnectionState === "closed") {
        if (rtcHostPcs.get(peerId) === pc) {
          try { pc.close(); } catch (_) {}
          rtcHostPcs.delete(peerId);
          if (rtcHostPcs.size === 0) closeAllHostRtc();
        }
      }
    };
    pc.createOffer({ offerToReceiveAudio: false, offerToReceiveVideo: false })
      .then((offer) => {
        // Keep local setLocalDescription unmodified for strict W3C compliance (Firefox rejects local SDP munging)
        return pc.setLocalDescription(offer).then(() => offer);
      })
      .then((offer) => {
        const wireSdp = enableHiFiOpus(offer.sdp, rtcBitrateKbps * 1000);
        try {
          _br.runtime.sendMessage(
            { type: "HOST_RTC_SIGNAL", to: peerId, signal: { sdp: { type: offer.type, sdp: wireSdp } } },
            () => { if (_br.runtime.lastError) {} }
          );
        } catch (_) {}
      })
      .catch(() => {
        if (rtcHostPcs.get(peerId) === pc) {
          try { pc.close(); } catch (_) {}
          rtcHostPcs.delete(peerId);
          if (rtcHostPcs.size === 0) closeAllHostRtc();
        }
      });
  }

  function handleHostRtcSignal(fromId, sig) {
    const pc = rtcHostPcs.get(fromId);
    if (!pc || !sig) return;
    if (sig.sdp && sig.sdp.type === "answer") {
      const mungedAns = {
        type: "answer",
        sdp: enableHiFiOpus(sig.sdp.sdp, rtcBitrateKbps * 1000),
      };
      pc.setRemoteDescription(new RTCSessionDescription(mungedAns))
        .catch(() => pc.setRemoteDescription(new RTCSessionDescription(sig.sdp)))
        .then(() => {
          pc._remoteSet = true;
          applyHostSenderBitrate(pc);
          if (pc._pendingIce && pc._pendingIce.length) {
            const list = pc._pendingIce.splice(0, pc._pendingIce.length);
            for (const c of list) {
              pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {});
            }
          }
        })
        .catch(() => {});
    } else if (sig.candidate) {
      if (pc._remoteSet) {
        pc.addIceCandidate(new RTCIceCandidate(sig.candidate)).catch(() => {});
      } else {
        if (!pc._pendingIce) pc._pendingIce = [];
        if (pc._pendingIce.length < 64) pc._pendingIce.push(sig.candidate);
      }
    }
  }

  window.addEventListener("pagehide", () => {
    const wasAd = rtcAdMuted;
    rtcAdMuted = false;
    closeAllHostRtc();
    if (wasAd) {
      try {
        _br.runtime.sendMessage({ type: "HOST_AD_STATE", adPlaying: false }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (_) {}
    }
    if (lastSent && lastSent.type === "STATE") {
      lastSent = null;
      try {
        _br.runtime.sendMessage({ type: "CLEAR" }, () => {
          if (_br.runtime.lastError) {}
        });
      } catch (e) {}
    }
  });

  const ALLOWED_HOST_REACTIONS = new Set([
    "\u2764\ufe0f", "\u{1F525}", "\u{1F3B5}", "\u{1F44F}", "\u{1F62D}", "\u{1F92F}",
  ]);
  let _reactShadow = null;

  function ensureReactionStage() {
    if (_reactShadow && _reactShadow.host && document.documentElement.contains(_reactShadow.host)) {
      return _reactShadow.getElementById("stage");
    }
    const host = document.createElement("div");
    host.id = "ytm-rpc-react-host";
    host.style.cssText = "position:fixed;right:22px;bottom:92px;width:120px;height:220px;pointer-events:none;z-index:2147483646;overflow:visible;";
    const shadow = host.attachShadow ? host.attachShadow({ mode: "closed" }) : host;
    const style = document.createElement("style");
    style.textContent =
      "#stage{position:relative;width:100%;height:100%;pointer-events:none;overflow:visible;}" +
      ".rf{position:absolute;bottom:0;font-size:26px;line-height:1;opacity:0;filter:drop-shadow(0 2px 6px rgba(0,0,0,.55));" +
      "animation:ytmRpcFloat 1.85s ease-out forwards;will-change:transform,opacity;}" +
      "@keyframes ytmRpcFloat{0%{transform:translateY(0) scale(.7);opacity:0}16%{opacity:1;transform:translateY(-22px) scale(1.1)}100%{transform:translateY(-190px) scale(.92);opacity:0}}";
    const stage = document.createElement("div");
    stage.id = "stage";
    shadow.appendChild(style);
    shadow.appendChild(stage);
    document.documentElement.appendChild(host);
    _reactShadow = host.attachShadow ? shadow : { host, getElementById: () => stage };
    return stage;
  }

  function showHostReaction(emoji) {
    if (!emoji || !ALLOWED_HOST_REACTIONS.has(emoji)) return;
    if (document.hidden) return;
    try {
      const stage = ensureReactionStage();
      if (!stage) return;
      while (stage.childNodes.length >= 10) {
        stage.removeChild(stage.firstChild);
      }
      const sp = document.createElement("span");
      sp.className = "rf";
      sp.textContent = emoji;
      sp.style.left = (10 + Math.random() * 68).toFixed(1) + "%";
      const cleanup = () => { if (sp.parentNode) sp.parentNode.removeChild(sp); };
      sp.addEventListener("animationend", cleanup, { once: true });
      setTimeout(cleanup, 2400);
      stage.appendChild(sp);
    } catch (_) {}
  }

  _br.runtime.onMessage.addListener((msg, _s, sendResponse) => {
    if (msg.type === "GET_STATE") { sendResponse(getState()); return true; }
    if (msg.type === "RESUME")    { sendUpdate(true); }
    if (msg.type === "HOST_REACTION") { showHostReaction(msg.emoji); return; }
    if (msg.type === "RTC_ASSIGN" && msg.role === "offerer" && typeof msg.peerId === "string" && msg.peerId.length <= 32) {
      handleHostRtcAssign(msg.peerId);
      return;
    }
    if (msg.type === "RTC_SIGNAL" && typeof msg.from === "string" && msg.from.length <= 32 && msg.signal) {
      handleHostRtcSignal(msg.from, msg.signal);
      return;
    }
    if (msg.type === "RTC_PEER_LEFT" && typeof msg.peerId === "string" && msg.peerId.length <= 32) {
      const pc = rtcHostPcs.get(msg.peerId);
      if (pc) { try { pc.close(); } catch (_) {} rtcHostPcs.delete(msg.peerId); }
      if (rtcHostPcs.size === 0) closeAllHostRtc();
      return;
    }
    if (msg.type === "RTC_RESET") {
      closeAllHostRtc();
      return;
    }
    if (msg.type === "SETTINGS_UPDATED") {
      isYoutubeEnabled = msg.settings.youtubeEnabled;
      if (msg.settings && msg.settings.rtcBitrate !== undefined) {
        const nextBr = sanitizeRtcBitrate(msg.settings.rtcBitrate);
        if (nextBr !== rtcBitrateKbps) {
          rtcBitrateKbps = nextBr;
          for (const pc of rtcHostPcs.values()) {
            applyHostSenderBitrate(pc);
          }
        }
      }
      sendUpdate(true);
    }

    // Player controls
    if (msg.type === "PLAYPAUSE") {
      const video = getPrimaryVideo();
      if (video) { video.paused ? video.play() : video.pause(); }
      setTimeout(() => sendUpdate(true), 300);
    }
    if (msg.type === "NEXT") {
      const btn = document.querySelector('.next-button, .ytp-next-button');
      btn?.click();
      setTimeout(() => sendUpdate(true), 600);
    }
    if (msg.type === "PREV") {
      const btn = document.querySelector('.previous-button, .ytp-prev-button');
      btn?.click();
      setTimeout(() => sendUpdate(true), 600);
    }
    if (msg.type === "SEEK") {
      const video = getPrimaryVideo();
      if (video && typeof msg.time === "number" && Number.isFinite(msg.time) && msg.time >= 0) {
        video.currentTime = msg.time;
      }
      setTimeout(() => sendUpdate(true), 100);
    }
  });
})();
