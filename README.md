# Rich Presence for YouTube Music (YTM-RPC)

Shows what you are playing on YouTube Music (and optionally YouTube) as your Discord Rich Presence, with host-synced Listen Along and Watch Together links for friends.

## What it does

- Displays track title, artist, album tooltip (only on real albums), artwork, progress timestamps, playback speed (`1.25x`, `1.5x`, etc.), and `LIVE` / DVR indicators on Discord.
- Hides the Discord status card while paused (like Spotify) so it does not leave a stale timer up, while keeping Listen Along viewers connected and remembering your total listened time for up to 5 minutes.
- Hosts a Listen Along and Watch Together web page over a Cloudflare Quick Tunnel so friends can click the Discord button and join with no browser extension installed. Viewers can switch between compact audio mode and 16:9 video mode without reloading, adjust their own volume, and stay synced to your seeks, playback speed, and pauses. Discord also shows how many listeners are connected.
- Detects 24/7 YouTube Music livestreams via YouTube metadata (`isLiveNow`) and tracks the live edge so rewinding hours back in DVR or jumping back to live stays in sync.
- Ignores YouTube ad segments (`.ad-showing`) so ads do not replace your Discord status or broadcast ad durations.
- Includes a toolbar popup with artwork, a scrubbable progress bar, Play/Pause/Prev/Next buttons, Stop/Resume RPC, a Listen Along toggle, and an opt-in switch for regular `youtube.com` videos.

## Security and privacy

Everything runs locally between your browser, the companion bridge (`ytm_bridge.exe`), and your Discord Desktop client. There are no developer servers, analytics, or tracking.

- The local sync server binds only to `127.0.0.1`, checks the WebSocket `Origin` header to block cross-site WebSocket hijacking, omits wildcard CORS headers, and serves the listener page with `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and a SHA-256 `Content-Security-Policy`.
- Local Master/Slave UDP forwarding uses a per-session 256-bit `.ipc_token`, input fields and YouTube CDN URLs are validated, native messaging frames are capped in size, and zip extraction checks against path traversal.
- Turning off Listen Along kills `cloudflared` immediately and sends `CLEAR` to active polls.
- The extension only requests `nativeMessaging`, `storage`, `*://music.youtube.com/*`, and `*://www.youtube.com/*`. Full details are in [PRIVACY_POLICY.md](PRIVACY_POLICY.md).

## Installation (Windows)

1. Download `ytm-rpc-setup.exe` from the latest [GitHub Release](https://github.com/Rikaremu/ytm-rpc/releases/latest).
2. Run `ytm-rpc-setup.exe` and click Install Bridge. This installs `ytm_bridge.exe`, optional `cloudflared.exe`, and the browser Native Messaging host registry keys in `HKCU`.
3. Add the extension to your browser (official Firefox Add-ons and Chrome Web Store listings are currently in review):
   - Firefox: click Install (Firefox) in Setup to load `ytm-rpc@rika.xpi`.
   - Chrome, Edge, or Brave: click Install (Chromium) in Setup, open `chrome://extensions` (or `edge://extensions`), turn on Developer mode, click Load unpacked, and select `%APPDATA%\ytm-rpc\chrome-extension`.
4. Open [music.youtube.com](https://music.youtube.com) and play a track. Discord updates automatically.

### Verifying downloads

You can check `ytm-rpc-setup.exe` against [SHA256SUMS.txt](SHA256SUMS.txt) in PowerShell before running it:

```powershell
Get-FileHash -Algorithm SHA256 .\ytm-rpc-setup.exe
```

<!-- LATEST_VERIFICATION_START -->
- Latest release (`v1.2.0`, `ytm-rpc-setup.exe`)
  - SHA-256: `c8dabbee2bd79312699988ab1d835ee21d0b74cf05f7b7577cd999b256283308`
  - VirusTotal: [View report](https://www.virustotal.com/gui/file/c8dabbee2bd79312699988ab1d835ee21d0b74cf05f7b7577cd999b256283308)
<!-- LATEST_VERIFICATION_END -->

`ytm-rpc-setup.exe` is an unsigned PyInstaller (`--onefile`) binary built from the source in this repo. Unsigned PyInstaller builds often trigger false positives on a few minor antivirus engines, so you can inspect the code or build it yourself if you prefer.

## Project layout

```text
ytm-rpc/
├── bridge/
│   ├── ytm_bridge.py        # Native messaging host, Discord IPC, WS+HTTP sync server & tunnel manager
│   └── config.json          # Default companion settings
├── extension/               # Browser extension source (content script, background worker, popup UI)
├── source/                  # Mirrored build sources synced with installer & bridge
├── installer.py             # Windows GUI Setup / Repair / Uninstaller
├── PRIVACY_POLICY.md          # Extension & companion app privacy disclosures
├── CHANGELOG.md               # Release history
├── LICENSE                    # Source-Available Freeware License (All Rights Reserved)
└── THIRD_PARTY_LICENSES.txt   # Upstream open-source license notices
```

## Contributing

Bug reports, feature ideas, and pull requests are welcome.

- Found a bug or a YouTube Music layout change? Open an [Issue](https://github.com/Rikaremu/ytm-rpc/issues).
- Want to submit a fix or improvement? Fork this repo on GitHub and open a pull request back to `Rikaremu/ytm-rpc`. Submitting a PR means you agree to Section 4 of [LICENSE](LICENSE).
- If you find YTM-RPC useful and want to leave an optional tip, you can support the project on [Buy Me a Coffee](https://buymeacoffee.com/rikarem).

## License

Free for personal use, source-available, all rights reserved.

You can download, run, and read YTM-RPC for personal, non-commercial use. You may not copy, modify, fork for distribution, redistribute, repackage, or use any code or assets from this project in commercial, corporate, or third-party projects without written permission from Rika (`Rikaremu`). See [LICENSE](LICENSE) for the full terms.

YTM-RPC is an independent, unofficial project and is not affiliated with or endorsed by Google LLC, YouTube, Discord Inc., or Cloudflare, Inc. Provided "as is" without warranty.
