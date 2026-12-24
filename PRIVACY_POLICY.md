# Privacy Policy - Rich Presence for YouTube Music

**Effective Date:** December 24, 2026

## 1. Overview

**Rich Presence for YouTube Music** ("the Extension") is a browser extension that reads currently playing track/video information from YouTube Music (`music.youtube.com`) and YouTube (`www.youtube.com`) so you can display it as your Discord Rich Presence and optionally share synchronized playback with friends.

We respect your privacy. The Extension operates **locally on your device** and has **no developer-operated backend servers, analytics, telemetry, or advertising**.

## 2. Information Accessed

When you play media on `music.youtube.com` or `www.youtube.com`, the Extension's content script reads only active playback metadata:
- Track or video title, artist/channel name, and album name (when provided by the player's MediaSession)
- Track artwork thumbnail URL
- Video ID and clean watch URL (`?v=...`)
- Playback state (current timestamp, duration, paused/playing status, playback speed, and livestream/DVR status)
- Up to 6 upcoming track titles, artists, and durations from the active player's Up Next queue (when rendered on the page, used only for the optional Listen Along Up Next preview)

The Extension **does not** read your browsing history, bookmarks, cookies, passwords, emails, comments, saved library playlists, watch history, or content on any other website.

## 3. How Information Is Used and Transmitted

- **Local Native Messaging (`ytm_rpc_host`):** Active playback metadata is sent strictly over your browser's local Native Messaging pipe to the companion desktop application (`ytm_bridge`) installed on your own computer.
- **Discord Rich Presence:** The local companion application forwards your active track status directly to your locally running Discord Desktop client over Discord's local IPC socket.
- **Optional Listen Along / Watch Together (Opt-In, Disabled by Default):** **Listen Along** is **disabled by default** and no Cloudflare tunnel is started unless you explicitly enable **Listen Along** in the Extension's Settings. When enabled, the local companion application hosts a local HTTP/WebSocket sync page (bound strictly to `127.0.0.1`) exposed via a temporary Cloudflare Quick Tunnel URL (or your own optional Custom Cloudflare Tunnel domain and token) shared on your Discord Rich Presence card so friends you share it with can listen or watch in sync. Anyone with the tunnel URL (who also knows the Room Password, if you enable one) can view the currently synced track title, artist, optional Host Display Name, artwork URL, playback timestamp, and Up Next queue preview, send ephemeral emoji reactions over the session WebSocket (not stored), and by default stream the video/audio directly from YouTube through YouTube's official IFrame Player API (subject to YouTube's Terms of Service). If you additionally opt into **Live Audio (WebRTC P2P)** mode in Settings, the Extension captures audio from your active YouTube Music / YouTube tab and streams it directly to listeners via peer-to-peer WebRTC (using Cloudflare/Google public STUN servers for NAT traversal; as with all P2P WebRTC connections, direct peers exchange IP candidates during setup, and strict networks automatically fall back to YouTube Sync). Disabling **Listen Along** immediately stops the Cloudflare tunnel process, closes any active WebRTC connections, clears cached tunnel state, and sends `CLEAR` to connected listeners.
- **Livestream Status Check (Companion App):** To display accurate `LIVE` status on YouTube Music streams where player UI badges are hidden, the local companion application may perform an unauthenticated public HTTP GET request to `https://www.youtube.com/watch?v=<videoId>` strictly to check broadcast status metadata (`isLiveNow`). No cookies, login tokens, or account identifiers are sent by the companion app (it is a standard direct HTTPS GET from your device to YouTube).
- **Regular YouTube Support (Opt-In):** Regular `www.youtube.com` playback tracking is **disabled by default** and only runs if you explicitly turn on **YouTube.com Support** in the Extension's Settings.

## 4. Data Storage

- **Browser Extension:** Uses `chrome.storage.local` / `browser.storage.local` solely to remember your local preferences (`listenAlong`, `listenAlongMode`, `rtcBitrate`, `maxListeners`, `youtubeEnabled`, `youtubeUseApp`, `youtubeActivityType`, `ytmApp`, `statusDisplayType`, `cleanTitles`, `showSessionTimer`, `showPaused`, `showLyricsButton`, `showPlaybackRate`, `showHostReactions`, optional `hostName`, optional `roomPasswordEnabled` / `roomPassword`, and optional `customTunnelEnabled` / `customTunnelUrl` / `customTunnelToken`). Nothing is synced to remote servers, and all extension storage is deleted immediately when you uninstall the Extension.
- **Listen Along Web Page:** Uses browser `localStorage` strictly on the listener's own device to remember local volume, personal sync offset / extra audio buffer, and beat-glow toggle preferences.
- **Local Companion App (`%APPDATA%\ytm-rpc`):** Stores only local operational files (`config.json` user settings, `version.txt` installed companion version, `session.json` 5-minute paused listening timer, size-capped rotating `ytm_bridge.log` diagnostic logs, and a random per-session `.ipc_token` for local process authentication). These files stay strictly on your device and are never uploaded.

## 5. Data Sharing & Third Parties

- We do **not** sell, rent, trade, or transfer any user data to third parties or data brokers.
- No third-party analytics SDKs, ad networks, or remote scripts are loaded or executed by the Extension.

## 6. Trademarks, Non-Affiliation & Warranty Disclaimer

- **Non-Affiliation:** Rich Presence for YouTube Music is an independent, unofficial project and is not affiliated with, endorsed by, sponsored by, or associated with Google LLC, YouTube, Discord Inc., or Cloudflare, Inc. All product names, logos, and trademarks belong to their respective owners.
- **As-Is Warranty:** THE SOFTWARE AND EXTENSION ARE PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY CLAIM, DAMAGES, OR OTHER LIABILITY ARISING FROM USE OF THE SOFTWARE.

## 7. Contact

For privacy questions or support, please open an issue at: https://github.com/Rikaremu/ytm-rpc/issues
