; Instalador do AMS2 Engenheiro (Inno Setup 6). Gerado por build_instalador.ps1.
#define AppName "AMS2 Engenheiro"
#ifndef AppVersion
#define AppVersion "0.18"
#endif

[Setup]
AppId={{016B4D62-2619-4E95-BA7B-3109CBA81514}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Yannes
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=AMS2-Engenheiro-Instalador
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
UsePreviousAppDir=yes

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: checkedonce

[Files]
Source: "dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\{#AppName}.exe"
Name: "{autoprograms}\{#AppName}\Testar telemetria (sem IA)"; Filename: "{app}\{#AppName}.exe"; Parameters: "--telemetria"
Name: "{autoprograms}\{#AppName}\Trocar chave do Gemini"; Filename: "{app}\{#AppName}.exe"; Parameters: "--trocar-chave"
Name: "{autoprograms}\{#AppName}\Configurar botão do volante para falar"; Filename: "{app}\{#AppName}.exe"; Parameters: "--configurar-botao"
Name: "{autodesktop}\{#AppName} - botão de falar"; Filename: "{app}\{#AppName}.exe"; Parameters: "--configurar-botao"; Tasks: desktopicon
Name: "{autoprograms}\{#AppName}\Abrir configurações"; Filename: "{userappdata}\{#AppName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppName}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppName}.exe"; Parameters: "--trocar-chave"; Description: "Colocar a chave do Gemini agora"; Flags: postinstall skipifsilent
Filename: "{app}\{#AppName}.exe"; Parameters: "--configurar-botao"; Description: "Escolher o botão do volante para falar"; Flags: postinstall skipifsilent unchecked
; Depois de uma atualizacao automatica (instalacao silenciosa), reabre o engenheiro
Filename: "{app}\{#AppName}.exe"; Flags: nowait; Check: WizardSilent
