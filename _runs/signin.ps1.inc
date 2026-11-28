$base  = 'http://localhost:8000'
$fresh = Join-Path (Split-Path -Parent $root) 'SpeakQL-fresh-test\SpeakQL'
function Code([string]$email) {
    Start-Sleep -Seconds 3
    Set-Location $fresh
    $found = (docker compose logs --tail 600 api 2>&1 | Select-String -Pattern "SIGN-IN CODE for $([regex]::Escape($email)) is (\d{6})" | Select-Object -Last 1)
    if (-not $found) { throw "no code for $email in the API log" }
    return $found.Matches[0].Groups[1].Value
}
function SignIn([string]$email) {
    for ($try = 1; $try -le 2; $try++) {
        try { Invoke-RestMethod -Method Post -Uri "$base/api/auth/login/request-otp" -ContentType 'application/json' -Body (@{ email = $email } | ConvertTo-Json) | Out-Null; break }
        catch { Log "code request for $email refused; waiting 65 s"; Start-Sleep -Seconds 65 }
    }
    $s = Invoke-RestMethod -Method Post -Uri "$base/api/auth/login/verify" -ContentType 'application/json' -Body (@{ email = $email; code = (Code $email) } | ConvertTo-Json)
    Log "signed in as $email (tokens not printed)"
    return $s
}
