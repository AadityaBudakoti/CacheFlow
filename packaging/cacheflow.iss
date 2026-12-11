; Inno Setup script for CacheFlow's per-user setup .exe.
; Built by packaging\build.ps1 after PyInstaller:  ISCC /DAppVersion=0.1.0 packaging\cacheflow.iss
; Installs for the current user only (no admin prompt) into %LOCALAPPDATA%\Programs\CacheFlow,
; adds a Start menu shortcut and an uninstaller. CacheFlow's own data (history, Tidy journal)
; lives in %LOCALAPPDATA%\CacheFlow and is kept when uninstalling.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6C3B7E2A-4F1D-4B8E-9A55-2E7C1F0D9B31}
AppName=CacheFlow
AppVersion={#AppVersion}
AppVerName=CacheFlow {#AppVersion}
AppPublisher=Aaditya Budakoti
AppPublisherURL=https://github.com/AadityaBudakoti/CacheFlow
AppSupportURL=https://github.com/AadityaBudakoti/CacheFlow/issues
DefaultDirName={autopf}\CacheFlow
DefaultGroupName=CacheFlow
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=CacheFlow-Setup-{#AppVersion}
SetupIconFile=cacheflow.ico
UninstallDisplayIcon={app}\CacheFlow.exe
UninstallDisplayName=CacheFlow
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
MinVersion=10.0

[Files]
Source: "..\dist\CacheFlow\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\CacheFlow"; Filename: "{app}\CacheFlow.exe"; Comment: "Offline storage cleaner"

[Run]
Filename: "{app}\CacheFlow.exe"; Description: "Open CacheFlow"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only what the app writes next to itself; your CacheFlow data folder is left alone.
Type: filesandordirs; Name: "{app}\__pycache__"
