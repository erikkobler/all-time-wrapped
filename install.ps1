# super-wrapped (all-time-wrapped) installer for Windows.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/erikkobler/all-time-wrapped/main/install.ps1 | iex"
#
# Installs uv (https://docs.astral.sh/uv/, brings its own Python), installs all-time-wrapped
# with it, prepares a browser for the Spotify login, puts a start shortcut on the desktop
# and starts the app. Run the same line again to update.
& {
    $ErrorActionPreference = "Stop"
    $ref = if ($env:ATW_REF) { $env:ATW_REF } else { "main" }
    $src = "https://github.com/erikkobler/all-time-wrapped/archive/refs/heads/$ref.zip"

    Write-Host "==> super-wrapped: installing (this takes a minute or two the first time)"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Write-Host "==> Installing uv"
            Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
            $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
        }
    }

    # a copy that is still running would keep showing the old version
    Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -match 'all-time-wrapped(\.exe)?"?\s+web|all_time_wrapped\.cli\s+web' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

    uv tool install --python 3.12 --force --reinstall --refresh "all-time-wrapped @ $src"
    if ($LASTEXITCODE -ne 0) { throw "Installing all-time-wrapped failed (see the messages above)." }
    $bin = (uv tool dir --bin | Out-String).Trim()
    $atw = Join-Path $bin "all-time-wrapped.exe"
    uv tool update-shell | Out-Null

    Write-Host "==> Preparing the browser for the Spotify login"
    & $atw setup-browser
    if ($LASTEXITCODE -ne 0) { throw "No browser could be prepared for the Spotify login." }
    & $atw shortcut

    Write-Host "==> Done. Next time, double-click 'super-wrapped' on your desktop."
    Write-Host "==> Starting super-wrapped now (keep this window open; close it to stop the app)"
    & $atw web
}
