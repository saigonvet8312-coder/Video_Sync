; Inno Setup script (mien phi) - tao file cai dat Steven_Video_Sync_Setup.exe
; Cach dung: cai Inno Setup 6, mo file nay (de cung thu muc voi app.py, Chay_App.bat...), bam Build > Compile (Ctrl+F9).
; Ket qua nam trong thu muc Output.

#define AppName "Steven Video Sync"
#define AppVersion "2.0"

[Setup]
AppId={{B6F2D7A1-5C3E-4E8B-9A41-7D2C9E1F0A55}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=Steven_Video_Sync_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tao bieu tuong ngoai Desktop"; GroupDescription: "Bieu tuong:"

[Files]
Source: "app.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "Chay_App.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Chay_App.bat"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Chay_App.bat"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Chay_App.bat"; Description: "Chay app ngay"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"

[Code]
function CmdOk(const Cmd: String): Boolean;
var Code: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'), '/c ' + Cmd, '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not (CmdOk('where py') or CmdOk('where python')) then
    if MsgBox('Chua thay Python tren may. App can Python 3.11 tro len (tai o python.org, nho tick Add to PATH). Van tiep tuc cai?', mbConfirmation, MB_YESNO) = IDNO then
      Result := False;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var Code: Integer;
begin
  if (CurStep = ssPostInstall) and (not CmdOk('where ffmpeg')) then
    if MsgBox('Chua thay FFmpeg. Cai FFmpeg bang winget ngay bay gio (mien phi)?', mbConfirmation, MB_YESNO) = IDYES then
    begin
      Exec(ExpandConstant('{cmd}'), '/c winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements', '', SW_SHOW, ewWaitUntilTerminated, Code);
      MsgBox('Neu vua cai FFmpeg xong, hay dong roi mo lai app tu Start Menu hoac Desktop.', mbInformation, MB_OK);
    end;
end;
