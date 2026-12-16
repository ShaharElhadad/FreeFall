; Inno Setup script: builds dist\Freefall-Setup.exe from dist\FreeFall (PyInstaller output).
; iscc /DAppVersion=0.3.0 packaging\freefall.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1F0E5A-3B4D-4E8A-9C2F-F2EEFA11F0A1}
AppName=FreeFall
AppVersion={#AppVersion}
AppVerName=FreeFall {#AppVersion}
AppPublisher=FreeFall
DefaultDirName={autopf}\FreeFall
DefaultGroupName=FreeFall
DisableProgramGroupPage=yes
; Installs for the current user: no administrator rights needed.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Freefall-Setup
SetupIconFile=freefall.ico
UninstallDisplayIcon={app}\FreeFall.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "hebrew"; MessagesFile: "compiler:Languages\Hebrew.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startup"; Description: "Start FreeFall when I sign in to Windows"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\FreeFall\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\FreeFall"; Filename: "{app}\FreeFall.exe"
Name: "{autodesktop}\FreeFall"; Filename: "{app}\FreeFall.exe"; Tasks: desktopicon
Name: "{userstartup}\FreeFall"; Filename: "{app}\FreeFall.exe"; Tasks: startup

[Run]
Filename: "{app}\FreeFall.exe"; Description: "{cm:LaunchProgram,FreeFall}"; Flags: nowait postinstall skipifsilent
; After an in-app update (silent install), start the new version again.
Filename: "{app}\FreeFall.exe"; Flags: nowait; Check: WizardSilent
