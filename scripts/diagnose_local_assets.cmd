@echo off
setlocal
title UmaLegacyLinker - diagnostic assets locaux

set "MASTER=%~1"
if not defined MASTER set "MASTER=%LOCALAPPDATA%\Cygames\umamusume\master\master.mdb"
set "REPORT=%~dp0uma-assets-diagnostic.txt"

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Continue'; $master=$env:MASTER; $report=$env:REPORT; " ^
  "Set-Content -LiteralPath $report -Value 'UmaLegacyLinker - local assets diagnostic' -Encoding UTF8; " ^
  "function Log([string]$line) { Write-Host $line; Add-Content -LiteralPath $report -Value $line -Encoding UTF8 }; " ^
  "Log ('Date: ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss K')); " ^
  "Log ('Windows: ' + [Environment]::OSVersion.VersionString); " ^
  "Log ('Master path: ' + $master); " ^
  "if (-not (Test-Path -LiteralPath $master -PathType Leaf)) { Log 'MASTER: NOT FOUND'; Log 'Pass the full path to master.mdb as the first argument.'; exit 2 }; " ^
  "$masterItem=Get-Item -LiteralPath $master; $root=$null; " ^
  "foreach ($parent in @($masterItem.Directory) + @($masterItem.Directory.Parent)) { if ($parent -and (Test-Path (Join-Path $parent.FullName 'meta') -PathType Leaf) -and (Test-Path (Join-Path $parent.FullName 'dat') -PathType Container)) { $root=$parent.FullName; break } }; " ^
  "Log ('Master size: ' + $masterItem.Length + ' bytes'); Log ('Master modified: ' + $masterItem.LastWriteTime.ToString('o')); " ^
  "if (-not $root) { Log 'GAME DATA ROOT: NOT FOUND (expected sibling meta file and dat directory)'; exit 3 }; " ^
  "$meta=Get-Item -LiteralPath (Join-Path $root 'meta'); $dat=Get-Item -LiteralPath (Join-Path $root 'dat'); " ^
  "Log ('Game data root: ' + $root); Log ('Meta size: ' + $meta.Length + ' bytes'); Log ('Meta modified: ' + $meta.LastWriteTime.ToString('o')); Log ('Dat modified: ' + $dat.LastWriteTime.ToString('o')); " ^
  "$files=Get-ChildItem -LiteralPath $dat.FullName -File -Recurse -ErrorAction SilentlyContinue; $errors=@($Error | Select-Object -Last 5 | ForEach-Object { $_.Exception.Message }); " ^
  "$zero=@($files | Where-Object Length -eq 0); $small=@($files | Where-Object Length -le 256); " ^
  "Log ('Dat files readable/enumerated: ' + $files.Count); Log ('Zero-byte files: ' + $zero.Count); Log ('Files <= 256 bytes: ' + $small.Count); " ^
  "if ($files.Count) { Log 'Sample files (relative path | bytes | modified):'; $files | Select-Object -First 12 | ForEach-Object { Log ((Resolve-Path -LiteralPath $_.FullName -Relative) + ' | ' + $_.Length + ' | ' + $_.LastWriteTime.ToString('o')) } }; " ^
  "if ($errors.Count) { Log 'Enumeration warnings:'; $errors | ForEach-Object { Log ('- ' + $_) } }; " ^
  "Log ''; Log 'This report does not read/decrypt meta or inspect bundle contents.'; Log 'Run Prepare local visuals in the app and include its log with this report.'; " ^
  "Write-Host ('Report written to: ' + $report); Read-Host 'Press Enter to close' | Out-Null"

if errorlevel 1 (
  echo Diagnostic returned code %errorlevel%. See the report above.
  pause
)
endlocal
