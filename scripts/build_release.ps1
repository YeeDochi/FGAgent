# Builds the app that goes out, signed with the key of the user. Asks for its password, which is kept nowhere.
#   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
param([string]$Key = "$HOME\laplace-release.jks")
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
# Where they are if Android Studio or IntelliJ has put them there
if (-not $env:JAVA_HOME) {
    $env:JAVA_HOME = Get-ChildItem "$HOME\.jdks" -Directory -ErrorAction SilentlyContinue | Where-Object Name -Like '*21*' | Select-Object -Last 1 -ExpandProperty FullName
}
if (-not $env:ANDROID_HOME) {
    # What the Claude app installs in AppData is in a folder of its own, and only that app sees it in the usual place
    $folders = @("$env:LOCALAPPDATA\Android\Sdk") + (Get-ChildItem "$env:LOCALAPPDATA\Packages\Claude_*\LocalCache\Local\Android\Sdk*" -Directory -ErrorAction SilentlyContinue).FullName
    $env:ANDROID_HOME = $folders | Where-Object { Test-Path "$_\build-tools" } | Select-Object -First 1
}
foreach ($path in "$env:JAVA_HOME\bin\java.exe", "$env:ANDROID_HOME\build-tools") {
    if (-not (Test-Path $path)) { throw "$path is not there. Set JAVA_HOME and ANDROID_HOME" }
}
if (-not (Test-Path $Key)) { throw "There is no key at $Key. docs\RELEASE.md says how to make it" }

$env:LAPLACE_KEYSTORE = $Key
$env:LAPLACE_KEYSTORE_PASS = [Net.NetworkCredential]::new('', (Read-Host 'Password of the key' -AsSecureString)).Password
try {
    Push-Location "$root\android"
    # Without the caches and the daemon, in which the password would stay
    & .\gradlew.bat :laplace:assembleRelease --no-configuration-cache --no-daemon --console=plain
    if ($LASTEXITCODE) { throw 'The build failed' }
} finally {
    Pop-Location
    Remove-Item env:LAPLACE_KEYSTORE, env:LAPLACE_KEYSTORE_PASS -ErrorAction SilentlyContinue
}
& "$root\.venv\Scripts\python.exe" -X utf8 "$root\scripts\release_app.py" check
exit $LASTEXITCODE
