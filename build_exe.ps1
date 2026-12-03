param(
    [switch]$OneDir,
    [switch]$OneFile,
    [switch]$Console
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $root

# Eski kök spec'i sil
if (Test-Path "KuponBot.spec") {
    Remove-Item "KuponBot.spec" -Force
    Write-Host "Eski KuponBot.spec silindi" -ForegroundColor Yellow
}

Write-Host "PyInstaller kuruluyor..." -ForegroundColor Cyan
python -m pip install -r requirements-build.txt

$mode = if ($OneFile) { "--onefile" } elseif ($OneDir) { "--onedir" } else { "--onedir" }

$consoleMode = if ($Console) { "--console" } else { "--windowed" }

$excludes = @(
    "pytest", "_pytest",
    "streamlit",
    "matplotlib", "PIL",
    "pyarrow", "numba", "llvmlite", "scipy",
    "lxml", "win32com", "pandas.tests"
)
$excludeArgs = $excludes | ForEach-Object { @("--exclude-module", $_) }

$addDataArgs = @(
    @("--add-data", "$root\config.toml;."),
    @("--add-data", "$root\team_aliases.toml;.")
)
if (Test-Path "$root\data\cache") {
    $addDataArgs += @("--add-data", "$root\data\cache;data/cache")
}

Write-Host "KuponBot.exe derleniyor ($mode, $consoleMode)..." -ForegroundColor Cyan
python -m PyInstaller `
    --noconfirm `
    --clean `
    $consoleMode `
    --name KuponBot `
    $mode `
    --specpath build\spec `
    --collect-data tzdata `
    --collect-submodules kupon `
    --hidden-import tzdata `
    @excludeArgs `
    @addDataArgs `
    gui.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller basarisiz oldu (cikis kodu: $LASTEXITCODE)"
}

$outExe = if ($mode -eq "--onefile") { "dist\KuponBot.exe" } else { "dist\KuponBot\KuponBot.exe" }
Write-Host "" -NoNewline
Write-Host "Tamamlandi: $root\$outExe" -ForegroundColor Green
Write-Host "Not: Veritabani, loglar ve raporlar exe'nin yaninda olusur." -ForegroundColor DarkGray