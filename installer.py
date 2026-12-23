"""
YTM-RPC Installer
"""
import os, sys, json, shutil, winreg, threading, datetime, webbrowser
import tkinter as tk
from tkinter import ttk, messagebox

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if getattr(sys, "frozen", False):
    ASSETS  = sys._MEIPASS
    EXE_DIR = os.path.dirname(sys.executable)
else:
    ASSETS  = os.path.dirname(os.path.abspath(__file__))
    EXE_DIR = ASSETS

def find_asset(name):
    for base in (ASSETS, EXE_DIR):
        p = os.path.join(base, name)
        if os.path.exists(p): return p
    return None

APPDATA       = os.environ.get("APPDATA", EXE_DIR)
INSTALL_DIR   = os.path.join(APPDATA, "ytm-rpc")
APP_VERSION   = "1.5.0"
VERSION_FILE  = os.path.join(INSTALL_DIR, "version.txt")
BRIDGE_LOG_FILE = os.path.join(INSTALL_DIR, "ytm_bridge.log")
HOST_DIR      = os.path.join(APPDATA, "Mozilla", "NativeMessagingHosts")
MANIFEST_PATH = os.path.join(HOST_DIR, "ytm_rpc_host.json")
REGISTRY_KEY  = r"Software\Mozilla\NativeMessagingHosts\ytm_rpc_host"
EXT_ID        = "ytm-rpc@rika"
EXT_XPI_NAME  = f"{EXT_ID}.xpi"
FF_PROFILES   = os.path.join(APPDATA, "Mozilla", "Firefox", "Profiles")
AMO_STORE_URL = "https://addons.mozilla.org/en-US/firefox/addon/rika-ytm-rpc/"
CWS_STORE_URL = "https://chromewebstore.google.com/detail/rich-presence-for-youtube/iogpfpofcagdabgihekncnbibccecabn"

# Extension IDs the Chromium host manifest always trusts (dev unpacked key + permanent Chrome Web Store ID).
CHROME_EXT_IDS = {
    "pijjmcleegkdnlhgjofbnedmpjcmnoaj",
    "iogpfpofcagdabgihekncnbibccecabn",
}
HOST_NAME      = "ytm_rpc_host"
# Registry keys do_install writes for each browser's native messaging host.
NATIVE_HOST_REG_KEYS = [
    REGISTRY_KEY,
    r"Software\Google\Chrome\NativeMessagingHosts\ytm_rpc_host",
    r"Software\Microsoft\Edge\NativeMessagingHosts\ytm_rpc_host",
    r"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\ytm_rpc_host",
    r"Software\Vivaldi\NativeMessagingHosts\ytm_rpc_host",
]
FF_MANIFEST_PATH     = os.path.join(HOST_DIR, "ytm_rpc_host_ff.json")
CHROME_MANIFEST_PATH = os.path.join(HOST_DIR, "ytm_rpc_host_chrome.json")
HOST_MANIFEST_FILES = [
    MANIFEST_PATH,  # legacy single-manifest name from older installers
    FF_MANIFEST_PATH,
    CHROME_MANIFEST_PATH,
]

def _registry_key_exists(key_path):
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
        winreg.CloseKey(k)
        return True
    except OSError: return False

def bridge_installed():
    if not os.path.exists(os.path.join(INSTALL_DIR, "ytm_bridge.exe")): return False
    return any(_registry_key_exists(k) for k in NATIVE_HOST_REG_KEYS)

def _parse_version(ver):
    if not ver or not isinstance(ver, str):
        return (0,)
    parts = []
    for seg in ver.strip().lstrip("vV").split("."):
        try:
            parts.append(int(seg))
        except ValueError:
            parts.append(0)
    return tuple(parts) or (0,)

def get_installed_version():
    try:
        with open(VERSION_FILE, "r", encoding="utf-8") as f:
            v = f.read().strip()
            return v or None
    except OSError:
        return None

def bridge_update_available():
    if not bridge_installed():
        return False, None
    cur = get_installed_version()
    if cur is None:
        return True, None
    return _parse_version(cur) < _parse_version(APP_VERSION), cur

def has_local_install_files():
    """True if the install folder still has files, i.e. there is something for Uninstall to remove.
    (Dangling registry/manifest entries alone don't count: Install rewrites them and Uninstall
    clears them, but they aren't a user-visible install.)"""
    try:
        return os.path.isdir(INSTALL_DIR) and bool(os.listdir(INSTALL_DIR))
    except OSError:
        return True

def chromium_profile_roots():
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    return {
        "Chrome": os.path.join(local, "Google", "Chrome", "User Data"),
        "Edge": os.path.join(local, "Microsoft", "Edge", "User Data"),
        "Brave": os.path.join(local, "BraveSoftware", "Brave-Browser", "User Data"),
        "Vivaldi": os.path.join(local, "Vivaldi", "User Data"),
        "Opera": os.path.join(roaming, "Opera Software", "Opera Stable"),
        "Opera GX": os.path.join(roaming, "Opera Software", "Opera GX Stable"),
    }

def gecko_profile_roots():
    return {
        "Firefox": FF_PROFILES,
        "Zen": os.path.join(APPDATA, "zen", "Profiles"),
    }

def _norm_path(p):
    """Normalise a Windows path for comparison (case, slashes, trailing sep, \\\\?\\ prefix)."""
    if not p: return ""
    p = str(p)
    if p.startswith("\\\\?\\"): p = p[4:]
    return os.path.normcase(os.path.normpath(p))

def _is_valid_chromium_ext_id(ext_id):
    return isinstance(ext_id, str) and len(ext_id) == 32 and all("a" <= c <= "p" for c in ext_id)

def _resolve_chromium_ext_dir(base_path, prof, ext_id, raw_path):
    """Resolve a Chromium extension's directory on disk (handles both unpacked absolute paths
    and Web Store relative paths under <profile>/Extensions/<raw_path>)."""
    if not raw_path:
        return ""
    raw_path = str(raw_path)
    if raw_path.startswith("\\\\?\\"):
        raw_path = raw_path[4:]
    if os.path.isabs(raw_path):
        return raw_path
    # Chrome stores Web Store relative paths as "<ext_id>\\<version>" under <profile>\\Extensions\\
    cand = os.path.join(base_path, prof, "Extensions", raw_path)
    if os.path.isdir(cand):
        return cand
    return os.path.join(base_path, prof, "Extensions", ext_id, raw_path)

_ALLOWED_EXT_NAMES = {"Rich Presence for YouTube Music", "YouTube Music Discord RPC"}
_BROAD_HOST_PATTERNS = {"<all_urls>", "*://*/*", "http://*/*", "https://*/*"}


def _dir_is_ytm_rpc_extension(ext_dir):
    """Verify an on-disk Chromium extension directory is YTM-RPC by checking manifest name,
    scoped YouTube host permissions, and an explicit connectNative('ytm_rpc_host') call."""
    manifest_file = os.path.join(ext_dir, "manifest.json")
    if not os.path.isfile(manifest_file):
        return False
    try:
        with open(manifest_file, "r", encoding="utf-8", errors="ignore") as f:
            manifest = json.load(f)
    except Exception:
        return False
    if not isinstance(manifest, dict):
        return False
    if manifest.get("name") not in _ALLOWED_EXT_NAMES:
        return False
    perms = manifest.get("permissions") or []
    if not isinstance(perms, list) or "nativeMessaging" not in perms:
        return False
    host_pats = []
    hp = manifest.get("host_permissions") or []
    if isinstance(hp, list):
        host_pats.extend(str(p) for p in hp)
    host_pats.extend(str(p) for p in perms if "://" in str(p) or str(p) == "<all_urls>")
    if any(p in _BROAD_HOST_PATTERNS for p in host_pats):
        return False
    if not any("music.youtube.com" in p or "youtube.com" in p for p in host_pats):
        return False

    bg = manifest.get("background") or {}
    bg_files = []
    if isinstance(bg, dict):
        sw = bg.get("service_worker")
        if isinstance(sw, str):
            bg_files.append(sw)
        scripts = bg.get("scripts")
        if isinstance(scripts, list):
            bg_files.extend(s for s in scripts if isinstance(s, str))
    needles = (f'connectNative("{HOST_NAME}")', f"connectNative('{HOST_NAME}')")
    for rel in bg_files:
        bg_path = os.path.join(ext_dir, rel)
        if not os.path.isfile(bg_path):
            continue
        try:
            with open(bg_path, "r", encoding="utf-8", errors="ignore") as f:
                src = f.read()
            if any(n in src for n in needles):
                return True
        except Exception:
            continue
    return False

def scan_chromium_extensions():
    """Return (browsers_found, detected_ext_ids) across Chrome, Edge, and Brave profiles.
    Detects:
      - installer's unpacked folder (%APPDATA%\\ytm-rpc\\chrome-extension) if manifest.json exists,
      - known official IDs in CHROME_EXT_IDS (if not a stale deleted unpacked folder),
      - any locally loaded unpacked or store build whose on-disk manifest/background targets ytm_rpc_host."""
    browsers = []
    detected_ids = set()

    ext_dir = os.path.join(INSTALL_DIR, "chrome-extension")
    ext_dir_norm = _norm_path(ext_dir)
    ext_dir_valid = os.path.isfile(os.path.join(ext_dir, "manifest.json"))

    for browser_name, base_path in chromium_profile_roots().items():
        if not os.path.isdir(base_path): continue
        found_in_browser = False
        try:
            profiles = [d for d in os.listdir(base_path) if d == "Default" or d.startswith("Profile ")]
        except Exception: continue
        # Opera and Opera GX store Preferences and Extensions directly in the root folder
        if any(os.path.isfile(os.path.join(base_path, pf)) for pf in ("Secure Preferences", "Preferences")):
            profiles.insert(0, "")
        for prof in profiles:
            for pref_name in ("Secure Preferences", "Preferences"):
                pref_path = os.path.join(base_path, prof, pref_name)
                if not os.path.isfile(pref_path): continue
                try:
                    with open(pref_path, "r", encoding="utf-8", errors="ignore") as f:
                        data = json.load(f)
                except Exception: continue
                exts = (data.get("extensions") or {}).get("settings") or {}
                for ext_id, info in exts.items():
                    if not isinstance(info, dict): continue
                    raw_path = info.get("path", "")
                    resolved_dir = _resolve_chromium_ext_dir(base_path, prof, ext_id, raw_path)
                    by_path = ext_dir_valid and _norm_path(raw_path) == ext_dir_norm
                    by_id = (
                        ext_id in CHROME_EXT_IDS
                        and bool(resolved_dir)
                        and os.path.isfile(os.path.join(resolved_dir, "manifest.json"))
                    )
                    by_manifest = bool(resolved_dir) and _dir_is_ytm_rpc_extension(resolved_dir)
                    if by_path or by_id or by_manifest:
                        found_in_browser = True
                        if _is_valid_chromium_ext_id(ext_id):
                            detected_ids.add(ext_id)
        if found_in_browser:
            browsers.append(browser_name)
    return browsers, detected_ids

def get_installed_extensions():
    installed = []
    for browser_name, prof_root in gecko_profile_roots().items():
        if os.path.isdir(prof_root):
            try:
                for prof in os.listdir(prof_root):
                    if os.path.exists(os.path.join(prof_root, prof, "extensions", EXT_XPI_NAME)):
                        installed.append(browser_name)
                        break
            except Exception:
                pass

    chromium_browsers, _ = scan_chromium_extensions()
    installed.extend(chromium_browsers)
    return installed

def detect_state():
    b = bridge_installed()
    exts = get_installed_extensions()
    e = len(exts) > 0
    if b and e: return "BOTH", exts
    if b: return "BRIDGE_ONLY", exts
    if e: return "EXT_ONLY", exts
    return "FRESH", exts

def _safe_extract_zip(zip_path, dest_dir):
    """Extract zip entries only inside dest_dir, rejecting path-traversal (Zip Slip)."""
    import zipfile
    base_real = os.path.realpath(dest_dir)
    with zipfile.ZipFile(zip_path, "r") as z:
        for member in z.infolist():
            target_real = os.path.realpath(os.path.join(base_real, member.filename))
            if target_real != base_real and not target_real.startswith(base_real + os.sep):
                raise ValueError(f"Unsafe zip member path: {member.filename!r}")
        z.extractall(base_real)


def sync_chrome_host_manifest(log=None):
    """Ensure ytm_rpc_host_chrome.json includes every detected YTM-RPC Chromium extension ID.
    Returns True if the manifest file was written/updated, False if already up to date."""
    _, detected_ids = scan_chromium_extensions()
    allowed_origins = [f"chrome-extension://{eid}/" for eid in sorted(CHROME_EXT_IDS | detected_ids)]
    manifest_chrome = {
        "name": HOST_NAME,
        "description": "YouTube Music Discord RPC",
        "path": os.path.join(INSTALL_DIR, "ytm_bridge.exe"),
        "type": "stdio",
        "allowed_origins": allowed_origins,
    }
    try:
        if os.path.isfile(CHROME_MANIFEST_PATH):
            with open(CHROME_MANIFEST_PATH, "r", encoding="utf-8") as f:
                if json.load(f) == manifest_chrome:
                    return False
    except Exception:
        pass
    os.makedirs(HOST_DIR, exist_ok=True)
    with open(CHROME_MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest_chrome, f, indent=2)
    if log:
        log(f"Updated Chromium manifest allowed_origins: {CHROME_MANIFEST_PATH}")
    return True


def _cleanup_old_backups(target_dir):
    """Best-effort cleanup of leftover *.old.* rename-aside files/folders from prior locked updates."""
    if not os.path.isdir(target_dir):
        return
    try:
        for entry in os.listdir(target_dir):
            if ".old." not in entry:
                continue
            p = os.path.join(target_dir, entry)
            try:
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
            except OSError:
                pass
    except OSError:
        pass


def _pause_host_manifests():
    """Temporarily rename host manifests so open browsers cannot auto-respawn ytm_bridge.exe
    while files in INSTALL_DIR are being replaced."""
    paused = []
    for mpath in HOST_MANIFEST_FILES:
        if os.path.isfile(mpath):
            tmp = mpath + ".updating"
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
                os.replace(mpath, tmp)
                paused.append((mpath, tmp))
            except OSError:
                pass
    return paused


def _restore_host_manifests(paused, keep_backups=False):
    for orig, tmp in paused:
        if not os.path.exists(tmp):
            continue
        try:
            if keep_backups and not os.path.exists(orig):
                os.replace(tmp, orig)
            else:
                os.remove(tmp)
        except OSError:
            pass


def _copy_file_with_retry(src, dst, log):
    import time
    for attempt in range(4):
        try:
            shutil.copy2(src, dst)
            return
        except OSError:
            if attempt == 1:
                kill_bridge(log)
            if attempt < 3:
                log(f"Waiting for file locks before replacing {os.path.basename(dst)}...")
                time.sleep(0.6)
    # Windows NTFS allows renaming a locked/in-use executable aside so the fresh copy can take its place
    if os.path.exists(dst):
        aside = f"{dst}.old.{os.getpid()}.{int(time.time())}"
        log(f"Renaming locked {os.path.basename(dst)} aside to complete update...")
        os.replace(dst, aside)
    shutil.copy2(src, dst)


def _replace_dir_with_retry(src_dir, dst_dir, log):
    import time
    if os.path.exists(dst_dir):
        removed = False
        for attempt in range(4):
            try:
                shutil.rmtree(dst_dir)
                removed = True
                break
            except OSError:
                if attempt == 1:
                    kill_bridge(log)
                if attempt < 3:
                    log(f"Waiting for file locks before replacing {os.path.basename(dst_dir)}...")
                    time.sleep(0.6)
        if not removed and os.path.exists(dst_dir):
            aside = f"{dst_dir}.old.{os.getpid()}.{int(time.time())}"
            log(f"Renaming locked {os.path.basename(dst_dir)} aside to complete update...")
            os.replace(dst_dir, aside)
    shutil.copytree(src_dir, dst_dir)


def do_install(log):
    log("=== Starting Installation / Repair ===")
    paused_manifests = _pause_host_manifests()
    install_succeeded = False
    try:
        kill_bridge(log)
        log("Creating install directory...")
        os.makedirs(INSTALL_DIR, exist_ok=True)
        _cleanup_old_backups(INSTALL_DIR)
        bridge_dir = find_asset("bridge_dist")
        if bridge_dir and os.path.isdir(bridge_dir):
            bridge_exe = os.path.join(bridge_dir, "ytm_bridge.exe")
            if not os.path.isfile(bridge_exe):
                raise FileNotFoundError("ytm_bridge.exe not found inside bridge_dist.")
            _copy_file_with_retry(bridge_exe, os.path.join(INSTALL_DIR, "ytm_bridge.exe"), log)
            internal_src = os.path.join(bridge_dir, "_internal")
            if os.path.isdir(internal_src):
                _replace_dir_with_retry(internal_src, os.path.join(INSTALL_DIR, "_internal"), log)
            log("Installed ytm_bridge.exe and runtime files")
        else:
            bridge_src = find_asset("ytm_bridge.exe")
            if not bridge_src: raise FileNotFoundError("ytm_bridge.exe not found in bundle.")
            _copy_file_with_retry(bridge_src, os.path.join(INSTALL_DIR, "ytm_bridge.exe"), log)
            log("Copied ytm_bridge.exe")
        cf_src = find_asset("cloudflared.exe")
        if cf_src:
            _copy_file_with_retry(cf_src, os.path.join(INSTALL_DIR, "cloudflared.exe"), log)
            log("Copied cloudflared.exe (listen-along support)")
        notices_src = find_asset("THIRD_PARTY_LICENSES.txt")
        if notices_src:
            shutil.copy2(notices_src, os.path.join(INSTALL_DIR, "THIRD_PARTY_LICENSES.txt"))
            log("Copied THIRD_PARTY_LICENSES.txt")
        ext_src_ff = find_asset("ytm-rpc-extension-ff.zip")
        ext_src_chrome = find_asset("ytm-rpc-extension-chrome.zip")
        if ext_src_ff and os.path.exists(ext_src_ff):
            shutil.copy2(ext_src_ff, os.path.join(INSTALL_DIR, EXT_XPI_NAME))
        if ext_src_chrome and os.path.exists(ext_src_chrome):
            chrome_dir = os.path.join(INSTALL_DIR, "chrome-extension")
            os.makedirs(chrome_dir, exist_ok=True)
            _safe_extract_zip(ext_src_chrome, chrome_dir)
            log("Extracted Chromium extension to " + chrome_dir)
        config_path = os.path.join(INSTALL_DIR, "config.json")
        if not os.path.exists(config_path):
            cfg = {
                "client_id": "1549427679470817280",
                "youtube_client_id": "1585392184134340731",
                "sync_port": 28452,
            }
            with open(config_path, "w", encoding="utf-8") as f: json.dump(cfg, f, indent=2)
            log(f"Generated default config.json at {config_path}")
        else: log("Kept existing config.json")
        os.makedirs(HOST_DIR, exist_ok=True)
        manifest_ff = {
            "name": HOST_NAME,
            "description": "YouTube Music Discord RPC",
            "path": os.path.join(INSTALL_DIR, "ytm_bridge.exe"),
            "type": "stdio",
            "allowed_extensions": [EXT_ID]
        }
        with open(FF_MANIFEST_PATH, "w", encoding="utf-8") as f:
            json.dump(manifest_ff, f, indent=2)
        log(f"Generated Firefox manifest: {FF_MANIFEST_PATH}")
        sync_chrome_host_manifest(log)
        for reg_key in NATIVE_HOST_REG_KEYS:
            target_manifest = FF_MANIFEST_PATH if reg_key == REGISTRY_KEY else CHROME_MANIFEST_PATH
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_key) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, target_manifest)
        log("Registered native host keys in Windows Registry (HKCU).")
        with open(VERSION_FILE, "w", encoding="utf-8") as f:
            f.write(APP_VERSION + "\n")
        log(f"Recorded installed version: v{APP_VERSION}")
        install_succeeded = True
        log("Done!")
    finally:
        _restore_host_manifests(paused_manifests, keep_backups=not install_succeeded)

def _kill_processes_in_dir(exe_names, target_dir, log):
    import subprocess
    CREATE_NO_WINDOW = 0x08000000
    if isinstance(exe_names, str):
        exe_names = [exe_names]
    norm_dir = os.path.normpath(target_dir).rstrip("\\/") + os.sep
    ps_script = (
        "$dir = $env:YTM_KILL_DIR; "
        "$names = $env:YTM_KILL_NAMES.Split(','); "
        "$killed = 0; "
        "foreach ($n in $names) { "
        "  Get-CimInstance Win32_Process -Filter (\"Name='\" + $n + \"'\") -ErrorAction SilentlyContinue | "
        "  Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($dir, [System.StringComparison]::OrdinalIgnoreCase) } | "
        "  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $killed++ } "
        "}; "
        "Write-Output $killed"
    )
    env = dict(os.environ)
    env["YTM_KILL_DIR"] = norm_dir
    env["YTM_KILL_NAMES"] = ",".join(exe_names)
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True, text=True, env=env, creationflags=CREATE_NO_WINDOW, timeout=15,
        )
        lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
        cnt = int(lines[-1]) if lines else 0
        label = " / ".join(exe_names)
        if cnt > 0:
            log(f"-> Terminated {cnt} {label} process(es) inside {target_dir}.")
        else:
            log(f"-> No active {label} found inside {target_dir}.")
        return cnt, res.returncode == 0
    except Exception as e:
        log(f"-> Scoped lookup failed ({e}).")
        return 0, False


def kill_bridge(log):
    import subprocess
    import time
    CREATE_NO_WINDOW = 0x08000000

    log("Checking for running bridge processes...")
    # Strictly terminate only ytm_bridge.exe and cloudflared.exe inside INSTALL_DIR
    _, ok = _kill_processes_in_dir(["ytm_bridge.exe", "cloudflared.exe"], INSTALL_DIR, log)
    if not ok:
        res1 = subprocess.run(["taskkill", "/F", "/T", "/IM", "ytm_bridge.exe"], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        if res1.returncode == 0:
            log("-> Terminated ytm_bridge.exe process tree successfully.")
        else:
            log(f"-> No active ytm_bridge.exe found (Code {res1.returncode}).")
    time.sleep(0.5)

def do_uninstall(log):
    import time
    errors = []
    access_denied = False

    # Remove host manifests FIRST so open browsers cannot auto-respawn ytm_bridge.exe while deleting files
    for manifest_file in HOST_MANIFEST_FILES:
        for cand in (manifest_file, manifest_file + ".updating"):
            if os.path.exists(cand):
                try:
                    os.remove(cand)
                    log(f"Deleted manifest file: {cand}")
                except Exception as e:
                    errors.append(str(e))
                    log(f"WARNING: {e}")

    # Kill bridge after manifests are removed so its files aren't locked or respawned
    kill_bridge(log)

    if os.path.exists(INSTALL_DIR):
        for _retry in range(4):
            try:
                shutil.rmtree(INSTALL_DIR)
                log(f"Deleted entire directory tree: {INSTALL_DIR}")
                break
            except PermissionError as e:
                log(f"Access Denied on rmtree, retrying in 1.5s...")
                time.sleep(1.5)
                if _retry == 3:
                    access_denied = True
                    errors.append(str(e))
                    log(f"WARNING: {e}")
            except Exception as e:
                log(f"Error on rmtree, retrying in 1.5s...")
                time.sleep(1.5)
                if _retry == 3:
                    errors.append(str(e))
                    log(f"WARNING: {e}")

    for reg_key in NATIVE_HOST_REG_KEYS:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, reg_key)
            log(f"Deleted Registry Key: HKCU\\{reg_key}")
        except FileNotFoundError:
            pass
        except Exception as e:
            errors.append(str(e))
            log(f"WARNING: {e}")

    if access_denied:
        raise PermissionError(
            "Could not remove some files (Access Denied).\n\n"
            "Try right-clicking the installer and selecting 'Run as administrator'."
        )
    if errors:
        raise RuntimeError("Uninstall completed with warnings:\n" + "\n".join(errors))
    log("Uninstall complete!")

def open_chrome_extension_instructions(on_launched=None):
    webbrowser.open(CWS_STORE_URL)
    if on_launched:
        on_launched()

def open_extension_installer(on_launched=None):
    webbrowser.open(AMO_STORE_URL)
    if on_launched:
        on_launched()


def _redact_diagnostic_text(text):
    """Strip local usernames, Cloudflare tunnel tokens, JWTs, and password values from diagnostics."""
    import re
    if not text:
        return ""
    out = re.sub(r"[A-Za-z]:\\Users\\[^\\\r\n]+", r"%USERPROFILE%", text, flags=re.IGNORECASE)
    out = re.sub(r"eyJ[A-Za-z0-9_\-]{16,}(?:\.[A-Za-z0-9_\-]+)*", "<REDACTED_TOKEN>", out)
    out = re.sub(r"(?i)(token|password|secret)\s*[:=]\s*\S+", r"\1=<REDACTED>", out)
    return out


def _detect_discord_ipc_pipes():
    pipes = []
    try:
        for entry in os.scandir(r"\\?\pipe"):
            if entry.name.startswith("discord-ipc-"):
                pipes.append(entry.name)
    except OSError:
        pass
    return sorted(pipes)


def build_diagnostics_text(installer_logs=None, max_bridge_lines=35):
    """Build a redacted plain-text diagnostic report suitable for sharing in bug reports."""
    state, exts = detect_state()
    inst_ver = get_installed_version() or "not recorded"
    pipes = _detect_discord_ipc_pipes()
    lines = [
        f"=== YTM-RPC Diagnostics ({datetime.datetime.now():%Y-%m-%d %H:%M:%S}) ===",
        f"Setup version:      v{APP_VERSION}",
        f"Installed bridge:   v{inst_ver}",
        f"Install state:      {state}",
        f"Detected browsers:  {', '.join(exts) if exts else 'None'}",
        f"Bridge executable:  {'present' if os.path.isfile(os.path.join(INSTALL_DIR, 'ytm_bridge.exe')) else 'missing'}",
        f"cloudflared.exe:    {'present' if os.path.isfile(os.path.join(INSTALL_DIR, 'cloudflared.exe')) else 'missing'}",
        f"Discord IPC pipes:  {', '.join(pipes) if pipes else 'none detected (Discord closed?)'}",
    ]
    if installer_logs:
        lines.append("\n--- Setup Log (last 20 lines) ---")
        lines.extend(installer_logs[-20:])
    if os.path.isfile(BRIDGE_LOG_FILE):
        try:
            with open(BRIDGE_LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                tail = f.read().splitlines()[-max_bridge_lines:]
            lines.append(f"\n--- ytm_bridge.log (last {len(tail)} lines) ---")
            lines.extend(tail)
        except OSError as e:
            lines.append(f"\n--- ytm_bridge.log (unreadable: {e}) ---")
    else:
        lines.append("\n--- ytm_bridge.log (not created yet) ---")
    return _redact_diagnostic_text("\n".join(lines))



BG, CARD, BORDER = "#0e0e0e", "#161616", "#252525"
FG, FG_DIM, FG_MED = "#e8e8e8", "#555", "#888"
RED, GREEN, YELLOW = "#e53535", "#1db954", "#f0a500"
FONT = "Segoe UI"

def _lighten(h):
    h = h.lstrip("#"); r,g,b = int(h[:2],16),int(h[2:4],16),int(h[4:],16)
    return f"#{min(r+28,255):02x}{min(g+28,255):02x}{min(b+28,255):02x}"

def mkbtn(parent, text, cmd, bg=RED, fg="white", state="normal", **kw):
    b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg,
                  activebackground=_lighten(bg), activeforeground=fg,
                  relief="flat", font=(FONT, 9, "bold"), cursor="hand2",
                  padx=16, pady=7, state=state, bd=0, **kw)
    b.bind("<Enter>", lambda e: b.configure(bg=_lighten(bg)))
    b.bind("<Leave>", lambda e: b.configure(bg=bg))
    return b

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("YTM-RPC Setup")
        self.configure(bg=BG)
        self.resizable(False, False)
        ico_path = find_asset("ytm_rpc.ico")
        if ico_path:
            try:
                self.iconbitmap(ico_path)
            except Exception:
                pass
        self._log_lines = []
        self._build_ui()
        self.eval("tk::PlaceWindow . center")
        self._live_poll_paused = False
        self.after(50, self._refresh_state)
        self.after(2000, self._live_polling)

    def _live_polling(self):
        # ONLY do checks if the app is currently in a FULL install state (BOTH) 
        # and no installation/uninstallation is actively running.
        if not self._live_poll_paused and getattr(self, "_last_state", None) == "BOTH":
            state, exts = detect_state()
            if state != getattr(self, "_last_state", None) or exts != getattr(self, "_last_exts", None):
                self._log(f"State dynamically changed to {state} {exts}")
                if bridge_installed():
                    sync_chrome_host_manifest(self._log)
                self._render_state(state, exts)
        self.after(2000, self._live_polling)

    def _build_ui(self):
        # Header
        hdr = tk.Frame(self, bg=BG)
        hdr.pack(fill="x", padx=24, pady=(22,0))
        tk.Label(hdr, text="YouTube Music", bg=BG, fg=RED,
                 font=(FONT, 18, "bold")).pack(anchor="w")
        tk.Label(hdr, text="Discord Rich Presence", bg=BG, fg=FG,
                 font=(FONT, 13)).pack(anchor="w")

        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=24, pady=14)

        # Status card
        card = tk.Frame(self, bg=CARD, padx=18, pady=14)
        card.pack(fill="x", padx=24)
        row = tk.Frame(card, bg=CARD); row.pack(fill="x")
        self._dot = tk.Label(row, text="●", bg=CARD, fg=FG_DIM, font=(FONT, 13))
        self._dot.pack(side="left")
        self._status_title = tk.Label(row, text="Checking...", bg=CARD, fg=FG,
                                      font=(FONT, 10, "bold"))
        self._status_title.pack(side="left", padx=(8,0))
        self._status_body = tk.Label(card, text="", bg=CARD, fg=FG_MED,
                                     font=(FONT, 9), justify="left", wraplength=390, anchor="w")
        self._status_body.pack(fill="x", pady=(6,0))

        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=24, pady=14)

        # Button row
        self._btn_row = tk.Frame(self, bg=BG)
        self._btn_row.pack(padx=24, fill="x")

        # Progress bar (hidden until needed)
        style = ttk.Style(self); style.theme_use("clam")
        style.configure("Y.Horizontal.TProgressbar",
                        troughcolor=CARD, background=RED,
                        bordercolor=BG, lightcolor=RED, darkcolor=RED)
        self._pb = ttk.Progressbar(self, length=420, mode="indeterminate",
                                   style="Y.Horizontal.TProgressbar")

        # Log section
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=24, pady=(14,0))
        log_hdr = tk.Frame(self, bg=BG); log_hdr.pack(fill="x", padx=24, pady=(6,0))
        tk.Label(log_hdr, text="Installation log", bg=BG, fg=FG_DIM,
                 font=(FONT, 8)).pack(side="left")
        self._diag_btn = tk.Button(log_hdr, text="Copy diagnostics", bg=BG, fg=FG_DIM,
                                   relief="flat", font=(FONT, 8), cursor="hand2",
                                   command=self._copy_diagnostics, bd=0)
        self._diag_btn.pack(side="right")
        tk.Button(log_hdr, text="Bridge log", bg=BG, fg=FG_DIM, relief="flat",
                  font=(FONT, 8), cursor="hand2", command=self._open_bridge_log, bd=0
                  ).pack(side="right", padx=(8, 8))
        self._copy_btn = tk.Button(log_hdr, text="Copy log", bg=BG, fg=FG_DIM,
                                   relief="flat", font=(FONT, 8), cursor="hand2",
                                   command=self._copy_log, bd=0)
        self._copy_btn.pack(side="right")
        tk.Button(log_hdr, text="Show / Hide", bg=BG, fg=FG_DIM, relief="flat",
                  font=(FONT, 8), cursor="hand2", command=self._toggle_log, bd=0
                  ).pack(side="right", padx=(0, 8))
        self._log_frame = tk.Frame(self, bg=BG)
        self._log_txt = tk.Text(self._log_frame, width=56, height=7,
                                bg="#0a0a0a", fg="#555", font=("Consolas", 8),
                                relief="flat", state="disabled", bd=0, padx=8, pady=6)
        self._log_txt.pack(padx=24, pady=(4,0))
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=24, pady=(8,0))

        # Footer
        tk.Label(self, text=f"Install path: {INSTALL_DIR}", bg=BG, fg=FG_DIM,
                 font=(FONT, 7)).pack(pady=(8, 16))

        self._write_log(f"YTM-RPC Installer  -  {datetime.datetime.now():%Y-%m-%d %H:%M:%S}")
        self._write_log(f"Install dir: {INSTALL_DIR}")

    def _clear_btns(self):
        for w in self._btn_row.winfo_children(): w.destroy()

    def _refresh_state(self):
        self._clear_btns()
        self._log("Detecting installation state...")
        if bridge_installed():
            sync_chrome_host_manifest(self._log)
        state, exts = detect_state()
        self._log(f"State: {state}, Browsers: {', '.join(exts) if exts else 'None'}")
        self._render_state(state, exts)

    def _render_state(self, state, exts):
        self._last_state = state
        self._last_exts = exts
        self._clear_btns()
        ext_list_str = ", ".join(exts) if exts else "None"
        
        available_chromium = [name for name, path in chromium_profile_roots().items() if os.path.exists(path)]
        
        available_gecko = [name for name, path in gecko_profile_roots().items() if os.path.isdir(path)]
        show_ff = (not available_gecko and "Firefox" not in exts) or any(b not in exts for b in available_gecko)
        show_chr = False
        if len(available_chromium) > 0:
            if not all(b in exts for b in available_chromium):
                show_chr = True

        needs_update, old_ver = bridge_update_available()
        ver_label = f"v{old_ver} -> v{APP_VERSION}" if old_ver else f"v{APP_VERSION}"

        def render_buttons():
            if show_ff:
                mkbtn(self._btn_row, "  Install (Firefox)  ", lambda: open_extension_installer(on_launched=self._ext_launched)).pack(side="left")
            if show_chr:
                mkbtn(self._btn_row, "  Install (Chromium)  ", lambda: open_chrome_extension_instructions(on_launched=self._ext_launched), bg="#4285F4").pack(side="left", padx=(10 if show_ff else 0, 0))
            if state != "FRESH":
                if needs_update:
                    mkbtn(self._btn_row, "  Update  ", self._do_repair, bg=GREEN, fg="white").pack(side="left", padx=(10 if (show_ff or show_chr) else 0, 0))
                else:
                    mkbtn(self._btn_row, "  Repair  ", self._do_repair, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10 if (show_ff or show_chr) else 0, 0))
                mkbtn(self._btn_row, "  Uninstall  ", self._do_uninstall, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10,0))

        if state == "FRESH":
            self._dot.configure(fg=FG_DIM)
            self._status_title.configure(text="Not installed", fg=FG)
            self._status_body.configure(text="The bridge and extensions are not installed on this system.")
            mkbtn(self._btn_row, "  Install Bridge  ", self._do_install).pack(side="left")

        elif state == "BRIDGE_ONLY":
            self._dot.configure(fg=YELLOW)
            if needs_update:
                self._status_title.configure(text=f"Update available ({ver_label})", fg="#4da3ff")
                self._status_body.configure(text=f"An older bridge is installed and no browser extension was detected. Click 'Update' to upgrade to v{APP_VERSION}.")
            else:
                self._status_title.configure(text="Bridge installed, extension missing", fg=YELLOW)
                self._status_body.configure(text="The native bridge is installed, but the extension has not been detected in any browser profiles.")
            render_buttons()

        elif state == "EXT_ONLY":
            self._dot.configure(fg=YELLOW)
            self._status_title.configure(text="Extension installed, bridge missing", fg=YELLOW)
            self._status_body.configure(text=f"The extension is installed in ({ext_list_str}), but the native bridge is not installed yet. Click 'Install Bridge' below to connect it.")
            mkbtn(self._btn_row, "  Install Bridge  ", self._do_install, bg=YELLOW, fg="#111").pack(side="left")
            # Only offer Uninstall when there are actually bridge files to remove.
            if has_local_install_files():
                mkbtn(self._btn_row, "  Uninstall  ", self._do_uninstall, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10,0))

        elif state == "BOTH":
            if needs_update:
                self._dot.configure(fg="#4da3ff")
                self._status_title.configure(text=f"Update available ({ver_label})", fg="#4da3ff")
                self._status_body.configure(text=f"An older version of the bridge is installed. Click 'Update' to upgrade to v{APP_VERSION} (extension in: {ext_list_str}).")
            else:
                self._dot.configure(fg=GREEN)
                self._status_title.configure(text=f"Fully installed (v{APP_VERSION})", fg=FG)
                self._status_body.configure(text=f"The companion bridge is installed. The extension is installed in: {ext_list_str}.")
            render_buttons()

    # Install
    def _do_install(self):
        self._live_poll_paused = True
        self._clear_btns()
        self._pb.pack(padx=24, pady=(0,4))
        self._pb.start(10)
        threading.Thread(target=self._run_install, daemon=True).start()

    def _run_install(self):
        try:
            do_install(self._log)
            self.after(0, self._install_done)
        except Exception as e:
            self._log(f"ERROR: {e}")
            self.after(0, self._install_error, str(e))


    def _do_repair(self):
        self._clear_btns()
        self._pb.pack(padx=24, pady=(0,4))
        self._pb.start(10)
        self._live_poll_paused = True
        threading.Thread(target=self._run_repair, daemon=True).start()

    def _run_repair(self):
        try:
            do_install(self._log)
            self.after(0, self._repair_done)
        except Exception as e:
            self._log(f"ERROR: {e}")
            self.after(0, self._install_error, str(e))

    def _repair_done(self):
        self._pb.stop(); self._pb.pack_forget()
        self._live_poll_paused = False
        self._log("Repair complete.")
        self._refresh_state()
        
    def _install_done(self):
        self._pb.stop(); self._pb.pack_forget()
        self._live_poll_paused = False
        self._dot.configure(fg=GREEN)
        self._status_title.configure(text="Bridge installed!", fg=FG)
        self._clear_btns()
        
        available_chromium = [name for name, path in chromium_profile_roots().items() if os.path.exists(path)]
        exts = get_installed_extensions()
        
        available_gecko = [name for name, path in gecko_profile_roots().items() if os.path.isdir(path)]
        show_ff = (not available_gecko and "Firefox" not in exts) or any(b not in exts for b in available_gecko)
        show_chr = False
        if len(available_chromium) > 0:
            if not all(b in exts for b in available_chromium):
                show_chr = True

        if exts and (show_ff or show_chr):
            self._status_body.configure(text=f"Bridge installed and connected to {', '.join(exts)}! You can close this window, or install to another browser below.")
        elif exts:
            self._status_body.configure(text=f"Bridge installed and connected to {', '.join(exts)}. Open YouTube Music and play a song to see it in Discord.")
        else:
            self._status_body.configure(text="Click an 'Install' button below to add the extension to your browser.")
                
        if show_ff:
            mkbtn(self._btn_row, "  Install (Firefox)  ", lambda: open_extension_installer(on_launched=self._ext_launched)).pack(side="left")
        if show_chr:
            mkbtn(self._btn_row, "  Install (Chromium)  ", lambda: open_chrome_extension_instructions(on_launched=self._ext_launched), bg="#4285F4").pack(side="left", padx=(10 if show_ff else 0, 0))
        if exts or (not show_ff and not show_chr):
            mkbtn(self._btn_row, "  Close  ", self.destroy, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10 if (show_ff or show_chr) else 0, 0))

    def _install_error(self, err):
        self._live_poll_paused = False
        self._pb.stop(); self._pb.pack_forget()
        self._dot.configure(fg=RED)
        self._status_title.configure(text="Installation failed", fg=RED)
        self._status_body.configure(
            text=f"{err}\n\nOpen the log below and use 'Copy Log' to send us a bug report.")
        self._clear_btns()
        mkbtn(self._btn_row, "  Retry  ", self._do_install).pack(side="left")
        if not self._log_frame.winfo_ismapped(): self._toggle_log()

    # Extension install confirmation
    def _ext_launched(self):
        self._live_poll_paused = True
        self._clear_btns()
        self._dot.configure(fg=YELLOW)
        self._status_title.configure(text="Waiting for extension installation...", fg=FG)
        self._status_body.configure(
            text="Finish the installation in your browser, then come back here.\n"
                 "This screen will update automatically once detected.")
        self._pb.configure(mode="indeterminate")
        self._pb.pack(padx=24, pady=(0,4))
        self._pb.start(10)
        
        self._exts_before = get_installed_extensions()
        self._ext_poll_attempts = 0
        self._poll_extension()

    def _poll_extension(self):
        self._ext_poll_attempts += 1
        current_exts = get_installed_extensions()
        
        if len(current_exts) > len(self._exts_before):
            if bridge_installed():
                sync_chrome_host_manifest(self._log)
            self.after(0, self._ext_confirmed)
        elif self._ext_poll_attempts >= 120:
            self.after(0, self._ext_timeout)
        else:
            self.after(1000, self._poll_extension)

    def _ext_confirmed(self):
        self._pb.stop(); self._pb.pack_forget()
        self._live_poll_paused = False
        self._dot.configure(fg=GREEN)
        self._status_title.configure(text="Installation Complete!", fg=GREEN)
        self._status_body.configure(
            text="The extension has been installed.\n"
                 "Open YouTube Music and play a song to see it in Discord.")
        self._clear_btns()
        
        available_chromium = [name for name, path in chromium_profile_roots().items() if os.path.exists(path)]
        exts = get_installed_extensions()
        
        available_gecko = [name for name, path in gecko_profile_roots().items() if os.path.isdir(path)]
        show_ff = (not available_gecko and "Firefox" not in exts) or any(b not in exts for b in available_gecko)
        show_chr = False
        if len(available_chromium) > 0:
            if not all(b in exts for b in available_chromium):
                show_chr = True

        if show_ff:
            mkbtn(self._btn_row, "  Also install to Firefox  ", lambda: open_extension_installer(on_launched=self._ext_launched)).pack(side="left")
        if show_chr:
            mkbtn(self._btn_row, "  Also install to Chromium  ", lambda: open_chrome_extension_instructions(on_launched=self._ext_launched), bg="#4285F4").pack(side="left", padx=(10 if show_ff else 0, 0))
        
        mkbtn(self._btn_row, "  Close  ", self.destroy, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10 if (show_ff or show_chr) else 0, 0))

    def _ext_timeout(self):
        self._pb.stop(); self._pb.pack_forget()
        self._live_poll_paused = False
        self._dot.configure(fg=YELLOW)
        self._status_title.configure(text="Could not confirm extension install", fg=YELLOW)
        self._status_body.configure(
            text="The extension was not detected in any browser profile after 2 minutes.\n"
                 "Check your browser's extensions page to see if it installed successfully.")
        self._clear_btns()
        mkbtn(self._btn_row, "  Check Again  ", self._ext_launched).pack(side="left")
        mkbtn(self._btn_row, "  Return  ", self._refresh_state, bg="#1e1e1e", fg=FG_MED).pack(side="left", padx=(10,0))

    # Uninstall
    def _do_uninstall(self):
        self._live_poll_paused = True
        if not messagebox.askyesno("Uninstall YTM-RPC",
                                   "This will remove the bridge and all its files.\n\n"
                                   "You will need to manually remove the extension from your browsers "
                                   "(e.g. Chrome/Edge/Firefox Extensions page).\n\nContinue?"):
            self._live_poll_paused = False
            return
        self._clear_btns()
        self._pb.pack(padx=24, pady=(0,4))
        self._pb.start(10)
        threading.Thread(target=self._run_uninstall, daemon=True).start()

    def _run_uninstall(self):
        try:
            do_uninstall(self._log)
            self.after(0, self._uninstall_done)
        except Exception as e:
            self._log(f"ERROR: {e}")
            self.after(0, self._uninstall_error, str(e))

    def _uninstall_done(self):
        self._pb.stop(); self._pb.pack_forget()
        self._live_poll_paused = True
        self._last_state = "UNINSTALLED"
        self._dot.configure(fg=FG_DIM)
        self._status_title.configure(text="Uninstalled", fg=FG)
        
        exts = get_installed_extensions()
        ext_str = f" (still in {', '.join(exts)})" if exts else ""
        
        self._status_body.configure(text=f"Bridge removed. Don't forget to manually remove the extension from your browsers{ext_str}.")
        self._clear_btns()
        mkbtn(self._btn_row, "  Reinstall  ", self._do_install, bg=BORDER, fg=FG_MED).pack(side="left")

    def _uninstall_error(self, err):
        # We purposely keep self._live_poll_paused = True here so it doesn't poll mid-error
        self._last_state = "UNINSTALLED"
        self._pb.stop(); self._pb.pack_forget()
        self._dot.configure(fg=RED)
        self._status_title.configure(text="Uninstall Error", fg=RED)
        
        is_perm = "Access Denied" in err or "PermissionError" in err
        self._status_body.configure(
            text="Permission denied" if is_perm else "Uninstall had warnings",
            fg=RED if is_perm else YELLOW
        )
        self._clear_btns()
        mkbtn(self._btn_row, "  Close  ", self.destroy).pack(side="left")

    def _log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self._log_lines.append(line)
        self.after(0, self._write_log, line)

    def _write_log(self, line):
        self._log_txt.configure(state="normal")
        self._log_txt.insert("end", line + "\n")
        self._log_txt.see("end")
        self._log_txt.configure(state="disabled")

    def _toggle_log(self):
        if self._log_frame.winfo_ismapped(): self._log_frame.pack_forget()
        else: self._log_frame.pack(fill="x")

    def _copy_log(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join(self._log_lines))
        self._copy_btn.configure(text="Copied!")
        self.after(2000, lambda: self._copy_btn.configure(text="Copy log"))

    def _copy_diagnostics(self):
        diag = build_diagnostics_text(self._log_lines)
        self.clipboard_clear()
        self.clipboard_append(diag)
        self._diag_btn.configure(text="Copied!")
        self.after(2000, lambda: self._diag_btn.configure(text="Copy diagnostics"))

    def _open_bridge_log(self):
        if os.path.isfile(BRIDGE_LOG_FILE):
            try:
                os.startfile(BRIDGE_LOG_FILE)
                return
            except OSError:
                pass
        if os.path.isdir(INSTALL_DIR):
            try:
                os.startfile(INSTALL_DIR)
                return
            except OSError:
                pass
        messagebox.showinfo("Bridge Log", "No bridge log file found yet. Play a track on YouTube Music first.")

if __name__ == "__main__":
    if "--uninstall-bridge" in sys.argv:
        try:
            do_uninstall(lambda _msg: None)
        except Exception:
            pass
        sys.exit(0)
    App().mainloop()