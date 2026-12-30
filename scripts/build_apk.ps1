<#
.SYNOPSIS
    One-click local APK builder for FGAgent (Laplace).
.EXAMPLE
    .\scripts\build_apk.ps1
    .\scripts\build_apk.ps1 -RunParityTests
#>
param(
    [switch]$RunParityTests
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$AndroidDir = Join-Path $RepoRoot "android"
$DistDir = Join-Path $RepoRoot "dist"

# Auto-detect JDK 17/21 if JAVA_HOME is not set
if (-not $env:JAVA_HOME -or -not (Test-Path (Join-Path $env:JAVA_HOME "bin\java.exe"))) {
    $candidates = @(
        "$env:USERPROFILE\.jdks\jdk-21*",
        "$env:USERPROFILE\.jdks\jdk-17*",
        "C:\Program Files\Android\Android Studio\jbr",
        "C:\Program Files\JetBrains\IntelliJ IDEA*\jbr",
        "C:\Program Files\Java\jdk-21*",
        "C:\Program Files\Eclipse Adoptium\jdk-21*"
    )
    foreach ($pat in $candidates) {
        $found = Get-Item $pat -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($found -and (Test-Path (Join-Path $found.FullName "bin\java.exe"))) {
            $env:JAVA_HOME = $found.FullName
            break
        }
    }
}

if (-not $env:JAVA_HOME) {
    throw "JAVA_HOME not found. Please install JDK 21 or set JAVA_HOME."
}
$env:PATH = "$($env:JAVA_HOME)\bin;$env:PATH"
Write-Host "[Laplace APK] Using JAVA_HOME=$($env:JAVA_HOME)" -ForegroundColor Cyan

# Auto-detect Android SDK if ANDROID_HOME is not set
if (-not $env:ANDROID_HOME -or -not (Test-Path $env:ANDROID_HOME)) {
    foreach ($sdk in @("$env:LOCALAPPDATA\Android\Sdk", "C:\Android\Sdk", "D:\Android\Sdk")) {
        if (Test-Path $sdk) {
            $env:ANDROID_HOME = $sdk
            break
        }
    }
}
if (-not $env:ANDROID_HOME -and -not (Test-Path (Join-Path $AndroidDir "local.properties"))) {
    Write-Warning "Android SDK (ANDROID_HOME) not found on this PC. Install Android SDK or use GitHub Actions (.github/workflows/build-apk.yml) to build APK in the cloud!"
}

Push-Location $AndroidDir
try {
    if ($RunParityTests) {
        Write-Host "[Laplace APK] Running DeckParityTest & GrowthParityTest..." -ForegroundColor Cyan
        .\gradlew.bat :scripts:test --tests "*DeckParityTest" --tests "*GrowthParityTest" --console=plain
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }

    Write-Host "[Laplace APK] Building :laplace:assembleDebug..." -ForegroundColor Cyan
    .\gradlew.bat :laplace:assembleDebug --console=plain
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

$ApkSrc = Get-ChildItem -Path (Join-Path $AndroidDir "laplace\build\outputs\apk\debug") -Filter "*.apk" | Select-Object -First 1
if (-not $ApkSrc) {
    throw "APK output not found under android/laplace/build/outputs/apk/debug"
}

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
$Stamp = Get-Date -Format "yyyyMMdd-HHmm"
$ApkDest = Join-Path $DistDir "Laplace-debug-$Stamp.apk"
$ApkLatest = Join-Path $DistDir "Laplace-debug-latest.apk"
Copy-Item $ApkSrc.FullName $ApkDest -Force
Copy-Item $ApkSrc.FullName $ApkLatest -Force

$SizeMB = [math]::Round($ApkSrc.Length / 1MB, 1)
Write-Host "`n[Laplace APK] Build complete! ($SizeMB MB)" -ForegroundColor Green
Write-Host "  Latest : $ApkLatest"
Write-Host "  Stamped: $ApkDest"
