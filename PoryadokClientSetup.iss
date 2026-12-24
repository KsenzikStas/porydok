; Скрипт Inno Setup 6 для сборки однофайлового установщика «Порядок» v7.3.0
; Сборка x64: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DMyArch=x64 PoryadokClientSetup.iss
; Сборка x86: "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DMyArch=x86 PoryadokClientSetup.iss
; Примечание для Windows 7 SP1 x86: используйте Inno Setup 6.0–6.2 (32-битный загрузчик 0x014C)
; либо штатный 32-битный SFX-установщик Microsoft IExpress (SysWOW64\iexpress.exe -> Machine = 0x014C).

#define MyAppName "Порядок"
#define MyAppVersion "7.3.0"
#define MyAppExeName "PoryadokClient.exe"
#ifndef MyArch
  #define MyArch "x64"
#endif

[Setup]
AppId={{9B7E4A10-5F3C-4C8B-9C1E-7A82E5D14071}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
VersionInfoVersion=7.3.0.0
DefaultDirName={localappdata}\Poryadok
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist\{#MyArch}
OutputBaseFilename=PoryadokClientSetup_{#MyArch}
SetupIconFile=widget.ico
UninstallDisplayIcon={app}\widget.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
; Do not use CloseApplications=force: the desktop may be saving its cache.
#if MyArch == "x64"
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
#endif

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на Рабочем столе"; GroupDescription: "Дополнительно:"
Name: "autostart"; Description: "Запускать автоматически при входе в Windows"; GroupDescription: "Дополнительно:"

[Files]
Source: "dist\{#MyArch}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "widget.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall_client.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "start_client.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "widget_config.example.json"; DestDir: "{app}"; Flags: onlyifdoesntexist

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\widget.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\widget.ico"; Tasks: desktopicon
Name: "{userstartup}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\widget.ico"; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить {#MyAppName}"; Flags: nowait postinstall skipifsilent
