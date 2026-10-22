@echo off
rem Official AlignScore reference export, then local validation (research-ready-runbook.md, "Evaluator").
rem
rem   run_reference.cmd setup     create the Python 3.9 upstream environment and download roberta-large
rem   run_reference.cmd export    score cases.json with the official code (CPU, about 4 GB RAM)
rem   run_reference.cmd validate  compare the local adapter with the export (backend venv)
rem
rem Nothing else may use much memory while exporting: stop llama-server and other research processes.
setlocal
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
set "UP=%ROOT%\data\evaluation\upstream"
set "ENV=%UP%\env"
set "HF_HOME=%UP%\hf-home"
set "CONDA=C:\ProgramData\miniconda3\Scripts\conda.exe"
if defined CONDA_EXE set "CONDA=%CONDA_EXE%"
set "REVISION=a0936d5afee642a46b22f6c02a163478447aa493"
set "EXPORT=%ROOT%\data\evaluation\official-reference.json"

if /I "%~1"=="setup" goto setup
if /I "%~1"=="export" goto export
if /I "%~1"=="validate" goto validate
echo Usage: run_reference.cmd setup^|export^|validate
exit /b 1

:setup
if not exist "%UP%\AlignScore" git clone https://github.com/yuh-zha/AlignScore.git "%UP%\AlignScore" || exit /b 1
git -C "%UP%\AlignScore" checkout --quiet %REVISION% || exit /b 1
if not exist "%ENV%\python.exe" "%CONDA%" create --yes --prefix "%ENV%" python=3.9 || exit /b 1
"%ENV%\python.exe" -m pip install --no-input -r "%~dp0requirements-upstream.txt" || exit /b 1
"%ENV%\python.exe" -I -c "from huggingface_hub import snapshot_download as d; print(d('roberta-large', revision='main', allow_patterns=['config.json','merges.txt','vocab.json','tokenizer.json','tokenizer_config.json','model.safetensors']))" || exit /b 1
exit /b 0

:export
for /f "usebackq delims=" %%R in ("%HF_HOME%\hub\models--roberta-large\refs\main") do set "SNAPSHOT=%HF_HOME%\hub\models--roberta-large\snapshots\%%R"
if not defined SNAPSHOT (echo Run "run_reference.cmd setup" first. & exit /b 1)
set "OFFICIAL=%ROOT%\data\evaluation\alignscore\AlignScore-large.ckpt"
set "SLIM=%UP%\AlignScore-large.weights-only.ckpt"
if not exist "%SLIM%" "%ENV%\python.exe" -I "%~dp0slim_checkpoint.py" --checkpoint "%OFFICIAL%" --output "%SLIM%" || exit /b 1
"%ENV%\python.exe" -I "%~dp0export_reference.py" --upstream "%UP%\AlignScore" --cases "%~dp0cases.json" ^
  --checkpoint "%OFFICIAL%" --weights-only "%SLIM%" --base-model "%ROOT%\data\evaluation\roberta-large" ^
  --hub-snapshot "%SNAPSHOT%" --nltk-data "%ROOT%\data\evaluation\nltk_data" --output "%EXPORT%"
exit /b %ERRORLEVEL%

:validate
rem Validate on the device research scoring uses (part of the evaluator identity).
if not defined EVALUATION_ALIGN_DEVICE set "EVALUATION_ALIGN_DEVICE=cuda"
cd /d "%ROOT%\backend"
".venv\Scripts\python.exe" manage.py validate_evaluator --reference "%EXPORT%" --output "%ROOT%\data\evaluation\alignscore-validation.json"
exit /b %ERRORLEVEL%
