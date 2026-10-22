@echo off
rem Start EduTriage in research mode: the generator server, the backend, the worker and the app,
rem each in its own window, with the research settings below (backend\.env stays the demo config;
rem variables set here take precedence over it). Then print the research preflight.
rem
rem   start_research.cmd            everything
rem   start_research.cmd noapp      without the React app (batch experiments only)
rem
rem Override any setting by setting it before calling this script, for example
rem   set VERIFIER_DEVICE=cpu & scripts\start_research.cmd
rem To stop, close the windows. Never start the judge (start_llama_server.cmd judge) while the
rem generator runs: the 4 GB GPU holds one of them (proposal section 8.1).
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "PY=%ROOT%\backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo The backend's Python environment is missing: %ROOT%\backend\.venv
  pause
  exit /b 1
)

if not defined PIPELINE_MODE set "PIPELINE_MODE=real"
if not defined RETRIEVAL_BACKEND set "RETRIEVAL_BACKEND=semantic"
if not defined RETRIEVAL_DEVICE set "RETRIEVAL_DEVICE=cpu"
if not defined VERIFIER_BACKEND set "VERIFIER_BACKEND=neural"
if not defined VERIFIER_DEVICE set "VERIFIER_DEVICE=cuda"
if not defined VERIFIER_DTYPE set "VERIFIER_DTYPE=float16"
if not defined RESEARCH_MEASURE_GPU set "RESEARCH_MEASURE_GPU=true"
if not defined EVALUATION_FAITHFULNESS_BACKEND set "EVALUATION_FAITHFULNESS_BACKEND=alignscore"
rem AlignScore was validated against the official code on the GPU; score stages run with the GPU free.
if not defined EVALUATION_ALIGN_DEVICE set "EVALUATION_ALIGN_DEVICE=cuda"
if not defined GENERATION_SHOW_ANSWER_OPTIONS set "GENERATION_SHOW_ANSWER_OPTIONS=false"
if not defined LLM_SERVER_URL set "LLM_SERVER_URL=http://127.0.0.1:8080"
if not defined LLM_MODEL set "LLM_MODEL=qwen2.5-3b-instruct"
if not defined EVALUATION_JUDGE_URL set "EVALUATION_JUDGE_URL=http://127.0.0.1:8081"
if not defined EVALUATION_JUDGE_MODEL set "EVALUATION_JUDGE_MODEL=qwen2.5-7b-instruct"

curl -s -m 2 %LLM_SERVER_URL%/health | find "ok" >nul
if errorlevel 1 (
  start "EduTriage generator - port 8080" cmd /k "%~dp0start_llama_server.cmd" generator
  echo Waiting for the generator server...
  for /l %%N in (1,1,120) do (
    curl -s -m 2 %LLM_SERVER_URL%/health | find "ok" >nul && goto server_ready
    timeout /t 1 /nobreak >nul
  )
  echo The generator did not become healthy within two minutes; see its window.
  pause
  exit /b 1
)
:server_ready
echo Generator server: %LLM_SERVER_URL% is healthy.

start "EduTriage backend (research) - port 8001" /D "%ROOT%\backend" cmd /k "%PY%" manage.py runserver 127.0.0.1:8001
start "EduTriage worker (research)" /D "%ROOT%\backend" cmd /k "%PY%" manage.py run_huey --workers 1
if /I not "%~1"=="noapp" (
  if not exist "%ROOT%\frontend\node_modules" (
    pushd "%ROOT%\frontend"
    call npm install
    popd
  )
  start "EduTriage app - port 5174" /D "%ROOT%\frontend" cmd /k npm run dev -- --open
)

echo.
echo Research preflight (inventory only; it never claims research readiness by itself):
pushd "%ROOT%\backend"
"%PY%" manage.py research_preflight
popd
echo.
echo Next: research-ready-runbook.md. Run experiments from this window's settings, for example
echo   cd /d "%ROOT%\backend" ^& "%PY%" manage.py run_experiment --help
endlocal & (
  set "PIPELINE_MODE=%PIPELINE_MODE%"
  set "RETRIEVAL_BACKEND=%RETRIEVAL_BACKEND%"
  set "RETRIEVAL_DEVICE=%RETRIEVAL_DEVICE%"
  set "VERIFIER_BACKEND=%VERIFIER_BACKEND%"
  set "VERIFIER_DEVICE=%VERIFIER_DEVICE%"
  set "VERIFIER_DTYPE=%VERIFIER_DTYPE%"
  set "RESEARCH_MEASURE_GPU=%RESEARCH_MEASURE_GPU%"
  set "EVALUATION_FAITHFULNESS_BACKEND=%EVALUATION_FAITHFULNESS_BACKEND%"
  set "EVALUATION_ALIGN_DEVICE=%EVALUATION_ALIGN_DEVICE%"
  set "GENERATION_SHOW_ANSWER_OPTIONS=%GENERATION_SHOW_ANSWER_OPTIONS%"
  set "LLM_SERVER_URL=%LLM_SERVER_URL%"
  set "LLM_MODEL=%LLM_MODEL%"
  set "EVALUATION_JUDGE_URL=%EVALUATION_JUDGE_URL%"
  set "EVALUATION_JUDGE_MODEL=%EVALUATION_JUDGE_MODEL%"
)
