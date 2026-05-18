@echo off
set "PROJECT_DIR=%~dp0"
:: Remove trailing backslash
if "%PROJECT_DIR:~-1%"=="\" set "PROJECT_DIR=%PROJECT_DIR:~0,-1%"

echo Setting up VN Job Pulse daily scheduler at 6:00 PM...

schtasks /create /tn "VN Job Pulse" ^
  /tr "cmd /c cd /d \"%PROJECT_DIR%\" && python -m src.pipeline >> \"%PROJECT_DIR%\pipeline.log\" 2>&1" ^
  /sc daily ^
  /st 18:00 ^
  /f ^
  /ru %USERNAME%

echo.
echo Done! Task scheduled at 6:00 PM daily.
echo Pipeline output logged to: %PROJECT_DIR%\pipeline.log
echo.
echo To verify:   schtasks /query /tn "VN Job Pulse"
echo To run now:  schtasks /run /tn "VN Job Pulse"
echo To remove:   schtasks /delete /tn "VN Job Pulse" /f
pause
