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
## Real market data (Upstox)
Use Upstox for live and historical 5-minute NSE candles (`RELIANCE.NS`, `TCS.NS`, `^NSEI`).
Fallback data is development-only; Upstox is a real data source.

The **project root** `.env` (`stock-predictor\.env`) is the single authoritative local environment file. `backend\.env` is not loaded, so put all local settings in the root file.

1. Create an app at https://account.upstox.com/developer/apps if you use the OAuth flow, or use an Analytics Token from the Upstox developer console.
2. Copy `.env.example` to `.env` in the project root and set:
   ```powershell
   DATA_SOURCE=auto
   UPSTOX_ACCESS_TOKEN=your_analytics_token
   # only for the OAuth flow:
   UPSTOX_API_KEY=your_api_key
   UPSTOX_API_SECRET=your_api_secret
   UPSTOX_REDIRECT_URI=http://localhost:8000/callback
   ```
   With an Analytics Token the token stays valid across days; OAuth access tokens expire daily at 3:30 AM IST.
3. Only if you use the OAuth flow, generate an access token:
   ```powershell
   cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
   venv\Scripts\activate
   python scripts\upstox_login.py
   ```
   Open the printed URL, approve access, then paste the `code` parameter from the redirect URL.
   The token is written to the project root `.env` and is never printed.
4. Start the backend (`DATA_SOURCE=auto` or `upstox` both serve live quotes):
   ```powershell
   cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
   venv\Scripts\activate
   $env:APP_ENV = "development"
   uvicorn app.main:app --reload --port 8000
   ```
   `DATA_SOURCE` comes from the root `.env`; set `$env:DATA_SOURCE` only to override it for one shell.
5. Try it:
   - http://127.0.0.1:8000/api/live/%5ENSEI (live Upstox quote; requires UPSTOX_ACCESS_TOKEN)
   - http://127.0.0.1:8000/api/predict?ticker=RELIANCE.NS
   - http://127.0.0.1:8000/api/predict?ticker=%5ENSEI
## Troubleshooting
- Could not import module "main": use app.main:app from the backend folder.
- Missing script "start": use npm run dev.
- HTTP 503: set $env:APP_ENV = "development" in the same window before uvicorn.
- Path errors: keep the quotes around paths, since "Windows 10" has a space.
