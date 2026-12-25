# YTM-RPC Project Changelog
## Date: 2026-12-25 (v1.5.2 - Security Hardening: Fake-Extension Lockdown & Tunnel WebRTC Rate Limiting)

### Security & Hardening
- **Locked Chromium Native Host Trust (`installer.py`):** `sync_chrome_host_manifest()` now strictly writes only the pinned official extension IDs (`CHROME_EXT_IDS`), never auto-trusting arbitrary third-party extension IDs found in browser profiles (eliminates fake-extension bridge hijack risk).
- **Tunnel WebRTC Signaling Rate Limits & Strict SDP/ICE Validation (`bridge/ytm_bridge.py`, `extension/content.js`):**
  - Added per-client sliding-window rate limits on `RTC_JOIN`/`RTC_FAILED` (1s cooldown, max 8/30s) and `RTC_SIGNAL` (max 60/10s) so remote listeners cannot flood the host tab with peer-connection churn.
  - Enforced strict SDP (`v=0` prefix, no illegal control chars) and ICE candidate validation (`sdpMLineIndex` bounded `0..16`, no booleans/control chars), plus a defensive local peer cap (`RTC_HOST_MAX_PCS = 8`) and `peerId` length guard in `content.js`.
- **Unauthenticated Pending-Socket Cap, Auth Timeout & Reject Deadlock Fix (`bridge/ytm_bridge.py`):** Separated `_pending_clients` (capped at `20` with a `30s` idle auth timeout) from authenticated `_clients` so unauthenticated sockets cannot fill room listener slots when a Room Password is enabled, and moved `await websocket.close()` outside `self._clients_lock` to eliminate a real event-loop deadlock when rejecting over-capacity WebSockets.
- **Cloudflare Header Guard & Git Hygiene (`bridge/ytm_bridge.py`, `.gitignore`):** Only trust `CF-Connecting-IP` when `CF-Ray` is also present, and ignore rotated `*.log.*` files in `.gitignore`.
- **Stale Ad-Muted State & Already-Open Tab Detection (`extension/content.js`, `extension/background.js`, `bridge/ytm_bridge.py`):**
  - Refreshing or navigating away during a host YouTube ad now immediately clears `host_ad_playing` on `pagehide`, on fresh content-script startup, and automatically on any new `STATE`/`CLEAR` broadcast (so listeners never get stuck on `"Host ad playing - audio muted"`).
  - Adding, reloading, or updating the extension now automatically attaches `content.js` to already-open YouTube Music / YouTube tabs (`chrome.scripting.executeScript` on Chrome MV3 / `browser.tabs.executeScript` on Firefox MV2, with duplicate-injection guard) so already-playing music is detected immediately without refreshing the tab.

## Date: 2026-12-24 (v1.5.1 - 0.05x Smooth PLL Sync, Optional WebRTC Live Audio P2P Mode, Faster Tunnel Startup & Dual-Browser Fixes)

### Added
- **0.05x Native Playback Speed + Smooth PLL Sync (`LISTENER_HTML`):** Replaced YouTube's `0.25x` preset snapping with `0.05x` precision (`0.25x-2.00x`, so `1.05x`, `1.15x`, `1.65x`, etc. lock 1:1 with zero drift), a smooth `±0.05x` Phase-Locked Loop (PLL) for in-between speeds (e.g. `1.69x` via `1.70x`/`1.65x`), and automatic WebSocket `RTT / 2` latency compensation.
- **Optional Live Audio Stream Mode (WebRTC P2P Tree) + Audio Quality & Editable Room Limit:** Under **Settings → Listen Along → Sync Mode**, choose between **YT Sync** (default, zero host upload, works behind any CGNAT) and **Live Audio** (captures the host tab's audio and streams Hi-Fi stereo Opus via a BFS shallowest-first 1→4→16 WebRTC P2P relay tree with `contentHint="music"`, `usedtx=0`, `useinbandfec=1`, selectable `96k` / `128k` / `192k` Audio Quality, subtree-preserving `replaceTrack()` healing, desktop-first / mobile leaf-only placement, 2-failure NAT circuit breaker, and depth-aware lip-sync when watching muted video alongside Live Audio). Also adds an editable **Max Listeners** setting (auto-capped at `200` for Cloudflare YT Sync; custom higher limits allowed in Live Audio). Clear info boxes explain what each mode does and requires.
- **Listener Sync & Audio Options + Dual-Mode Resync (`LISTENER_HTML`):**
  - Added collapsible **Sync & Audio Options** (`T`) with a per-listener **Sync Offset** slider (`-500ms` to `+500ms` for Bluetooth lag in YT Sync, adapting to **Extra Audio Buffer** `0ms..+500ms` in Live Audio) and a toggleable **Beat Glow** (`AnalyserNode` reactive album ring in Live Audio, respects `prefers-reduced-motion`).
  - Upgraded `R` **Resync** for dual-mode support (immediate RTT-compensated seek in YT Sync; jitter-buffer flush via `jitterBufferTarget` / `playoutDelayHint` + double-tap reconnect in Live Audio), plus live WebRTC `kbps` / `ping` / `buf` telemetry in the status readout and `<audio>` gesture pre-unlock on Join for Safari/mobile mode swaps.
- **Playback Speed Badge Toggle (`showPlaybackRate`):** Opt-out toggle under **Settings → Discord Status** to show or hide the `1.25x` / `1.5x` speed tag on Discord.
- **Speed-Scaled Discord Progress Bar:** Scales Discord `start`/`end` timestamps by `1 / playbackRate` so Discord's progress bar finishes at the real end of the track when playing faster or slower than `1x`.

### Fixed
- **Faster Cloudflare Tunnel Startup (`bridge/ytm_bridge.py`):** Removed the unconditional `0.5s` startup sleep and skipped the dead `tunnel_url.txt` HTTP check (`_check_url_alive`, up to 6s) when no live `cloudflared.exe` process is running, plus added YouTube/artwork `<link rel="preconnect">` hints on the Listen Along page.
- **Dual-Browser Listen Along Overwrite (`extension/background.js`):** A second (Slave) browser opening on startup no longer sends `TUNNEL_OFF` to Master and kills an active Listen Along session, and also displays host reaction toasts while Master's tunnel is live.
- **Startup Settings Race (`extension/background.js`):** Gated initial `syncBridgeSettings()` on `settingsLoaded === true` so `READY` never pushes default settings before `storage.local` finishes loading.
- **Instant YouTube SPA Updates (`extension/content.js`):** Added `yt-navigate-finish` and `durationchange` listeners for faster video/duration updates.
- **Cross-Browser WebRTC Live Audio, Ad-Muting & NetEQ Buffer Fixes (`bridge/ytm_bridge.py`, `extension/content.js`, `extension/background.js`):**
  - Kept local `setLocalDescription()` SDP unmodified (preventing Firefox `InvalidModificationError` while preserving Hi-Fi stereo Opus parameters on the wire and remote descriptions), and added `unmute` / ICE-connected audio wake-up so Firefox starts playing immediately on first join.
  - Stopped calling `.stop()` on Chrome's shared MSE capture sink and reduced song transitions to one single clean `replaceTrack()` after `0.25s`, plus automatic NetEQ jitter-buffer flushing & auto-resync recovery (with cooldown + retry cap) when buffer stays elevated or audio stalls.
  - Added instant `#movie_player` ad detection that mutes Live Audio tracks at 0ms during host ads (`Host ad playing - audio muted` on the listener page) and recaptures cleanly when the song resumes.
  - Upgraded the Live Audio **Resync** button to reconnect in 1 click when the stream is unhealthy/bloated, and explicitly show `Reconnect?` when flushing a healthy stream.
- **Popup & Toggle Responsiveness (`extension/popup.html`, `extension/popup.js`, `LISTENER_HTML`):** Removed sluggish `:active` knob-stretch and hitbox-shrinking button transforms, disabled accidental link/button dragging (`-webkit-user-drag: none`, `draggable="false"`), made toggles forgive slight pointer slips, fixed the 3-second idle popup poll click-eater, and replaced em/en dashes with plain `-`.

## Date: 2026-12-23 (v1.5.0 - Master/Slave Failover, Richer Discord Display, Host Reaction Toasts, Listen Along Polish & Shortcuts)

### Added
- **Sidebar Display Choice (`Song` / `Artist` / `App`):** Choose what Discord's member list shows next to `"Listening to"` (`StatusDisplayType.DETAILS`, `STATE`, or `NAME`).
- **Album Name on Discord (`large_text`):** Automatically extracts album metadata from YouTube Music's MediaSession and displays it on the Discord card / artwork tooltip (omitted cleanly when no album metadata exists).
- **Independent YouTube / YouTube Music App & Activity Controls:** Pick **YT Music** or **YouTube** (with Discord's built-in play icon) for YouTube Music under **Discord Status**, and independently choose **YouTube** vs **YT Music** plus **Watching** vs **Listening** under **YouTube.com Support**.
- **Clean Track Titles Toggle (opt-in):** Conservatively strips trailing `(Official Video)`, `[Official Audio]`, `(Lyrics)`, `(Visualizer)`, `(HD)`, `(4K)` tags on Discord while preserving Remix/Live/Acoustic/Feat./Cover tags.
- **Host On-Screen Reaction Toasts (toggleable):** When Listen Along is active, friends' emoji reactions float subtly in the corner of the host's YouTube Music tab via an isolated Shadow DOM overlay (can be toggled off anytime in Listen Along settings; also relayed to Slave browsers).
- **Listen Along Page Polish:**
  - Dynamic blurred album-art ambient backdrop behind the player card.
  - One-click **Resync** button (`R`) next to Audio/Video & Volume controls.
  - Optional **Host Display Name** (stored locally, shown as `with <Name>`, leave blank to stay anonymous).
  - Keyboard shortcuts on the listener page (`M` mute, `V` video/audio toggle, `R` resync, `1-6` reactions).
- **Popup Quick Listen Along Toggle:** One-click headphones toggle right on the main popup screen without opening Settings.
- **Optional Browser Keyboard Shortcuts (`commands`):** Bind Play/Pause, Next, Previous, and Stop/Resume RPC in your browser's extension shortcut settings (zero extra permissions).
- **Setup GUI Diagnostics (`installer.py`):** Added one-click **Bridge log** and **Copy diagnostics** (automatically redacts user paths, tokens, and passwords) to `ytm-rpc-setup.exe`.

### Fixed
- **Automatic Master-to-Slave Failover (`bridge/ytm_bridge.py`):** If the first browser (Master) closes while a second browser (Slave) is still open, the Slave bridge now detects Master's exit, binds `SYNC_PORT`, promotes itself to Master, and replays cached settings & active playback seamlessly.
- **Background-Tab Listen Along Sync (`LISTENER_HTML`):** Moved `syncDriftNow()` from `requestAnimationFrame` (which browsers freeze at 0 FPS when tabs are hidden) to a lightweight `setInterval(1500ms)` so friends stay in sync while alt-tabbed.
- **Paused Presence Idle Auto-Timeout:** When **Show When Paused** is enabled, paused Discord presence now automatically clears after 10 minutes idle instead of staying stuck overnight.
- **YouTube Shorts Filtering:** When YouTube.com Support is enabled, `/shorts/` pages are cleanly ignored so scrolling Shorts doesn't spam Discord.
- **Expanded HTTP 429 Matcher:** `_RATE_LIMIT_RE` now also matches `status_code=429` / `statusCode=429` log formats.

## Date: 2026-12-23 (v1.4.2.1 - Companion Hotfix: False 429 Match on cloudflared Checksum)

### Fixed
- **False 429 Rate-Limit Detection (`bridge/ytm_bridge.py`):** Replaced the naive `"429" in line` substring check with a strict HTTP 429 / `Too Many Requests` regex (`_is_rate_limit_line`). Previously, `cloudflared` 2026.9.1's startup line `Version 2026.9.1 (Checksum ...0a0df429712)` contained the hex digits `429`, falsely aborting healthy Quick Tunnels right after URL assignment.

## Date: 2026-12-23 (v1.4.2 - Cloudflare HTTP/2 ISP/CGNAT Fix, Registration Enforcement, 429 Cooldown & Clean Vector UI)

### Fixed & Improved
- **Cloudflare Tunnel HTTP/2 Transport (`bridge/ytm_bridge.py`):** Switched both Quick Tunnels and Custom Named Tunnels to `--protocol http2` (outbound TCP 443 / HTTPS instead of UDP 7844 QUIC), fixing connection failures and dropped tunnels behind strict residential ISPs and CGNAT gateways.
- **Strict Tunnel Registration & Non-Blocking Timeouts (`bridge/ytm_bridge.py`):**
  - Both `start_cloudflare_tunnel()` and `start_custom_cloudflare_tunnel()` now read `cloudflared` output on a non-blocking daemon queue so deadlines are strictly enforced even if a connection stalls silently.
  - Both strictly require `"Registered tunnel connection"` before saving or publishing a URL; if registration fails or times out, `cloudflared.exe` is killed cleanly instead of leaking or advertising a dead `ENOTFOUND` URL.
- **CGNAT 429 Rate-Limit Protection (`bridge/ytm_bridge.py`):** On Cloudflare `429 / Too Many Requests`, `cloudflared.exe` is terminated immediately and a 90-second Quick Tunnel cooldown is enforced (failing fast with remaining seconds instead of hammering Cloudflare and extending shared-IP bans; Custom Tunnels bypass the Quick Tunnel cooldown).
- **Inline Tunnel Retry & Cleaner Vector UI (`extension/popup.html`, `popup.js`, `background.js`, `bridge/ytm_bridge.py`):**
  - Added an inline **Retry** button on the popup's Listen Along error banner (`TUNNEL_RETRY`) plus clipboard copy fallback and `Esc` key to close Settings.
  - Replaced emoji UI icons across the extension popup and Listen Along web player with minimal inline SVGs (keeping emoji reactions on Listen Along), added dark scrollbar styling for the Up Next queue, and added `:focus-visible` outlines.
  - Replaced continuous 60 FPS `requestAnimationFrame` DOM writes in both the popup and Listen Along page with lightweight 250ms throttled updates (0 active timers when paused or hidden).

## Date: 2026-12-19 (v1.4.1 - Live Popup Status & Copy Link, RPC Spam Fix, Scoped Process Cleanup & MediaSession)

### Fixed & Added
- **Fixed 4-Second RPC & WebSocket Spam (`extension/content.js`):** Compared playback position against elapsed-adjusted expected time (`expectedTime(lastSent)`) instead of raw `lastSent.currentTime`, eliminating redundant Discord IPC updates and WebSocket broadcasts every 4 seconds during normal playback (now updates only on track change, seek `> 3s`, pause/resume, speed/queue change, or a quiet 60-second session-timer heartbeat).
- **Live Discord & Listen Along Status Bar in Popup (`bridge/ytm_bridge.py`, `extension/background.js`, `popup.html`, `popup.js`):** Added thread-safe `STATUS` events from the companion bridge so the extension popup now shows:
  - Real Discord Desktop connection status (amber `"Discord not running"` instead of a misleading green dot when Discord is closed).
  - A compact Listen Along bar with **1-click Copy Link**, an open-in-tab button, live **`🎧 N listening`** count, and clear tunnel status/error messages (`Starting tunnel...`, Cloudflare `429`, invalid custom token).
- **Quick Tunnel Registration Wait (`bridge/ytm_bridge.py`):** `start_cloudflare_tunnel()` now waits for `cloudflared` to log `Registered tunnel connection` before advertising the URL to Discord and the popup.
- **Scoped Process Termination & Locked-File Update Fix (`installer.py`):** `kill_bridge()` now terminates only `ytm_bridge.exe` and `cloudflared.exe` running inside `%APPDATA%\ytm-rpc\` (leaving unrelated user tunnels untouched), temporarily pauses native messaging host manifests during Update/Repair/Uninstall so open browsers cannot respawn `ytm_bridge.exe` mid-copy (`WinError 32`), and falls back to NTFS rename-aside (`.old.*`) if any executable or runtime file is still locked.
- **Focus Existing YTM Tab (`extension/background.js`):** Clicking **Open** in the popup now switches to and focuses your active YouTube Music / YouTube tab instead of opening duplicate tabs.
- **Listen Along Listener Count & Lock-Screen Metadata (`bridge/ytm_bridge.py`):** Added `Connected · N listening` live count badge and `navigator.mediaSession.metadata` support on the Listen Along page so mobile and desktop listeners get proper track title, artist, and artwork in OS media controls.

## Date: 2026-12-17 (v1.4.0 - Discord Sidebar Song Title, Clickable Links, RPC Settings, Listen Along Reactions & Up Next, Custom Tunnel)

### Added & Changed
- **Discord Sidebar Song Title (`bridge/ytm_bridge.py`):** Enabled `StatusDisplayType.DETAILS` by default so Discord's member list displays `"Listening to [Song Title]"` instead of `"Listening to YouTube Music"`.
- **Clickable Song Title & Artwork (`bridge/ytm_bridge.py`):** Added `details_url` and `large_url` pointing to the validated YouTube Music / YouTube track URL so clicking the title or cover art on Discord opens the track directly.
- **Customizable Discord RPC Settings (`extension/popup.js`, `background.js`, `ytm_bridge.py`):** Added **Discord Status** toggles in extension Settings:
  - **Session Timer** (on by default): Show or hide elapsed session listening time (`43m`) on Discord.
  - **Show When Paused** (off by default): Optionally keep the Discord status card visible with a `⏸ Paused` badge (and no moving progress bar) instead of auto-hiding while paused.
  - **Search Lyrics Button** (off by default): Optionally add a `🔍 Search Lyrics` Genius search link button when Listen Along is off on non-livestream tracks.
- **Listen Along Live Reactions & Up Next Queue (`extension/content.js`, `bridge/ytm_bridge.py`):**
  - Added floating emoji reactions (`❤️`, `🔥`, `🎵`, `👏`, `😭`, `🤯`) over the existing authenticated WebSocket with strict server-side allowlist and per-connection rate limiting.
  - Added a collapsible **Up Next** queue preview on the Listen Along page showing up to 6 upcoming tracks whenever YouTube Music / YouTube's queue DOM is populated (hidden automatically when empty).
- **YouTube Embed Error 153 Fix (`bridge/ytm_bridge.py`):** Switched the Listen Along page's `Referrer-Policy` from `no-referrer` to `strict-origin-when-cross-origin` so YouTube's IFrame embed player receives the required origin `Referer` header and plays embeddable tracks cleanly instead of showing *"This video is unavailable"*.
- **Custom Cloudflare Tunnel Support (`extension/popup.js`, `background.js`, `ytm_bridge.py`):** Added an optional **Custom Tunnel** sub-section under Listen Along allowing users to provide their own `https://` domain and Cloudflare Tunnel token (passed strictly via `TUNNEL_TOKEN` environment variable, never CLI arguments or logs) for a permanent Listen Along URL.

## Date: 2026-12-09 (v1.3.2.2 - Onedir Bridge Runtime, Custom Icon & Windows PE Metadata)

### Changed
- **Onedir Bridge Runtime (`ytm_bridge.exe`, `packaging/build_release.py`):** Switched `ytm_bridge.exe` from `--onefile` to `--onedir --noupx` so it no longer unpacks on every browser launch (faster startup/reconnect and eliminates Microsoft Defender's `Wacapew.C!ml` false positive on the installed bridge).
- **Windows PE VersionInfo & Custom App Icon:** Embedded full Windows VersionInfo metadata (`CompanyName`, `ProductName`, `FileDescription`, `FileVersion`, `OriginalFilename`) and a multi-resolution custom `.ico` into both `ytm_bridge.exe` and the single-file `ytm-rpc-setup.exe` (plus Setup window icon).
- **Onedir Bridge Upgrade Support (`installer.py`):** `do_install()` now cleanly installs and updates `%APPDATA%\ytm-rpc\_internal\` alongside `ytm_bridge.exe` while preserving existing user configs and registry keys.

## Date: 2026-12-08 (v1.3.2.1 - Vivaldi, Opera, Opera GX & Zen Browser Detection)

### Added
- **Expanded Browser Detection (`installer.py`):** Setup now auto-detects extensions in **Vivaldi**, **Opera**, **Opera GX** (including root-level Opera profile folders), and **Zen Browser** (`%APPDATA%\zen\Profiles`), and registers/cleans up Vivaldi's `HKCU\Software\Vivaldi\NativeMessagingHosts\ytm_rpc_host` registry key alongside Firefox, Chrome, Edge, and Brave.

## Date: 2026-12-08 (v1.3.2 - Multi-Tab Priority, Discord Reconnect Replay, Topic Cleanup & Bridge Update Notice)

### Added & Fixed
- **Companion App Update Notice & Installer `Update` Button:** The extension now reads the companion bridge's version from `READY` and shows a non-blocking update banner with a Download link when a newer companion bridge is required (100% local check, zero network requests). `ytm-rpc-setup.exe` now tracks installed version in `version.txt` and shows a green **Update** button instead of Repair whenever an older bridge is detected.
- **Multi-Tab Playing Priority:** Background/paused YouTube Music tabs no longer overwrite or clear Discord Rich Presence while another tab is actively playing.
- **Instant Replay on Discord Start / Restart:** When Discord launches or restarts after music has already started playing, `reconnect_loop()` now replays the active track immediately with an elapsed-adjusted timestamp instead of waiting for the next track change.
- **Artist `- Topic` Cleanup:** Strips trailing ` - Topic` from YouTube auto-generated topic channel names before displaying them on Discord and Listen Along.

## Date: 2026-12-08 (v1.3.1 - Room Password, Faster Bridge Reconnect & Chrome Detection Fix)

### Added & Fixed
- **Optional Room Password for Listen Along:** Added a **Room Password** toggle under Listen Along in extension Settings (saved locally in browser storage). Enforced server-side in `ytm_bridge.py` (`GET /state` returns `LOCKED`, WebSocket requires `AUTH` with SHA-256 constant-time verification and 5-try/30s per-IP lockout). Changing or enabling the password mid-stream immediately kicks active viewers back to the Join Stream screen with `"Host changed the password. Please enter the new password to join stream."`
- **Much Faster Chrome Bridge Reconnect:** Opening the extension popup now triggers an immediate native-host reconnect when disconnected, backoff is capped at 2s/5s instead of 30s, the popup fast-polls during startup, and `ytm_bridge.py` sends `READY` before scanning Discord IPC pipes.
- **Chrome Uninstall Tombstone Fix (`installer.py`):** Known Chrome Web Store IDs now require an on-disk `manifest.json`, preventing Chrome's empty `{}` uninstall tombstones in `Secure Preferences` from falsely showing Chrome as installed.
- **Ghost RPC Fix on Tab / Browser Close:** Added `tabs.onRemoved` / `tabs.onUpdated` listeners (`background.js`), `pagehide` cleanup (`content.js`), and Slave-exit `CLEAR` forwarding (`ytm_bridge.py`) so closing a YouTube Music tab or closing a secondary browser while playing immediately clears Discord RPC instead of leaving a stuck status behind.
- **Compact Offline Banner Download Link:** Added a **Download** link alongside **Retry** on the compact playing banner when the companion app is not detected, and fixed a duplicate `.btn-retry` CSS rule in `popup.html`.

## Date: 2026-12-07 (v1.3.0 - Official Store Links, Opt-In Listen Along & Cleanup)

### Added & Changed
- **Opt-In Listen Along (Default Off):** Listen Along now defaults to `false` across the bridge (`ytm_bridge.py`) and browser extension (`background.js`, `popup.js`) so `cloudflared.exe` does not auto-launch until the user turns Listen Along on in Settings. Re-enabling restores saved preference automatically on `READY`.
- **Credits & Links:** Added subtle "YTM-RPC by Rika" / "by Rika" credits with GitHub and Buy Me a Coffee SVG icons to both the Listen Along web player and the extension popup footer.
- **Direct Store Install Buttons & Companion Download Link:** Updated `installer.py` so "Install (Chromium)" and "Install (Firefox)" open the official Chrome Web Store and Firefox Add-ons pages directly. Added a "Download Companion" button to the extension popup's Companion App Required card.
- **UI & Performance Polish:**
  - Replaced the corner-clipped rotating border on square artwork (`.pulse-ring` / `.spin-ring`) with a soft breathing glow (`pulseGlow`).
  - Debounced `MutationObserver` in `content.js` (~250 ms) to avoid redundant `<video>` DOM queries on busy YouTube livestream chats.
  - Removed unreliable album reading/display across `content.js`, `popup.js`, and `ytm_bridge.py`.
- **Bridge, Installer & Repo Cleanup:**
  - Only start `SyncServer` in the Master bridge process (Slave bridge processes no longer open an unused localhost server).
  - Guarded `start_tunnel()` with a lock and starting flag to prevent duplicate `cloudflared` spawns on rapid toggling, and refreshed Discord RPC as soon as the tunnel URL comes up.
  - Bundled and copied `THIRD_PARTY_LICENSES.txt` into `%APPDATA%\ytm-rpc` during install, deduplicated Chromium profile path lookups via `chromium_profile_roots()`, and removed dead `clear_on_pause` / `show_time_remaining` config keys.
  - Bumped Firefox `strict_min_version` to `140.0` for clean `data_collection_permissions` validation on AMO.
  - Removed redundant mirrored `source/` directory, `installer_experimental.py`, `extension/manifest.json`, and legacy `install.ps1`.

## Date: 2026-12-04 (v1.2.0 Stable - Security Hardening, Chrome Auto-Sync & Store Hygiene)

### Fixed & Added
- **Installer Chrome Detection & Uninstall Fixes (`installer.py` / `installer_experimental.py`):**
  - Fixed Chrome extension detection by normalizing Windows paths, checking on-disk `manifest.json` (ignoring stale entries in `Secure Preferences`), verifying scoped YouTube host permissions + `nativeMessaging` + `connectNative("ytm_rpc_host")`, and automatically syncing detected Chromium extension IDs into `ytm_rpc_host_chrome.json` (`allowed_origins`) on startup, install/repair, and live extension polling.
  - Hid the **Uninstall** button on `EXT_ONLY` when `%APPDATA%\ytm-rpc` has no local files, updated `do_uninstall()` to clean up all 3 host manifest files and all 4 browser registry keys (Firefox, Chrome, Edge, Brave), and added Zip Slip path validation (`_safe_extract_zip()`).
- **Security & Privacy Hardening (`bridge/ytm_bridge.py`, `extension/*`):**
  - Bound `SyncServer` strictly to `127.0.0.1` instead of `0.0.0.0`, removed wildcard `Access-Control-Allow-Origin: *`, added `/ws` WebSocket `Origin` validation (403 on cross-origin pages), enforced an exact SHA-256 `Content-Security-Policy` with zero inline handlers, added `X-Frame-Options: DENY` / `nosniff` / `no-referrer` / `/robots.txt`, capped WebSocket client count & frame sizes, and immediately stopped `cloudflared` + cleared `/state` when Listen Along is toggled off.
  - Authenticated localhost Master/Slave UDP forwarding with a 256-bit `.ipc_token`, sanitized all strings/URLs/artwork hosts/floats, capped native message frames (1 MB) and metadata fetches (2 MB), and enabled 512 KB rotating logs.
  - Added strict `sender.id`, YouTube URL, `!sender.tab`, and `isSafeArtworkUrl()` checks in `extension/background.js`, `content.js`, and `popup.js`, removed unused `tabs`/`activeTab` permissions, and fixed popup HTML markup.
- **Repository Documentation & Licensing:** Added `README.md`, `PRIVACY_POLICY.md`, and updated `LICENSE` to a clear Source-Available Freeware license (free personal use & inspection; no unauthorized copying, redistribution, derivative works, or commercial/corporate use).

## Date: 2026-12-04 (Promoted to Stable)

### Fixed & Added
- **Watch-Together Video Mode (`📺 Watch Video` ↔ `🎵 Audio Only`) + Volume Control:** Added a zero-reload 16:9 video theater toggle directly inside the Listen Along page (auto-expands for regular `youtube.com` videos while keeping YouTube Music compact by default, respecting manual toggles). Enables native Fullscreen, Quality, Captions, and Skip Ad while remaining strictly host-controlled for play/pause/seek/speed/DVR. Also added a local volume slider + mute toggle (persisted in `localStorage`) and smart `▶ Open Video` / `▶ Open Song` labels.
- **Host Ad Guard (`.ad-showing`):** `content.js` now ignores host-side YouTube ads so they never hijack Discord RPC or broadcast fake ad durations to viewers.
- **Miniplayer Video ID & Hover-Preview Fix:** `content.js` now extracts `videoId` from embedded player/miniplayer DOM links (`a.ytp-title-link`, `ytmusic-player`, thumbnail URLs, and same-track cache) even when minimized on YouTube Music's Home/Library pages (where `?v=` disappears from the URL). Also targets the primary player `<video>` directly so browsing Home hover-previews never triggers false `CLEAR`s or breaks Listen Along.
- **Host Playback Speed Sync:** Tracks `video.playbackRate` (with instant `ratechange` hook) and syncs it to every Listen Along client via `resolveTargetRate(hostRate)`, adjusts live host time interpolation (`elapsed * hostRate`), and shows speed (e.g. `1.5x`) on both Discord RPC and the Listen Along player when `rate != 1.0`.
- **Full Livestream & Live DVR Rewind Sync (`● LIVE` / `⏪ -5h 12m LIVE`):**
  - `ytm_bridge.py` checks YouTube's `"isLiveNow":true` metadata asynchronously once per unique `videoId` (cached in memory), guaranteeing 100% live detection even on YouTube Music where DOM `.ytp-live` badges are hidden.
  - `ytm_bridge.py` tracks the true monotonic host live edge (`_live_edge_base` / `_live_edge_mono`), ignoring YouTube Music's static `+1h` MSE `video.seekable.end` padding (which previously caused fake `-59:21` lag and 4-second seek stutter), while still accepting explicit `-H:MM:SS` player offsets from `content.js`.
  - Listen Along calibrates each listener's YouTube IFrame live edge on first play and computes `targetPos = listenerLiveEdge - hostBehindLive`, so rewinding 5 hours back in a livestream (or jumping back to LIVE) syncs cleanly across all listeners without `+9,119,023s` drift.
  - Discord RPC omits `end` on livestreams (no broken `07:32:46 / 13:59:50` bar or 1h headroom), showing `🔴 LIVE · by Artist · 43m` at live edge or `⏪ -5h 12m LIVE · by Artist · 43m` when rewound in DVR.

## Date: 2026-12-03 (Promoted to Stable)

### Added & Improved
- **Clean Discord RPC Card & 5-Minute Persistent Listening Session:** Line 2 (`state`) now displays `by Artist · 43m` (plus `· 🎧 X listening` when 1+ listeners are connected), while Line 3 / image hover tooltip (`large_text`) is reserved **strictly for real album names** (omitted completely on singles/videos or when `album == title`). Session time is saved to `session.json` and only resets after > **5 minutes** paused/stopped.
- **YTM Player-Bar DOM Album Fallback:** `content.js` now falls back to YouTube Music's explicit album link (`a[href*="browse/MPREb_"]`) inside `ytmusic-player-bar` when `mediaSession.metadata.album` is empty, without misreading view counts, years, or featured artists.
- **Spotify-Style Pause Behavior:** Pausing cleanly hides the Discord RPC card (no ugly green fallback timer and no mismatched progress bars) while keeping Listen Along WebSocket listeners connected (`⏸ Host paused`), and immediately restores the card with your saved session time and listener count when you press Play again.
- **Live Listener Count in RPC:** Automatically appends `· 🎧 X listening` to Line 2 whenever 1+ listeners are connected to your Listen Along stream (debounced 1.5s so bursts of joins collapse into a single RPC update).
- **Live Drift Telemetry:** Added a live `drift: ±0.00s` readout right next to `events: N` on the Listen Along web player (color-coded green `<= 0.6s`, amber `<= 2.2s`, red `> 2.2s`).
- **Initial Buffering Compensation:** Automatically compensates for YouTube IFrame initial load/buffering latency the moment playback transitions to `PLAYING`, snapping listeners within ~0.25-0.5s of the host.
- **High-Precision Timestamps & Late-Join Advancement:** `content.js` now sends millisecond-precision float `currentTime` instead of `Math.floor`, and the WebSocket server advances cached `currentTime` via monotonic host time when a new listener joins mid-song.
- **Smart Drift Correction:** Dynamically checks `player.getAvailablePlaybackRates()` for a subtle speed nudge (`<= 1.12x` / `>= 0.88x`), falling back to a cooldown-protected clean seek (`> 2.2s` drift, `4s` cooldown) so music never chipmunks at `1.25x`. Intentional big host jumps (`> 6.0s`) bypass the 4s cooldown (1s guard) for instant snap-to-seek even right after a track change.
- **Restored Working WS+HTTP Source & Tunnel Validation:** Restored the proven `websockets` (`WS+HTTP`) server into `bridge/ytm_bridge.py` and rejected `api.trycloudflare.com` from being saved or reused in `tunnel_url.txt`.

## Date: 2026-09-17

### Added
- **Smart Browser Detection:** The installer now detects which Chromium-based browsers (Chrome, Edge, Brave, etc.) and Firefox are installed on the system, and dynamically suggests installing the extension to them.
- **Dynamic Installation UI:** The installer UI now shows 'Also install to Firefox' and 'Also install to Chromium' buttons next to the Close button, based on what the user is currently missing.
- **Access Denied Retry Loop:** The uninstaller now catches PermissionError (Code 5) when trying to delete the ytm-rpc roaming folder. It retries automatically, waiting for Windows to release file locks.
- **Uninstaller Status Freeze:** The installer UI now gracefully stops polling the bridge connection during the uninstall process so it doesn't throw a 'Bridge missing!' error while the uninstaller is deleting files.
- **Chromium Extension Fixes:** Fixed the Native Messaging host paths for Chromium browsers. Fixed the sys.executable / _MEI temp pathing issue so the bridge no longer crashes instantly when spawned by Chrome.
- **Cloudflare Endpoint Fix:** Fixed a regex bug where the Discord RPC button would accidentally point to `api.trycloudflare.com`, which returned a 10005 Method Not Allowed error.

### Reverted / Master Promotion
- Attempted a Master/Slave handoff system for seamless switching between browsers. This introduced bugs into the Listen Along Server-Sent Events (SSE) logic on Cloudflare.
- **Action Taken:** We completely preserved the exact ytm_bridge.exe from the stable backup to ensure Listen Along works flawlessly. The experimental installer changes were bundled around this pristine stable bridge.
