@echo off
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
set PYTHON_MANAGER_AUTOMATIC_INSTALL=false
py -3 -I -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 goto launch_py
python -I -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>&1
if not errorlevel 1 goto launch_python
echo Требуется Python 3.10 или новее. Откройте DOCKER.txt.
set "result=1"
goto finished
:launch_py
py -3 -I -X utf8 deploy\demo.py
set "result=%errorlevel%"
goto finished
:launch_python
python -I -X utf8 deploy\demo.py
set "result=%errorlevel%"
:finished
popd
if not "%result%"=="0" pause
exit /b %result%

