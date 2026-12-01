@echo off
setlocal
REM ===========================================================================
REM  The Archives - published overlay bridge
REM
REM  Use this one for the Twitch extension. It reads the relay token from
REM  relay\relay-token.txt and publishes the live roster to
REM  https://overlay.budaslounge.com.
REM
REM  Start Overlay.bat is still the local/OBS-only launcher; it does not
REM  publish to the relay.
REM ===========================================================================

cd /d "%~dp0"

if not exist "relay\relay-token.txt" (
  echo.
  echo   Missing relay\relay-token.txt.
  echo   Get the publish token from the maintainer and put it in that file.
  echo.
  pause
  exit /b 1
)

set /p TA_TOKEN=<relay\relay-token.txt
if "%TA_TOKEN%"=="" (
  echo.
  echo   relay\relay-token.txt is empty.
  echo.
  pause
  exit /b 1
)

where python >nul 2>nul
if errorlevel 1 goto packaged

echo.
echo   Starting the PUBLISHED overlay bridge...
echo   Leave this window open for the whole cast.
echo.
python bridge.py --no-open --publish https://overlay.budaslounge.com/api/publish --token "%TA_TOKEN%" %*
goto done

:packaged
if not exist "dist\TheArchivesOverlay.exe" (
  echo.
  echo   Python was not found and dist\TheArchivesOverlay.exe is missing.
  echo.
  pause
  exit /b 1
)

echo.
echo   Starting the PUBLISHED overlay bridge (packaged)...
echo   Leave this window open for the whole cast.
echo.
"dist\TheArchivesOverlay.exe" --no-open --publish https://overlay.budaslounge.com/api/publish --token "%TA_TOKEN%" %*

:done
if errorlevel 1 pause
endlocal
