@echo off
REM ===========================================================================
REM  install.bat -- one-click setup for MANO to Houdini.
REM
REM  Installs Python 3.10 if missing, builds the pipeline venv, downloads the
REM  model weights, and registers the HDA with Houdini.
REM
REM  Safe to re-run: every step checks before it acts.
REM
REM  What it does NOT install: Houdini itself, and DART (a licensed ~1.9 GB
REM  download you fetch yourself -- see README.md).
REM ===========================================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
title MANO to Houdini - installer

set "VENV_PY=%USERPROFILE%\.venvs\hand_mano310\Scripts\python.exe"
set "PY="

echo.
echo  ==========================================================
echo   MANO to Houdini -- installer
echo  ==========================================================
echo.
echo   This will:
echo     1. install Python 3.10 if you don't have it
echo     2. build a venv at %%USERPROFILE%%\.venvs\hand_mano310
echo     3. download ~4.3 GB of model weights
echo     4. tell Houdini where to find the asset
echo.
echo   Disk needed: about 11 GB. Time: 15-40 min on a fresh machine.
echo   Everything is skipped if it's already there, so re-running is cheap.
echo.

REM --------------------------------------------------------------- licence ---
echo  ----------------------------------------------------------
echo   MANO licence -- please read
echo  ----------------------------------------------------------
echo.
echo   This installer downloads the MANO hand model. MANO is free for
echo   NON-COMMERCIAL RESEARCH ONLY. Its terms forbid commercial, military,
echo   surveillance and pornographic use, and forbid redistribution.
echo.
echo   Commercial use -- INCLUDING VFX WORK YOU ARE PAID FOR -- needs a
echo   separate licence from the Max Planck Institute.
echo.
echo     Register:  https://mano.is.tue.mpg.de/register.php
echo     Licence:   https://mano.is.tue.mpg.de/license.html
echo     Commercial enquiries:  ps-license@tue.mpg.de
echo.
echo   The download is automatic, but the licence still binds you. Please
echo   read it before continuing.
echo.
set "ACCEPT="
set /p "ACCEPT=  Type YES to confirm you accept the MANO licence: "
if /i not "%ACCEPT%"=="YES" goto :declined

REM ---------------------------------------------------------------- python ---
echo.
echo  [1/4] Looking for Python 3.10 ...
call :find_py310
if defined PY goto :have_python

echo        Not found. Installing it with winget ...
where winget >nul 2>nul
if errorlevel 1 goto :no_winget

winget install -e --id Python.Python.3.10 --scope user --accept-package-agreements --accept-source-agreements
if errorlevel 1 (
    echo        Per-user install failed; retrying without --scope user ...
    winget install -e --id Python.Python.3.10 --accept-package-agreements --accept-source-agreements
)

call :find_py310
if defined PY goto :have_python

REM winget succeeded but this console's PATH is stale -- try the usual location.
if exist "%LOCALAPPDATA%\Programs\Python\Python310\python.exe" (
    set "PY=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
    goto :have_python
)
echo.
echo   Python 3.10 was installed, but this window can't see it yet --
echo   its PATH was set before the install.
echo.
echo   CLOSE this window and run install.bat again. It will pick up
echo   where it left off.
echo.
goto :end

:have_python
echo        Using: !PY!

REM ------------------------------------------------------------------ venv ---
echo.
echo  [2/4] Building the venv and installing dependencies ...
echo        First run downloads PyTorch and friends -- this is the slow part.
echo.
"!PY!" src\setup_env.py
if errorlevel 1 goto :venv_failed
if not exist "%VENV_PY%" goto :venv_failed

REM ---------------------------------------------------------------- weights ---
echo.
echo  [3/4] Downloading model weights ...
echo.
"%VENV_PY%" src\prefetch_models.py
if errorlevel 1 (
    echo.
    echo        Prefetch had a problem. Not fatal -- the weights download
    echo        on your first track instead. Carrying on.
)

REM ---------------------------------------------------------------- houdini ---
echo.
echo  [4/4] Registering the asset with Houdini ...
echo.
"!PY!" src\install_houdini_package.py
if errorlevel 1 (
    echo.
    echo        Couldn't write the Houdini package. Install the asset by hand:
    echo        Assets -^> Install Asset Library -^> houdini\mano_to_houdini.hda
)

echo.
echo  ==========================================================
echo   Done.
echo  ==========================================================
echo.
echo   Restart Houdini, then in a /obj geo node:
echo       Tab -^> MANO to Houdini 1.00
echo.
echo   Optional: for the textured DART hand, download dart_assets
echo   yourself and run
echo       "%VENV_PY%" src\_extract_mano_uv.py path\to\dart_assets
echo   See README.md.
echo.
goto :end

REM ----------------------------------------------------------------- exits ---
:declined
echo.
echo   Not accepted -- nothing was installed.
echo.
echo   You can't use this pipeline without accepting the MANO licence,
echo   because MANO is the hand model it tracks. If the non-commercial
echo   terms don't suit you, contact ps-license@tue.mpg.de about a
echo   commercial licence.
echo.
goto :end

:no_winget
echo.
echo   winget isn't available on this machine, so Python can't be
echo   installed automatically.
echo.
echo   Install Python 3.10 by hand, tick "Add python.exe to PATH", then
echo   run install.bat again:
echo       https://www.python.org/downloads/release/python-31011/
echo.
goto :end

:venv_failed
echo.
echo   Setting up the environment failed. The log above says why.
echo.
echo   Common causes:
echo     - no internet, or a proxy blocking pypi.org
echo     - not enough disk space; the venv needs about 8.6 GB
echo.
echo   Fix it and re-run install.bat -- it resumes rather than restarting.
echo.
goto :end

REM ------------------------------------------------------------- functions ---
:find_py310
REM Set PY to a Python 3.10 interpreter, or leave it empty. Mirrors the probes in
REM setup_env.py's find_py310 so the two agree on what counts.
REM Resolve to sys.executable rather than keeping the launcher command: "py -3.10" is a
REM command plus an argument, so "%PY%" script.py would expand to '"py -3.10" script.py'
REM and fail. A real .exe path survives quoting, which paths with spaces need.
for %%C in ("py -3.10" "python3.10" "python") do (
    for /f "delims=" %%V in ('%%~C -c "import sys;print('%%d.%%d'%%sys.version_info[:2])" 2^>nul') do (
        if "%%V"=="3.10" (
            for /f "delims=" %%E in ('%%~C -c "import sys;print(sys.executable)" 2^>nul') do (
                set "PY=%%E"
                exit /b 0
            )
        )
    )
)
exit /b 1

:end
echo.
pause
endlocal
