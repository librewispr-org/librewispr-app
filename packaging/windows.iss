; dist\sotto -> release\LibreWispr-VERSION-setup.exe    iscc /DVersion=0.2.0 packaging\windows.iss
[Setup]
AppId={{6E0B8C52-6F0F-4C2C-9B1C-0B6C2D6A5F11}
AppName=LibreWispr
AppVersion={#Version}
AppPublisher=LibreWispr contributors
AppPublisherURL=https://librewispr.org
VersionInfoVersion={#Version}
VersionInfoProductName=LibreWispr
VersionInfoProductVersion={#Version}
VersionInfoDescription=LibreWispr Setup
DefaultDirName={autopf}\LibreWispr
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir=..\release
OutputBaseFilename=LibreWispr-{#Version}-setup
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\LibreWispr.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Files]
Source: "..\dist\sotto\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
; what the version before the new name left behind
Type: files; Name: "{app}\Sotto.exe"
Type: files; Name: "{autoprograms}\Sotto.lnk"

[Icons]
Name: "{autoprograms}\LibreWispr"; Filename: "{app}\LibreWispr.exe"

[Run]
Filename: "{app}\LibreWispr.exe"; Description: "Open LibreWispr"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; while the program is still there: what it has written into coding agents would call one that is gone, and its files are in use until it has ended
Filename: "{app}\sotto-cli.exe"; Parameters: "disconnect --yes"; RunOnceId: "disconnect"; Flags: runhidden skipifdoesntexist
; what a coding agent has running of it
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM sotto-cli.exe"; RunOnceId: "agents"; Flags: runhidden
Filename: "{app}\LibreWispr.exe"; Parameters: "quit --wait"; RunOnceId: "quit"; Flags: runhidden skipifdoesntexist

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "LibreWispr"; Flags: uninsdeletevalue dontcreatekey

[Code]
{ LibreWispr leaves what is yours on the computer. The uninstaller asks whether it should go too, and says how much it is. Nothing is ticked, and without a window nothing is asked or deleted. }
var
  Everything, Models: Boolean;

function Home(Parent: String): String;
begin
  Result := Parent + '\LibreWispr';
  if DirExists(Parent + '\Sotto') and not DirExists(Result) then  { as it was called until 0.9 }
    Result := Parent + '\Sotto';
end;

function Data: String;
begin
  Result := Home(ExpandConstant('{localappdata}'));
end;

function Settings: String;
begin
  Result := Home(ExpandConstant('{userappdata}'));
end;

{ In bytes, without one folder in it. Links are neither followed nor counted. }
function SizeOfFolder(Folder, Without: String): Int64;
var
  One: TFindRec;
begin
  Result := 0;
  if (CompareText(Folder, Without) <> 0) and FindFirst(Folder + '\*', One) then
  try
    repeat
      if (One.Name <> '.') and (One.Name <> '..') and (One.Attributes and $400 = 0) then
        if One.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
          Result := Result + SizeOfFolder(Folder + '\' + One.Name, Without)
        else
          Result := Result + Int64(One.SizeHigh) * 4294967296 + One.SizeLow;
    until not FindNext(One);
  finally
    FindClose(One);
  end;
end;

function Said(Size: Int64): String;
begin
  if Size >= 1000000000 then
    Result := Format('%d.%d GB', [Size div 1000000000, Size mod 1000000000 div 100000000])
  else if Size >= 1000000 then
    Result := Format('%d MB', [Size div 1000000])
  else
    Result := 'less than 1 MB';
end;

function Choice(Form: TSetupForm; Top: Integer; Caption: String): TNewCheckBox;
begin
  Result := TNewCheckBox.Create(Form);
  Result.Parent := Form;
  Result.SetBounds(ScaleX(16), ScaleY(Top), Form.ClientWidth - ScaleX(32), ScaleY(20));
  Result.Caption := Caption;
end;

procedure Ask;
var
  Form: TSetupForm;
  Text: TNewStaticText;
  Mine, Big: TNewCheckBox;
  Button: TNewButton;
begin
  if not DirExists(Data) and not DirExists(Settings) then
    exit;
  Form := CreateCustomForm(ScaleX(440), ScaleY(176), False, True);
  try
    Form.Caption := 'LibreWispr';
    Text := TNewStaticText.Create(Form);
    Text.Parent := Form;
    Text.WordWrap := True;
    Text.SetBounds(ScaleX(16), ScaleY(16), Form.ClientWidth - ScaleX(32), ScaleY(48));
    Text.Caption := 'What is yours stays on this computer, in case you install LibreWispr again. Tick what should be deleted as well. That can''t be undone.';
    Mine := Choice(Form, 72, '&Dictations, recordings, words and settings (' + Said(SizeOfFolder(Data, Data + '\models') + SizeOfFolder(Settings, '')) + ')');
    Big := Choice(Form, 96, 'Downloaded &models (' + Said(SizeOfFolder(Data + '\models', '')) + ')');
    Big.Visible := DirExists(Data + '\models');
    Button := TNewButton.Create(Form);
    Button.Parent := Form;
    Button.Caption := 'Go on';
    Button.ModalResult := mrOk;
    Button.Default := True;
    Button.SetBounds(Form.ClientWidth - ScaleX(16 + 88), Form.ClientHeight - ScaleY(16 + 25), ScaleX(88), ScaleY(25));
    Form.ActiveControl := Button;
    if Form.ShowModal = mrOk then begin  { closed in another way, everything stays }
      Everything := Mine.Checked;
      Models := Big.Checked;
    end;
  finally
    Form.Free;
  end;
end;

{ All of it except the models. }
procedure Clear(Folder: String);
var
  One: TFindRec;
begin
  if FindFirst(Folder + '\*', One) then
  try
    repeat
      if (One.Name <> '.') and (One.Name <> '..') and (CompareText(One.Name, 'models') <> 0) then
        if One.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
          DelTree(Folder + '\' + One.Name, True, True, True)
        else
          DeleteFile(Folder + '\' + One.Name);
    until not FindNext(One);
  finally
    FindClose(One);
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usUninstall) and not UninstallSilent then
    Ask;
  if Step = usPostUninstall then begin
    if Models then
      DelTree(Data + '\models', True, True, True);
    if Everything then begin
      DelTree(Settings, True, True, True);
      Clear(Data);
    end;
    RemoveDir(Data);  { only if nothing is left in it }
  end;
end;
