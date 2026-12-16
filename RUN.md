# Stock Predictor: Run Locally (Windows PowerShell)
Use two PowerShell windows.
## Backend (Terminal 1)
First time only:
```powershell
cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```
Every time:
```powershell
cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
venv\Scripts\activate
$env:APP_ENV = "development"
uvicorn app.main:app --reload --port 8000
```
API docs: http://127.0.0.1:8000/docs
## Frontend (Terminal 2)
First time only:
```powershell
cd "C:\Users\Windows 10\git-demo1\stock-predictor\frontend"
npm install
```
Every time:
```powershell
npm run dev
```
Open http://localhost:5173
## Troubleshooting
- Could not import module "main": use app.main:app from the backend folder.
- Missing script "start": use npm run dev.
- HTTP 503: set $env:APP_ENV = "development" in the same window before uvicorn.
- Path errors: keep the quotes around paths, since "Windows 10" has a space.
