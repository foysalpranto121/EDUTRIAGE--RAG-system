@echo off
rem Start a local llama.cpp server for the research pipeline.
rem
rem   start_llama_server.cmd             the generator: Qwen2.5-3B-Instruct Q4_K_M, port 8080, fully on the GPU
rem   start_llama_server.cmd judge       the offline judge: Qwen2.5-7B-Instruct Q4_K_M, port 8081, partial offload
rem
rem The model path is passed as an absolute path, because a strict research run checks that /props
rem reports the exact GGUF file it hashed. Never run the judge and the generator at the same time on
rem the 4 GB GPU (proposal section 8.1): stop one window before starting the other.
rem
rem The server binary is LLAMA_SERVER_EXE when set, otherwise the newest data\tools\llama.cpp\*\bin build.
rem For the generator-scale and second-family studies, set GENERATOR_MODEL_PATH (absolute) and LLM_MODEL
rem to the study model, and LLAMA_EXTRA_ARGS for model-specific flags, for example
rem   set LLAMA_EXTRA_ARGS=--reasoning-budget 0     (Qwen3-4B, non-thinking)
rem To stop the server, close its window (or press Ctrl+C in it).
setlocal
for %%I in ("%~dp0..") do set "ROOT=%%~fI"

set "ROLE=%~1"
if "%ROLE%"=="" set "ROLE=generator"

if /I "%ROLE%"=="generator" (
  set "MODEL=%ROOT%\data\models\qwen-generator\qwen2.5-3b-instruct-q4_k_m.gguf"
  if defined GENERATOR_MODEL_PATH set "MODEL=%GENERATOR_MODEL_PATH%"
  if not defined LLM_MODEL set "LLM_MODEL=qwen2.5-3b-instruct"
  set "PORT=8080"
  set "GPU_LAYERS=99"
) else if /I "%ROLE%"=="judge" (
  set "MODEL=%ROOT%\data\evaluation\judge\qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf"
  if not defined EVALUATION_JUDGE_MODEL set "EVALUATION_JUDGE_MODEL=qwen2.5-7b-instruct"
  set "PORT=8081"
  set "GPU_LAYERS=16"
) else (
  echo Unknown role "%ROLE%". Use "generator" or "judge".
  exit /b 1
)
if /I "%ROLE%"=="generator" (set "ALIAS=%LLM_MODEL%") else (set "ALIAS=%EVALUATION_JUDGE_MODEL%")
if defined LLAMA_GPU_LAYERS set "GPU_LAYERS=%LLAMA_GPU_LAYERS%"
rem LLAMA_PARALLEL=N serves N requests at once (run_experiment --parallel N), each with a full
rem 4096-token context; batched requests are faster but not bit-identical to one at a time.
set "PARALLEL=1"
if defined LLAMA_PARALLEL set "PARALLEL=%LLAMA_PARALLEL%"
set /a CONTEXT=4096*PARALLEL

if not exist "%MODEL%" (
  echo The %ROLE% model is missing: %MODEL%
  echo Download it first, from edutriage\backend:
  echo   .venv\Scripts\python.exe manage.py prepare_research_models --role %ROLE% --download
  if /I "%ROLE%"=="judge" echo   ^(the role is called offline_judge^)
  pause
  exit /b 1
)

if not defined LLAMA_SERVER_EXE (
  for /f "delims=" %%D in ('dir /b /ad /o:n "%ROOT%\data\tools\llama.cpp" 2^>nul') do (
    if exist "%ROOT%\data\tools\llama.cpp\%%D\bin\llama-server.exe" set "LLAMA_SERVER_EXE=%ROOT%\data\tools\llama.cpp\%%D\bin\llama-server.exe"
  )
)
if not defined LLAMA_SERVER_EXE (
  echo No llama-server.exe was found. Put a llama.cpp Windows CUDA build in
  echo   %ROOT%\data\tools\llama.cpp\^<build^>\bin\
  echo or set LLAMA_SERVER_EXE to its full path. See docs\research-ready-runbook.md.
  pause
  exit /b 1
)

echo Starting the %ROLE% server: %ALIAS% on http://127.0.0.1:%PORT% with %GPU_LAYERS% GPU layers and %PARALLEL% slot(s)
echo Binary: %LLAMA_SERVER_EXE%
start "EduTriage llama-server - %ROLE% - port %PORT%" "%LLAMA_SERVER_EXE%" -m "%MODEL%" --alias "%ALIAS%" --host 127.0.0.1 --port %PORT% -c %CONTEXT% -np %PARALLEL% -ngl %GPU_LAYERS% %LLAMA_EXTRA_ARGS%
echo The server opens in a new window. It is ready when http://127.0.0.1:%PORT%/health reports ok.
