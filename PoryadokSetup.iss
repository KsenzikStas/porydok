#define Ver "7.4.0"
#ifdef Server
  #define Role "Server"
  #define Title "Порядок — Сервер"
  #define Folder "PoryadokServer"
  #define Config "server_config.json"
#else
  #define Role "Client"
  #define Title "Порядок"
  #define Folder "Poryadok"
  #define Config "widget_config.json"
#endif
#define Bin "Poryadok" + Role + ".exe"

[Setup]
#ifdef Server
AppId={{BCC963D1-FB37-49B6-A282-3587D3229883}
#else
AppId={{9B7E4A10-5F3C-4C8B-9C1E-7A82E5D14071}
#endif
AppName={#Title}
AppVersion={#Ver}
VersionInfoVersion={#Ver}.1
DefaultDirName={code:InstallFolder}
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist\setup
OutputBaseFilename=Poryadok{#Role}Setup-{#Ver}-r4
SetupIconFile=widget.ico
UninstallDisplayIcon={app}\{#Bin}
WizardStyle=modern
Compression=lzma2/fast
SolidCompression=no
CloseApplications=no
RestartApplications=no
UsePreviousTasks=yes
#ifdef Server
InfoBeforeFile=Server-First-Run.txt
#endif

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"
Name: "autostart"; Description: "Запускать при входе в Windows"; Flags: unchecked

[Files]
Source: "dist\x64\{#Bin}"; DestDir: "{app}"; Flags: ignoreversion; Check: IsWin64
Source: "dist\x86\{#Bin}"; DestDir: "{app}"; Flags: ignoreversion; Check: not IsWin64
Source: "widget.ico"; DestDir: "{app}"; Flags: ignoreversion
#ifdef Server
Source: "Server-First-Run.txt"; DestDir: "{app}"; Flags: ignoreversion
#endif

[Icons]
Name: "{autoprograms}\{#Title}"; Filename: "{app}\{#Bin}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#Title}"; Filename: "{app}\{#Bin}"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userstartup}\{#Title}"; Filename: "{app}\{#Bin}"; WorkingDir: "{app}"; Tasks: autostart
#ifdef Server
Name: "{autoprograms}\Порядок — Первый запуск сервера"; Filename: "{app}\Server-First-Run.txt"
#endif

[Run]
Filename: "{app}\{#Bin}"; WorkingDir: "{app}"; Description: "Запустить «{#Title}»"; Flags: nowait postinstall skipifsilent

[Code]
var
  PurgeData, CleanupFailed: Boolean;
  Connection: TInputQueryWizardPage;
#ifdef Server
  Certificates: TInputFileWizardPage;
#endif

function InstallFolder(Param: String): String;
begin
  Result := ExpandConstant('{localappdata}\{#Folder}');
  if not FileExists(Result + '\{#Bin}') and
     (FileExists('C:\{#Folder}\{#Bin}') or FileExists('C:\{#Folder}\{#Config}')) then
    Result := 'C:\{#Folder}';
end;

function ConfigExists: Boolean;
begin
  Result := FileExists(AddBackslash(WizardDirValue) + '{#Config}');
end;

procedure InitializeWizard;
begin
#ifdef Server
  Connection := CreateInputQueryPage(wpSelectDir, 'Подключение к серверу',
    'Локальная работа или доступ по сети',
    'Для одного ПК оставьте 127.0.0.1. Для сети укажите IPv4 этого сервера. На следующем шаге выберите сертификат и ключ TLS.');
  Connection.Add('Адрес IPv4 для прослушивания', False);
  Connection.Add('Порт', False);
  Connection.Values[0] := '127.0.0.1';
  Connection.Values[1] := '8000';
  Certificates := CreateInputFilePage(Connection.ID, 'Защищённое подключение',
    'Сертификат и ключ остаются в выбранной папке',
    'Выберите файлы PEM. Сертификат должен быть действителен для имени сервера и доверен на АРМ. Защитите доступ к ключу.');
  Certificates.Add('Сертификат и цепочка доверия', 'Сертификаты|*.pem;*.crt|Все файлы|*.*', '.pem');
  Certificates.Add('Закрытый ключ PEM', 'Ключи|*.pem;*.key|Все файлы|*.*', '.pem');
#else
  Connection := CreateInputQueryPage(wpSelectDir, 'Подключение к серверу',
    'Этот адрес можно изменить при входе',
    'Для сети укажите адрес вида https://server.example.org:8000. Если сервер установлен на этом же ПК, оставьте предложенное значение.');
  Connection.Add('Адрес сервера', False);
  Connection.Values[0] := 'http://127.0.0.1:8000';
#endif
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = Connection.ID) and ConfigExists;
#ifdef Server
  if PageID = Certificates.ID then
    Result := ConfigExists or (Connection.Values[0] = '127.0.0.1');
#endif
end;

function ValidPort(S: String): Boolean;
var N: Integer;
begin
  N := StrToIntDef(S, 0);
  Result := (N > 0) and (N <= 65535) and (IntToStr(N) = S);
end;

function ValidIPv4(S: String): Boolean;
var I, P, N: Integer; Part: String;
begin
  Result := False;
  for I := 1 to 4 do begin
    P := Pos('.', S);
    if I = 4 then P := Length(S) + 1;
    if P < 2 then Exit;
    Part := Copy(S, 1, P-1);
    N := StrToIntDef(Part, -1);
    if (N < 0) or (N > 255) or (IntToStr(N) <> Part) then Exit;
    Delete(S, 1, P);
  end;
  Result := True;
end;

function ValidURL(S: String): Boolean;
var I, P: Integer;
begin
  Result := False;
  if Pos('http://127.0.0.1:', S) = 1 then begin
    Result := ValidPort(Copy(S, 18, Length(S)));
    Exit;
  end;
  if Pos('https://', S) <> 1 then Exit;
  Delete(S, 1, 8);
  P := Pos(':', S);
  if P > 0 then begin
    if not ValidPort(Copy(S, P+1, Length(S))) then Exit;
    S := Copy(S, 1, P-1);
  end;
  if S = '' then Exit;
  for I := 1 to Length(S) do
    if Pos(Copy(S, I, 1), 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-') = 0 then Exit;
  Result := True;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = Connection.ID then begin
    Connection.Values[0] := Trim(Connection.Values[0]);
#ifdef Server
    Result := ValidIPv4(Connection.Values[0]) and ValidPort(Connection.Values[1]);
    if not Result then MsgBox('Проверьте IPv4 и порт от 1 до 65535.', mbError, MB_OK);
#else
    Result := ValidURL(Connection.Values[0]);
    if not Result then MsgBox('Укажите HTTPS-адрес без пути или http://127.0.0.1:8000 для локального сервера.', mbError, MB_OK);
#endif
  end;
#ifdef Server
  if CurPageID = Certificates.ID then begin
    Result := FileExists(Certificates.Values[0]) and FileExists(Certificates.Values[1]);
    if not Result then MsgBox('Выберите оба файла TLS.', mbError, MB_OK);
  end;
#endif
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Path: String;
begin
  Result := '';
  Path := AddBackslash(WizardDirValue);
#ifdef Server
  if FileExists(Path + 'PoryadokClient.exe') then
#else
  if FileExists(Path + 'PoryadokServer.exe') then
#endif
    Result := 'Для клиента и сервера нужны разные папки.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var Lines: TArrayOfString; Data, Path: String;
begin
  if CurStep <> ssPostInstall then Exit;
  Path := ExpandConstant('{app}\{#Config}');
  if FileExists(Path) then Exit;
#ifdef Server
  Data := '{"host":"' + Connection.Values[0] + '","port":' + Connection.Values[1];
  if Connection.Values[0] <> '127.0.0.1' then begin
    if not FileExists(Certificates.Values[0]) or not FileExists(Certificates.Values[1]) then
      RaiseException('Не найдены файлы TLS.');
    Data := Data + ',"tls_certfile":"' + Certificates.Values[0] + '","tls_keyfile":"' + Certificates.Values[1] + '"';
    StringChangeEx(Data, '\', '\\', True);
  end;
  Data := Data + '}';
#else
  Data := '{"server_url":"' + Connection.Values[0] + '","remember_login":false}';
#endif
  SetArrayLength(Lines, 1);
  Lines[0] := Data;
  if not SaveStringsToUTF8File(Path, Lines, False) then RaiseException('Не удалось записать настройки.');
end;

// Only named runtime files belong to this installation. Never recurse into
// user-selected directories, follow junctions or remove arbitrary backups.

function FileAttrs(Name: String): LongWord;
  external 'GetFileAttributesW@kernel32.dll stdcall';
function OpenExclusive(Name: String; Access, Share, Security, Disposition, Flags, Template: LongWord): Integer;
  external 'CreateFileW@kernel32.dll stdcall';
function ReleaseHandle(Handle: Integer): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function IsLink(Name: String): Boolean;
var Attr: LongWord;
begin
  Attr := FileAttrs(Name);
  Result := (Attr <> $FFFFFFFF) and ((Attr and $400) <> 0);
end;

function Available(Name: String): Boolean;
var H: Integer;
begin
  Result := not FileExists(Name);
  if Result then Exit;
  H := OpenExclusive(Name, $40000000, 0, 0, 3, 0, 0);
  Result := H <> -1;
  if Result then ReleaseHandle(H);
end;

function InitializeUninstall: Boolean;
var Base: String;
begin
  Base := ExpandConstant('{app}');
  Result := not IsLink(Base) and Available(Base + '\{#Bin}');
#ifdef Server
  Result := Result and Available(Base + '\server_tasks.db');
#endif
  if not Result then
    SuppressibleMsgBox('Невозможно безопасно удалить «{#Title}».' + #13#10 +
#ifdef Server
      'Остановите сервер через Ctrl+C и закройте программы, работающие с базой.' +
#else
      'Завершите клиент через меню значка в области уведомлений Windows.' +
#endif
      '' + #13#10 + 'Проверьте права на папку и убедитесь, что она не является ссылкой. Затем повторите удаление.',
      mbError, MB_OK, IDOK);
end;

function ConfirmPurge: Boolean;
var I: Integer;
begin
  Result := False;
  if UninstallSilent then begin
    for I := 1 to ParamCount do
      if ParamStr(I) = '/PURGE={#Role}-DELETE-DATA' then Result := True;
    Exit;
  end;
  Result := MsgBox('Удалить также данные приложения из папки' + #13#10 +
    ExpandConstant('{app}') + '?' + #13#10#13#10 +
#ifdef Server
    'Да — удалить базу всех пользователей, поручения, вложения, настройки, пакеты обновлений и автоматические копии. Это необратимо.' +
#else
    'Да — удалить настройки, локальный кэш и журнал клиента. Данные на сервере останутся.' +
#endif
    '' + #13#10 + 'Нет — сохранить данные для повторной установки.',
    mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
#ifdef Server
  if Result then
    Result := MsgBox('Окончательно удалить данные сервера и его автоматические резервные копии?' +
      '' + #13#10 + 'Убедитесь, что сохранили нужную резервную копию отдельно.' +
      '' + #13#10 + 'Выберите «Нет», чтобы оставить данные.', mbError, MB_YESNO or MB_DEFBUTTON2) = IDYES;
#endif
end;

procedure EraseKnown(Name: String);
begin
  if FileExists(Name) then begin
    if IsLink(Name) or not DeleteFile(Name) then begin
      CleanupFailed := True;
      Log('Could not remove application file: ' + Name);
    end;
  end;
end;

#ifdef Server
function HexSuffix(S: String; Count: Integer): Boolean;
var I: Integer;
begin
  Result := False;
  if Length(S) < Count + 2 then Exit;
  if S[Length(S) - Count] <> '_' then Exit;
  for I := Length(S) - Count + 1 to Length(S) do
    if Pos(Copy(S, I, 1), '0123456789abcdef') = 0 then Exit;
  Result := True;
end;

// Attachments end with "_" and a full UUID (since r3) or its first 6 digits (older ones).
function UuidSuffix(S: String): Boolean;
var I: Integer;
begin
  Result := False;
  if Length(S) < 38 then Exit;
  S := Copy(S, Length(S) - 36, 37);
  if S[1] <> '_' then Exit;
  for I := 2 to 37 do
    if (I = 10) or (I = 15) or (I = 20) or (I = 25) then begin
      if S[I] <> '-' then Exit;
    end else if Pos(Copy(S, I, 1), '0123456789abcdef') = 0 then Exit;
  Result := True;
end;

function OwnedFile(Kind, Name: String): Boolean;
var Stem, Ext: String;
begin
  Name := Lowercase(Name);
  if (Kind = 'client_updates') and (ExtractFileExt(Name) = '.tmp') then
    Name := ChangeFileExt(Name, '');
  Stem := ChangeFileExt(Name, '');
  Ext := ExtractFileExt(Name);
  Result := False;
  if Kind = 'server_uploads' then
    Result := HexSuffix(Stem, 6) or UuidSuffix(Stem)
  else if Kind = 'server_backups' then
    Result := (Ext = '.zip') and (Copy(Stem, 1, 17) = 'pre_plan_replace_') and
              (Length(Stem) = 25) and HexSuffix(Stem, 8)
  else if Kind = 'client_updates' then
    Result := (Name = 'manifest.json') or ((Ext = '.exe') and HexSuffix(Stem, 64) and
      ((Copy(Stem, 1, Length(Stem)-64) = 'poryadokclient_x64_') or
       (Copy(Stem, 1, Length(Stem)-64) = 'poryadokclient_x86_')));
end;

procedure CleanStore(Base, Kind: String);
var Folder: String; Entry: TFindRec;
begin
  Folder := Base + Kind;
  if not DirExists(Folder) then Exit;
  if IsLink(Folder) then begin CleanupFailed := True; Exit; end;
  if FindFirst(Folder + '\*', Entry) then begin
    try
      repeat
        if ((Entry.Attributes and $10) = 0) and OwnedFile(Kind, Entry.Name) then
          EraseKnown(Folder + '\' + Entry.Name);
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  end;
  if not RemoveDir(Folder) then CleanupFailed := True;
end;
#endif

procedure CurUninstallStepChanged(Step: TUninstallStep);
var Base: String;
begin
  Base := ExpandConstant('{app}\');
  if Step = usUninstall then begin
    PurgeData := ConfirmPurge;
    EraseKnown(Base + '{#Bin}.old');
    EraseKnown(Base + '{#Bin}.previous');
    EraseKnown(Base + '{#Bin}.new');
    if PurgeData then begin
      EraseKnown(Base + '{#Config}');
      EraseKnown(Base + '{#Config}.tmp');
#ifdef Server
      EraseKnown(Base + 'server_tasks.db');
      EraseKnown(Base + 'server_tasks.db-shm');
      EraseKnown(Base + 'server_tasks.db-wal');
      EraseKnown(Base + 'server_tasks.db-journal');
      EraseKnown(Base + 'server_tasks.json');
      EraseKnown(Base + 'initial_admin_password.txt');
      CleanStore(Base, 'server_uploads');
      CleanStore(Base, 'client_updates');
      CleanStore(Base, 'server_backups');
#else
      EraseKnown(Base + 'tasks_cache.json');
      EraseKnown(Base + 'tasks_cache.json.tmp');
      EraseKnown(Base + 'client_error.log');
#endif
    end;
  end;
  if Step = usPostUninstall then begin
    if PurgeData and DirExists(ExpandConstant('{app}')) then
      RemoveDir(ExpandConstant('{app}'));
    if CleanupFailed then
      SuppressibleMsgBox('В папке остались файлы или ссылки. Проверьте их вручную:' +
        '' + #13#10 + Base, mbInformation, MB_OK, IDOK);
  end;
end;
