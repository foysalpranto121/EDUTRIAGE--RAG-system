@echo off
rem Nightly research archive (implementation plan, Phase 9):
rem   1. back up the database with backup_db.ps1 (keeps the newest 7 nightly dumps; the pre-run
rem      dumps that run_experiment --research takes live in data\backups\pre-run and are never pruned);
rem   2. archive every succeeded experiment as CSV and JSON under data\exports\experiments
rem      (manage.py archive_experiments; existing archives are never rewritten).
rem Output goes to data\backups\nightly.log. Register it once with register_nightly_archive.ps1;
rem run it by hand before and after each research phase.
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "PY=%ROOT%\backend\.venv\Scripts\python.exe"
set "LOG=%ROOT%\data\backups\nightly.log"
if not exist "%ROOT%\data\backups" mkdir "%ROOT%\data\backups"
if not exist "%PY%" (
  echo The backend's Python environment is missing: %ROOT%\backend\.venv>> "%LOG%"
  exit /b 1
)

echo ==== %DATE% %TIME% nightly archive>> "%LOG%"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0backup_db.ps1" >> "%LOG%" 2>&1
if errorlevel 1 (
  echo Backup FAILED - see the lines above.>> "%LOG%"
  set "FAILED=1"
)
rem The archive does not depend on the backup, so it runs either way.
pushd "%ROOT%\backend"
"%PY%" manage.py archive_experiments >> "%LOG%" 2>&1
if errorlevel 1 (
  echo Experiment archive FAILED - see the lines above.>> "%LOG%"
  set "FAILED=1"
)
popd
if defined FAILED exit /b 1
echo Done.>> "%LOG%"
exit /b 0
