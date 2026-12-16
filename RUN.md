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
1. Create an app at https://account.upstox.com/developer/apps and note the API key, secret, and redirect URI.
2. Create `backend\.env` from `backend\.env.example` and set:
   ```powershell
   UPSTOX_API_KEY=your_api_key
   UPSTOX_API_SECRET=your_api_secret
   UPSTOX_REDIRECT_URI=http://localhost:8000/callback
   ```
3. Generate a token (rerun daily; Upstox tokens expire at 3:30 AM IST):
   ```powershell
   cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
   venv\Scripts\activate
   python scripts\upstox_login.py
   ```
   Open the printed URL, approve access, then paste the `code` parameter from the redirect URL.
   The token is written to `backend\.env` and is never printed.
4. Start the backend with Upstox selected:
   ```powershell
   cd "C:\Users\Windows 10\git-demo1\stock-predictor\backend"
   venv\Scripts\activate
   $env:APP_ENV = "development"
   $env:DATA_SOURCE = "upstox"
   uvicorn app.main:app --reload --port 8000
   ```
5. Try it:
   - http://127.0.0.1:8000/api/predict?ticker=RELIANCE.NS
   - http://127.0.0.1:8000/api/predict?ticker=%5ENSEI
## Troubleshooting
- Could not import module "main": use app.main:app from the backend folder.
- Missing script "start": use npm run dev.
- HTTP 503: set $env:APP_ENV = "development" in the same window before uvicorn.
- Path errors: keep the quotes around paths, since "Windows 10" has a space.
