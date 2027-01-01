; Windows installer. Installing a newer version replaces the old one and leaves the company's data alone:
; the data is in the user's own .labuuh_cargo folder, which neither this nor the uninstaller touches.
[Setup]
; Never change AppId: it is how Windows knows this is the same app
AppId={{C7A2D9E4-5B1F-4C38-9A60-2E8F1B7D4A53}
AppName=Labuuh Cargo
AppVersion={#Version}
AppPublisher=Labuuh Cargo
DefaultDirName={autopf}\Labuuh Cargo
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
CloseApplications=yes
ArchitecturesAllowed=x64compatible
; Qt 6.10 needs Windows 10 version 1809 or newer. Older Windows gets a clear message.
MinVersion=10.0.17763
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=LabuuhCargo-Setup-{#Version}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\ui\styles\icons\app.ico
UninstallDisplayIcon={app}\Labuuh Cargo.exe

[InstallDelete]
; Files from the previous version must not mix with the new ones
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\Licences"

[Files]
Source: "..\dist\Labuuh Cargo\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "{src}\enrol.json"; DestDir: "{app}"; Flags: external skipifsourcedoesntexist
Source: "..\build\licenses\*"; DestDir: "{app}\Licences"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Labuuh Cargo"; Filename: "{app}\Labuuh Cargo.exe"
Name: "{autodesktop}\Labuuh Cargo"; Filename: "{app}\Labuuh Cargo.exe"

[Run]
Filename: "{app}\Labuuh Cargo.exe"; Description: "Open Labuuh Cargo"; Flags: nowait postinstall skipifsilent
