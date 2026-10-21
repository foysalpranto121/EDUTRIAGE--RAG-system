@echo off
rem Start EduTriage for development: the Django backend (port 8001) and the React app (port 5174),
rem each in its own window. Double-click this file, or run it from any terminal.
rem To stop a server, close its window (or press Ctrl+C in it).
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"

if not exist "%ROOT%\backend\.venv\Scripts\python.exe" (
  echo The backend's Python environment is missing: %ROOT%\backend\.venv
  echo Create it first. See edutriage\backend\README.md, section "Setup".
  pause
  exit /b 1
)
if not exist "%ROOT%\frontend\node_modules" (
  echo Installing frontend packages, first run only...
  pushd "%ROOT%\frontend"
  call npm install
  popd
)

start "EduTriage backend - port 8001" /D "%ROOT%\backend" cmd /k .venv\Scripts\python.exe manage.py runserver 127.0.0.1:8001
start "EduTriage worker" /D "%ROOT%\backend" cmd /k .venv\Scripts\python.exe manage.py run_huey --workers 1
start "EduTriage app - port 5174" /D "%ROOT%\frontend" cmd /k npm run dev -- --open

echo Started the backend, the worker and the app in three new windows.
echo The app opens in your browser at http://localhost:5174 when it is ready.
