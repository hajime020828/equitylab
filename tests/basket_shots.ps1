# Screenshot each tab with headless Edge (for layout checks): powershell -File tests\basket_shots.ps1 [-Out DIR] [-W 1920] [-H 1200]
param([string]$Out = "$env:TEMP\basketlab_shots", [int]$W = 1920, [int]$H = 1200, [string]$Url = "http://127.0.0.1:8790/")
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
New-Item -ItemType Directory -Force $Out | Out-Null
$prof = Join-Path $Out "_profile"
foreach ($t in 'ov', 'hold', 'exp', 'liq', 'risk', 'perf', 'reb') {
    $png = Join-Path $Out "$t.png"
    $a = @("--headless=new", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=$prof", "--window-size=$W,$H",
        "--virtual-time-budget=4000", "--screenshot=$png", "$Url#$t")
    Start-Process -FilePath $edge -ArgumentList $a -Wait -NoNewWindow 2>$null
    if (Test-Path $png) { "$t -> $png" } else { "$t FAILED" }
}
