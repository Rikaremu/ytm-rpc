; Inno Setup script for Rich Presence for YouTube Music (YTM-RPC)
; Wraps the --onedir Setup GUI and --onedir bridge runtime in a standard Windows installer.

#ifndef AppVersion
  #define AppVersion "1.3.2.2"
#endif
#ifndef StageDir
  #define StageDir "..\build\inno_stage"
#endif
#ifndef OutputDirPath
  #define OutputDirPath "..\dist"
#endif

[Setup]
AppName=Rich Presence for YouTube Music
AppVersion={#AppVersion}
AppPublisher=Rika (Rikaremu)
AppPublisherURL=https://github.com/Rikaremu/ytm-rpc
AppSupportURL=https://github.com/Rikaremu/ytm-rpc/issues
DefaultDirName={tmp}\ytm-rpc-setup
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
UsePreviousAppDir=no
CreateAppDir=no
CreateUninstallRegKey=no
Uninstallable=no
PrivilegesRequired=lowest
ShowLanguageDialog=no
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
OutputDir={#OutputDirPath}
OutputBaseFilename=ytm-rpc-setup
SetupIconFile={#StageDir}\ytm_rpc.ico
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Rika (Rikaremu)
VersionInfoProductName=Rich Presence for YouTube Music
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription=Rich Presence for YouTube Music Setup
VersionInfoOriginalFileName=ytm-rpc-setup.exe
VersionInfoCopyright=Copyright (c) 2026 Rika (Rikaremu)

[Files]
Source: "{#StageDir}\ytm_setup_ui\*"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion recursesubdirs createallsubdirs deleteafterinstall
Source: "{#StageDir}\bridge_dist\*"; DestDir: "{tmp}\ytm_setup_ui\bridge_dist"; Flags: ignoreversion recursesubdirs createallsubdirs deleteafterinstall
Source: "{#StageDir}\cloudflared.exe"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion deleteafterinstall
Source: "{#StageDir}\ytm-rpc-extension-ff.zip"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion deleteafterinstall
Source: "{#StageDir}\ytm-rpc-extension-chrome.zip"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion deleteafterinstall
Source: "{#StageDir}\THIRD_PARTY_LICENSES.txt"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion deleteafterinstall
Source: "{#StageDir}\ytm_rpc.ico"; DestDir: "{tmp}\ytm_setup_ui"; Flags: ignoreversion deleteafterinstall

[Code]
procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpReady then
    WizardForm.NextButton.OnClick(WizardForm.NextButton);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.Hide;
    Exec(ExpandConstant('{tmp}\ytm_setup_ui\ytm_setup_ui.exe'), '', ExpandConstant('{tmp}\ytm_setup_ui'), SW_SHOWNORMAL, ewWaitUntilTerminated, ResultCode);
  end;
end;
