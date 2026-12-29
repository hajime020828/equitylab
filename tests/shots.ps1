# Capture every tab with headless Edge (layout check). The server must be running.
#   powershell -File tests\shots.ps1 [-Code 7203] [-Port 8791] [-Out out\shots]
param([string]$Code = "4586", [int]$Port = 8791, [string]$Out = "$PSScriptRoot\..\out\shots", [int]$Height = 2300)
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { Write-Error "Edge not found"; exit 1 }
New-Item -ItemType Directory -Force $Out | Out-Null
$Out = (Resolve-Path $Out).Path
$prof = Join-Path $env:TEMP "equitylab_shots_profile"
$pages = @(@("home", "/"), @("screen", "/?view=screen"), @("ov", "/?code=$Code#ov"), @("tech", "/?code=$Code#tech"), @("val", "/?code=$Code#val"), @("sd", "/?code=$Code#sd"), @("fin", "/?code=$Code#fin"), @("disc", "/?code=$Code#disc"))
foreach ($p in $pages) {
    $png = Join-Path $Out "$($p[0]).png"
    $args = @("--headless=new", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=$prof", "--window-size=1500,$Height",
              "--virtual-time-budget=8000", "--screenshot=$png", "http://127.0.0.1:$Port$($p[1])")
    Start-Process -FilePath $edge -ArgumentList $args -Wait -NoNewWindow -RedirectStandardError "$env:TEMP\equitylab_shots_err.txt"
    if (Test-Path $png) { "{0,-5} {1}" -f $p[0], $png } else { "{0,-5} FAILED" -f $p[0] }
}
