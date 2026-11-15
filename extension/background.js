const _br = (typeof browser !== 'undefined' ? browser : chrome);

let port = null;
let currentState = null;
let activeTabId = null;
let rpcStopped = false;

// Persisted settings
let settings = { listenAlong: true, youtubeEnabled: false };

_br.storage.local.get("settings", (r) => {
  if (r && r.settings) settings = Object.assign(settings, r.settings);
  // Apply initial tunnel state to bridge if disabled
  if (!settings.listenAlong) {
    postToNative({ type: "TUNNEL_OFF" });
  }
});

function saveSettings() {
  _br.storage.local.set({ settings });
  // Notify all tabs
  _br.tabs.query({}, (tabs) => {
    for (let tab of tabs) {
      if (tab.url && (tab.url.includes("music.youtube.com") || tab.url.includes("youtube.com"))) {
        _br.tabs.sendMessage(tab.id, { type: "SETTINGS_UPDATED", settings }, () => {
          if (_br.runtime.lastError) {} // ignore
        });
      }
    }
  });
}

function connectNative() {
  if (port) return;
  port = _br.runtime.connectNative("ytm_rpc_host");
  port.onMessage.addListener((msg) => {
    // console.log("Native msg:", msg);
  });
  port.onDisconnect.addListener(() => {
    port = null;
    setTimeout(connectNative, 5000);
  });
}

function postToNative(msg) {
  if (!port) connectNative();
  if (port) {
    try {
      port.postMessage(msg);
    } catch (e) {
      port = null;
    }
  }
}

connectNative();

function fallbackSendToYTM(msg) {
  _br.tabs.query({ url: "*://*.youtube.com/*" }, (tabs) => {
    let ytmTabs = tabs.filter(t => t.url.includes("music.youtube.com"));
    let ytTabs = tabs.filter(t => !t.url.includes("music.youtube.com"));
    let target = ytmTabs.length > 0 ? ytmTabs[0] : (ytTabs.length > 0 ? ytTabs[0] : null);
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
          if (_br.runtime.lastError) {}
        });
      }
    });
  } else {
    fallbackSendToYTM(msg);
  }
}

_br.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "GET_SETTINGS") {
    sendResponse(settings);
    return true;
  }
  
  if (msg.type === "UPDATE") {
    currentState = msg.data;
    if (sender && sender.tab) activeTabId = sender.tab.id;
    if (!rpcStopped) postToNative({ type: "UPDATE", data: msg.data });
    sendResponse({ ok: true });
    return true;
  }
  
  if (msg.type === "CLEAR") {
    currentState = null;
    postToNative({ type: "CLEAR" });
    sendResponse({ ok: true });
    return true;
  }
  
  // Popup requests
  if (msg.type === "POPUP_GET_STATE") {
    if (currentState) {
      sendResponse({ state: currentState, settings, manuallyClear: rpcStopped });
    } else {
      sendResponse({ state: null, settings, manuallyClear: rpcStopped });
    }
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
    settings.listenAlong = msg.value;
    saveSettings();
    postToNative({ type: msg.value ? "TUNNEL_ON" : "TUNNEL_OFF" });
    sendResponse({ ok: true });
    return true;
  }
  
  if (msg.type === "POPUP_SET_YOUTUBE") {
    settings.youtubeEnabled = msg.value;
    saveSettings();
    sendResponse({ ok: true });
    return true;
  }

  // Player controls from popup
  if (msg.type === "POPUP_PLAYPAUSE")  { sendToYTM({ type: "PLAYPAUSE" }); sendResponse({ ok: true }); return true; }
  if (msg.type === "POPUP_NEXT")       { sendToYTM({ type: "NEXT" });      sendResponse({ ok: true }); return true; }
  if (msg.type === "POPUP_PREV")       { sendToYTM({ type: "PREV" });      sendResponse({ ok: true }); return true; }
  if (msg.type === "POPUP_SEEK")       { sendToYTM({ type: "SEEK", time: msg.time }); sendResponse({ ok: true }); return true; }
  if (msg.type === "POPUP_OPEN_TAB")   {
    if (currentState && currentState.songUrl) _br.tabs.create({ url: currentState.songUrl });
    sendResponse({ ok: true });
    return true;
  }
});
