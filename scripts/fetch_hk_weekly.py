import json
import os
from datetime import datetime, timezone, timedelta
import yfinance as yf

# 與 index.html 對應的港股通標的清單（可自行擴充）
TICKERS = [
    "0883.HK", "0941.HK", "2800.HK",
    "0700.HK", "3690.HK", "9988.HK",
    "1810.HK", "2899.HK"
]

OUTPUT_PATH = "data/hk_weekly.json"

def fetch_weekly_data():
    hkt = timezone(timedelta(hours=8))
    result = {
        "updated_at": datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT"),
        "stocks": {}
    }

    for symbol in TICKERS:
        print(f"正在抓取 {symbol} 週線數據...")
        try:
            ticker = yf.Ticker(symbol)
            df = ticker.history(period="3y", interval="1wk", auto_adjust=True)
            df = df.dropna(subset=["Open", "High", "Low", "Close"])

            bars = []
            for idx, (dt, row) in enumerate(df.iterrows()):
                bars.append({
                    "idx": idx,
                    "date": dt.strftime("%Y-%m-%d"),
                    "ts": int(dt.timestamp() * 1000),
                    "open": round(float(row["Open"]), 3),
                    "high": round(float(row["High"]), 3),
                    "low": round(float(row["Low"]), 3),
                    "close": round(float(row["Close"]), 3),
                    "volume": int(row["Volume"]) if row["Volume"] > 0 else 0
                })

            result["stocks"][symbol] = bars
            print(f"  -> 成功取得 {len(bars)} 根週線")
        except Exception as e:
            print(f"  -> 抓取 {symbol} 失敗: {e}")

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    print(f"數據已寫入 {OUTPUT_PATH}")

if __name__ == "__main__":
    fetch_weekly_data()
