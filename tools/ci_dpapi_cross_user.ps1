# Windows only. Proves the database key is tied to ONE Windows account: the same user can open it, a different account (SYSTEM) is refused.
$ErrorActionPreference = "Continue"
$folder = "C:\Users\Public\labuuh_dpapi_test"
$env:LABUUH_DPAPI_FOLDER = $folder
$result = "C:\Users\Public\dpapi_results.txt"
Remove-Item $result -ErrorAction SilentlyContinue
function Log($text) { Add-Content -Path $result -Value $text; Write-Host $text }

Log "== same Windows account ($env:USERNAME): create"
Log ((python -m phase0.encryption.dpapi_check create 2>&1) | Out-String)
Log "== same Windows account ($env:USERNAME): open"
Log ((python -m phase0.encryption.dpapi_check open 2>&1) | Out-String)

$python = (Get-Command python).Source
$out = "C:\Users\Public\other_out.txt"
$cmd = "C:\Users\Public\dpapi_open.cmd"
Remove-Item $out -ErrorAction SilentlyContinue
Set-Content -Path $cmd -Value "@echo off`r`nset LABUUH_DPAPI_FOLDER=$folder`r`ncd /d `"$PWD`"`r`n`"$python`" -m phase0.encryption.dpapi_check open > $out 2>&1`r`n"
schtasks /Create /TN "lbc_dpapi_other" /TR "`"$cmd`"" /SC ONCE /ST 23:59 /RU SYSTEM /RL HIGHEST /F | Out-Null
schtasks /Run /TN "lbc_dpapi_other" | Out-Null
for ($i = 0; $i -lt 45; $i++) {
    Start-Sleep 2
    if ((Test-Path $out) -and ((Get-Content $out -Raw) -match "OPENED|REFUSED|Error|Traceback")) { break }
}
Log "== a DIFFERENT Windows account (SYSTEM): open (this must be REFUSED)"
if (Test-Path $out) { Log (Get-Content $out -Raw) } else { Log "(no output: the task did not run)" }
schtasks /Delete /TN "lbc_dpapi_other" /F | Out-Null
