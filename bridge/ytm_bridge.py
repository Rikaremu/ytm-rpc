#!/usr/bin/env python3
"""
YouTube Music -> Discord Rich Presence Bridge
Native Messaging Host for Firefox / Chromium extension ytm-rpc@rika

Protocol: Native messaging = 4-byte little-endian length prefix + UTF-8 JSON

Extras:
- WebSocket + HTTP server on port 28452 for real-time listen-along
- Cloudflare Quick Tunnel (no account needed) for public access
- Live drift telemetry + initial buffering offset compensation on the web player
"""

import sys
import json
import struct
import time
import threading
import logging
import logging.handlers
import os
import signal
import subprocess
import re
import asyncio
import queue
import socket
import hashlib
import hmac
import math
import secrets
from collections import deque
from urllib.parse import urlparse, parse_qs, quote_plus

# PyInstaller compatibility: when built with --noconsole, stdin/stdout are None.
if sys.stdin is None:
    sys.stdin = open(0, "rb", buffering=0)   # type: ignore[assignment]
if sys.stdout is None:
    sys.stdout = open(1, "wb", buffering=0)  # type: ignore[assignment]

_stdin_bin  = getattr(sys.stdin, "buffer", sys.stdin)
_stdout_bin = getattr(sys.stdout, "buffer", sys.stdout)

# _assets_dir: bundled read-only assets (when frozen)
# _dir: persistent writable dir alongside the executable/script
if getattr(sys, "frozen", False):
    _dir        = os.path.dirname(sys.executable)
    _assets_dir = getattr(sys, "_MEIPASS", _dir)
else:
    _dir        = os.path.dirname(os.path.abspath(__file__))
    _assets_dir = _dir

# Logging

_log_handler = logging.handlers.RotatingFileHandler(
    os.path.join(_dir, "ytm_bridge.log"),
    maxBytes=512 * 1024,
    backupCount=1,
    encoding="utf-8",
)
logging.basicConfig(
    handlers=[_log_handler],
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("ytm_bridge")

# Config

def load_config():
    path = os.path.join(_dir, "config.json")
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception as e:
        log.error(f"Failed to load config.json: {e}")
        return {}

cfg                 = load_config()
CLIENT_ID           = str(cfg.get("client_id", "")).strip()
DEFAULT_YT_CLIENT_ID = "1585392184134340731"
YOUTUBE_CLIENT_ID   = str(cfg.get("youtube_client_id", DEFAULT_YT_CLIENT_ID)).strip()
SYNC_PORT           = int(cfg.get("sync_port", 28452))
TUNNEL_URL_FILE     = os.path.join(_dir, "tunnel_url.txt")
SESSION_FILE        = os.path.join(_dir, "session.json")
IPC_TOKEN_FILE      = os.path.join(_dir, ".ipc_token")
SESSION_RESET_SEC   = 300        # reset listened timer after > 5 minutes paused/stopped
PAUSED_TIMEOUT_SEC  = 600        # auto-clear Show When Paused after 10 minutes idle
MAX_NATIVE_MSG_BYTES = 1_048_576 # 1 MB cap per native-messaging frame
DEFAULT_MAX_LISTENERS = 100      # default concurrent Listen Along WebSocket clients
MAX_YT_SYNC_LISTENERS = 200      # auto-cap for Cloudflare YT Sync mode
MAX_WEBRTC_LISTENERS  = 10000    # upper sanity bound for custom WebRTC Live Audio rooms
MAX_WS_CLIENTS        = DEFAULT_MAX_LISTENERS

# Listener HTML page (served to friends)

LISTENER_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Listen Along</title>
<link rel="preconnect" href="https://www.youtube.com">
<link rel="preconnect" href="https://i.ytimg.com">
<style>
*{box-sizing:border-box;margin:0;padding:0}
::selection{background:rgba(255,42,42,.32);color:#fff}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0d0d0d;color:#e4e4e4;min-height:100vh;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;padding:16px;position:relative;overflow-x:hidden;caret-color:#ff3333;}
button:focus-visible,a:focus-visible,input:focus-visible{outline:2px solid #ff4747;outline-offset:2px}
.bg-wrap{position:fixed;inset:0;z-index:-1;overflow:hidden;pointer-events:none;background:#0d0d0d;}
#bg-art{width:100%;height:100%;object-fit:cover;filter:blur(52px) saturate(1.45) brightness(.42);transform:scale(1.22);opacity:0;transition:opacity .7s ease;}
#bg-art.visible{opacity:1;}
.card{width:360px;max-width:100%;background:rgba(20,20,20,.9);backdrop-filter:blur(12px);border:1px solid rgba(255,255,255,.08);border-radius:16px;overflow:hidden;box-shadow:0 12px 48px rgba(0,0,0,.72);position:relative;transition:width .25s ease;}
.card.video-mode{width:min(860px,96vw);}
.art-wrap{position:relative;height:200px;background:#111;overflow:hidden}
.card.video-mode .art-wrap{display:none}
.yt-stage{position:absolute;left:-9999px;top:0;width:200px;height:112px;opacity:0;pointer-events:none;background:#000;}
.card.video-mode .yt-stage{position:relative;left:0;width:100%;aspect-ratio:16/9;height:auto;opacity:1;pointer-events:auto;}
.yt-stage iframe,#yt-player{width:100%;height:100%;border:0;display:block;}
#art{width:100%;height:100%;object-fit:cover;display:none}
.art-ph{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:64px;color:#1e1e1e}
.pulse-ring{position:absolute;inset:0;box-shadow:inset 0 0 0 2px rgba(255,42,42,.55),inset 0 0 24px rgba(255,42,42,.22);opacity:0;transition:opacity .4s;pointer-events:none;}
.pulse-ring.playing{animation:pulseGlow 2.4s ease-in-out infinite;}
.pulse-ring.beat-live{animation:none!important;transition:opacity 75ms linear;}
@keyframes pulseGlow{0%,100%{opacity:.35}50%{opacity:.95}}
.body{padding:16px 18px 18px}
.conn-row{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
.conn{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;padding:3px 8px;border-radius:4px}
.conn.connected{background:#1a3320;color:#27d466}
.conn.connecting{background:#1f1f1f;color:#969696}
.conn.error{background:#2a1111;color:#ff6b6e}
.mode-pill{display:none;font-size:11px;font-weight:700;letter-spacing:.4px;text-transform:uppercase;padding:3px 7px;border-radius:4px;background:#182436;color:#7ec0ff;margin-left:6px}
.mode-pill.live-audio{display:inline-block;background:#162921;color:#3de085}
.mode-pill.fallback{display:inline-block;background:#2a2010;color:#f3bf66}
.conn-left{display:flex;align-items:center;min-width:0}
.host-tag{display:none;font-size:11.5px;color:#adadad;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:48%}
.host-tag.show{display:block}
.song{font-size:17px;font-weight:700;color:#fff;line-height:1.3;margin-bottom:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.artist{font-size:12.5px;color:#a8a8a8;margin-bottom:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prog-bg{height:4px;border-radius:2px;background:#2a2a2a;margin-bottom:4px}
.prog-fill{height:100%;border-radius:2px;background:linear-gradient(90deg,#ff1a1a,#ff6b35);width:0;transition:width .25s linear}
.times{display:flex;justify-content:space-between;font-size:11px;color:#9e9e9e;font-variant-numeric:tabular-nums}
.sync-status{font-size:11.5px;color:#a6a6a6;text-align:center;margin-top:10px;padding-top:10px;border-top:1px solid #1e1e1e}
.sync-status.playing{color:#27d466}
.sync-status.paused{color:#b8b8b8}
.dbg{font-size:11px;color:#9e9e9e;text-align:center;margin-top:5px;font-variant-numeric:tabular-nums}
.drift-ok{color:#27d466}
.drift-warn{color:#f0b548}
.drift-bad{color:#ff6b6e}
.live-pill{color:#ff3333;font-weight:700;letter-spacing:.4px}
.prog-fill.live{width:100%!important;background:linear-gradient(90deg,#cc0000,#ff3333,#ff5252)}
.btn{display:flex;align-items:center;justify-content:center;gap:6px;width:100%;margin-top:10px;padding:9px;border:none;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer;text-align:center;text-decoration:none;user-select:none;-webkit-user-drag:none;touch-action:manipulation;transition:background .1s ease,border-color .1s ease,color .1s ease}
.btn-red{background:#ff1a1a;color:#fff}
.btn-red:hover{background:#e00}
.btn-red:active{background:#c50000}
.btn-ghost{background:#1f1f1f;color:#e4e4e4;border:1px solid #303030}
.btn-ghost:hover{background:#2a2a2a;color:#fff;border-color:#444}
.btn-ghost:active{background:#323232;border-color:#525252}
.btn-ghost.active{background:#2a1616;color:#ff6b6b;border-color:#522424}
.toolbar{display:flex;align-items:center;gap:6px;margin-top:10px;}
.toolbar .btn{margin-top:0;flex:1;padding:8px 8px;}
.resync-btn{flex:0 0 auto!important;width:auto!important;padding:8px 9px!important;font-size:11px;}
.resync-btn.ok{background:#1a3320;color:#1db954;border-color:#264d31;}
.shortcuts-hint{font-size:11px;color:rgba(255,255,255,.78);text-align:center;text-shadow:0 1px 4px rgba(0,0,0,.85);background:rgba(13,13,13,.45);padding:4px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.08);backdrop-filter:blur(6px);}
.vol-wrap{display:flex;align-items:center;gap:6px;background:#1b1b1b;border:1px solid #262626;border-radius:8px;padding:5px 9px;}
.vol-btn{background:none;border:none;color:#d0d0d0;cursor:pointer;display:flex;align-items:center;justify-content:center;padding:3px;border-radius:5px;user-select:none;-webkit-user-drag:none;touch-action:manipulation;transition:color .1s ease,background .1s ease;}
.vol-btn:hover{color:#fff;background:rgba(255,255,255,.08);}
.vol-btn:active{background:rgba(255,255,255,.15);}
.vol-slider{width:68px;accent-color:#ff2a2a;cursor:pointer;height:4px;}
.join-overlay{position:absolute;inset:0;background:rgba(13,13,13,.94);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;z-index:10;backdrop-filter:blur(4px);transition:opacity .3s;}
.join-overlay.hidden{opacity:0;pointer-events:none;}
.join-icon{width:54px;height:54px;border-radius:14px;background:#1a1a1a;border:1px solid #2a2a2a;color:#e0e0e0;display:flex;align-items:center;justify-content:center;}
.join-song{font-size:15px;font-weight:700;color:#fff;text-align:center;line-height:1.3;max-width:280px;}
.join-artist{font-size:12px;color:#999;text-align:center;}
.join-btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;margin-top:6px;padding:12px 28px;background:#ff1a1a;color:#fff;border:none;border-radius:10px;font-size:14px;font-weight:700;cursor:pointer;letter-spacing:.2px;user-select:none;-webkit-user-drag:none;touch-action:manipulation;transition:background .1s ease;}
.join-btn:hover{background:#e00;}
.join-btn:active{background:#c50000;}
.join-btn:disabled{opacity:.6;cursor:wait;}
.join-hint{font-size:11px;color:#969696;text-align:center;}
.pw-box{display:none;flex-direction:column;align-items:center;gap:8px;width:100%;max-width:260px;}
.pw-box.show{display:flex;}
.pw-input{width:100%;padding:10px 12px;border-radius:8px;border:1px solid #303030;background:#161616;color:#fff;font-size:13px;outline:none;text-align:center;transition:border-color .15s;}
.pw-input:focus{border-color:#ff3333;}
.pw-err{font-size:11px;color:#ff6b6b;text-align:center;line-height:1.4;min-height:15px;max-width:270px;}
.credits{display:flex;align-items:center;justify-content:center;gap:10px;font-size:11px;color:rgba(255,255,255,.8);text-shadow:0 1px 4px rgba(0,0,0,.85);background:rgba(13,13,13,.48);padding:5px 12px;border-radius:999px;border:1px solid rgba(255,255,255,.08);backdrop-filter:blur(6px);}
.credits a{display:inline-flex;align-items:center;gap:4px;color:rgba(255,255,255,.88);text-decoration:none;transition:color .15s;}
.credits a:hover{color:#fff;}
.credits svg{width:14px;height:14px;fill:currentColor;display:block;}
.react-stage{position:fixed;inset:0;pointer-events:none;overflow:hidden;z-index:20;}
.react-float{position:absolute;bottom:18%;font-size:28px;line-height:1;opacity:0;will-change:transform,opacity;animation:reactFloat 1.8s ease-out forwards;}
@keyframes reactFloat{0%{transform:translateY(0) scale(.7);opacity:0}15%{opacity:1;transform:translateY(-24px) scale(1.1)}100%{transform:translateY(-220px) scale(.95);opacity:0}}
.react-bar{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-top:10px;padding-top:10px;border-top:1px solid #1e1e1e;}
.react-btn{flex:1;background:#1b1b1b;border:1px solid #262626;border-radius:8px;padding:6px 0;font-size:15px;line-height:1;cursor:pointer;user-select:none;-webkit-user-drag:none;touch-action:manipulation;transition:background .1s ease,border-color .1s ease;}
.react-btn:hover{background:#252525;border-color:#3a3a3a;}
.react-btn:active{background:#303030;border-color:#505050;}
.react-btn:disabled{opacity:.45;cursor:not-allowed;transform:none;}
.queue-box{display:none;margin-top:10px;border-top:1px solid #1e1e1e;padding-top:8px;}
.queue-box.show{display:block;}
.queue-toggle{width:100%;background:none;border:none;color:#a8a8a8;font-size:11px;font-weight:700;letter-spacing:.3px;display:flex;align-items:center;justify-content:space-between;padding:4px 2px;cursor:pointer;}
.queue-toggle:hover{color:#fff;}
.queue-list{display:none;margin-top:6px;max-height:165px;overflow-y:auto;padding-right:2px;}
.queue-list::-webkit-scrollbar{width:5px;}
.queue-list::-webkit-scrollbar-thumb{background:#343434;border-radius:4px;}
.queue-box.open .queue-list{display:block;}
.queue-item{display:flex;align-items:center;gap:8px;padding:5px 6px;border-radius:6px;font-size:11px;}
.queue-item:nth-child(odd){background:#181818;}
.queue-idx{color:#8e8e8e;font-size:11px;width:16px;text-align:right;flex-shrink:0;font-variant-numeric:tabular-nums;}
.queue-meta{flex:1;min-width:0;}
.queue-title{color:#e6e6e6;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.queue-artist{color:#9e9e9e;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.queue-dur{color:#909090;font-size:11px;flex-shrink:0;font-variant-numeric:tabular-nums;}
.tune-box{margin-top:10px;border-top:1px solid #1e1e1e;padding-top:8px;}
.tune-body{display:none;margin-top:8px;padding:10px;border-radius:8px;background:#161616;border:1px solid #262626;flex-direction:column;gap:10px;}
.tune-box.open .tune-body{display:flex;animation:tuneIn .14s cubic-bezier(.2,0,0,1) both;}
@keyframes tuneIn{from{opacity:0;transform:translateY(-3px)}to{opacity:1;transform:none}}
.tune-row{display:flex;flex-direction:column;gap:5px;}
.tune-row-top{display:flex;align-items:center;justify-content:space-between;gap:8px;}
.tune-label{font-size:11.5px;font-weight:600;color:#e6e6e6;}
.tune-val-wrap{display:flex;align-items:center;gap:6px;}
.tune-val{font-size:11px;font-weight:700;color:#27d466;font-variant-numeric:tabular-nums;min-width:48px;text-align:right;}
.tune-reset{background:#222;border:1px solid #363636;color:#d6d6d6;font-size:11px;font-weight:600;padding:3px 9px;border-radius:5px;cursor:pointer;user-select:none;-webkit-user-drag:none;touch-action:manipulation;transition:background .1s ease,border-color .1s ease,color .1s ease;}
.tune-reset:hover{background:#2f2f2f;border-color:#4a4a4a;color:#fff;}
.tune-reset:active{background:#383838;border-color:#5a5a5a;color:#fff;}
.tune-slider{width:100%;accent-color:#1db954;cursor:pointer;height:4px;}
.tune-help{font-size:11px;color:#989898;line-height:1.35;}
.tune-switch-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding-top:8px;border-top:1px solid #222;}
.mini-toggle{position:relative;display:inline-block;width:36px;height:20px;flex-shrink:0;user-select:none;-webkit-user-drag:none;touch-action:manipulation;}
.mini-toggle input{opacity:0;width:0;height:0;}
.mini-slider{position:absolute;cursor:pointer;inset:0;background:#2b2b2b;border:1px solid #3a3a3a;border-radius:20px;transition:background .12s ease,border-color .12s ease;}
.mini-toggle:hover .mini-slider{background:#343434;border-color:#4a4a4a;}
.mini-slider:before{content:"";position:absolute;width:14px;height:14px;left:2px;bottom:2px;background:#f2f2f2;border-radius:14px;box-shadow:0 1px 3px rgba(0,0,0,.45);transition:transform .12s ease-out;}
.mini-toggle input:checked + .mini-slider{background:#1db954;border-color:#22c95d;}
.mini-toggle:hover input:checked + .mini-slider{background:#22c95d;}
.mini-toggle input:checked + .mini-slider:before{transform:translateX(16px);}
.mini-toggle input:focus-visible + .mini-slider{outline:2px solid #ff4747;outline-offset:2px;}
@media (prefers-reduced-motion: reduce){
  .pulse-ring.playing,.react-float,.tune-box.open .tune-body{animation:none!important;}
  *{transition-duration:.01ms!important;}
}
</style>
</head>
<body>
<div class="bg-wrap" aria-hidden="true"><img id="bg-art" alt=""></div>
<div class="react-stage" id="react-stage" aria-hidden="true"></div>
<audio id="rtc-audio" playsinline></audio>
<div class="card" id="card">
  <div class="join-overlay" id="join-overlay">
    <div class="join-icon" id="join-icon"><svg width="26" height="26" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z"/></svg></div>
    <div class="join-song" id="join-song">Waiting for stream&hellip;</div>
    <div class="join-artist" id="join-artist"></div>
    <div class="pw-box" id="pw-box">
      <input id="pw-input" class="pw-input" type="password" maxlength="64" autocomplete="off" placeholder="Room password">
      <div class="pw-err" id="pw-err"></div>
    </div>
    <button id="join-btn" class="join-btn">Join Stream</button>
    <div class="join-hint" id="join-hint">Audio &amp; video start when you tap Join</div>
  </div>
  <div class="art-wrap">
    <img id="art" alt="">
    <div class="art-ph" id="art-ph"><svg width="52" height="52" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z"/></svg></div>
    <div class="pulse-ring" id="pulse"></div>
  </div>
  <div class="yt-stage" id="yt-stage"><div id="yt-player"></div></div>
  <div class="body">
    <div class="conn-row">
      <div class="conn-left"><div class="conn connecting" id="conn">Connecting&hellip;</div><span class="mode-pill" id="mode-pill"></span></div>
      <div class="host-tag" id="host-tag"></div>
    </div>
    <div class="song" id="song">Waiting for host&hellip;</div>
    <div class="artist" id="artist">-</div>
    <div class="prog-bg"><div class="prog-fill" id="pfill"></div></div>
    <div class="times"><span id="tcur">0:00</span><span id="tdur">0:00</span></div>
    <div class="sync-status" id="sync">Tap Join Stream to listen</div>
    <div class="dbg" id="dbg">events: 0 &middot; drift: -</div>
    <div class="toolbar">
      <button id="mode-btn" class="btn btn-ghost" title="Switch between compact audio card and 16:9 video (V)">Watch Video</button>
      <button id="resync-btn" class="btn btn-ghost resync-btn" title="Force resync to host (R)">Resync</button>
      <div class="vol-wrap" title="Local volume (M to mute)">
        <button id="vol-btn" class="vol-btn" aria-label="Toggle mute"></button>
        <input id="vol-slider" class="vol-slider" type="range" min="0" max="100" value="100">
      </div>
    </div>
    <div class="react-bar" id="react-bar" aria-label="Send reaction">
      <button type="button" class="react-btn" data-emoji="&#10084;&#65039;" title="Love">&#10084;&#65039;</button>
      <button type="button" class="react-btn" data-emoji="&#128293;" title="Fire">&#128293;</button>
      <button type="button" class="react-btn" data-emoji="&#127925;" title="Vibe">&#127925;</button>
      <button type="button" class="react-btn" data-emoji="&#128079;" title="Clap">&#128079;</button>
      <button type="button" class="react-btn" data-emoji="&#128557;" title="Feels">&#128557;</button>
      <button type="button" class="react-btn" data-emoji="&#129327;" title="Mind blown">&#129327;</button>
    </div>
    <div class="queue-box" id="queue-box">
      <button type="button" class="queue-toggle" id="queue-toggle" aria-expanded="false"><span id="queue-label">Up Next</span><span id="queue-arrow">&#9662;</span></button>
      <div class="queue-list" id="queue-list"></div>
    </div>
    <div class="tune-box" id="tune-box">
      <button type="button" class="queue-toggle" id="tune-toggle" aria-expanded="false"><span id="tune-label">Sync &amp; Audio Options</span><span id="tune-arrow">&#9662;</span></button>
      <div class="tune-body" id="tune-body">
        <div class="tune-row">
          <div class="tune-row-top">
            <label class="tune-label" id="offset-label" for="offset-slider">Sync Offset</label>
            <div class="tune-val-wrap">
              <span class="tune-val" id="offset-val">0 ms</span>
              <button type="button" class="tune-reset" id="offset-reset">Reset</button>
            </div>
          </div>
          <input id="offset-slider" class="tune-slider" type="range" min="-500" max="500" step="10" value="0" aria-label="Personal sync offset in milliseconds">
          <div class="tune-help" id="offset-help">Shift + for Bluetooth lag &middot; &minus; if ahead of host</div>
        </div>
        <div class="tune-switch-row">
          <div>
            <div class="tune-label">Beat Glow</div>
            <div class="tune-help">Pulse album ring with Live Audio beat</div>
          </div>
          <label class="mini-toggle" aria-label="Toggle beat-reactive album glow">
            <input type="checkbox" id="beat-toggle" checked>
            <span class="mini-slider"></span>
          </label>
        </div>
      </div>
    </div>
    <a id="open-link" class="btn btn-red" href="https://music.youtube.com" target="_blank" rel="noopener noreferrer" draggable="false">Open in YouTube Music &#8599;</a>
  </div>
</div>
<div class="credits">
  <span>YTM-RPC by Rika</span>
  <a href="https://github.com/Rikaremu/ytm-rpc" target="_blank" rel="noopener noreferrer" title="YTM-RPC on GitHub" aria-label="GitHub"><svg viewBox="0 0 24 24"><path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.57.1.78-.25.78-.55 0-.27-.01-1.17-.02-2.12-3.2.7-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.69-1.28-1.69-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.75.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.18 1.18a11.06 11.06 0 0 1 5.79 0c2.21-1.49 3.18-1.18 3.18-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.42-2.69 5.39-5.26 5.68.41.36.78 1.06.78 2.14 0 1.54-.01 2.79-.01 3.17 0 .31.21.66.79.55A11.5 11.5 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5z"/></svg><span>GitHub</span></a>
  <a href="https://buymeacoffee.com/rikarem" target="_blank" rel="noopener noreferrer" title="Support on Buy Me a Coffee" aria-label="Buy Me a Coffee"><svg viewBox="0 0 24 24"><path d="M18.5 5H4a1 1 0 0 0-1 1v7a6 6 0 0 0 6 6h4a6 6 0 0 0 5.65-4H19a3.5 3.5 0 0 0 0-7h-.5V6a1 1 0 0 0-1-1zm.5 8h-.1a6.1 6.1 0 0 0 .1-1V9.5h.5a1.5 1.5 0 0 1 0 3.5H19zM5 20h12a1 1 0 0 1 0 2H5a1 1 0 0 1 0-2z"/></svg><span>Coffee</span></a>
</div>
<div class="shortcuts-hint">Keys: M mute &middot; V video &middot; R resync &middot; T tune &middot; 1-6 react</div>
<script>
var player=null,playerReady=false,currentVid=null,pendingState=null,evtCount=0;
var localCur=0,localDur=0,localPaused=true,localLive=false,localSource='ytmusic',hostRate=1,localTs=performance.now(),joined=false;
var hostBehindLive=0,hostDvrWindow=0,liveEdgeBase=null,liveEdgeTs=0,liveCalibrated=false;
var pendingBufferSync=false,lastSeekAt=0,activeRate=1,embedFailed=false;
var videoMode=false,userModeChoice=null,savedVol=100,isMuted=false;
var authRequired=false,authed=true,wantsJoin=false,sessionPw='';
var lastReactSent=0,lastQueueSig='',wsConnected=false,listenerCount=0,hostName='';
var listenMode='youtube',rtcBitrateKbps=128,lastAppliedState=null,hostAdPlaying=false;
var rtcAudio=document.getElementById('rtc-audio'),rtcAudioUnlocked=false,rtcSinkClaimed=false;
var SILENT_WAV_URI='data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=';
var rtcParentPc=null,rtcParentId=null,rtcRemoteStream=null,rtcChildPcs={},rtcActive=false,rtcFallback=false,rtcFallbackReason='',rtcConnectTimer=null,rtcRetries=0,rtcTreeDepth=1;
var rtcStatsTimer=null,rtcStatsPrev=null,rtcStats={rttMs:null,bufMs:null,kbps:null},lastRtcResyncAt=0,rtcFlushTimer=null,resyncBtnTimer=null;
var rtcHighBufStreak=0,rtcDeadStreak=0,rtcPausedStreak=0,rtcAutoReconnCount=0,lastRtcAutoFlushAt=0,lastRtcAutoReconnAt=0,lastRtcTrackVid=null,rtcTrackFlushTimer=null;
var RTC_BASE_BUF_MS=80,RTC_HOP_LIPSYNC_SEC=0.12;
var RTC_ICE_CFG={iceServers:[{urls:['stun:stun.cloudflare.com:3478','stun:stun.l.google.com:19302']}]};

function canRelayAudio(){
  var ua=(navigator&&navigator.userAgent)||'';
  var isMob=/Mobi|Android|iPhone|iPad|iPod/i.test(ua);
  var saveData=!!(navigator&&navigator.connection&&navigator.connection.saveData);
  return !isMob&&!saveData;
}
var rateStep=0.05,requestedRate=1,rateCheckTimer=null;
var wsPingTimer=null,wsRttSamples=[],wsRttMs=null;
var reducedMotion=false;
try{reducedMotion=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;}catch(_){}
var userOffsetMs=0,rtcExtraBufMs=0,beatGlowEnabled=!reducedMotion;
try{
  var so=parseInt(localStorage.getItem('ytmrpc_offset_ms'),10);
  if(Number.isFinite(so))userOffsetMs=Math.max(-500,Math.min(500,Math.round(so/10)*10));
  var sb=parseInt(localStorage.getItem('ytmrpc_rtc_buf_ms'),10);
  if(Number.isFinite(sb))rtcExtraBufMs=Math.max(0,Math.min(500,Math.round(sb/10)*10));
  var bg=localStorage.getItem('ytmrpc_beat_glow');
  if(bg==='0')beatGlowEnabled=false;
  else if(bg==='1')beatGlowEnabled=true;
}catch(_){}
var beatCtx=null,beatSrc=null,beatAnalyser=null,beatBins=null;

function sanitizeRtcBitrate(v){
  var n=Number(v);
  return (n===96||n===192)?n:128;
}

function enableHiFiOpus(sdp,bitrateBps){
  if(!sdp||typeof sdp!=='string')return sdp;
  var m=sdp.match(/a=rtpmap:(\d+)\s+opus\/48000\/2/i);
  if(!m)return sdp;
  var pt=m[1],bps=Number(bitrateBps)||128000;
  var desired='stereo=1;sprop-stereo=1;maxaveragebitrate='+bps+';usedtx=0;cbr=0;useinbandfec=1';
  var fmtpRe=new RegExp('a=fmtp:'+pt+'\\s+([^\\r\\n]+)');
  if(fmtpRe.test(sdp)){
    return sdp.replace(fmtpRe,function(_m,existing){
      var parts=existing.split(';'),kept=[];
      for(var i=0;i<parts.length;i++){
        var p=parts[i].trim();
        if(p&&!/^(stereo|sprop-stereo|maxaveragebitrate|usedtx|cbr|useinbandfec)=/i.test(p))kept.push(p);
      }
      return 'a=fmtp:'+pt+' '+(kept.length?kept.join(';')+';':'')+desired;
    });
  }
  return sdp.replace(new RegExp('(a=rtpmap:'+pt+'\\s+opus\\/48000\\/2[^\\r\\n]*)'),'$1\r\na=fmtp:'+pt+' '+desired);
}

function applySenderBitrate(pc){
  if(!pc||!pc.getSenders)return;
  var maxBitrate=rtcBitrateKbps*1000;
  var senders=pc.getSenders();
  for(var i=0;i<senders.length;i++){
    var s=senders[i];
    if(!s.track||s.track.kind!=='audio'||!s.getParameters)continue;
    try{
      var params=s.getParameters()||{};
      if(!Array.isArray(params.encodings)||!params.encodings.length)params.encodings=[{}];
      params.encodings[0].maxBitrate=maxBitrate;
      var pr=s.setParameters(params);
      if(pr&&pr.catch)pr.catch(function(){});
    }catch(_){}
  }
}

function applyRtcBufferTarget(ms){
  var supported=false;
  if(!rtcParentPc||!rtcParentPc.getReceivers)return false;
  var raw=(ms===null||ms===undefined)?RTC_BASE_BUF_MS:Number(ms);
  var clamped=Math.max(0,Math.min(1000,Number.isFinite(raw)?raw:RTC_BASE_BUF_MS));
  var recs=rtcParentPc.getReceivers();
  for(var i=0;i<recs.length;i++){
    var r=recs[i];
    if(!r.track||r.track.kind!=='audio')continue;
    if('jitterBufferTarget' in r){
      try{r.jitterBufferTarget=clamped;supported=true;}catch(_){}
    } else if('playoutDelayHint' in r){
      try{r.playoutDelayHint=clamped/1000;supported=true;}catch(_){}
    }
  }
  return supported;
}

function flushRtcBuffer(restoreDelayMs){
  if(!rtcParentPc||!rtcActive)return false;
  var ok=applyRtcBufferTarget(0);
  if(rtcFlushTimer){clearTimeout(rtcFlushTimer);rtcFlushTimer=null;}
  rtcFlushTimer=setTimeout(function(){
    rtcFlushTimer=null;
    applyRtcBufferTarget(RTC_BASE_BUF_MS+rtcExtraBufMs);
  },restoreDelayMs||1600);
  return ok;
}

function unlockRtcAudioSink(){
  if(rtcAudioUnlocked||rtcSinkClaimed||!rtcAudio||rtcAudio.srcObject)return;
  rtcAudioUnlocked=true;
  try{
    rtcAudio.muted=true;
    rtcAudio.src=SILENT_WAV_URI;
    var p=rtcAudio.play();
    var done=function(){
      if(!rtcSinkClaimed&&!rtcAudio.srcObject){
        try{rtcAudio.pause();rtcAudio.removeAttribute('src');}catch(_){}
        applyVolume();
      }
    };
    if(p&&p.then)p.then(done,done);
    else done();
  }catch(_){}
}

function kickRtcAudioPlayback(forceRebind){
  if(!rtcAudio||!rtcRemoteStream)return;
  rtcSinkClaimed=true;
  try{rtcAudio.removeAttribute('src');}catch(_){}
  var needsBind=(rtcAudio.srcObject!==rtcRemoteStream)||(forceRebind&&(rtcAudio.paused||rtcAudio.readyState<2));
  if(needsBind){
    try{
      if(rtcAudio.srcObject===rtcRemoteStream){rtcAudio.srcObject=null;}
      rtcAudio.srcObject=rtcRemoteStream;
    }catch(_){}
  }
  applyVolume();
  try{
    var pr=rtcAudio.play();
    if(pr&&pr.then){
      pr.then(function(){
        if(rtcActive&&rtcRemoteStream&&beatGlowEnabled&&!beatCtx){
          startBeatAnalyser(rtcRemoteStream);
        }
      },function(){
        var ss2=qs('#sync');
        if(ss2){ss2.textContent='Click Resync to start Live Audio';ss2.className='sync-status paused';}
      });
    } else if(rtcActive&&rtcRemoteStream&&beatGlowEnabled&&!beatCtx){
      startBeatAnalyser(rtcRemoteStream);
    }
  }catch(_){}
}

function stopBeatAnalyser(){
  if(beatSrc){try{beatSrc.disconnect();}catch(_){}beatSrc=null;}
  if(beatCtx){try{beatCtx.close();}catch(_){}beatCtx=null;}
  beatAnalyser=null;beatBins=null;
  var pr=qs('#pulse');
  if(pr){pr.classList.remove('beat-live');pr.style.opacity='';pr.style.boxShadow='';}
}

function startBeatAnalyser(stream){
  stopBeatAnalyser();
  if(!beatGlowEnabled||reducedMotion||!stream)return;
  var AC=window.AudioContext||window.webkitAudioContext;
  if(!AC)return;
  try{
    beatCtx=new AC();
    beatSrc=beatCtx.createMediaStreamSource(stream);
    beatAnalyser=beatCtx.createAnalyser();
    beatAnalyser.fftSize=64;
    beatAnalyser.smoothingTimeConstant=0.72;
    beatSrc.connect(beatAnalyser); // read-only tap, never connected to destination
    beatBins=new Uint8Array(beatAnalyser.frequencyBinCount);
    if(beatCtx.state==='suspended'&&beatCtx.resume)beatCtx.resume().catch(function(){});
  }catch(_){stopBeatAnalyser();}
}

function updateBeatGlowFrame(){
  var pr=qs('#pulse');
  if(!pr)return;
  if(!beatGlowEnabled||reducedMotion||!rtcActive||!isUsingLiveAudio()||localPaused||!beatAnalyser||!beatBins){
    if(pr.classList.contains('beat-live')){
      pr.classList.remove('beat-live');pr.style.opacity='';pr.style.boxShadow='';
    }
    return;
  }
  if(beatCtx&&beatCtx.state==='suspended'&&beatCtx.resume){beatCtx.resume().catch(function(){});}
  beatAnalyser.getByteFrequencyData(beatBins);
  var sum=0,n=Math.min(10,beatBins.length);
  for(var i=0;i<n;i++)sum+=beatBins[i];
  var energy=(n>0?sum/(n*255):0);
  var op=Math.min(0.96,0.22+energy*0.85);
  var glow=Math.round(14+energy*28);
  pr.classList.add('beat-live');
  pr.style.opacity=op.toFixed(2);
  pr.style.boxShadow='inset 0 0 0 2px rgba(255,48,48,'+(0.42+energy*0.5).toFixed(2)+'),inset 0 0 '+glow+'px rgba(255,48,48,'+(0.16+energy*0.34).toFixed(2)+')';
}

function startRtcStatsPoller(){
  if(rtcStatsTimer){clearInterval(rtcStatsTimer);rtcStatsTimer=null;}
  rtcStatsPrev=null;
  rtcStats={rttMs:null,bufMs:null,kbps:null};
  rtcStatsTimer=setInterval(function(){
    if(!rtcParentPc||!rtcActive||!rtcParentPc.getStats)return;
    rtcParentPc.getStats().then(function(report){
      if(!rtcParentPc||!rtcActive)return;
      var rtt=null,bytes=null,ts=null,jbDelay=null,jbCount=null;
      report.forEach(function(st){
        if(st.type==='candidate-pair'&&st.state==='succeeded'&&(st.nominated||st.selected)){
          if(typeof st.currentRoundTripTime==='number')rtt=Math.round(st.currentRoundTripTime*1000);
        }
        if(st.type==='inbound-rtp'&&(st.kind==='audio'||st.mediaType==='audio')){
          if(typeof st.bytesReceived==='number'){bytes=st.bytesReceived;ts=st.timestamp;}
          if(typeof st.jitterBufferDelay==='number'&&typeof st.jitterBufferEmittedCount==='number'){
            jbDelay=st.jitterBufferDelay;jbCount=st.jitterBufferEmittedCount;
          }
        }
      });
      if(rtt!==null)rtcStats.rttMs=rtt;
      if(bytes!==null&&ts!==null&&rtcStatsPrev&&ts>rtcStatsPrev.ts){
        var dtSec=(ts-rtcStatsPrev.ts)/1000;
        var dBytes=Math.max(0,bytes-rtcStatsPrev.bytes);
        if(dtSec>0.2)rtcStats.kbps=Math.round((dBytes*8)/(dtSec*1000));
        if(jbDelay!==null&&jbCount!==null&&rtcStatsPrev.jbCount!==null&&jbCount>rtcStatsPrev.jbCount){
          rtcStats.bufMs=Math.round(((jbDelay-rtcStatsPrev.jbDelay)/(jbCount-rtcStatsPrev.jbCount))*1000);
        }
      }
      if(bytes!==null&&ts!==null){
        rtcStatsPrev={bytes:bytes,ts:ts,jbDelay:jbDelay,jbCount:jbCount};
      }
      // Auto-recover NetEQ jitter buffer bloat (e.g. 550-1000ms after MSE track switches)
      var nowS=performance.now();
      var canAutoReconn=rtcAutoReconnCount<3&&(nowS-lastRtcAutoReconnAt)>25000;
      var bufThresh=Math.max(360,RTC_BASE_BUF_MS+rtcExtraBufMs+240);
      var hardBufThresh=Math.max(550,RTC_BASE_BUF_MS+rtcExtraBufMs+420);
      if(rtcStats.bufMs!==null&&rtcStats.bufMs>bufThresh&&!localPaused&&!hostAdPlaying){
        rtcHighBufStreak++;
        if(rtcHighBufStreak>=2&&(nowS-lastRtcAutoFlushAt)>10000){
          lastRtcAutoFlushAt=nowS;
          flushRtcBuffer(1800);
        }
        if(rtcStats.bufMs>=hardBufThresh&&rtcHighBufStreak>=4&&canAutoReconn){
          lastRtcAutoReconnAt=nowS;
          rtcAutoReconnCount++;
          rtcHighBufStreak=0;
          startRtcJoin();
          return;
        }
      } else {
        rtcHighBufStreak=0;
      }
      // Auto-kick or resync if audio element stays silent/paused despite receiving live audio packets
      if(!localPaused&&!hostAdPlaying&&rtcStats.kbps!==null&&rtcStats.kbps>=15&&rtcAudio&&(rtcAudio.paused||rtcAudio.readyState<2)&&rtcRemoteStream){
        rtcPausedStreak++;
        kickRtcAudioPlayback(rtcPausedStreak>=2);
        if(rtcPausedStreak>=3&&canAutoReconn){
          lastRtcAutoReconnAt=nowS;
          rtcAutoReconnCount++;
          rtcPausedStreak=0;
          startRtcJoin();
          return;
        }
      } else {
        rtcPausedStreak=0;
      }
      if(!localPaused&&!hostAdPlaying&&rtcStats.kbps!==null&&rtcStats.kbps<4){
        rtcDeadStreak++;
        if(rtcDeadStreak>=4&&canAutoReconn){
          lastRtcAutoReconnAt=nowS;
          rtcAutoReconnCount++;
          rtcDeadStreak=0;
          startRtcJoin();
          return;
        }
      } else {
        rtcDeadStreak=0;
        if(rtcStats.kbps!==null&&rtcStats.kbps>=15&&rtcHighBufStreak===0&&rtcPausedStreak===0){
          rtcAutoReconnCount=0;
        }
      }
      updateDebugReadout();
    }).catch(function(){});
  },2000);
}

function renderTuneControls(){
  var lbl=qs('#offset-label'),sl=qs('#offset-slider'),val=qs('#offset-val'),help=qs('#offset-help'),bt=qs('#beat-toggle');
  var liveAudio=isUsingLiveAudio();
  if(lbl)lbl.textContent=liveAudio?'Extra Audio Buffer':'Sync Offset';
  if(sl){
    if(liveAudio){
      sl.min='0';sl.max='500';sl.step='10';sl.value=String(rtcExtraBufMs);
      if(val)val.textContent='+'+rtcExtraBufMs+' ms';
      if(help)help.textContent='Adds jitter cushion for flaky Wi-Fi (0 ms = lowest latency)';
    } else {
      sl.min='-500';sl.max='500';sl.step='10';sl.value=String(userOffsetMs);
      if(val)val.textContent=(userOffsetMs>0?'+':'')+userOffsetMs+' ms';
      if(help)help.textContent='Shift + for Bluetooth lag \u00b7 \u2212 if ahead of host';
    }
  }
  if(bt)bt.checked=beatGlowEnabled;
}

function sendWsPing(){
  if(!ws||ws.readyState!==1)return;
  try{ws.send(JSON.stringify({type:'PING',t:Math.round(performance.now())}));}catch(_){}
}

function recordWsPong(sentAt){
  if(typeof sentAt!=='number'||!Number.isFinite(sentAt))return;
  var rtt=performance.now()-sentAt;
  if(rtt<0||rtt>6000)return;
  wsRttSamples.push(rtt);
  if(wsRttSamples.length>5)wsRttSamples.shift();
  var sorted=wsRttSamples.slice().sort(function(a,b){return a-b;});
  wsRttMs=Math.round(sorted[Math.floor(sorted.length/2)]);
}

function getNetLeadSec(){
  if(wsRttMs===null)return 0;
  return Math.min(1.5,Math.max(0,(wsRttMs/2)/1000));
}

function isUsingLiveAudio(){
  return listenMode==='webrtc'&&!rtcFallback&&typeof RTCPeerConnection!=='undefined';
}

function renderModePill(){
  var mp=qs('#mode-pill');
  if(!mp)return;
  if(listenMode==='webrtc'){
    if(rtcFallback){
      mp.textContent='YT Fallback';
      mp.className='mode-pill fallback';
    } else if(rtcActive){
      mp.textContent='Live Audio';
      mp.className='mode-pill live-audio';
    } else {
      mp.textContent='P2P Audio';
      mp.className='mode-pill live-audio';
    }
  } else {
    mp.textContent='';
    mp.className='mode-pill';
  }
}

function teardownRtc(sendLeave){
  if(rtcConnectTimer){clearTimeout(rtcConnectTimer);rtcConnectTimer=null;}
  if(rtcStatsTimer){clearInterval(rtcStatsTimer);rtcStatsTimer=null;}
  if(rtcFlushTimer){clearTimeout(rtcFlushTimer);rtcFlushTimer=null;}
  if(rtcTrackFlushTimer){clearTimeout(rtcTrackFlushTimer);rtcTrackFlushTimer=null;}
  rtcStatsPrev=null;
  rtcStats={rttMs:null,bufMs:null,kbps:null};
  rtcHighBufStreak=0;
  rtcDeadStreak=0;
  rtcPausedStreak=0;
  rtcTreeDepth=1;
  rtcSinkClaimed=false;
  stopBeatAnalyser();
  if(rtcParentPc){try{rtcParentPc.close();}catch(_){}rtcParentPc=null;}
  rtcParentId=null;
  for(var cid in rtcChildPcs){
    if(Object.prototype.hasOwnProperty.call(rtcChildPcs,cid)){
      try{rtcChildPcs[cid].close();}catch(_){}
    }
  }
  rtcChildPcs={};
  rtcRemoteStream=null;
  rtcActive=false;
  if(rtcAudio){try{rtcAudio.pause();rtcAudio.srcObject=null;}catch(_){}}
  if(sendLeave&&ws&&ws.readyState===1){try{ws.send(JSON.stringify({type:'RTC_LEAVE'}));}catch(_){}}
  renderModePill();
  renderTuneControls();
}

function fallbackToYouTube(reason){
  rtcFallback=true;
  rtcFallbackReason=reason||'Direct audio unavailable - using YouTube Sync';
  teardownRtc(true);
  applyVolume();
  renderModePill();
  if(joined&&lastAppliedState){
    applyState(lastAppliedState,true);
  }
  if(joined){
    var ss=qs('#sync');
    if(ss&&!embedFailed){ss.textContent=rtcFallbackReason;ss.className='sync-status paused';}
  }
}

function startRtcJoin(){
  if(!joined||!authed||!ws||ws.readyState!==1)return;
  if(typeof RTCPeerConnection==='undefined'){
    fallbackToYouTube('Browser lacks WebRTC - using YouTube Sync');
    return;
  }
  rtcFallback=false;
  rtcFallbackReason='';
  teardownRtc(false);
  if(player&&playerReady&&!videoMode){try{player.pauseVideo();}catch(_){}}
  if(rtcConnectTimer)clearTimeout(rtcConnectTimer);
  rtcConnectTimer=setTimeout(function(){
    rtcConnectTimer=null;
    if(!rtcActive&&listenMode==='webrtc'&&!rtcFallback){
      fallbackToYouTube('Direct audio timed out (NAT/firewall) - switched to YouTube Sync');
    }
  },9000);
  var ss=qs('#sync');
  if(ss){ss.textContent='Connecting Live Audio stream\u2026';ss.className='sync-status paused';}
  renderModePill();
  try{ws.send(JSON.stringify({type:'RTC_JOIN',canRelay:canRelayAudio()}));}catch(_){}
}

function hotSwapRelayChildren(newTrack){
  if(!newTrack)return;
  try{if('contentHint' in newTrack)newTrack.contentHint='music';}catch(_){}
  for(var cid in rtcChildPcs){
    if(!Object.prototype.hasOwnProperty.call(rtcChildPcs,cid))continue;
    var cpc=rtcChildPcs[cid];
    if(!cpc||!cpc.getSenders)continue;
    try{
      var senders=cpc.getSenders();
      for(var si=0;si<senders.length;si++){
        var snd=senders[si];
        if(snd&&snd.track&&snd.track.kind==='audio'&&snd.replaceTrack){
          snd.replaceTrack(newTrack).catch(function(){});
          break;
        }
      }
    }catch(_){}
  }
}

function flushPendingIce(pc){
  if(!pc||!pc._pendingIce||!pc._pendingIce.length)return;
  var list=pc._pendingIce.splice(0,pc._pendingIce.length);
  for(var i=0;i<list.length;i++){
    try{pc.addIceCandidate(new RTCIceCandidate(list[i])).catch(function(){});}catch(_){}
  }
}

function addIceOrQueue(pc,cand){
  if(!pc||!cand)return;
  if(pc._remoteSet){
    try{pc.addIceCandidate(new RTCIceCandidate(cand)).catch(function(){});}catch(_){}
  } else {
    if(!pc._pendingIce)pc._pendingIce=[];
    if(pc._pendingIce.length<64)pc._pendingIce.push(cand);
  }
}

function createRtcAnswerer(parentId,depth){
  if(rtcParentPc){try{rtcParentPc.close();}catch(_){}}
  rtcParentId=parentId;
  if(typeof depth==='number'&&depth>=1)rtcTreeDepth=depth;
  var pc=new RTCPeerConnection(RTC_ICE_CFG);
  pc._remoteSet=false;
  pc._pendingIce=[];
  rtcParentPc=pc;
  pc.onicecandidate=function(ev){
    if(ev.candidate&&ws&&ws.readyState===1){
      try{ws.send(JSON.stringify({type:'RTC_SIGNAL',to:parentId,signal:{candidate:ev.candidate.toJSON?ev.candidate.toJSON():{candidate:ev.candidate.candidate,sdpMid:ev.candidate.sdpMid,sdpMLineIndex:ev.candidate.sdpMLineIndex}}}));}catch(_){}
    }
  };
  pc.ontrack=function(ev){
    if(pc!==rtcParentPc)return;
    var stream=(ev.streams&&ev.streams[0])?ev.streams[0]:new MediaStream([ev.track]);
    rtcRemoteStream=stream;
    rtcActive=true;
    rtcRetries=0;
    rtcHighBufStreak=0;
    rtcDeadStreak=0;
    if(rtcConnectTimer){clearTimeout(rtcConnectTimer);rtcConnectTimer=null;}
    if(player&&playerReady&&!videoMode){try{player.pauseVideo();}catch(_){}}
    kickRtcAudioPlayback(false);
    // Firefox fires ontrack inside setRemoteDescription BEFORE ICE connects and while track.muted is true.
    // Re-kick playback the exact moment real audio packets unmute the track!
    if(ev.track&&ev.track.addEventListener){
      ev.track.addEventListener('unmute',function(){
        if(pc!==rtcParentPc)return;
        kickRtcAudioPlayback(true);
        applyRtcBufferTarget(RTC_BASE_BUF_MS+rtcExtraBufMs);
      });
    }
    var freshTrack=(stream.getAudioTracks&&stream.getAudioTracks()[0])||ev.track;
    hotSwapRelayChildren(freshTrack);
    applyRtcBufferTarget(RTC_BASE_BUF_MS+rtcExtraBufMs);
    startRtcStatsPoller();
    renderModePill();
    renderTuneControls();
    var ss=qs('#sync');
    if(ss){ss.textContent=syncStatusText();ss.className='sync-status '+(localPaused||hostAdPlaying?'paused':'playing');}
    if(ws&&ws.readyState===1){try{ws.send(JSON.stringify({type:'RTC_READY',canRelay:canRelayAudio()}));}catch(_){}}
  };
  pc.oniceconnectionstatechange=function(){
    if(pc!==rtcParentPc)return;
    var st=pc.iceConnectionState;
    if(st==='connected'||st==='completed'){
      if(rtcRemoteStream){
        kickRtcAudioPlayback(false);
        applyRtcBufferTarget(RTC_BASE_BUF_MS+rtcExtraBufMs);
      }
      return;
    }
    if(st==='failed'||st==='closed'){
      var wasParent=rtcParentId;
      rtcActive=false;
      if(rtcRetries<2&&wasParent&&wasParent!=='HOST'&&ws&&ws.readyState===1){
        rtcRetries++;
        try{ws.send(JSON.stringify({type:'RTC_FAILED',peerId:wasParent}));}catch(_){}
      } else {
        fallbackToYouTube('Direct audio blocked by network (NAT) - switched to YouTube Sync');
      }
    }
  };
  return pc;
}

function createRtcRelayOfferer(childId){
  if(!rtcRemoteStream||!rtcActive)return;
  if(rtcChildPcs[childId]){try{rtcChildPcs[childId].close();}catch(_){}}
  var pc=new RTCPeerConnection(RTC_ICE_CFG);
  pc._remoteSet=false;
  pc._pendingIce=[];
  rtcChildPcs[childId]=pc;
  var tracks=rtcRemoteStream.getAudioTracks();
  for(var i=0;i<tracks.length;i++){
    try{if('contentHint' in tracks[i])tracks[i].contentHint='music';}catch(_){}
    try{pc.addTrack(tracks[i],rtcRemoteStream);}catch(_){}
  }
  applySenderBitrate(pc);
  pc.onicecandidate=function(ev){
    if(ev.candidate&&ws&&ws.readyState===1){
      try{ws.send(JSON.stringify({type:'RTC_SIGNAL',to:childId,signal:{candidate:ev.candidate.toJSON?ev.candidate.toJSON():{candidate:ev.candidate.candidate,sdpMid:ev.candidate.sdpMid,sdpMLineIndex:ev.candidate.sdpMLineIndex}}}));}catch(_){}
    }
  };
  pc.oniceconnectionstatechange=function(){
    if(pc.iceConnectionState==='failed'||pc.iceConnectionState==='closed'){
      if(rtcChildPcs[childId]===pc){try{pc.close();}catch(_){}delete rtcChildPcs[childId];}
    }
  };
  pc.createOffer({offerToReceiveAudio:false,offerToReceiveVideo:false}).then(function(offer){
    return pc.setLocalDescription(offer).then(function(){return offer;});
  }).then(function(offer){
    if(ws&&ws.readyState===1){
      ws.send(JSON.stringify({type:'RTC_SIGNAL',to:childId,signal:{sdp:{type:offer.type,sdp:enableHiFiOpus(offer.sdp,rtcBitrateKbps*1000)}}}));
    }
  }).catch(function(){});
}

function handleRtcSignal(fromId,sig){
  if(!sig)return;
  if(fromId===rtcParentId&&rtcParentPc){
    var ppc=rtcParentPc;
    if(sig.sdp&&sig.sdp.type==='offer'){
      var mungedOffer={type:'offer',sdp:enableHiFiOpus(sig.sdp.sdp,rtcBitrateKbps*1000)};
      ppc.setRemoteDescription(new RTCSessionDescription(mungedOffer)).catch(function(){
        return ppc.setRemoteDescription(new RTCSessionDescription(sig.sdp));
      }).then(function(){
        ppc._remoteSet=true;
        flushPendingIce(ppc);
        return ppc.createAnswer();
      }).then(function(ans){
        // Keep local setLocalDescription unmodified (Firefox throws InvalidModificationError if local SDP is mutated)
        return ppc.setLocalDescription(ans).then(function(){return ans;});
      }).then(function(ans){
        if(ws&&ws.readyState===1){
          ws.send(JSON.stringify({type:'RTC_SIGNAL',to:fromId,signal:{sdp:{type:ans.type,sdp:enableHiFiOpus(ans.sdp,rtcBitrateKbps*1000)}}}));
        }
      }).catch(function(){
        fallbackToYouTube('WebRTC handshake failed - switched to YouTube Sync');
      });
    } else if(sig.candidate){
      addIceOrQueue(ppc,sig.candidate);
    }
  } else if(rtcChildPcs[fromId]){
    var cpc=rtcChildPcs[fromId];
    if(sig.sdp&&sig.sdp.type==='answer'){
      var mungedAns={type:'answer',sdp:enableHiFiOpus(sig.sdp.sdp,rtcBitrateKbps*1000)};
      cpc.setRemoteDescription(new RTCSessionDescription(mungedAns)).catch(function(){
        return cpc.setRemoteDescription(new RTCSessionDescription(sig.sdp));
      }).then(function(){
        cpc._remoteSet=true;
        applySenderBitrate(cpc);
        flushPendingIce(cpc);
      }).catch(function(){});
    } else if(sig.candidate){
      addIceOrQueue(cpc,sig.candidate);
    }
  }
}

function renderHostName(){
  var tag=qs('#host-tag');
  if(hostName){
    if(tag){tag.textContent='with '+hostName;tag.className='host-tag show';}
    document.title='Listen Along \u00b7 '+hostName;
  } else {
    if(tag){tag.textContent='';tag.className='host-tag';}
    document.title='Listen Along';
  }
}

function updateBgArt(url){
  var bg=qs('#bg-art');
  if(!bg)return;
  if(url&&url.indexOf('https://')===0){
    if(bg.getAttribute('src')!==url){bg.setAttribute('src',url);}
    bg.className='visible';
  } else {
    bg.className='';
    bg.removeAttribute('src');
  }
}

function renderConnBadge(){
  if(!connEl)return;
  if(!wsConnected)return;
  connEl.textContent=listenerCount>0?('Connected \u00b7 '+listenerCount+' listening'):'Connected';
  connEl.className='conn connected';
}

function updateMediaSession(title,artist,artworkUrl,paused){
  try{
    if(!('mediaSession' in navigator)||typeof MediaMetadata==='undefined')return;
    if(!title){
      navigator.mediaSession.metadata=null;
      navigator.mediaSession.playbackState='none';
      return;
    }
    var art=[];
    if(artworkUrl&&artworkUrl.indexOf('https://')===0){
      art=[{src:artworkUrl,sizes:'512x512',type:'image/jpeg'}];
    }
    navigator.mediaSession.metadata=new MediaMetadata({title:title,artist:artist||'YouTube Music',artwork:art});
    navigator.mediaSession.playbackState=paused?'paused':'playing';
  }catch(_){}
}
try{var sv=parseInt(localStorage.getItem('ytm_vol'),10);if(!isNaN(sv)&&sv>=0&&sv<=100)savedVol=sv;}catch(_){}
var SEEK_LEAD_SEC=0.25,SEEK_COOLDOWN_MS=4000,BIG_JUMP_SEC=6.0,BIG_JUMP_COOLDOWN_MS=1000,HARD_SEEK_SEC=2.2,BUFFER_SYNC_MIN_SEC=0.55;
var LIVE_EDGE_TOL_SEC=15;

var ICO={
  music:'M12 3v10.55c-.59-.34-1.27-.55-2-.55-2.21 0-4 1.79-4 4s1.79 4 4 4 4-1.79 4-4V7h4V3h-6z',
  lock:'M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zm3.1-9H8.9V6c0-1.71 1.39-3.1 3.1-3.1 1.71 0 3.1 1.39 3.1 3.1v2z',
  video:'M17 10.5V7c0-.55-.45-1-1-1H4c-.55 0-1 .45-1 1v10c0 .55.45 1 1 1h12c.55 0 1-.45 1-1v-3.5l4 4v-11l-4 4z',
  sync:'M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z',
  volHigh:'M3 9v6h4l5 5V4L7 9H3zm13.5 3A4.5 4.5 0 0 0 14 7.97v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z',
  volLow:'M18.5 12A4.5 4.5 0 0 0 16 7.97v8.05c1.48-.73 2.5-2.25 2.5-4.02zM5 9v6h4l5 5V4L9 9H5z',
  volMute:'M16.5 12A4.5 4.5 0 0 0 14 7.97v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51A8.796 8.796 0 0 0 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06a8.99 8.99 0 0 0 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z'
};
function mkIco(key,sz){
  var ns='http://www.w3.org/2000/svg';
  var s=document.createElementNS(ns,'svg');
  s.setAttribute('width',sz||15);s.setAttribute('height',sz||15);
  s.setAttribute('viewBox','0 0 24 24');s.setAttribute('fill','currentColor');
  var p=document.createElementNS(ns,'path');p.setAttribute('d',ICO[key]||ICO.music);
  s.appendChild(p);return s;
}
function setBtnWithIcon(el,icoKey,label,sz){
  if(!el)return;
  while(el.firstChild)el.removeChild(el.firstChild);
  el.appendChild(mkIco(icoKey,sz||15));
  if(label)el.appendChild(document.createTextNode(label));
}

function setVideoMode(on,fromUser){
  if(fromUser)userModeChoice=on?'video':'audio';
  videoMode=!!on;
  var card=qs('#card'),btn=qs('#mode-btn');
  if(card)card.className='card'+(videoMode?' video-mode':'');
  if(btn){
    var lbl=videoMode?'Audio Only':'Watch Video';
    setBtnWithIcon(btn,videoMode?'music':'video',lbl,14);
    btn.className='btn btn-ghost'+(videoMode?' active':'');
  }
  renderModePill();
  renderTuneControls();
  if(fromUser&&joined&&isUsingLiveAudio()){
    applyVolume();
    if(videoMode){
      if(lastAppliedState)applyState(lastAppliedState,true);
    } else if(player&&playerReady){
      try{player.pauseVideo();}catch(_){}
    }
  }
}

function toggleVideoMode(){
  setVideoMode(!videoMode,true);
}

function applyVolume(){
  var sl=qs('#vol-slider'),vb=qs('#vol-btn');
  if(sl)sl.value=isMuted?0:savedVol;
  if(vb){
    var vk=(isMuted||savedVol===0)?'volMute':(savedVol<50?'volLow':'volHigh');
    setBtnWithIcon(vb,vk,'',16);
  }
  if(rtcAudio){
    rtcAudio.muted=(isMuted||savedVol===0);
    rtcAudio.volume=Math.max(0,Math.min(1,savedVol/100));
  }
  if(player&&playerReady){
    try{
      if(isMuted||savedVol===0||isUsingLiveAudio()){player.mute();}
      else{player.unMute();player.setVolume(savedVol);}
    }catch(_){}
  }
}

function onVolumeChange(val){
  savedVol=Math.max(0,Math.min(100,parseInt(val,10)||0));
  isMuted=(savedVol===0);
  try{localStorage.setItem('ytm_vol',String(savedVol));}catch(_){}
  applyVolume();
}

function toggleMute(){
  isMuted=!isMuted;
  if(!isMuted&&savedVol===0)savedVol=80;
  applyVolume();
}
setVideoMode(false,false);
applyVolume();
setBtnWithIcon(qs('#resync-btn'),'sync','Resync',13);

function resyncNow(){
  var btn=qs('#resync-btn');
  if(!joined)return;
  if(listenMode==='webrtc'&&!rtcFallback){
    var nowMs=performance.now();
    if(resyncBtnTimer){clearTimeout(resyncBtnTimer);resyncBtnTimer=null;}
    var unhealthy=(
      !rtcActive||
      (rtcAudio&&rtcAudio.paused&&!localPaused&&!hostAdPlaying)||
      (!localPaused&&!hostAdPlaying&&rtcStats.kbps!==null&&rtcStats.kbps<8)||
      (rtcStats.bufMs!==null&&rtcStats.bufMs>=450)
    );
    var confirmReconnect=lastRtcResyncAt>0&&(nowMs-lastRtcResyncAt)<4200;
    if(unhealthy||confirmReconnect){
      // One click immediately reconnects whenever stream is silent/bloated, or when clicking 'Reconnect?'
      lastRtcResyncAt=0;
      startRtcJoin();
      if(btn){
        btn.classList.add('ok');
        setBtnWithIcon(btn,'sync','Reconnecting',13);
        resyncBtnTimer=setTimeout(function(){resyncBtnTimer=null;btn.classList.remove('ok');setBtnWithIcon(btn,'sync','Resync',13);},1600);
      }
    } else {
      // Healthy stream: flush jitter buffer and explicitly label button 'Reconnect?' for 4s if user wants a full reset
      lastRtcResyncAt=nowMs;
      if(rtcAudio&&rtcAudio.paused){kickRtcAudioPlayback(false);}
      var hintOk=flushRtcBuffer(1600);
      if(!hintOk){
        lastRtcResyncAt=0;
        startRtcJoin();
        if(btn){
          btn.classList.add('ok');
          setBtnWithIcon(btn,'sync','Reconnecting',13);
          resyncBtnTimer=setTimeout(function(){resyncBtnTimer=null;btn.classList.remove('ok');setBtnWithIcon(btn,'sync','Resync',13);},1600);
        }
      } else if(btn){
        btn.classList.add('ok');
        setBtnWithIcon(btn,'sync','Reconnect?',13);
        resyncBtnTimer=setTimeout(function(){resyncBtnTimer=null;btn.classList.remove('ok');setBtnWithIcon(btn,'sync','Resync',13);},4000);
      }
    }
    if(videoMode&&playerReady&&!embedFailed&&currentVid&&!localPaused){
      lastSeekAt=performance.now();
      var vt=getVideoTargetTime();
      try{player.mute();player.seekTo(vt,true);player.playVideo();}catch(_){}
    }
    return;
  }
  if(!playerReady||embedFailed||!currentVid)return;
  lastSeekAt=performance.now();
  setRateSafe(resolveTargetRate(hostRate));
  if(localPaused){
    try{player.pauseVideo();}catch(_){}
  } else if(checkAutoLive()||localLive){
    var edge=getLiveEdge();
    var behind=getHostBehindLive();
    if(edge!==null){
      var dest=behind<LIVE_EDGE_TOL_SEC?edge:Math.max(0,edge-behind+SEEK_LEAD_SEC*hostRate);
      try{player.seekTo(dest,true);player.playVideo();}catch(_){}
    } else {
      try{player.playVideo();}catch(_){}
    }
  } else {
    var target=Math.min(getVideoTargetTime()+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:getVideoTargetTime()+SEEK_LEAD_SEC*hostRate);
    try{player.seekTo(target,true);player.playVideo();}catch(_){}
  }
  if(btn){
    btn.classList.add('ok');
    setBtnWithIcon(btn,'sync','Synced',13);
    setTimeout(function(){
      btn.classList.remove('ok');
      setBtnWithIcon(btn,'sync','Resync',13);
    },1200);
  }
}

function fmt(s){
  s=Math.max(0,Math.floor(s||0));
  if(s>=3600){
    var h=Math.floor(s/3600),m=Math.floor((s%3600)/60),sec=s%60;
    return h+':'+String(m).padStart(2,'0')+':'+String(sec).padStart(2,'0');
  }
  return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');
}
function qs(s){return document.querySelector(s);}

function getHostTime(){
  if(localLive||localPaused)return localCur;
  var elapsedSec=(performance.now()-localTs)/1000;
  var leadSec=getNetLeadSec()+(isUsingLiveAudio()?0:(userOffsetMs/1000));
  var t=localCur+(elapsedSec+leadSec)*hostRate;
  if(t<0)t=0;
  return localDur>0?Math.min(t,localDur):t;
}

function getVideoTargetTime(){
  var base=getHostTime();
  if(isUsingLiveAudio()&&videoMode&&!localLive&&!localPaused){
    var depthLag=(rtcTreeDepth>0?rtcTreeDepth:1)*RTC_HOP_LIPSYNC_SEC;
    return Math.max(0,base-depthLag*hostRate);
  }
  return base;
}

function getLiveEdge(){
  if(liveEdgeBase===null)return null;
  return liveEdgeBase+(performance.now()-liveEdgeTs)/1000;
}

function getHostBehindLive(){
  var dt=(performance.now()-localTs)/1000;
  if(localPaused)return Math.max(0,hostBehindLive+dt);
  // At 1x speed behindLive stays constant; at >1x you catch up toward live; at <1x you fall further behind
  return Math.max(0,hostBehindLive+dt*(1-hostRate));
}

function clampRate(v){
  return Math.max(0.25,Math.min(2.0,v));
}

function roundStep(v,step){
  return Number((Math.round(v/step)*step).toFixed(2));
}

// YouTube embeds accept 0.05x increments (0.25..2.0) even when getAvailablePlaybackRates only lists 0.25 presets.
function resolveTargetRate(desired){
  var c=clampRate(Number(desired)||1);
  return clampRate(roundStep(c,rateStep));
}

function computePllRate(desired,drift){
  var step=rateStep;
  var c=clampRate(Number(desired)||1);
  var low=clampRate(Number((Math.floor((c+1e-9)/step)*step).toFixed(2)));
  var high=clampRate(Number((Math.ceil((c-1e-9)/step)*step).toFixed(2)));
  var nearest=Math.abs(c-low)<=Math.abs(c-high)?low:high;
  var deadzone=step>=0.2?0.85:0.35;
  if(drift>deadzone){
    return low<nearest?low:clampRate(Number((nearest-step).toFixed(2)));
  }
  if(drift<-deadzone){
    return high>nearest?high:clampRate(Number((nearest+step).toFixed(2)));
  }
  return nearest;
}

function setRateSafe(r){
  if(!player||!playerReady||!player.setPlaybackRate)return;
  var clean=clampRate(Number(r)||1);
  if(Math.abs(activeRate-clean)>0.001||Math.abs(requestedRate-clean)>0.001){
    requestedRate=clean;
    try{player.setPlaybackRate(clean);activeRate=clean;}catch(_){}
    // Dynamically detect if an unusual embed rejects 0.05 steps and clamps to 0.25
    if(rateStep<0.2&&Math.abs((clean*4)-Math.round(clean*4))>0.01){
      if(rateCheckTimer)clearTimeout(rateCheckTimer);
      rateCheckTimer=setTimeout(function(){
        rateCheckTimer=null;
        if(!player||!player.getPlaybackRate)return;
        var actual=player.getPlaybackRate();
        if(Math.abs(actual-clean)>0.03&&Math.abs((actual*4)-Math.round(actual*4))<0.01){
          rateStep=0.25;
          activeRate=actual;
        }
      },600);
    }
  }
}

function syncStatusText(){
  if(isUsingLiveAudio()&&hostAdPlaying)return 'Host ad playing - audio muted';
  if(localPaused)return 'Host paused';
  var rn=hostRate!==1?' ('+hostRate+'x)':'';
  if(isUsingLiveAudio()){
    return rtcActive?('Live Audio Stream'+rn):'Connecting Live Audio stream\u2026';
  }
  if(localLive){
    var b=getHostBehindLive();
    if(b>=LIVE_EDGE_TOL_SEC)return 'Live DVR (-'+fmt(b)+' behind)'+rn;
    return 'LIVE'+rn;
  }
  if(rtcFallback&&rtcFallbackReason)return rtcFallbackReason;
  return 'Listening along in sync'+rn;
}

function checkAutoLive(){
  if(localLive||!player||!playerReady||embedFailed||localPaused)return false;
  var st=player.getPlayerState?player.getPlayerState():-1;
  if(st!==YT.PlayerState.PLAYING)return false;
  var pt=player.getCurrentTime?player.getCurrentTime():0;
  var pd=player.getDuration?player.getDuration():0;
  // Failsafe: YouTube 24/7 DVR livestreams report duration=0 or huge uptime (> localDur + 1h)
  if((pd===0&&pt>0)||(localDur>0&&pt>localDur+3600)){
    localLive=true;
    pendingBufferSync=false;
    if(!liveCalibrated&&pt>0){liveEdgeBase=pt;liveEdgeTs=performance.now();liveCalibrated=true;}
    renderLiveProgress();
    var ss=qs('#sync');ss.textContent=syncStatusText();ss.className='sync-status playing';
    return true;
  }
  return false;
}

function renderLiveProgress(){
  var pf=qs('#pfill'),tc=qs('#tcur'),td=qs('#tdur');
  if(localLive){
    var b=getHostBehindLive();
    if(b>=LIVE_EDGE_TOL_SEC){
      pf.className='prog-fill';
      var pct=hostDvrWindow>0?Math.max(2,Math.min(98,(1-b/hostDvrWindow)*100)):50;
      pf.style.width=pct+'%';
      tc.textContent='\u23ea -'+fmt(b);
      tc.className='drift-warn';
      td.textContent='\u25cf LIVE';
      td.className='live-pill';
    } else {
      pf.className='prog-fill live';
      pf.style.width='100%';
      tc.textContent='\u25cf LIVE';
      tc.className='live-pill';
      td.textContent='LIVE STREAM';
      td.className='';
    }
  } else {
    pf.className='prog-fill';
    tc.className='';
    td.className='';
    td.textContent=fmt(localDur);
  }
}

function updateDebugReadout(){
  var dbg=qs('#dbg');
  var base='events: '+evtCount+' \u00b7 ';
  if(isUsingLiveAudio()){
    if(!joined){dbg.textContent=base+'Live Audio ready';dbg.className='dbg';return;}
    if(rtcActive){
      var parts=['Live Opus'];
      if(rtcStats.kbps!==null)parts.push(rtcStats.kbps+' kbps');
      var pingShow=rtcStats.rttMs!==null?rtcStats.rttMs:wsRttMs;
      if(pingShow!==null)parts.push(pingShow+'ms ping');
      if(rtcStats.bufMs!==null)parts.push(rtcStats.bufMs+'ms buf');
      if(rtcTreeDepth>1)parts.push('hop '+rtcTreeDepth);
      if(videoMode&&!embedFailed)parts.push('lip-sync');
      if(hostRate!==1)parts.push(hostRate+'x');
      dbg.textContent=parts.join(' \u00b7 ');
      var bms=rtcStats.bufMs;
      dbg.className='dbg '+(bms===null||bms<=180?'drift-ok':(bms<=380?'drift-warn':'drift-bad'));
    } else {
      dbg.textContent=base+'connecting P2P audio\u2026';
      dbg.className='dbg drift-warn';
    }
    return;
  }
  if(!joined||!playerReady||embedFailed||!currentVid||localPaused){
    dbg.textContent=base+'drift: '+(localPaused&&currentVid?'paused':'-');
    dbg.className='dbg';
    return;
  }
  checkAutoLive();
  var st=player.getPlayerState?player.getPlayerState():-1;
  if(st===YT.PlayerState.BUFFERING){
    dbg.textContent=base+(localLive?'LIVE buffering\u2026':'drift: buffering\u2026');
    dbg.className='dbg drift-warn';
    return;
  }
  var actualR=(player&&player.getPlaybackRate)?player.getPlaybackRate():activeRate;
  var rateNote=(actualR!==1||hostRate!==1)?(' ('+actualR+'x'+(Math.abs(actualR-hostRate)>0.005?' PLL':'')+')'):'';
  var pingNote=wsRttMs!==null?(' \u00b7 '+wsRttMs+'ms ping'):'';
  var offNote=userOffsetMs!==0?(' \u00b7 '+(userOffsetMs>0?'+':'')+userOffsetMs+'ms'):'';
  if(localLive){
    var b=getHostBehindLive();
    if(!liveCalibrated||b<LIVE_EDGE_TOL_SEC){
      dbg.textContent=base+'LIVE'+rateNote+pingNote;
      dbg.className='dbg live-pill';
      return;
    }
    var targetPos=Math.max(0,getLiveEdge()-b);
    var dvrDrift=(player.getCurrentTime?player.getCurrentTime():targetPos)-targetPos;
    var absDvr=Math.abs(dvrDrift);
    dbg.textContent=base+'drift: '+(dvrDrift>=0?'+':'-')+absDvr.toFixed(2)+'s (DVR)'+rateNote+pingNote;
    dbg.className='dbg '+(absDvr<=1.5?'drift-ok':(absDvr<=4.0?'drift-warn':'drift-bad'));
    return;
  }
  if(!player.getCurrentTime){dbg.textContent=base+'drift: -';return;}
  var drift=player.getCurrentTime()-getHostTime(); // negative = behind host, positive = ahead
  var absD=Math.abs(drift);
  var sign=drift>=0?'+':'-';
  dbg.textContent=base+'drift: '+sign+absD.toFixed(2)+'s'+rateNote+offNote+pingNote;
  dbg.className='dbg '+(absD<=0.6?'drift-ok':(absD<=1.8?'drift-warn':'drift-bad'));
}

function syncDriftNow(){
  if(isUsingLiveAudio()&&!videoMode){
    if(player&&playerReady){
      var pst=player.getPlayerState?player.getPlayerState():-1;
      if(pst===YT.PlayerState.PLAYING){try{player.pauseVideo();}catch(_){}}
    }
    return;
  }
  if(!joined||!playerReady||embedFailed||!currentVid)return;
  if(isUsingLiveAudio()&&videoMode){
    try{player.mute();}catch(_){}
  }
  var st=player.getPlayerState?player.getPlayerState():-1;
  // Host-controlled: keep viewer playback state locked to host
  if(localPaused){
    if(st===YT.PlayerState.PLAYING){try{player.pauseVideo();}catch(_){}}
    return;
  }
  if(st===YT.PlayerState.PAUSED||st===YT.PlayerState.CUED){
    try{player.playVideo();}catch(_){}
    return;
  }
  if(st!==YT.PlayerState.PLAYING)return;
  var baseRate=resolveTargetRate(hostRate);
  var now=performance.now();

  if(checkAutoLive()||localLive){
    setRateSafe(baseRate);
    if(!liveCalibrated)return;
    var edge=getLiveEdge();
    var behind=getHostBehindLive();
    var targetPos=Math.max(0,edge-behind);
    var playT=player.getCurrentTime?player.getCurrentTime():targetPos;
    var liveDrift=playT-targetPos;
    var absLD=Math.abs(liveDrift);
    // Keep live-edge tolerance at 15s; tighten to 3s when rewound in DVR
    var thresh=behind>=LIVE_EDGE_TOL_SEC?3.0:LIVE_EDGE_TOL_SEC;
    var cd=absLD>BIG_JUMP_SEC?BIG_JUMP_COOLDOWN_MS:SEEK_COOLDOWN_MS;
    if(absLD>thresh&&(now-lastSeekAt)>cd){
      lastSeekAt=now;
      var seekDest=behind<LIVE_EDGE_TOL_SEC?edge:Math.max(0,targetPos+SEEK_LEAD_SEC*hostRate);
      try{player.seekTo(seekDest,true);}catch(_){}
    }
    return;
  }

  var hostT=getVideoTargetTime();
  var playT=player.getCurrentTime?player.getCurrentTime():0;
  var drift=playT-hostT; // negative = behind host, positive = ahead
  var absD=Math.abs(drift);

  // Hard seek on big desyncs (scrub, buffer stall, or host speed > 2.0x)
  var hardThresh=rateStep>=0.2?HARD_SEEK_SEC:1.6;
  var cooldown=absD>BIG_JUMP_SEC?BIG_JUMP_COOLDOWN_MS:SEEK_COOLDOWN_MS;
  if(absD>hardThresh&&(now-lastSeekAt)>cooldown){
    setRateSafe(baseRate);
    lastSeekAt=now;
    var target=Math.min(hostT+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:hostT+SEEK_LEAD_SEC*hostRate);
    try{player.seekTo(target,true);}catch(_){}
    return;
  }

  // Smooth Phase-Locked Loop (PLL): nudge by +-0.05x to absorb drift or bracket non-0.05 speeds (e.g. 1.69x)
  var pllRate=computePllRate(hostRate,drift);
  setRateSafe(pllRate);
}

var ytTag=document.createElement('script');ytTag.src='https://www.youtube.com/iframe_api';document.head.appendChild(ytTag);
window.onYouTubeIframeAPIReady=function(){
  player=new YT.Player('yt-player',{width:'100%',height:'100%',
    playerVars:{autoplay:0,controls:1,fs:1,rel:0,playsinline:1,origin:location.origin},
    events:{
      onReady:function(){
        playerReady=true;
        applyVolume();
        if(pendingState&&joined){applyState(pendingState);pendingState=null;}
      },
      onStateChange:function(e){
        if(e.data===YT.PlayerState.PLAYING&&!localPaused){
          setRateSafe(resolveTargetRate(hostRate));
          if(checkAutoLive()||localLive){
            pendingBufferSync=false;
            // Calibrate listener's live edge the exact moment YouTube starts playing at live edge
            if(!liveCalibrated&&player.getCurrentTime){
              var pt=player.getCurrentTime();
              if(pt>0){
                liveEdgeBase=pt;
                liveEdgeTs=performance.now();
                liveCalibrated=true;
                var b=getHostBehindLive();
                if(b>=LIVE_EDGE_TOL_SEC){
                  lastSeekAt=performance.now();
                  try{player.seekTo(Math.max(0,pt-b+0.5),true);}catch(_){}
                }
              }
            }
            return;
          }
          // Compensate for initial YouTube iframe buffering the exact instant playback begins
          if(pendingBufferSync){
            pendingBufferSync=false;
            var hostT=getVideoTargetTime();
            var playT=player.getCurrentTime?player.getCurrentTime():0;
            // In muted Live Audio video mode, let <1.4s offsets glide smoothly via +-0.05x PLL instead of double-buffering
            var minJump=(isUsingLiveAudio()&&videoMode)?1.4:BUFFER_SYNC_MIN_SEC;
            if(Math.abs(hostT-playT)>minJump){
              lastSeekAt=performance.now();
              var target=Math.min(hostT+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:hostT+SEEK_LEAD_SEC*hostRate);
              try{player.seekTo(target,true);}catch(_){}
            }
          }
        }
      },
      onPlaybackRateChange:function(e){
        if(e&&typeof e.data==='number'&&e.data>0){activeRate=e.data;}
      },
      onError:function(e){
        embedFailed=true;
        pendingBufferSync=false;
        if(isUsingLiveAudio()){
          if(videoMode){
            qs('#sync').textContent='Video embed unavailable - Live Audio still playing';
            qs('#sync').className='sync-status playing';
          }
          return;
        }
        var code=e&&e.data;
        var msg=(code===101||code===150)
          ?'Audio unavailable - uploader disabled embedding. Progress still syncs.'
          :'Audio unavailable (YouTube error '+(code||'?')+') - progress still syncs.';
        qs('#sync').textContent=msg;
        qs('#sync').className='sync-status paused';
      }
    }
  });
};

function spawnReaction(emoji){
  var stage=qs('#react-stage');
  if(!stage||!emoji)return;
  while(stage.childNodes.length>=24){stage.removeChild(stage.firstChild);}
  var sp=document.createElement('span');
  sp.className='react-float';
  sp.textContent=emoji;
  sp.style.left=(14+Math.random()*72).toFixed(1)+'%';
  sp.addEventListener('animationend',function(){if(sp.parentNode)sp.parentNode.removeChild(sp);});
  stage.appendChild(sp);
}

function sendReaction(emoji){
  if(!joined||!authed||!ws||ws.readyState!==1)return;
  var now=performance.now();
  if(now-lastReactSent<800)return;
  lastReactSent=now;
  try{ws.send(JSON.stringify({type:'REACT',emoji:emoji}));}catch(_){}
}

function renderUpNext(items){
  var box=qs('#queue-box'),list=qs('#queue-list'),lbl=qs('#queue-label');
  if(!box||!list)return;
  if(!Array.isArray(items)||items.length===0){
    if(lastQueueSig!==''){
      lastQueueSig='';
      box.classList.remove('show','open');
      while(list.firstChild)list.removeChild(list.firstChild);
    }
    return;
  }
  var sig=items.map(function(it){return (it.title||'')+'|'+(it.artist||'')+'|'+(it.duration||'');}).join('\n');
  if(sig===lastQueueSig)return;
  lastQueueSig=sig;
  if(lbl)lbl.textContent='Up Next ('+items.length+')';
  while(list.firstChild)list.removeChild(list.firstChild);
  for(var i=0;i<items.length;i++){
    var it=items[i];
    var row=document.createElement('div');row.className='queue-item';
    var idx=document.createElement('span');idx.className='queue-idx';idx.textContent=String(i+1);
    var meta=document.createElement('div');meta.className='queue-meta';
    var t=document.createElement('div');t.className='queue-title';t.textContent=it.title||'';
    meta.appendChild(t);
    if(it.artist){
      var ar=document.createElement('div');ar.className='queue-artist';ar.textContent=it.artist;
      meta.appendChild(ar);
    }
    row.appendChild(idx);row.appendChild(meta);
    if(it.duration){
      var du=document.createElement('span');du.className='queue-dur';du.textContent=it.duration;
      row.appendChild(du);
    }
    list.appendChild(row);
  }
  box.classList.add('show');
}

function showPasswordLock(errMsg){
  authRequired=true;authed=false;wantsJoin=false;
  var box=qs('#pw-box'),err=qs('#pw-err'),inp=qs('#pw-input'),btn=qs('#join-btn');
  if(box)box.classList.add('show');
  if(err)err.textContent=errMsg||'';
  if(btn){btn.disabled=false;btn.textContent='Join Stream';}
  setBtnWithIcon(qs('#join-icon'),'lock','',24);
  qs('#join-song').textContent='Password Required';
  qs('#join-artist').textContent='Enter the room password to join';
  qs('#join-hint').textContent='Ask the host for the room password';
  qs('#join-overlay').classList.remove('hidden');
  if(inp){inp.value='';try{inp.focus();}catch(_){}}
}

function clearPlaybackForLock(reason){
  teardownRtc(false);
  rtcFallback=false;rtcFallbackReason='';
  joined=false;pendingState=null;lastAppliedState=null;currentVid=null;localPaused=true;localLive=false;
  hostRate=1;hostBehindLive=0;hostDvrWindow=0;liveCalibrated=false;liveEdgeBase=null;
  pendingBufferSync=false;sessionPw='';
  setRateSafe(1);
  if(player&&playerReady){try{player.stopVideo();}catch(_){}}
  qs('#song').textContent='Room locked';
  qs('#artist').textContent='-';
  qs('#pfill').style.width='0%';
  qs('#tcur').textContent='0:00';qs('#tdur').textContent='0:00';
  qs('#sync').textContent='Enter password to join';
  qs('#sync').className='sync-status paused';
  qs('#pulse').className='pulse-ring';
  var a=qs('#art');a.removeAttribute('src');a.style.display='none';qs('#art-ph').style.display='flex';
  updateBgArt(null);
  var ol=qs('#open-link');ol.href='https://music.youtube.com';ol.textContent='Open in YouTube Music \u2197';
  renderUpNext([]);
  updateMediaSession('','',null,true);
  showPasswordLock(reason||'Host changed the password. Please enter the new password to join stream.');
}

function joinStream(){
  if(authRequired&&!authed){
    var inp=qs('#pw-input'),err=qs('#pw-err'),btn=qs('#join-btn');
    var pw=inp?inp.value:'';
    if(!pw){
      if(err)err.textContent='Please enter the password.';
      if(inp)try{inp.focus();}catch(_){}
      return;
    }
    if(!ws||ws.readyState!==1){
      if(err)err.textContent='Not connected yet. Please wait\u2026';
      return;
    }
    wantsJoin=true;
    sessionPw=pw;
    if(err)err.textContent='';
    if(btn){btn.disabled=true;btn.textContent='Checking\u2026';}
    try{ws.send(JSON.stringify({type:'AUTH',password:pw}));}catch(_){}
    return;
  }
  joined=true;
  unlockRtcAudioSink();
  qs('#join-overlay').classList.add('hidden');
  if(userModeChoice===null)setVideoMode(listenMode!=='webrtc'&&localSource==='youtube',false);
  applyVolume();
  renderTuneControls();
  if(isUsingLiveAudio()){
    startRtcJoin();
    if(pendingState){lastAppliedState=pendingState;updateUI(pendingState);pendingState=null;}
  } else {
    qs('#sync').textContent=syncStatusText();
    qs('#sync').className='sync-status '+(localPaused?'paused':'playing');
    if(pendingState){applyState(pendingState);pendingState=null;}
  }
}

function updateUI(state,reuseClock){
  var title=state.title||'-',artist=state.artist||'';
  localLive=!!state.isLive;
  localSource=state.source||'ytmusic';
  hostRate=Number(state.playbackRate)||1;
  hostDvrWindow=localLive?(Number(state.dvrWindow)||0):0;
  localDur=localLive?0:(Number(state.duration)||0);
  localPaused=!!state.paused;
  if(!reuseClock){
    hostBehindLive=localLive?(Number(state.behindLive)||0):0;
    localCur=localLive?0:(Number(state.currentTime)||0);
    localTs=performance.now();
  }
  if(userModeChoice===null&&joined)setVideoMode(listenMode!=='webrtc'&&localSource==='youtube',false);
  qs('#join-song').textContent=title;
  qs('#join-artist').textContent=artist;
  qs('#song').textContent=title;
  qs('#artist').textContent=artist?'by '+artist:'-';
  renderLiveProgress();
  qs('#pulse').className='pulse-ring'+(localPaused||!joined?'':' playing');
  var ol=qs('#open-link');
  if(state.songUrl&&(state.songUrl.indexOf('https://music.youtube.com/')===0||state.songUrl.indexOf('https://www.youtube.com/')===0)){ol.href=state.songUrl;}
  else{ol.href='https://music.youtube.com';}
  ol.textContent=(localSource==='youtube'?'Open in YouTube \u2197':'Open in YouTube Music \u2197');
  var a=qs('#art');
  if(state.artworkUrl&&state.artworkUrl.indexOf('https://')===0){a.src=state.artworkUrl;a.style.display='block';qs('#art-ph').style.display='none';updateBgArt(state.artworkUrl);}
  else{a.removeAttribute('src');a.style.display='none';qs('#art-ph').style.display='flex';updateBgArt(null);}
  if(typeof state.hostName==='string'){hostName=state.hostName;renderHostName();}
  renderUpNext(state.upNext);
  if(typeof state.listeners==='number'){listenerCount=state.listeners;renderConnBadge();}
  updateMediaSession(title,artist,state.artworkUrl,localPaused);
}

function handleListenModeChange(newMode,skipReapply,newBitrate){
  var clean=(newMode==='webrtc')?'webrtc':'youtube';
  var changed=(clean!==listenMode);
  if(newBitrate!==undefined){
    var nextBr=sanitizeRtcBitrate(newBitrate);
    if(nextBr!==rtcBitrateKbps){
      rtcBitrateKbps=nextBr;
      for(var cid in rtcChildPcs){
        if(Object.prototype.hasOwnProperty.call(rtcChildPcs,cid))applySenderBitrate(rtcChildPcs[cid]);
      }
    }
  }
  listenMode=clean;
  if(changed){
    rtcFallback=false;
    rtcFallbackReason='';
  }
  if(listenMode==='webrtc'){
    if(changed){
      if(userModeChoice===null)setVideoMode(false,false);
      else setVideoMode(videoMode,false);
    }
    if(!skipReapply&&joined&&!rtcFallback&&!rtcActive&&!rtcParentPc&&!rtcConnectTimer){
      startRtcJoin();
    }
  } else if(changed){
    teardownRtc(false);
    applyVolume();
    setVideoMode(userModeChoice===null?(localSource==='youtube'):videoMode,false);
    if(!skipReapply&&joined&&lastAppliedState){
      applyState(lastAppliedState,true);
    }
  }
  renderModePill();
  renderTuneControls();
}

function applyState(state,reuseClock){
  lastAppliedState=state;
  if(typeof state.rtcBitrate==='number'){
    var nextBr=sanitizeRtcBitrate(state.rtcBitrate);
    if(nextBr!==rtcBitrateKbps)rtcBitrateKbps=nextBr;
  }
  if(typeof state.adPlaying==='boolean'){hostAdPlaying=state.adPlaying;}
  if(typeof state.listenMode==='string'&&state.listenMode!==listenMode){
    handleListenModeChange(state.listenMode,true,state.rtcBitrate);
  }
  updateUI(state,reuseClock);
  if(isUsingLiveAudio()){
    if(state.videoId&&state.videoId!==lastRtcTrackVid){
      var prevTrackVid=lastRtcTrackVid;
      lastRtcTrackVid=state.videoId;
      rtcAutoReconnCount=0;
      // Gently shrink jitter buffer shortly after track transitions so NetEQ never creeps up across songs
      if(prevTrackVid&&rtcActive){
        if(rtcTrackFlushTimer)clearTimeout(rtcTrackFlushTimer);
        rtcTrackFlushTimer=setTimeout(function(){
          rtcTrackFlushTimer=null;
          flushRtcBuffer(1600);
        },1500);
      }
    }
    if(joined&&!rtcActive&&!rtcParentPc&&!rtcConnectTimer){
      startRtcJoin();
    }
    if(!videoMode){
      if(player&&playerReady){try{player.pauseVideo();}catch(_){}}
      var ss=qs('#sync');
      if(ss){ss.textContent=syncStatusText();ss.className='sync-status '+(localPaused||hostAdPlaying?'paused':'playing');}
      return;
    }
    // Live Audio + Watch Video: keep YT embed strictly muted and sync visually with depth lip-sync
    if(player&&playerReady){try{player.mute();}catch(_){}}
  }
  if(!joined||!playerReady){pendingState=state;return;}
  var vid=state.videoId,paused=!!state.paused;
  if(!vid||!/^[A-Za-z0-9_-]{11}$/.test(vid))return;
  var targetRate=resolveTargetRate(hostRate);
  if(vid!==currentVid){
    embedFailed=false;
    currentVid=vid;
    activeRate=1;
    liveCalibrated=false;
    liveEdgeBase=null;
    if(localLive){
      pendingBufferSync=false;
      if(paused)player.cueVideoById(vid);
      else player.loadVideoById(vid); // lands at live edge, calibrates, then seeks back if DVR rewound
    } else {
      var startAt=getVideoTargetTime();
      if(paused){
        pendingBufferSync=false;
        player.cueVideoById({videoId:vid,startSeconds:startAt});
      } else {
        // Pre-lead fresh load by ~0.9s to absorb iframe startup buffer and avoid a double-seek stutter
        var loadAt=Math.min(startAt+0.9*hostRate,localDur>0?localDur:startAt+0.9*hostRate);
        pendingBufferSync=true;
        lastSeekAt=performance.now();
        player.loadVideoById({videoId:vid,startSeconds:loadAt});
      }
    }
    setRateSafe(targetRate);
  } else if(!embedFailed){
    var st=player.getPlayerState?player.getPlayerState():-1;
    if(paused&&st===YT.PlayerState.PLAYING){
      player.pauseVideo();
    } else if(!paused&&st!==YT.PlayerState.PLAYING&&st!==YT.PlayerState.BUFFERING){
      if(!localLive){
        var resumeTarget=getVideoTargetTime();
        var curPlay=player.getCurrentTime?player.getCurrentTime():0;
        if(Math.abs(curPlay-resumeTarget)>1.2){
          var jumpAt=Math.min(resumeTarget+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:resumeTarget+SEEK_LEAD_SEC*hostRate);
          lastSeekAt=performance.now();
          try{player.seekTo(jumpAt,true);}catch(_){}
        }
      }
      pendingBufferSync=!localLive;
      player.playVideo();
      setRateSafe(targetRate);
    } else if(!paused){
      setRateSafe(targetRate);
      syncDriftNow();
    }
  }
  if(!embedFailed){
    var ss=qs('#sync');
    ss.textContent=syncStatusText();
    ss.className='sync-status '+(paused?'paused':'playing');
  }
}

var lastUiAt=0;
function renderProgressFrame(){
  if(localLive){
    renderLiveProgress();
  } else {
    var t=getHostTime();
    qs('#pfill').style.width=(localDur>0?Math.min(100,t/localDur*100):0)+'%';
    qs('#tcur').textContent=fmt(t);
  }
}
// Keep drift sync running on setInterval so background/minimized tabs stay in sync (rAF pauses when hidden)
setInterval(syncDriftNow,1200);
document.addEventListener('visibilitychange',function(){
  if(!document.hidden&&joined){
    sendWsPing();
    syncDriftNow();
    renderProgressFrame();
    updateDebugReadout();
  }
});
(function tick(now){
  if(!document.hidden){
    updateBeatGlowFrame();
    if(now-lastUiAt>=250){
      lastUiAt=now;
      renderProgressFrame();
      updateDebugReadout();
    }
  }
  requestAnimationFrame(tick);
})(0);

var connEl=qs('#conn'),ws=null;
function connect(){
  var proto=location.protocol==='https:'?'wss:':'ws:';
  ws=new WebSocket(proto+'//'+location.host+'/ws');
  ws.onopen=function(){
    wsConnected=true;
    renderConnBadge();
    sendWsPing();
    setTimeout(sendWsPing,1200);
    setTimeout(sendWsPing,2800);
    if(wsPingTimer)clearInterval(wsPingTimer);
    wsPingTimer=setInterval(sendWsPing,15000);
  };
  ws.onmessage=function(e){
    var state;try{state=JSON.parse(e.data);}catch(_){return;}
    if(state.type==='PONG'){
      recordWsPong(state.t);
      return;
    }
    if(state.type==='LISTENERS'&&typeof state.count==='number'){
      listenerCount=state.count;
      renderConnBadge();
      return;
    }
    if(state.type==='HOST_INFO'&&typeof state.hostName==='string'){
      hostName=state.hostName;
      renderHostName();
      return;
    }
    if(state.type==='LISTEN_MODE'&&typeof state.mode==='string'){
      handleListenModeChange(state.mode,false,state.bitrate);
      return;
    }
    if(state.type==='RTC_ASSIGN'){
      if(state.role==='answerer'&&state.peerId){
        createRtcAnswerer(state.peerId,state.depth);
      } else if(state.role==='offerer'&&state.peerId){
        createRtcRelayOfferer(state.peerId);
      }
      return;
    }
    if(state.type==='RTC_DEPTH'&&typeof state.depth==='number'&&state.depth>=1){
      rtcTreeDepth=state.depth;
      return;
    }
    if(state.type==='RTC_SIGNAL'&&state.from&&state.signal){
      handleRtcSignal(state.from,state.signal);
      return;
    }
    if(state.type==='RTC_PEER_LEFT'&&state.peerId){
      if(rtcChildPcs[state.peerId]){try{rtcChildPcs[state.peerId].close();}catch(_){}delete rtcChildPcs[state.peerId];}
      return;
    }
    if(state.type==='RTC_PARENT_LEFT'){
      // Keep rtcChildPcs alive for seamless sender.replaceTrack() healing once new parent connects!
      if(rtcParentPc){try{rtcParentPc.close();}catch(_){}rtcParentPc=null;}
      rtcParentId=null;rtcActive=false;
      if(rtcAudio){try{rtcAudio.pause();rtcAudio.srcObject=null;}catch(_){}}
      if(joined&&isUsingLiveAudio()&&!rtcConnectTimer){
        rtcConnectTimer=setTimeout(function(){
          rtcConnectTimer=null;
          if(!rtcActive&&listenMode==='webrtc'&&!rtcFallback){
            fallbackToYouTube('Live Audio parent disconnected - switched to YouTube Sync');
          }
        },8000);
      }
      renderModePill();
      return;
    }
    if(state.type==='RTC_FALLBACK'){
      fallbackToYouTube(state.reason||'Host live audio unavailable - switched to YouTube Sync');
      return;
    }
    if(state.type==='AD_STATE'){
      var wasAd=hostAdPlaying;
      hostAdPlaying=!!state.adPlaying;
      if(joined){
        var ssAd=qs('#sync');
        if(ssAd){ssAd.textContent=syncStatusText();ssAd.className='sync-status '+(localPaused||hostAdPlaying?'paused':'playing');}
        if(wasAd&&!hostAdPlaying&&rtcActive){
          setTimeout(function(){flushRtcBuffer(1600);},900);
        }
      }
      return;
    }
    if(state.type==='AUTH_REQUIRED'){
      if(joined&&sessionPw&&ws&&ws.readyState===1){
        try{ws.send(JSON.stringify({type:'AUTH',password:sessionPw}));}catch(_){}
        return;
      }
      showPasswordLock('');
      return;
    }
    if(state.type==='AUTH_FAIL'){
      sessionPw='';
      wantsJoin=false;
      if(joined){
        clearPlaybackForLock(state.reason||'Incorrect password.');
      } else {
        var btn=qs('#join-btn'),err=qs('#pw-err'),inp=qs('#pw-input');
        if(btn){btn.disabled=false;btn.textContent='Join Stream';}
        if(err)err.textContent=state.reason||'Incorrect password.';
        if(inp){try{inp.focus();inp.select();}catch(_){}}
      }
      return;
    }
    if(state.type==='AUTH_REVOKED'){
      clearPlaybackForLock(state.reason);
      return;
    }
    if(state.type==='AUTH_OK'){
      authRequired=false;authed=true;
      var box=qs('#pw-box'),err=qs('#pw-err'),btn=qs('#join-btn');
      if(box)box.classList.remove('show');
      if(err)err.textContent='';
      if(btn){btn.disabled=false;btn.textContent='Join Stream';}
      setBtnWithIcon(qs('#join-icon'),'music','',26);
      qs('#join-hint').textContent='Audio & video start when you tap Join';
      if(wantsJoin){wantsJoin=false;joinStream();}
      return;
    }
    if(state.type==='REACT'&&typeof state.emoji==='string'){
      if(joined&&authed)spawnReaction(state.emoji);
      return;
    }
    evtCount++;updateDebugReadout();
    if(state.type==='CLEAR'){
      teardownRtc(false);
      hostAdPlaying=false;
      localPaused=true;
      localLive=false;
      hostRate=1;
      hostBehindLive=0;
      hostDvrWindow=0;
      liveCalibrated=false;
      liveEdgeBase=null;
      currentVid=null;
      pendingBufferSync=false;
      setRateSafe(1);
      renderLiveProgress();
      renderUpNext([]);
      updateBgArt(null);
      updateMediaSession('','',null,true);
      qs('#song').textContent='Host stopped playing';qs('#artist').textContent='-';
      qs('#join-song').textContent='Waiting for stream\u2026';qs('#join-artist').textContent='';
      qs('#sync').textContent=joined?'Host stopped':'Tap Join Stream to listen';
      qs('#sync').className='sync-status paused';qs('#pulse').className='pulse-ring';
      if(player&&playerReady&&joined)try{player.stopVideo();}catch(_){}
      return;
    }
    if(state.type==='STATE')applyState(state);
  };
  ws.onerror=function(){};
  ws.onclose=function(){
    wsConnected=false;
    if(wsPingTimer){clearInterval(wsPingTimer);wsPingTimer=null;}
    teardownRtc(false);
    connEl.textContent='Reconnecting\u2026';
    connEl.className='conn error';
    setTimeout(connect,2000);
  };
}
var joinBtn=qs('#join-btn'),modeBtn=qs('#mode-btn'),resyncBtn=qs('#resync-btn'),volBtn=qs('#vol-btn'),volSlider=qs('#vol-slider'),pwInput=qs('#pw-input');
if(joinBtn)joinBtn.addEventListener('click',joinStream);
if(pwInput)pwInput.addEventListener('keydown',function(ev){if(ev.key==='Enter'){ev.preventDefault();joinStream();}});
if(modeBtn)modeBtn.addEventListener('click',toggleVideoMode);
if(resyncBtn)resyncBtn.addEventListener('click',resyncNow);
if(volBtn)volBtn.addEventListener('click',toggleMute);
if(volSlider)volSlider.addEventListener('input',function(){onVolumeChange(this.value);});
var reactBtns=document.querySelectorAll('.react-btn');
for(var ri=0;ri<reactBtns.length;ri++){
  (function(b){b.addEventListener('click',function(){sendReaction(b.getAttribute('data-emoji')||'');});})(reactBtns[ri]);
}
function toggleTuneBox(){
  var tb=qs('#tune-box'),ta=qs('#tune-arrow'),tt=qs('#tune-toggle');
  if(!tb)return;
  var isOpen=tb.classList.toggle('open');
  if(ta)ta.textContent=isOpen?'\u25b4':'\u25be';
  if(tt)tt.setAttribute('aria-expanded',isOpen?'true':'false');
  if(isOpen)renderTuneControls();
}
var tuneToggle=qs('#tune-toggle'),offsetSlider=qs('#offset-slider'),offsetReset=qs('#offset-reset'),beatToggle=qs('#beat-toggle');
if(tuneToggle)tuneToggle.addEventListener('click',toggleTuneBox);
if(offsetSlider)offsetSlider.addEventListener('input',function(){
  var n=parseInt(this.value,10)||0;
  if(isUsingLiveAudio()){
    rtcExtraBufMs=Math.max(0,Math.min(500,Math.round(n/10)*10));
    try{localStorage.setItem('ytmrpc_rtc_buf_ms',String(rtcExtraBufMs));}catch(_){}
    applyRtcBufferTarget(RTC_BASE_BUF_MS+rtcExtraBufMs);
  } else {
    userOffsetMs=Math.max(-500,Math.min(500,Math.round(n/10)*10));
    try{localStorage.setItem('ytmrpc_offset_ms',String(userOffsetMs));}catch(_){}
    syncDriftNow();
  }
  renderTuneControls();
  updateDebugReadout();
});
if(offsetReset)offsetReset.addEventListener('click',function(){
  if(isUsingLiveAudio()){
    rtcExtraBufMs=0;
    try{localStorage.setItem('ytmrpc_rtc_buf_ms','0');}catch(_){}
    applyRtcBufferTarget(RTC_BASE_BUF_MS);
  } else {
    userOffsetMs=0;
    try{localStorage.setItem('ytmrpc_offset_ms','0');}catch(_){}
    syncDriftNow();
  }
  renderTuneControls();
  updateDebugReadout();
});
if(beatToggle){
  beatToggle.addEventListener('change',function(){
    beatGlowEnabled=!!this.checked;
    try{localStorage.setItem('ytmrpc_beat_glow',beatGlowEnabled?'1':'0');}catch(_){}
    if(beatGlowEnabled&&rtcActive&&rtcRemoteStream){
      startBeatAnalyser(rtcRemoteStream);
    } else {
      stopBeatAnalyser();
    }
  });
  var btLabel=beatToggle.parentElement;
  if(btLabel)btLabel.addEventListener('pointerdown',function(ev){
    if(ev.button!==0)return;
    var sx=ev.clientX,sy=ev.clientY,sc=beatToggle.checked;
    var onUp=function(ue){
      window.removeEventListener('pointerup',onUp,true);
      window.removeEventListener('pointercancel',onCan,true);
      if(btLabel.contains(ue.target))return;
      var dx=ue.clientX-sx,dy=ue.clientY-sy;
      if(Math.abs(dy)<=24&&Math.abs(dx)<=44){
        var nxt=dx>=10?true:(dx<=-10?false:!sc);
        if(nxt!==beatToggle.checked){beatToggle.checked=nxt;beatToggle.dispatchEvent(new Event('change'));}
      }
    };
    var onCan=function(){window.removeEventListener('pointerup',onUp,true);window.removeEventListener('pointercancel',onCan,true);};
    window.addEventListener('pointerup',onUp,true);
    window.addEventListener('pointercancel',onCan,true);
  });
}
document.addEventListener('keydown',function(ev){
  if(ev.ctrlKey||ev.metaKey||ev.altKey)return;
  var tag=(ev.target&&ev.target.tagName)||'';
  if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT')return;
  var k=(ev.key||'').toLowerCase();
  if(k==='t'){ev.preventDefault();toggleTuneBox();return;}
  if(!joined)return;
  if(k==='m'){ev.preventDefault();toggleMute();}
  else if(k==='v'){ev.preventDefault();toggleVideoMode();}
  else if(k==='r'){ev.preventDefault();resyncNow();}
  else if(k>='1'&&k<='6'){
    var idx=parseInt(k,10)-1;
    if(reactBtns[idx]){ev.preventDefault();sendReaction(reactBtns[idx].getAttribute('data-emoji')||'');}
  }
});
var qToggle=qs('#queue-toggle');
if(qToggle)qToggle.addEventListener('click',function(){
  var box=qs('#queue-box'),arr=qs('#queue-arrow');
  if(!box)return;
  var isOpen=box.classList.toggle('open');
  if(arr)arr.textContent=isOpen?'\u25b4':'\u25be';
  qToggle.setAttribute('aria-expanded',isOpen?'true':'false');
});
renderTuneControls();
connect();
</script>
</body>
</html>"""

import base64
_script_match = re.search(r"<script>(.*?)</script>", LISTENER_HTML, re.DOTALL)
_LISTENER_SCRIPT_SHA256 = (
    base64.b64encode(hashlib.sha256(_script_match.group(1).encode("utf-8")).digest()).decode("ascii")
    if _script_match else ""
)
_LISTENER_CSP = (
    "default-src 'none'; "
    f"script-src 'sha256-{_LISTENER_SCRIPT_SHA256}' https://www.youtube.com https://s.ytimg.com; "
    "style-src 'unsafe-inline'; "
    "img-src https://*.ytimg.com https://*.googleusercontent.com https://*.ggpht.com https://*.gstatic.com data:; "
    "media-src blob: mediastream: data:; "
    "frame-src https://www.youtube.com https://www.youtube-nocookie.com; "
    "connect-src 'self' ws: wss:; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)

# Native messaging I/O

def read_message():
    raw = _stdin_bin.read(4)
    if not raw or len(raw) < 4:
        return None
    n = struct.unpack("<I", raw)[0]
    if n == 0:
        return None
    if n > MAX_NATIVE_MSG_BYTES:
        log.warning(f"Rejected oversized native message ({n} bytes)")
        return None
    raw = _stdin_bin.read(n)
    if not raw or len(raw) < n:
        return None
    return json.loads(raw.decode("utf-8"))


_stdout_lock = threading.Lock()


def send_message(obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    with _stdout_lock:
        _stdout_bin.write(struct.pack("<I", len(data)))
        _stdout_bin.write(data)
        _stdout_bin.flush()

# URL and input sanitizers

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SAFE_ARTWORK_HOSTS = ("ytimg.com", "googleusercontent.com", "ggpht.com", "gstatic.com")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _validate_video_id(vid) -> str | None:
    if isinstance(vid, str) and _VIDEO_ID_RE.fullmatch(vid):
        return vid
    return None


def _clean_ytm_url(url: str) -> str:
    """Strip &list=, &index=, &queue= etc. - keep only validated https YouTube ?v=VIDEO_ID."""
    try:
        parsed = urlparse(str(url or ""))
        if parsed.scheme == "https" and parsed.hostname in ("music.youtube.com", "www.youtube.com"):
            v = _validate_video_id(parse_qs(parsed.query).get("v", [None])[0])
            if v:
                return f"https://{parsed.hostname}/watch?v={v}"
    except Exception:
        pass
    return "https://music.youtube.com"


def _extract_video_id(url: str) -> str | None:
    """Get a validated 11-character video ID from a YouTube/YouTube Music URL."""
    try:
        parsed = urlparse(str(url or ""))
        if parsed.scheme in ("http", "https") and parsed.hostname in ("music.youtube.com", "www.youtube.com", "youtu.be"):
            v = parse_qs(parsed.query).get("v", [None])[0]
            return _validate_video_id(v)
    except Exception:
        pass
    return None


def _is_safe_artwork_url(url) -> str | None:
    """Allow only bounded https:// artwork URLs from Google/YouTube CDN hosts."""
    if not isinstance(url, str) or len(url) > 512:
        return None
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and any(host == h or host.endswith("." + h) for h in _SAFE_ARTWORK_HOSTS):
            return url
    except Exception:
        pass
    return None


def _clean_text(val, max_len: int = 128) -> str:
    if val is None:
        return ""
    return _CTRL_CHARS_RE.sub("", str(val))[:max_len]


def _safe_float(val, default: float = 0.0, lo: float = 0.0, hi: float = 864000.0) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return max(lo, min(hi, f))

def _hash_room_password(raw_pw) -> bytes | None:
    """Normalize (strip control chars, cap 64 chars) and SHA-256 hash a room password."""
    if not isinstance(raw_pw, str):
        return None
    cleaned = _CTRL_CHARS_RE.sub("", raw_pw)[:64]
    if not cleaned:
        return None
    return hashlib.sha256(cleaned.encode("utf-8")).digest()


def _clean_up_next(raw) -> list[dict]:
    """Sanitize up to 6 upcoming queue items from content.js."""
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:6]:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"), 100).strip()
        if not title:
            continue
        out.append({
            "title":    title,
            "artist":   _clean_text(item.get("artist"), 80).strip(),
            "duration": _clean_text(item.get("duration"), 16).strip(),
        })
    return out


_CUSTOM_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)+$")


def _clean_custom_tunnel_url(raw) -> str | None:
    """Validate an https:// public hostname for a custom named Cloudflare Tunnel."""
    if not isinstance(raw, str):
        return None
    s = _CTRL_CHARS_RE.sub("", raw).strip().rstrip("/")
    if not s or len(s) > 128:
        return None
    try:
        p = urlparse(s)
        host = (p.hostname or "").lower()
        if p.scheme != "https" or not host or p.username or p.password:
            return None
        if p.path not in ("", "/") or p.query or p.fragment or p.port is not None:
            return None
        if not _CUSTOM_HOST_RE.fullmatch(host):
            return None
        if host == "localhost" or host.endswith(".local") or host.endswith(".internal"):
            return None
        return f"https://{host}"
    except Exception:
        return None


def _clean_tunnel_token(raw) -> str:
    """Strip whitespace and control chars from a Cloudflare Tunnel token (never logged)."""
    if not isinstance(raw, str):
        return ""
    return _CTRL_CHARS_RE.sub("", raw).strip()[:1024]


def _clean_host_name(raw) -> str:
    """Sanitize optional Listen Along host display name (plain text, max 32 chars)."""
    if not isinstance(raw, str):
        return ""
    return _CTRL_CHARS_RE.sub("", raw).strip()[:32]


_CLEAN_TITLE_TAG_RE = re.compile(
    r"(?:\s*[\(\[]\s*(?:"
    r"official\s+(?:music\s+|lyric\s+|audio\s+|hd\s+|4k\s+)?(?:video|audio|visualizer|mv|m/v)"
    r"|music\s+video|lyric\s+video|lyrics?|audio|visualizer|hd|4k|m/v|mv"
    r")\s*[\)\]]"
    r"|\s*\|\s*official\s+(?:music\s+)?(?:video|audio|visualizer|mv|m/v)"
    r")+\s*$",
    re.IGNORECASE,
)


def _clean_track_title(title: str) -> str:
    """Conservatively strip trailing upload tags like (Official Video) / [Official Audio].
    Preserves Remix, Live, Acoustic, Feat., Cover, Slowed, Instrumental, etc."""
    if not title:
        return title
    cleaned = _CLEAN_TITLE_TAG_RE.sub("", title).strip()
    return cleaned if cleaned else title


# WebSocket + HTTP Sync Server

AUTH_MAX_ATTEMPTS = 5
AUTH_WINDOW_SEC = 60.0
AUTH_LOCKOUT_SEC = 30.0
AUTH_MAX_TRACKED_IPS = 500
AUTH_MAX_PENDING_CLIENTS = 20
AUTH_IDLE_TIMEOUT_SEC = 30.0
AUTH_REVOKED_REASON = "Host changed the password. Please enter the new password to join stream."
ALLOWED_REACTIONS = ("\u2764\ufe0f", "\U0001f525", "\U0001f3b5", "\U0001f44f", "\U0001f62d", "\U0001f92f")
REACT_MIN_INTERVAL_SEC = 0.8
REACT_WINDOW_SEC = 10.0
REACT_MAX_PER_WINDOW = 5
RTC_MAX_DIRECT_PEERS = 4
RTC_MAX_SIGNAL_BYTES = 12288
RTC_JOIN_MIN_INTERVAL_SEC = 1.0
RTC_JOIN_WINDOW_SEC = 30.0
RTC_JOIN_MAX_PER_WINDOW = 8
RTC_SIGNAL_WINDOW_SEC = 10.0
RTC_SIGNAL_MAX_PER_WINDOW = 60
_SDP_ILLEGAL_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ALLOWED_LISTEN_MODES = ("youtube", "webrtc")
_ALLOWED_RTC_BITRATES = (96, 128, 192)


class SyncServer:
    """WebSocket + HTTP server on a single port.
    HTTP GET /  -> serves the listener page.
    WS  GET /ws -> real-time state push + optional WebRTC P2P tree signaling.
    """

    def __init__(self, port: int = 28452):
        self.port = port
        self._clients: set = set()
        self._pending_clients: set = set()
        self._clients_lock = threading.Lock()
        self._password_hash: bytes | None = None
        self._auth_failures: dict = {}
        self.current_state: dict | None = None
        self._state_mono: float = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self.on_listeners_changed = None
        self.on_reaction = None
        self.on_host_rtc_msg = None
        self.host_name: str = ""
        self.host_ad_playing: bool = False
        self.listen_mode: str = "youtube"
        self.rtc_bitrate: int = 128
        self.max_listeners: int = DEFAULT_MAX_LISTENERS
        self._ws_to_peer: dict = {}
        self._peer_to_ws: dict = {}
        self._rtc_parent: dict[str, str] = {}
        self._rtc_children: dict[str, set[str]] = {"HOST": set()}
        self._rtc_ready: list[str] = []
        self._rtc_waiting: list[str] = []
        self._rtc_can_relay: dict[str, bool] = {}
        self._rtc_leaf_only: set[str] = set()
        self._rtc_fail_count: dict[str, int] = {}
        self._rtc_failed_parents: dict[str, set[str]] = {}
        self._notify_timer: threading.Timer | None = None

    @property
    def effective_max_listeners(self) -> int:
        if self.listen_mode == "webrtc":
            return max(1, min(self.max_listeners, MAX_WEBRTC_LISTENERS))
        return max(1, min(self.max_listeners, MAX_YT_SYNC_LISTENERS))

    def set_host_name(self, name: str):
        cleaned = _clean_host_name(name)
        if cleaned == self.host_name:
            return
        self.host_name = cleaned
        if self._loop and not self._loop.is_closed():
            payload = json.dumps({"type": "HOST_INFO", "hostName": self.host_name}, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._broadcast_async(payload), self._loop)

    def set_host_ad_playing(self, playing: bool):
        val = bool(playing)
        if val == self.host_ad_playing:
            return
        self.host_ad_playing = val
        if self._loop and not self._loop.is_closed():
            payload = json.dumps({"type": "AD_STATE", "adPlaying": val}, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._broadcast_async(payload), self._loop)

    def set_listen_mode(self, mode: str, bitrate: int | None = None, max_listeners: int | None = None):
        clean = str(mode or "youtube").lower()
        if clean not in _ALLOWED_LISTEN_MODES:
            clean = "youtube"
        next_br = self.rtc_bitrate
        if bitrate is not None:
            try:
                br_i = int(bitrate)
                if br_i in _ALLOWED_RTC_BITRATES:
                    next_br = br_i
            except (TypeError, ValueError):
                pass
        next_max = self.max_listeners
        if max_listeners is not None:
            try:
                ml_i = int(max_listeners)
                if ml_i >= 1:
                    cap = MAX_WEBRTC_LISTENERS if clean == "webrtc" else MAX_YT_SYNC_LISTENERS
                    next_max = min(cap, ml_i)
            except (TypeError, ValueError):
                pass
        with self._clients_lock:
            mode_changed = (clean != self.listen_mode)
            br_changed = (next_br != self.rtc_bitrate)
            max_changed = (next_max != self.max_listeners)
            if not mode_changed and not br_changed and not max_changed:
                return
            self.listen_mode = clean
            self.rtc_bitrate = next_br
            self.max_listeners = next_max
            if mode_changed:
                self._rtc_parent.clear()
                self._rtc_children = {"HOST": set()}
                self._rtc_ready.clear()
                self._rtc_waiting.clear()
                self._rtc_can_relay.clear()
                self._rtc_leaf_only.clear()
                self._rtc_fail_count.clear()
                self._rtc_failed_parents.clear()
        log.info(f"Listen Along mode set to: {clean} ({next_br} kbps, max={self.effective_max_listeners})")
        if mode_changed:
            self._emit_host_rtc({"type": "RTC_RESET", "mode": clean})
        if (mode_changed or br_changed) and self._loop and not self._loop.is_closed():
            payload = json.dumps({"type": "LISTEN_MODE", "mode": clean, "bitrate": next_br}, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._broadcast_async(payload), self._loop)

    def reset_rtc(self):
        with self._clients_lock:
            self._rtc_parent.clear()
            self._rtc_children = {"HOST": set()}
            self._rtc_ready.clear()
            self._rtc_waiting.clear()
            self._rtc_can_relay.clear()
            self._rtc_leaf_only.clear()
            self._rtc_fail_count.clear()
            self._rtc_failed_parents.clear()
        self._emit_host_rtc({"type": "RTC_RESET", "mode": "youtube"})

    def _emit_host_rtc(self, msg: dict):
        cb = self.on_host_rtc_msg
        if cb:
            try:
                cb(msg)
            except Exception as e:
                log.debug(f"Host RTC callback failed: {e}")

    def _send_to_peer(self, peer_id: str, msg: dict):
        if peer_id == "HOST":
            self._emit_host_rtc(msg)
            return
        with self._clients_lock:
            ws = self._peer_to_ws.get(peer_id)
        if ws is not None and self._loop and not self._loop.is_closed():
            data = json.dumps(msg, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._send_many_async([ws], [data]), self._loop)

    def _pick_rtc_parent_locked(self, peer_id: str, exclude: set[str] | None = None) -> tuple[str | None, int]:
        """BFS from HOST (depth 0) for provably cycle-free, host-reachable, shallowest-first packing.
        Prefers HOST and desktop relays (can_relay=True, not leaf_only); falls back to mobile non-leaf_only
        only if zero desktop/HOST slots exist."""
        excl = exclude or set()
        ready_set = set(self._rtc_ready)
        visited = {"HOST"}
        q = deque([("HOST", 0)])
        fallback_cand: tuple[str, int] | None = None

        while q:
            node, depth = q.popleft()
            if node == "HOST":
                if "HOST" not in excl and len(self._rtc_children.get("HOST", set())) < RTC_MAX_DIRECT_PEERS:
                    return ("HOST", 1)
            else:
                if (
                    node not in excl
                    and node in ready_set
                    and node not in self._rtc_leaf_only
                    and node in self._peer_to_ws
                    and len(self._rtc_children.get(node, set())) < RTC_MAX_DIRECT_PEERS
                ):
                    if self._rtc_can_relay.get(node, True):
                        return (node, depth + 1)
                    if fallback_cand is None:
                        fallback_cand = (node, depth + 1)
            for ch in sorted(self._rtc_children.get(node, set())):
                # Never traverse into peer_id -> excludes peer_id and its entire subtree (0 cycles possible!)
                if ch == peer_id or ch in visited or ch not in self._peer_to_ws:
                    continue
                visited.add(ch)
                q.append((ch, depth + 1))

        if fallback_cand is not None:
            return fallback_cand
        return (None, 0)

    def _collect_subtree_depths_locked(self, root_peer: str, root_depth: int) -> list[tuple[str, dict]]:
        """Return RTC_DEPTH updates for any existing descendants when a relaying node changes depth."""
        out: list[tuple[str, dict]] = []
        visited = {root_peer}
        q = deque([(root_peer, root_depth)])
        while q:
            node, d = q.popleft()
            for ch in sorted(self._rtc_children.get(node, set())):
                if ch in visited or ch not in self._peer_to_ws:
                    continue
                visited.add(ch)
                out.append((ch, {"type": "RTC_DEPTH", "depth": d + 1}))
                q.append((ch, d + 1))
        return out

    def _assign_rtc_peer(self, peer_id: str, exclude: set[str] | None = None):
        notify = []
        with self._clients_lock:
            if self.listen_mode != "webrtc" or peer_id not in self._peer_to_ws:
                return
            old_parent = self._rtc_parent.pop(peer_id, None)
            if old_parent is not None:
                self._rtc_children.get(old_parent, set()).discard(peer_id)
                notify.append((old_parent, {"type": "RTC_PEER_LEFT", "peerId": peer_id}))
            if peer_id in self._rtc_waiting:
                self._rtc_waiting.remove(peer_id)
            parent, depth = self._pick_rtc_parent_locked(peer_id, exclude=exclude)
            if parent is None:
                self._rtc_waiting.append(peer_id)
            else:
                self._rtc_parent[peer_id] = parent
                self._rtc_children.setdefault(parent, set()).add(peer_id)
                # Notify answerer first so its RTCPeerConnection is ready before offerer sends SDP/ICE
                notify.append((peer_id, {"type": "RTC_ASSIGN", "role": "answerer", "peerId": parent, "depth": depth}))
                notify.append((parent, {"type": "RTC_ASSIGN", "role": "offerer", "peerId": peer_id}))
                notify.extend(self._collect_subtree_depths_locked(peer_id, depth))
        for target, msg in notify:
            self._send_to_peer(target, msg)

    def _drain_rtc_waiting(self):
        with self._clients_lock:
            waiting = list(self._rtc_waiting)
        for pid in waiting:
            with self._clients_lock:
                excl = set(self._rtc_failed_parents.get(pid, set()))
            self._assign_rtc_peer(pid, exclude=excl or None)

    def _detach_rtc_peer(self, peer_id: str, rebalance_children: bool = True):
        notify = []
        orphans = []
        with self._clients_lock:
            if peer_id in self._rtc_waiting:
                self._rtc_waiting.remove(peer_id)
            if peer_id in self._rtc_ready:
                self._rtc_ready.remove(peer_id)
            self._rtc_can_relay.pop(peer_id, None)
            self._rtc_leaf_only.discard(peer_id)
            self._rtc_fail_count.pop(peer_id, None)
            self._rtc_failed_parents.pop(peer_id, None)
            parent = self._rtc_parent.pop(peer_id, None)
            if parent is not None:
                self._rtc_children.get(parent, set()).discard(peer_id)
                notify.append((parent, {"type": "RTC_PEER_LEFT", "peerId": peer_id}))
            children = list(self._rtc_children.pop(peer_id, set()))
            for child in children:
                if self._rtc_parent.get(child) == peer_id:
                    self._rtc_parent.pop(child, None)
                if child in self._rtc_ready:
                    self._rtc_ready.remove(child)
                notify.append((child, {"type": "RTC_PARENT_LEFT"}))
                if rebalance_children and self.listen_mode == "webrtc" and child in self._peer_to_ws:
                    orphans.append(child)
        for target, msg in notify:
            self._send_to_peer(target, msg)
        for child in orphans:
            self._assign_rtc_peer(child)
        if parent is not None:
            self._drain_rtc_waiting()

    def _sanitize_rtc_signal(self, raw_sig) -> dict | None:
        if not isinstance(raw_sig, dict):
            return None
        out = {}
        if "sdp" in raw_sig and isinstance(raw_sig.get("sdp"), dict):
            s = raw_sig["sdp"]
            stype = str(s.get("type") or "")
            sbody = s.get("sdp")
            if (
                stype not in ("offer", "answer")
                or not isinstance(sbody, str)
                or not sbody.startswith("v=0")
                or len(sbody) > RTC_MAX_SIGNAL_BYTES
                or _SDP_ILLEGAL_CTRL_RE.search(sbody)
            ):
                return None
            out["sdp"] = {"type": stype, "sdp": sbody}
        elif "candidate" in raw_sig and isinstance(raw_sig.get("candidate"), dict):
            c = raw_sig["candidate"]
            cand = c.get("candidate")
            if not isinstance(cand, str) or len(cand) > 1024 or _CTRL_CHARS_RE.search(cand):
                return None
            mid_raw = c.get("sdpMid")
            mid_clean = _clean_text(mid_raw, 64) if isinstance(mid_raw, str) else None
            idx_raw = c.get("sdpMLineIndex")
            if idx_raw is None:
                idx_clean = None
            elif isinstance(idx_raw, int) and not isinstance(idx_raw, bool) and 0 <= idx_raw <= 16:
                idx_clean = idx_raw
            else:
                return None
            out["candidate"] = {
                "candidate": cand,
                "sdpMid": mid_clean,
                "sdpMLineIndex": idx_clean,
            }
        else:
            return None
        return out

    def _relay_rtc_signal(self, sender_id: str, target_id: str, raw_sig):
        if not isinstance(target_id, str) or not target_id or sender_id == target_id:
            return
        sig = self._sanitize_rtc_signal(raw_sig)
        if sig is None:
            return
        with self._clients_lock:
            if self.listen_mode != "webrtc":
                return
            is_edge = (
                self._rtc_parent.get(sender_id) == target_id
                or self._rtc_parent.get(target_id) == sender_id
            )
            if not is_edge:
                return
        self._send_to_peer(target_id, {"type": "RTC_SIGNAL", "from": sender_id, "signal": sig})

    def handle_host_rtc_msg(self, msg: dict):
        """Handle WebRTC signaling messages sent from the host browser tab."""
        mtype = msg.get("type")
        if mtype == "RTC_SIGNAL":
            self._relay_rtc_signal("HOST", str(msg.get("to") or ""), msg.get("signal"))
        elif mtype == "RTC_HOST_UNAVAILABLE":
            reason = _clean_text(msg.get("reason") or "Host browser could not capture tab audio.", 160)
            log.warning(f"Host WebRTC audio capture unavailable: {reason}")
            if self._loop and not self._loop.is_closed():
                payload = json.dumps({"type": "RTC_FALLBACK", "reason": reason}, ensure_ascii=False)
                asyncio.run_coroutine_threadsafe(self._broadcast_async(payload), self._loop)

    @property
    def listener_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)

    @property
    def is_password_protected(self) -> bool:
        with self._clients_lock:
            return self._password_hash is not None

    def set_room_password(self, enabled: bool, password: str = ""):
        new_hash = _hash_room_password(password) if enabled else None
        revoked = []
        promoted = []
        with self._clients_lock:
            if new_hash == self._password_hash:
                return
            old_hash = self._password_hash
            self._password_hash = new_hash
            self._auth_failures.clear()
            if new_hash is not None:
                revoked = list(self._clients)
                self._clients.clear()
                self._pending_clients.update(revoked)
            elif old_hash is not None:
                promoted = list(self._pending_clients)
                self._pending_clients.clear()
                self._clients.update(promoted)

        if new_hash is not None:
            log.info(f"Room password {'changed' if old_hash else 'enabled'} (revoked {len(revoked)} listener(s))")
            with self._clients_lock:
                revoked_pids = [self._ws_to_peer.get(ws) for ws in revoked if ws in self._ws_to_peer]
            for pid in revoked_pids:
                if pid:
                    self._detach_rtc_peer(pid, rebalance_children=False)
            if revoked and self._loop and not self._loop.is_closed():
                payload = json.dumps({"type": "AUTH_REVOKED", "reason": AUTH_REVOKED_REASON}, ensure_ascii=False)
                asyncio.run_coroutine_threadsafe(self._send_many_async(revoked, [payload]), self._loop)
            if revoked:
                self._schedule_listener_notify()
        else:
            log.info(f"Room password disabled (unlocked {len(promoted)} waiting client(s))")
            if promoted and self._loop and not self._loop.is_closed():
                msgs = [json.dumps({"type": "AUTH_OK"}, ensure_ascii=False)]
                snap = self._live_snapshot()
                if snap:
                    msgs.append(json.dumps(snap, ensure_ascii=False))
                asyncio.run_coroutine_threadsafe(self._send_many_async(promoted, msgs), self._loop)
            if promoted:
                self._schedule_listener_notify()

    async def _send_many_async(self, targets: list, payloads: list[str]):
        for data in payloads:
            await asyncio.gather(*[c.send(data) for c in targets], return_exceptions=True)

    def _client_ip(self, websocket) -> str:
        try:
            req = getattr(websocket, "request", None)
            if req is not None:
                # Only trust CF-Connecting-IP when request actually arrived via Cloudflare (CF-Ray present)
                cf_ip = req.headers.get("CF-Connecting-IP")
                cf_ray = req.headers.get("CF-Ray")
                if cf_ip and cf_ray:
                    return str(cf_ip).strip()[:64]
        except Exception:
            pass
        addr = getattr(websocket, "remote_address", None)
        if isinstance(addr, (tuple, list)) and addr:
            return str(addr[0])[:64]
        return "unknown"

    def _try_authenticate(self, websocket, raw_password) -> tuple[bool, str, int]:
        """Atomically verify password and promote websocket from _pending_clients to _clients."""
        ip = self._client_ip(websocket)
        now = time.monotonic()
        with self._clients_lock:
            expected = self._password_hash
            if expected is None:
                self._pending_clients.discard(websocket)
                self._clients.add(websocket)
                return True, "", 0

            # Prune stale rate-limit entries to keep memory strictly bounded
            max_tracked = max(AUTH_MAX_TRACKED_IPS, self.effective_max_listeners * 3)
            if len(self._auth_failures) >= max_tracked:
                stale = [
                    k for k, (_cnt, start, lock_until) in self._auth_failures.items()
                    if lock_until <= now and (now - start) > AUTH_WINDOW_SEC
                ]
                for k in stale:
                    self._auth_failures.pop(k, None)
                if len(self._auth_failures) >= max_tracked:
                    oldest_key = min(self._auth_failures, key=lambda k: self._auth_failures[k][1])
                    self._auth_failures.pop(oldest_key, None)

            cnt, win_start, lock_until = self._auth_failures.get(ip, (0, now, 0.0))
            if lock_until > now:
                rem = max(1, int(math.ceil(lock_until - now)))
                return False, f"Too many wrong attempts. Try again in {rem}s.", rem

            if (now - win_start) > AUTH_WINDOW_SEC:
                cnt = 0
                win_start = now

            cand = _hash_room_password(raw_password)
            if cand is not None and hmac.compare_digest(cand, expected):
                if len(self._clients) >= self.effective_max_listeners:
                    return False, "Room is full.", 0
                self._auth_failures.pop(ip, None)
                self._pending_clients.discard(websocket)
                self._clients.add(websocket)
                return True, "", 0

            cnt += 1
            if cnt >= AUTH_MAX_ATTEMPTS:
                lock_until = now + AUTH_LOCKOUT_SEC
                self._auth_failures[ip] = (0, now, lock_until)
                rem = int(AUTH_LOCKOUT_SEC)
                return False, f"Too many wrong attempts. Try again in {rem}s.", rem

            self._auth_failures[ip] = (cnt, win_start, 0.0)
            return False, "Incorrect password.", 0

    def _schedule_listener_notify(self):
        count_now = self.listener_count
        if self._loop and not self._loop.is_closed():
            payload = json.dumps({"type": "LISTENERS", "count": count_now}, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._broadcast_async(payload), self._loop)
        cb = self.on_listeners_changed
        if not cb:
            return
        with self._clients_lock:
            if self._notify_timer is not None:
                self._notify_timer.cancel()
            t = threading.Timer(1.5, lambda: cb(self.listener_count))
            t.daemon = True
            self._notify_timer = t
            t.start()

    def _live_snapshot(self) -> dict | None:
        """Return current_state with currentTime (or behindLive) adjusted for elapsed wall time."""
        if not _listen_along_enabled:
            return {"type": "CLEAR"}
        st = self.current_state
        if not st or st.get("type") != "STATE":
            return st
        snap = dict(st)
        snap["listeners"] = self.listener_count
        snap["hostName"] = self.host_name
        snap["listenMode"] = self.listen_mode
        snap["rtcBitrate"] = self.rtc_bitrate
        snap["adPlaying"] = self.host_ad_playing
        if snap.get("isLive"):
            snap["currentTime"] = 0
            snap["duration"] = 0
            if self._state_mono > 0:
                elapsed = max(0.0, time.monotonic() - self._state_mono)
                b = float(snap.get("behindLive") or 0.0)
                if snap.get("paused"):
                    b = b + elapsed
                else:
                    rate = float(snap.get("playbackRate") or 1.0)
                    b = max(0.0, b + elapsed * (1.0 - rate))
                snap["behindLive"] = round(b, 3)
            return snap
        if not snap.get("paused") and self._state_mono > 0:
            elapsed = max(0.0, time.monotonic() - self._state_mono)
            rate = float(snap.get("playbackRate") or 1.0)
            dur = float(snap.get("duration") or 0)
            cur = float(snap.get("currentTime") or 0) + elapsed * rate
            if dur > 0:
                cur = min(cur, dur)
            snap["currentTime"] = round(cur, 3)
        return snap

    # Thread-safe broadcast (called from main thread)

    def broadcast(self, state: dict):
        self.current_state = state
        self._state_mono = time.monotonic()
        if state.get("type") in ("CLEAR", "STATE") and self.host_ad_playing:
            self.host_ad_playing = False
        if state.get("type") == "STATE" and "adPlaying" not in state:
            state = dict(state, adPlaying=self.host_ad_playing)
        if self._loop and not self._loop.is_closed():
            data = json.dumps(state, ensure_ascii=False)
            asyncio.run_coroutine_threadsafe(self._broadcast_async(data), self._loop)

    async def _broadcast_async(self, data: str):
        with self._clients_lock:
            clients = list(self._clients)
        if not clients:
            return
        results = await asyncio.gather(*[c.send(data) for c in clients], return_exceptions=True)
        sent = sum(1 for r in results if not isinstance(r, Exception))
        log.debug(f"WS: broadcast to {sent}/{len(clients)} clients")

    # WebSocket handler

    async def _ws_handler(self, websocket):
        peer = str(websocket.remote_address)
        peer_id = secrets.token_hex(6)
        needs_auth = False
        reject_msg = None
        with self._clients_lock:
            limit_now = self.effective_max_listeners
            if self._password_hash is not None:
                if len(self._pending_clients) >= AUTH_MAX_PENDING_CLIENTS:
                    reject_msg = f"WS pending auth limit reached ({AUTH_MAX_PENDING_CLIENTS}), rejecting {peer}"
                elif len(self._clients) >= limit_now:
                    reject_msg = f"WS client limit reached ({limit_now}), rejecting {peer}"
                else:
                    self._pending_clients.add(websocket)
                    needs_auth = True
            else:
                if len(self._clients) >= limit_now:
                    reject_msg = f"WS client limit reached ({limit_now}), rejecting {peer}"
                else:
                    self._clients.add(websocket)
            if reject_msg is None:
                self._ws_to_peer[websocket] = peer_id
                self._peer_to_ws[peer_id] = websocket
            count = len(self._clients)
        if reject_msg is not None:
            log.warning(reject_msg)
            await websocket.close(code=1013, reason="Server busy")
            return
        if needs_auth:
            log.info(f"WS client connected (awaiting password): {peer}")
        else:
            log.info(f"WS client connected: {peer} - {count} total")
            self._schedule_listener_notify()
        auth_timeout_task = None
        if needs_auth:
            async def _enforce_auth_timeout():
                await asyncio.sleep(AUTH_IDLE_TIMEOUT_SEC)
                with self._clients_lock:
                    still_pending = websocket in self._pending_clients
                if still_pending:
                    try:
                        await websocket.close(code=4008, reason="Authentication timeout")
                    except Exception:
                        pass
            auth_timeout_task = asyncio.create_task(_enforce_auth_timeout())
        try:
            if needs_auth:
                await websocket.send(json.dumps({"type": "AUTH_REQUIRED"}, ensure_ascii=False))
            else:
                await websocket.send(json.dumps({"type": "LISTEN_MODE", "mode": self.listen_mode, "bitrate": self.rtc_bitrate}, ensure_ascii=False))
                snap = self._live_snapshot()
                if snap:
                    await websocket.send(json.dumps(snap, ensure_ascii=False))
            last_react_mono = 0.0
            last_ping_mono = 0.0
            last_rtc_join_mono = 0.0
            react_times: list[float] = []
            rtc_join_times: list[float] = []
            rtc_sig_times: list[float] = []
            async for raw in websocket:
                if not isinstance(raw, str):
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get("type")
                if mtype == "PING":
                    now_p = time.monotonic()
                    if (now_p - last_ping_mono) >= 0.5:
                        t_val = msg.get("t")
                        if isinstance(t_val, (int, float)) and math.isfinite(t_val):
                            last_ping_mono = now_p
                            await websocket.send(json.dumps({"type": "PONG", "t": t_val}, ensure_ascii=False))
                    continue
                if mtype == "REACT":
                    with self._clients_lock:
                        is_authed = websocket in self._clients
                    if not is_authed:
                        continue
                    emoji = msg.get("emoji")
                    if emoji not in ALLOWED_REACTIONS:
                        continue
                    now_m = time.monotonic()
                    if (now_m - last_react_mono) < REACT_MIN_INTERVAL_SEC:
                        continue
                    react_times = [t for t in react_times if (now_m - t) <= REACT_WINDOW_SEC]
                    if len(react_times) >= REACT_MAX_PER_WINDOW:
                        continue
                    last_react_mono = now_m
                    react_times.append(now_m)
                    await self._broadcast_async(json.dumps({"type": "REACT", "emoji": emoji}, ensure_ascii=False))
                    cb = self.on_reaction
                    if cb:
                        try:
                            cb(emoji)
                        except Exception:
                            pass
                    continue
                if mtype in ("RTC_JOIN", "RTC_LEAVE", "RTC_READY", "RTC_SIGNAL", "RTC_FAILED"):
                    with self._clients_lock:
                        is_authed = websocket in self._clients
                    if not is_authed:
                        continue
                    if mtype == "RTC_JOIN":
                        now_r = time.monotonic()
                        rtc_join_times = [t for t in rtc_join_times if (now_r - t) <= RTC_JOIN_WINDOW_SEC]
                        if (now_r - last_rtc_join_mono) < RTC_JOIN_MIN_INTERVAL_SEC or len(rtc_join_times) >= RTC_JOIN_MAX_PER_WINDOW:
                            continue
                        last_rtc_join_mono = now_r
                        rtc_join_times.append(now_r)
                        with self._clients_lock:
                            if "canRelay" in msg:
                                self._rtc_can_relay[peer_id] = bool(msg.get("canRelay"))
                            else:
                                self._rtc_can_relay.setdefault(peer_id, True)
                            self._rtc_failed_parents.pop(peer_id, None)
                        self._assign_rtc_peer(peer_id)
                    elif mtype == "RTC_LEAVE":
                        self._detach_rtc_peer(peer_id, rebalance_children=True)
                    elif mtype == "RTC_READY":
                        with self._clients_lock:
                            if "canRelay" in msg:
                                self._rtc_can_relay[peer_id] = bool(msg.get("canRelay"))
                            parent_ok = self._rtc_parent.get(peer_id)
                            if parent_ok and parent_ok != "HOST":
                                self._rtc_fail_count[parent_ok] = 0
                            self._rtc_failed_parents.pop(peer_id, None)
                            if self.listen_mode == "webrtc" and parent_ok and peer_id not in self._rtc_ready:
                                self._rtc_ready.append(peer_id)
                        self._drain_rtc_waiting()
                    elif mtype == "RTC_SIGNAL":
                        now_s = time.monotonic()
                        rtc_sig_times = [t for t in rtc_sig_times if (now_s - t) <= RTC_SIGNAL_WINDOW_SEC]
                        if len(rtc_sig_times) >= RTC_SIGNAL_MAX_PER_WINDOW:
                            continue
                        rtc_sig_times.append(now_s)
                        self._relay_rtc_signal(peer_id, str(msg.get("to") or ""), msg.get("signal"))
                    elif mtype == "RTC_FAILED":
                        now_f = time.monotonic()
                        rtc_join_times = [t for t in rtc_join_times if (now_f - t) <= RTC_JOIN_WINDOW_SEC]
                        if len(rtc_join_times) >= RTC_JOIN_MAX_PER_WINDOW:
                            continue
                        rtc_join_times.append(now_f)
                        failed_parent = str(msg.get("peerId") or "")
                        excl_set = None
                        was_assigned = False
                        if failed_parent and failed_parent != "HOST":
                            with self._clients_lock:
                                cur_p = self._rtc_parent.get(peer_id)
                                if cur_p == failed_parent:
                                    was_assigned = True
                                    self._rtc_parent.pop(peer_id, None)
                                    self._rtc_children.get(failed_parent, set()).discard(peer_id)
                                    if peer_id in self._rtc_ready:
                                        self._rtc_ready.remove(peer_id)
                                    fails = self._rtc_fail_count.get(failed_parent, 0) + 1
                                    self._rtc_fail_count[failed_parent] = fails
                                    if fails >= 2 and failed_parent not in self._rtc_leaf_only:
                                        self._rtc_leaf_only.add(failed_parent)
                                        log.info(f"WebRTC relay peer {failed_parent} flagged leaf-only after {fails} failed child handshakes")
                                    fp_set = self._rtc_failed_parents.setdefault(peer_id, set())
                                    fp_set.add(failed_parent)
                                    excl_set = set(fp_set)
                            if was_assigned:
                                self._send_to_peer(failed_parent, {"type": "RTC_PEER_LEFT", "peerId": peer_id})
                                self._assign_rtc_peer(peer_id, exclude=excl_set)
                        else:
                            self._detach_rtc_peer(peer_id, rebalance_children=True)
                    continue
                if mtype != "AUTH":
                    continue
                with self._clients_lock:
                    already_authed = websocket in self._clients
                if already_authed:
                    await websocket.send(json.dumps({"type": "AUTH_OK"}, ensure_ascii=False))
                    continue
                ok, reason, retry_after = self._try_authenticate(websocket, msg.get("password"))
                if ok:
                    if auth_timeout_task is not None:
                        auth_timeout_task.cancel()
                        auth_timeout_task = None
                    log.info(f"WS client authenticated: {peer}")
                    await websocket.send(json.dumps({"type": "AUTH_OK"}, ensure_ascii=False))
                    await websocket.send(json.dumps({"type": "LISTEN_MODE", "mode": self.listen_mode, "bitrate": self.rtc_bitrate}, ensure_ascii=False))
                    snap = self._live_snapshot()
                    if snap:
                        await websocket.send(json.dumps(snap, ensure_ascii=False))
                    self._schedule_listener_notify()
                else:
                    fail_msg = {"type": "AUTH_FAIL", "reason": reason}
                    if retry_after:
                        fail_msg["retryAfter"] = retry_after
                    await websocket.send(json.dumps(fail_msg, ensure_ascii=False))
        except Exception:
            pass
        finally:
            if auth_timeout_task is not None:
                auth_timeout_task.cancel()
            self._detach_rtc_peer(peer_id, rebalance_children=True)
            was_authed = False
            with self._clients_lock:
                self._ws_to_peer.pop(websocket, None)
                self._peer_to_ws.pop(peer_id, None)
                if websocket in self._clients:
                    self._clients.discard(websocket)
                    was_authed = True
                self._pending_clients.discard(websocket)
                count = len(self._clients)
            if was_authed:
                log.info(f"WS client disconnected: {peer} - {count} remaining")
                self._schedule_listener_notify()
            else:
                log.info(f"WS unauthenticated client disconnected: {peer}")

    # HTTP request handler

    def _is_allowed_ws_origin(self, request) -> bool:
        origin = request.headers.get("Origin")
        if not origin:
            return True  # non-browser client
        try:
            origin_host = urlparse(origin).netloc.lower()
        except Exception:
            return False
        if not origin_host:
            return False
        req_host = (request.headers.get("Host") or "").lower()
        if req_host and origin_host == req_host:
            return True
        if _tunnel_url:
            tunnel_host = urlparse(_tunnel_url).netloc.lower()
            if tunnel_host and origin_host == tunnel_host:
                return True
        return False

    def _process_request(self, connection, request):
        from http import HTTPStatus
        from websockets.http11 import Response
        from websockets.datastructures import Headers

        method = getattr(request, "method", "GET").upper()
        if method not in ("GET", "HEAD"):
            body = b"Method Not Allowed"
            headers = Headers([
                ("Content-Type",           "text/plain; charset=utf-8"),
                ("Content-Length",         str(len(body))),
                ("Allow",                  "GET, HEAD"),
                ("Cache-Control",          "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy",        "no-referrer"),
            ])
            return Response(HTTPStatus.METHOD_NOT_ALLOWED, "Method Not Allowed", headers, body)

        path = request.path.split("?")[0]
        if path == "/ws":
            if not self._is_allowed_ws_origin(request):
                log.warning(f"Rejected WS upgrade from disallowed Origin: {request.headers.get('Origin')}")
                body = b"Forbidden"
                headers = Headers([
                    ("Content-Type",           "text/plain; charset=utf-8"),
                    ("Content-Length",         str(len(body))),
                    ("Cache-Control",          "no-store"),
                    ("X-Content-Type-Options", "nosniff"),
                    ("Referrer-Policy",        "no-referrer"),
                ])
                return Response(HTTPStatus.FORBIDDEN, "Forbidden", headers, body)
            return None  # let WebSocket upgrade proceed

        if path == "/state":
            if self.is_password_protected:
                snap = {"type": "LOCKED"}
            else:
                snap = self._live_snapshot() or {"type": "CLEAR"}
            body = json.dumps(snap, ensure_ascii=False).encode("utf-8")
            headers = Headers([
                ("Content-Type",           "application/json; charset=utf-8"),
                ("Content-Length",         str(len(body))),
                ("Cache-Control",          "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy",        "no-referrer"),
            ])
            return Response(HTTPStatus.OK, "OK", headers, body)

        if path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /\n"
            headers = Headers([
                ("Content-Type",           "text/plain; charset=utf-8"),
                ("Content-Length",         str(len(body))),
                ("Cache-Control",          "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy",        "no-referrer"),
            ])
            return Response(HTTPStatus.OK, "OK", headers, body)

        if path not in ("/", "/index.html"):
            body = b"Not Found"
            headers = Headers([
                ("Content-Type",           "text/plain; charset=utf-8"),
                ("Content-Length",         str(len(body))),
                ("Cache-Control",          "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy",        "no-referrer"),
            ])
            return Response(HTTPStatus.NOT_FOUND, "Not Found", headers, body)

        body = LISTENER_HTML.encode("utf-8")
        headers = Headers([
            ("Content-Type",            "text/html; charset=utf-8"),
            ("Content-Length",          str(len(body))),
            ("Cache-Control",           "no-store"),
            ("X-Content-Type-Options",  "nosniff"),
            ("X-Frame-Options",         "DENY"),
            ("Referrer-Policy",         "strict-origin-when-cross-origin"),
            ("Permissions-Policy",      "camera=(), microphone=(), geolocation=()"),
            ("Content-Security-Policy", _LISTENER_CSP),
            ("Accept-Ranges",           "none"),
        ])
        return Response(HTTPStatus.OK, "OK", headers, body)

    # Server startup

    def start(self):
        def run():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            loop.run_until_complete(self._serve())

        t = threading.Thread(target=run, daemon=True, name="WS-Server")
        t.start()

    async def _serve(self):
        from websockets.asyncio.server import serve as ws_serve

        # Bind strictly to localhost (127.0.0.1); cloudflared tunnels localhost -> HTTPS externally
        port = self.port
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            log.warning(f"Port {self.port} busy, using {port} instead")
            self.port = port
        sock.close()

        try:
            async with ws_serve(
                self._ws_handler,
                "127.0.0.1",
                port,
                process_request=self._process_request,
                max_size=16384,
                max_queue=32,
                ping_interval=30,
                ping_timeout=20,
            ):
                log.info(f"WS+HTTP server started on 127.0.0.1:{port}")
                await asyncio.Future()
        except Exception as e:
            log.error(f"WS server failed: {e}")

# Cloudflare Quick Tunnel

_cf_process = None
_tunnel_lock = threading.Lock()
_tunnel_starting = False
TUNNEL_429_COOLDOWN_SEC = 90.0
_tunnel_429_until: float = 0.0


def _drain_pipe(pipe):
    try:
        for _ in pipe:
            pass
    except Exception:
        pass


def _kill_proc_quiet(proc):
    if proc is None:
        return
    try:
        proc.kill()
    except Exception:
        pass
    try:
        proc.wait(timeout=2)
    except Exception:
        pass


def _start_line_reader(pipe) -> queue.Queue:
    """Read lines from a subprocess pipe on a daemon thread so caller deadlines are strictly enforced."""
    q: queue.Queue = queue.Queue()

    def _reader():
        try:
            for line in iter(pipe.readline, ""):
                q.put(line)
        except Exception:
            pass
        finally:
            q.put(None)

    threading.Thread(target=_reader, daemon=True, name="CF-Stdout-Reader").start()
    return q


def _drain_queue_and_pipe(q: queue.Queue, pipe):
    """Continue draining pipe after startup so cloudflared never blocks on a full stdout buffer."""
    def _drainer():
        try:
            while True:
                item = q.get()
                if item is None:
                    break
        except Exception:
            pass
        _drain_pipe(pipe)

    threading.Thread(target=_drainer, daemon=True, name="CF-Stdout-Drain").start()


def stop_cloudflare_tunnel():
    """Stop any running cloudflared process and clear cached tunnel URL state."""
    global _cf_process, _tunnel_url, _tunnel_status, _tunnel_error
    proc = _cf_process
    _cf_process = None
    _tunnel_url = None
    _tunnel_status = "off"
    _tunnel_error = None
    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        if os.path.exists(TUNNEL_URL_FILE):
            os.remove(TUNNEL_URL_FILE)
    except Exception:
        pass


def _find_cloudflared() -> str:
    for candidate in (
        os.path.join(_dir, "cloudflared.exe"),
        os.path.join(_assets_dir, "cloudflared.exe"),
    ):
        if os.path.exists(candidate):
            return candidate
    import shutil
    return shutil.which("cloudflared") or ""


def _is_valid_tunnel_url(url: str) -> bool:
    if not url:
        return False
    if "api.trycloudflare.com" in url:
        return False
    return bool(re.fullmatch(r"https://[a-z0-9\-]+\.trycloudflare\.com", url))


_RATE_LIMIT_RE = re.compile(
    r"too\s+many\s+requests|(?:status(?:[_\s]?code)?|http(?:/\d(?:\.\d)?)?)\s*[:=]?\s*429\b|\b429\s+too\s+many",
    re.IGNORECASE,
)


def _is_rate_limit_line(line: str) -> bool:
    return bool(line and _RATE_LIMIT_RE.search(line))


def start_cloudflare_tunnel(port: int) -> str | None:
    """
    Start a Cloudflare Quick Tunnel (no account/token needed) over HTTP/2 (TCP 443).
    Strictly requires BOTH the public URL banner AND 'Registered tunnel connection'
    before returning; kills cloudflared cleanly on failure, timeout, or 429 rate-limit.
    """
    global _cf_process, _tunnel_error, _tunnel_429_until
    _tunnel_error = None

    now_m = time.monotonic()
    if _tunnel_429_until > now_m:
        rem = max(1, int(math.ceil(_tunnel_429_until - now_m)))
        _tunnel_error = f"Cloudflare rate-limited (429) - try again in {rem}s or use Custom Tunnel"
        log.warning(f"Skipping Quick Tunnel start during 429 cooldown ({rem}s remaining)")
        return None

    cf = _find_cloudflared()
    if not cf or not os.path.exists(cf):
        _tunnel_error = "cloudflared.exe not found"
        log.warning("cloudflared not found - listen-along tunnel unavailable")
        return None

    proc = None
    try:
        if _cf_process is not None:
            _kill_proc_quiet(_cf_process)
            _cf_process = None

        proc = subprocess.Popen(
            [cf, "tunnel", "--url", f"http://127.0.0.1:{port}", "--protocol", "http2", "--no-autoupdate"],
            stdin=subprocess.DEVNULL,   # CRITICAL: do not inherit native messaging pipe
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _cf_process = proc

        line_q = _start_line_reader(proc.stdout)
        url_pat = re.compile(r"https://[a-z0-9\-]+\.trycloudflare\.com")
        found_url = None
        registered = False
        rate_limited = False
        deadline = time.monotonic() + 40.0
        reg_deadline = None

        while True:
            now_m = time.monotonic()
            limit = min(deadline, reg_deadline) if reg_deadline is not None else deadline
            remaining = limit - now_m
            if remaining <= 0 or not _listen_along_enabled:
                break
            try:
                line = line_q.get(timeout=min(0.5, remaining))
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            if _is_rate_limit_line(line):
                rate_limited = True
                _tunnel_429_until = time.monotonic() + TUNNEL_429_COOLDOWN_SEC
                _tunnel_error = "Cloudflare rate-limited (429) - wait 90s or use Custom Tunnel"
                log.warning("Cloudflare Quick Tunnel rate-limited (429) - entering 90s cooldown")
                break
            if found_url is None:
                m = url_pat.search(line)
                if m:
                    cand = m.group(0)
                    if _is_valid_tunnel_url(cand):
                        found_url = cand
                        reg_deadline = min(deadline, time.monotonic() + 15.0)
                        log.info(f"Cloudflare tunnel URL assigned: {found_url} (waiting for registration...)")
                        continue
            if "Registered tunnel connection" in line:
                registered = True
                log.info(f"Cloudflare tunnel registered: {found_url or '(pending url)'}")
                if found_url is not None:
                    break

        if found_url and registered and proc.poll() is None and _listen_along_enabled and not rate_limited:
            save_tunnel_url(found_url)
            _drain_queue_and_pipe(line_q, proc.stdout)
            return found_url

        # Never leave a zombie cloudflared running or advertise an unregistered/dead URL
        _kill_proc_quiet(proc)
        if _cf_process is proc:
            _cf_process = None
        if not _tunnel_error and _listen_along_enabled:
            if found_url and not registered:
                _tunnel_error = "Tunnel failed to register - ISP/firewall may be blocking Cloudflare"
            else:
                _tunnel_error = "Could not establish Cloudflare Quick Tunnel"
        log.warning(f"Cloudflare Quick Tunnel failed (url={bool(found_url)}, registered={registered}): {_tunnel_error}")
        return None
    except Exception as e:
        _kill_proc_quiet(proc)
        if _cf_process is proc:
            _cf_process = None
        _tunnel_error = "Cloudflare tunnel failed to start"
        log.error(f"cloudflared tunnel failed: {e}")
        return None


def start_custom_cloudflare_tunnel(token: str, public_url: str) -> str | None:
    """
    Start a named Cloudflare Tunnel over HTTP/2 using a user-supplied token (passed via env var,
    never argv/logs) and return the validated public_url only once registered.
    """
    global _cf_process, _tunnel_error
    _tunnel_error = None
    clean_url = _clean_custom_tunnel_url(public_url)
    clean_tok = _clean_tunnel_token(token)
    if not clean_url or not clean_tok:
        _tunnel_error = "Enter a valid https:// URL and Cloudflare Tunnel token"
        log.warning("Custom Cloudflare tunnel config incomplete (valid https URL and token required)")
        return None
    cf = _find_cloudflared()
    if not cf or not os.path.exists(cf):
        _tunnel_error = "cloudflared.exe not found"
        log.warning("cloudflared not found - custom tunnel unavailable")
        return None

    proc = None
    try:
        if _cf_process is not None:
            _kill_proc_quiet(_cf_process)
            _cf_process = None

        env = dict(os.environ)
        env["TUNNEL_TOKEN"] = clean_tok
        proc = subprocess.Popen(
            [cf, "tunnel", "--no-autoupdate", "--protocol", "http2", "run"],
            stdin=subprocess.DEVNULL,   # CRITICAL: do not inherit native messaging pipe
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _cf_process = proc

        line_q = _start_line_reader(proc.stdout)
        registered = False
        deadline = time.monotonic() + 25.0

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not _listen_along_enabled:
                break
            try:
                line = line_q.get(timeout=min(0.5, remaining))
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue
            if line is None:
                break
            if "Provided Tunnel token is not valid" in line or "unauthorized" in line.lower():
                _tunnel_error = "Invalid Cloudflare Tunnel token"
                log.warning("Custom cloudflared rejected tunnel token")
                break
            if "Registered tunnel connection" in line:
                registered = True
                log.info(f"Custom Cloudflare tunnel registered: {clean_url}")
                break

        if registered and proc.poll() is None and _listen_along_enabled:
            _drain_queue_and_pipe(line_q, proc.stdout)
            return clean_url

        _kill_proc_quiet(proc)
        if _cf_process is proc:
            _cf_process = None
        if not _tunnel_error and _listen_along_enabled:
            if proc.poll() is not None:
                _tunnel_error = f"Custom tunnel exited early (code {proc.returncode})"
            else:
                _tunnel_error = "Custom tunnel failed to register - check token and network"
        log.warning(f"Custom Cloudflare tunnel failed (registered={registered}): {_tunnel_error}")
        return None
    except Exception as e:
        _kill_proc_quiet(proc)
        if _cf_process is proc:
            _cf_process = None
        _tunnel_error = "Custom tunnel failed to start"
        log.error(f"Custom cloudflared tunnel failed: {e}")
        return None


def _check_url_alive(url: str) -> bool:
    """Quick HTTP check - does the tunnel URL still respond?"""
    try:
        import urllib.request
        with urllib.request.urlopen(url + "/", timeout=6) as r:
            return r.status == 200
    except Exception:
        return False


def load_saved_tunnel_url() -> str | None:
    """Return previously saved tunnel URL if still alive (avoids Cloudflare rate-limiting)."""
    try:
        if not os.path.exists(TUNNEL_URL_FILE):
            return None
        with open(TUNNEL_URL_FILE, encoding="utf-8") as f:
            url = f.read().strip()
        if not _is_valid_tunnel_url(url):
            return None
        if _check_url_alive(url):
            log.info(f"Reusing alive tunnel: {url}")
            return url
        log.info("Saved tunnel URL is no longer alive, will create a new one")
        return None
    except Exception as e:
        log.debug(f"Could not load saved tunnel URL: {e}")
        return None


def save_tunnel_url(url: str):
    if not _is_valid_tunnel_url(url):
        return
    try:
        with open(TUNNEL_URL_FILE, "w", encoding="utf-8") as f:
            f.write(url)
    except Exception as e:
        log.debug(f"Could not save tunnel URL: {e}")

# Discord RPC manager

_sync_server: SyncServer | None = None
_tunnel_url: str | None = None
_tunnel_status: str = "off"
_tunnel_error: str | None = None
_listen_along_enabled: bool = False
_custom_tunnel_enabled: bool = False
_custom_tunnel_url: str = ""
_custom_tunnel_token: str = ""
_host_name: str = ""
_ALLOWED_STATUS_DISPLAY = ("details", "state", "name")
_ALLOWED_YT_ACTIVITY = ("watching", "listening")
_ALLOWED_YTM_APP = ("ytmusic", "youtube")
_rpc_settings: dict = {
    "showSessionTimer": True,
    "showPaused": False,
    "showLyricsButton": False,
    "showPlaybackRate": True,
    "statusDisplayType": "details",
    "cleanTitles": False,
    "ytmApp": "ytmusic",
    "youtubeUseApp": True,
    "youtubeActivityType": "watching",
}
_listen_mode: str = "youtube"
_rtc_bitrate: int = 128
_max_listeners: int = DEFAULT_MAX_LISTENERS


def _format_listened(sec: float) -> str:
    mins = int(max(0.0, sec) // 60)
    if mins < 1:
        return "<1m"
    if mins < 60:
        return f"{mins}m"
    h, m = divmod(mins, 60)
    return f"{h}h {m}m" if m else f"{h}h"


class DiscordRPC:
    def __init__(self, client_id: str, youtube_client_id: str | None = None):
        self.client_id = client_id
        self.youtube_client_id = (
            YOUTUBE_CLIENT_ID if youtube_client_id is None else str(youtube_client_id).strip()
        )
        self.active_client_id = client_id
        self.rpc = None
        self.connected = False
        self._lock = threading.Lock()
        self._last_data = {}
        self._last_data_mono: float = 0.0
        self._listened_seconds: float = 0.0
        self._playing_since: float | None = None
        self._stopped_at: float | None = None
        self._last_save_mono: float = 0.0
        self._has_active_presence: bool = False
        self._paused_since_mono: float | None = None
        self._paused_timed_out: bool = False
        self._last_track_sig: str = ""
        self._live_vid: str | None = None
        self._live_started_at: float | None = None
        self._live_edge_base: float | None = None
        self._live_edge_mono: float = 0.0
        self._live_cache: dict[str, bool] = {}
        self._live_checking: set[str] = set()
        self._live_cache_lock = threading.Lock()
        self.on_status_change = None
        self._load_session()

    def _compute_live_behind(self, live_key: str, raw_cur: float, explicit_behind: float | None) -> float:
        """Track the true monotonic live edge on the host's clock (immune to YouTube Music's
        static +1h MSE duration/seekable.end padding) so live playback never stutters AND
        DVR rewinds (e.g. 5 hours back) stay rock-steady and exact."""
        now_m = time.monotonic()
        if self._live_vid != live_key or self._live_edge_base is None:
            self._live_vid = live_key
            self._live_started_at = time.time()
            if explicit_behind is not None:
                b = max(0.0, explicit_behind)
                self._live_edge_base = raw_cur + b
                self._live_edge_mono = now_m
                return b
            self._live_edge_base = raw_cur
            self._live_edge_mono = now_m
            return 0.0

        est_edge = self._live_edge_base + max(0.0, now_m - self._live_edge_mono)
        if explicit_behind is not None:
            b = max(0.0, explicit_behind)
            self._live_edge_base = raw_cur + b
            self._live_edge_mono = now_m
            return b

        # If host jumped ahead of estimated edge (clicked LIVE or minor clock drift), ratchet up
        if raw_cur > est_edge:
            self._live_edge_base = raw_cur
            self._live_edge_mono = now_m
            return 0.0
        return max(0.0, est_edge - raw_cur)

    def _is_cached_live(self, vid: str | None) -> bool:
        if not vid:
            return False
        with self._live_cache_lock:
            return bool(self._live_cache.get(vid, False))

    def _ensure_live_check(self, vid: str | None):
        vid = _validate_video_id(vid)
        if not vid:
            return
        with self._live_cache_lock:
            if vid in self._live_cache or vid in self._live_checking:
                return
            if len(self._live_cache) > 500:
                self._live_cache.clear()
            self._live_checking.add(vid)

        def worker():
            found = False
            try:
                import urllib.request
                req = urllib.request.Request(
                    f"https://www.youtube.com/watch?v={vid}",
                    headers={"User-Agent": "Mozilla/5.0"},
                )
                with urllib.request.urlopen(req, timeout=6) as r:
                    html = r.read(2 * 1024 * 1024).decode("utf-8", "ignore")
                found = '"isLiveNow":true' in html
            except Exception as e:
                log.debug(f"YouTube live check failed for {vid}: {e}")
            finally:
                with self._live_cache_lock:
                    self._live_checking.discard(vid)
                    self._live_cache[vid] = found
            if found:
                log.info(f"Detected live broadcast via YouTube metadata: {vid}")
                cur_vid = _validate_video_id(self._last_data.get("videoId")) or _extract_video_id(self._last_data.get("songUrl", ""))
                if cur_vid == vid:
                    self.update(broadcast=True)

        threading.Thread(target=worker, daemon=True, name=f"YT-LiveCheck-{vid}").start()

    def _load_session(self):
        try:
            if not os.path.exists(SESSION_FILE):
                return
            with open(SESSION_FILE, encoding="utf-8") as f:
                data = json.load(f)
            saved_sec = float(data.get("listened_seconds", 0.0) or 0.0)
            stopped_at = data.get("stopped_at")
            if stopped_at is not None:
                stopped_at = float(stopped_at)
                if (time.time() - stopped_at) <= SESSION_RESET_SEC:
                    self._listened_seconds = max(0.0, saved_sec)
                    self._stopped_at = stopped_at
            else:
                # Bridge exited while playing; check file mtime against 5-min window
                mtime = os.path.getmtime(SESSION_FILE)
                if (time.time() - mtime) <= SESSION_RESET_SEC:
                    self._listened_seconds = max(0.0, saved_sec)
                    self._stopped_at = mtime
        except Exception as e:
            log.debug(f"Could not load session.json: {e}")

    def _save_session(self, force: bool = False):
        now_m = time.monotonic()
        if not force and (now_m - self._last_save_mono) < 15.0:
            return
        self._last_save_mono = now_m
        try:
            payload = {
                "listened_seconds": round(self._current_listened_seconds(), 2),
                "stopped_at": self._stopped_at,
            }
            with open(SESSION_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f)
        except Exception as e:
            log.debug(f"Could not save session.json: {e}")

    def _sync_listened_clock(self, paused: bool):
        now_m = time.monotonic()
        now_w = time.time()
        if paused:
            if self._playing_since is not None:
                self._listened_seconds += max(0.0, now_m - self._playing_since)
                self._playing_since = None
            if self._stopped_at is None:
                self._stopped_at = now_w
            self._save_session(force=True)
        else:
            resumed = False
            if self._stopped_at is not None:
                if (now_w - self._stopped_at) > SESSION_RESET_SEC:
                    self._listened_seconds = 0.0
                self._stopped_at = None
                resumed = True
            if self._playing_since is not None:
                self._listened_seconds += max(0.0, now_m - self._playing_since)
            self._playing_since = now_m
            self._save_session(force=resumed)

    def _current_listened_seconds(self) -> float:
        total = self._listened_seconds
        if self._playing_since is not None:
            total += max(0.0, time.monotonic() - self._playing_since)
        return total

    def has_active_presence(self) -> bool:
        with self._lock:
            return self._has_active_presence

    def check_paused_timeout(self):
        """Auto-clear 'Show When Paused' Discord presence after PAUSED_TIMEOUT_SEC idle."""
        with self._lock:
            if (
                self._has_active_presence
                and self._paused_since_mono is not None
                and _rpc_settings.get("showPaused", False)
                and (time.monotonic() - self._paused_since_mono) >= PAUSED_TIMEOUT_SEC
            ):
                self._paused_timed_out = True
                log.info(f"Paused presence timed out after {PAUSED_TIMEOUT_SEC}s idle - hiding Discord card")
                self._clear_discord_only()

    def _set_connected(self, state: bool):
        prev = self.connected
        self.connected = state
        if prev != state and self.on_status_change:
            try:
                self.on_status_change()
            except Exception:
                pass

    def connect(self, client_id: str | None = None) -> bool:
        target_id = str(client_id or self.active_client_id or self.client_id).strip()
        try:
            from pypresence import Presence
            rpc = Presence(target_id)
            rpc.connect()
            self.rpc = rpc
            self.active_client_id = target_id
            self._set_connected(True)
            log.info(f"Connected to Discord RPC (client_id={target_id})")
            return True
        except Exception as e:
            log.warning(f"Discord connect failed (client_id={target_id}): {e}")
            self.rpc = None
            self._set_connected(False)
            return False

    def disconnect(self):
        try:
            if self.rpc:
                self.rpc.close()
        except Exception:
            pass
        self.rpc = None
        self._set_connected(False)

    def _ensure(self, target_client_id: str | None = None) -> bool:
        want = str(target_client_id or self.active_client_id or self.client_id).strip()
        if self.connected and self.rpc and self.active_client_id == want:
            return True
        if self.rpc is not None and self.active_client_id != want:
            try:
                if self._has_active_presence:
                    self.rpc.clear()
            except Exception:
                pass
            try:
                self.rpc.close()
            except Exception:
                pass
            self.rpc = None
            self._has_active_presence = False
            log.info(f"Switching Discord RPC app: {self.active_client_id} -> {want}")
        return self.connect(want)

    def _clear_discord_only(self):
        was_active = self._has_active_presence
        self._has_active_presence = False
        if not was_active:
            return
        if not self._ensure():
            return
        try:
            self.rpc.clear()
            log.info("Discord presence hidden (paused/cleared)")
        except Exception as e:
            log.error(f"Clear failed: {e}")
            self._set_connected(False)

    def update(self, data: dict | None = None, broadcast: bool = True):
        with self._lock:
            is_replay = data is None
            if data is not None:
                self._last_data = data
                self._last_data_mono = time.monotonic()
            else:
                data = self._last_data
                if not data:
                    return

            title        = _clean_text(data.get("title"), 128) or "Unknown Song"
            artist       = _clean_text(data.get("artist"), 128)
            album        = _clean_text(data.get("album"), 128)
            artwork      = _is_safe_artwork_url(data.get("artworkUrl"))
            song_url     = str(data.get("songUrl") or "https://music.youtube.com")
            vid          = _validate_video_id(data.get("videoId")) or _extract_video_id(song_url)
            source       = "youtube" if data.get("source") == "youtube" or (not data.get("source") and "www.youtube.com" in song_url) else "ytmusic"
            if vid:
                base_host = "https://www.youtube.com" if source == "youtube" else "https://music.youtube.com"
                clean_url = f"{base_host}/watch?v={vid}"
            else:
                clean_url = _clean_ytm_url(song_url)
            self._ensure_live_check(vid)
            is_live      = bool(data.get("isLive", False)) or self._is_cached_live(vid)
            raw_cur      = _safe_float(data.get("currentTime"), 0.0, 0.0, 864000.0)
            exp_behind   = data.get("explicitBehindLive")
            exp_behind_f = _safe_float(exp_behind, 0.0, 0.0, 864000.0) if exp_behind is not None else None
            rate         = _safe_float(data.get("playbackRate"), 1.0, 0.25, 4.0)
            if rate <= 0 or rate > 4:
                rate = 1.0
            paused       = bool(data.get("paused", False))

            if is_live:
                live_key = vid or title
                behind_live = self._compute_live_behind(live_key, raw_cur, exp_behind_f)
                dvr_window  = max(43200, int(behind_live))
                cur_float   = 0.0
                dur         = 0
            else:
                self._live_vid = None
                self._live_started_at = None
                self._live_edge_base = None
                behind_live = 0.0
                dvr_window  = 0
                dur         = int(_safe_float(data.get("duration"), 0.0, 0.0, 864000.0))
                cur_float   = raw_cur
                if is_replay and not paused and self._last_data_mono > 0:
                    elapsed = max(0.0, time.monotonic() - self._last_data_mono)
                    cur_float = raw_cur + elapsed * rate
                    if dur > 0:
                        cur_float = min(cur_float, float(dur))
            cur_int     = int(cur_float)

            self._sync_listened_clock(paused)

            track_sig = f"{vid or ''}|{title}|{artist}"
            if track_sig != self._last_track_sig:
                self._last_track_sig = track_sig
                self._paused_since_mono = time.monotonic() if paused else None
                self._paused_timed_out = False
            elif paused:
                if self._paused_since_mono is None:
                    self._paused_since_mono = time.monotonic()
            else:
                self._paused_since_mono = None
                self._paused_timed_out = False

            # Broadcast high-precision float currentTime, playbackRate & live/DVR state
            # (even when paused so listeners stay connected and see "Host paused")
            up_next = _clean_up_next(data.get("upNext"))
            if broadcast and _sync_server is not None and _listen_along_enabled:
                _sync_server.broadcast({
                    "type":         "STATE",
                    "videoId":      vid,
                    "title":        title,
                    "artist":       artist,
                    "artworkUrl":   artwork,
                    "currentTime":  round(cur_float, 3),
                    "duration":     dur,
                    "paused":       paused,
                    "isLive":       is_live,
                    "behindLive":   round(behind_live, 3),
                    "dvrWindow":    dvr_window,
                    "playbackRate": round(rate, 2),
                    "source":       source,
                    "songUrl":      clean_url,
                    "upNext":       up_next,
                    "hostName":     _sync_server.host_name,
                    "listenMode":   _sync_server.listen_mode,
                    "rtcBitrate":   _sync_server.rtc_bitrate,
                    "adPlaying":    False,
                })

            # Auto-hide Discord card while paused unless user opted into Show When Paused
            # (and honor the 10-minute idle timeout even when Show When Paused is enabled)
            if paused:
                if not _rpc_settings.get("showPaused", False):
                    self._clear_discord_only()
                    return
                if self._paused_timed_out or (
                    self._paused_since_mono is not None
                    and (time.monotonic() - self._paused_since_mono) >= PAUSED_TIMEOUT_SEC
                ):
                    self._paused_timed_out = True
                    self._clear_discord_only()
                    return

            if source == "youtube":
                want_yt_app = bool(_rpc_settings.get("youtubeUseApp", True))
            else:
                want_yt_app = (_rpc_settings.get("ytmApp", "ytmusic") == "youtube")
            use_yt_app = want_yt_app and bool(self.youtube_client_id)
            target_cid = self.youtube_client_id if use_yt_app else self.client_id

            if not self._ensure(target_cid):
                return

            try:
                from pypresence import ActivityType, StatusDisplayType

                now   = time.time()
                start = None
                end   = None
                if not paused:
                    if is_live:
                        # Livestreams have no end time; show elapsed time since tuning in
                        start = int(self._live_started_at or now)
                    elif dur > 0:
                        # Scale wall-clock timestamps by 1/rate so Discord's 1x bar finishes on time
                        start = int(now - cur_float / rate)
                        end   = int(now + max(0.0, dur - cur_float) / rate)

                display_title = _clean_track_title(title) if _rpc_settings.get("cleanTitles", False) else title
                large_image   = artwork if artwork else (None if use_yt_app else "ytmusic_logo")
                default_app   = "YouTube" if use_yt_app else "YouTube Music"
                large_text    = album[:128].ljust(2) if album else None
                listened_str  = _format_listened(self._current_listened_seconds())

                disp_pref = _rpc_settings.get("statusDisplayType", "details")
                if disp_pref == "state":
                    status_disp = StatusDisplayType.STATE
                elif disp_pref == "name":
                    status_disp = StatusDisplayType.NAME
                else:
                    status_disp = StatusDisplayType.DETAILS

                state_parts = []
                if paused:
                    state_parts.append("\u23f8 Paused")
                elif is_live:
                    if behind_live >= 20:
                        state_parts.append(f"\u23ea -{_format_listened(behind_live)} LIVE")
                    else:
                        state_parts.append("\U0001f534 LIVE")
                if artist:
                    # Drop 'by ' when sidebar displays STATE directly ('Listening to Artist')
                    state_parts.append(artist if status_disp == StatusDisplayType.STATE else f"by {artist}")
                else:
                    state_parts.append(default_app)
                if abs(rate - 1.0) >= 0.01 and _rpc_settings.get("showPlaybackRate", True):
                    state_parts.append(f"{rate:g}x")
                if _rpc_settings.get("showSessionTimer", True):
                    state_parts.append(listened_str)

                listeners = (
                    _sync_server.listener_count
                    if (_sync_server is not None and _listen_along_enabled)
                    else 0
                )
                if listeners > 0:
                    state_parts.append(f"\U0001f3a7 {listeners} listening")
                state_str = " \u00b7 ".join(state_parts)

                open_lbl = "\u25b6 Open Video" if source == "youtube" else "\u25b6 Open Song"
                buttons = [{"label": open_lbl, "url": clean_url}]
                if _tunnel_url and _listen_along_enabled:
                    buttons.append({"label": "\U0001f3a7 Listen Along", "url": _tunnel_url})
                elif _rpc_settings.get("showLyricsButton", False) and not is_live and display_title:
                    q = quote_plus(f"{display_title} {artist}".strip() if artist else display_title)
                    lyrics_url = f"https://genius.com/search?q={q}"[:256]
                    buttons.append({"label": "\U0001f50d Search Lyrics", "url": lyrics_url})

                yt_act = _rpc_settings.get("youtubeActivityType", "watching")
                act_type = (
                    ActivityType.WATCHING
                    if (source == "youtube" and yt_act == "watching")
                    else ActivityType.LISTENING
                )

                kwargs = dict(
                    details             = display_title[:128].ljust(2),
                    details_url         = clean_url[:256],
                    state               = state_str[:128].ljust(2),
                    large_url           = clean_url[:256],
                    activity_type       = act_type,
                    status_display_type = status_disp,
                    buttons             = buttons,
                )
                if large_image:
                    kwargs["large_image"] = large_image
                if large_text:
                    kwargs["large_text"] = large_text
                if start:
                    kwargs["start"] = start
                if end:
                    kwargs["end"] = end

                self.rpc.update(**kwargs)
                self._has_active_presence = True
                if broadcast:
                    log.info(
                        f"Updated: {title} - {artist} paused={paused} live={is_live} "
                        f"behind={int(behind_live)}s rate={rate:g}x cur={cur_int}s dur={dur}s "
                        f"listeners={listeners} (ListenAlong: {_listen_along_enabled})"
                    )

            except Exception as e:
                log.error(f"RPC update failed: {e}")
                self._set_connected(False)

    def clear(self):
        with self._lock:
            self._do_clear()

    def _do_clear(self):
        self._last_data = {}
        self._last_data_mono = 0.0
        self._paused_since_mono = None
        self._paused_timed_out = False
        self._last_track_sig = ""
        self._sync_listened_clock(paused=True)
        if _sync_server is not None:
            _sync_server.broadcast({"type": "CLEAR"})
        self._clear_discord_only()

# Reconnect loop

def reconnect_loop(rpc: DiscordRPC, stop: threading.Event):
    if not rpc.connected and rpc.connect():
        rpc.update(broadcast=False)
    while not stop.wait(12):
        if not rpc.connected:
            log.info("Reconnect attempt...")
            if rpc.connect():
                rpc.update(broadcast=False)

# Master / Slave UDP IPC authentication

_ALLOWED_UDP_MSG_TYPES = {
    "UPDATE",
    "CLEAR",
    "TUNNEL_ON",
    "TUNNEL_OFF",
    "TUNNEL_RETRY",
    "SET_PASSWORD",
    "SET_RPC_SETTINGS",
    "SET_TUNNEL_CONFIG",
    "SET_HOST_NAME",
    "SET_LISTEN_MODE",
    "RTC_SIGNAL",
    "RTC_HOST_UNAVAILABLE",
    "HOST_AD_STATE",
    "RTC_ASSIGN",
    "RTC_PEER_LEFT",
    "RTC_RESET",
    "GET_STATUS",
    "REACTION",
}


def _write_ipc_token(token: str):
    try:
        with open(IPC_TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(token)
        try:
            os.chmod(IPC_TOKEN_FILE, 0o600)
        except OSError:
            pass
    except Exception as e:
        log.warning(f"Could not write IPC token file: {e}")


def _read_ipc_token() -> str:
    try:
        with open(IPC_TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _parse_verified_udp_packet(raw_bytes: bytes, addr, expected_token: str) -> dict | None:
    if not addr or addr[0] != "127.0.0.1" or not expected_token:
        return None
    try:
        pkt = json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(pkt, dict):
        return None
    tok = str(pkt.get("token", ""))
    if not hmac.compare_digest(tok, expected_token):
        return None
    inner = pkt.get("msg")
    if not isinstance(inner, dict) or inner.get("type") not in _ALLOWED_UDP_MSG_TYPES:
        return None
    return inner


# Main

def main():
    global _sync_server, _tunnel_url, _tunnel_status, _tunnel_error, _listen_along_enabled, _tunnel_starting
    global _custom_tunnel_enabled, _custom_tunnel_url, _custom_tunnel_token, _host_name, _listen_mode, _rtc_bitrate, _max_listeners
    _listen_along_enabled = False
    _tunnel_status = "off"
    _tunnel_error = None
    _listen_mode = "youtube"
    _rtc_bitrate = 128
    _max_listeners = DEFAULT_MAX_LISTENERS

    if not CLIENT_ID or CLIENT_ID == "YOUR_DISCORD_APPLICATION_ID_HERE":
        msg = (
            "client_id not set. Open bridge/config.json and replace "
            "YOUR_DISCORD_APPLICATION_ID_HERE with your Discord Application ID."
        )
        log.error(msg)
        send_message({"type": "ERROR", "message": msg})
        sys.exit(1)

    is_master = False
    udp_sock = None
    rpc = None
    stop_event = threading.Event()
    ipc_token = ""
    promote_lock = threading.Lock()
    slave_cb_ports: dict[int, float] = {}
    slave_cb_lock = threading.Lock()
    active_rtc_slave_port: int | None = None
    slave_cb_sock = None
    slave_cb_port = 0
    slave_was_playing = False
    slave_cache: dict = {
        "rpc_settings": None,
        "password": None,
        "tunnel_config": None,
        "host_name": None,
        "listen_mode": None,
        "listen_along": None,
        "last_update": None,
    }

    def build_status_payload(msg_type: str = "STATUS") -> dict:
        if not is_master:
            return {"type": msg_type, "master": False}
        return {
            "type": msg_type,
            "master": True,
            "discordConnected": bool(rpc.connected) if rpc else False,
            "tunnelStatus": _tunnel_status if _listen_along_enabled else "off",
            "tunnelUrl": _tunnel_url if _listen_along_enabled else None,
            "tunnelError": _tunnel_error if _listen_along_enabled else None,
            "listenerCount": _sync_server.listener_count if (_sync_server and _listen_along_enabled) else 0,
            "listenMode": _listen_mode,
            "rtcBitrate": _rtc_bitrate,
            "maxListeners": _sync_server.effective_max_listeners if _sync_server else _max_listeners,
        }

    def push_status():
        if not is_master:
            return
        try:
            send_message(build_status_payload("STATUS"))
        except Exception:
            pass

    def _relay_udp_to_slave_port(port_num: int, msg_obj: dict) -> bool:
        if not port_num or not ipc_token:
            return False
        payload = json.dumps({"token": ipc_token, "msg": msg_obj}, ensure_ascii=False).encode("utf-8")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.sendto(payload, ("127.0.0.1", port_num))
            return True
        except Exception:
            return False
        finally:
            s.close()

    def _relay_reaction_to_slaves(emoji: str):
        now_m = time.monotonic()
        with slave_cb_lock:
            stale = [p for p, ts in slave_cb_ports.items() if (now_m - ts) > 300.0]
            for p in stale:
                slave_cb_ports.pop(p, None)
            ports = list(slave_cb_ports.keys())
        if not ports or not ipc_token:
            return
        payload = json.dumps({"token": ipc_token, "msg": {"type": "REACTION", "emoji": emoji}}, ensure_ascii=False).encode("utf-8")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            for p in ports:
                try:
                    s.sendto(payload, ("127.0.0.1", p))
                except Exception:
                    pass
        finally:
            s.close()

    def _start_master_services(bound_sock: socket.socket, replay_cache: bool = False):
        nonlocal is_master, udp_sock, rpc, ipc_token, slave_cb_sock, slave_cb_port, active_rtc_slave_port
        global _sync_server
        udp_sock = bound_sock
        is_master = True
        if slave_cb_sock is not None:
            try:
                slave_cb_sock.close()
            except Exception:
                pass
            slave_cb_sock = None
            slave_cb_port = 0

        ipc_token = secrets.token_hex(32)
        _write_ipc_token(ipc_token)
        _sync_server = SyncServer(SYNC_PORT)
        if _host_name:
            _sync_server.host_name = _host_name
        _sync_server.listen_mode = _listen_mode
        _sync_server.rtc_bitrate = _rtc_bitrate
        _sync_server.max_listeners = _max_listeners
        _sync_server.start()
        rpc = DiscordRPC(CLIENT_ID)
        rpc.on_status_change = push_status

        def _on_listeners_changed(_count):
            push_status()
            if rpc and rpc.has_active_presence():
                rpc.update(broadcast=False)
        _sync_server.on_listeners_changed = _on_listeners_changed

        def _on_reaction(emoji: str):
            try:
                send_message({"type": "REACTION", "emoji": emoji})
            except Exception:
                pass
            _relay_reaction_to_slaves(emoji)
        _sync_server.on_reaction = _on_reaction

        def _on_host_rtc_msg(rtc_msg: dict):
            with slave_cb_lock:
                target_slave = active_rtc_slave_port if (active_rtc_slave_port in slave_cb_ports) else None
            if rtc_msg.get("type") == "RTC_RESET":
                try:
                    send_message(rtc_msg)
                except Exception:
                    pass
                with slave_cb_lock:
                    ports = list(slave_cb_ports.keys())
                for p in ports:
                    _relay_udp_to_slave_port(p, rtc_msg)
                return
            if target_slave is not None:
                _relay_udp_to_slave_port(target_slave, rtc_msg)
            else:
                try:
                    send_message(rtc_msg)
                except Exception:
                    pass
        _sync_server.on_host_rtc_msg = _on_host_rtc_msg

        def udp_listener():
            nonlocal active_rtc_slave_port
            while not stop_event.is_set():
                try:
                    data, addr = udp_sock.recvfrom(65535)
                    msg = _parse_verified_udp_packet(data, addr, ipc_token)
                    if msg is None:
                        log.warning(f"Ignored unauthenticated/invalid UDP packet from {addr}")
                        continue
                    rport = msg.get("replyPort")
                    if isinstance(rport, int) and 1024 <= rport <= 65535:
                        with slave_cb_lock:
                            slave_cb_ports[rport] = time.monotonic()
                            if msg.get("type") == "UPDATE" and not bool((msg.get("data") or {}).get("paused", False)):
                                active_rtc_slave_port = rport
                            elif msg.get("type") == "CLEAR" and active_rtc_slave_port == rport:
                                active_rtc_slave_port = None
                    if msg.get("type") == "GET_STATUS":
                        reply = json.dumps(build_status_payload("STATUS"), ensure_ascii=False).encode("utf-8")
                        try:
                            udp_sock.sendto(reply, addr)
                        except Exception:
                            pass
                        continue
                    handle_msg(msg, from_udp=True)
                except OSError:
                    if stop_event.is_set():
                        break
                except Exception as e:
                    log.error(f"UDP error: {e}")
        threading.Thread(target=udp_listener, daemon=True, name="UDP-Slave-Listener").start()

        def _discord_ipc_loop():
            if not rpc.connected:
                if rpc.connect():
                    rpc.update(broadcast=False)
                else:
                    push_status()
            while not stop_event.wait(12):
                if not rpc.connected:
                    log.info("Reconnect attempt...")
                    if rpc.connect():
                        rpc.update(broadcast=False)
                else:
                    rpc.check_paused_timeout()
        threading.Thread(target=_discord_ipc_loop, daemon=True, name="Discord-IPC").start()

        if replay_cache:
            log.info("Promoted from SLAVE to MASTER - replaying cached settings & state")
            if slave_cache["rpc_settings"] is not None:
                handle_msg(slave_cache["rpc_settings"])
            if slave_cache["password"] is not None:
                handle_msg(slave_cache["password"])
            if slave_cache["host_name"] is not None:
                handle_msg(slave_cache["host_name"])
            if slave_cache["listen_mode"] is not None:
                handle_msg(slave_cache["listen_mode"])
            if slave_cache["tunnel_config"] is not None:
                handle_msg(slave_cache["tunnel_config"])
            if slave_cache["listen_along"] is True:
                handle_msg({"type": "TUNNEL_ON"})
            elif slave_cache["listen_along"] is False:
                handle_msg({"type": "TUNNEL_OFF"})
            if slave_cache["last_update"] is not None:
                handle_msg({"type": "UPDATE", "data": slave_cache["last_update"]})
            push_status()

    def _try_promote_to_master() -> bool:
        """If the previous Master browser exited, bind SYNC_PORT and take over cleanly."""
        if is_master or stop_event.is_set():
            return False
        with promote_lock:
            if is_master or stop_event.is_set():
                return False
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.bind(("127.0.0.1", SYNC_PORT))
            except OSError:
                s.close()
                return False
            _start_master_services(s, replay_cache=True)
            return True

    def _start_slave_callback_listener():
        nonlocal slave_cb_sock, slave_cb_port
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.bind(("127.0.0.1", 0))
            slave_cb_sock = s
            slave_cb_port = s.getsockname()[1]
        except OSError:
            slave_cb_sock = None
            slave_cb_port = 0
            return

        def _cb_loop():
            while not is_master and not stop_event.is_set():
                try:
                    data, addr = s.recvfrom(32768)
                    tok = _read_ipc_token()
                    msg = _parse_verified_udp_packet(data, addr, tok)
                    if not msg:
                        continue
                    mt = msg.get("type")
                    if mt == "REACTION":
                        emoji = msg.get("emoji")
                        if emoji in ALLOWED_REACTIONS:
                            send_message({"type": "REACTION", "emoji": emoji})
                    elif mt in ("RTC_ASSIGN", "RTC_SIGNAL", "RTC_PEER_LEFT", "RTC_RESET"):
                        send_message(msg)
                except OSError:
                    break
                except Exception:
                    pass
        threading.Thread(target=_cb_loop, daemon=True, name="UDP-Slave-Callback").start()

    def query_master_status(msg_type: str = "STATUS") -> tuple[dict, bool]:
        fallback = {"type": msg_type, "master": False}
        try:
            tok = _read_ipc_token()
            if not tok:
                return fallback, False
            inner = {"type": "GET_STATUS"}
            if slave_cb_port:
                inner["replyPort"] = slave_cb_port
            envelope = {"token": tok, "msg": inner}
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.6)
            try:
                s.sendto(json.dumps(envelope).encode("utf-8"), ("127.0.0.1", SYNC_PORT))
                raw_reply, _ = s.recvfrom(8192)
                st = json.loads(raw_reply.decode("utf-8"))
                if isinstance(st, dict):
                    st["type"] = msg_type
                    st["master"] = False
                    return st, True
            finally:
                s.close()
        except Exception as e:
            log.debug(f"Could not query master status: {e}")
        return fallback, False

    def start_tunnel():
        global _tunnel_url, _tunnel_status, _tunnel_error, _tunnel_starting
        with _tunnel_lock:
            if _tunnel_starting or _tunnel_url or not _listen_along_enabled:
                return
            _tunnel_starting = True
            _tunnel_status = "starting"
            _tunnel_error = None
        push_status()
        try:
            if not _listen_along_enabled or _sync_server is None:
                _tunnel_status = "off"
                return
            actual_port = _sync_server.port
            if _custom_tunnel_enabled:
                log.info("Starting custom Cloudflare tunnel...")
                url = start_custom_cloudflare_tunnel(_custom_tunnel_token, _custom_tunnel_url)
            else:
                # Only probe saved tunnel_url.txt if a live cloudflared process is still running;
                # on fresh startup there is no live quick tunnel so probing wastes 1-6s on a dead URL.
                existing = (
                    load_saved_tunnel_url()
                    if (_cf_process is not None and _cf_process.poll() is None)
                    else None
                )
                if not _listen_along_enabled:
                    _tunnel_status = "off"
                    return
                if existing:
                    _tunnel_url = existing
                    _tunnel_status = "ready"
                    _tunnel_error = None
                    push_status()
                    if rpc:
                        rpc.update(broadcast=False)
                    return
                log.info(f"Starting new Cloudflare tunnel on port {actual_port}...")
                url = start_cloudflare_tunnel(actual_port)
            if not _listen_along_enabled:
                stop_cloudflare_tunnel()
                push_status()
                return
            _tunnel_url = url
            if _tunnel_url:
                _tunnel_status = "ready"
                _tunnel_error = None
                push_status()
                if rpc:
                    rpc.update(broadcast=False)
            else:
                _tunnel_status = "error"
                push_status()
                log.info("Cloudflare tunnel unavailable")
        finally:
            with _tunnel_lock:
                _tunnel_starting = False

    def handle_msg(msg, from_udp: bool = False):
        nonlocal active_rtc_slave_port
        global _listen_along_enabled, _tunnel_url
        global _custom_tunnel_enabled, _custom_tunnel_url, _custom_tunnel_token, _host_name, _listen_mode, _rtc_bitrate, _max_listeners
        mtype = msg.get("type")
        if mtype != "RTC_SIGNAL":
            log.info(f"Handling msg type={mtype}")
        if mtype == "UPDATE":
            if not from_udp and not bool((msg.get("data") or {}).get("paused", False)):
                with slave_cb_lock:
                    active_rtc_slave_port = None
            if rpc:
                rpc.update(msg.get("data", {}))
        elif mtype == "CLEAR":
            if rpc:
                rpc.clear()
        elif mtype == "TUNNEL_ON":
            _listen_along_enabled = True
            if is_master and not _tunnel_url and not _tunnel_starting:
                threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()
            if rpc:
                rpc.update()
        elif mtype == "TUNNEL_OFF":
            _listen_along_enabled = False
            stop_cloudflare_tunnel()
            push_status()
            if _sync_server is not None:
                _sync_server.reset_rtc()
                _sync_server.broadcast({"type": "CLEAR"})
            if rpc:
                rpc.update()
        elif mtype == "TUNNEL_RETRY":
            if is_master and _listen_along_enabled and not _tunnel_starting:
                stop_cloudflare_tunnel()
                threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel-Retry").start()
        elif mtype == "SET_PASSWORD":
            if _sync_server is not None:
                _sync_server.set_room_password(bool(msg.get("enabled")), msg.get("password") or "")
        elif mtype == "SET_HOST_NAME":
            _host_name = _clean_host_name(msg.get("hostName"))
            if _sync_server is not None:
                _sync_server.set_host_name(_host_name)
        elif mtype == "SET_LISTEN_MODE":
            new_mode = str(msg.get("mode") or _listen_mode or "youtube").lower()
            if new_mode not in _ALLOWED_LISTEN_MODES:
                new_mode = "youtube"
            new_br = _rtc_bitrate
            if "bitrate" in msg:
                try:
                    bi = int(msg.get("bitrate"))
                    if bi in _ALLOWED_RTC_BITRATES:
                        new_br = bi
                except (TypeError, ValueError):
                    pass
            new_max = _max_listeners
            if "maxListeners" in msg:
                try:
                    mi = int(msg.get("maxListeners"))
                    if mi >= 1:
                        cap = MAX_WEBRTC_LISTENERS if new_mode == "webrtc" else MAX_YT_SYNC_LISTENERS
                        new_max = min(cap, mi)
                except (TypeError, ValueError):
                    pass
            changed = (new_mode != _listen_mode) or (new_br != _rtc_bitrate) or (new_max != _max_listeners)
            _listen_mode = new_mode
            _rtc_bitrate = new_br
            _max_listeners = new_max
            if _sync_server is not None:
                _sync_server.set_listen_mode(_listen_mode, _rtc_bitrate, _max_listeners)
            if changed:
                push_status()
        elif mtype in ("RTC_SIGNAL", "RTC_HOST_UNAVAILABLE"):
            if _sync_server is not None:
                _sync_server.handle_host_rtc_msg(msg)
        elif mtype == "HOST_AD_STATE":
            if _sync_server is not None:
                _sync_server.set_host_ad_playing(bool(msg.get("adPlaying")))
        elif mtype == "SET_RPC_SETTINGS":
            changed = False
            for k in ("showSessionTimer", "showPaused", "showLyricsButton", "showPlaybackRate", "cleanTitles", "youtubeUseApp"):
                if k in msg:
                    v = bool(msg.get(k))
                    if _rpc_settings.get(k) != v:
                        _rpc_settings[k] = v
                        changed = True
            if "statusDisplayType" in msg:
                sd = str(msg.get("statusDisplayType") or "details").lower()
                if sd not in _ALLOWED_STATUS_DISPLAY:
                    sd = "details"
                if _rpc_settings.get("statusDisplayType") != sd:
                    _rpc_settings["statusDisplayType"] = sd
                    changed = True
            if "youtubeActivityType" in msg:
                ya = str(msg.get("youtubeActivityType") or "watching").lower()
                if ya not in _ALLOWED_YT_ACTIVITY:
                    ya = "watching"
                if _rpc_settings.get("youtubeActivityType") != ya:
                    _rpc_settings["youtubeActivityType"] = ya
                    changed = True
            if "ytmApp" in msg:
                ym = str(msg.get("ytmApp") or "ytmusic").lower()
                if ym not in _ALLOWED_YTM_APP:
                    ym = "ytmusic"
                if _rpc_settings.get("ytmApp") != ym:
                    _rpc_settings["ytmApp"] = ym
                    changed = True
            if changed and rpc:
                rpc.update(broadcast=False)
        elif mtype == "SET_TUNNEL_CONFIG":
            new_enabled = bool(msg.get("enabled"))
            new_url = _clean_custom_tunnel_url(msg.get("url")) or ""
            new_token = _clean_tunnel_token(msg.get("token"))
            changed = (
                new_enabled != _custom_tunnel_enabled
                or new_url != _custom_tunnel_url
                or new_token != _custom_tunnel_token
            )
            _custom_tunnel_enabled = new_enabled
            _custom_tunnel_url = new_url
            _custom_tunnel_token = new_token
            if changed and is_master and _listen_along_enabled:
                stop_cloudflare_tunnel()
                if rpc:
                    rpc.update(broadcast=False)
                def _restart_tunnel():
                    for _ in range(40):
                        if not _tunnel_starting:
                            break
                        time.sleep(0.05)
                    start_tunnel()
                threading.Thread(target=_restart_tunnel, daemon=True, name="CF-Tunnel-Restart").start()

    def forward_to_master(msg_obj):
        try:
            tok = _read_ipc_token()
            if tok:
                inner = dict(msg_obj)
                if slave_cb_port:
                    inner["replyPort"] = slave_cb_port
                envelope = {"token": tok, "msg": inner}
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.sendto(json.dumps(envelope).encode("utf-8"), ("127.0.0.1", SYNC_PORT))
                s.close()
        except Exception as e:
            log.error(f"Failed to forward msg: {e}")

    def shutdown(sig=None, frame=None):
        log.info("Shutting down...")
        stop_event.set()
        if is_master:
            stop_cloudflare_tunnel()
            try:
                if udp_sock:
                    udp_sock.close()
            except Exception:
                pass
            try:
                if rpc:
                    rpc.clear()
                    rpc.disconnect()
            except Exception:
                pass
        else:
            try:
                if slave_cb_sock:
                    slave_cb_sock.close()
            except Exception:
                pass
            if slave_was_playing:
                forward_to_master({"type": "CLEAR"})
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    # Determine initial Master/Slave via localhost UDP port bind
    init_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        init_sock.bind(("127.0.0.1", SYNC_PORT))
        log.info(f"Bridge starting as MASTER (client_id={CLIENT_ID})")
        _start_master_services(init_sock, replay_cache=False)
    except OSError:
        init_sock.close()
        log.info("Bridge starting as SLAVE (forwarding to Master)")
        _start_slave_callback_listener()

        def _slave_failover_monitor():
            while not is_master and not stop_event.wait(5):
                _, alive = query_master_status("STATUS")
                if not alive:
                    if _try_promote_to_master():
                        break
        threading.Thread(target=_slave_failover_monitor, daemon=True, name="Slave-Failover").start()

    ready_payload = {"type": "READY", "version": "1.5.2", "tunnelUrl": None, "master": is_master}
    if is_master:
        ready_payload.update({
            "discordConnected": None,  # _discord_ipc_loop checks immediately and pushes STATUS
            "tunnelStatus": "off",
            "tunnelError": None,
            "listenerCount": 0,
            "listenMode": _listen_mode,
            "rtcBitrate": _rtc_bitrate,
            "maxListeners": _sync_server.effective_max_listeners if _sync_server else _max_listeners,
        })
    else:
        st, _ = query_master_status("READY")
        for k in ("discordConnected", "tunnelStatus", "tunnelUrl", "tunnelError", "listenerCount", "listenMode", "rtcBitrate", "maxListeners"):
            if k in st:
                ready_payload[k] = st[k]
    send_message(ready_payload)

    while True:
        try:
            msg = read_message()
            if msg is None:
                log.info("stdin EOF - extension closed the port, exiting")
                shutdown()
                break

            log.info(f"Received msg type={msg.get('type')} from stdin")

            if msg.get("type") == "PING":
                if is_master:
                    pong = build_status_payload("PONG")
                else:
                    pong, alive = query_master_status("PONG")
                    if not alive and _try_promote_to_master():
                        pong = build_status_payload("PONG")
                send_message(pong)
                continue

            if is_master:
                handle_msg(msg)
                send_message({"type": "OK"})
            else:
                mtype = msg.get("type")
                if mtype == "UPDATE":
                    data = msg.get("data") or {}
                    slave_cache["last_update"] = data
                    slave_was_playing = not bool(data.get("paused", True))
                elif mtype == "CLEAR":
                    slave_cache["last_update"] = None
                    slave_was_playing = False
                elif mtype == "SET_RPC_SETTINGS":
                    slave_cache["rpc_settings"] = dict(msg)
                elif mtype == "SET_PASSWORD":
                    slave_cache["password"] = dict(msg)
                elif mtype == "SET_TUNNEL_CONFIG":
                    slave_cache["tunnel_config"] = dict(msg)
                elif mtype == "SET_HOST_NAME":
                    slave_cache["host_name"] = dict(msg)
                elif mtype == "SET_LISTEN_MODE":
                    slave_cache["listen_mode"] = dict(msg)
                elif mtype == "TUNNEL_ON":
                    slave_cache["listen_along"] = True
                elif mtype == "TUNNEL_OFF":
                    slave_cache["listen_along"] = False

                # If Master died just before this message arrived, promote immediately
                if not _try_promote_to_master():
                    forward_to_master(msg)
                else:
                    handle_msg(msg)
                send_message({"type": "OK"})

        except KeyboardInterrupt:
            shutdown()
            break
        except Exception as e:
            log.error(f"Main loop exception: {e}", exc_info=True)


if __name__ == "__main__":
    main()
