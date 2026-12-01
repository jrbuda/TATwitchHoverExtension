@echo off
REM ===========================================================================
REM  The Archives - champion hover overlay
REM  Double-click this file to start. Leave the window open while you cast.
REM ===========================================================================

cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 goto nopython

echo.
echo   Starting the overlay bridge...
echo.
python bridge.py %*
goto done

:nopython
echo.
echo   ============================================================
echo    Python was not found on this PC.
echo.
echo    Ask for the packaged TheArchivesOverlay.exe instead - it
echo    needs no install. Or install Python 3.11+ from
echo    https://www.python.org/downloads/ and run this again.
echo   ============================================================
echo.
pause

:done
if errorlevel 1 pause
