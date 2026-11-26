#!/usr/bin/env python3
"""
BTC Bear Market 13 Bottom Signals — Data Pipeline
Zero external dependencies (Python 3.9+ stdlib only).

Data sources (all free, no API key required):
1. Coin Metrics Community API v4 (T+1 daily):
   PriceUSD, CapMrktCurUSD, CapMVRVCur, HashRate, IssTotUSD, SplyCur
2. BGeometrics (bitcoin-data.com/v1, 10 req/hour free limit):
   reserve-risk (T+1), realized-profit (T+1), realized-loss (T+1), sopr (T-7 delayed)
3. Alternative.me Fear & Greed Index (daily, since 2018-02-01)
"""

import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
INDICATORS_DIR = DATA_DIR / "indicators"
CACHE_DIR = DATA_DIR / "cache"

USER_AGENT = "Mozilla/5.0 (compatible; BTCBearDashboard/1.0; +https://mafangtao.github.io)"

# Historical bear market lows used by Galaxy Research (Table 5)
# 2015-01-14, 2018-12-15, 2022-11-21
PRIOR_LOWS = [
    {"id": "2015", "label": "2015 熊市底", "date": "2015-01-14"},
    {"id": "2018", "label": "2018 熊市底", "date": "2018-12-15"},
    {"id": "2022", "label": "2022 熊市底", "date": "2022-11-21"},
]

# Key cycle dates for supplementary tracking
HALVING_DATE = "2024-04-20"
KEY_LEVEL_JUNE_LOW = 58525.0  # June 30, 2026 daily close low cited by Galaxy Research

# Galaxy Table 5 reference values (as of Nov 22, 2026)
GALAXY_REF = {
    "mvrv": {"threshold": 0.75, "dir": "lte", "label": "≤ 0.75", "window": 21, "lows": {"2015": 0.56, "2018": 0.69, "2022": 0.75}},
    "mvrv_zscore": {"threshold": -0.36, "dir": "lte", "label": "≤ -0.36", "window": 21, "lows": {"2015": -0.60, "2018": -0.49, "2022": -0.36}},
    "nupl": {"threshold": -0.33, "dir": "lte", "label": "≤ -0.33", "window": 21, "lows": {"2015": -0.77, "2018": -0.45, "2022": -0.33}},
    "reserve_risk": {"threshold": 1.25, "dir": "lte", "label": "≤ 1.25 (Galaxy 内部尺度)", "window": 21, "lows": {"2015": 1.15, "2018": 1.14, "2022": 1.25}, "proxy": True},
    "mayer_multiple": {"threshold": 0.67, "dir": "lte", "label": "≤ 0.67", "window": 21, "lows": {"2015": 0.40, "2018": 0.51, "2022": 0.48}},
    "price_to_200w": {"threshold": 1.00, "dir": "lte", "label": "≤ 1.00", "window": 21, "lows": {"2015": 0.91, "2018": 1.00, "2022": 0.66}},
    "drawdown_ath": {"threshold": -77.0, "dir": "lte", "label": "≤ -77%", "window": 30, "lows": {"2015": -84.5, "2018": -83.8, "2022": -76.7}},
    "sopr_30d": {"threshold": 0.983, "dir": "lte", "label": "≤ 0.983", "window": 21, "lows": {"2015": 0.978, "2018": 0.966, "2022": 0.978}},
    "nrpl_pct": {"threshold": -1.35, "dir": "lte", "label": "≤ -1.35%", "window": 21, "lows": {"2015": -1.36, "2018": -1.56, "2022": -1.35}},
    "puell_multiple": {"threshold": 0.41, "dir": "lte", "label": "≤ 0.41", "window": 30, "lows": {"2015": 0.31, "2018": 0.28, "2022": 0.35}},
    "fng_30d": {"threshold": 17.0, "dir": "lte", "label": "≤ 17 (Galaxy 自有指数)", "window": 30, "lows": {"2015": 12, "2018": 8, "2022": 8}, "proxy": True},
    "hash_ribbons": {"threshold": 1.0, "dir": "cross", "label": "恢复交叉 (30D 上穿 60D)", "window": 21, "lows": {"2015": "恢复交叉", "2018": "恢复交叉", "2022": "恢复交叉"}},
    "months_since_ath": {"threshold": 12.0, "dir": "gte", "label": "≥ 12 个月", "window": 0, "lows": {"2015": 13.3, "2018": 11.96, "2022": 12.0}},
}


def http_get_json(url: str, timeout: int = 40) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw)


def load_cache(name: str) -> Optional[Any]:
    p = CACHE_DIR / f"{name}.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def save_cache(name: str, obj: Any) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    p = CACHE_DIR / f"{name}.json"
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def parse_date(s: str) -> datetime:
    return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)


def fmt_date(d: datetime) -> str:
    return d.strftime("%Y-%m-%d")


def fetch_coinmetrics() -> Tuple[Dict[str, Dict[str, float]], Dict[str, Any]]:
    """Fetch full daily history from Coin Metrics Community API v4."""
    metrics = "PriceUSD,CapMrktCurUSD,CapMVRVCur,HashRate,IssTotUSD,SplyCur"
    base_url = (
        "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
        f"?assets=btc&metrics={metrics}&frequency=1d&page_size=10000"
    )
    rows: Dict[str, Dict[str, float]] = {}
    url: Optional[str] = base_url
    pages = 0
    try:
        while url and pages < 20:
            payload = http_get_json(url, timeout=45)
            for item in payload.get("data", []):
                d = item["time"][:10]
                rec: Dict[str, float] = {}
                for k in ("PriceUSD", "CapMrktCurUSD", "CapMVRVCur", "HashRate", "IssTotUSD", "SplyCur"):
                    v = item.get(k)
                    if v is not None:
                        try:
                            rec[k] = float(v)
                        except (ValueError, TypeError):
                            pass
                if rec:
                    rows[d] = rec
            url = payload.get("next_page_url")
            pages += 1
        if len(rows) < 1000:
            raise RuntimeError(f"Coin Metrics returned too few rows: {len(rows)}")
        save_cache("coinmetrics", rows)
        latest = max(rows.keys())
        return rows, {"ok": True, "latest_date": latest, "count": len(rows), "error": None}
    except Exception as e:
        cached = load_cache("coinmetrics")
        if cached:
            latest = max(cached.keys())
            return cached, {"ok": False, "latest_date": latest, "count": len(cached), "error": str(e), "used_cache": True}
        return {}, {"ok": False, "latest_date": None, "count": 0, "error": str(e), "used_cache": False}


def fetch_bgeo_series(endpoint: str, value_key: str, cache_name: str) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Fetch full daily history from BGeometrics bitcoin-data.com/v1/<endpoint>."""
    url = f"https://bitcoin-data.com/v1/{endpoint}"
    try:
        payload = http_get_json(url, timeout=45)
        if isinstance(payload, dict) and payload.get("error"):
            raise RuntimeError(f"API error: {payload['error']}")
        if not isinstance(payload, list) or len(payload) < 100:
            raise RuntimeError(f"Unexpected payload from {endpoint}")
        series: Dict[str, float] = {}
        for item in payload:
            d = item.get("d")
            v = item.get(value_key)
            if d and v is not None:
                try:
                    fv = float(v)
                    if math.isfinite(fv):
                        series[d[:10]] = fv
                except (ValueError, TypeError):
                    pass
        # Merge with existing cache so we never lose earlier or newer points
        cached = load_cache(cache_name) or {}
        merged = dict(cached)
        merged.update(series)
        save_cache(cache_name, merged)
        latest = max(merged.keys()) if merged else None
        return merged, {"ok": True, "latest_date": latest, "count": len(merged), "error": None}
    except Exception as e:
        cached = load_cache(cache_name)
        if cached:
            latest = max(cached.keys())
            return cached, {"ok": False, "latest_date": latest, "count": len(cached), "error": str(e), "used_cache": True}
        return {}, {"ok": False, "latest_date": None, "count": 0, "error": str(e), "used_cache": False}


def fetch_fng() -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Fetch full daily history from Alternative.me Fear & Greed Index."""
    url = "https://api.alternative.me/fng/?limit=0&format=json"
    try:
        payload = http_get_json(url, timeout=40)
        data = payload.get("data", [])
        series: Dict[str, float] = {}
        for item in data:
            ts = item.get("timestamp")
            val = item.get("value")
            if ts is not None and val is not None:
                d = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
                series[d] = float(val)
        if len(series) < 100:
            raise RuntimeError(f"F&G returned too few rows: {len(series)}")
        save_cache("fng", series)
        latest = max(series.keys())
        return series, {"ok": True, "latest_date": latest, "count": len(series), "error": None}
    except Exception as e:
        cached = load_cache("fng")
        if cached:
            latest = max(cached.keys())
            return cached, {"ok": False, "latest_date": latest, "count": len(cached), "error": str(e), "used_cache": True}
        return {}, {"ok": False, "latest_date": None, "count": 0, "error": str(e), "used_cache": False}


def rolling_mean(dates: List[str], values: Dict[str, float], window: int, min_periods: Optional[int] = None) -> Dict[str, float]:
    """Compute simple moving average over consecutive available dates in `dates`."""
    if min_periods is None:
        min_periods = window
    out: Dict[str, float] = {}
    buf: List[float] = []
    running_sum = 0.0
    for d in dates:
        v = values.get(d)
        if v is None or not math.isfinite(v):
            continue
        buf.append(v)
        running_sum += v
        if len(buf) > window:
            running_sum -= buf.pop(0)
        if len(buf) >= min_periods:
            out[d] = running_sum / len(buf)
    return out


def compute_mvrv_zscore(dates: List[str], cm: Dict[str, Dict[str, float]]) -> Dict[str, float]:
    """
    MVRV Z-Score = (MarketCap - RealizedCap) / StdDev(MarketCap_all_time_to_date)
    Using Welford's online algorithm for exact expanding standard deviation.
    """
    out: Dict[str, float] = {}
    n = 0
    mean = 0.0
    m2 = 0.0
    for d in dates:
        rec = cm.get(d, {})
        mc = rec.get("CapMrktCurUSD")
        mvrv = rec.get("CapMVRVCur")
        if mc is None or mvrv is None or mvrv <= 0:
            continue
        rc = mc / mvrv
        n += 1
        delta = mc - mean
        mean += delta / n
        delta2 = mc - mean
        m2 += delta * delta2
        if n >= 30:
            std = math.sqrt(m2 / n)  # population std matches standard on-chain definition
            if std > 0:
                out[d] = (mc - rc) / std
    return out


def compute_hash_ribbons(dates: List[str], hashrate: Dict[str, float]) -> Tuple[Dict[str, float], Dict[str, str], List[str]]:
    """
    Hash Ribbons:
    - ratio = SMA30(HashRate) / SMA60(HashRate)
    - Capitulating when SMA30 < SMA60
    - Recovery cross when SMA30 crosses from < SMA60 to >= SMA60
    Returns (ratio_series, state_series, recovery_cross_dates)
    """
    sma30 = rolling_mean(dates, hashrate, 30)
    sma60 = rolling_mean(dates, hashrate, 60)
    ratio: Dict[str, float] = {}
    state: Dict[str, str] = {}
    crosses: List[str] = []
    was_cap = False
    days_since_cross = 9999
    for d in dates:
        v30 = sma30.get(d)
        v60 = sma60.get(d)
        if v30 is None or v60 is None or v60 <= 0:
            continue
        r = v30 / v60
        ratio[d] = r
        if r < 1.0:
            state[d] = "Capitulating"
            was_cap = True
            days_since_cross = 9999
        else:
            if was_cap:
                crosses.append(d)
                was_cap = False
                days_since_cross = 0
            else:
                days_since_cross += 1
            # Treat recovery cross signal as active on the cross day and for 14 days
            # (Galaxy marks Aug 26, 2026 as "Last reached this bear" and Nov 22 as "Normal / Not reached")
            if days_since_cross <= 14:
                state[d] = "Recovery cross"
            else:
                state[d] = "Normal"
    return ratio, state, crosses


def calibrate_threshold(series: Dict[str, float], direction: str, window_days: int) -> Tuple[Optional[float], Dict[str, Optional[float]]]:
    """
    Galaxy Table 5 methodology:
    For each of the 3 prior lows (2015, 2018, 2022), find the most extreme reading
    within ±window_days of the low. The calibrated threshold is the LEAST extreme of those 3.
    """
    if not series:
        return None, {lo["id"]: None for lo in PRIOR_LOWS}
    extremes: Dict[str, Optional[float]] = {}
    valid_vals: List[float] = []
    for lo in PRIOR_LOWS:
        center = parse_date(lo["date"])
        vals: List[float] = []
        for offset in range(-window_days, window_days + 1):
            ds = fmt_date(center + timedelta(days=offset))
            if ds in series and math.isfinite(series[ds]):
                vals.append(series[ds])
        if vals:
            ex = min(vals) if direction == "lte" else max(vals)
            extremes[lo["id"]] = ex
            valid_vals.append(ex)
        else:
            extremes[lo["id"]] = None
    if not valid_vals:
        return None, extremes
    # Least extreme: for "lte" (lower is more extreme), least extreme is max(valid_vals)
    # for "gte" (higher is more extreme), least extreme is min(valid_vals)
    cal = max(valid_vals) if direction == "lte" else min(valid_vals)
    return cal, extremes


def check_met(value: Optional[float], threshold: Optional[float], direction: str) -> Optional[bool]:
    if value is None or threshold is None or not math.isfinite(value):
        return None
    if direction == "lte":
        return value <= threshold
    if direction == "gte":
        return value >= threshold
    return None


def check_approaching(value: Optional[float], threshold: Optional[float], direction: str, tol: float = 0.15) -> bool:
    """True if not met yet, but within `tol` relative distance of threshold."""
    if value is None or threshold is None:
        return False
    met = check_met(value, threshold, direction)
    if met:
        return False
    if direction == "lte":
        if threshold > 0:
            return value <= threshold * (1.0 + tol)
        elif threshold < 0:
            return value <= threshold + abs(threshold) * tol + 0.15
        else:
            return value <= 0.15
    elif direction == "gte":
        return value >= threshold * (1.0 - tol)
    return False


def detect_anomalies(
    ind_id: str,
    series: Dict[str, float],
    latest_date: Optional[str],
    today_utc: datetime,
    max_stale_days: int,
    valid_range: Optional[Tuple[float, float]] = None,
) -> List[Dict[str, str]]:
    anomalies: List[Dict[str, str]] = []
    if not series or not latest_date:
        anomalies.append({"type": "missing", "severity": "error", "message": "暂无可用数据"})
        return anomalies
    age = (today_utc.date() - parse_date(latest_date).date()).days
    if age > max_stale_days:
        anomalies.append({
            "type": "stale",
            "severity": "warn",
            "message": f"数据已滞后 {age} 天（最新 {latest_date}）",
        })
    latest_val = series.get(latest_date)
    if valid_range and latest_val is not None:
        lo, hi = valid_range
        if latest_val < lo or latest_val > hi:
            anomalies.append({
                "type": "range",
                "severity": "error",
                "message": f"最新值 {latest_val:.4g} 超出合理区间 [{lo}, {hi}]",
            })
    return anomalies


def round_sig(val: Optional[float], digits: int = 4) -> Optional[float]:
    if val is None or not math.isfinite(val):
        return None
    return round(val, digits)


def main() -> int:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    INDICATORS_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(timezone.utc)
    print(f"[{now_utc.isoformat()}] Starting BTC Bear Market 13-Signal pipeline...")

    # 1. Fetch sources
    cm, cm_status = fetch_coinmetrics()
    print(f"Coin Metrics: ok={cm_status['ok']} count={cm_status['count']} latest={cm_status['latest_date']}")

    fng_raw, fng_status = fetch_fng()
    print(f"Alternative.me F&G: ok={fng_status['ok']} count={fng_status['count']} latest={fng_status['latest_date']}")

    # BGeometrics (polite delay between calls, 4 endpoints total < 10/hr limit)
    bgeo_specs = [
        ("reserve-risk", "reserveRisk", "bgeo_reserve_risk"),
        ("sopr", "sopr", "bgeo_sopr"),
        ("realized-profit", "realizedProfit", "bgeo_realized_profit"),
        ("realized-loss", "realizedLoss", "bgeo_realized_loss"),
    ]
    bgeo_data: Dict[str, Dict[str, float]] = {}
    bgeo_status: Dict[str, Dict[str, Any]] = {}
    for ep, vk, cname in bgeo_specs:
        s, st = fetch_bgeo_series(ep, vk, cname)
        bgeo_data[ep] = s
        bgeo_status[ep] = st
        print(f"BGeometrics {ep}: ok={st['ok']} count={st['count']} latest={st['latest_date']} err={st['error']}")
        time.sleep(1.5)

    if not cm:
        print("FATAL: Coin Metrics data unavailable and no cache exists.", file=sys.stderr)
        return 1

    all_dates = sorted(cm.keys())
    price = {d: cm[d]["PriceUSD"] for d in all_dates if "PriceUSD" in cm[d]}
    mcap = {d: cm[d]["CapMrktCurUSD"] for d in all_dates if "CapMrktCurUSD" in cm[d]}
    mvrv = {d: cm[d]["CapMVRVCur"] for d in all_dates if "CapMVRVCur" in cm[d] and cm[d]["CapMVRVCur"] > 0}
    hashrate = {d: cm[d]["HashRate"] for d in all_dates if "HashRate" in cm[d] and cm[d]["HashRate"] > 0}
    iss_usd = {d: cm[d]["IssTotUSD"] for d in all_dates if "IssTotUSD" in cm[d] and cm[d]["IssTotUSD"] >= 0}
    sply = {d: cm[d]["SplyCur"] for d in all_dates if "SplyCur" in cm[d] and cm[d]["SplyCur"] > 0}

    # Realized Price = (MarketCap / MVRV) / Supply = Price / MVRV
    realized_price = {d: price[d] / mvrv[d] for d in all_dates if d in price and d in mvrv and mvrv[d] > 0}

    # Compute derived series
    mvrv_z = compute_mvrv_zscore(all_dates, cm)
    nupl = {d: 1.0 - (1.0 / mvrv[d]) for d in all_dates if d in mvrv}

    sma200 = rolling_mean(all_dates, price, 200)
    mayer = {d: price[d] / sma200[d] for d in all_dates if d in price and d in sma200 and sma200[d] > 0}

    sma350 = rolling_mean(all_dates, price, 350)  # 50-week daily equivalent
    sma1400 = rolling_mean(all_dates, price, 1400)  # 200-week daily equivalent
    price_to_200w = {d: price[d] / sma1400[d] for d in all_dates if d in price and d in sma1400 and sma1400[d] > 0}

    # ATH, Drawdown, Months since ATH
    drawdown_ath: Dict[str, float] = {}
    months_since_ath: Dict[str, float] = {}
    running_ath = -1.0
    running_ath_date: Optional[str] = None
    for d in all_dates:
        if d not in price:
            continue
        p = price[d]
        if p > running_ath:
            running_ath = p
            running_ath_date = d
        drawdown_ath[d] = (p / running_ath - 1.0) * 100.0
        assert running_ath_date is not None
        days_since = (parse_date(d) - parse_date(running_ath_date)).days
        months_since_ath[d] = days_since / 30.4375

    # Puell Multiple
    iss_sma365 = rolling_mean(all_dates, iss_usd, 365)
    puell = {d: iss_usd[d] / iss_sma365[d] for d in all_dates if d in iss_usd and d in iss_sma365 and iss_sma365[d] > 0}

    # Hash Ribbons
    hr_ratio, hr_state, hr_crosses = compute_hash_ribbons(all_dates, hashrate)

    # SOPR 30-day MA
    sopr_raw = bgeo_data["sopr"]
    sopr_dates = sorted(sopr_raw.keys())
    sopr_30d = rolling_mean(sopr_dates, sopr_raw, 30)

    # Reserve Risk (raw BGeometrics)
    reserve_risk = bgeo_data["reserve-risk"]

    # Net Realized Profit/Loss % of Market Cap
    rp_raw = bgeo_data["realized-profit"]
    rl_raw = bgeo_data["realized-loss"]
    nrpl_pct: Dict[str, float] = {}
    for d in all_dates:
        if d in rp_raw and d in rl_raw and d in mcap and mcap[d] > 0:
            # realizedLoss from BGeometrics is already negative (or check sign)
            rl = rl_raw[d] if rl_raw[d] <= 0 else -rl_raw[d]
            net_usd = rp_raw[d] + rl
            nrpl_pct[d] = (net_usd / mcap[d]) * 100.0

    # Fear & Greed 30-day MA
    fng_dates = sorted(fng_raw.keys())
    fng_30d = rolling_mean(fng_dates, fng_raw, 30)

    # Latest cycle ATH (current bear start)
    latest_date_cm = max(price.keys())
    # Find ATH date
    current_ath = max(price.values())
    current_ath_date = min(d for d, v in price.items() if v == current_ath)

    # Weekly closes (Sunday UTC) for 50W and 200W weekly MA
    weekly_closes: List[Tuple[str, float]] = []
    for d in sorted(price.keys()):
        if parse_date(d).weekday() == 6:  # Sunday
            weekly_closes.append((d, price[d]))
    w50_ma = sum(v for _, v in weekly_closes[-50:]) / 50.0 if len(weekly_closes) >= 50 else None
    w200_ma = sum(v for _, v in weekly_closes[-200:]) / 200.0 if len(weekly_closes) >= 200 else None
    last_weekly_date, last_weekly_close = weekly_closes[-1] if weekly_closes else (None, None)

    # Days below realized price in current bear (since current_ath_date)
    bear_dates = [d for d in all_dates if d >= current_ath_date and d in price and d in realized_price]
    days_below_rp_total = sum(1 for d in bear_dates if price[d] < realized_price[d])
    days_below_rp_consec = 0
    for d in reversed(bear_dates):
        if price[d] < realized_price[d]:
            days_below_rp_consec += 1
        else:
            break

    # Build 13 indicator specs
    indicator_defs = [
        {
            "id": "mvrv",
            "order": 1,
            "name": "MVRV 比率",
            "en_name": "MVRV (Price / Realized Price)",
            "category": "链上估值",
            "definition": "流通市值除以已实现市值（等价于现价除以全网平均持仓成本）。低于 1.0 说明全网平均处于浮亏状态。",
            "formula": "CapMrktCurUSD / CapRealUSD（由 Coin Metrics 直接提供）",
            "source": "Coin Metrics Community API",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": mvrv,
            "max_stale": 3,
            "valid_range": (0.1, 20.0),
            "proxy_note": None,
        },
        {
            "id": "mvrv_zscore",
            "order": 2,
            "name": "MVRV Z-Score",
            "en_name": "MVRV Z-Score",
            "category": "链上估值",
            "definition": "将市值与已实现市值的差值，用历史全周期市值标准差进行标准化，便于跨周期比较极端低估区间。",
            "formula": "(MarketCap - RealizedCap) / ExpandingStd(MarketCap)",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": mvrv_z,
            "max_stale": 3,
            "valid_range": (-3.0, 20.0),
            "proxy_note": None,
        },
        {
            "id": "nupl",
            "order": 3,
            "name": "NUPL 净未实现盈亏",
            "en_name": "Net Unrealized Profit/Loss",
            "category": "链上估值",
            "definition": "全网未实现净盈亏占总市值的比例。低于 0 代表全网整体浮亏，历史上重大底部均深跌至负值区间。",
            "formula": "(MarketCap - RealizedCap) / MarketCap = 1 - 1 / MVRV",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": nupl,
            "max_stale": 3,
            "valid_range": (-3.0, 1.0),
            "proxy_note": None,
        },
        {
            "id": "reserve_risk",
            "order": 4,
            "name": "Reserve Risk 储备风险",
            "en_name": "Reserve Risk",
            "category": "链上估值",
            "definition": "衡量长期持有者信心与当前价格的性价比。读数越低，表示价格越便宜且长期持有者惜售意愿越强。",
            "formula": "Price / HODL Bank（BGeometrics 原始尺度）",
            "source": "BGeometrics (bitcoin-data.com)",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 6,
            "series": reserve_risk,
            "max_stale": 4,
            "valid_range": (0.0, 1.0),
            "proxy_note": "Galaxy 使用内部缩放尺度（原阈值 ≤ 1.25）；本站采用 BGeometrics 原始尺度，并按 Galaxy 同方法（三次历史底部 ±21 天最宽松极值）重新标定阈值。",
        },
        {
            "id": "mayer_multiple",
            "order": 5,
            "name": "Mayer Multiple 梅耶倍数",
            "en_name": "Mayer Multiple (Price / 200D MA)",
            "category": "价格趋势",
            "definition": "当日收盘价与 200 日简单移动均线的比值，衡量价格相对中期趋势的超卖程度。",
            "formula": "PriceUSD / SMA_200(PriceUSD)",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": mayer,
            "max_stale": 3,
            "valid_range": (0.1, 10.0),
            "proxy_note": None,
        },
        {
            "id": "price_to_200w",
            "order": 6,
            "name": "价格 / 200 周均线",
            "en_name": "Price to 1,400-Day (200W) MA",
            "category": "价格趋势",
            "definition": "当日收盘价除以 1,400 日均线（200 周均线的日线等价口径）。200 周均线历来是比特币熊市最重要的长期底部支撑。",
            "formula": "PriceUSD / SMA_1400(PriceUSD)",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": price_to_200w,
            "max_stale": 3,
            "valid_range": (0.2, 15.0),
            "proxy_note": None,
        },
        {
            "id": "drawdown_ath",
            "order": 7,
            "name": "距历史高点回撤",
            "en_name": "Drawdown from Record High",
            "category": "价格趋势",
            "definition": "当日收盘价相对截至当日的历史最高收盘价的跌幅。历史上前几轮熊市最大回撤均在 -77% 至 -93% 之间。",
            "formula": "(PriceUSD / ExpandingMax(PriceUSD) - 1) × 100%",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "%",
            "decimals": 1,
            "series": drawdown_ath,
            "max_stale": 3,
            "valid_range": (-100.0, 0.01),
            "proxy_note": None,
        },
        {
            "id": "sopr_30d",
            "order": 8,
            "name": "SOPR 30 日均值",
            "en_name": "Spent Output Profit Ratio (30D MA)",
            "category": "抛压出清",
            "definition": "链上实际移动筹码的卖出价与买入价之比的 30 日均值。持续低于 1.0 说明市场正在广泛割肉出清。",
            "formula": "SMA_30(SOPR)",
            "source": "BGeometrics (免费版 T-7 延迟)",
            "frequency": "日更（免费源滞后约 7 天）",
            "unit": "",
            "decimals": 3,
            "series": sopr_30d,
            "max_stale": 10,
            "valid_range": (0.5, 2.0),
            "proxy_note": "BGeometrics 免费接口对 SOPR 最近 7 天数据有限制，页面展示截至 7 天前的最新可得数据。",
        },
        {
            "id": "nrpl_pct",
            "order": 9,
            "name": "净已实现盈亏 / 市值",
            "en_name": "Net Realized Profit/Loss (% of MCap)",
            "category": "抛压出清",
            "definition": "当日链上实际锁定利润减去实际锁定亏损，占总市值的百分比。极端负值代表恐慌性割肉峰值。",
            "formula": "(RealizedProfit + RealizedLoss) / MarketCap × 100%",
            "source": "BGeometrics + Coin Metrics",
            "frequency": "日更（T+1）",
            "unit": "%",
            "decimals": 2,
            "series": nrpl_pct,
            "max_stale": 4,
            "valid_range": (-20.0, 20.0),
            "proxy_note": None,
        },
        {
            "id": "puell_multiple",
            "order": 10,
            "name": "Puell Multiple 普埃尔倍数",
            "en_name": "Puell Multiple (Miner Revenue)",
            "category": "矿工周期",
            "definition": "当日新增挖矿发行收入（美元）除以过去 365 日均值，反映矿工收入压力。低位代表矿工承压接近出清。",
            "formula": "IssTotUSD / SMA_365(IssTotUSD)",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 2,
            "series": puell,
            "max_stale": 3,
            "valid_range": (0.05, 15.0),
            "proxy_note": None,
        },
        {
            "id": "fng_30d",
            "order": 11,
            "name": "恐慌贪婪指数 30 日均值",
            "en_name": "Fear & Greed Index (30D MA)",
            "category": "市场情绪",
            "definition": "0–100 市场情绪指数的 30 日均值。持续处于极度恐慌区间是历史上底部区域的重要情绪特征。",
            "formula": "SMA_30(Alternative.me F&G)",
            "source": "Alternative.me（替代源）",
            "frequency": "日更",
            "unit": "",
            "decimals": 1,
            "series": fng_30d,
            "max_stale": 3,
            "valid_range": (0.0, 100.0),
            "proxy_note": "Galaxy 使用未公开的自有情绪指数（原阈值 ≤ 17）；本站按确认采用 Alternative.me 免费指数替代（数据始于 2018-02），并基于 2018/2022 底部重新标定阈值。",
        },
        {
            "id": "hash_ribbons",
            "order": 12,
            "name": "Hash Ribbons 哈希带",
            "en_name": "Hash Ribbons (30D / 60D Hashrate)",
            "category": "矿工周期",
            "definition": "比较全网算力 30 日与 60 日均线。30 日线下穿 60 日线为矿工投降，重新上穿为“恢复交叉”底部信号。",
            "formula": "SMA_30(HashRate) / SMA_60(HashRate)",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "",
            "decimals": 3,
            "series": hr_ratio,
            "max_stale": 3,
            "valid_range": (0.2, 3.0),
            "proxy_note": None,
        },
        {
            "id": "months_since_ath",
            "order": 13,
            "name": "距历史高点月数",
            "en_name": "Months Since Record High",
            "category": "周期时间",
            "definition": "距离本轮历史最高收盘价已经过的月数。前三次大熊市从顶部到底部均耗时约 12–13 个月。",
            "formula": "(Date - ATH_Date) / 30.4375",
            "source": "Coin Metrics（自算）",
            "frequency": "日更（T+1）",
            "unit": "月",
            "decimals": 1,
            "series": months_since_ath,
            "max_stale": 3,
            "valid_range": (0.0, 100.0),
            "proxy_note": None,
        },
    ]

    summary_items: List[Dict[str, Any]] = []
    # Also prepare daily met-count history for signals_count.json
    daily_met_map: Dict[str, Dict[str, bool]] = {}

    for spec in indicator_defs:
        iid = spec["id"]
        ref = GALAXY_REF[iid]
        series: Dict[str, float] = spec["series"]
        sorted_d = sorted(series.keys())
        latest_d = sorted_d[-1] if sorted_d else None
        latest_v = series[latest_d] if latest_d else None

        # Calibrate threshold using Galaxy's exact methodology on our dataset
        if ref["dir"] == "cross":
            cal_thresh = 1.0
            cal_lows: Dict[str, Any] = {"2015": "恢复交叉", "2018": "恢复交叉", "2022": "恢复交叉"}
            gal_thresh = None
        elif iid == "months_since_ath":
            cal_thresh = 12.0
            cal_lows = {lo["id"]: round_sig(series.get(lo["date"]), 2) for lo in PRIOR_LOWS}
            gal_thresh = ref["threshold"]
        else:
            cal_raw, lows_raw = calibrate_threshold(series, ref["dir"], ref["window"])
            cal_thresh = round_sig(cal_raw, spec["decimals"] + 1) if cal_raw is not None else None
            cal_lows = {k: round_sig(v, spec["decimals"] + 1) for k, v in lows_raw.items()}
            gal_thresh = ref["threshold"]

        # Effective threshold used for status evaluation:
        # For proxy metrics (reserve_risk, fng_30d), use calibrated threshold.
        # For direct metrics, use calibrated threshold (which should closely match Galaxy),
        # and ALSO compute met status under Galaxy's original threshold!
        eff_thresh = cal_thresh if cal_thresh is not None else gal_thresh

        if iid == "hash_ribbons":
            cur_state = hr_state.get(latest_d, "Unknown") if latest_d else "Unknown"
            met_cal = (cur_state == "Recovery cross")
            met_galaxy = met_cal
            approaching = (cur_state == "Capitulating")
            # Last reached in this bear (since current_ath_date)
            bear_crosses = [d for d in hr_crosses if d >= current_ath_date]
            last_reached = bear_crosses[-1] if bear_crosses else None
            display_val = cur_state
            dist_pct = ((latest_v - 1.0) * 100.0) if latest_v is not None else None
        else:
            met_cal = check_met(latest_v, eff_thresh, ref["dir"])
            met_galaxy = None if ref.get("proxy") else check_met(latest_v, gal_thresh, ref["dir"])
            approaching = check_approaching(latest_v, eff_thresh, ref["dir"])
            # Last reached in this bear
            last_reached = None
            for d in reversed(sorted_d):
                if d < current_ath_date:
                    break
                if check_met(series[d], eff_thresh, ref["dir"]):
                    last_reached = d
                    break
            display_val = round_sig(latest_v, spec["decimals"])
            if latest_v is not None and eff_thresh is not None and eff_thresh != 0:
                dist_pct = round_sig(((latest_v - eff_thresh) / abs(eff_thresh)) * 100.0, 1)
            else:
                dist_pct = None

        anomalies = detect_anomalies(
            iid, series, latest_d, now_utc, spec["max_stale"], spec["valid_range"]
        )
        if spec["proxy_note"]:
            anomalies.append({"type": "proxy", "severity": "info", "message": spec["proxy_note"]})

        # Compute daily met status for signals_count.json
        for d in sorted_d:
            if iid == "hash_ribbons":
                is_m = (hr_state.get(d) == "Recovery cross")
            else:
                is_m = bool(check_met(series[d], eff_thresh, ref["dir"]))
            if d not in daily_met_map:
                daily_met_map[d] = {}
            daily_met_map[d][iid] = is_m

        # Sparkline: last 180 points
        spark = [[d, round_sig(series[d], spec["decimals"] + 2)] for d in sorted_d[-180:]]

        # Write full indicator JSON
        ind_payload = {
            "id": iid,
            "name": spec["name"],
            "en_name": spec["en_name"],
            "unit": spec["unit"],
            "decimals": spec["decimals"],
            "direction": ref["dir"],
            "galaxy_threshold": gal_thresh,
            "galaxy_threshold_label": ref["label"],
            "calibrated_threshold": eff_thresh,
            "prior_lows_galaxy": ref["lows"],
            "prior_lows_ours": cal_lows,
            "is_proxy": bool(ref.get("proxy")),
            "series": [[d, round_sig(series[d], spec["decimals"] + 2)] for d in sorted_d],
        }
        if iid == "hash_ribbons":
            ind_payload["cross_dates"] = hr_crosses
            ind_payload["states"] = [[d, hr_state[d]] for d in sorted_d if d in hr_state]

        (INDICATORS_DIR / f"{iid}.json").write_text(
            json.dumps(ind_payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
        )

        # Status classification
        if latest_v is None:
            status_code = "missing"
        elif met_cal:
            status_code = "met"
        elif approaching:
            status_code = "approaching"
        else:
            status_code = "not_met"

        summary_items.append({
            "id": iid,
            "order": spec["order"],
            "name": spec["name"],
            "en_name": spec["en_name"],
            "category": spec["category"],
            "definition": spec["definition"],
            "formula": spec["formula"],
            "source": spec["source"],
            "frequency": spec["frequency"],
            "unit": spec["unit"],
            "decimals": spec["decimals"],
            "direction": ref["dir"],
            "is_proxy": bool(ref.get("proxy")),
            "latest_date": latest_d,
            "latest_value": round_sig(latest_v, spec["decimals"] + 2),
            "display_value": display_val,
            "galaxy_threshold": gal_thresh,
            "galaxy_threshold_label": ref["label"],
            "calibrated_threshold": eff_thresh,
            "met_calibrated": met_cal,
            "met_galaxy": met_galaxy,
            "status": status_code,
            "distance_pct": dist_pct,
            "last_reached_this_bear": last_reached,
            "prior_lows_galaxy": ref["lows"],
            "prior_lows_ours": cal_lows,
            "anomalies": anomalies,
            "sparkline": spark,
        })

    # Write BTC price & moving averages reference file (for chart overlay + supplementary panel)
    btc_ref_series = []
    for d in all_dates:
        if d not in price:
            continue
        btc_ref_series.append([
            d,
            round_sig(price[d], 2),
            round_sig(sma350.get(d), 2),
            round_sig(sma1400.get(d), 2),
            round_sig(realized_price.get(d), 2),
        ])
    (DATA_DIR / "btc_price.json").write_text(
        json.dumps(
            {
                "columns": ["date", "price", "ma50w_daily", "ma200w_daily", "realized_price"],
                "series": btc_ref_series,
            },
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )

    # Write signals_count.json (daily 0..13 count)
    signals_count_series = []
    for d in sorted(daily_met_map.keys()):
        if d < "2014-06-01":
            continue
        m = daily_met_map[d]
        cnt = sum(1 for v in m.values() if v)
        avail = len(m)
        signals_count_series.append([d, cnt, avail])
    (DATA_DIR / "signals_count.json").write_text(
        json.dumps({"columns": ["date", "met_count", "available_count"], "series": signals_count_series}, separators=(",", ":")),
        encoding="utf-8",
    )

    # Build summary.json
    latest_price = price[latest_date_cm]
    latest_dd = drawdown_ath[latest_date_cm]
    latest_rp = realized_price.get(latest_date_cm)
    latest_ma50w_d = sma350.get(latest_date_cm)
    latest_ma200w_d = sma1400.get(latest_date_cm)
    days_since_ath = (parse_date(latest_date_cm) - parse_date(current_ath_date)).days
    days_since_halving = (parse_date(latest_date_cm) - parse_date(HALVING_DATE)).days

    met_count_cal = sum(1 for x in summary_items if x["met_calibrated"] is True)
    met_count_gal = sum(1 for x in summary_items if x["met_galaxy"] is True)
    ever_met_this_bear = sum(1 for x in summary_items if x["last_reached_this_bear"] is not None)
    avail_count = sum(1 for x in summary_items if x["status"] != "missing")

    market_alerts: List[Dict[str, str]] = []
    if latest_price < KEY_LEVEL_JUNE_LOW:
        market_alerts.append({
            "type": "key_level_breach",
            "severity": "error",
            "message": f"最新日收盘价 ${latest_price:,.0f} 已跌破 6 月 30 日关键防线 $58,525（Galaxy 警示为走向显著更低底部的起点）",
        })
    elif latest_price < KEY_LEVEL_JUNE_LOW * 1.06:
        pct_above = (latest_price / KEY_LEVEL_JUNE_LOW - 1.0) * 100.0
        market_alerts.append({
            "type": "key_level_near",
            "severity": "warn",
            "message": f"最新日收盘价 ${latest_price:,.0f} 距离 6 月 30 日关键防线 $58,525 仅余 +{pct_above:.1f}% 缓冲空间",
        })

    if latest_ma50w_d and latest_price < latest_ma50w_d and latest_ma200w_d and latest_price < latest_ma200w_d:
        market_alerts.append({
            "type": "below_both_ma",
            "severity": "warn",
            "message": "BTC 已同时位于 50 周均线（熊市上沿）与 200 周均线（熊市下沿）下方",
        })

    summary = {
        "generated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_as_of": latest_date_cm,
        "overview": {
            "btc_price": round_sig(latest_price, 2),
            "ath_price": round_sig(current_ath, 2),
            "ath_date": current_ath_date,
            "drawdown_pct": round_sig(latest_dd, 1),
            "days_since_ath": days_since_ath,
            "months_since_ath": round_sig(days_since_ath / 30.4375, 1),
            "days_since_halving": days_since_halving,
            "halving_date": HALVING_DATE,
            "met_count_calibrated": met_count_cal,
            "met_count_galaxy_direct": met_count_gal,
            "ever_met_this_bear": ever_met_this_bear,
            "available_count": avail_count,
            "total_signals": 13,
        },
        "supplementary": {
            "ma50w_daily": round_sig(latest_ma50w_d, 2),
            "ma50w_weekly": round_sig(w50_ma, 2),
            "dist_ma50w_pct": round_sig((latest_price / latest_ma50w_d - 1.0) * 100.0, 1) if latest_ma50w_d else None,
            "ma200w_daily": round_sig(latest_ma200w_d, 2),
            "ma200w_weekly": round_sig(w200_ma, 2),
            "dist_ma200w_pct": round_sig((latest_price / latest_ma200w_d - 1.0) * 100.0, 1) if latest_ma200w_d else None,
            "last_weekly_close_date": last_weekly_date,
            "last_weekly_close": round_sig(last_weekly_close, 2),
            "realized_price": round_sig(latest_rp, 2),
            "dist_realized_price_pct": round_sig((latest_price / latest_rp - 1.0) * 100.0, 1) if latest_rp else None,
            "days_below_rp_total": days_below_rp_total,
            "days_below_rp_consec": days_below_rp_consec,
            "key_level_june_low": KEY_LEVEL_JUNE_LOW,
            "dist_key_level_pct": round_sig((latest_price / KEY_LEVEL_JUNE_LOW - 1.0) * 100.0, 1),
            "prior_bear_ath_days_range": "163–406 天",
            "prior_bear_halving_days_range": "777–912 天",
            "prior_bear_drawdown_range": "-77% 至 -93%",
            "prior_bear_below_rp_min_days": 140,
        },
        "market_alerts": market_alerts,
        "prior_lows": PRIOR_LOWS,
        "indicators": summary_items,
    }
    (DATA_DIR / "summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Write status.json
    sources_status = {
        "coinmetrics": cm_status,
        "alternative_me_fng": fng_status,
        "bgeometrics_reserve_risk": bgeo_status["reserve-risk"],
        "bgeometrics_sopr": bgeo_status["sopr"],
        "bgeometrics_realized_profit": bgeo_status["realized-profit"],
        "bgeometrics_realized_loss": bgeo_status["realized-loss"],
    }
    any_error = any(not st["ok"] for st in sources_status.values())
    all_ok = all(st["ok"] for st in sources_status.values())
    status_obj = {
        "updated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_as_of": latest_date_cm,
        "overall": "healthy" if all_ok else ("degraded" if cm_status["ok"] else "error"),
        "sources": sources_status,
        "missing_indicators": [x["id"] for x in summary_items if x["status"] == "missing"],
    }
    (DATA_DIR / "status.json").write_text(
        json.dumps(status_obj, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(
        f"Done! Met(calibrated)={met_count_cal}/13, Available={avail_count}/13, "
        f"BTC=${latest_price:,.2f} as of {latest_date_cm}, overall={status_obj['overall']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
