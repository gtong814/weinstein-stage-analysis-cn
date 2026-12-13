import json
import os
import time
from datetime import datetime, timezone, timedelta
import pandas as pd
import yfinance as yf

# =============================================================================
# 掃描參數設定
# =============================================================================
BENCHMARK = "^HSI"
TICKERS_PATH = "data/tickers.json"
OUTPUT_PATH = "data/hk_weekly.json"
MA_TYPE = "EMA"       # "SMA" 或 "EMA"
MA_LEN = 30           # 30 週均線
BAND_PCT = 5.0        # 區間帶寬 %
RS_LEN = 52           # Mansfield RS 基準週數
BATCH_SIZE = 60       # yfinance 每次批次下載數量

FALLBACK_GGT = {
    "0700.HK": "騰訊控股", "9988.HK": "阿里巴巴-W", "3690.HK": "美團-W", "1810.HK": "小米集團-W",
    "0883.HK": "中國海洋石油", "0941.HK": "中國移動", "0939.HK": "建設銀行", "1211.HK": "比亞迪股份",
    "2899.HK": "紫金礦業", "2800.HK": "盈富基金", "3033.HK": "南方恒生科技"
}

def load_ggt_tickers():
    """優先從倉庫內的 data/tickers.json 讀取完整港股通清單"""
    if os.path.exists(TICKERS_PATH):
        with open(TICKERS_PATH, "r", encoding="utf-8") as f:
            tickers = json.load(f)
        if len(tickers) > 0:
            print(f"成功從 {TICKERS_PATH} 載入 {len(tickers)} 隻港股通標的！")
            return tickers

    print(f"找不到 {TICKERS_PATH}，暫用內建 {len(FALLBACK_GGT)} 隻核心清單。")
    return FALLBACK_GGT.copy()

def calc_weinstein_and_rs(df, hsi_series):
    """同步計算溫斯坦四階段狀態機與 Mansfield RS"""
    close = df["Close"]
    open_p = df["Open"]

    if MA_TYPE == "EMA":
        ma = close.ewm(span=MA_LEN, adjust=False).mean()
    else:
        ma = close.rolling(window=MA_LEN).mean()

    aligned_hsi = hsi_series.reindex(df.index, method="ffill")
    raw_rs = close / aligned_hsi
    rs_sma = raw_rs.rolling(window=RS_LEN).mean()
    mrs = (raw_rs / rs_sma - 1.0) * 100.0

    stages = []
    trend = ""
    prev_stage = 0

    for i in range(len(df)):
        cur_ma = ma.iloc[i]
        prev_ma = ma.iloc[i - 1] if i > 0 else float("nan")
        if pd.isna(cur_ma) or pd.isna(prev_ma):
            stages.append(0)
            continue

        band = cur_ma * (BAND_PCT / 100.0)
        body_low = min(float(open_p.iloc[i]), float(close.iloc[i]))
        body_high = max(float(open_p.iloc[i]), float(close.iloc[i]))

        if body_low > cur_ma + band and prev_ma < cur_ma:
            trend = "upward"
            stage = 2
        elif body_high < cur_ma - band and prev_ma > cur_ma:
            trend = "downward"
            stage = 4
        elif trend == "upward":
            stage = 3
        elif trend == "downward":
            stage = 1
        else:
            stage = prev_stage

        stages.append(stage)
        prev_stage = stage

    return stages, mrs

def df_to_bars(df):
    """將 DataFrame 轉為 index.html 專用的精簡 K 線陣列格式"""
    bars = []
    for dt, row in df.iterrows():
        bars.append({
            "date": dt.strftime("%Y-%m-%d"),
            "open": round(float(row["Open"]), 3),
            "high": round(float(row["High"]), 3),
            "low": round(float(row["Low"]), 3),
            "close": round(float(row["Close"]), 3),
            "volume": int(row["Volume"]) if pd.notna(row["Volume"]) and row["Volume"] > 0 else 0
        })
    return bars

def main():
    hkt = timezone(timedelta(hours=8))
    ggt_map = load_ggt_tickers()

    print(f"正在下載基準指數 {BENCHMARK} 週線...")
    hsi_df = yf.Ticker(BENCHMARK).history(period="3y", interval="1wk", auto_adjust=True)
    hsi_df = hsi_df.dropna(subset=["Close"])
    hsi_df.index = hsi_df.index.tz_localize(None)
    hsi_series = hsi_df["Close"]
    benchmark_closes = {dt.strftime("%Y-%m-%d"): round(float(val), 2) for dt, val in hsi_series.items()}

    all_codes = list(ggt_map.keys())
    all_valid = []

    for start in range(0, len(all_codes), BATCH_SIZE):
        batch = all_codes[start:start + BATCH_SIZE]
        print(f"批次下載中 [{start + 1} ~ {min(start + BATCH_SIZE, len(all_codes))} / {len(all_codes)}]...")
        try:
            data = yf.download(
                batch,
                period="3y",
                interval="1wk",
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False
            )
        except Exception as e:
            print(f"  -> 批次下載失敗，跳過: {e}")
            continue

        for code in batch:
            try:
                sub_df = data[code] if len(batch) > 1 else data
                sub_df = sub_df.dropna(subset=["Open", "High", "Low", "Close"])
                if len(sub_df) < RS_LEN + 5:
                    continue

                sub_df.index = sub_df.index.tz_localize(None)
                stages, mrs = calc_weinstein_and_rs(sub_df, hsi_series)

                cur_stage, prev_stage = stages[-1], stages[-2]
                cur_rs, prev_rs = mrs.iloc[-1], mrs.iloc[-2]
                if pd.isna(cur_rs) or pd.isna(prev_rs):
                    continue

                is_new_s2 = (cur_stage == 2 and prev_stage != 2)
                is_rs_turn = (cur_stage in (1, 2) and cur_rs > 0 and prev_rs <= 0)

                if is_new_s2 and is_rs_turn:
                    tag = "🚀 剛進S2+RS翻正"
                elif is_new_s2:
                    tag = "🔥 剛進入階段2"
                elif is_rs_turn:
                    tag = "⚡ RS翻正轉強"
                else:
                    tag = "港股通"

                all_valid.append({
                    "code": code,
                    "name": ggt_map[code],
                    "tag": tag,
                    "rs": float(cur_rs),
                    "bars": df_to_bars(sub_df)
                })
            except Exception:
                continue

        time.sleep(0.8)

    all_valid.sort(key=lambda x: x["rs"], reverse=True)

    result = {
        "updated_at": datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT"),
        "benchmark": {
            "symbol": BENCHMARK,
            "closes": benchmark_closes
        },
        "meta": {},
        "stocks": {}
    }

    for item in all_valid:
        code = item["code"]
        result["meta"][code] = {
            "name": item["name"],
            "sector": item["tag"],
            "maType": MA_TYPE,
            "maLen": MA_LEN,
            "bandPct": BAND_PCT,
            "note": f"狀態：{item['tag']}（相對恒指 RS: {item['rs']:+.2f}%）"
        }
        result["stocks"][code] = item["bars"]

    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"))

    print(f"掃描完成！共輸出 {len(all_valid)} 隻港股通標的至 {OUTPUT_PATH}")

if __name__ == "__main__":
    main()
