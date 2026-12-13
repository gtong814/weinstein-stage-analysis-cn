import csv
import io
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
import pandas as pd
import requests
import yfinance as yf

# =============================================================================
# 掃描參數設定
# =============================================================================
BENCHMARK = "^HSI"
OUTPUT_PATH = "data/hk_weekly.json"
MA_TYPE = "EMA"       # "SMA" 或 "EMA"
MA_LEN = 30           # 30 週均線
BAND_PCT = 5.0        # 區間帶寬 %
RS_LEN = 52           # Mansfield RS 基準週數
BATCH_SIZE = 60       # yfinance 每次批次下載數量
MAX_OUTPUT = 600      # 解除 60 隻限制，容納全部 500+ 隻港股通

HKEX_PAGE_URL = "https://www.hkex.com.hk/Mutual-Market/Stock-Connect/Eligible-Stocks/View-All-Eligible-Securities?sc_lang=zh-hk"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

def get_hkex_southbound_tickers():
    """直接從港交所官網抓取滬港通 + 深港通（南向港股通）全部 500+ 隻合資格證券名單"""
    print("正在從港交所 (HKEX) 官網抓取港股通合資格證券名單...")
    resp = requests.get(HKEX_PAGE_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()

    # 找出頁面上所有南向港股通 (SEHK) 的 CSV 檔案連結
    csv_links = re.findall(r'href=["\']([^"\']+\.csv)["\']', resp.text, flags=re.IGNORECASE)
    southbound_links = []
    for link in csv_links:
        if "SEHK" in link.upper() or "SOUTHBOUND" in link.upper():
            full_url = link if link.startswith("http") else "https://www.hkex.com.hk" + link
            if full_url not in southbound_links:
                southbound_links.append(full_url)

    print(f"找到 {len(southbound_links)} 個港股通 CSV 檔案連結")
    tickers = {}

    for url in southbound_links:
        try:
            r = requests.get(url, headers=HEADERS, timeout=20)
            r.raise_for_status()
            # 港交所 CSV 常見編碼為 utf-16 或 utf-8-sig
            try:
                text = r.content.decode("utf-16")
            except UnicodeDecodeError:
                text = r.content.decode("utf-8-sig", errors="ignore")

            delimiter = "\t" if "\t" in text[:500] else ","
            reader = csv.reader(io.StringIO(text), delimiter=delimiter)
            for row in reader:
                if len(row) < 3:
                    continue
                # 尋找 1~5 位數字的港股代碼（通常在第 1 或第 2 欄）
                code_str = ""
                name_str = ""
                for idx_col, cell in enumerate(row[:3]):
                    c = cell.strip().replace('"', '')
                    if c.isdigit() and 1 <= int(c) <= 99999:
                        code_str = f"{int(c):04d}.HK"
                        # 名稱通常緊接在代碼後一欄
                        if idx_col + 1 < len(row):
                            name_str = row[idx_col + 1].strip().replace('"', '')
                        break
                if code_str and code_str not in tickers:
                    tickers[code_str] = name_str or code_str
        except Exception as e:
            print(f"  -> 解析 {url} 失敗: {e}")

    print(f"成功從港交所取得 {len(tickers)} 隻港股通標的")
    return tickers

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
    """將 DataFrame 轉為 index.html 專用的 K 線陣列格式"""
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
            "volume": int(row["Volume"]) if pd.notna(row["Volume"]) and row["Volume"] > 0 else 0
        })
    return bars

def main():
    hkt = timezone(timedelta(hours=8))
    ggt_map = get_hkex_southbound_tickers()
    if not ggt_map:
        raise RuntimeError("無法從港交所取得港股通名單，請檢查網路或頁面結構。")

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
                    tag = f"港股通"

                all_valid.append({
                    "code": code,
                    "name": ggt_map[code],
                    "tag": tag,
                    "rs": float(cur_rs),
                    "bars": df_to_bars(sub_df)
                })
            except Exception:
                continue

        time.sleep(0.5)

    # 按最新 RS 強弱由高至低排序，輸出全部有效港股通標的
    all_valid.sort(key=lambda x: x["rs"], reverse=True)
    output_list = all_valid[:MAX_OUTPUT]

    result = {
        "updated_at": datetime.now(hkt).strftime("%Y-%m-%d %H:%M HKT"),
        "benchmark": {
            "symbol": BENCHMARK,
            "closes": benchmark_closes
        },
        "meta": {},
        "stocks": {}
    }

    for item in output_list:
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

    print(f"掃描完成！共輸出 {len(output_list)} 隻港股通標的至 {OUTPUT_PATH}")

if __name__ == "__main__":
    main()
