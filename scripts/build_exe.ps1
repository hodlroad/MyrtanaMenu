# Сборка ArcholosMenu.exe и ZIP для релиза.
# Нужно окружение .venv-build с PyInstaller и зависимостями:
#   py -3.15 -m venv .venv-build
#   .venv-build\Scripts\python.exe -m pip install pyinstaller -r requirements.txt
# Результат: release\ArcholosMenu-<версия>-windows-x64.zip
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $root '.venv-build\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Нет окружения .venv-build: создайте его по инструкции в начале скрипта' }
$dll = Join-Path $root 'native\archolos_hook.dll'
if (-not (Test-Path $dll)) { throw 'Нет native\archolos_hook.dll: сначала соберите её через scripts\build_dll.ps1' }

$version = & $python -c "import sys; sys.path.insert(0, r'$root'); from archolos_menu import __version__; print(__version__)"
if ($LASTEXITCODE) { exit $LASTEXITCODE }

# Рабочие файлы PyInstaller держим во временной папке, а не в проекте
$work = Join-Path $env:TEMP 'ArcholosMenu-build'
Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $work | Out-Null
$entry = Join-Path $work 'launcher.py'
Set-Content $entry "from archolos_menu.app import main`nmain()" -Encoding utf8NoBOM

& $python -m PyInstaller --noconfirm --clean --windowed --name ArcholosMenu `
    --icon (Join-Path $root 'assets\icon.ico') `
    --add-data "$(Join-Path $root 'assets\icon.ico');assets" `
    --add-data "$dll;native" `
    --collect-all zenkit `
    --paths $root `
    --workpath (Join-Path $work 'build') --specpath $work --distpath (Join-Path $work 'dist') `
    $entry
if ($LASTEXITCODE) { exit $LASTEXITCODE }

# Рядом с EXE: наша лицензия, инструкция и лицензии компонентов
$app = Join-Path $work 'dist\ArcholosMenu'
Copy-Item (Join-Path $root 'LICENSE'), (Join-Path $root 'README.md') $app
$licenses = New-Item -ItemType Directory (Join-Path $app 'licenses')
Copy-Item (Join-Path $root 'licenses\*') $licenses
$base = & $python -c "import sys; print(sys.base_prefix)"
Copy-Item (Join-Path $base 'LICENSE.txt') (Join-Path $licenses 'Python.txt')
$tk = Get-ChildItem (Join-Path $base 'tcl') -Recurse -Filter license.terms | Select-Object -First 1
if ($tk) { Copy-Item $tk.FullName (Join-Path $licenses 'Tcl-Tk.txt') }

$release = Join-Path $root 'release'
New-Item -ItemType Directory $release -Force | Out-Null
$zip = Join-Path $release "ArcholosMenu-$version-windows-x64.zip"
Remove-Item $zip -ErrorAction SilentlyContinue
Compress-Archive -Path $app -DestinationPath $zip
Remove-Item $work -Recurse -Force
Write-Host "Собрано: $zip"
Write-Host "SHA-256: $((Get-FileHash $zip -Algorithm SHA256).Hash)"
