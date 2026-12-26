from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
import requests
import pandas as pd
import numpy as np

app = FastAPI(title="UCUP OHLCV Scalping Engine")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

SYMBOL_MAP = {
    "BTC/USD": "BTCUSDT",
    "XAU/USD": "PAXGUSDT",  # Proxy emas 24/7 di Binance (tanpa API key)
    "ETH/USD": "ETHUSDT",
}

def fetch_binance_ohlcv(symbol: str, interval: str = "5m", limit: int = 120):
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    r = requests.get(url, params=params, timeout=10)
    r.raise_for_status()
    raw = r.json()
    df = pd.DataFrame(raw, columns=[
        "time", "open", "high", "low", "close", "volume",
        "close_time", "qav", "trades", "tbbav", "tbqav", "ignore"
    ])
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df["time"] = pd.to_datetime(df["time"], unit="ms")
    return df

def calc_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))

def calc_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = pd.concat([
        df["high"] - df["low"],
        (df["high"] - df["close"].shift()).abs(),
        (df["low"] - df["close"].shift()).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1/period, adjust=False).mean()

@app.get("/scan")
def scan_market(
    pair: str = Query("BTC/USD"),
    tf: str = Query("5m")
):
    symbol = SYMBOL_MAP.get(pair, "BTCUSDT")
    df = fetch_binance_ohlcv(symbol, tf, limit=120)

    df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema50"] = df["close"].ewm(span=50, adjust=False).mean()
    df["rsi14"] = calc_rsi(df["close"], 14)
    df["atr14"] = calc_atr(df, 14)

    last = df.iloc[-1]
    prev = df.iloc[-2]
    swing_high = df["high"].iloc[-20:-1].max()
    swing_low = df["low"].iloc[-20:-1].min()
    atr = float(last["atr14"])
    price = float(last["close"])

    reasons = []
    score = 50
    bias = "WAIT"

    if last["ema20"] > last["ema50"]:
        score += 15
        reasons.append("EMA 20 di atas EMA 50 (tren bullish)")
    else:
        score -= 15
        reasons.append("EMA 20 di bawah EMA 50 (tren bearish)")

    if last["rsi14"] < 35:
        score += 15
        reasons.append(f"RSI 14 oversold ({last['rsi14']:.1f})")
    elif last["rsi14"] > 65:
        score -= 15
        reasons.append(f"RSI 14 overbought ({last['rsi14']:.1f})")

    if price > swing_high:
        score += 15
        reasons.append(f"Break of Structure (BOS) naik di atas {swing_high:.2f}")
    elif price < swing_low:
        score -= 15
        reasons.append(f"Break of Structure (BOS) turun di bawah {swing_low:.2f}")

    vol_avg = df["volume"].iloc[-20:-1].mean()
    if last["volume"] > vol_avg * 1.3:
        reasons.append("Lonjakan volume > 1.3x rata-rata")

    if score >= 65:
        bias = "BUY"
        entry = price
        sl = round(entry - 1.5 * atr, 2)
        tp1 = round(entry + 2.0 * atr, 2)
        tp2 = round(entry + 3.5 * atr, 2)
    elif score <= 35:
        bias = "SELL"
        entry = price
        sl = round(entry + 1.5 * atr, 2)
        tp1 = round(entry - 2.0 * atr, 2)
        tp2 = round(entry - 3.5 * atr, 2)
    else:
        entry = price
        sl = tp1 = tp2 = None

    return {
        "pair": pair,
        "source_symbol": symbol,
        "timeframe": tf,
        "price": round(price, 2),
        "signal": bias,
        "confidence": max(0, min(100, abs(score - 50) * 2)),
        "entry": round(entry, 2),
        "sl": sl,
        "tp1": tp1,
        "tp2": tp2,
        "indicators": {
            "ema20": round(float(last["ema20"]), 2),
            "ema50": round(float(last["ema50"]), 2),
            "rsi14": round(float(last["rsi14"]), 1),
            "atr14": round(atr, 2),
            "swing_high": round(float(swing_high), 2),
            "swing_low": round(float(swing_low), 2),
        },
        "reasons": reasons,
        "candles_preview": df[["time", "open", "high", "low", "close", "volume"]].tail(30).assign(
            time=lambda x: x["time"].astype(str)
        ).to_dict(orient="records"),
    }
