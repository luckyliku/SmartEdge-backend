"""
SmartEdge Pro — Angel One SmartAPI Backend
Deploy free on Render.com or Railway.app
"""

from fastapi import FastAPI, HTTPException, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, List
import httpx
import hashlib
import json
import os
import time
from datetime import datetime, timedelta
import pyotp

app = FastAPI(title="SmartEdge Pro API", version="1.0.0")

# ── CORS — allow your Netlify domain ─────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # Change to your Netlify URL in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── CONFIG from environment variables ────────────────
ANGEL_API_KEY    = os.getenv("ANGEL_API_KEY", "")
ANGEL_CLIENT_ID  = os.getenv("ANGEL_CLIENT_ID", "")
ANGEL_MPIN       = os.getenv("ANGEL_MPIN", "")
ANGEL_TOTP_TOKEN = os.getenv("ANGEL_TOTP_TOKEN", "")  # TOTP secret from Angel One
APP_SECRET       = os.getenv("APP_SECRET", "smartedge2024")  # your own secret to protect API

ANGEL_BASE_URL = "https://apiconnect.angelbroking.com"

# ── TOKEN CACHE ───────────────────────────────────────
_token_cache = {"jwt": None, "refresh": None, "expires": 0}

# ── NSE SYMBOLS WE TRACK ─────────────────────────────
WATCHLIST = [
    {"symbol": "RELIANCE",   "token": "2885",  "exchange": "NSE"},
    {"symbol": "TATASTEEL",  "token": "3499",  "exchange": "NSE"},
    {"symbol": "HDFCBANK",   "token": "1333",  "exchange": "NSE"},
    {"symbol": "MARUTI",     "token": "10999", "exchange": "NSE"},
    {"symbol": "AXISBANK",   "token": "5900",  "exchange": "NSE"},
    {"symbol": "INFY",       "token": "1594",  "exchange": "NSE"},
    {"symbol": "TCS",        "token": "11536", "exchange": "NSE"},
    {"symbol": "BAJFINANCE", "token": "317",   "exchange": "NSE"},
    {"symbol": "NIFTY 50",   "token": "99926000", "exchange": "NSE"},
    {"symbol": "BANKNIFTY",  "token": "99926009", "exchange": "NSE"},
]

# F&O symbols for OI
FNO_SYMBOLS = [
    {"symbol": "NIFTY",      "token": "99926000", "exchange": "NFO"},
    {"symbol": "BANKNIFTY",  "token": "99926009", "exchange": "NFO"},
    {"symbol": "RELIANCE",   "token": "2885",  "exchange": "NFO"},
    {"symbol": "TATASTEEL",  "token": "3499",  "exchange": "NFO"},
]


# ════════════════════════════════════════════════════
# AUTH — Angel One Login
# ════════════════════════════════════════════════════

async def get_angel_token() -> str:
    """Login to Angel One and get JWT token. Caches for 8 hours."""
    global _token_cache

    now = time.time()
    if _token_cache["jwt"] and now < _token_cache["expires"]:
        return _token_cache["jwt"]

    # Generate TOTP
    totp = pyotp.TOTP(ANGEL_TOTP_TOKEN).now()

    payload = {
        "clientcode": ANGEL_CLIENT_ID,
        "password":   ANGEL_MPIN,
        "totp":       totp
    }
    headers = {
        "Content-Type":  "application/json",
        "Accept":        "application/json",
        "X-UserType":    "USER",
        "X-SourceID":    "WEB",
        "X-ClientLocalIP": "192.168.1.1",
        "X-ClientPublicIP": "106.193.147.98",
        "X-MACAddress":  "fe80::216e:6507:4b90:3719",
        "X-PrivateKey":  ANGEL_API_KEY,
    }

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            f"{ANGEL_BASE_URL}/rest/auth/angelbroking/user/v1/loginByPassword",
            json=payload,
            headers=headers
        )
        data = resp.json()

    if data.get("status") is False:
        raise HTTPException(status_code=401, detail="Angel One login failed: " + data.get("message", "Unknown"))

    jwt = data["data"]["jwtToken"]
    _token_cache = {
        "jwt":     jwt,
        "refresh": data["data"]["refreshToken"],
        "expires": now + (8 * 3600)  # 8 hours
    }
    return jwt


def angel_headers(jwt: str) -> dict:
    return {
        "Authorization":  f"Bearer {jwt}",
        "Content-Type":   "application/json",
        "Accept":         "application/json",
        "X-UserType":     "USER",
        "X-SourceID":     "WEB",
        "X-ClientLocalIP":"192.168.1.1",
        "X-ClientPublicIP":"106.193.147.98",
        "X-MACAddress":   "fe80::216e:6507:4b90:3719",
        "X-PrivateKey":   ANGEL_API_KEY,
    }


# ════════════════════════════════════════════════════
# SECURITY — simple secret check
# ════════════════════════════════════════════════════

def verify_secret(x_secret: str = Header(default="")):
    if x_secret != APP_SECRET:
        raise HTTPException(status_code=403, detail="Invalid secret")
    return x_secret


# ════════════════════════════════════════════════════
# CALCULATIONS
# ════════════════════════════════════════════════════

def calc_ema(prices: list, period: int) -> float:
    if len(prices) < period:
        return prices[-1] if prices else 0
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for price in prices[period:]:
        ema = price * k + ema * (1 - k)
    return round(ema, 2)


def calc_rsi(closes: list, period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i-1]
        gains.append(max(diff, 0))
        losses.append(max(-diff, 0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def calc_volume_ratio(volumes: list, period: int = 10) -> float:
    if len(volumes) < 2:
        return 1.0
    avg = sum(volumes[-period-1:-1]) / min(period, len(volumes)-1)
    if avg == 0:
        return 1.0
    return round(volumes[-1] / avg, 2)


def smart_money_score(data: dict) -> dict:
    """Calculate the 15-point Smart Money Score."""
    score = 0
    factors = {}

    # Trend: Price > EMA20 > EMA50
    ltp   = data.get("ltp", 0)
    ema20 = data.get("ema20", 0)
    ema50 = data.get("ema50", 0)
    trend_bull = ltp > ema20 > ema50
    trend_bear = ltp < ema20 < ema50

    # Liquidity Absorption: volume spike + small candle range
    vr        = data.get("vol_ratio", 1)
    candle_rng = data.get("candle_range_pct", 1)
    la = 0
    if vr >= 2.0 and candle_rng < 0.5: la = 3
    elif vr >= 1.5 and candle_rng < 0.8: la = 2
    elif vr >= 1.3: la = 1
    factors["liq_absorb"] = la
    score += la

    # Failed Breakdown Trap
    ft = 1 if data.get("failed_breakdown", False) else 0
    factors["failed_trap"] = ft * 3
    score += ft * 3

    # Time Accumulation: low ATR
    atr_pct = data.get("atr_pct", 2)
    ta = 2 if atr_pct < 0.8 else (1 if atr_pct < 1.2 else 0)
    factors["time_accum"] = ta
    score += ta

    # Volume Intent: close near high
    close_pos = data.get("close_position", 0.5)
    vi = 2 if close_pos > 0.75 else (1 if close_pos > 0.5 else 0)
    factors["vol_intent"] = vi
    score += vi

    # Volatility Compression
    vc = 2 if atr_pct < 0.6 else (1 if atr_pct < 1.0 else 0)
    factors["vol_compress"] = vc
    score += vc

    # OI Confirmation
    oi_score = 2 if data.get("long_buildup", False) else (1 if data.get("oi_up", False) else 0)
    factors["oi_confirm"] = oi_score
    score += oi_score

    # Relative Strength
    rs = 1 if data.get("rs_positive", False) else 0
    factors["rel_strength"] = rs
    score += rs

    signal = "bull" if trend_bull else ("bear" if trend_bear else "neutral")

    return {
        "score":   score,
        "factors": factors,
        "signal":  signal,
        "trend_bull": trend_bull,
        "trend_bear": trend_bear,
    }


# ════════════════════════════════════════════════════
# ROUTES
# ════════════════════════════════════════════════════

@app.get("/")
async def root():
    return {"status": "SmartEdge Pro API running", "version": "1.0.0"}


@app.get("/health")
async def health():
    return {"status": "ok", "time": datetime.now().isoformat()}


@app.get("/api/auth/status")
async def auth_status(_: str = Depends(verify_secret)):
    """Check if Angel One login works."""
    try:
        token = await get_angel_token()
        return {"status": "connected", "message": "Angel One login successful"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/quote/{symbol}")
async def get_quote(symbol: str, _: str = Depends(verify_secret)):
    """Get live quote for a single symbol."""
    jwt = await get_angel_token()

    # Find token for symbol
    stock = next((s for s in WATCHLIST if s["symbol"] == symbol.upper()), None)
    if not stock:
        raise HTTPException(status_code=404, detail=f"Symbol {symbol} not in watchlist")

    payload = {
        "mode": "FULL",
        "exchangeTokens": {
            stock["exchange"]: [stock["token"]]
        }
    }

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            f"{ANGEL_BASE_URL}/rest/secure/angelbroking/market/v1/quote/",
            json=payload,
            headers=angel_headers(jwt)
        )
        data = resp.json()

    if not data.get("status"):
        raise HTTPException(status_code=500, detail="Quote fetch failed")

    fetched = data["data"]["fetched"][0]
    return {
        "symbol":   symbol.upper(),
        "ltp":      fetched.get("ltp", 0),
        "open":     fetched.get("open", 0),
        "high":     fetched.get("high", 0),
        "low":      fetched.get("low", 0),
        "close":    fetched.get("close", 0),
        "volume":   fetched.get("tradeVolume", 0),
        "chg":      round(((fetched.get("ltp",0) - fetched.get("close",0)) / max(fetched.get("close",1))) * 100, 2),
        "exchange": stock["exchange"]
    }


@app.get("/api/screener")
async def get_screener(_: str = Depends(verify_secret)):
    """
    Full screener — fetches live quotes + historical data for all watchlist stocks,
    calculates EMA20, EMA50, RSI, Volume Ratio, Smart Money Score.
    """
    jwt = await get_angel_token()

    # Batch quote fetch
    exchange_tokens = {}
    for s in WATCHLIST:
        ex = s["exchange"]
        if ex not in exchange_tokens:
            exchange_tokens[ex] = []
        exchange_tokens[ex].append(s["token"])

    payload = {"mode": "FULL", "exchangeTokens": exchange_tokens}

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(
            f"{ANGEL_BASE_URL}/rest/secure/angelbroking/market/v1/quote/",
            json=payload,
            headers=angel_headers(jwt)
        )
        quote_data = resp.json()

    if not quote_data.get("status"):
        raise HTTPException(status_code=500, detail="Screener quote fetch failed")

    fetched_quotes = {q["symbolToken"]: q for q in quote_data["data"]["fetched"]}

    results = []

    for stock in WATCHLIST:
        if stock["symbol"] in ["NIFTY 50", "BANKNIFTY"]:
            continue  # index, skip from stock screener

        q = fetched_quotes.get(stock["token"], {})
        if not q:
            continue

        ltp   = q.get("ltp", 0)
        high  = q.get("high", 0)
        low   = q.get("low", 0)
        close = q.get("close", 0)
        vol   = q.get("tradeVolume", 0)

        # Fetch historical candles for indicators
        hist_payload = {
            "exchange":    "NSE",
            "symboltoken": stock["token"],
            "interval":    "ONE_DAY",
            "fromdate":    (datetime.now() - timedelta(days=80)).strftime("%Y-%m-%d 09:00"),
            "todate":      datetime.now().strftime("%Y-%m-%d 15:30"),
        }

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                hist_resp = await client.post(
                    f"{ANGEL_BASE_URL}/rest/secure/angelbroking/historical/v1/getCandleData",
                    json=hist_payload,
                    headers=angel_headers(jwt)
                )
                hist_data = hist_resp.json()

            candles = hist_data.get("data", [])
            closes  = [c[4] for c in candles]   # index 4 = close
            highs   = [c[2] for c in candles]   # index 2 = high
            lows    = [c[3] for c in candles]    # index 3 = low
            vols    = [c[5] for c in candles]    # index 5 = volume

            ema20     = calc_ema(closes, 20)
            ema50     = calc_ema(closes, 50)
            rsi       = calc_rsi(closes, 14)
            vol_ratio = calc_volume_ratio(vols, 10)

            # ATR %
            atr_vals = [highs[i] - lows[i] for i in range(len(highs))]
            atr      = sum(atr_vals[-14:]) / 14 if len(atr_vals) >= 14 else (high - low)
            atr_pct  = round((atr / ltp) * 100, 2) if ltp else 2

            # Close position in today's range
            rng = high - low
            close_pos = ((ltp - low) / rng) if rng > 0 else 0.5

            # Candle range %
            candle_rng_pct = round((rng / ltp) * 100, 2) if ltp else 1

            # Failed breakdown: low < yesterday's low but closed above
            failed_breakdown = False
            if len(candles) >= 2:
                prev_low = candles[-2][3]
                failed_breakdown = (low < prev_low) and (ltp > prev_low)

        except Exception:
            # Fallback if historical fails
            ema20 = ltp * 0.98
            ema50 = ltp * 0.95
            rsi = 50
            vol_ratio = 1.0
            atr_pct = 1.5
            close_pos = 0.5
            candle_rng_pct = 1.0
            failed_breakdown = False

        chg_pct = round(((ltp - close) / close) * 100, 2) if close else 0

        sm_data = {
            "ltp": ltp, "ema20": ema20, "ema50": ema50,
            "vol_ratio": vol_ratio, "atr_pct": atr_pct,
            "close_position": close_pos, "candle_range_pct": candle_rng_pct,
            "failed_breakdown": failed_breakdown,
            "long_buildup": False, "oi_up": False, "rs_positive": chg_pct > 0
        }
        scored = smart_money_score(sm_data)

        results.append({
            "symbol":    stock["symbol"],
            "ltp":       round(ltp, 2),
            "open":      round(q.get("open", 0), 2),
            "high":      round(high, 2),
            "low":       round(low, 2),
            "chg":       chg_pct,
            "volume":    vol,
            "vol_ratio": vol_ratio,
            "ema20":     ema20,
            "ema50":     ema50,
            "rsi":       rsi,
            "atr_pct":   atr_pct,
            "signal":    scored["signal"],
            "score":     scored["score"],
            "factors":   scored["factors"],
            "live":      True,
            "timestamp": datetime.now().isoformat(),
        })

    return {"status": "ok", "count": len(results), "data": results, "timestamp": datetime.now().isoformat()}


@app.get("/api/sectors")
async def get_sectors(_: str = Depends(verify_secret)):
    """Sector performance — uses index tokens."""
    jwt = await get_angel_token()

    sector_indices = [
        {"name": "Banking & Finance", "token": "99926049", "sig": "strong"},
        {"name": "IT / Technology",   "token": "99926037", "sig": "weak"},
        {"name": "Auto & EV",         "token": "99926009", "sig": "neutral"},
        {"name": "Metals & Mining",   "token": "99926053", "sig": "strong"},
        {"name": "Pharma & Health",   "token": "99926054", "sig": "neutral"},
        {"name": "FMCG",              "token": "99926055", "sig": "neutral"},
    ]

    results = []
    for sec in sector_indices:
        try:
            payload = {"mode": "LTP", "exchangeTokens": {"NSE": [sec["token"]]}}
            async with httpx.AsyncClient(timeout=8) as client:
                resp = await client.post(
                    f"{ANGEL_BASE_URL}/rest/secure/angelbroking/market/v1/quote/",
                    json=payload,
                    headers=angel_headers(jwt)
                )
                d = resp.json()
            q = d["data"]["fetched"][0]
            chg = round(((q["ltp"] - q["close"]) / q["close"]) * 100, 2)
            sig = "strong" if chg > 0.5 else ("weak" if chg < -0.5 else "neutral")
            results.append({"name": sec["name"], "chg": chg, "sig": sig, "str": min(100, max(0, int(50 + chg * 10)))})
        except Exception:
            results.append({"name": sec["name"], "chg": 0, "sig": "neutral", "str": 50})

    return {"status": "ok", "data": results}


@app.get("/api/oi/{symbol}")
async def get_oi(symbol: str, _: str = Depends(verify_secret)):
    """Open Interest data for F&O symbol."""
    jwt = await get_angel_token()

    try:
        payload = {
            "name":      symbol.upper(),
            "expirydate": ""  # latest expiry
        }
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{ANGEL_BASE_URL}/rest/secure/angelbroking/marketData/v1/putCallRatio",
                json=payload,
                headers=angel_headers(jwt)
            )
            data = resp.json()

        if data.get("status"):
            d = data["data"]
            ce_oi = d.get("totalCallOI", 0)
            pe_oi = d.get("totalPutOI", 0)
            pcr   = round(pe_oi / ce_oi, 2) if ce_oi > 0 else 1.0
            oi_type = "lb" if pcr < 0.8 else ("sb" if pcr > 1.2 else "sc")
            return {
                "symbol": symbol.upper(),
                "ce_oi":  ce_oi,
                "pe_oi":  pe_oi,
                "pcr":    pcr,
                "type":   oi_type,
                "live":   True
            }
    except Exception as e:
        pass

    return {"symbol": symbol.upper(), "ce_oi": 0, "pe_oi": 0, "pcr": 1.0, "type": "sc", "live": False}


@app.get("/api/candles/{symbol}")
async def get_candles(symbol: str, interval: str = "ONE_DAY", days: int = 30, _: str = Depends(verify_secret)):
    """Historical candle data for charting."""
    jwt = await get_angel_token()

    stock = next((s for s in WATCHLIST if s["symbol"] == symbol.upper()), None)
    if not stock:
        raise HTTPException(status_code=404, detail="Symbol not found")

    payload = {
        "exchange":    "NSE",
        "symboltoken": stock["token"],
        "interval":    interval,
        "fromdate":    (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d 09:00"),
        "todate":      datetime.now().strftime("%Y-%m-%d 15:30"),
    }

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            f"{ANGEL_BASE_URL}/rest/secure/angelbroking/historical/v1/getCandleData",
            json=payload,
            headers=angel_headers(jwt)
        )
        data = resp.json()

    if not data.get("status"):
        raise HTTPException(status_code=500, detail="Candle fetch failed")

    candles = data.get("data", [])
    return {
        "symbol":  symbol.upper(),
        "interval": interval,
        "candles": [
            {"time": c[0], "open": c[1], "high": c[2], "low": c[3], "close": c[4], "volume": c[5]}
            for c in candles
        ]
    }
