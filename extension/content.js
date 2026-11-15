(function () {
  "use strict";

  const _br = (typeof browser !== 'undefined' ? browser : chrome);
  
  let lastSent = null;
  let isYoutubeEnabled = false;

  // Initialize settings
  _br.runtime.sendMessage({ type: "GET_SETTINGS" }, (r) => {
    if (r && r.youtubeEnabled !== undefined) {
      isYoutubeEnabled = r.youtubeEnabled;
    }
  });

  // Strip &list=, &index=, &queue= etc — keep only the video ID
  function cleanSongUrl() {
    try {
      const url = new URL(window.location.href);
      const v = url.searchParams.get("v");
      if (v) return window.location.origin + "/watch?v=" + v;
    } catch (_) {}
    return window.location.href;
  }

  function isNormalYoutube() {
    return window.location.hostname === "www.youtube.com";
  }

  function getState() {
    if (isNormalYoutube() && !isYoutubeEnabled) return { type: "EMPTY" };

    let video = document.querySelector("video");
    const videos = document.querySelectorAll("video");
    for (let v of videos) {
      if (!v.paused) { video = v; break; }
    }
    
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
    if (!artworkUrl) {
      if (!isNormalYoutube()) {
        const img = document.querySelector("ytmusic-player-bar img.yt-img-shadow, #thumbnail img");
        if (img && img.src) artworkUrl = img.src;
      }
    }

    let title = meta.title || "";
    let artist = meta.artist || "";
    let album = meta.album || "";

    // On regular YouTube, artist is often empty. Try to get channel name.
    if (isNormalYoutube() && !artist) {
      const channelName = document.querySelector("#upload-info .yt-formatted-string, #text-container.ytd-channel-name");
      if (channelName) {
        artist = channelName.textContent.trim();
      }
    }

    return {
      type:        "STATE",
      title:       title,
      artist:      artist,
      album:       album,
      artworkUrl,
      currentTime: video ? Math.floor(video.currentTime) : 0,
      duration:    video ? Math.floor(video.duration || 0) : 0,
      paused:      video ? (video.paused || video.ended) : true,
      songUrl:     cleanSongUrl(),
      timestamp:   Date.now(),
    };
  }

  function sendUpdate(force = false) {
    const state = getState();
    if (state.type === "EMPTY") {
      if (lastSent && lastSent.type === "STATE") {
        lastSent = state;
        _br.runtime.sendMessage({ type: "CLEAR" }).catch(() => {});
      }
      return;
    }
    const sig = force || !lastSent || lastSent.type !== "STATE" ||
      lastSent.title !== state.title || lastSent.artist !== state.artist ||
      lastSent.paused !== state.paused ||
      Math.abs((lastSent.currentTime || 0) - state.currentTime) > 4;
    if (sig) { 
      lastSent = state; 
      // catch isn't always present in Chrome's sendMessage without promises, so we use a callback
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
          // Cancel any pending clear — a new track is loading/playing
          if (_clearTimer) { clearTimeout(_clearTimer); _clearTimer = null; }
          setTimeout(() => sendUpdate(true), 250);
        };
        video.addEventListener("play",    h);
        video.addEventListener("pause",   h);
        video.addEventListener("seeked",  h);
        video.addEventListener("timeupdate", () => {
          // If time jumps unexpectedly, force an update
          if (Math.abs((video.currentTime || 0) - (lastSent?.currentTime || 0)) > 4) {
             // Only send if we are playing
             if (!video.paused) sendUpdate(true);
          }
        });
        video.addEventListener("emptied", () => {
          // Debounce: wait 2.5s before clearing. YouTube's SPA nav fires "emptied"
          // between tracks, but mediaSession.metadata repopulates quickly.
          // If a new track starts within 2.5s, the pending clear gets cancelled above.
          if (_clearTimer) clearTimeout(_clearTimer);
          _clearTimer = setTimeout(() => {
            _clearTimer = null;
            lastSent = null;
            try { _br.runtime.sendMessage({ type: "CLEAR" }, () => { if(_br.runtime.lastError){} }); } catch(e){}
          }, 2500);
        });
      }
    });
  }

  new MutationObserver(() => hookVideo())
    .observe(document.documentElement, { childList: true, subtree: true });
  hookVideo();
  setInterval(sendUpdate, 3000);
  setTimeout(() => sendUpdate(true), 2500);

  _br.runtime.onMessage.addListener((msg, _s, sendResponse) => {
    if (msg.type === "GET_STATE") { sendResponse(getState()); return true; }
    if (msg.type === "RESUME")         { manuallyClear = false; sendUpdate(true); }
    if (msg.type === "SETTINGS_UPDATED") {
      isYoutubeEnabled = msg.settings.youtubeEnabled;
      sendUpdate(true);
    }

    // Player controls
    if (msg.type === "PLAYPAUSE") {
      const video = document.querySelector("video");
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
      const video = document.querySelector("video");
      if (video && typeof msg.time === "number") {
        video.currentTime = msg.time;
      }
      setTimeout(() => sendUpdate(true), 100);
    }
  });
})();