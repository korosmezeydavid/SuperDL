#define MyAppVersion "1.5.1"
[Setup]
AppId=SuperDLHungarianVoices
AppName=SuperDL – Magyar hangok
AppVersion={#MyAppVersion}
AppPublisher=Kőrösmezey Dávid
DefaultDirName={%USERPROFILE}\.superdl
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=installer
OutputBaseFilename=SuperDL-Magyar-Hangok-{#MyAppVersion}
Compression=zip/1
WizardStyle=modern
CloseApplications=no
RestartApplications=no
UninstallDisplayName=SuperDL magyar hangcsomag
UninstallFilesDir={app}\magyar-hangok\uninstall
SetupLogging=yes
InfoBeforeFile=_tts_ready_pack\TELEPITES.txt
[Languages]
Name: "hungarian"; MessagesFile: "compiler:Languages\Hungarian.isl"
[Files]
Source: "_tts_ready_pack\stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Messages]
FinishedLabel=A magyar hangok és motorok használatra készek. Indítsd újra a SuperDL-t, és válaszd a Magyar hangok felolvasót. Külön hangletöltés vagy Python-telepítés nem szükséges.
