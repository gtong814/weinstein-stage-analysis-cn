import json
import os
import time
from datetime import datetime, timezone, timedelta
import yfinance as yf

BENCHMARK = "^HSI"
TICKERS_PATH = "data/tickers.json"
OUTPUT_PATH = "data/hk_weekly.json"

def fetch_bars(symbol, retries=2):
    for attempt in range(retries + 1):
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
            if bars:
                return bars
        except Exception as e:
            if attempt == retries:
                raise e
            time.sleep(1.5)
    return []

def fetch_weekly_data():
    with open(TICKERS_PATH, "r", encoding="utf-8") as f:
        tickers_meta = json.load(f)

    hkt = timezone(timedelta(hours=8))
    result = {
        "updated_at": datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT"),
        "benchmark": {
            "symbol": BENCHMARK,
            "closes": {}
        },
        "meta": tickers_meta,
        "stocks": {}
    }

    print(f"正在抓取基準指數 {BENCHMARK} 週線數據...")
    try:
        hsi_bars = fetch_bars(BENCHMARK)
        result["benchmark"]["closes"] = {b["date"]: b["close"] for b in hsi_bars}
        print(f"  -> 成功取得 {len(hsi_bars)} 根恒指週線")
    except Exception as e:
        print(f"  -> 抓取 {BENCHMARK} 失敗: {e}")

    total = len(tickers_meta)
    for idx, (symbol, info) in enumerate(tickers_meta.items(), 1):
        print(f"[{idx}/{total}] 正在抓取 {symbol} ({info.get('name', '')})...")
        try:
            bars = fetch_bars(symbol)
            if bars:
                result["stocks"][symbol] = bars
                print(f"  -> 成功取得 {len(bars)} 根週線")
            else:
                print(f"  -> 無有效數據，跳過")
        except Exception as e:
            print(f"  -> 抓取 {symbol} 失敗: {e}")
        time.sleep(0.3)  # 避免觸發 Yahoo Finance 限流

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))
    print(f"完成！共寫入 {len(result['stocks'])} 隻港股通標的至 {OUTPUT_PATH}")

if __name__ == "__main__":
    fetch_weekly_data()
