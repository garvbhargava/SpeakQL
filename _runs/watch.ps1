# SpeakQL job watcher. Start it once and leave the window open:
#   powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\Garv\Desktop\Projects\SpeakQL\Project-Notes\_runs\watch.ps1
# The chat drops a job (a .ps1 file) into _runs\queue; this window runs it,
# moves it to _runs\queue-done, and the job writes its log to _runs\logs,
# which the chat reads. Jobs run one at a time, oldest first. Ctrl+C stops it.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$queue = Join-Path $PSScriptRoot 'queue'
$done  = Join-Path $PSScriptRoot 'queue-done'
New-Item -ItemType Directory -Force -Path $queue, $done | Out-Null
$beat  = Join-Path $PSScriptRoot 'watcher-alive.txt'
Write-Host "SpeakQL watcher started $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss'). Leave this window open; Ctrl+C stops it."
while ($true) {
    Set-Content -Path $beat -Value (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') -Encoding ascii
    $job = Get-ChildItem -Path $queue -Filter '*.ps1' | Sort-Object Name | Select-Object -First 1
    if ($job) {
        $target = Join-Path $done ("{0}-{1}" -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $job.Name)
        Move-Item -Path $job.FullName -Destination $target
        Write-Host ""
        Write-Host "=== running $($job.Name) at $(Get-Date -Format 'HH:mm:ss')"
        & powershell -NoProfile -ExecutionPolicy Bypass -File $target
        Write-Host "=== finished $($job.Name) at $(Get-Date -Format 'HH:mm:ss'), waiting for the next job"
    }
    Start-Sleep -Seconds 5
}
