import csv
import io
import json
import os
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
MAX_OUTPUT = 600      # 容納全部 500+ 隻港股通

# 港交所官方南向港股通（滬港通 + 深港通）固定 CSV 直連網址
HKEX_CSV_URLS = [
    "https://www.hkex.com.hk/-/media/HKEX-Market/Mutual-Market/Stock-Connect/Eligible-Stocks/View-All-Eligible-Securities_Files/SEHK_Securities.csv",
    "https://www.hkex.com.hk/-/media/HKEX-Market/Mutual-Market/Stock-Connect/Eligible-Stocks/View-All-Eligible-Securities_Files/SEHK_SZSE_Securities.csv",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

# 萬一官方網址變動時的保底清單，確保 Actions 不會報錯中斷
FALLBACK_GGT = {
    "0700.HK": "騰訊控股", "9988.HK": "阿里巴巴-W", "3690.HK": "美團-W", "1810.HK": "小米集團-W",
    "9618.HK": "京東集團-SW", "9999.HK": "網易-S", "1024.HK": "快手-W", "9888.HK": "百度集團-SW",
    "0981.HK": "中芯國際", "1347.HK": "華虹半導體", "0992.HK": "聯想集團", "2382.HK": "舜宇光學科技",
    "0883.HK": "中國海洋石油", "0941.HK": "中國移動", "0857.HK": "中國石油股份", "1088.HK": "中國神華",
    "0939.HK": "建設銀行", "1398.HK": "工商銀行", "3988.HK": "中國銀行", "3968.HK": "招商銀行",
    "2318.HK": "中國平安", "0388.HK": "香港交易所", "1299.HK": "友邦保險", "0005.HK": "匯豐控股",
    "1211.HK": "比亞迪股份", "2015.HK": "理想汽車-W", "9868.HK": "小鵬汽車-W", "0175.HK": "吉利汽車",
    "2899.HK": "紫金礦業", "1818.HK": "招金礦業", "1177.HK": "中國生物製藥", "6160.HK": "百濟神州",
    "2269.HK": "藥明生物", "2359.HK": "藥明康德", "9992.HK": "泡泡瑪特", "2800.HK": "盈富基金",
    "3033.HK": "南方恒生科技"
}

def get_hkex_southbound_tickers():
    """直接下載港交所官方滬/深港股通 CSV 檔案取得 500+ 隻名單"""
    print("正在直接下載港交所 (HKEX) 官方港股通 CSV 名單...")
    tickers = {}

    for url in HKEX_CSV_URLS:
        try:
            r = requests.get(url, headers=HEADERS, timeout=25)
            r.raise_for_status()
            # 港交所 CSV 通常為 UTF-16LE (Tab 分隔) 或 UTF-8
            try:
                text = r.content.decode("utf-16")
            except UnicodeDecodeError:
                text = r.content.decode("utf-8-sig", errors="ignore")

            delimiter = "\t" if "\t" in text[:1000] else ","
            reader = csv.reader(io.StringIO(text), delimiter=delimiter)
            for row in reader:
                if len(row) < 3:
                    continue
                code_str = ""
                name_str = ""
                for idx_col, cell in enumerate(row[:3]):
                    c = cell.strip().replace('"', '').lstrip("0")
                    if c.isdigit() and 1 <= int(c) <= 99999:
                        code_str = f"{int(c):04d}.HK"
                        if idx_col + 1 < len(row):
                            name_str = row[idx_col + 1].strip().replace('"', '')
                        break
                if code_str and code_str not in tickers:
                    tickers[code_str] = name_str or code_str
        except Exception as e:
            print(f"  -> 下載 {url} 失敗: {e}")

    if len(tickers) > 50:
        print(f"成功從港交所取得 {len(tickers)} 隻港股通標的！")
        return tickers

    print("港交所直連未取得名單，自動切換至內建核心港股通清單。")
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

        time.sleep(0.5)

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
