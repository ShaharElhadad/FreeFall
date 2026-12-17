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
ChangesEnvironment=yes

[Languages]
; Each translation is used only if this Inno Setup installation ships it.
#define LangDir AddBackslash(CompilerPath)
Name: "english"; MessagesFile: "compiler:Default.isl"
#if FileExists(LangDir + "Languages\Hebrew.isl")
Name: "hebrew"; MessagesFile: "compiler:Languages\Hebrew.isl"
#endif
#if FileExists(LangDir + "Languages\Arabic.isl")
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
#endif
#if FileExists(LangDir + "Languages\Russian.isl")
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
#endif
#if FileExists(LangDir + "Languages\Spanish.isl")
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
#endif
#if FileExists(LangDir + "Languages\Japanese.isl")
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"
#endif
#if FileExists(LangDir + "Languages\French.isl")
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
#endif
#if FileExists(LangDir + "Languages\German.isl")
Name: "german"; MessagesFile: "compiler:Languages\German.isl"
#endif
#if FileExists(LangDir + "Languages\BrazilianPortuguese.isl")
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
#endif
#if FileExists(LangDir + "Languages\Italian.isl")
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"
#endif
#if FileExists(LangDir + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif
#if FileExists(LangDir + "Languages\Turkish.isl")
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
#endif
#if FileExists(LangDir + "Languages\ChineseSimplified.isl")
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "agents"; Description: "Connect FreeFall to the AI agents on this computer (Claude Code, Codex, Cursor, Claude Desktop, VS Code...)"; GroupDescription: "AI agents:"
Name: "startup"; Description: "Start FreeFall when I sign in to Windows"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\FreeFall\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "..\TRADEMARKS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\FreeFall"; Filename: "{app}\FreeFall.exe"
Name: "{autodesktop}\FreeFall"; Filename: "{app}\FreeFall.exe"; Tasks: desktopicon
Name: "{userstartup}\FreeFall"; Filename: "{app}\FreeFall.exe"; Tasks: startup

[Registry]
; Put freefall-mcp on the user's PATH so agents can run it by name:
;   claude mcp add freefall -- freefall-mcp
Root: HKCU; Subkey: "Environment"; ValueType: expandsz; ValueName: "Path"; \
    ValueData: "{olddata};{app}"; Check: NeedsAddPath(ExpandConstant('{app}'))

[Code]
function NeedsAddPath(Dir: string): Boolean;
var
  Paths: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then
  begin
    Result := True;
    exit;
  end;
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Paths) + ';') = 0;
end;

[Run]
Filename: "{app}\FreeFall.exe"; Description: "{cm:LaunchProgram,FreeFall}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\freefall-mcp.exe"; Parameters: "setup"; Flags: runhidden waituntilterminated; Tasks: agents; StatusMsg: "Connecting your AI agents..."
; After an in-app update (silent install), start the new version again.
Filename: "{app}\FreeFall.exe"; Flags: nowait; Check: WizardSilent
