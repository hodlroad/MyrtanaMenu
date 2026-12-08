# Сборка 32-битной DLL для игры: native\myrtana_hook.c -> native\myrtana_hook.dll.
# Компилятор лежит в tools\zig. Пока игра запущена, DLL в ней загружена и файл не перезаписать.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..\native')
& ..\tools\zig\zig.exe cc -target x86-windows-gnu -shared -O2 -s -o myrtana_hook.dll myrtana_hook.c -luser32
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Remove-Item myrtana_hook.lib, myrtana_hook.pdb -ErrorAction SilentlyContinue
Write-Host 'Собрано: native\myrtana_hook.dll'
