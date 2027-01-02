; Inner installer is embedded in the public EXE, never a separate user download.
#include ProductDefinitions

[Setup]
AppId={{#AppId}
AppName={#ProductName}
AppVersion={#ProductVersion}
AppPublisher=sebia1993
AppPublisherURL={#UpdateUrl}
AppUpdatesURL={#UpdateUrl}
DefaultDirName={localappdata}\Programs\{#InstallSubdir}
UsePreviousAppDir=no
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableWelcomePage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.22000
OutputBaseFilename=Product-Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=no
RestartApplications=no
RestartIfNeededByRun=no
AppMutex={#AppMutex}
SetupMutex=Local\{#ProductId}.Setup
UninstallDisplayIcon={app}\{#ApplicationExe}
UninstallFilesDir={app}
VersionInfoVersion={#ProductVersion}.0
WizardStyle=modern
ShowLanguageDialog=no
LanguageDetectionMethod=uilanguage

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; ssInstall creates this directory to journal the pending version. Record its
; ownership explicitly so normal uninstall can remove the now-empty root.
Name: "{app}"; Flags: uninsalwaysuninstall
#include PayloadDirectories

[Icons]
Name: "{userprograms}\{#ProductName}"; Filename: "{app}\{#ApplicationExe}"; WorkingDir: "{app}"

; The outer launcher starts the app after full payload validation. No [Run] entry
; means silent setup and the application never race each other at first startup.
; No [UninstallDelete] entry: user data is outside {app} and is always retained.

[Code]
const
  InvalidHandle = -1;
  ReparsePoint = $400;
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#AppId}_is1';
var
  DataLock: THandle;
  MaintenanceLock: THandle;
  PayloadFiles: TStringList;
  ArchiveRoot: String;

function CreateFileW(lpFileName: String; dwDesiredAccess, dwShareMode: Cardinal;
  lpSecurityAttributes: Cardinal; dwCreationDisposition, dwFlagsAndAttributes: Cardinal;
  hTemplateFile: THandle): THandle;
  external 'CreateFileW@kernel32.dll stdcall';
function LockFile(hFile: THandle; lowOffset, highOffset, lowCount, highCount: Cardinal): Boolean;
  external 'LockFile@kernel32.dll stdcall';
function UnlockFile(hFile: THandle; lowOffset, highOffset, lowCount, highCount: Cardinal): Boolean;
  external 'UnlockFile@kernel32.dll stdcall';
function CloseHandle(hObject: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';
function GetFileAttributesW(lpFileName: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall';
function CreateMutexW(lpMutexAttributes: Cardinal; bInitialOwner: Boolean; lpName: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function WaitForSingleObject(hHandle: THandle; dwMilliseconds: Cardinal): Cardinal;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function ReleaseMutex(hMutex: THandle): Boolean;
  external 'ReleaseMutex@kernel32.dll stdcall';

#include PayloadInventory

function ProgramRoot: String;
begin
  Result := ExpandConstant('{localappdata}\Programs\{#InstallSubdir}');
end;

function HasReparseAncestor(Path: String): Boolean;
var
  Attributes: Cardinal;
  Parent: String;
begin
  Result := False;
  while Length(Path) > 3 do begin
    Attributes := GetFileAttributesW(Path);
    if (Attributes <> $FFFFFFFF) and ((Attributes and ReparsePoint) <> 0) then begin
      Result := True;
      Exit;
    end;
    Parent := ExtractFileDir(Path);
    if Parent = Path then Exit;
    Path := Parent;
  end;
end;

function ProgramTreeHasLink(Directory: String): Boolean;
var
  Found: TFindRec;
begin
  Result := False;
  if not DirExists(Directory) then Exit;
  if FindFirst(Directory + '\*', Found) then begin
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') then begin
          if (Found.Attributes and ReparsePoint) <> 0 then begin
            Result := True;
            Exit;
          end;
          if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
            if ProgramTreeHasLink(Directory + '\' + Found.Name) then begin
              Result := True;
              Exit;
            end;
          end;
        end;
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
  end;
end;

function InstallerOwned(Name: String): Boolean;
begin
  Result := (CompareText(Name, 'install-manifest.json') = 0) or
    (CompareText(Name, 'INSTALLING.txt') = 0) or
    (CompareText(Name, 'unins000.exe') = 0) or
    (CompareText(Name, 'unins000.dat') = 0) or
    (CompareText(Name, 'unins000.msg') = 0);
end;

procedure ArchiveFile(Source, Name: String);
var
  Destination, BackupParent, Stamp: String;
  Suffix: Integer;
begin
  if ArchiveRoot = '' then begin
    BackupParent := ExpandConstant('{localappdata}\{#DataSubdir}\data\repair-backups');
    Stamp := GetDateTimeString('yyyymmdd-hhnnss', #0, #0);
    ArchiveRoot := BackupParent + '\' + Stamp;
    Suffix := 0;
    while DirExists(ArchiveRoot) do begin
      Suffix := Suffix + 1;
      ArchiveRoot := BackupParent + '\' + Stamp + '-' + IntToStr(Suffix);
    end;
  end;
  Destination := AddBackslash(ArchiveRoot) + Name;
  if HasReparseAncestor(Source) or HasReparseAncestor(Destination) then
    RaiseException('Archive path is a link');
  if not ForceDirectories(ExtractFileDir(Destination)) or not RenameFile(Source, Destination) then
    RaiseException('Cannot preserve an obsolete program file; installation stopped');
end;

procedure ArchivePreviousUninstaller;
var
  Found: TFindRec;
  Name, Extension: String;
begin
  { A missing/corrupt .dat must not make Inno choose unins001. All current
    payload directories are explicitly owned by the replacement uninstall log.
    A .bak suffix prevents the archived executable from being run accidentally. }
  if FindFirst(ProgramRoot + '\unins*.*', Found) then begin
    try
      repeat
        Name := Found.Name;
        Extension := Lowercase(ExtractFileExt(Name));
        if (Length(Name) = 12) and (Copy(Lowercase(Name), 1, 5) = 'unins') and
          (Name[6] >= '0') and (Name[6] <= '9') and
          (Name[7] >= '0') and (Name[7] <= '9') and
          (Name[8] >= '0') and (Name[8] <= '9') and
          ((Extension = '.exe') or (Extension = '.dat') or (Extension = '.msg')) then
          ArchiveFile(ProgramRoot + '\' + Name, Name + '.bak');
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
  end;
end;

procedure ArchiveObsolete(Relative: String);
var
  Found: TFindRec;
  Name, Source: String;
begin
  if FindFirst(AddBackslash(ProgramRoot) + Relative + '*', Found) then begin
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') then begin
          Name := Relative + Found.Name;
          Source := AddBackslash(ProgramRoot) + Name;
          if HasReparseAncestor(Source) then RaiseException('Program tree changed during installation');
          if (Found.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
            ArchiveObsolete(Name + '\');
            RemoveDir(Source); { Only succeeds for empty obsolete directories. }
          end else if (PayloadFiles.IndexOf(Name) < 0) and not InstallerOwned(Name) then begin
            ArchiveFile(Source, Name);
          end;
        end;
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
  end;
end;

function StrictVersion(Value: String; var Packed: Int64): Boolean;
var
  I, Dots, Digits, Part: Integer;
begin
  Result := False;
  Value := Trim(Value);
  if (Length(Value) = 0) or (Length(Value) > 20) then Exit;
  Dots := 0;
  Digits := 0;
  Part := 0;
  for I := 1 to Length(Value) do begin
    if Value[I] = '.' then begin
      if Digits = 0 then Exit;
      Dots := Dots + 1;
      Digits := 0;
      Part := 0;
    end else begin
      if (Value[I] < '0') or (Value[I] > '9') then Exit;
      Digits := Digits + 1;
      if Digits > 5 then Exit;
      Part := Part * 10 + Ord(Value[I]) - Ord('0');
      if Part > 65535 then Exit;
    end;
  end;
  if (Dots <> 2) or (Digits = 0) then Exit;
  Result := StrToVersion(Value + '.0', Packed);
end;

function CheckVersionValue(Value: String; var Known: Boolean): String;
var
  Existing, Bundled: Int64;
begin
  Result := '';
  if not StrictVersion(Value, Existing) then begin
    Result := '설치 버전을 확인할 수 없습니다. 기존 파일을 보존했습니다. 최신 배포 파일과 설치 상태를 확인하세요.';
    Exit;
  end;
  Known := True;
  if not StrictVersion('{#ProductVersion}', Bundled) then
    RaiseException('Invalid embedded product version');
  if ComparePackedVersion(Existing, Bundled) > 0 then
    Result := '더 높은 버전이 설치되어 있어 이전 버전으로 변경하지 않습니다. 최신 배포 EXE를 사용하세요.';
end;

function ExtractJsonStringField(Raw, Key: String; var Value: String): Boolean;
var
  Token: String;
  I, N, Start: Integer;
begin
  Result := False;
  Value := '';
  Token := '"' + Key + '"';
  I := Pos(Token, Raw);
  if I = 0 then Exit;
  I := I + Length(Token);
  N := Length(Raw);
  while (I <= N) and ((Raw[I] = ' ') or (Raw[I] = #9) or (Raw[I] = #13) or (Raw[I] = #10)) do
    I := I + 1;
  if (I > N) or (Raw[I] <> ':') then Exit;
  I := I + 1;
  while (I <= N) and ((Raw[I] = ' ') or (Raw[I] = #9) or (Raw[I] = #13) or (Raw[I] = #10)) do
    I := I + 1;
  if (I > N) or (Raw[I] <> '"') then Exit;
  I := I + 1;
  Start := I;
  while (I <= N) and (Raw[I] <> '"') do begin
    if (Raw[I] = '\') or (Raw[I] = #13) or (Raw[I] = #10) then Exit;
    I := I + 1;
  end;
  if I > N then Exit;
  Value := Copy(Raw, Start, I - Start);
  Result := True;
end;

function VersionGate: String;
var
  Marker, Value, ManifestText: String;
  Raw: AnsiString;
  Known: Boolean;
  Existing, Bundled: Int64;
  I: Integer;
begin
  Result := '';
  Known := False;
  for I := 0 to 1 do begin
    if I = 0 then Marker := ProgramRoot + '\VERSION.txt'
    else Marker := ProgramRoot + '\INSTALLING.txt';
    if FileExists(Marker) then begin
      if not LoadStringFromFile(Marker, Raw) then begin
        Result := '기존 설치 버전 파일을 읽지 못했습니다.';
        Exit;
      end;
      Result := CheckVersionValue(String(Raw), Known);
      if Result <> '' then Exit;
    end;
  end;
  Marker := ProgramRoot + '\install-manifest.json';
  if FileExists(Marker) and LoadStringFromFile(Marker, Raw) then begin
    ManifestText := String(Raw);
    if ExtractJsonStringField(ManifestText, 'productId', Value) and
      (CompareText(Value, '{#ProductId}') <> 0) then begin
      Result := '다른 제품의 설치 파일입니다. 기존 파일을 보존했습니다.';
      Exit;
    end;
    if ExtractJsonStringField(ManifestText, 'version', Value) then begin
      Result := CheckVersionValue(Value, Known);
      if Result <> '' then Exit;
    end;
  end;
  if RegKeyExists(HKCU64, UninstallKey) then begin
    if not RegQueryStringValue(HKCU64, UninstallKey, 'DisplayVersion', Value) then begin
      Result := '기존 설치 등록 정보의 버전을 읽지 못했습니다.';
      Exit;
    end;
    Result := CheckVersionValue(Value, Known);
    if Result <> '' then Exit;
  end;
  if FileExists(ProgramRoot + '\{#ApplicationExe}') then begin
    if GetPackedVersion(ProgramRoot + '\{#ApplicationExe}', Existing) then begin
      Known := True;
      StrictVersion('{#ProductVersion}', Bundled);
      if ComparePackedVersion(Existing, Bundled) > 0 then begin
        Result := '기존 실행 파일보다 낮은 버전은 설치하지 않습니다.';
        Exit;
      end;
    end else if not Known then begin
      Result := '기존 실행 파일과 설치 기록에서 버전을 확인할 수 없습니다.';
      Exit;
    end;
  end;
  if DirExists(ProgramRoot) and not Known then
    Result := '설치 경로가 있지만 버전 정보가 없습니다. 기존 파일을 보존했습니다. 설치 상태를 확인하세요.';
end;

procedure ReleaseDataLock;
begin
  if DataLock <> InvalidHandle then begin
    UnlockFile(DataLock, 0, 0, 1, 0);
    CloseHandle(DataLock);
    DataLock := InvalidHandle;
  end;
end;

procedure ReleaseMaintenanceLock;
begin
  if MaintenanceLock <> 0 then begin
    ReleaseMutex(MaintenanceLock);
    CloseHandle(MaintenanceLock);
    MaintenanceLock := 0;
  end;
end;

function AcquireMaintenanceLock: String;
var
  Status: Cardinal;
begin
  Result := '';
  if MaintenanceLock <> 0 then Exit;
  MaintenanceLock := CreateMutexW(0, False, '{#AppMutex}.Maintenance');
  if MaintenanceLock = 0 then begin
    Result := '설치/제거 잠금에 접근할 수 없습니다.';
    Exit;
  end;
  Status := WaitForSingleObject(MaintenanceLock, 0);
  if (Status <> 0) and (Status <> 128) then begin
    CloseHandle(MaintenanceLock);
    MaintenanceLock := 0;
    Result := '다른 설치, 제거 또는 앱 시작이 진행 중입니다. 완료 후 다시 실행하세요.';
  end;
end;

function AcquireDataLock: String;
var
  Directory: String;
begin
  Result := '';
  if DataLock <> InvalidHandle then Exit;
  if CheckForMutexes('{#AppMutex}') then begin
    Result := '실행 중인 작업을 마친 뒤 앱에서 서버 종료를 선택하고 다시 실행하세요.';
    Exit;
  end;
  Directory := ExpandConstant('{localappdata}\{#DataSubdir}\data');
  if HasReparseAncestor(Directory) or HasReparseAncestor(Directory + '\instance.lock') then begin
    Result := '데이터 경로가 연결 폴더입니다. 설치를 중단했습니다.';
    Exit;
  end;
  if not ForceDirectories(Directory) then begin
    Result := '사용자 데이터 폴더에 접근할 수 없습니다.';
    Exit;
  end;
  DataLock := CreateFileW(Directory + '\instance.lock', $C0000000, 3, 0, 4, $80, 0);
  if DataLock = InvalidHandle then begin
    Result := '앱 데이터 잠금 상태를 확인할 수 없습니다.';
    Exit;
  end;
  if not LockFile(DataLock, 0, 0, 1, 0) then begin
    CloseHandle(DataLock);
    DataLock := InvalidHandle;
    Result := '기존 앱 또는 포터블 앱이 실행 중입니다. 작업 종료 후 다시 실행하세요.';
  end;
end;

function InitializeSetup: Boolean;
begin
  DataLock := InvalidHandle;
  MaintenanceLock := 0;
  ArchiveRoot := '';
  InitializePayloadInventory;
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  Result := AcquireMaintenanceLock;
  if Result <> '' then Exit;
  if CompareText(ExpandConstant('{app}'), ProgramRoot) <> 0 then begin
    Result := '설치 경로를 변경할 수 없습니다. 사용자 기본 경로를 사용하세요.';
    Exit;
  end;
  if HasReparseAncestor(ProgramRoot) or ProgramTreeHasLink(ProgramRoot) then begin
    Result := '설치 경로가 연결 폴더입니다. 설치를 중단했습니다.';
    Exit;
  end;
  Result := VersionGate;
  if Result <> '' then Exit;
  Result := AcquireDataLock;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then begin
    if not ForceDirectories(ProgramRoot) then RaiseException('Cannot create program directory');
    if not SaveStringToFile(ProgramRoot + '\INSTALLING.txt', '{#ProductVersion}' + #13#10, False) then
      RaiseException('Cannot record pending installation');
    ArchivePreviousUninstaller;
    ArchiveObsolete('');
  end;
  if CurStep = ssDone then begin
    if not DeleteFile(ProgramRoot + '\INSTALLING.txt') then
      RaiseException('Cannot complete installation marker');
  end;
end;

procedure DeinitializeSetup;
begin
  ReleaseDataLock;
  ReleaseMaintenanceLock;
  if PayloadFiles <> nil then PayloadFiles.Free;
end;

function InitializeUninstall: Boolean;
var
  Reason: String;
begin
  DataLock := InvalidHandle;
  MaintenanceLock := 0;
  Reason := AcquireMaintenanceLock;
  if (Reason = '') and (HasReparseAncestor(ProgramRoot) or ProgramTreeHasLink(ProgramRoot)) then
    Reason := '설치 경로가 연결 폴더입니다. 제거를 중단했습니다.';
  if Reason = '' then Reason := AcquireDataLock;
  Result := Reason = '';
  if not Result and not UninstallSilent then MsgBox(Reason, mbError, MB_OK);
end;

procedure DeinitializeUninstall;
begin
  ReleaseDataLock;
  ReleaseMaintenanceLock;
end;
