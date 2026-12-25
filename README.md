# Rich Presence for YouTube Music (YTM-RPC)

Shows what you are playing on YouTube Music (and optionally YouTube) as your Discord Rich Presence, with host-synced Listen Along and Watch Together links for friends.

## What it does

- Displays track title (or artist/app name right in Discord's member list), artist, album metadata, clickable artwork and title links, speed-scaled progress timestamps, optional playback speed tags (`1.25x`, `1.5x`, etc.), optional clean track titles, and `LIVE` / DVR indicators on Discord.
- Hides the Discord status card while paused by default so it does not leave a stale timer up (or optionally keeps it visible with a `Paused` badge that auto-clears after 10 minutes idle), while keeping Listen Along viewers connected and remembering your total listened time for up to 5 minutes.
- Optionally hosts a Listen Along and Watch Together web page over a Cloudflare Quick Tunnel or your own Custom Cloudflare Tunnel (disabled by default; enable it in the extension Settings, with an optional Room Password, Host Display Name, and editable Max Listeners) so friends can click the Discord button and join with no browser extension installed:
  - **YT Sync (Default, Recommended):** Syncs friends through YouTube's embed with native `0.05x` speed locking (`0.25x-2.00x`), smooth `±0.05x` PLL drift correction for in-between speeds (e.g. `1.69x`), WebSocket `RTT / 2` latency compensation, and a personal Sync Offset slider (`T`). Zero host upload bandwidth; works behind any ISP/CGNAT.
  - **Live Audio (WebRTC P2P, Opt-In Beta):** Captures audio directly from your host tab and streams Hi-Fi stereo Opus (`96k` / `128k` / `192k`) over a `1->4->16` peer relay tree with subtree-preserving healing, desktop-first / mobile leaf-only placement, depth-aware lip-sync when watching muted video (`V`), Beat Glow, and automatic fallback to YT Sync on strict networks.
  - Viewers can switch between compact audio mode and 16:9 video mode without reloading, adjust their own volume, send floating emoji reactions (which can also appear subtly on the host's YTM tab, toggleable), preview the upcoming queue, and stay synced to your seeks, playback speed, and pauses. Discord also shows how many listeners are connected.
- Detects 24/7 YouTube Music livestreams via YouTube metadata (`isLiveNow`) and tracks the live edge so rewinding hours back in DVR or jumping back to live stays in sync.
- Detects YouTube ad segments (`.ad-showing`) so ads do not replace your Discord status or broadcast ad durations, and automatically mutes Live Audio WebRTC streams while an ad is playing on the host.
- Includes a toolbar popup with artwork, a scrubbable progress bar, Play/Pause/Prev/Next buttons, Stop/Resume RPC, quick Listen Along toggle, live Discord/Listen Along status with one-click Copy Link, Discord status controls (App Name, Sidebar Display, Session Timer, Show When Paused, Playback Speed Badge, Clean Track Titles, Search Lyrics button), Listen Along settings (Sync Mode, Audio Quality, Max Listeners, On-Screen Reactions, Host Display Name, Room Password, Custom Tunnel), optional browser keyboard shortcuts, and opt-in regular `youtube.com` video support.

## Security and privacy

Everything runs locally between your browser, the companion bridge (`ytm_bridge.exe`), and your Discord Desktop client. There are no developer servers, analytics, or tracking.

- The local sync server binds only to `127.0.0.1`, checks the WebSocket `Origin` header to block cross-site WebSocket hijacking, omits wildcard CORS headers, and serves the listener page with `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and a SHA-256 `Content-Security-Policy`.
- Local Master/Slave UDP forwarding uses a per-session 256-bit `.ipc_token`, input fields and YouTube CDN URLs are validated, native messaging frames are capped in size, and zip extraction checks against path traversal.
- Turning off Listen Along kills `cloudflared` immediately, closes any active WebRTC peer connections, and sends `CLEAR` to connected listeners.
- The extension only requests `nativeMessaging`, `storage`, `scripting` (Chrome MV3, solely to attach to already-open YouTube tabs on install/update without requiring a tab refresh), `*://music.youtube.com/*`, and `*://www.youtube.com/*`. Optional **Live Audio (WebRTC P2P)** mode is off by default and uses public STUN servers (`stun.cloudflare.com`, `stun.l.google.com`) only when explicitly enabled. Full details are in [PRIVACY_POLICY.md](PRIVACY_POLICY.md).

## Installation (Windows)

1. Download `ytm-rpc-setup.exe` from the latest [GitHub Release](https://github.com/Rikaremu/ytm-rpc/releases/latest).
2. Run `ytm-rpc-setup.exe` and click **Install Bridge** (or **Update** if upgrading). This installs `ytm_bridge.exe`, optional `cloudflared.exe`, and the browser Native Messaging host registry keys in `HKCU`.
   - Because `ytm-rpc-setup.exe` is unsigned, Windows Defender SmartScreen may show a "Windows protected your PC" warning. If it does, click **More info** and then **Run anyway**.
3. Install the browser extension from your browser's add-on store (or click the Install button in Setup):
   - Chrome, Edge, Brave, Vivaldi, Opera, or Opera GX: [Chrome Web Store](https://chromewebstore.google.com/detail/rich-presence-for-youtube/iogpfpofcagdabgihekncnbibccecabn)
   - Firefox or Zen Browser: [Firefox Add-ons](https://addons.mozilla.org/en-US/firefox/addon/rika-ytm-rpc/)
4. Open [music.youtube.com](https://music.youtube.com) and play a track. Discord updates automatically.

### Verifying downloads

You can check `ytm-rpc-setup.exe` against [SHA256SUMS.txt](SHA256SUMS.txt) in PowerShell before running it:

```powershell
Get-FileHash -Algorithm SHA256 .\ytm-rpc-setup.exe
```

<!-- LATEST_VERIFICATION_START -->
- Latest release (`v1.5.2`, `ytm-rpc-setup.exe`)
  - SHA-256: `896958229f843e7ae59a126963d2349860b04b62876c9ca23509e64895014e42`
  - VirusTotal: [View report](https://www.virustotal.com/gui/file/896958229f843e7ae59a126963d2349860b04b62876c9ca23509e64895014e42)
<!-- LATEST_VERIFICATION_END -->

`ytm-rpc-setup.exe` is an unsigned PyInstaller (`--onefile --noupx`) installer built from the source in this repo. Unsigned Windows binaries can occasionally trigger heuristic warnings on a few antivirus engines, so you can inspect the code or build it yourself using `packaging/build_release.py`.

## Project layout

```text
ytm-rpc/
├── bridge/
│   ├── ytm_bridge.py        # Native messaging host, Discord IPC, WS+HTTP sync server & tunnel manager
│   └── config.json          # Default companion settings
├── extension/               # Browser extension source (content script, background worker, popup UI)
├── installer.py             # Windows GUI Setup / Repair / Uninstaller
├── packaging/               # Reproducible release build script (custom icon & PE VersionInfo)
├── PRIVACY_POLICY.md          # Extension & companion app privacy disclosures
├── CHANGELOG.md               # Release history
├── LICENSE                    # GNU General Public License v3.0 (GPL-3.0)
└── THIRD_PARTY_LICENSES.txt   # Upstream open-source license notices
```

## Contributing

Bug reports, feature ideas, and pull requests are welcome.

- Found a bug or a YouTube Music layout change? Open an [Issue](https://github.com/Rikaremu/ytm-rpc/issues).
- Want to submit a fix or improvement? Fork this repo on GitHub and open a pull request back to `Rikaremu/ytm-rpc`.
- If you find YTM-RPC useful and want to leave an optional tip, you can support the project on [Buy Me a Coffee](https://buymeacoffee.com/rikarem).

## License

Copyright (c) 2026 Rika (`Rikaremu`).

YTM-RPC is free software licensed under the **GNU General Public License v3.0 (GPL-3.0)**. You can use, modify, and redistribute it under the terms of [LICENSE](LICENSE); modified or redistributed versions must stay open-source under GPL-3.0 with original copyright notices intact. Bundled third-party components remain under their own licenses listed in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

YTM-RPC is an independent, unofficial project and is not affiliated with or endorsed by Google LLC, YouTube, Discord Inc., or Cloudflare, Inc. Provided "as is" without warranty.
