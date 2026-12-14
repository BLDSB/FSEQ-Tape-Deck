; Inno Setup script for FSEQ Tapedeck. Run "python build.py", which builds the
; app and then compiles this into dist\installer\.
;
; Installs per user (no admin prompt) because the app writes its data/ folder
; next to the .exe, which would fail under Program Files. data/ is never part
; of [Files], so upgrading or uninstalling leaves recordings in place.

#define AppName "FSEQ Tapedeck"
#define AppExe "FSEQ Tapedeck.exe"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
; Identifies the app across versions -- never change it.
AppId={{8C1F4E2A-6B7D-4E59-9A3C-2D5B7F10C846}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Blacklight Designs
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist\installer
OutputBaseFilename=FSEQ-Tapedeck-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Clear the previous version's libraries so stale files can't be imported.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "build\app\{#AppName}\*"; DestDir: "{app}"; Excludes: "\data"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\{#AppName} data folder"; Filename: "{app}\data"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
