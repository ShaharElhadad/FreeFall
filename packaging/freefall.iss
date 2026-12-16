; Inno Setup script: builds dist\Freefall-Setup.exe from dist\Freefall (PyInstaller output).
; iscc /DAppVersion=0.3.0 packaging\freefall.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1F0E5A-3B4D-4E8A-9C2F-F2EEFA11F0A1}
AppName=Freefall
AppVersion={#AppVersion}
AppVerName=Freefall {#AppVersion}
AppPublisher=Freefall
DefaultDirName={autopf}\Freefall
DefaultGroupName=Freefall
DisableProgramGroupPage=yes
; Installs for the current user: no administrator rights needed.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=Freefall-Setup
SetupIconFile=freefall.ico
UninstallDisplayIcon={app}\Freefall.exe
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
Name: "startup"; Description: "Start Freefall when I sign in to Windows"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\Freefall\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Freefall"; Filename: "{app}\Freefall.exe"
Name: "{autodesktop}\Freefall"; Filename: "{app}\Freefall.exe"; Tasks: desktopicon
Name: "{userstartup}\Freefall"; Filename: "{app}\Freefall.exe"; Tasks: startup

[Run]
Filename: "{app}\Freefall.exe"; Description: "{cm:LaunchProgram,Freefall}"; Flags: nowait postinstall skipifsilent
; After an in-app update (silent install), start the new version again.
Filename: "{app}\Freefall.exe"; Flags: nowait; Check: WizardSilent
