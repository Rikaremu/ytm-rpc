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
import os
import signal
import subprocess
import re
import asyncio
import socket
from urllib.parse import urlparse, parse_qs

# ── PyInstaller compatibility ─────────────────────────────────────────────────
# When compiled with --noconsole, PyInstaller sets sys.stdin/stdout to None.
# Re-open raw file descriptors so native messaging pipes still work.
if sys.stdin is None:
    sys.stdin = open(0, "rb", buffering=0)   # type: ignore[assignment]
if sys.stdout is None:
    sys.stdout = open(1, "wb", buffering=0)  # type: ignore[assignment]

_stdin_bin  = getattr(sys.stdin, "buffer", sys.stdin)
_stdout_bin = getattr(sys.stdout, "buffer", sys.stdout)

# _assets_dir: bundled read-only assets (when frozen)
# _dir:        persistent writable dir alongside the executable/script
if getattr(sys, "frozen", False):
    _dir        = os.path.dirname(sys.executable)
    _assets_dir = getattr(sys, "_MEIPASS", _dir)
else:
    _dir        = os.path.dirname(os.path.abspath(__file__))
    _assets_dir = _dir

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    filename=os.path.join(_dir, "ytm_bridge.log"),
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("ytm_bridge")

# ── Config ────────────────────────────────────────────────────────────────────

def load_config():
    path = os.path.join(_dir, "config.json")
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception as e:
        log.error(f"Failed to load config.json: {e}")
        return {}

cfg             = load_config()
CLIENT_ID       = str(cfg.get("client_id", "")).strip()
CLEAR_ON_PAUSE  = bool(cfg.get("clear_on_pause", False))
SYNC_PORT       = int(cfg.get("sync_port", 28452))
TUNNEL_URL_FILE   = os.path.join(_dir, "tunnel_url.txt")
SESSION_FILE      = os.path.join(_dir, "session.json")
SESSION_RESET_SEC = 300  # reset listened timer only after > 5 minutes paused/stopped

# ── Listener HTML page (served to friends) ────────────────────────────────────

LISTENER_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Listen Along</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0d0d0d;color:#e0e0e0;min-height:100vh;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;padding:16px;}
.card{width:360px;max-width:100%;background:#141414;border:1px solid #222;border-radius:16px;overflow:hidden;box-shadow:0 12px 48px rgba(0,0,0,.7);position:relative;transition:width .25s ease;}
.card.video-mode{width:min(860px,96vw);}
.art-wrap{position:relative;height:200px;background:#111;overflow:hidden}
.card.video-mode .art-wrap{display:none}
.yt-stage{position:absolute;left:-9999px;top:0;width:200px;height:112px;opacity:0;pointer-events:none;background:#000;}
.card.video-mode .yt-stage{position:relative;left:0;width:100%;aspect-ratio:16/9;height:auto;opacity:1;pointer-events:auto;}
.yt-stage iframe,#yt-player{width:100%;height:100%;border:0;display:block;}
#art{width:100%;height:100%;object-fit:cover;display:none}
.art-ph{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:64px;color:#1e1e1e}
.pulse-ring{position:absolute;inset:0;border:3px solid transparent;border-top-color:#ff3333;animation:spin 2.5s linear infinite;opacity:0;transition:opacity .4s;pointer-events:none;}
.pulse-ring.playing{opacity:1}
@keyframes spin{to{transform:rotate(360deg)}}
.body{padding:16px 18px 18px}
.conn{display:inline-block;font-size:10px;font-weight:700;letter-spacing:.6px;text-transform:uppercase;padding:3px 8px;border-radius:4px;margin-bottom:10px}
.conn.connected{background:#1a3320;color:#1db954}
.conn.connecting{background:#1f1f1f;color:#555}
.conn.error{background:#2a1111;color:#ed4245}
.song{font-size:17px;font-weight:700;color:#fff;line-height:1.3;margin-bottom:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.artist{font-size:12px;color:#999;margin-bottom:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.prog-bg{height:4px;border-radius:2px;background:#2a2a2a;margin-bottom:4px}
.prog-fill{height:100%;border-radius:2px;background:linear-gradient(90deg,#ff1a1a,#ff6b35);width:0;transition:width .25s linear}
.times{display:flex;justify-content:space-between;font-size:10px;color:#444;font-variant-numeric:tabular-nums}
.sync-status{font-size:11px;color:#444;text-align:center;margin-top:10px;padding-top:10px;border-top:1px solid #1e1e1e}
.sync-status.playing{color:#1db954}
.sync-status.paused{color:#888}
.dbg{font-size:10px;color:#555;text-align:center;margin-top:5px;font-variant-numeric:tabular-nums}
.drift-ok{color:#1db954}
.drift-warn{color:#e8a838}
.drift-bad{color:#ed4245}
.live-pill{color:#ff3333;font-weight:700;letter-spacing:.4px}
.prog-fill.live{width:100%!important;background:linear-gradient(90deg,#cc0000,#ff3333,#ff5252)}
.btn{display:block;margin-top:10px;padding:9px;border:none;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer;text-align:center;text-decoration:none;transition:background .15s}
.btn-red{background:#ff1a1a;color:#fff}
.btn-red:hover{background:#e00}
.btn-ghost{background:#1f1f1f;color:#ddd;border:1px solid #2d2d2d}
.btn-ghost:hover{background:#292929;color:#fff}
.btn-ghost.active{background:#2a1616;color:#ff6b6b;border-color:#4a2020}
.toolbar{display:flex;align-items:center;gap:8px;margin-top:10px;}
.toolbar .btn{margin-top:0;flex:1;padding:8px 10px;}
.vol-wrap{display:flex;align-items:center;gap:6px;background:#1b1b1b;border:1px solid #262626;border-radius:8px;padding:5px 9px;}
.vol-btn{background:none;border:none;color:#ccc;cursor:pointer;font-size:13px;line-height:1;padding:2px;}
.vol-btn:hover{color:#fff;}
.vol-slider{width:68px;accent-color:#ff2a2a;cursor:pointer;height:4px;}
.join-overlay{position:absolute;inset:0;background:rgba(13,13,13,.93);display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:24px;z-index:10;backdrop-filter:blur(4px);transition:opacity .3s;}
.join-overlay.hidden{opacity:0;pointer-events:none;}
.join-icon{font-size:44px;}
.join-song{font-size:15px;font-weight:700;color:#fff;text-align:center;line-height:1.3;max-width:280px;}
.join-artist{font-size:12px;color:#999;text-align:center;}
.join-btn{margin-top:6px;padding:13px 32px;background:#ff1a1a;color:#fff;border:none;border-radius:10px;font-size:15px;font-weight:800;cursor:pointer;letter-spacing:.3px;transition:background .15s;}
.join-btn:hover{background:#e00;}
.join-hint{font-size:10px;color:#555;text-align:center;}
</style>
</head>
<body>
<div class="card" id="card">
  <div class="join-overlay" id="join-overlay">
    <div class="join-icon">&#127925;</div>
    <div class="join-song" id="join-song">Waiting for stream&hellip;</div>
    <div class="join-artist" id="join-artist"></div>
    <button class="join-btn" onclick="joinStream()">&#9654;&nbsp;Join Stream</button>
    <div class="join-hint">Audio &amp; video start when you tap Join</div>
  </div>
  <div class="art-wrap">
    <img id="art" alt="">
    <div class="art-ph" id="art-ph">&#127925;</div>
    <div class="pulse-ring" id="pulse"></div>
  </div>
  <div class="yt-stage" id="yt-stage"><div id="yt-player"></div></div>
  <div class="body">
    <div class="conn connecting" id="conn">Connecting&hellip;</div>
    <div class="song" id="song">Waiting for host&hellip;</div>
    <div class="artist" id="artist">&mdash;</div>
    <div class="prog-bg"><div class="prog-fill" id="pfill"></div></div>
    <div class="times"><span id="tcur">0:00</span><span id="tdur">0:00</span></div>
    <div class="sync-status" id="sync">Tap Join Stream to listen</div>
    <div class="dbg" id="dbg">events: 0 &middot; drift: &mdash;</div>
    <div class="toolbar">
      <button id="mode-btn" class="btn btn-ghost" onclick="toggleVideoMode()" title="Switch between compact audio card and 16:9 video (also lets you Skip Ads)">&#128250; Watch Video</button>
      <div class="vol-wrap" title="Local volume">
        <button id="vol-btn" class="vol-btn" onclick="toggleMute()">&#128266;</button>
        <input id="vol-slider" class="vol-slider" type="range" min="0" max="100" value="100" oninput="onVolumeChange(this.value)">
      </div>
    </div>
    <a id="open-link" class="btn btn-red" href="https://music.youtube.com" target="_blank">Open in YouTube Music &#8599;</a>
  </div>
</div>
<script>
var player=null,playerReady=false,currentVid=null,pendingState=null,evtCount=0;
var localCur=0,localDur=0,localPaused=true,localLive=false,localSource='ytmusic',hostRate=1,localTs=performance.now(),joined=false;
var hostBehindLive=0,hostDvrWindow=0,liveEdgeBase=null,liveEdgeTs=0,liveCalibrated=false;
var pendingBufferSync=false,lastSeekAt=0,activeRate=1,embedFailed=false;
var videoMode=false,userModeChoice=null,savedVol=100,isMuted=false;
try{var sv=parseInt(localStorage.getItem('ytm_vol'),10);if(!isNaN(sv)&&sv>=0&&sv<=100)savedVol=sv;}catch(_){}
var SEEK_LEAD_SEC=0.25,SEEK_COOLDOWN_MS=4000,BIG_JUMP_SEC=6.0,BIG_JUMP_COOLDOWN_MS=1000,HARD_SEEK_SEC=2.2,BUFFER_SYNC_MIN_SEC=0.55;
var LIVE_EDGE_TOL_SEC=15;

function setVideoMode(on,fromUser){
  if(fromUser)userModeChoice=on?'video':'audio';
  videoMode=!!on;
  var card=qs('#card'),btn=qs('#mode-btn');
  if(card)card.className='card'+(videoMode?' video-mode':'');
  if(btn){
    btn.textContent=videoMode?'\ud83c\udfb5 Audio Only':'\ud83d\udcfa Watch Video';
    btn.className='btn btn-ghost'+(videoMode?' active':'');
  }
}

function toggleVideoMode(){
  setVideoMode(!videoMode,true);
}

function applyVolume(){
  var sl=qs('#vol-slider'),vb=qs('#vol-btn');
  if(sl)sl.value=isMuted?0:savedVol;
  if(vb)vb.textContent=(isMuted||savedVol===0)?'\ud83d\udd07':(savedVol<50?'\ud83d\udd09':'\ud83d\udd0a');
  if(player&&playerReady){
    try{
      if(isMuted||savedVol===0){player.mute();}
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
applyVolume();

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
  var t=localCur+((performance.now()-localTs)/1000)*hostRate;
  return localDur>0?Math.min(t,localDur):t;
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

function resolveTargetRate(desired){
  if(!player||!player.getAvailablePlaybackRates)return desired;
  var rates=player.getAvailablePlaybackRates()||[];
  if(!rates.length)return desired;
  var best=rates[0],bestDiff=Math.abs(rates[0]-desired);
  for(var i=1;i<rates.length;i++){
    var d=Math.abs(rates[i]-desired);
    if(d<bestDiff){bestDiff=d;best=rates[i];}
  }
  return best;
}

function findGentleRate(baseRate,behind){
  if(!player||!player.getAvailablePlaybackRates)return null;
  var rates=player.getAvailablePlaybackRates()||[];
  var best=null;
  for(var i=0;i<rates.length;i++){
    var r=rates[i];
    if(behind&&r>baseRate+0.005&&r<=baseRate+0.12){if(best===null||r<best)best=r;}
    if(!behind&&r<baseRate-0.005&&r>=baseRate-0.12){if(best===null||r>best)best=r;}
  }
  return best;
}

function setRateSafe(r){
  if(!player||!playerReady||!player.setPlaybackRate)return;
  if(Math.abs(activeRate-r)>0.001){
    try{player.setPlaybackRate(r);activeRate=r;}catch(_){}
  }
}

function syncStatusText(){
  if(localPaused)return '\u23f8 Host paused';
  var rn=hostRate!==1?' ('+hostRate+'x)':'';
  if(localLive){
    var b=getHostBehindLive();
    if(b>=LIVE_EDGE_TOL_SEC)return '\u25b6 Live DVR (-'+fmt(b)+' behind)'+rn;
    return '\ud83d\udd34 Listening LIVE'+rn;
  }
  return '\u25b6 Listening along in sync'+rn;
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
  if(!joined||!playerReady||embedFailed||!currentVid||localPaused){
    dbg.textContent=base+'drift: '+(localPaused&&currentVid?'paused':'\u2014');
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
  var rateNote=activeRate!==1?' ('+activeRate+'x)':'';
  if(localLive){
    var b=getHostBehindLive();
    if(!liveCalibrated||b<LIVE_EDGE_TOL_SEC){
      dbg.textContent=base+'LIVE'+rateNote;
      dbg.className='dbg live-pill';
      return;
    }
    var targetPos=Math.max(0,getLiveEdge()-b);
    var dvrDrift=(player.getCurrentTime?player.getCurrentTime():targetPos)-targetPos;
    var absDvr=Math.abs(dvrDrift);
    dbg.textContent=base+'drift: '+(dvrDrift>=0?'+':'-')+absDvr.toFixed(2)+'s (DVR)'+rateNote;
    dbg.className='dbg '+(absDvr<=1.5?'drift-ok':(absDvr<=4.0?'drift-warn':'drift-bad'));
    return;
  }
  if(!player.getCurrentTime){dbg.textContent=base+'drift: \u2014';return;}
  var drift=player.getCurrentTime()-getHostTime(); // negative = behind host, positive = ahead
  var absD=Math.abs(drift);
  var sign=drift>=0?'+':'-';
  dbg.textContent=base+'drift: '+sign+absD.toFixed(2)+'s'+rateNote;
  dbg.className='dbg '+(absD<=0.6?'drift-ok':(absD<=2.2?'drift-warn':'drift-bad'));
}

function syncDriftNow(){
  if(!joined||!playerReady||embedFailed||!currentVid)return;
  var st=player.getPlayerState?player.getPlayerState():-1;
  // Strictly host-controlled: if a viewer accidentally pauses/plays inside the video player, pull them back!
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
    // Keep live-edge tolerance looser (15s) so normal broadcast latency never stutters;
    // when rewound in DVR (behind >= 15s), sync tightly within 3s and snap instantly on big jumps!
    var thresh=behind>=LIVE_EDGE_TOL_SEC?3.0:LIVE_EDGE_TOL_SEC;
    var cd=absLD>BIG_JUMP_SEC?BIG_JUMP_COOLDOWN_MS:SEEK_COOLDOWN_MS;
    if(absLD>thresh&&(now-lastSeekAt)>cd){
      lastSeekAt=now;
      var seekDest=behind<LIVE_EDGE_TOL_SEC?edge:Math.max(0,targetPos+SEEK_LEAD_SEC*hostRate);
      try{player.seekTo(seekDest,true);}catch(_){}
    }
    return;
  }

  var hostT=getHostTime();
  var playT=player.getCurrentTime?player.getCurrentTime():0;
  var drift=playT-hostT; // negative = behind host
  var absD=Math.abs(drift);

  // Within tolerance — match host's playback speed
  if(absD<0.3){
    setRateSafe(baseRate);
    return;
  }

  // Try subtle playback rate nudge relative to host's rate if YouTube exposes one
  if(absD>=0.65&&absD<=3.0){
    var gentle=findGentleRate(baseRate,drift<0);
    if(gentle!==null){
      setRateSafe(gentle);
      return;
    }
  }

  // Hard seek fallback when drift exceeds threshold (big host jumps >6s bypass the 4s cooldown)
  var cooldown=absD>BIG_JUMP_SEC?BIG_JUMP_COOLDOWN_MS:SEEK_COOLDOWN_MS;
  if(absD>HARD_SEEK_SEC&&(now-lastSeekAt)>cooldown){
    setRateSafe(baseRate);
    lastSeekAt=now;
    var target=Math.min(hostT+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:hostT+SEEK_LEAD_SEC*hostRate);
    try{player.seekTo(target,true);}catch(_){}
  }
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
          // Compensate for initial YouTube iframe buffering the exact instant audio begins playing
          if(pendingBufferSync){
            pendingBufferSync=false;
            var hostT=getHostTime();
            var playT=player.getCurrentTime?player.getCurrentTime():0;
            if(Math.abs(hostT-playT)>BUFFER_SYNC_MIN_SEC){
              lastSeekAt=performance.now();
              var target=Math.min(hostT+SEEK_LEAD_SEC*hostRate,localDur>0?localDur:hostT+SEEK_LEAD_SEC*hostRate);
              try{player.seekTo(target,true);}catch(_){}
            }
          }
        }
      },
      onError:function(){
        embedFailed=true;
        pendingBufferSync=false;
        qs('#sync').textContent='\u26a0\ufe0f Audio unavailable \u2014 track is restricted. Progress still syncs!';
        qs('#sync').className='sync-status paused';
      }
    }
  });
};

function joinStream(){
  joined=true;
  qs('#join-overlay').classList.add('hidden');
  if(userModeChoice===null)setVideoMode(localSource==='youtube',false);
  applyVolume();
  qs('#sync').textContent=syncStatusText();
  qs('#sync').className='sync-status '+(localPaused?'paused':'playing');
  if(pendingState){applyState(pendingState);pendingState=null;}
}

function updateUI(state){
  var title=state.title||'\u2014',artist=state.artist||'',album=state.album||'';
  localLive=!!state.isLive;
  localSource=state.source||'ytmusic';
  hostRate=Number(state.playbackRate)||1;
  hostBehindLive=localLive?(Number(state.behindLive)||0):0;
  hostDvrWindow=localLive?(Number(state.dvrWindow)||0):0;
  localCur=localLive?0:(Number(state.currentTime)||0);
  localDur=localLive?0:(Number(state.duration)||0);
  localPaused=!!state.paused;
  localTs=performance.now();
  if(userModeChoice===null&&joined)setVideoMode(localSource==='youtube',false);
  qs('#join-song').textContent=title;
  qs('#join-artist').textContent=artist?(artist+(album?' \u00b7 '+album:'')):'';
  qs('#song').textContent=title;
  qs('#artist').textContent=artist?'by '+artist+(album?' \u00b7 on '+album:''):'\u2014';
  renderLiveProgress();
  qs('#pulse').className='pulse-ring'+(localPaused||!joined?'':' playing');
  var ol=qs('#open-link');
  if(state.songUrl)ol.href=state.songUrl;
  ol.textContent=(localSource==='youtube'?'Open in YouTube \u2197':'Open in YouTube Music \u2197');
  var a=qs('#art');
  if(state.artworkUrl){a.src=state.artworkUrl;a.style.display='block';qs('#art-ph').style.display='none';}
  else{a.style.display='none';qs('#art-ph').style.display='flex';}
}

function applyState(state){
  updateUI(state);
  if(!joined||!playerReady){pendingState=state;return;}
  var vid=state.videoId,paused=!!state.paused;
  if(!vid)return;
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
      else player.loadVideoById(vid); // lands at live edge -> calibrates -> seeks back if DVR rewound!
    } else {
      var startAt=getHostTime();
      if(paused){
        pendingBufferSync=false;
        player.cueVideoById({videoId:vid,startSeconds:startAt});
      } else {
        pendingBufferSync=true;
        lastSeekAt=performance.now();
        player.loadVideoById({videoId:vid,startSeconds:startAt});
      }
    }
    setRateSafe(targetRate);
  } else if(!embedFailed){
    var st=player.getPlayerState?player.getPlayerState():-1;
    if(paused&&st===YT.PlayerState.PLAYING){
      player.pauseVideo();
    } else if(!paused&&st!==YT.PlayerState.PLAYING&&st!==YT.PlayerState.BUFFERING){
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

var lastDbgAt=0,lastSyncAt=0;
(function tick(now){
  if(localLive){
    renderLiveProgress();
  } else {
    var t=getHostTime();
    qs('#pfill').style.width=(localDur>0?Math.min(100,t/localDur*100):0)+'%';
    qs('#tcur').textContent=fmt(t);
  }
  if(now-lastDbgAt>=250){lastDbgAt=now;updateDebugReadout();}
  if(now-lastSyncAt>=1000){lastSyncAt=now;syncDriftNow();}
  requestAnimationFrame(tick);
})(0);

var connEl=qs('#conn'),ws=null;
function connect(){
  var proto=location.protocol==='https:'?'wss:':'ws:';
  ws=new WebSocket(proto+'//'+location.host+'/ws');
  ws.onopen=function(){connEl.textContent='Connected';connEl.className='conn connected';};
  ws.onmessage=function(e){
    var state;try{state=JSON.parse(e.data);}catch(_){return;}
    evtCount++;updateDebugReadout();
    if(state.type==='CLEAR'){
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
      qs('#song').textContent='Host stopped playing';qs('#artist').textContent='\u2014';
      qs('#join-song').textContent='Waiting for stream\u2026';qs('#join-artist').textContent='';
      qs('#sync').textContent=joined?'Host stopped':'Tap Join Stream to listen';
      qs('#sync').className='sync-status paused';qs('#pulse').className='pulse-ring';
      if(player&&playerReady&&joined)try{player.stopVideo();}catch(_){}
      return;
    }
    if(state.type==='STATE')applyState(state);
  };
  ws.onerror=function(){};
  ws.onclose=function(){connEl.textContent='Reconnecting\u2026';connEl.className='conn error';setTimeout(connect,2000);};
}
connect();
</script>
</body>
</html>"""

# ── Native messaging I/O ──────────────────────────────────────────────────────

def read_message():
    raw = _stdin_bin.read(4)
    if not raw or len(raw) < 4:
        return None
    n = struct.unpack("<I", raw)[0]
    if n == 0:
        return None
    raw = _stdin_bin.read(n)
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def send_message(obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    _stdout_bin.write(struct.pack("<I", len(data)))
    _stdout_bin.write(data)
    _stdout_bin.flush()

# ── URL helpers ───────────────────────────────────────────────────────────────

def _clean_ytm_url(url: str) -> str:
    """Strip &list=, &index=, &queue= etc. — keep only ?v=VIDEO_ID."""
    try:
        parsed = urlparse(url)
        if "youtube" in parsed.netloc:
            v = parse_qs(parsed.query).get("v", [None])[0]
            if v:
                return f"https://music.youtube.com/watch?v={v}"
    except Exception:
        pass
    return url if url.startswith("http") else "https://music.youtube.com"


def _extract_video_id(url: str) -> str | None:
    """Get the bare video ID from a YouTube Music URL."""
    try:
        v = parse_qs(urlparse(url).query).get("v", [None])[0]
        return v
    except Exception:
        return None

# ── WebSocket + HTTP Sync Server ──────────────────────────────────────────────

class SyncServer:
    """WebSocket + HTTP server on a single port.
    HTTP GET /  -> serves the listener page.
    WS  GET /ws -> real-time state push to all connected clients.
    """

    def __init__(self, port: int = 28452):
        self.port = port
        self._clients: set = set()
        self._clients_lock = threading.Lock()
        self.current_state: dict | None = None
        self._state_mono: float = 0.0
        self._loop: asyncio.AbstractEventLoop | None = None
        self.on_listeners_changed = None
        self._notify_timer: threading.Timer | None = None

    @property
    def listener_count(self) -> int:
        with self._clients_lock:
            return len(self._clients)

    def _schedule_listener_notify(self):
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
        st = self.current_state
        if not st or st.get("type") != "STATE":
            return st
        snap = dict(st)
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

    # ── Thread-safe broadcast (called from main thread) ──────────────────────

    def broadcast(self, state: dict):
        self.current_state = state
        self._state_mono = time.monotonic()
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

    # ── WebSocket handler ────────────────────────────────────────────────────

    async def _ws_handler(self, websocket):
        peer = str(websocket.remote_address)
        with self._clients_lock:
            self._clients.add(websocket)
            count = len(self._clients)
        log.info(f"WS client connected: {peer} — {count} total")
        self._schedule_listener_notify()
        try:
            snap = self._live_snapshot()
            if snap:
                await websocket.send(json.dumps(snap, ensure_ascii=False))
            async for _ in websocket:
                pass
        except Exception:
            pass
        finally:
            with self._clients_lock:
                self._clients.discard(websocket)
                count = len(self._clients)
            log.info(f"WS client disconnected: {peer} — {count} remaining")
            self._schedule_listener_notify()

    # ── HTTP request handler ─────────────────────────────────────────────────

    def _process_request(self, connection, request):
        from http import HTTPStatus
        from websockets.http11 import Response
        from websockets.datastructures import Headers

        path = request.path.split("?")[0]
        if path == "/ws":
            return None  # let WebSocket upgrade proceed

        if path == "/state":
            snap = self._live_snapshot() or {"type": "CLEAR"}
            body = json.dumps(snap, ensure_ascii=False).encode("utf-8")
            headers = Headers([
                ("Content-Type",                "application/json; charset=utf-8"),
                ("Content-Length",              str(len(body))),
                ("Cache-Control",               "no-store"),
                ("Access-Control-Allow-Origin", "*"),
            ])
            return Response(HTTPStatus.OK, "OK", headers, body)

        # Serve the listener HTML page for all other paths
        body = LISTENER_HTML.encode("utf-8")
        headers = Headers([
            ("Content-Type",                 "text/html; charset=utf-8"),
            ("Content-Length",               str(len(body))),
            ("Cache-Control",                "no-store"),
            ("Access-Control-Allow-Origin",  "*"),
            ("Access-Control-Allow-Methods", "GET, OPTIONS"),
            ("Accept-Ranges",                "none"),
        ])
        return Response(HTTPStatus.OK, "OK", headers, body)

    # ── Start ────────────────────────────────────────────────────────────────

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

        # If the preferred port is taken by another bridge instance, grab any free port
        port = self.port
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
        except OSError:
            sock.bind(("0.0.0.0", 0))
            port = sock.getsockname()[1]
            log.warning(f"Port {self.port} busy, using {port} instead")
            self.port = port
        sock.close()

        try:
            async with ws_serve(
                self._ws_handler,
                "0.0.0.0",
                port,
                process_request=self._process_request,
            ):
                log.info(f"WS+HTTP server started on port {port}")
                await asyncio.Future()
        except Exception as e:
            log.error(f"WS server failed: {e}")

# ── Cloudflare Quick Tunnel ───────────────────────────────────────────────────

_cf_process = None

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


def start_cloudflare_tunnel(port: int) -> str | None:
    """
    Start a Cloudflare Quick Tunnel (no account/token needed).
    Returns the public https URL or None if cloudflared is unavailable.
    """
    global _cf_process
    cf = _find_cloudflared()
    if not cf or not os.path.exists(cf):
        log.warning("cloudflared not found — listen-along tunnel unavailable")
        return None

    try:
        if _cf_process is not None:
            try:
                _cf_process.kill()
            except Exception:
                pass
            _cf_process = None

        proc = subprocess.Popen(
            [cf, "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
            stdin=subprocess.DEVNULL,   # CRITICAL: do not inherit native messaging pipe
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        _cf_process = proc

        url_pat = re.compile(r"https://[a-z0-9\-]+\.trycloudflare\.com")
        deadline = time.time() + 40
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            if "429" in line or "Too Many Requests" in line:
                log.warning("Cloudflare Quick Tunnel rate-limited (429) — try again in a few minutes")
                break
            m = url_pat.search(line)
            if m:
                url = m.group(0)
                if not _is_valid_tunnel_url(url):
                    continue
                log.info(f"Cloudflare tunnel: {url}")
                save_tunnel_url(url)
                threading.Thread(
                    target=lambda: [proc.stdout.readline() for _ in iter(lambda: proc.poll() is not None, True)],
                    daemon=True,
                ).start()
                return url
        log.warning("cloudflared started but URL not found in output")
        return None
    except Exception as e:
        log.error(f"cloudflared tunnel failed: {e}")
        return None


def _check_url_alive(url: str) -> bool:
    """Quick HTTP check — does the tunnel URL still respond?"""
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

# ── Discord RPC manager ───────────────────────────────────────────────────────

_sync_server: SyncServer | None = None
_tunnel_url: str | None = None
_listen_along_enabled: bool = True


def _format_listened(sec: float) -> str:
    mins = int(max(0.0, sec) // 60)
    if mins < 1:
        return "<1m"
    if mins < 60:
        return f"{mins}m"
    h, m = divmod(mins, 60)
    return f"{h}h {m}m" if m else f"{h}h"


class DiscordRPC:
    def __init__(self, client_id: str):
        self.client_id = client_id
        self.rpc = None
        self.connected = False
        self._lock = threading.Lock()
        self._last_data = {}
        self._listened_seconds: float = 0.0
        self._playing_since: float | None = None
        self._stopped_at: float | None = None
        self._last_save_mono: float = 0.0
        self._has_active_presence: bool = False
        self._live_vid: str | None = None
        self._live_started_at: float | None = None
        self._live_edge_base: float | None = None
        self._live_edge_mono: float = 0.0
        self._live_cache: dict[str, bool] = {}
        self._live_checking: set[str] = set()
        self._live_cache_lock = threading.Lock()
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
                    html = r.read().decode("utf-8", "ignore")
                found = '"isLiveNow":true' in html
            except Exception as e:
                log.debug(f"YouTube live check failed for {vid}: {e}")
            finally:
                with self._live_cache_lock:
                    self._live_checking.discard(vid)
                    self._live_cache[vid] = found
            if found:
                log.info(f"Detected live broadcast via YouTube metadata: {vid}")
                cur_vid = self._last_data.get("videoId") or _extract_video_id(self._last_data.get("songUrl", ""))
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

    def connect(self) -> bool:
        try:
            from pypresence import Presence
            rpc = Presence(self.client_id)
            rpc.connect()
            self.rpc = rpc
            self.connected = True
            log.info("Connected to Discord RPC")
            return True
        except Exception as e:
            log.warning(f"Discord connect failed: {e}")
            self.rpc = None
            self.connected = False
            return False

    def disconnect(self):
        try:
            if self.rpc:
                self.rpc.close()
        except Exception:
            pass
        self.rpc = None
        self.connected = False

    def _ensure(self) -> bool:
        if self.connected and self.rpc:
            return True
        return self.connect()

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
            self.connected = False

    def update(self, data: dict | None = None, broadcast: bool = True):
        with self._lock:
            if data is not None:
                self._last_data = data
            else:
                data = self._last_data
                if not data:
                    return

            title       = (data.get("title")  or "Unknown Song")[:128]
            artist      = (data.get("artist") or "")[:128]
            album       = (data.get("album")  or "")[:128]
            artwork     = data.get("artworkUrl") or None
            song_url    = data.get("songUrl") or "https://music.youtube.com"
            vid         = data.get("videoId") or _extract_video_id(song_url)
            source      = data.get("source") or ("youtube" if "www.youtube.com" in song_url else "ytmusic")
            if vid:
                base_host = "https://www.youtube.com" if source == "youtube" else "https://music.youtube.com"
                clean_url = f"{base_host}/watch?v={vid}"
            else:
                clean_url = _clean_ytm_url(song_url)
            self._ensure_live_check(vid)
            is_live     = bool(data.get("isLive", False)) or self._is_cached_live(vid)
            raw_cur     = float(data.get("currentTime", 0) or 0)
            exp_behind  = data.get("explicitBehindLive")
            exp_behind_f = float(exp_behind) if exp_behind is not None else None
            rate        = float(data.get("playbackRate", 1.0) or 1.0)
            if rate <= 0 or rate > 4:
                rate = 1.0
            paused      = bool(data.get("paused", False))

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
                cur_float   = raw_cur
                dur         = int(float(data.get("duration", 0) or 0))
            cur_int     = int(cur_float)

            self._sync_listened_clock(paused)

            # Broadcast high-precision float currentTime, playbackRate & live/DVR state
            # (even when paused so listeners stay connected and see "Host paused")
            if broadcast and _sync_server is not None and _listen_along_enabled:
                _sync_server.broadcast({
                    "type":         "STATE",
                    "videoId":      vid,
                    "title":        title,
                    "artist":       artist,
                    "album":        album,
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
                })

            # Spotify-style pause: hide Discord card while paused (keeps listened
            # time saved for 5 minutes and keeps Listen Along listeners connected)
            if paused:
                self._clear_discord_only()
                return

            if not self._ensure():
                return

            try:
                from pypresence import ActivityType

                now   = time.time()
                start = None
                end   = None
                if is_live:
                    # Livestreams have no end time — show clean elapsed time since tuning in
                    start = int(self._live_started_at or now)
                else:
                    if dur > 0:
                        start = int(now - cur_float)
                        end   = int(now - cur_float + dur)

                large_image  = artwork if artwork else "ytmusic_logo"
                listened_str = _format_listened(self._current_listened_seconds())
                has_album    = bool(album) and album.strip().lower() != title.strip().lower()

                state_parts = []
                if is_live:
                    if behind_live >= 20:
                        state_parts.append(f"\u23ea -{_format_listened(behind_live)} LIVE")
                    else:
                        state_parts.append("\U0001f534 LIVE")
                state_parts.append(f"by {artist}" if artist else "YouTube Music")
                if abs(rate - 1.0) >= 0.01:
                    state_parts.append(f"{rate:g}x")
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

                kwargs = dict(
                    details       = title[:128].ljust(2),
                    state         = state_str[:128].ljust(2),
                    large_image   = large_image,
                    activity_type = ActivityType.LISTENING,
                    buttons       = buttons,
                )
                if has_album:
                    kwargs["large_text"] = album[:128].ljust(2)
                if start:
                    kwargs["start"] = start
                if end:
                    kwargs["end"] = end

                self.rpc.update(**kwargs)
                self._has_active_presence = True
                if broadcast:
                    log.info(
                        f"Updated: {title} \u2014 {artist} paused={paused} live={is_live} "
                        f"behind={int(behind_live)}s rate={rate:g}x cur={cur_int}s dur={dur}s "
                        f"listeners={listeners} (ListenAlong: {_listen_along_enabled})"
                    )

            except Exception as e:
                log.error(f"RPC update failed: {e}")
                self.connected = False

    def clear(self):
        with self._lock:
            self._do_clear()

    def _do_clear(self):
        self._sync_listened_clock(paused=True)
        if _sync_server is not None:
            _sync_server.broadcast({"type": "CLEAR"})
        self._clear_discord_only()

# ── Reconnect loop ────────────────────────────────────────────────────────────

def reconnect_loop(rpc: DiscordRPC, stop: threading.Event):
    while not stop.wait(12):
        if not rpc.connected:
            log.info("Reconnect attempt\u2026")
            rpc.connect()

# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global _sync_server, _tunnel_url, _listen_along_enabled
    _listen_along_enabled = True

    if not CLIENT_ID or CLIENT_ID == "YOUR_DISCORD_APPLICATION_ID_HERE":
        msg = (
            "client_id not set! Open bridge/config.json and replace "
            "YOUR_DISCORD_APPLICATION_ID_HERE with your Discord Application ID."
        )
        log.error(msg)
        send_message({"type": "ERROR", "message": msg})
        sys.exit(1)

    # Check Master/Slave via UDP bind
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    is_master = False
    try:
        udp_sock.bind(("127.0.0.1", SYNC_PORT))
        is_master = True
    except OSError:
        is_master = False
        udp_sock.close()

    # Start sync server (WS+HTTP)
    _sync_server = SyncServer(SYNC_PORT)
    _sync_server.start()

    rpc = None
    stop_event = threading.Event()
    if is_master:
        log.info(f"Bridge starting as MASTER \u2014 client_id={CLIENT_ID}")
        rpc = DiscordRPC(CLIENT_ID)
        rpc.connect()

        threading.Thread(target=reconnect_loop, args=(rpc, stop_event), daemon=True).start()

        def _on_listeners_changed(_count):
            if rpc and rpc.has_active_presence():
                rpc.update(broadcast=False)
        _sync_server.on_listeners_changed = _on_listeners_changed

        def udp_listener():
            while True:
                try:
                    data, _ = udp_sock.recvfrom(65535)
                    msg = json.loads(data.decode("utf-8"))
                    handle_msg(msg)
                except Exception as e:
                    log.error(f"UDP error: {e}")
        threading.Thread(target=udp_listener, daemon=True, name="UDP-Slave-Listener").start()
    else:
        log.info("Bridge starting as SLAVE \u2014 forwarding to Master")

    send_message({"type": "READY", "version": "1.2", "tunnelUrl": None, "master": is_master})

    def start_tunnel():
        global _tunnel_url
        time.sleep(1)
        actual_port = _sync_server.port
        existing = load_saved_tunnel_url()
        if existing:
            _tunnel_url = existing
            return
        log.info(f"Starting new Cloudflare tunnel on port {actual_port}\u2026")
        _tunnel_url = start_cloudflare_tunnel(actual_port)
        if not _tunnel_url:
            log.info("Cloudflare tunnel unavailable")

    if is_master:
        threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()

    def shutdown(sig=None, frame=None):
        log.info("Shutting down\u2026")
        if is_master:
            stop_event.set()
            try:
                if _cf_process is not None:
                    _cf_process.kill()
            except Exception:
                pass
            try:
                if rpc:
                    rpc.clear()
                    rpc.disconnect()
            except Exception:
                pass
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    def handle_msg(msg):
        global _listen_along_enabled, _tunnel_url
        mtype = msg.get("type")
        log.info(f"Handling msg type={mtype}")
        if mtype == "UPDATE":
            if rpc:
                rpc.update(msg.get("data", {}))
        elif mtype == "CLEAR":
            if rpc:
                rpc.clear()
        elif mtype == "TUNNEL_ON":
            _listen_along_enabled = True
            if is_master and not _tunnel_url:
                threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()
            if rpc:
                rpc.update()
        elif mtype == "TUNNEL_OFF":
            _listen_along_enabled = False
            if _sync_server is not None:
                _sync_server.broadcast({"type": "CLEAR"})
            if rpc:
                rpc.update()

    while True:
        try:
            msg = read_message()
            if msg is None:
                log.info("stdin EOF \u2014 extension closed the port, exiting")
                shutdown()
                break

            log.info(f"Received msg type={msg.get('type')} from stdin")

            if msg.get("type") == "PING":
                send_message({"type": "PONG", "tunnelUrl": _tunnel_url if is_master else "forwarded"})
                continue

            if is_master:
                handle_msg(msg)
                send_message({"type": "OK"})
            else:
                try:
                    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    s.sendto(json.dumps(msg).encode("utf-8"), ("127.0.0.1", SYNC_PORT))
                    s.close()
                except Exception as e:
                    log.error(f"Failed to forward msg: {e}")
                send_message({"type": "OK"})

        except KeyboardInterrupt:
            shutdown()
            break
        except Exception as e:
            log.error(f"Main loop exception: {e}", exc_info=True)


if __name__ == "__main__":
    main()
