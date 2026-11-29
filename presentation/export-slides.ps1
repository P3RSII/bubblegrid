# Exports every slide of bubblegrid-pitch.html (including backup slides) as a 1920x1080 PNG.
# Each slide is rendered in its final state: all clicks done, camera already in place, no controls.
# Needs an internet connection (satellite imagery and fonts load online).
# Run:  powershell -ExecutionPolicy Bypass -File .\export-slides.ps1
$deck   = Join-Path $PSScriptRoot 'bubblegrid-pitch.html'
$out    = Join-Path $PSScriptRoot 'slides'
$slides = 10
$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chrome) { throw 'Chrome or Edge not found.' }
New-Item -ItemType Directory -Force $out | Out-Null
$profile = Join-Path $env:TEMP 'bubblegrid-export-profile'
$url = 'file:///' + ($deck -replace '\\','/' -replace ' ','%20')
for ($n = 0; $n -lt $slides; $n++) {
  $png = Join-Path $out ('slide-{0:D2}.png' -f ($n + 1))
  & $chrome --headless=new --hide-scrollbars --window-size=1920,1080 --force-device-scale-factor=1 `
            --virtual-time-budget=30000 --user-data-dir="$profile" --screenshot="$png" "$url`?export=$n" 2>$null | Out-Null
  Write-Host "slide $($n + 1) -> $png"
}
Write-Host "Done. $slides images in $out"
