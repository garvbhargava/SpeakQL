# SpeakQL job (written by the chat; run by watch.ps1)
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$name    = 'step8-fixes-merge'
$runs    = 'C:\Users\Garv\Desktop\Projects\SpeakQL\Project-Notes\_runs'
$root    = 'C:\Users\Garv\Desktop\Projects\SpeakQL'
$pending = Join-Path $runs 'pending'
$logs    = Join-Path $runs 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log     = Join-Path $logs ("{0}-{1}.log" -f (Get-Date -Format 'yyyy-MM-dd_HHmm'), $name)

function Log([string]$t) { Write-Host $t; Add-Content -Path $log -Value $t -Encoding UTF8 }
function Step([string]$title, [scriptblock]$cmd) {
    Log ''; Log "=== $title"
    $global:LASTEXITCODE = 0
    & $cmd 2>&1 | ForEach-Object { Log ("$_") }
    $code = $LASTEXITCODE
    Log "--- exit $code"
    return $code
}
function Stop-Run([string]$why) {
    Log ''; Log "STOPPED: $why"
    Log ("=== RUN COMPLETE {0}" -f (Get-Date -Format 'HH:mm:ss')); exit 1
}
function Clean([string]$folder, [string]$branch) {
    Set-Location (Join-Path $root $folder)
    $b = (git rev-parse --abbrev-ref HEAD).Trim()
    if ($b -ne $branch) { Stop-Run "$folder is on $b, not $branch" }
    $dirty = @(git status --porcelain)
    if ($dirty.Count -ne 0) { Stop-Run ("$folder is not clean: " + ($dirty -join ', ')) }
}

