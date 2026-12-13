; cdss_setup.iss — Instalador de Windows (Inno Setup 6) para el CDSS
; Se compila desde construir_instalador.bat. Instala sin permisos de administrador, en la carpeta del usuario.
; La base de datos queda en %LOCALAPPDATA%\CDSS_APS y NO se borra al desinstalar.

[Setup]
AppId={{6E8B3A52-1C4D-4F7A-9B2E-5D0C7A41E3F9}
AppName=Sistema de Apoyo a la Decisión Clínica en Atención Primaria
AppVersion=1.0
AppVerName=CDSS APS 1.0
AppPublisher=Leticia Rivera C. — Ingeniería Civil Biomédica, Universidad de Valparaíso
DefaultDirName={localappdata}\Programs\CDSS_APS
DefaultGroupName=CDSS APS
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=salida
OutputBaseFilename=CDSS_APS_Instalador
SetupIconFile=cdss.ico
UninstallDisplayIcon={app}\CDSS.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "dist\CDSS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\plantilla_carga_EMP.xlsx"; DestDir: "{app}"; Flags: ignoreversion
Source: "LEEME_USUARIO.txt"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{group}\CDSS APS"; Filename: "{app}\CDSS.exe"; IconFilename: "{app}\CDSS.exe"
Name: "{group}\Instrucciones de uso"; Filename: "{app}\LEEME_USUARIO.txt"
Name: "{group}\Desinstalar CDSS APS"; Filename: "{uninstallexe}"
Name: "{userdesktop}\CDSS APS"; Filename: "{app}\CDSS.exe"; IconFilename: "{app}\CDSS.exe"; Tasks: escritorio

[Run]
Filename: "{app}\CDSS.exe"; Description: "Abrir el CDSS ahora"; Flags: nowait postinstall skipifsilent
