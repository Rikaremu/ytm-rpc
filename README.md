# Rich Presence for YouTube Music (YTM-RPC)

Display what you are listening to on **YouTube Music** (and optionally **YouTube**) as your live **Discord Rich Presence**, complete with host-synced **Listen Along** and **Watch Together** for friends.

---

## Features

- **Live Discord Rich Presence:** Displays track title, artist, album tooltip (`large_text` reserved strictly for real albums), artwork thumbnail, accurate timestamps, playback speed (`1.25x`, `1.5x`, etc.), and `🔴 LIVE` / `⏪ DVR` indicators.
- **Spotify-Style Pause & 5-Minute Session Memory:** Pauses cleanly hide the Discord status card (preventing stale/green fallback timers) while keeping Listen Along friends connected (`⏸ Host paused`) and preserving your total listened timer for up to 5 minutes.
- **Listen Along & Watch Together:** Shares a one-click Cloudflare Quick Tunnel link on Discord with a web player for friends (no extension needed on the viewer's side):
  - Zero-reload toggle between compact **Audio Only** and **16:9 Theater Video** (auto-expands for regular `youtube.com` videos), plus a saved local volume slider & mute button.
  - Sub-second precision sync with initial buffering compensation, playback speed matching, live drift telemetry, and a debounced live listener counter (`🎧 X listening`) shown on Discord.
- **Full Livestream & DVR Rewind Sync:** Detects YouTube Music 24/7 livestreams automatically via YouTube metadata (`isLiveNow`) and calibrates each viewer's live edge so rewinding hours back in DVR or jumping back to LIVE stays in sync.
- **Host Ad Guard:** Ignores YouTube player ad segments (`.ad-showing`) so ads never overwrite your Discord card or broadcast fake durations.
- **Toolbar Mini-Player Popup:** Shows current artwork, progress scrub bar, Play/Pause/Prev/Next controls, Stop/Resume RPC, **Listen Along** toggle, and opt-in **YouTube.com Support**.

---

## Security & Privacy

- **Zero Telemetry or Developer Servers:** Everything runs locally between your browser, the local companion bridge (`ytm_bridge.exe`), and your local Discord Desktop client.
- **Localhost-Only Sync Server (`127.0.0.1`):** WebSocket upgrades enforce strict `Origin` matching (blocking Cross-Site WebSocket Hijacking), omit wildcard CORS headers, and serve the sync player with `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and an exact SHA-256 `Content-Security-Policy`.
- **Authenticated Local IPC & Safe File Extraction:** Master/Slave local UDP forwarding uses a per-session 256-bit `.ipc_token`, input fields and YouTube CDN URLs are strictly validated, native frames are size-capped, and archive extraction validates paths against Zip Slip traversal.
- **Instant Tunnel Teardown:** Turning off **Listen Along** immediately kills `cloudflared` and returns `CLEAR` to any active polls.
- **Minimal Extension Permissions:** Only `nativeMessaging`, `storage`, `*://music.youtube.com/*`, and `*://www.youtube.com/*` — read the full [Privacy Policy](PRIVACY_POLICY.md).

---

## Installation (Windows)

1. Download **`ytm-rpc-setup.exe`** from the latest [GitHub Release](https://github.com/Rikaremu/ytm-rpc/releases/latest).
2. Run **`ytm-rpc-setup.exe`** and click **Install Bridge** (installs `ytm_bridge.exe`, optional `cloudflared.exe`, and browser Native Messaging host keys in `HKCU`).
3. Add the browser extension:
   - **Firefox (Developer Edition / Nightly, or upcoming AMO release):** Click **Install (Firefox)** in Setup to install `ytm-rpc@rika.xpi`. *(Official Firefox Add-ons & Chrome Web Store listings are currently in submission/review.)*
   - **Chrome / Edge / Brave:** Click **Install (Chromium)** in Setup, open `chrome://extensions` (or `edge://extensions`), enable **Developer mode**, click **Load unpacked**, and select `%APPDATA%\ytm-rpc\chrome-extension`.
4. Open [music.youtube.com](https://music.youtube.com) and play a track — your Discord Rich Presence updates automatically.

### Verifying Downloads (SHA-256 & VirusTotal)

You can verify `ytm-rpc-setup.exe` against [SHA256SUMS.txt](SHA256SUMS.txt) before running it:

```powershell
Get-FileHash -Algorithm SHA256 .\ytm-rpc-setup.exe
```

<!-- LATEST_VERIFICATION_START -->
- **Latest Release (`v1.2.0` — `ytm-rpc-setup.exe`):**
  - **SHA-256:** `c8dabbee2bd79312699988ab1d835ee21d0b74cf05f7b7577cd999b256283308`
  - **VirusTotal Scan:** [View live report](https://www.virustotal.com/gui/file/c8dabbee2bd79312699988ab1d835ee21d0b74cf05f7b7577cd999b256283308)
<!-- LATEST_VERIFICATION_END -->

> *Note: `ytm-rpc-setup.exe` is an unsigned PyInstaller (`--onefile`) bundle compiled directly from the public source in this repository. Unsigned PyInstaller binaries can occasionally trigger heuristic false positives on minor antivirus engines — feel free to audit the code or build it yourself.*

---

## Repository Structure

```text
ytm-rpc/
├── bridge/
│   ├── ytm_bridge.py        # Native messaging host, Discord IPC, WS+HTTP sync server & tunnel manager
│   └── config.json          # Default companion settings
├── extension/               # Browser extension source (content script, background worker, popup UI)
├── source/                  # Mirrored build sources synced with installer & bridge
├── installer.py             # Windows GUI Setup / Repair / Uninstaller
├── PRIVACY_POLICY.md        # Extension & companion app privacy disclosures
├── CHANGELOG.md             # Release history
└── LICENSE                  # Source-Available Freeware License (All Rights Reserved)
```

---

## Contributing

Bug reports, feature ideas, and pull requests are always welcome!

- Found a bug or YouTube Music layout change? Open an [Issue](https://github.com/Rikaremu/ytm-rpc/issues).
- Want to submit a fix or improvement? Feel free to fork this repository on GitHub and open a Pull Request back to `Rikaremu/ytm-rpc`. *(By submitting a PR, you agree to Section 4 of [LICENSE](LICENSE).)*

---

## License & Trademarks

**Free for Personal Use — Source-Available (All Rights Reserved).**

You are welcome to download, run, and inspect YTM-RPC for personal, non-commercial use. However, **you may NOT copy, modify, fork for distribution, redistribute, repackage, or use any code or assets from this project in commercial, corporate, or third-party projects without prior written permission from Rika (`Rikaremu`).** See [LICENSE](LICENSE) for full terms.

*YTM-RPC is an independent, unofficial project and is not affiliated with or endorsed by Google LLC, YouTube, Discord Inc., or Cloudflare, Inc. Provided "as is" without warranty.*
