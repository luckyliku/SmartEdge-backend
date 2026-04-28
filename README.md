# SmartEdge Backend — Angel One SmartAPI

## What this does
This is a Python FastAPI server that:
- Connects to Angel One SmartAPI
- Fetches live NSE prices, historical candles
- Calculates EMA20, EMA50, RSI, Volume Ratio
- Computes Smart Money Score (0-15)
- Serves data to your SmartEdge iPhone app

---

## Step 1 — Get Angel One SmartAPI credentials

1. Log in to your Angel One account
2. Go to **smartapi.angelbroking.com**
3. Click **"Sign In"** with your Angel One credentials
4. Click **"Create App"**
5. Fill in App Name: `SmartEdge`
6. You get your **API Key**

You also need:
- **Client ID** — your Angel One login ID
- **MPIN** — your 4-digit Angel One PIN
- **TOTP Secret** — from Angel One app:
  - Open Angel One mobile app
  - Go to Profile → Security → Enable TOTP
  - You'll see a QR code AND a text secret key
  - Copy the **text secret key** (looks like: JBSWY3DPEHPK3PXP)

---

## Step 2 — Deploy to Render.com (FREE)

1. Push this backend folder to a **GitHub repo**
   ```
   git init
   git add .
   git commit -m "SmartEdge backend"
   git remote add origin https://github.com/YOURUSERNAME/smartedge-backend.git
   git push -u origin main
   ```

2. Go to **render.com** → Sign up free

3. Click **"New +"** → **"Web Service"**

4. Connect your GitHub repo

5. Settings:
   - Name: `smartedge-api`
   - Environment: `Python 3`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - Plan: **Free**

6. Click **"Environment"** tab → Add these variables:

   | Key | Value |
   |-----|-------|
   | ANGEL_API_KEY | your key from smartapi.angelbroking.com |
   | ANGEL_CLIENT_ID | your Angel One login ID |
   | ANGEL_MPIN | your 4-digit PIN |
   | ANGEL_TOTP_TOKEN | your TOTP secret key |
   | APP_SECRET | any random string you choose e.g. mySecret2024 |

7. Click **"Create Web Service"**

8. Wait ~2 minutes → Render gives you URL like:
   `https://smartedge-api.onrender.com`

9. Test it: open `https://smartedge-api.onrender.com` in browser
   - Should show: `{"status":"SmartEdge Pro API running","version":"1.0.0"}`

---

## Step 3 — Connect to iPhone App

1. Open SmartEdge app on iPhone
2. Tap ⚙️ Settings
3. Fill in:
   - **Backend URL**: `https://smartedge-api.onrender.com`
   - **Backend Secret**: whatever you set as `APP_SECRET`
4. Tap Save
5. App fetches live data instantly!

---

## API Endpoints

| Endpoint | What it returns |
|----------|----------------|
| GET / | Health check |
| GET /health | Server status |
| GET /api/auth/status | Angel One connection test |
| GET /api/screener | All stocks with live prices + Smart Money scores |
| GET /api/quote/RELIANCE | Single stock live quote |
| GET /api/sectors | Sector rotation data |
| GET /api/oi/NIFTY | Open Interest + PCR |
| GET /api/candles/RELIANCE | Historical OHLC candles |

All endpoints require header: `x-secret: YOUR_APP_SECRET`

---

## Free Tier Limits (Render.com)

- 750 hours/month free (enough for 24/7)
- Sleeps after 15 min inactivity (first request takes ~30 sec to wake)
- To avoid sleep: use a free uptime monitor like **uptimerobot.com**
  - Add your Render URL to UptimeRobot
  - It pings every 5 min → server stays awake

---

## Local Testing (Mac)

```bash
# Install dependencies
pip install -r requirements.txt

# Create .env file
cp .env.example .env
# Edit .env with your real credentials

# Run locally
uvicorn main:app --reload --port 8000

# Test
open http://localhost:8000
open http://localhost:8000/api/screener
```

---

## Troubleshooting

**Login fails:**
- Check MPIN is correct (4 digits)
- TOTP secret must be the text key, not QR code
- API key from smartapi.angelbroking.com not from Angel One app

**No data returned:**
- Market must be open (9:15 AM - 3:30 PM IST)
- Check Render logs for errors

**App shows demo data:**
- Check Backend URL has no trailing slash
- Check APP_SECRET matches exactly
- Open browser console on Mac to see errors
