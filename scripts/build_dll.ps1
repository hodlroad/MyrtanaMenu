# Сборка 32-битной DLL для игры: native\archolos_hook.c -> native\archolos_hook.dll.
# Компилятор лежит в tools\zig. Пока игра запущена, DLL в ней загружена и файл не перезаписать.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..\native')
& ..\tools\zig\zig.exe cc -target x86-windows-gnu -shared -O2 -s -o archolos_hook.dll archolos_hook.c -luser32
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Remove-Item archolos_hook.lib, archolos_hook.pdb -ErrorAction SilentlyContinue
Write-Host 'Собрано: native\archolos_hook.dll'
