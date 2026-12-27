@echo off
if not defined LOGGED (
  set LOGGED=1
  call "%~f0" > "%~dp0pull-test-deploy-log.txt" 2>&1
  echo Finished. The full record is in pull-test-deploy-log.txt, in the same folder as this file.
  pause
  exit /b
)
cd /d %~dp0
echo === Twin update: pull, tests, deploy ===
echo Running in: %CD%
echo --- Pulling from GitHub ---
git pull
if errorlevel 1 (echo PULL FAILED - stopping, nothing was deployed. & exit /b 1)
set PY=
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
if not defined PY if exist venv\Scripts\python.exe set PY=venv\Scripts\python.exe
if not defined PY (where py >nul 2>nul && set PY=py)
if not defined PY (where python >nul 2>nul && set PY=python)
if not defined PY (echo NO PYTHON FOUND - stopping, nothing was deployed. & exit /b 1)
echo Using Python: %PY%
echo --- Running test_texting.py ---
%PY% test_texting.py
if errorlevel 1 (echo TEXTING TEST FAILED - stopping, nothing was deployed. & exit /b 1)
echo --- Running test_save_ledger.py ---
%PY% test_save_ledger.py
if errorlevel 1 (echo SAVE LEDGER TEST FAILED - stopping, nothing was deployed. & exit /b 1)
echo --- Running test_callog.py ---
%PY% test_callog.py
if errorlevel 1 (echo CALLOG TEST FAILED - stopping, nothing was deployed. & exit /b 1)
echo --- Tests passed. Deploying with flyctl ---
flyctl deploy
if errorlevel 1 (echo DEPLOY FAILED - see the output above. & exit /b 1)
echo === ALL DONE ===
