; Inno Setup script for CacheFlow's per-user setup .exe.
; Built by packaging\build.ps1 after PyInstaller:  ISCC /DAppVersion=0.1.2 packaging\cacheflow.iss
; By default installs for the current user only (no admin prompt) into
; %LOCALAPPDATA%\Programs\CacheFlow; any folder on any drive works, and "for all users"
; (Program Files, admin prompt) can be picked on the first page. Adds a Start menu shortcut, a
; desktop shortcut (a tick box, on by default; the app can add one later too) and
; "Uninstall CacheFlow" shortcuts (Start menu and the install folder). CacheFlow's own data
; (history, Tidy journal, app window profile) lives in %LOCALAPPDATA%\CacheFlow. Uninstalling
; asks whether to delete it too (No by default); a silent uninstall keeps it unless
; /DELETEDATA is given.

#ifndef AppVersion
  #define AppVersion "0.1.2"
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
DisableDirPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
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

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\CacheFlow\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\CacheFlow"; Filename: "{app}\CacheFlow.exe"; WorkingDir: "{app}"; Comment: "Offline storage cleaner"
Name: "{autodesktop}\CacheFlow"; Filename: "{app}\CacheFlow.exe"; WorkingDir: "{app}"; Comment: "Offline storage cleaner"; Tasks: desktopicon
Name: "{autoprograms}\Uninstall CacheFlow"; Filename: "{uninstallexe}"; WorkingDir: "{app}"; Comment: "Remove CacheFlow from this PC (your CacheFlow history is kept)"
Name: "{app}\Uninstall CacheFlow"; Filename: "{uninstallexe}"; WorkingDir: "{app}"; Comment: "Remove CacheFlow from this PC"

[Run]
Filename: "{app}\CacheFlow.exe"; WorkingDir: "{app}"; Description: "Open CacheFlow"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only what the app writes next to itself; your CacheFlow data folder is left alone.
Type: filesandordirs; Name: "{app}\__pycache__"

[Code]
// Uninstalling: remove a desktop shortcut the app itself made (the installer's own one is
// removed automatically), then offer to delete CacheFlow's data. Only the standard
// %LOCALAPPDATA%\CacheFlow folder is ever deleted, never a folder set with SWEEP_DATA_DIR.

function HasParam(const Name: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then
    begin
      Result := True;
      Exit;
    end;
end;

function ShortcutTarget(const Lnk: String): String;
var
  Shell, Link: Variant;
begin
  Result := '';
  try
    Shell := CreateOleObject('WScript.Shell');
    Link := Shell.CreateShortcut(Lnk);
    Result := Link.TargetPath;
  except
    Result := '';
  end;
end;

procedure RemoveOurDesktopShortcut(const Folder: String);
var
  Lnk: String;
begin
  Lnk := AddBackslash(Folder) + 'CacheFlow.lnk';
  // Only a shortcut that opens this CacheFlow; a file of the same name that's something else stays.
  if FileExists(Lnk) and (CompareText(ShortcutTarget(Lnk), ExpandConstant('{app}\CacheFlow.exe')) = 0) then
    DeleteFile(Lnk);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  Wipe: Boolean;
begin
  if CurUninstallStep = usUninstall then
  begin
    RemoveOurDesktopShortcut(ExpandConstant('{userdesktop}'));
    if IsAdminInstallMode then
      RemoveOurDesktopShortcut(ExpandConstant('{commondesktop}'));
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\CacheFlow');
    if not DirExists(DataDir) then
      Exit;
    if UninstallSilent then
      Wipe := HasParam('/DELETEDATA')
    else
      Wipe := MsgBox('Also delete CacheFlow''s data?' + #13#10#13#10 +
        'This removes your cleaning history and Tidy''s undo history from:' + #13#10 + DataDir + #13#10#13#10 +
        'Files Tidy moved stay where they are, but you won''t be able to undo those moves.' + #13#10#13#10 +
        'Choose No to keep it. If you install CacheFlow again, it will pick up where you left off.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if Wipe and not DelTree(DataDir, True, True, True) and not UninstallSilent then
      MsgBox('Some of CacheFlow''s data couldn''t be deleted. You can delete this folder yourself:' + #13#10 + DataDir,
        mbInformation, MB_OK);
  end;
end;
