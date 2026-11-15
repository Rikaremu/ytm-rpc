# ============================================================
#  YouTube Music Discord RPC — One-click Setup
#  Run this once after placing the ytm-rpc folder anywhere.
#  Run in PowerShell (right-click → "Run with PowerShell")
# ============================================================

$ErrorActionPreference = "Stop"
$root      = $PSScriptRoot
$bridgeDir = Join-Path $root "bridge"
$extDir    = Join-Path $root "extension"
$hostJson  = Join-Path $bridgeDir "ytm_rpc_host.json"
$configJson = Join-Path $bridgeDir "config.json"
$batFile   = Join-Path $bridgeDir "ytm_bridge.bat"

Write-Host ""
Write-Host "  ====================================================" -ForegroundColor Cyan
Write-Host "   YouTube Music -> Discord Rich Presence Installer   " -ForegroundColor Cyan
Write-Host "  ====================================================" -ForegroundColor Cyan
Write-Host ""

# ── Step 1: Check config.json has a real client_id ──────────────────────────
$cfg = Get-Content $configJson -Raw | ConvertFrom-Json
if ($cfg.client_id -eq "YOUR_DISCORD_APPLICATION_ID_HERE" -or -not $cfg.client_id) {
    Write-Host "  [SETUP NEEDED] Discord Application ID" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "  You need a free Discord application (takes ~2 minutes):" -ForegroundColor White
    Write-Host "  1. Open https://discord.com/developers/applications" -ForegroundColor Gray
    Write-Host "  2. Click 'New Application' -> name it 'YouTube Music'" -ForegroundColor Gray
    Write-Host "  3. Copy the Application ID shown on the General page" -ForegroundColor Gray
    Write-Host "  4. Paste it below (numbers only, like: 1234567890123456789)" -ForegroundColor Gray
    Write-Host ""
    $clientId = Read-Host "  Paste your Discord Application ID"
    $clientId = $clientId.Trim()
    if ($clientId -notmatch "^\d{17,20}$") {
        Write-Host "  [ERROR] That doesn't look like a valid Application ID (should be 17-20 digits)." -ForegroundColor Red
        Write-Host "  Edit bridge\config.json manually and run this script again."
        Read-Host "  Press Enter to exit"
        exit 1
    }
    $cfg.client_id = $clientId
    $cfg | ConvertTo-Json | Set-Content -Encoding UTF8 $configJson
    Write-Host "  [OK] client_id saved." -ForegroundColor Green
} else {
    Write-Host "  [OK] client_id already configured: $($cfg.client_id)" -ForegroundColor Green
}

# ── Step 2: Find pythonw.exe ─────────────────────────────────────────────────
Write-Host ""
Write-Host "  [1/4] Locating pythonw.exe..." -ForegroundColor White

$pythonw = $null
try { $pythonw = (python -c "import sys,os; print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))") 2>$null } catch {}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    try { $pythonw = (Get-Command pythonw -ErrorAction Stop).Path } catch {}
}
if (-not $pythonw -or -not (Test-Path $pythonw)) {
    Write-Host "  [ERROR] pythonw.exe not found. Make sure Python 3.9+ is installed." -ForegroundColor Red
    Read-Host "  Press Enter to exit"; exit 1
}
Write-Host "  [OK] Found: $pythonw" -ForegroundColor Green

# ── Step 3: Write ytm_bridge.bat with correct python path ───────────────────
Write-Host ""
Write-Host "  [2/4] Writing bridge launcher..." -ForegroundColor White

$batContent = "@echo off`r`n`"$pythonw`" `"%~dp0ytm_bridge.py`"`r`n"
$batContent | Set-Content -Encoding ASCII $batFile
Write-Host "  [OK] $batFile" -ForegroundColor Green

# ── Step 4: Write ytm_rpc_host.json with correct bat path ───────────────────
Write-Host ""
Write-Host "  [3/4] Writing native messaging manifest..." -ForegroundColor White

$escapedBat = $batFile -replace "\\", "\\"
$hostContent = @"
{
  "name": "ytm_rpc_host",
  "description": "YouTube Music Discord Rich Presence bridge",
  "path": "$escapedBat",
  "type": "stdio",
  "allowed_extensions": ["ytm-rpc@rika"]
}
"@
$hostContent | Set-Content -Encoding UTF8 $hostJson
Write-Host "  [OK] $hostJson" -ForegroundColor Green

# ── Step 5: Register in Windows Registry ────────────────────────────────────
Write-Host ""
Write-Host "  [4/4] Registering with Firefox (Windows Registry)..." -ForegroundColor White

$regKey = "HKCU:\Software\Mozilla\NativeMessagingHosts\ytm_rpc_host"
New-Item -Path $regKey -Force | Out-Null
Set-ItemProperty -Path $regKey -Name "(default)" -Value $hostJson
Write-Host "  [OK] Registry key created." -ForegroundColor Green

# ── Step 6: Verify pypresence ────────────────────────────────────────────────
Write-Host ""
Write-Host "  [+] Checking pypresence..." -ForegroundColor White
$pypresent = & python -c "import pypresence; print('OK')" 2>&1
if ($pypresent -eq "OK") {
    Write-Host "  [OK] pypresence installed." -ForegroundColor Green
} else {
    Write-Host "  [!] pypresence missing, installing..." -ForegroundColor Yellow
    pip install pypresence --quiet
    Write-Host "  [OK] pypresence installed." -ForegroundColor Green
}

# ── Done! Instructions ───────────────────────────────────────────────────────
Write-Host ""
Write-Host "  ====================================================" -ForegroundColor Green
Write-Host "   Setup complete!  One more step in Firefox:         " -ForegroundColor Green
Write-Host "  ====================================================" -ForegroundColor Green
Write-Host ""
Write-Host "  1. Open Firefox" -ForegroundColor White
Write-Host "  2. Go to: about:debugging" -ForegroundColor Cyan
Write-Host "  3. Click 'This Firefox' in the left sidebar" -ForegroundColor White
Write-Host "  4. Click 'Load Temporary Add-on...'" -ForegroundColor White
Write-Host "  5. Navigate to and select:" -ForegroundColor White
Write-Host "     $extDir\manifest.json" -ForegroundColor Cyan
Write-Host ""
Write-Host "  NOTE: Temporary addons unload on Firefox restart." -ForegroundColor Yellow
Write-Host "  To make it permanent, see the README for packaging" -ForegroundColor Yellow
Write-Host "  as a signed extension (or use about:config to allow" -ForegroundColor Yellow
Write-Host "  unsigned addons — xpinstall.signatures.required=false)" -ForegroundColor Yellow
Write-Host ""
Write-Host "  Then open YouTube Music and play a song. Done!" -ForegroundColor Green
Write-Host ""
Read-Host "  Press Enter to close"
