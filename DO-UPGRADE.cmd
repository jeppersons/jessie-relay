@echo off
if not defined LOGGED (
  set LOGGED=1
  call "%~f0" > "%~dp0upgrade-log.txt" 2>&1
  echo Finished. The full record is in upgrade-log.txt, in the same folder as this file.
  pause
  exit /b
)
cd /d %~dp0
echo === Twin upgrade: tests, commit, push, deploy ===
echo Running in: %CD%
set PY=
if exist .venv\Scripts\python.exe set PY=.venv\Scripts\python.exe
if not defined PY if exist venv\Scripts\python.exe set PY=venv\Scripts\python.exe
if not defined PY (where py >nul 2>nul && set PY=py)
if not defined PY (where python >nul 2>nul && set PY=python)
if not defined PY (echo NO PYTHON FOUND - stopping, nothing was uploaded. & exit /b 1)
echo Using Python: %PY%
echo --- Running test_texting.py ---
%PY% test_texting.py
if errorlevel 1 (echo TEXTING TEST FAILED - stopping, nothing was uploaded. & exit /b 1)
echo --- Running test_tools.py ---
%PY% test_tools.py
if errorlevel 1 (echo TOOLS TEST FAILED - stopping, nothing was uploaded. & exit /b 1)
echo --- Tests passed. Committing ---
if exist README-UPLOAD.txt del README-UPLOAD.txt
git add -A -- . ":!DO-UPGRADE.cmd" ":!upgrade-log.txt"
git commit -m "Twin upgrade Dec 20 2026: 15 textables (Twain, teaser, presentation, Ada, Karellen set, Episode 20), Twain shelf (70 of 71 originals, 4,071,100 words), brain 2026-12-20.1 with promoter posture, link-set test pin, Bridge refreshed (Dec 19 docket edition; AI-ed + nuclear summaries Dec 20)"
if errorlevel 1 (echo COMMIT FAILED - stopping. & exit /b 1)
echo --- Pushing to GitHub ---
git push
if errorlevel 1 (echo PUSH FAILED - stopping. & exit /b 1)
echo --- Deploying with flyctl ---
flyctl deploy
echo === ALL DONE ===
