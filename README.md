# Rich Presence for YouTube Music (YTM-RPC)

Shows what you are playing on YouTube Music (and optionally YouTube) as your Discord Rich Presence, with host-synced Listen Along and Watch Together links for friends.

## What it does

- Displays track title, artist, artwork, progress timestamps, playback speed (`1.25x`, `1.5x`, etc.), and `LIVE` / DVR indicators on Discord.
- Hides the Discord status card while paused so it does not leave a stale timer up, while keeping Listen Along viewers connected and remembering your total listened time for up to 5 minutes.
- Optionally hosts a Listen Along and Watch Together web page over a Cloudflare Quick Tunnel (disabled by default; enable it in the extension Settings, with an optional Room Password) so friends can click the Discord button and join with no browser extension installed. Viewers can switch between compact audio mode and 16:9 video mode without reloading, adjust their own volume, and stay synced to your seeks, playback speed, and pauses. Discord also shows how many listeners are connected.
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
2. Run `ytm-rpc-setup.exe`. This installs the **YTM-RPC Setup** app (with a Start Menu shortcut) and launches it when you click Finish.
   - Because `ytm-rpc-setup.exe` is unsigned, Windows Defender SmartScreen may show a "Windows protected your PC" warning. If it does, click **More info** and then **Run anyway**.
3. Inside **YTM-RPC Setup**, click **Install Bridge** (or **Update** if upgrading). This installs `ytm_bridge.exe`, optional `cloudflared.exe`, and the browser Native Messaging host registry keys in `HKCU`.
4. Install the browser extension from your browser's add-on store (or click the Install button in YTM-RPC Setup):
   - Chrome, Edge, Brave, Vivaldi, Opera, or Opera GX: [Chrome Web Store](https://chromewebstore.google.com/detail/rich-presence-for-youtube/iogpfpofcagdabgihekncnbibccecabn)
   - Firefox or Zen Browser: [Firefox Add-ons](https://addons.mozilla.org/en-US/firefox/addon/rika-ytm-rpc/)
5. Open [music.youtube.com](https://music.youtube.com) and play a track. Discord updates automatically.

To uninstall everything later, remove **Rich Presence for YouTube Music** from Windows Settings (Installed Apps / Control Panel). That removes both YTM-RPC Setup and the companion bridge files and registry keys automatically (then remove the extension from your browser).

### Verifying downloads

You can check `ytm-rpc-setup.exe` against [SHA256SUMS.txt](SHA256SUMS.txt) in PowerShell before running it:

```powershell
Get-FileHash -Algorithm SHA256 .\ytm-rpc-setup.exe
```

<!-- LATEST_VERIFICATION_START -->
- Latest release (`v1.3.2.2`, `ytm-rpc-setup.exe`)
  - SHA-256: `27211d2cc964f6af31b260f2c0312c7d8279e35e65f0b2e8f5c8685744080464`
  - VirusTotal: [View report](https://www.virustotal.com/gui/file/27211d2cc964f6af31b260f2c0312c7d8279e35e65f0b2e8f5c8685744080464)
<!-- LATEST_VERIFICATION_END -->

`ytm-rpc-setup.exe` is an unsigned Inno Setup installer built from the source in this repo. Unsigned Windows binaries can occasionally trigger heuristic warnings on a few antivirus engines, so you can inspect the code or build it yourself using `packaging/build_release.py`.

## Project layout

```text
ytm-rpc/
├── bridge/
│   ├── ytm_bridge.py        # Native messaging host, Discord IPC, WS+HTTP sync server & tunnel manager
│   └── config.json          # Default companion settings
├── extension/               # Browser extension source (content script, background worker, popup UI)
├── installer.py             # Windows GUI Setup / Repair / Uninstaller
├── packaging/               # Inno Setup script & reproducible release build script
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
