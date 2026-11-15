#!/usr/bin/env python3
"""
YouTube Music -> Discord Rich Presence Bridge
Native Messaging Host for Firefox extension ytm-rpc@rika

Protocol: Firefox native messaging = 4-byte little-endian length prefix + UTF-8 JSON

Extras:
- SSE server on port 28452 for real-time listen-along
- Cloudflare Quick Tunnel (no account needed) for public access
"""

import sys
import json
import struct
import time
import threading
import logging
import os
import signal
import queue
import subprocess
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ── Logging ───────────────────────────────────────────────────────────────────

if getattr(sys, 'frozen', False):
    _dir = os.path.dirname(sys.executable)
else:
    _dir = os.path.dirname(os.path.abspath(__file__))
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

cfg            = load_config()
CLIENT_ID      = str(cfg.get("client_id", "")).strip()
CLEAR_ON_PAUSE = bool(cfg.get("clear_on_pause", False))
SYNC_PORT      = int(cfg.get("sync_port", 28452))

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
.card{width:360px;max-width:100%;background:#141414;border:1px solid #222;border-radius:16px;overflow:hidden;box-shadow:0 12px 48px rgba(0,0,0,.7);position:relative;}
.art-wrap{position:relative;height:200px;background:#111;overflow:hidden}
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
.prog-fill{height:100%;border-radius:2px;background:linear-gradient(90deg,#ff1a1a,#ff6b35);width:0;transition:width .5s linear}
.times{display:flex;justify-content:space-between;font-size:10px;color:#444;font-variant-numeric:tabular-nums}
.sync-status{font-size:11px;color:#444;text-align:center;margin-top:10px;padding-top:10px;border-top:1px solid #1e1e1e}
.sync-status.playing{color:#1db954}
.sync-status.paused{color:#888}
.dbg{font-size:9px;color:#2a2a2a;text-align:center;margin-top:5px}
.btn{display:block;margin-top:10px;padding:9px;border:none;border-radius:8px;font-size:12px;font-weight:700;cursor:pointer;text-align:center;text-decoration:none;transition:background .15s}
.btn-red{background:#ff1a1a;color:#fff}
.btn-red:hover{background:#e00}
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
<div class="card">
  <div class="join-overlay" id="join-overlay">
    <div class="join-icon">&#127925;</div>
    <div class="join-song" id="join-song">Waiting for stream&hellip;</div>
    <div class="join-artist" id="join-artist"></div>
    <button class="join-btn" onclick="joinStream()">&#9654;&nbsp;Join Stream</button>
    <div class="join-hint">Audio starts when you tap Join</div>
  </div>
  <div class="art-wrap">
    <img id="art" alt="">
    <div class="art-ph" id="art-ph">&#127925;</div>
    <div class="pulse-ring" id="pulse"></div>
  </div>
  <div class="body">
    <div class="conn connecting" id="conn">Connecting&hellip;</div>
    <div class="song" id="song">Waiting for host&hellip;</div>
    <div class="artist" id="artist">&mdash;</div>
    <div class="prog-bg"><div class="prog-fill" id="pfill"></div></div>
    <div class="times"><span id="tcur">0:00</span><span id="tdur">0:00</span></div>
    <div class="sync-status" id="sync">Tap Join Stream to listen</div>
    <div class="dbg" id="dbg">events: 0</div>
    <a id="open-link" class="btn btn-red" href="https://music.youtube.com" target="_blank">Open in YouTube Music &#8599;</a>
  </div>
</div>
<div id="yt-player" style="position:fixed;top:-200px;left:-200px;width:160px;height:90px;opacity:0;pointer-events:none"></div>
<script>
var player=null,playerReady=false,currentVid=null,pendingState=null,evtCount=0;
var localCur=0,localDur=0,localPaused=true,localTs=Date.now(),joined=false;
function fmt(s){s=Math.max(0,Math.floor(s||0));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');}
function qs(s){return document.querySelector(s);}

var ytTag=document.createElement('script');ytTag.src='https://www.youtube.com/iframe_api';document.head.appendChild(ytTag);
window.onYouTubeIframeAPIReady=function(){
  player=new YT.Player('yt-player',{width:'160',height:'90',
    playerVars:{autoplay:0,controls:0,playsinline:1,origin:'https://www.youtube.com'},
    events:{
      onReady:function(){playerReady=true;if(pendingState&&joined){applyState(pendingState);pendingState=null;}},
      onError:function(e){
        // Many YTM tracks block embedding — degrade gracefully:
        // the UI still shows art + progress bar synced over SSE, just no audio.
        playerReady=false;
        qs('#sync').textContent='\u26a0\ufe0f Audio unavailable \u2014 track is restricted. Progress still syncs!';
        qs('#sync').className='sync-status paused';
      }
    }
  });
};

function joinStream(){
  joined=true;
  qs('#join-overlay').classList.add('hidden');
  qs('#sync').textContent=localPaused?'\u23f8 Host paused':'\u25b6 Listening along in sync';
  qs('#sync').className='sync-status '+(localPaused?'paused':'playing');
  if(pendingState){applyState(pendingState);pendingState=null;}
}

function updateUI(state){
  var title=state.title||'\u2014',artist=state.artist||'',album=state.album||'';
  localCur=state.currentTime||0;localDur=state.duration||0;localPaused=!!state.paused;localTs=Date.now();
  qs('#join-song').textContent=title;
  qs('#join-artist').textContent=artist?(artist+(album?' \u00b7 '+album:'')):'';
  qs('#song').textContent=title;
  qs('#artist').textContent=artist?'by '+artist+(album?' \u00b7 on '+album:''):'\u2014';
  qs('#tdur').textContent=fmt(localDur);
  qs('#pulse').className='pulse-ring'+(localPaused||!joined?'':' playing');
  if(state.songUrl)qs('#open-link').href=state.songUrl;
  var a=qs('#art');
  if(state.artworkUrl){a.src=state.artworkUrl;a.style.display='block';qs('#art-ph').style.display='none';}
  else{a.style.display='none';qs('#art-ph').style.display='flex';}
}

function applyState(state){
  updateUI(state);
  if(!joined||!playerReady){pendingState=state;return;}
  var vid=state.videoId,cur=state.currentTime||0,paused=!!state.paused;
  if(!vid)return;
  var ss=qs('#sync');ss.textContent=paused?'\u23f8 Host paused':'\u25b6 Listening along in sync';
  ss.className='sync-status '+(paused?'paused':'playing');
  if(vid!==currentVid){
    currentVid=vid;
    if(paused)player.cueVideoById({videoId:vid,startSeconds:cur});
    else player.loadVideoById({videoId:vid,startSeconds:cur});
  } else {
    var drift=Math.abs((player.getCurrentTime?player.getCurrentTime():0)-cur);
    if(drift>4)player.seekTo(cur,true);
    var st=player.getPlayerState?player.getPlayerState():-1;
    if(paused&&st===YT.PlayerState.PLAYING)player.pauseVideo();
    if(!paused&&st!==YT.PlayerState.PLAYING)player.playVideo();
  }
}

(function tick(){
  var t=localPaused?localCur:(joined?localCur+(Date.now()-localTs)/1000:localCur);
  t=Math.min(t,localDur);
  qs('#pfill').style.width=(localDur>0?t/localDur*100:0)+'%';
  qs('#tcur').textContent=fmt(t);
  requestAnimationFrame(tick);
})();

var connEl = qs('#conn');
function connect() {
  var source = new EventSource('/events');
  source.onopen = function() {
    connEl.textContent = 'Connected';
    connEl.className = 'conn connected';
  };
  source.onmessage = function(e) {
    var state;
    try { state = JSON.parse(e.data); } catch(_) { return; }
    evtCount++; qs('#dbg').textContent = 'events: ' + evtCount;
    if (state.type === 'CLEAR') {
      localPaused = true;
      qs('#song').textContent = 'Host stopped playing';
      qs('#artist').textContent = '—';
      qs('#sync').textContent = 'Waiting for host…';
      qs('#sync').className = 'sync-status paused';
      qs('#pulse').className = 'pulse-ring';
      if (player && playerReady) player.stopVideo && player.stopVideo();
      return;
    }
    if (state.type === 'STATE') applyState(state);
  };
  source.onerror = function() {
    connEl.textContent = 'Reconnecting…';
    connEl.className = 'conn error';
  };
}
connect();
</script>
</body>
</html>"""

# ── Native messaging I/O ──────────────────────────────────────────────────────

def read_message():
    raw = sys.stdin.buffer.read(4)
    if not raw or len(raw) < 4:
        return None
    n = struct.unpack("<I", raw)[0]
    if n == 0:
        return None
    raw = sys.stdin.buffer.read(n)
    if not raw:
        return None
    return json.loads(raw.decode("utf-8"))


def send_message(obj):
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(data)))
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()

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

# ── SSE Sync Server ───────────────────────────────────────────────────────────

class SyncServer:
    """Tiny HTTP server that streams song state via SSE to listen-along listeners."""

    def __init__(self, port: int = 28452):
        self.port = port
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()
        self.current_state: dict | None = None
        self._server: ThreadingHTTPServer | None = None

    def broadcast(self, state: dict):
        """Push new state to all connected SSE clients."""
        self.current_state = state
        data = json.dumps(state, ensure_ascii=False)
        with self._lock:
            dead = []
            for q in self._clients:
                try:
                    q.put_nowait(data)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._clients.remove(q)

    def _add_client(self, q: queue.Queue):
        with self._lock:
            self._clients.append(q)

    def _remove_client(self, q: queue.Queue):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass  # silence access log

            def do_GET(self):
                path = self.path.split("?")[0]
                if path in ("/", "/listen"):
                    self._serve_html()
                elif path == "/events":
                    self._serve_sse()
                elif path == "/state":
                    self._serve_state()
                else:
                    self.send_error(404)

            def _serve_html(self):
                body = LISTENER_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def _serve_state(self):
                body = json.dumps(server.current_state or {"type": "CLEAR"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def _serve_sse(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                
                # Send immediate heartbeat to force Cloudflare to flush headers!
                self.wfile.write(b": init-flush\n\n")
                self.wfile.flush()

                q: queue.Queue = queue.Queue(maxsize=20)
                server._add_client(q)

                # Send current state immediately so new listeners sync right away
                if server.current_state:
                    try:
                        data = json.dumps(server.current_state, ensure_ascii=False)
                        self.wfile.write(f"data: {data}\n\n".encode())
                        self.wfile.flush()
                    except Exception:
                        server._remove_client(q)
                        return

                try:
                    while True:
                        try:
                            data = q.get(timeout=20)
                            self.wfile.write(f"data: {data}\n\n".encode())
                            self.wfile.flush()
                        except queue.Empty:
                            # Heartbeat keep-alive (prevents proxy timeouts)
                            self.wfile.write(b": heartbeat\n\n")
                            self.wfile.flush()
                except Exception:
                    pass
                finally:
                    server._remove_client(q)

        return Handler

    def start(self):
        handler = self._make_handler()
        self._server = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        t = threading.Thread(target=self._server.serve_forever, daemon=True)
        t.start()
        log.info(f"Sync server started on port {self.port}")

# ── Cloudflare Quick Tunnel ───────────────────────────────────────────────────

def start_cloudflare_tunnel(port: int) -> str | None:
    """
    Start a Cloudflare Quick Tunnel (no account/token needed).
    Returns the public https URL or None if cloudflared is unavailable.
    """
    cf = os.path.join(_dir, "cloudflared.exe")
    if not os.path.exists(cf):
        # Try system PATH
        import shutil
        cf = shutil.which("cloudflared") or ""
    if not cf or not os.path.exists(cf):
        log.warning("cloudflared not found — listen-along tunnel unavailable")
        return None

    try:
        proc = subprocess.Popen(
            [cf, "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        # Parse the trycloudflare.com URL from output (appears within ~5s)
        url_pat = re.compile(r"https://[a-z0-9\-]+\.trycloudflare\.com")
        deadline = time.time() + 20
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            m = url_pat.search(line)
            if m:
                url = m.group(0)
                if "api.trycloudflare.com" in url:
                    continue
                log.info(f"Cloudflare tunnel: {url}")
                # Keep reading output in background so the buffer doesn't fill
                threading.Thread(
                    target=lambda: [proc.stdout.readline() for _ in iter(lambda: proc.poll() is not None, True)],
                    daemon=True
                ).start()
                return url
        log.warning("cloudflared started but URL not found in output")
        return None
    except Exception as e:
        log.error(f"cloudflared tunnel failed: {e}")
        return None

# ── Discord RPC manager ───────────────────────────────────────────────────────

# Globals set in main()
_sync_server: SyncServer | None = None
_tunnel_url: str | None = None


class DiscordRPC:
    def __init__(self, client_id: str):
        self.client_id = client_id
        self.rpc = None
        self.connected = False
        self._lock = threading.Lock()
        self._last_update_time = 0
        self._last_data = {}

    def connect(self) -> bool:
        try:
            from pypresence import Presence
            rpc = Presence(self.client_id)
            rpc.connect()
            self.rpc = rpc
            self.connected = True
            log.info("Connected to Discord RPC")
            if self._last_data:
                import threading
                def delayed_update():
                    time.sleep(1.0)
                    self.update(self._last_data)
                threading.Thread(target=delayed_update, daemon=True).start()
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

    def update(self, data: dict = None):
        with self._lock:
            if data is not None:
                self._last_data = data
            else:
                data = self._last_data
                if not data:
                    return

            if not self._ensure():
                return

            try:
                from pypresence import ActivityType

                title    = (data.get("title")  or "Unknown Song")[:128]
                artist   = (data.get("artist") or "")[:128]
                album    = (data.get("album")  or "")[:128]
                artwork  = data.get("artworkUrl") or None
                cur      = int(data.get("currentTime", 0))
                dur      = int(data.get("duration",    0))
                paused   = bool(data.get("paused", False))
                song_url = data.get("songUrl") or "https://music.youtube.com"

                if paused and CLEAR_ON_PAUSE:
                    self._do_clear()
                    return

                if _sync_server is not None and getattr(sys.modules[__name__], "_listen_along_enabled", True):
                    _sync_server.broadcast({
                        "type":       "STATE",
                        "videoId":    _extract_video_id(song_url),
                        "title":      title,
                        "artist":     artist,
                        "album":      album,
                        "artworkUrl": artwork,
                        "currentTime": cur,
                        "duration":   dur,
                        "paused":     paused,
                        "songUrl":    _clean_ytm_url(song_url),
                    })

                now   = time.time()
                start = None
                end   = None
                if not paused and dur > 0:
                    start = int(now - cur)
                    end   = int(now - cur + dur)

                clean_url   = _clean_ytm_url(song_url)
                large_image = artwork if artwork else "ytmusic_logo"
                large_text  = title
                if album:
                    large_text += f" — {album}"

                state_parts = []
                if artist:
                    state_parts.append(f"by {artist}")
                if album:
                    state_parts.append(f"on {album}")
                state_str = " · ".join(state_parts) if state_parts else "YouTube Music"
                if paused:
                    state_str = "⏸ " + state_str

                buttons = [{"label": "▶ Open Song", "url": clean_url}]
                if _tunnel_url and getattr(sys.modules[__name__], "_listen_along_enabled", True):
                    buttons.append({"label": "🎧 Listen Along", "url": _tunnel_url})

                kwargs = dict(
                    details       = title[:128].ljust(2),
                    state         = state_str[:128].ljust(2),
                    large_image   = large_image,
                    large_text    = large_text[:128].ljust(2),
                    activity_type = ActivityType.LISTENING,
                    buttons       = buttons,
                )
                if start: kwargs["start"] = start
                if end: kwargs["end"] = end

                self.rpc.update(**kwargs)
                log.info(f"Updated: {title} — {artist} paused={paused} cur={cur}s dur={dur}s")

            except Exception as e:
                log.error(f"RPC update failed: {e}")
                self.connected = False

    def clear(self):
        with self._lock:
            self._do_clear()

    def _do_clear(self):
        if _sync_server is not None:
            _sync_server.broadcast({"type": "CLEAR"})
        if not self._ensure():
            return
        try:
            self.rpc.clear()
            log.info("Presence cleared")
        except Exception as e:
            log.error(f"Clear failed: {e}")
            self.connected = False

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

    import socket
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    is_master = False
    try:
        udp_sock.bind(("127.0.0.1", SYNC_PORT))
        is_master = True
    except OSError:
        is_master = False
        udp_sock.close()

    _sync_server = SyncServer(SYNC_PORT)
    _sync_server.start()

    rpc = None
    if is_master:
        log.info(f"Bridge starting as MASTER — client_id={CLIENT_ID}")
        rpc = DiscordRPC(CLIENT_ID)
        rpc.connect()

        stop_event = threading.Event()
        threading.Thread(target=reconnect_loop, args=(rpc, stop_event), daemon=True).start()
        
        def udp_listener():
            while True:
                try:
                    data, _ = udp_sock.recvfrom(65535)
                    handle_msg(json.loads(data.decode("utf-8")))
                except Exception as e:
                    log.error(f"UDP error: {e}")
        threading.Thread(target=udp_listener, daemon=True, name="UDP-Slave-Listener").start()
    else:
        log.info("Bridge starting as SLAVE — forwarding to Master")

    send_message({"type": "READY", "version": "1.1", "tunnelUrl": None, "master": is_master})

    def load_saved_tunnel_url():
        return None

    def start_tunnel():
        global _tunnel_url
        time.sleep(1)
        actual_port = _sync_server.port
        existing = load_saved_tunnel_url()
        if existing:
            _tunnel_url = existing
            return
        log.info(f"Starting new Cloudflare tunnel on port {actual_port}…")
        _tunnel_url = start_cloudflare_tunnel(actual_port)

    if is_master:
        threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()

    def shutdown(sig=None, frame=None):
        log.info("Shutting down…")
        if is_master:
            try: stop_event.set()
            except: pass
            try:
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
        if mtype == "UPDATE":
            if rpc: rpc.update(msg.get("data", {}))
        elif mtype == "CLEAR":
            if rpc: rpc.clear()
        elif mtype == "TUNNEL_ON":
            _listen_along_enabled = True
            if is_master and not _tunnel_url:
                threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()
            if rpc: rpc.update()
        elif mtype == "TUNNEL_OFF":
            _listen_along_enabled = False
            if _sync_server is not None:
                _sync_server.broadcast({"type": "CLEAR"})
            if rpc: rpc.update()

    while True:
        try:
            msg = read_message()
            if msg is None:
                log.info("stdin EOF — extension closed the port, exiting")
                shutdown()
                break
            
            if msg.get("type") == "PING":
                send_message({"type": "PONG", "tunnelUrl": _tunnel_url if is_master else "forwarded"})
                continue
                
            if not is_master:
                # Slave promotion logic!
                try:
                    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    udp_sock.bind(("127.0.0.1", SYNC_PORT))
                    is_master = True
                    log.info("Old master died! Slave promoting to MASTER!")
                    
                    rpc = DiscordRPC(CLIENT_ID)
                    rpc.connect()
                    
                    stop_event = threading.Event()
                    threading.Thread(target=reconnect_loop, args=(rpc, stop_event), daemon=True).start()
                    
                    def new_udp_listener():
                        while True:
                            try:
                                data, _ = udp_sock.recvfrom(65535)
                                handle_msg(json.loads(data.decode("utf-8")))
                            except Exception as e:
                                log.error(f"UDP error: {e}")
                    threading.Thread(target=new_udp_listener, daemon=True, name="UDP-Slave-Listener-Prom").start()
                    
                    if _listen_along_enabled:
                        threading.Thread(target=start_tunnel, daemon=True, name="CF-Tunnel").start()
                except OSError:
                    pass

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



if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        import traceback
        with open(os.path.join(os.path.expanduser('~'), 'Desktop', 'bridge_crash.txt'), 'w') as crash_log:
            crash_log.write(traceback.format_exc())
