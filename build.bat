@echo off

py -3 -m pip install -r requirements.txt

py -3 -m PyInstaller --onefile --windowed ^
  --name "StrangeRecovery" ^
  --icon "icon.ico" ^
  --add-data "icon.ico;." ^
  --collect-all PIL ^
  --collect-all tkinterdnd2 ^
  --add-binary "bin\untrunc.exe;bin" ^
  obs_fixer.py

echo.
echo Termine. L'executable se trouve dans dist\StrangeRecovery.exe
pause
