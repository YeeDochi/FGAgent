# Builds the app that goes out, signed with the key of the user. Asks for its password the first time, and keeps it encrypted: only
# this user of Windows on this PC can read the file. Delete it to be asked again.
#   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1 -OnlyPassword    # asks for it and builds nothing
param(
    [string]$Key = "$HOME\laplace-release.jks",
    [string]$Kept = "$HOME\laplace-release.password",
    [switch]$OnlyPassword
)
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

function Test-Password([Security.SecureString]$Password) {
    $env:LAPLACE_KEYSTORE_PASS = [Net.NetworkCredential]::new('', $Password).Password
    if (-not $env:LAPLACE_KEYSTORE_PASS) { return $false }
    & "$env:JAVA_HOME\bin\keytool.exe" -list -keystore $Key -alias laplace -storepass:env LAPLACE_KEYSTORE_PASS | Out-Null
    return $LASTEXITCODE -eq 0
}

Push-Location "$root\android"
try {
    $env:LAPLACE_KEYSTORE = $Key
    $isKnown = $false
    if (Test-Path $Kept) {
        # Another user or another Windows can't read it
        try { $isKnown = Test-Password (Get-Content $Kept | ConvertTo-SecureString) } catch { $isKnown = $false }
        if (-not $isKnown) { Write-Host "The password in $Kept does not open the key" }
    }
    if (-not $isKnown) {
        $password = Read-Host 'Password of the key' -AsSecureString
        if (-not (Test-Password $password)) { throw 'This password does not open the key. Nothing was kept' }
        $password | ConvertFrom-SecureString | Set-Content $Kept -Encoding ascii
        Write-Host "The password is kept encrypted in $Kept"
    }
    if ($OnlyPassword) {
        Write-Host 'The password opens the key'
        exit 0
    }
    # Without the caches and the daemon, in which the password would stay
    & .\gradlew.bat :laplace:assembleRelease --no-configuration-cache --no-daemon --console=plain
    if ($LASTEXITCODE) { throw 'The build failed' }
} finally {
    Pop-Location
    Remove-Item env:LAPLACE_KEYSTORE, env:LAPLACE_KEYSTORE_PASS -ErrorAction SilentlyContinue
}
& "$root\.venv\Scripts\python.exe" -X utf8 "$root\scripts\release_app.py" check
exit $LASTEXITCODE
