@echo off
setlocal
cd /d "%~dp0"
echo ========================================
echo  Two-way Persian voice chat - v1
echo ========================================
where python >nul 2>nul
if errorlevel 1 goto :nopython
if exist .venv goto :havevenv
echo Creating virtual environment...
python -m venv .venv
if errorlevel 1 goto :venvfail
:havevenv
if not exist .venv\Scripts\python.exe goto :venvfail
call .venv\Scripts\activate.bat
echo Installing libraries (first run takes a few minutes)...
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 goto :pipfail
python -c "import flask" 2>nul
if errorlevel 1 goto :flaskfail
if exist .env goto :haveenv
copy .env.example .env >nul
echo Created .env - put your OpenRouter key in it if you have one.
:haveenv
echo.
echo App running at http://localhost:5000 - open it in your browser.
echo Press Ctrl+C to stop.
python app.py
pause
exit /b 0
:nopython
echo [ERROR] Python not found. Install Python 3.12 from python.org and tick "Add Python to PATH".
pause
exit /b 1
:venvfail
echo [ERROR] Could not create the virtual environment. Delete the .venv folder and run this file again.
pause
exit /b 1
:pipfail
echo [ERROR] Library install failed. Check your internet connection and run this file again.
pause
exit /b 1
:flaskfail
echo [ERROR] Flask is still missing after install. Delete the .venv folder and run this file again.
pause
exit /b 1
