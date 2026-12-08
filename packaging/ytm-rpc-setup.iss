; Standard Inno Setup 6 installer for Rich Presence for YouTube Music (YTM-RPC)

#ifndef AppVersion
  #define AppVersion "1.3.2.2"
#endif
#ifndef StageDir
  #define StageDir "..\build\release_build\stage"
#endif
#ifndef OutputDirPath
  #define OutputDirPath "..\dist"
#endif

[Setup]
AppId={{8E9D5C42-7B1A-4E63-9F2D-5C3A8B1F2E4D}}
AppName=Rich Presence for YouTube Music
AppVersion={#AppVersion}
AppPublisher=Rika (Rikaremu)
AppPublisherURL=https://github.com/Rikaremu/ytm-rpc
AppSupportURL=https://github.com/Rikaremu/ytm-rpc/issues
DefaultDirName={localappdata}\YTM-RPC Setup
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
LicenseFile=..\LICENSE
InfoBeforeFile=INSTALL_INFO.txt
Compression=lzma2
SolidCompression=no
WizardStyle=modern
OutputDir={#OutputDirPath}
OutputBaseFilename=ytm-rpc-setup
SetupIconFile={#StageDir}\ytm_rpc.ico
UninstallDisplayIcon={app}\ytm_setup_ui.exe
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Rika (Rikaremu)
VersionInfoProductName=Rich Presence for YouTube Music
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=Rich Presence for YouTube Music Setup
VersionInfoOriginalFileName=ytm-rpc-setup.exe
VersionInfoCopyright=Copyright (c) 2026 Rika (Rikaremu)

[Files]
Source: "{#StageDir}\ytm_setup_ui\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\bridge_dist\*"; DestDir: "{app}\bridge_dist"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#StageDir}\cloudflared.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\ytm-rpc-extension-ff.zip"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\ytm-rpc-extension-chrome.zip"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\THIRD_PARTY_LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\PRIVACY_POLICY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#StageDir}\ytm_rpc.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{userprograms}\YTM-RPC Setup"; Filename: "{app}\ytm_setup_ui.exe"; IconFilename: "{app}\ytm_rpc.ico"

[Run]
Filename: "{app}\ytm_setup_ui.exe"; Description: "Launch YTM-RPC Setup"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\ytm_setup_ui.exe"; Parameters: "--uninstall-bridge"; Flags: runhidden; RunOnceId: "RemoveYtmRpcBridge"
