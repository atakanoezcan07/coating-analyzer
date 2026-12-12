@echo off
rem Builds dist\CoatingAnalyzer\CoatingAnalyzer.exe and dist\CoatingAnalyzer-windows.zip
cd /d "%~dp0\.."
where uv >nul 2>nul || (echo Install uv first: https://docs.astral.sh/uv/ & exit /b 1)
if not exist .venv uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]" || exit /b 1
.venv\Scripts\pyinstaller --noconfirm --clean coating_analyzer.spec || exit /b 1
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\CoatingAnalyzer -DestinationPath dist\CoatingAnalyzer-windows.zip"
echo Done: dist\CoatingAnalyzer\CoatingAnalyzer.exe
