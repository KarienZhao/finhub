@echo off
chcp 65001 >nul
cd /d "%~dp0backend"

if not exist ".venv" (
  python -m venv .venv
)

call .venv\Scripts\activate.bat
pip install -q -r requirements.txt

echo 启动 FinHub ^> http://127.0.0.1:8100
uvicorn app.main:app --host 127.0.0.1 --port 8100
