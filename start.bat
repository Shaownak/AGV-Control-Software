@echo off
rem Fleet Control Station - start everything on this PC with one click.
rem   start.bat                    simulated AGVs (fake_agv) + backend + desktop app
rem   start.bat browser            ... with the UI in the browser instead of the desktop app
rem   start.bat docker             one AGV running the real robot software in Docker (needs Docker Desktop)
rem   start.bat gazebo             the same robot software on a physics-simulated AGV in Gazebo (Docker)
rem   start.bat docker 3           three AGVs with the real robot software on one map (1-5)
rem   start.bat docker browser     both options
rem   start.bat none               no simulator (real AGVs on the network)
rem Stop everything with stop.bat.
setlocal
rem Folder of this file, captured before SHIFT (which also shifts %0).
set "FCS_ROOT=%~dp0"
set SIM=fake
set UI=desktop
set COUNT=0
:args
if "%~1"=="" goto run
if /I "%~1"=="fake" set SIM=fake
if /I "%~1"=="docker" set SIM=docker
if /I "%~1"=="gazebo" set SIM=gazebo
if /I "%~1"=="none" set SIM=none
if /I "%~1"=="browser" set UI=browser
if /I "%~1"=="desktop" set UI=desktop
echo %~1| findstr /r "^[0-9][0-9]*$" >nul && set COUNT=%~1
shift
goto args
:run
powershell -NoProfile -ExecutionPolicy Bypass -File "%FCS_ROOT%scripts\start.ps1" -Sim %SIM% -Ui %UI% -Count %COUNT%
if errorlevel 1 (
  echo.
  echo Start failed - see the messages above.
)
echo.
echo This window can be closed; the application keeps running in its own windows.
pause
