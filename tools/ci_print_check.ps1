# Windows only. Sends the real label and A4 pages through Qt and the Windows print system to a virtual printer that writes a file,
# to prove the Windows printing path works (it does NOT prove anything about your real label printer).
$ErrorActionPreference = "Continue"
$dir = "C:\Users\Public\prints"
New-Item -ItemType Directory -Force $dir | Out-Null
$result = Join-Path $dir "result.txt"
Remove-Item $result -ErrorAction SilentlyContinue
function Log($text) { Add-Content -Path $result -Value $text; Write-Host $text }

$jobs = @(
    @{ Name = "CI Label PDF"; File = "$dir\label.pdf"; Args = @("--sample", "label", "--copies", "1") },
    @{ Name = "CI A4 PDF";    File = "$dir\a4.pdf";    Args = @("--sample", "note") }
)
foreach ($job in $jobs) {
    Remove-Item $job.File -ErrorAction SilentlyContinue
    try {
        Add-PrinterPort -Name $job.File -ErrorAction Stop
        Add-Printer -Name $job.Name -DriverName "Microsoft Print to PDF" -PortName $job.File -ErrorAction Stop
        Log "added printer '$($job.Name)' -> $($job.File)"
    } catch { Log "could not add printer $($job.Name): $($_.Exception.Message)"; continue }
    $output = python -m printing.cli @($job.Args) --printer $job.Name 2>&1 | Out-String
    Log "print program said: $output"
    for ($i = 0; $i -lt 30; $i++) { if ((Test-Path $job.File) -and ((Get-Item $job.File).Length -gt 0)) { Start-Sleep 2; break }; Start-Sleep 2 }
}
Log "--- what the printers produced:"
Log ((python tools/pdf_info.py "$dir\label.pdf" "$dir\a4.pdf" 2>&1) | Out-String)
