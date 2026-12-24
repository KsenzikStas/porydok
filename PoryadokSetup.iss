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
VersionInfoVersion={#Ver}.0
DefaultDirName={code:InstallFolder}
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist\setup
OutputBaseFilename=Poryadok{#Role}Setup-{#Ver}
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
