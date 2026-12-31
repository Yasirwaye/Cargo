# Windows only. Proves the database key is tied to ONE Windows user: the same user can open it, another user is refused.
$ErrorActionPreference = "Continue"
$folder = "C:\Users\Public\labuuh_dpapi_test"
$env:LABUUH_DPAPI_FOLDER = $folder
$result = "C:\Users\Public\dpapi_results.txt"
Remove-Item $result -ErrorAction SilentlyContinue
function Log($text) { Add-Content -Path $result -Value $text; Write-Host $text }

Log "== same Windows user: create"
Log ((python -m phase0.encryption.dpapi_check create 2>&1) | Out-String)
Log "== same Windows user: open"
Log ((python -m phase0.encryption.dpapi_check open 2>&1) | Out-String)

$password = "Zq9!" + [guid]::NewGuid().ToString("N")
net user lbcother $password /add | Out-Null
icacls "$PWD" /grant "lbcother:(OI)(CI)RX" /T /Q | Out-Null
icacls $folder /grant "lbcother:(OI)(CI)F" /T /Q | Out-Null
$secure = ConvertTo-SecureString $password -AsPlainText -Force
$credential = New-Object System.Management.Automation.PSCredential(".\lbcother", $secure)
$python = (Get-Command python).Source
$out = "C:\Users\Public\other_out.txt"; $err = "C:\Users\Public\other_err.txt"
Remove-Item $out, $err -ErrorAction SilentlyContinue
$env:LABUUH_DPAPI_FOLDER = $folder
try {
    Start-Process -FilePath $python -ArgumentList "-m", "phase0.encryption.dpapi_check", "open" -WorkingDirectory "$PWD" `
        -Credential $credential -LoadUserProfile -RedirectStandardOutput $out -RedirectStandardError $err -Wait
    Log "== a DIFFERENT Windows user: open (this must be REFUSED)"
    if (Test-Path $out) { Log (Get-Content $out -Raw) }
    if (Test-Path $err) { Log (Get-Content $err -Raw) }
} catch {
    Log "== could not start the second user's process: $($_.Exception.Message)"
}
