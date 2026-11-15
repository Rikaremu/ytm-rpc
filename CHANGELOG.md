# YTM-RPC Project Changelog
## Date: 2026-09-17

### Added
- **Smart Browser Detection:** The installer now detects which Chromium-based browsers (Chrome, Edge, Brave, etc.) and Firefox are installed on the system, and dynamically suggests installing the extension to them.
- **Dynamic Installation UI:** The installer UI now shows 'Also install to Firefox' and 'Also install to Chromium' buttons next to the Close button, based on what the user is currently missing.
- **Access Denied Retry Loop:** The uninstaller now catches PermissionError (Code 5) when trying to delete the ytm-rpc roaming folder. It retries automatically, waiting for Windows to release file locks.
- **Uninstaller Status Freeze:** The installer UI now gracefully stops polling the bridge connection during the uninstall process so it doesn't throw a 'Bridge missing!' error while the uninstaller is deleting files.
- **Chromium Extension Fixes:** Fixed the Native Messaging host paths for Chromium browsers. Fixed the sys.executable / _MEI temp pathing issue so the bridge no longer crashes instantly when spawned by Chrome.
- **Cloudflare Endpoint Fix:** Fixed a regex bug where the Discord RPC button would accidentally point to pi.trycloudflare.com, which returned a 10005 Method Not Allowed error.

### Reverted / Master Promotion
- Attempted a Master/Slave handoff system for seamless switching between browsers. This introduced bugs into the Listen Along Server-Sent Events (SSE) logic on Cloudflare.
- **Action Taken:** We completely preserved the exact ytm_bridge.exe from the stable backup to ensure Listen Along works flawlessly. The experimental installer changes were bundled around this pristine stable bridge.
