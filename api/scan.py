from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import urllib.request
import json

SYMBOL_MAP = {
    "BTC/USD": "BTCUSDT",
    "XAU/USD": "PAXGUSDT",
    "ETH/USD": "ETHUSDT",
}

def calc_ema(values, period):
    k = 2 / (period + 1)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1 - k)
    return ema

def calc_rsi(closes, period=14):
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calc_atr(highs, lows, closes, period=14):
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )
        trs.append(tr)
    return sum(trs[-period:]) / period

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        qs = parse_qs(urlparse(self.path).query)
        pair = qs.get("pair", ["BTC/USD"])[0]
        tf = qs.get("tf", ["5m"])[0]
        symbol = SYMBOL_MAP.get(pair, "BTCUSDT")

        url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={tf}&limit=100"
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                raw = json.loads(resp.read().decode("utf-8"))

            highs = [float(c[2]) for c in raw]
            lows = [float(c[3]) for c in raw]
            closes = [float(c[4]) for c in raw]
            volumes = [float(c[5]) for c in raw]

            price = closes[-1]
            ema20 = calc_ema(closes[-50:], 20)
            ema50 = calc_ema(closes[-80:], 50)
            rsi14 = calc_rsi(closes, 14)
            atr14 = calc_atr(highs, lows, closes, 14)
            swing_high = max(highs[-20:-1])
            swing_low = min(lows[-20:-1])
            vol_avg = sum(volumes[-20:-1]) / 19

            score = 50
            reasons = []
            if ema20 > ema50:
                score += 15
                reasons.append("EMA 20 di atas EMA 50 (bullish)")
            else:
                score -= 15
                reasons.append("EMA 20 di bawah EMA 50 (bearish)")

            if rsi14 < 35:
                score += 15
                reasons.append(f"RSI 14 oversold ({rsi14:.1f})")
            elif rsi14 > 65:
                score -= 15
                reasons.append(f"RSI 14 overbought ({rsi14:.1f})")

            if price > swing_high:
                score += 15
                reasons.append(f"BOS naik di atas {swing_high:.2f}")
            elif price < swing_low:
                score -= 15
                reasons.append(f"BOS turun di bawah {swing_low:.2f}")

            if volumes[-1] > vol_avg * 1.3:
                reasons.append("Volume tinggi > 1.3x rata-rata")

            if score >= 65:
                signal = "BUY"
                sl = round(price - 1.5 * atr14, 2)
                tp1 = round(price + 2.0 * atr14, 2)
                tp2 = round(price + 3.5 * atr14, 2)
            elif score <= 35:
                signal = "SELL"
                sl = round(price + 1.5 * atr14, 2)
                tp1 = round(price - 2.0 * atr14, 2)
                tp2 = round(price - 3.5 * atr14, 2)
            else:
                signal = "WAIT"
                sl = tp1 = tp2 = None

            data = {
                "pair": pair,
                "source_symbol": symbol,
                "timeframe": tf,
                "price": round(price, 2),
                "signal": signal,
                "confidence": max(0, min(100, abs(score - 50) * 2)),
                "entry": round(price, 2),
                "sl": sl,
                "tp1": tp1,
                "tp2": tp2,
                "ema20": round(ema20, 2),
                "ema50": round(ema50, 2),
                "rsi14": round(rsi14, 1),
                "atr14": round(atr14, 2),
                "reasons": reasons
            }
            self.send_response(200)
        except Exception as e:
            data = {"error": str(e)}
            self.send_response(500)

        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode("utf-8"))
