import json
import os
import time
from datetime import datetime, timezone, timedelta
import akshare as ak
import pandas as pd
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
MAX_OUTPUT = 60       # 最多輸出給網頁顯示的股票數（按 RS 強弱排序）

# 當 akshare (東方財富) 被 GitHub Actions IP 限流時的自動備援港股通清單
FALLBACK_GGT = {
    # 大型科技 / 互聯網 / 半導體
    "0700.HK": "騰訊控股", "9988.HK": "阿里巴巴-W", "3690.HK": "美團-W", "1810.HK": "小米集團-W",
    "9618.HK": "京東集團-SW", "9999.HK": "網易-S", "1024.HK": "快手-W", "9888.HK": "百度集團-SW",
    "0981.HK": "中芯國際", "1347.HK": "華虹半導體", "0992.HK": "聯想集團", "2382.HK": "舜宇光學科技",
    "0285.HK": "比亞迪電子", "0268.HK": "金蝶國際", "3888.HK": "金山軟件", "0772.HK": "閱文集團",
    # 高息藍籌 / 中特估 / 能源電訊
    "0883.HK": "中國海洋石油", "0941.HK": "中國移動", "0857.HK": "中國石油股份", "0386.HK": "中國石油化工",
    "1088.HK": "中國神華", "0728.HK": "中國電信", "0762.HK": "中國聯通", "0902.HK": "華能國際電力",
    "1816.HK": "中廣核電力", "0916.HK": "龍源電力",
    # 內銀 / 內險 / 本地金融
    "0939.HK": "建設銀行", "1398.HK": "工商銀行", "3988.HK": "中國銀行", "1288.HK": "農業銀行",
    "3968.HK": "招商銀行", "2318.HK": "中國平安", "2628.HK": "中國人壽", "2601.HK": "中國太保",
    "0388.HK": "香港交易所", "1299.HK": "友邦保險", "0005.HK": "匯豐控股", "0011.HK": "恒生銀行",
    # 新能源車 / 汽車
    "1211.HK": "比亞迪股份", "2015.HK": "理想汽車-W", "9868.HK": "小鵬汽車-W", "9866.HK": "蔚來-SW",
    "0175.HK": "吉利汽車", "2333.HK": "長城汽車", "9863.HK": "零跑汽車",
    # 黃金資源 / 有色金屬
    "2899.HK": "紫金礦業", "1818.HK": "招金礦業", "1787.HK": "山東黃金", "3993.HK": "洛陽鉬業",
    "1378.HK": "中國宏橋", "2600.HK": "中國鋁業",
    # 醫藥生科
    "1177.HK": "中國生物製藥", "6160.HK": "百濟神州", "2269.HK": "藥明生物", "2359.HK": "藥明康德",
    "1093.HK": "石藥集團", "1801.HK": "信達生物", "9926.HK": "康方生物",
    # 消費 / 指數 ETF
    "9992.HK": "泡泡瑪特", "2020.HK": "安踏體育", "2331.HK": "李寧", "9633.HK": "農夫山泉",
    "2800.HK": "盈富基金", "3033.HK": "南方恒生科技"
}

def get_ggt_tickers():
    """優先嘗試 akshare 抓取全部港股通名單，若遇 IP 限流則自動切換備援清單"""
    print("正在嘗試透過 akshare 抓取最新港股通成分股名單...")
    try:
        df = ak.stock_hk_ggt_components_em()
        tickers = {}
        for _, row in df.iterrows():
            raw_code = str(row["代码"]).strip()
            name = str(row["名称"]).strip()
            if not raw_code.isdigit():
                continue
            yf_code = f"{int(raw_code):04d}.HK"
            tickers[yf_code] = name
        if len(tickers) > 50:
            print(f"成功取得 {len(tickers)} 隻港股通成分股")
            return tickers, False
    except Exception as e:
        print(f"akshare 抓取受限（{type(e).__name__}），自動切換為內建 {len(FALLBACK_GGT)} 隻核心港股通清單。")

    return FALLBACK_GGT.copy(), True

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
    ggt_map, is_fallback = get_ggt_tickers()

    print(f"正在下載基準指數 {BENCHMARK} 週線...")
    hsi_df = yf.Ticker(BENCHMARK).history(period="3y", interval="1wk", auto_adjust=True)
    hsi_df = hsi_df.dropna(subset=["Close"])
    hsi_df.index = hsi_df.index.tz_localize(None)
    hsi_series = hsi_df["Close"]
    benchmark_closes = {dt.strftime("%Y-%m-%d"): round(float(val), 2) for dt, val in hsi_series.items()}

    all_codes = list(ggt_map.keys())
    matched = []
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
                    tag = f"階段 {cur_stage}"

                item = {
                    "code": code,
                    "name": ggt_map[code],
                    "tag": tag,
                    "rs": float(cur_rs),
                    "bars": df_to_bars(sub_df)
                }
                all_valid.append(item)
                if is_new_s2 or is_rs_turn:
                    matched.append(item)
            except Exception:
                continue

        time.sleep(0.5)

    # 若使用備援清單，或全市場剛巧沒有新訊號，則輸出全部有效標的（按 RS 排序）避免網頁空白
    output_list = matched if (not is_fallback and len(matched) > 0) else all_valid
    output_list.sort(key=lambda x: x["rs"], reverse=True)
    output_list = output_list[:MAX_OUTPUT]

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
