; Built by build.py, which passes Dist (the gathered files) and Output.
#define Name "Stremio Video"
#define Version "1.3.0"

[Setup]
AppId={{6F1C6A0E-3E0B-4B7E-9C57-5B0B6F0B7A11}
AppName={#Name}
AppVersion={#Version}
AppPublisher={#Name} (unofficial)
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={code:InstallFolder}
DisableWelcomePage=no
DisableDirPage=yes
DisableReadyPage=yes
DisableProgramGroupPage=yes
DefaultGroupName={#Name}
WizardStyle=modern dynamic
WizardImageFile=wizard.png
WizardSmallImageFile=wizard-small.png
WizardImageFileDynamicDark=wizard.png
WizardSmallImageFileDynamicDark=wizard-small.png
SetupIconFile={#Dist}\logo.ico
UninstallDisplayIcon={app}\{#Name}.exe
UninstallDisplayName={#Name}
Compression=lzma2/max
SolidCompression=yes
OutputDir={#Output}
OutputBaseFilename={#Name} Setup

[Messages]
WelcomeLabel2=This installs [name], which adds sharper upscaling, smoother motion and English audio to Stremio's own player.%n%nIt is free, unofficial and not made by Stremio.
FinishedLabel=Restart Stremio once, then play something. You change everything in the [name] window, also while you watch.
FinishedLabelNoIcons=Restart Stremio once, then play something. You change everything in the [name] window, also while you watch.

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
; An update must not leave parts of an older engine behind.
Type: filesandordirs; Name: "{app}\engine"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "logo.ico"

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Name}.exe"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent

[Registry]
; Removed on uninstall only. Written by notices.py while "New episode notices" is on.
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\StremioVideo.Custom"; Flags: dontcreatekey uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\stremio-video"; Flags: dontcreatekey uninsdeletekey

[UninstallRun]
Filename: "{app}\{#Name}.exe"; Parameters: "--disconnect"; RunOnceId: "Disconnect"; Flags: waituntilterminated

[UninstallDelete]
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\engine"
Type: filesandordirs; Name: "{app}\songs"
Type: filesandordirs; Name: "{app}\compiled"
Type: files; Name: "{app}\settings.json*"
Type: files; Name: "{app}\remote.key"
Type: files; Name: "{app}\remote-*.json"
Type: files; Name: "{app}\remote-nonces.db*"
Type: files; Name: "{app}\remote-*.tmp"
Type: files; Name: "{app}\status.json"
Type: files; Name: "{app}\english-link.txt*"
Type: files; Name: "{app}\add-on.txt*"
Type: files; Name: "{app}\english-found.json*"
Type: files; Name: "{app}\genres.json*"
Type: files; Name: "{app}\earlier-config.txt"
Type: files; Name: "{app}\mpv.conf"
Type: files; Name: "{app}\notices.json*"
Type: files; Name: "{app}\notices-in*"
Type: filesandordirs; Name: "{app}\notices-posters"
Type: dirifempty; Name: "{app}"

[Code]
const
  NeededMS = 5 * 65536;   // Stremio 5.0
  NeededLS = 28 * 65536;  // 5.0.28 is the first release that reads an mpv config

// Windows cannot load the engine from a folder with letters outside the English alphabet, such as a user name with an "ø".
function PlainFolder(Folder: String): Boolean;
var
  I: Integer;
begin
  Result := True;
  for I := 1 to Length(Folder) do
    if Ord(Folder[I]) > 126 then
      Result := False;
end;

function InstallFolder(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\Programs\{#Name}');
  if not PlainFolder(Result) then
    Result := ExpandConstant('{commonappdata}\{#Name}');
end;

function InitializeSetup: Boolean;
var
  Stremio, Problem: String;
  MS, LS: Cardinal;
begin
  Stremio := ExpandConstant('{localappdata}\Programs\Stremio\stremio-shell-ng.exe');
  if not GetVersionNumbers(Stremio, MS, LS) then
    Problem := 'Stremio 5 was not found on this PC. Get it from stremio.com first.'
  else if (MS < NeededMS) or ((MS = NeededMS) and (LS < NeededLS)) then
    Problem := 'Your Stremio is too old for this. Update it to version 5.0.28 or newer first.';
  Result := (Problem = '') or
    (SuppressibleMsgBox(Problem + #13#10#13#10 + 'Install {#Name} anyway?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
  App: String;
begin
  App := ExpandConstant('{app}');
  // Other people on this PC may write in the shared folder. What lies there runs inside Stremio, so shut them out first.
  if (CurStep = ssInstall) and (Pos(Lowercase(ExpandConstant('{commonappdata}')), Lowercase(App)) = 1) then
  begin
    if not ForceDirectories(App) or not Exec(ExpandConstant('{sys}\icacls.exe'), AddQuotes(App) +
        ' /inheritance:r /grant:r *S-1-5-18:(OI)(CI)F *S-1-5-32-544:(OI)(CI)F ' +
        AddQuotes(ExpandConstant('{username}') + ':(OI)(CI)F'), '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      RaiseException('The folder ' + App + ' could not be protected.');
  end;
  if CurStep = ssPostInstall then
  begin
    if not Exec(App + '\{#Name}.exe', '--connect', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
      SuppressibleMsgBox('{#Name} could not be connected to Stremio. Close Stremio and run this installer again.', mbError, MB_OK, IDOK);
    // Picks the settings that this PC can handle. The safe ones stay if that does not work.
    WizardForm.StatusLabel.Caption := 'Checking what your graphics card can do...';
    Exec(App + '\{#Name}.exe', '--check', '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;
