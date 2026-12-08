#!/usr/bin/env python3
"""
Build script for Rich Presence for YouTube Music (YTM-RPC).

Builds:
  1. ytm_bridge (--onedir, --noupx, custom icon + Windows VersionInfo)
  2. ytm_setup_ui (--onedir, --noupx, custom icon + Windows VersionInfo)
  3. dist/ytm-rpc-setup.exe via Inno Setup 6 wrapping both runtimes + assets
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST_DIR = os.path.join(ROOT, "dist")
BUILD_DIR = os.path.join(ROOT, "build", "release_build")
STAGE_DIR = os.path.join(BUILD_DIR, "stage")
ISS_PATH = os.path.join(ROOT, "packaging", "ytm-rpc-setup.iss")


def read_app_version() -> str:
    src = open(os.path.join(ROOT, "installer.py"), encoding="utf-8").read()
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', src, re.M)
    assert m, "APP_VERSION not found in installer.py"
    return m.group(1)


def version_tuple4(ver: str) -> tuple[int, int, int, int]:
    parts = [int(x) for x in ver.strip().lstrip("vV").split(".")]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts[:4])


def write_version_info(path: str, version: str, description: str, internal_name: str, orig_filename: str):
    v4 = version_tuple4(version)
    v_str = ".".join(str(x) for x in v4)
    content = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v4},
    prodvers={v4},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          '040904B0',
          [
            StringStruct('CompanyName', 'Rika (Rikaremu)'),
            StringStruct('FileDescription', '{description}'),
            StringStruct('FileVersion', '{v_str}'),
            StringStruct('InternalName', '{internal_name}'),
            StringStruct('LegalCopyright', 'Copyright (c) 2026 Rika (Rikaremu). All Rights Reserved.'),
            StringStruct('OriginalFilename', '{orig_filename}'),
            StringStruct('ProductName', 'Rich Presence for YouTube Music'),
            StringStruct('ProductVersion', '{version}')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def build_ico(out_ico: str):
    src_png = os.path.join(ROOT, "extension", "icon.png")
    if not os.path.isfile(src_png):
        src_png = os.path.join(ROOT, "extension", "icons", "icon128.png")
    with Image.open(src_png) as im:
        im = im.convert("RGBA")
        im.save(out_ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def find_iscc() -> str:
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        shutil.which("iscc"),
        os.path.join(local, "Programs", "Inno Setup 6", "ISCC.exe"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    raise FileNotFoundError("Inno Setup 6 (ISCC.exe) not found.")


def stage_extension_zips(stage_dir: str):
    ext_dir = os.path.join(ROOT, "extension")
    files = ["background.js", "content.js", "popup.html", "popup.js"]
    icons = ["icon16.png", "icon32.png", "icon48.png", "icon96.png", "icon128.png"]
    for mname, zname in [
        ("manifest-ff.json", "ytm-rpc-extension-ff.zip"),
        ("manifest-chrome.json", "ytm-rpc-extension-chrome.zip"),
    ]:
        zp = os.path.join(stage_dir, zname)
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(os.path.join(ext_dir, mname), "manifest.json")
            for f in files:
                zf.write(os.path.join(ext_dir, f), f)
            for ic in icons:
                zf.write(os.path.join(ext_dir, "icons", ic), f"icons/{ic}")


def run(cmd: list[str]):
    print(">>", " ".join(cmd))
    subprocess.check_call(cmd)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    version = read_app_version()
    iscc = find_iscc()
    print(f"Building YTM-RPC v{version} using {iscc}")

    if os.path.exists(BUILD_DIR):
        shutil.rmtree(BUILD_DIR)
    os.makedirs(STAGE_DIR, exist_ok=True)
    os.makedirs(DIST_DIR, exist_ok=True)

    ico_path = os.path.join(STAGE_DIR, "ytm_rpc.ico")
    build_ico(ico_path)

    ver_bridge = os.path.join(BUILD_DIR, "version_bridge.txt")
    ver_setup = os.path.join(BUILD_DIR, "version_setup.txt")
    write_version_info(ver_bridge, version, "YTM-RPC Companion Bridge", "ytm_bridge", "ytm_bridge.exe")
    write_version_info(ver_setup, version, "YTM-RPC Setup", "ytm_setup_ui", "ytm_setup_ui.exe")

    # 1. Build ytm_bridge (--onedir, --noupx, icon, VersionInfo)
    run([
        sys.executable, "-m", "PyInstaller",
        "--onedir", "--noconsole", "--noupx", "--clean",
        "--name", "ytm_bridge",
        "--icon", ico_path,
        "--version-file", ver_bridge,
        "--distpath", os.path.join(BUILD_DIR, "pyi_dist"),
        "--workpath", os.path.join(BUILD_DIR, "bridge_work"),
        "--specpath", os.path.join(BUILD_DIR, "bridge_spec"),
        os.path.join(ROOT, "bridge", "ytm_bridge.py"),
    ])

    # 2. Build ytm_setup_ui (--onedir, --noupx, icon, VersionInfo)
    run([
        sys.executable, "-m", "PyInstaller",
        "--onedir", "--noconsole", "--noupx", "--clean",
        "--name", "ytm_setup_ui",
        "--icon", ico_path,
        "--version-file", ver_setup,
        "--distpath", os.path.join(BUILD_DIR, "pyi_dist"),
        "--workpath", os.path.join(BUILD_DIR, "setup_work"),
        "--specpath", os.path.join(BUILD_DIR, "setup_spec"),
        os.path.join(ROOT, "installer.py"),
    ])

    # 3. Stage files for Inno Setup
    shutil.copytree(os.path.join(BUILD_DIR, "pyi_dist", "ytm_bridge"), os.path.join(STAGE_DIR, "bridge_dist"))
    shutil.copytree(os.path.join(BUILD_DIR, "pyi_dist", "ytm_setup_ui"), os.path.join(STAGE_DIR, "ytm_setup_ui"))
    shutil.copy2(os.path.join(ROOT, "bridge", "cloudflared.exe"), os.path.join(STAGE_DIR, "cloudflared.exe"))
    shutil.copy2(os.path.join(ROOT, "THIRD_PARTY_LICENSES.txt"), os.path.join(STAGE_DIR, "THIRD_PARTY_LICENSES.txt"))
    shutil.copy2(os.path.join(ROOT, "LICENSE"), os.path.join(STAGE_DIR, "LICENSE"))
    shutil.copy2(os.path.join(ROOT, "PRIVACY_POLICY.md"), os.path.join(STAGE_DIR, "PRIVACY_POLICY.md"))
    stage_extension_zips(STAGE_DIR)

    # Keep dist/ytm_bridge/ synced for easy inspection / Microsoft developer submission
    dist_bridge_dir = os.path.join(DIST_DIR, "ytm_bridge")
    if os.path.exists(dist_bridge_dir):
        shutil.rmtree(dist_bridge_dir)
    shutil.copytree(os.path.join(STAGE_DIR, "bridge_dist"), dist_bridge_dir)

    # 4. Compile single-file Inno Setup installer -> dist/ytm-rpc-setup.exe
    run([
        iscc,
        f"/DAppVersion={version}",
        f"/DStageDir={STAGE_DIR}",
        f"/DOutputDirPath={DIST_DIR}",
        ISS_PATH,
    ])

    setup_exe = os.path.join(DIST_DIR, "ytm-rpc-setup.exe")
    bridge_exe = os.path.join(dist_bridge_dir, "ytm_bridge.exe")
    print(f"\n[OK] Built {setup_exe} ({os.path.getsize(setup_exe)} bytes)")
    print(f"     SHA-256: {sha256_file(setup_exe)}")
    print(f"[OK] Built {bridge_exe} ({os.path.getsize(bridge_exe)} bytes)")
    print(f"     SHA-256: {sha256_file(bridge_exe)}")


if __name__ == "__main__":
    main()
