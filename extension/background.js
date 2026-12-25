const _br = (typeof browser !== "undefined" ? browser : chrome);

const YTM_TAB_URLS = ["*://music.youtube.com/*", "*://www.youtube.com/*"];

let port = null;
let currentState = null;
let activeTabId = null;
let rpcStopped = false;
let bridgeConnected = false;
let bridgeError = null;
let bridgeVersion = null;
let isBridgeMaster = null;
let settingsLoaded = false;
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
let reconnectDelay = 2000;
let reconnectTimer = null;

function applyBridgeStatusMsg(msg) {
  if (!msg || typeof msg !== "object") return;
  const prevMaster = isBridgeMaster;
  if ("master" in msg && typeof msg.master === "boolean") {
    isBridgeMaster = msg.master;
  }
  if ("discordConnected" in msg) {
    bridgeStatus.discordConnected = typeof msg.discordConnected === "boolean" ? msg.discordConnected : null;
  }
  if (typeof msg.tunnelStatus === "string") {
    bridgeStatus.tunnelStatus = msg.tunnelStatus;
  }
  if ("tunnelUrl" in msg) {
    const u = msg.tunnelUrl;
    bridgeStatus.tunnelUrl = (typeof u === "string" && u.startsWith("https://")) ? u : null;
  }
  if ("tunnelError" in msg) {
    bridgeStatus.tunnelError = typeof msg.tunnelError === "string" ? msg.tunnelError : null;
  }
  if (typeof msg.listenerCount === "number" && Number.isFinite(msg.listenerCount)) {
    bridgeStatus.listenerCount = Math.max(0, Math.floor(msg.listenerCount));
  }
  if (typeof msg.listenMode === "string") {
    bridgeStatus.listenMode = msg.listenMode === "webrtc" ? "webrtc" : "youtube";
  }
  if (typeof msg.rtcBitrate === "number" && (msg.rtcBitrate === 96 || msg.rtcBitrate === 128 || msg.rtcBitrate === 192)) {
    bridgeStatus.rtcBitrate = msg.rtcBitrate;
  }
  if (typeof msg.maxListeners === "number" && Number.isFinite(msg.maxListeners) && msg.maxListeners >= 1) {
    bridgeStatus.maxListeners = Math.min(10000, Math.floor(msg.maxListeners));
  }
  // If this Slave browser just promoted to Master after the first browser closed, sync our settings now
  if (prevMaster === false && isBridgeMaster === true && settingsLoaded) {
    syncBridgeSettings();
  }
}

// Persisted settings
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

function sanitizeMaxListeners(raw, mode) {
  const n = Math.floor(Number(raw));
  if (!Number.isFinite(n) || n < 1) return 100;
  return mode === "webrtc" ? Math.min(10000, n) : Math.min(200, n);
}

function syncBridgeSettings() {
  postToNative({
    type: "SET_RPC_SETTINGS",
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
  postToNative({
    type: "SET_PASSWORD",
    enabled: Boolean(settings.roomPasswordEnabled),
    password: typeof settings.roomPassword === "string" ? settings.roomPassword : "",
  });
  postToNative({
    type: "SET_HOST_NAME",
    hostName: typeof settings.hostName === "string" ? settings.hostName : "",
  });
  const mode = settings.listenAlongMode === "webrtc" ? "webrtc" : "youtube";
  postToNative({
    type: "SET_LISTEN_MODE",
    mode,
    bitrate: (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128,
    maxListeners: sanitizeMaxListeners(settings.maxListeners, mode),
  });
  postToNative({
    type: "SET_TUNNEL_CONFIG",
    enabled: Boolean(settings.customTunnelEnabled),
    url: typeof settings.customTunnelUrl === "string" ? settings.customTunnelUrl : "",
    token: typeof settings.customTunnelToken === "string" ? settings.customTunnelToken : "",
  });
  postToNative({ type: settings.listenAlong ? "TUNNEL_ON" : "TUNNEL_OFF" });
}

_br.storage.local.get("settings", (r) => {
  settingsLoaded = true;
  if (_br.runtime.lastError) return;
  if (r && r.settings) settings = Object.assign(settings, r.settings);
  // Only push startup settings if we are Master (never let a Slave browser overwrite Master's active tunnel)
  if (bridgeConnected && isBridgeMaster !== false) {
    syncBridgeSettings();
  }
});

function saveSettings() {
  _br.storage.local.set({ settings });
  const tabSettings = {
    listenAlong: Boolean(settings.listenAlong),
    youtubeEnabled: Boolean(settings.youtubeEnabled),
    rtcBitrate: (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128,
  };
  _br.tabs.query({ url: YTM_TAB_URLS }, (tabs) => {
    if (_br.runtime.lastError || !tabs) return;
    for (const tab of tabs) {
      _br.tabs.sendMessage(tab.id, { type: "SETTINGS_UPDATED", settings: tabSettings }, () => {
        if (_br.runtime.lastError) {} // ignore tabs without active content script
      });
    }
  });
}

function scheduleReconnect() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  const delay = reconnectDelay;
  reconnectDelay = 5000;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectNative();
  }, delay);
}

function connectNative() {
  if (port) return;
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  try {
    port = _br.runtime.connectNative("ytm_rpc_host");
  } catch (e) {
    port = null;
    bridgeConnected = false;
    bridgeError = (e && e.message) || "Companion app not connected";
    scheduleReconnect();
    return;
  }

  port.onMessage.addListener((msg) => {
    if (!msg) return;
    if (msg.type === "READY" || msg.type === "OK" || msg.type === "PONG" || msg.type === "STATUS") {
      bridgeConnected = true;
      bridgeError = null;
      reconnectDelay = 2000;
    }
    if (msg.type === "READY") {
      bridgeVersion = typeof msg.version === "string" ? msg.version : null;
      isBridgeMaster = Boolean(msg.master);
      applyBridgeStatusMsg(msg);
      // Wait for settingsLoaded AND never let a Slave browser clobber Master's live Listen Along on startup
      if (settingsLoaded && isBridgeMaster !== false) {
        syncBridgeSettings();
      }
      if (currentState && !rpcStopped) {
        postToNative({ type: "UPDATE", data: currentState });
      }
    } else if (msg.type === "STATUS" || msg.type === "PONG") {
      applyBridgeStatusMsg(msg);
    } else if (msg.type === "REACTION" && typeof msg.emoji === "string") {
      if ((settings.listenAlong || bridgeStatus.tunnelStatus === "ready") && settings.showHostReactions !== false) {
        sendToYTM({ type: "HOST_REACTION", emoji: msg.emoji });
      }
    } else if (
      msg.type === "RTC_ASSIGN" ||
      msg.type === "RTC_SIGNAL" ||
      msg.type === "RTC_PEER_LEFT" ||
      msg.type === "RTC_RESET"
    ) {
      sendToYTM(msg);
    } else if (msg.type === "ERROR" && msg.message) {
      bridgeError = msg.message;
    }
  });

  port.onDisconnect.addListener(() => {
    const err = _br.runtime.lastError;
    bridgeConnected = false;
    bridgeError = (err && err.message) || "Companion app not connected";
    bridgeVersion = null;
    isBridgeMaster = null;
    bridgeStatus = {
      discordConnected: null,
      tunnelStatus: "off",
      tunnelUrl: null,
      tunnelError: null,
      listenerCount: 0,
      listenMode: "youtube",
      rtcBitrate: 128,
      maxListeners: 100,
    };
    sendToYTM({ type: "RTC_RESET" });
    port = null;
    scheduleReconnect();
  });
}

function postToNative(msg) {
  if (!port) connectNative();
  if (port) {
    try {
      port.postMessage(msg);
    } catch (e) {
      bridgeConnected = false;
      bridgeError = (e && e.message) || "Companion app not connected";
      port = null;
      scheduleReconnect();
    }
  }
}

connectNative();

function injectExistingTabs() {
  _br.tabs.query({ url: YTM_TAB_URLS }, (tabs) => {
    if (_br.runtime.lastError || !tabs) return;
    for (const tab of tabs) {
      if (!tab || !tab.id || !isAllowedYouTubeUrl(tab.url)) continue;
      _br.tabs.sendMessage(tab.id, { type: "GET_STATE" }, (resp) => {
        if (!_br.runtime.lastError && resp) {
          if (resp.type === "STATE" && !currentState) {
            currentState = resp;
            activeTabId = tab.id;
            if (!rpcStopped) postToNative({ type: "UPDATE", data: resp });
          }
          return;
        }
        try {
          if (_br.scripting && typeof _br.scripting.executeScript === "function") {
            _br.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] }, () => {
              if (_br.runtime.lastError) {}
            });
          } else if (_br.tabs && typeof _br.tabs.executeScript === "function") {
            _br.tabs.executeScript(tab.id, { file: "content.js" }, () => {
              if (_br.runtime.lastError) {}
            });
          }
        } catch (_) {}
      });
    }
  });
}

if (_br.runtime && _br.runtime.onInstalled) {
  _br.runtime.onInstalled.addListener(() => {
    injectExistingTabs();
  });
}
setTimeout(injectExistingTabs, 400);

function fallbackSendToYTM(msg) {
  _br.tabs.query({ url: YTM_TAB_URLS }, (tabs) => {
    if (_br.runtime.lastError || !tabs) return;
    const ytmTabs = tabs.filter((t) => t.url && t.url.includes("music.youtube.com"));
    const ytTabs = tabs.filter((t) => t.url && !t.url.includes("music.youtube.com"));
    const target = ytmTabs.length > 0 ? ytmTabs[0] : (ytTabs.length > 0 ? ytTabs[0] : null);
    if (target) {
      _br.tabs.sendMessage(target.id, msg, () => {
        if (_br.runtime.lastError) {} // ignore
      });
    }
  });
}

function sendToYTM(msg) {
  if (activeTabId !== null) {
    _br.tabs.get(activeTabId, (tab) => {
      if (_br.runtime.lastError || !tab) {
        activeTabId = null;
        fallbackSendToYTM(msg);
      } else {
        _br.tabs.sendMessage(activeTabId, msg, () => {
          if (_br.runtime.lastError) {
            fallbackSendToYTM(msg);
          }
        });
      }
    });
  } else {
    fallbackSendToYTM(msg);
  }
}

function isAllowedYouTubeUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const u = new URL(rawUrl);
    return (
      u.protocol === "https:" &&
      (u.hostname === "music.youtube.com" || u.hostname === "www.youtube.com")
    );
  } catch (_) {
    return false;
  }
}

function clearActivePlayback() {
  activeTabId = null;
  currentState = null;
  if (bridgeConnected || port) {
    postToNative({ type: "CLEAR" });
  }
}

_br.tabs.onRemoved.addListener((tabId) => {
  if (tabId === activeTabId) {
    clearActivePlayback();
  }
});

_br.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (tabId !== activeTabId) return;
  const url = changeInfo.url || (tab && tab.url);
  if ((changeInfo.url && !isAllowedYouTubeUrl(changeInfo.url)) ||
      (changeInfo.status === "loading" && (!url || !isAllowedYouTubeUrl(url)))) {
    clearActivePlayback();
  }
});

_br.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!sender || sender.id !== _br.runtime.id) return;
  if (!msg || typeof msg.type !== "string") return;

  if (msg.type === "GET_SETTINGS") {
    sendResponse({
      listenAlong: Boolean(settings.listenAlong),
      youtubeEnabled: Boolean(settings.youtubeEnabled),
      rtcBitrate: (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128,
    });
    return true;
  }

  if (msg.type === "UPDATE") {
    if (!sender.tab || !isAllowedYouTubeUrl(sender.tab.url)) return;
    const incomingPaused = Boolean(msg.data && msg.data.paused);
    if (
      activeTabId !== null &&
      sender.tab.id !== activeTabId &&
      currentState &&
      !currentState.paused &&
      incomingPaused
    ) {
      sendResponse({ ok: true });
      return true;
    }
    currentState = msg.data;
    activeTabId = sender.tab.id;
    if (!rpcStopped) postToNative({ type: "UPDATE", data: msg.data });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "CLEAR") {
    if (!sender.tab || !isAllowedYouTubeUrl(sender.tab.url)) return;
    if (activeTabId !== null && sender.tab.id !== activeTabId) {
      sendResponse({ ok: true });
      return true;
    }
    activeTabId = null;
    currentState = null;
    if (bridgeConnected || port) {
      postToNative({ type: "CLEAR" });
    }
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "HOST_RTC_SIGNAL") {
    if (!sender.tab || !isAllowedYouTubeUrl(sender.tab.url)) return;
    if (typeof msg.to === "string" && msg.signal && typeof msg.signal === "object") {
      postToNative({ type: "RTC_SIGNAL", to: msg.to, signal: msg.signal });
    }
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "HOST_RTC_UNAVAILABLE") {
    if (!sender.tab || !isAllowedYouTubeUrl(sender.tab.url)) return;
    postToNative({
      type: "RTC_HOST_UNAVAILABLE",
      reason: typeof msg.reason === "string" ? msg.reason.slice(0, 160) : "Host audio capture unavailable",
    });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "HOST_AD_STATE") {
    if (!sender.tab || !isAllowedYouTubeUrl(sender.tab.url)) return;
    postToNative({ type: "HOST_AD_STATE", adPlaying: Boolean(msg.adPlaying) });
    sendResponse({ ok: true });
    return true;
  }

  // Popup-only requests (reject calls originating from content script tabs)
  if (sender.tab) return;

  if (msg.type === "POPUP_GET_STATE") {
    if (!port && !bridgeConnected) {
      reconnectDelay = 2000;
      connectNative();
    } else if (port && bridgeConnected) {
      postToNative({ type: "PING" });
    }
    sendResponse({
      state: currentState || null,
      settings,
      manuallyClear: rpcStopped,
      bridgeConnected,
      bridgeError,
      bridgeVersion,
      bridgeStatus,
    });
    return true;
  }

  if (msg.type === "POPUP_RECONNECT") {
    reconnectDelay = 2000;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    connectNative();
    if (port) {
      postToNative({ type: "PING" });
    }
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_CLEAR") {
    rpcStopped = true;
    postToNative({ type: "CLEAR" });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_RESUME") {
    rpcStopped = false;
    if (currentState) postToNative({ type: "UPDATE", data: currentState });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_LISTEN_ALONG") {
    settings.listenAlong = Boolean(msg.value);
    saveSettings();
    syncBridgeSettings();
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_RETRY_TUNNEL") {
    if (settings.listenAlong) {
      postToNative({ type: "TUNNEL_RETRY" });
    }
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_ROOM_PASSWORD") {
    settings.roomPasswordEnabled = Boolean(msg.enabled);
    if (typeof msg.password === "string") {
      settings.roomPassword = msg.password.slice(0, 64);
    }
    saveSettings();
    postToNative({
      type: "SET_PASSWORD",
      enabled: settings.roomPasswordEnabled,
      password: settings.roomPassword,
    });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_YOUTUBE") {
    settings.youtubeEnabled = Boolean(msg.value);
    saveSettings();
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_RPC_SETTINGS") {
    if ("showSessionTimer" in msg) settings.showSessionTimer = Boolean(msg.showSessionTimer);
    if ("showPaused" in msg) settings.showPaused = Boolean(msg.showPaused);
    if ("showLyricsButton" in msg) settings.showLyricsButton = Boolean(msg.showLyricsButton);
    if ("showPlaybackRate" in msg) settings.showPlaybackRate = Boolean(msg.showPlaybackRate);
    if ("cleanTitles" in msg) settings.cleanTitles = Boolean(msg.cleanTitles);
    if ("youtubeUseApp" in msg) settings.youtubeUseApp = Boolean(msg.youtubeUseApp);
    if ("statusDisplayType" in msg) {
      const sd = String(msg.statusDisplayType || "details");
      settings.statusDisplayType = (sd === "state" || sd === "name") ? sd : "details";
    }
    if ("youtubeActivityType" in msg) {
      settings.youtubeActivityType = msg.youtubeActivityType === "listening" ? "listening" : "watching";
    }
    if ("ytmApp" in msg) {
      settings.ytmApp = msg.ytmApp === "youtube" ? "youtube" : "ytmusic";
    }
    saveSettings();
    postToNative({
      type: "SET_RPC_SETTINGS",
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
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_LISTEN_MODE") {
    if ("mode" in msg) {
      settings.listenAlongMode = msg.mode === "webrtc" ? "webrtc" : "youtube";
    }
    if ("bitrate" in msg) {
      const br = Number(msg.bitrate);
      settings.rtcBitrate = (br === 96 || br === 192) ? br : 128;
    }
    if ("maxListeners" in msg) {
      settings.maxListeners = sanitizeMaxListeners(msg.maxListeners, settings.listenAlongMode);
    }
    saveSettings();
    postToNative({
      type: "SET_LISTEN_MODE",
      mode: settings.listenAlongMode,
      bitrate: (settings.rtcBitrate === 96 || settings.rtcBitrate === 192) ? settings.rtcBitrate : 128,
      maxListeners: sanitizeMaxListeners(settings.maxListeners, settings.listenAlongMode),
    });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_HOST_REACTIONS") {
    settings.showHostReactions = Boolean(msg.value);
    saveSettings();
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_HOST_NAME") {
    settings.hostName = typeof msg.hostName === "string" ? msg.hostName.trim().slice(0, 32) : "";
    saveSettings();
    postToNative({
      type: "SET_HOST_NAME",
      hostName: settings.hostName,
    });
    sendResponse({ ok: true });
    return true;
  }

  if (msg.type === "POPUP_SET_TUNNEL_CONFIG") {
    settings.customTunnelEnabled = Boolean(msg.enabled);
    if (typeof msg.url === "string") {
      settings.customTunnelUrl = msg.url.trim().slice(0, 128);
    }
    if (typeof msg.token === "string") {
      settings.customTunnelToken = msg.token.trim().slice(0, 1024);
    }
    saveSettings();
    postToNative({
      type: "SET_TUNNEL_CONFIG",
      enabled: settings.customTunnelEnabled,
      url: settings.customTunnelUrl,
      token: settings.customTunnelToken,
    });
    sendResponse({ ok: true });
    return true;
  }

  // Player controls from popup
  if (msg.type === "POPUP_PLAYPAUSE") {
    sendToYTM({ type: "PLAYPAUSE" });
    sendResponse({ ok: true });
    return true;
  }
  if (msg.type === "POPUP_NEXT") {
    sendToYTM({ type: "NEXT" });
    sendResponse({ ok: true });
    return true;
  }
  if (msg.type === "POPUP_PREV") {
    sendToYTM({ type: "PREV" });
    sendResponse({ ok: true });
    return true;
  }
  if (msg.type === "POPUP_SEEK") {
    if (typeof msg.time === "number" && Number.isFinite(msg.time) && msg.time >= 0) {
      sendToYTM({ type: "SEEK", time: msg.time });
    }
    sendResponse({ ok: true });
    return true;
  }
  if (msg.type === "POPUP_OPEN_TAB") {
    const openFallback = () => {
      if (currentState && isAllowedYouTubeUrl(currentState.songUrl)) {
        _br.tabs.create({ url: currentState.songUrl });
      }
    };
    if (activeTabId !== null) {
      _br.tabs.get(activeTabId, (tab) => {
        if (_br.runtime.lastError || !tab) {
          activeTabId = null;
          openFallback();
          return;
        }
        _br.tabs.update(tab.id, { active: true }, () => {
          if (_br.runtime.lastError) {
            openFallback();
            return;
          }
          if (_br.windows && typeof _br.windows.update === "function" && tab.windowId != null) {
            _br.windows.update(tab.windowId, { focused: true }, () => {
              if (_br.runtime.lastError) {}
            });
          }
        });
      });
    } else {
      openFallback();
    }
    sendResponse({ ok: true });
    return true;
  }
});

// Optional browser keyboard shortcuts (users assign keys in browser extension shortcuts)
if (_br.commands && _br.commands.onCommand) {
  _br.commands.onCommand.addListener((command) => {
    if (command === "play-pause") {
      sendToYTM({ type: "PLAYPAUSE" });
    } else if (command === "next-track") {
      sendToYTM({ type: "NEXT" });
    } else if (command === "prev-track") {
      sendToYTM({ type: "PREV" });
    } else if (command === "toggle-rpc") {
      rpcStopped = !rpcStopped;
      if (rpcStopped) {
        postToNative({ type: "CLEAR" });
      } else if (currentState) {
        postToNative({ type: "UPDATE", data: currentState });
      }
    }
  });
}
