/**
 * Tab 1: BTC 熊市 13 项底部信号研究看板
 */

const CHART_COLORS = [
  "#1e3a5f", // navy
  "#b45309", // amber
  "#146c43", // emerald
  "#8c2d2d", // burgundy
];

const STATUS_LABELS = {
  met: "已达成",
  approaching: "接近阈值",
  not_met: "未达成",
  missing: "数据暂缺",
};

const HASH_STATE_ZH = {
  "Recovery cross": "恢复交叉",
  Capitulating: "矿工投降",
  Normal: "常态",
  Unknown: "暂无",
};

const SOURCE_NAMES_ZH = {
  coinmetrics: "Coin Metrics 链上与行情",
  alternative_me_fng: "Alternative.me 恐慌贪婪",
  bgeometrics_reserve_risk: "BGeometrics Reserve Risk",
  bgeometrics_sopr: "BGeometrics SOPR (T-7)",
  bgeometrics_realized_profit: "BGeometrics 已实现利润",
  bgeometrics_realized_loss: "BGeometrics 已实现亏损",
};

async function fetchJson(path) {
  const res = await fetch(`${path}?v=${Date.now().toString(36).slice(0, 6)}`);
  if (!res.ok) throw new Error(`请求 ${path} 失败 (${res.status})`);
  return res.json();
}

function fmtNum(val, decimals = 2, unit = "") {
  if (val === null || val === undefined || Number.isNaN(val)) return "—";
  if (typeof val === "string") return HASH_STATE_ZH[val] || val;
  const num = Number(val);
  if (Math.abs(num) > 0 && Math.abs(num) < 0.01 && decimals >= 4) {
    return `${num.toExponential(2)}${unit}`;
  }
  return `${num.toFixed(decimals)}${unit}`;
}

function fmtUsd(val) {
  if (val === null || val === undefined) return "—";
  return "$" + Number(val).toLocaleString("en-US", { maximumFractionDigits: 0 });
}

function fmtPct(val, showPlus = true) {
  if (val === null || val === undefined) return "—";
  const n = Number(val);
  const sign = showPlus && n > 0 ? "+" : "";
  return `${sign}${n.toFixed(1)}%`;
}

function fmtBeijingTime(isoStr) {
  if (!isoStr) return "—";
  try {
    const d = new Date(isoStr);
    return d.toLocaleString("zh-CN", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }) + " (UTC+8)";
  } catch {
    return isoStr;
  }
}

function buildSparklineSvg(points, threshold, status) {
  if (!points || points.length < 2) {
    return `<svg class="card-spark" viewBox="0 0 118 36"><text x="59" y="21" text-anchor="middle" fill="#8a847b" font-size="10">暂无走势</text></svg>`;
  }
  const vals = points.map((p) => p[1]).filter((v) => typeof v === "number" && Number.isFinite(v));
  if (vals.length < 2) return "";
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (typeof threshold === "number" && Number.isFinite(threshold)) {
    minV = Math.min(minV, threshold);
    maxV = Math.max(maxV, threshold);
  }
  const span = maxV - minV || 1;
  const padY = 4;
  const h = 36 - padY * 2;
  const w = 118;
  const toX = (i) => (i / (points.length - 1)) * w;
  const toY = (v) => padY + h - ((v - minV) / span) * h;

  const dAttr = points
    .map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p[1]).toFixed(1)}`)
    .join(" ");

  const stroke =
    status === "met" ? "#146c43" : status === "approaching" ? "#a15c07" : "#1e3a5f";

  let threshLine = "";
  if (typeof threshold === "number" && Number.isFinite(threshold)) {
    const ty = toY(threshold).toFixed(1);
    threshLine = `<line x1="0" y1="${ty}" x2="${w}" y2="${ty}" stroke="#b91c1c" stroke-width="1" stroke-dasharray="2.5,2.5" opacity="0.65" />`;
  }

  return `<svg class="card-spark" viewBox="0 0 ${w} 36" preserveAspectRatio="none">
    ${threshLine}
    <path d="${dAttr}" fill="none" stroke="${stroke}" stroke-width="1.6" stroke-linejoin="round" />
  </svg>`;
}

export const btcBearTab = {
  id: "btc-bear",
  label: "BTC 熊市指标",

  async mount(root, headerMeta) {
    const [summary, status, btcPriceData, signalsCountData] = await Promise.all([
      fetchJson("data/summary.json"),
      fetchJson("data/status.json"),
      fetchJson("data/btc_price.json"),
      fetchJson("data/signals_count.json"),
    ]);

    const indicatorCache = new Map();
    async function loadIndicatorSeries(id) {
      if (indicatorCache.has(id)) return indicatorCache.get(id);
      const data = await fetchJson(`data/indicators/${id}.json`);
      indicatorCache.set(id, data);
      return data;
    }

    // State
    const state = {
      selectedIds: ["mvrv"],
      compareMode: "raw", // "raw" | "normalized"
      overlayBtc: true,
      rangePreset: "4y", // "6m" | "1y" | "2y" | "4y" | "all" | "2015" | "2018" | "2022" | "current" | "custom"
      customStart: "",
      customEnd: "",
      filterCategory: "全部",
      filterStatus: "全部",
      drawerOpen: false,
    };

    // Header meta (health indicator + update time)
    const overallMap = {
      healthy: { cls: "healthy", text: "全部数据源正常" },
      degraded: { cls: "degraded", text: "部分数据源降级" },
      error: { cls: "error", text: "数据源异常" },
    };
    const ovHealth = overallMap[status.overall] || overallMap.degraded;

    headerMeta.innerHTML = `
      <span>数据截至 <strong class="mono">${summary.data_as_of}</strong></span>
      <button class="health-pill" id="health-toggle-btn" type="button" title="点击查看各数据源更新状态">
        <span class="dot ${ovHealth.cls}"></span>
        <span>${ovHealth.text}</span>
      </button>
    `;

    // Render static skeleton
    const ov = summary.overview;
    const sp = summary.supplementary;

    // Collect alerts (market + source failures)
    const alerts = [...(summary.market_alerts || [])];
    for (const [key, src] of Object.entries(status.sources || {})) {
      if (!src.ok) {
        const label = SOURCE_NAMES_ZH[key] || key;
        alerts.push({
          severity: src.used_cache ? "warn" : "error",
          message: src.used_cache
            ? `${label} 本次拉取失败，已自动回退至上次缓存数据（截至 ${src.latest_date || "未知"}）。`
            : `${label} 抓取失败且无历史缓存，相关指标暂时显示“数据暂缺”。`,
        });
      }
    }

    const categories = ["全部", ...Array.from(new Set(summary.indicators.map((i) => i.category)))];

    root.innerHTML = `
      <section class="report-hero">
        <div class="report-kicker">Galaxy Research 底部框架追踪 · 自动更新</div>
        <h1 class="report-title">比特币熊市 13 项底部信号监测看板</h1>
        <p class="report-lead">
          参照 Galaxy Research 2026 年 11 月 25 日研报（Table 5: Thirteen Bottom Signals），
          从链上估值、价格趋势、抛压出清、矿工周期、市场情绪与周期时间六个维度每日自动追踪。
          每项指标同时展示 <strong>Galaxy 原阈值</strong> 与 <strong>按 Galaxy 方法基于本站免费源重新标定的阈值</strong>。
        </p>
      </section>

      <section class="status-drawer hidden" id="status-drawer">
        <div class="status-drawer-head">
          <div>
            <strong>数据源健康与更新日志</strong>
            <span style="margin-left:10px;font-size:12px;color:var(--text-muted)">
              最近运行：${fmtBeijingTime(status.updated_at)}
            </span>
          </div>
          <button class="pill-btn" id="close-drawer-btn" type="button">收起</button>
        </div>
        <div class="status-grid">
          ${Object.entries(status.sources || {})
            .map(([k, s]) => {
              const cls = s.ok ? "healthy" : s.used_cache ? "degraded" : "error";
              const stText = s.ok ? "正常" : s.used_cache ? "缓存回退" : "失败";
              return `
                <div class="source-item">
                  <div class="source-item-top">
                    <span>${SOURCE_NAMES_ZH[k] || k}</span>
                    <span><span class="dot ${cls}"></span> ${stText}</span>
                  </div>
                  <div class="mono" style="color:var(--text-secondary)">最新日期：${s.latest_date || "—"}</div>
                  <div style="color:var(--text-muted)">历史点数：${s.count || 0}${s.error ? ` · ${s.error.slice(0, 60)}` : ""}</div>
                </div>
              `;
            })
            .join("")}
        </div>
      </section>

      ${
        alerts.length
          ? `<section class="alerts-stack">
              ${alerts
                .map(
                  (a) =>
                    `<div class="alert-banner ${a.severity || "info"}">
                      <strong>${a.severity === "error" ? "警示" : "提示"}</strong>
                      <span>${a.message}</span>
                    </div>`
                )
                .join("")}
            </section>`
          : ""
      }

      <section class="overview-grid">
        <div class="kpi-card primary">
          <div class="kpi-label">当前已达成底部信号（校准口径）</div>
          <div class="kpi-value">${ov.met_count_calibrated} <span class="denom">/ ${ov.total_signals}</span></div>
          <div class="kpi-sub">
            Galaxy 原阈值直接口径：${ov.met_count_galaxy_direct} 项 · 本轮熊市曾触及：${ov.ever_met_this_bear} 项
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">BTC 最新日收盘价</div>
          <div class="kpi-value">${fmtUsd(ov.btc_price)}</div>
          <div class="kpi-sub">ATH ${fmtUsd(ov.ath_price)}（${ov.ath_date}）</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">距历史高点回撤</div>
          <div class="kpi-value">${fmtPct(ov.drawdown_pct, false)}</div>
          <div class="kpi-sub">历史熊市回撤：${sp.prior_bear_drawdown_range}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">距历史高点时间</div>
          <div class="kpi-value">${ov.days_since_ath} <span class="denom">天</span></div>
          <div class="kpi-sub">约 ${ov.months_since_ath} 个月 · 历史见底 ${sp.prior_bear_ath_days_range}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">距最近一次减半</div>
          <div class="kpi-value">${ov.days_since_halving} <span class="denom">天</span></div>
          <div class="kpi-sub">减半日 ${ov.halving_date} · 历史见底 ${sp.prior_bear_halving_days_range}</div>
        </div>
      </section>

      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">核心结构观察位（补充参考）</h2>
          <p class="section-desc">不计入 13 项总分，但为 Galaxy 研报判断“时间偏晚、深度偏浅”的关键锚点</p>
        </div>
        <div class="supp-grid">
          <div class="supp-card">
            <div class="supp-title">
              <span>50 周均线（熊市上沿）</span>
              <span class="badge ${sp.dist_ma50w_pct < 0 ? "not_met" : "met"}">${fmtPct(sp.dist_ma50w_pct)}</span>
            </div>
            <div class="supp-val">${fmtUsd(sp.ma50w_daily)}</div>
            <div class="supp-detail">日线 350D 口径 · 周收盘 50W 均线：${fmtUsd(sp.ma50w_weekly)}</div>
          </div>

          <div class="supp-card">
            <div class="supp-title">
              <span>200 周均线（熊市下沿）</span>
              <span class="badge ${sp.dist_ma200w_pct <= 0 ? "met" : "not_met"}">${fmtPct(sp.dist_ma200w_pct)}</span>
            </div>
            <div class="supp-val">${fmtUsd(sp.ma200w_daily)}</div>
            <div class="supp-detail">日线 1400D 口径 · 周收盘 200W 均线：${fmtUsd(sp.ma200w_weekly)}（最新周收 ${sp.last_weekly_close_date || "—"}）</div>
          </div>

          <div class="supp-card">
            <div class="supp-title">
              <span>已实现价格（全网平均成本）</span>
              <span class="badge ${sp.dist_realized_price_pct <= 0 ? "met" : "not_met"}">${fmtPct(sp.dist_realized_price_pct)}</span>
            </div>
            <div class="supp-val">${fmtUsd(sp.realized_price)}</div>
            <div class="supp-detail">本轮位于其下方：<strong>${sp.days_below_rp_total} 天</strong>（连续 ${sp.days_below_rp_consec} 天；历史熊市至少 ${sp.prior_bear_below_rp_min_days} 天）</div>
          </div>

          <div class="supp-card">
            <div class="supp-title">
              <span>6/30 收盘低点防线</span>
              <span class="badge ${sp.dist_key_level_pct < 0 ? "not_met" : sp.dist_key_level_pct < 6 ? "approaching" : "info"}">${fmtPct(sp.dist_key_level_pct)}</span>
            </div>
            <div class="supp-val">${fmtUsd(sp.key_level_june_low)}</div>
            <div class="supp-detail">Galaxy 警示：若日收盘有效跌破该价位，历史上往往走向显著更低底部</div>
          </div>
        </div>
      </section>

      <section class="section-block" id="main-chart-section">
        <div class="section-head">
          <h2 class="section-title">历史时间轴与多指标对比</h2>
          <p class="section-desc">支持单指标阈值分析或最多 4 项指标同图对比；拖动底部时间轴可缩放任意历史区间</p>
        </div>

        <div class="chart-panel">
          <div class="chart-toolbar">
            <div class="btn-group" id="range-presets">
              <button class="pill-btn" data-range="6m" type="button">近 6 月</button>
              <button class="pill-btn" data-range="1y" type="button">1 年</button>
              <button class="pill-btn" data-range="2y" type="button">2 年</button>
              <button class="pill-btn active" data-range="4y" type="button">4 年</button>
              <button class="pill-btn" data-range="all" type="button">全部历史</button>
              <button class="pill-btn" data-range="2015" type="button">2015 底</button>
              <button class="pill-btn" data-range="2018" type="button">2018 底</button>
              <button class="pill-btn" data-range="2022" type="button">2022 底</button>
              <button class="pill-btn" data-range="current" type="button">本轮熊市</button>
            </div>

            <div class="date-inputs">
              <input type="date" id="date-start" aria-label="开始日期" />
              <span>至</span>
              <input type="date" id="date-end" aria-label="结束日期" />
            </div>

            <div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap">
              <div class="btn-group" id="mode-group">
                <button class="pill-btn active" data-mode="raw" type="button">原始数值</button>
                <button class="pill-btn" data-mode="normalized" type="button">标准化对比 (0–100)</button>
              </div>
              <label class="toggle-label">
                <input type="checkbox" id="overlay-btc-cb" checked />
                <span>叠加 BTC 价格（对数）</span>
              </label>
            </div>
          </div>

          <div class="indicator-chips" id="indicator-chips"></div>
          <div id="main-chart" class="chart-canvas"></div>
          <div class="chart-footnote" id="main-chart-footnote"></div>
        </div>
      </section>

      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">13 项底部信号明细卡片</h2>
          <p class="section-desc">点击卡片可在上方主图切换查看；勾选“加入对比”可最多叠加 4 项指标</p>
        </div>

        <div class="cards-controls">
          <div class="btn-group" id="cat-filter">
            ${categories
              .map(
                (c) =>
                  `<button class="pill-btn ${c === "全部" ? "active" : ""}" data-cat="${c}" type="button">${c}</button>`
              )
              .join("")}
          </div>
          <div class="btn-group" id="status-filter">
            <button class="pill-btn active" data-st="全部" type="button">全部状态</button>
            <button class="pill-btn" data-st="met" type="button">已达成</button>
            <button class="pill-btn" data-st="approaching" type="button">接近阈值</button>
            <button class="pill-btn" data-st="not_met" type="button">未达成</button>
          </div>
        </div>

        <div class="cards-grid" id="cards-grid"></div>
      </section>

      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">历史底部信号达成数走势（0–13）</h2>
          <p class="section-desc">统计每日同时满足校准阈值的指标总数，并与 BTC 对数价格对照</p>
        </div>
        <div class="chart-panel">
          <div id="count-chart" class="chart-canvas-sm"></div>
        </div>
      </section>

      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title">指标口径、数据源与 Galaxy Table 5 对照表</h2>
          <p class="section-desc">说明每项指标的计算口径、更新频率、历史底部极值以及与 Galaxy 原表的差异</p>
        </div>
        <div class="table-wrap">
          <table class="ref-table">
            <thead>
              <tr>
                <th>#</th>
                <th>指标名称</th>
                <th>定义与计算口径</th>
                <th>数据源 / 频率</th>
                <th class="num">Galaxy 原阈值</th>
                <th class="num">本站校准阈值</th>
                <th class="num">2015 / 2018 / 2022<br/>(Galaxy 原表)</th>
                <th class="num">最新值</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              ${summary.indicators
                .map((ind) => {
                  const pl = ind.prior_lows_galaxy || {};
                  const lowsStr = `${pl["2015"] ?? "—"} / ${pl["2018"] ?? "—"} / ${pl["2022"] ?? "—"}`;
                  const calStr =
                    ind.direction === "cross"
                      ? "恢复交叉"
                      : `${ind.direction === "gte" ? "≥" : "≤"} ${fmtNum(ind.calibrated_threshold, ind.decimals, ind.unit)}`;
                  return `
                    <tr>
                      <td class="mono">${ind.order}</td>
                      <td>
                        <strong>${ind.name}</strong><br/>
                        <span style="font-size:11px;color:var(--text-muted)">${ind.en_name}</span>
                      </td>
                      <td style="max-width:300px">
                        ${ind.definition}<br/>
                        <code style="font-size:11px;color:var(--text-secondary)">${ind.formula}</code>
                      </td>
                      <td>
                        ${ind.source}<br/>
                        <span style="font-size:11px;color:var(--text-muted)">${ind.frequency}</span>
                      </td>
                      <td class="num">${ind.galaxy_threshold_label}</td>
                      <td class="num">${calStr}</td>
                      <td class="num">${lowsStr}</td>
                      <td class="num">
                        <strong>${fmtNum(ind.display_value, ind.decimals, ind.unit)}</strong><br/>
                        <span style="font-size:11px;color:var(--text-muted)">${ind.latest_date || "—"}</span>
                      </td>
                      <td><span class="badge ${ind.status}">${STATUS_LABELS[ind.status]}</span></td>
                    </tr>
                  `;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      </section>
    `;

    // Wire up status drawer
    const drawer = root.querySelector("#status-drawer");
    document.getElementById("health-toggle-btn").addEventListener("click", () => {
      state.drawerOpen = !state.drawerOpen;
      drawer.classList.toggle("hidden", !state.drawerOpen);
    });
    root.querySelector("#close-drawer-btn").addEventListener("click", () => {
      state.drawerOpen = false;
      drawer.classList.add("hidden");
    });

    // Wait for ECharts to be ready
    const waitForEcharts = () =>
      new Promise((resolve) => {
        if (window.echarts) return resolve(window.echarts);
        const iv = setInterval(() => {
          if (window.echarts) {
            clearInterval(iv);
            resolve(window.echarts);
          }
        }, 50);
      });

    const echarts = await waitForEcharts();
    const mainChart = echarts.init(root.querySelector("#main-chart"));
    const countChart = echarts.init(root.querySelector("#count-chart"));

    // Helper: compute date window from preset
    const latestDate = summary.data_as_of;
    function getDateRange() {
      const endD = new Date(latestDate + "T00:00:00Z");
      const shiftDays = (days) => {
        const d = new Date(endD.getTime() - days * 86400000);
        return d.toISOString().slice(0, 10);
      };
      switch (state.rangePreset) {
        case "6m": return [shiftDays(183), latestDate];
        case "1y": return [shiftDays(365), latestDate];
        case "2y": return [shiftDays(730), latestDate];
        case "4y": return [shiftDays(1461), latestDate];
        case "2015": return ["2014-01-01", "2016-01-01"];
        case "2018": return ["2017-12-01", "2019-12-01"];
        case "2022": return ["2021-11-01", "2023-11-01"];
        case "current": return [summary.overview.ath_date, latestDate];
        case "custom": return [state.customStart || "2014-01-01", state.customEnd || latestDate];
        default: return ["2011-01-01", latestDate];
      }
    }

    function renderChips() {
      const chipsEl = root.querySelector("#indicator-chips");
      chipsEl.innerHTML = summary.indicators
        .map((ind) => {
          const idx = state.selectedIds.indexOf(ind.id);
          const isSel = idx >= 0;
          const isMissing = ind.status === "missing";
          const color = isSel ? CHART_COLORS[idx % CHART_COLORS.length] : "";
          return `<button type="button" class="ind-chip ${isSel ? "selected" : ""} ${isMissing ? "disabled" : ""}"
            data-id="${ind.id}" ${isMissing ? "disabled" : ""}
            style="${isSel ? `background:${color};border-color:${color}` : ""}">
            ${isSel ? `<span class="chip-dot" style="background:#fff"></span>` : ""}
            <span>${ind.order}. ${ind.name}</span>
          </button>`;
        })
        .join("");

      chipsEl.querySelectorAll(".ind-chip:not(.disabled)").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.dataset.id;
          const idx = state.selectedIds.indexOf(id);
          if (idx >= 0) {
            if (state.selectedIds.length > 1) {
              state.selectedIds.splice(idx, 1);
            }
          } else {
            if (state.selectedIds.length >= 4) {
              state.selectedIds.shift();
            }
            state.selectedIds.push(id);
          }
          renderChips();
          renderCards();
          updateMainChart();
        });
      });
    }

    function renderCards() {
      const grid = root.querySelector("#cards-grid");
      const filtered = summary.indicators.filter((ind) => {
        if (state.filterCategory !== "全部" && ind.category !== state.filterCategory) return false;
        if (state.filterStatus !== "全部" && ind.status !== state.filterStatus) return false;
        return true;
      });

      grid.innerHTML = filtered
        .map((ind) => {
          const isSel = state.selectedIds.includes(ind.id);
          const calLabel =
            ind.direction === "cross"
              ? "恢复交叉"
              : `${ind.direction === "gte" ? "≥" : "≤"} ${fmtNum(ind.calibrated_threshold, ind.decimals, ind.unit)}`;
          const galMetText =
            ind.met_galaxy === null
              ? "尺度不同"
              : ind.met_galaxy
              ? "已达成"
              : "未达成";
          const warnTags = (ind.anomalies || [])
            .map((a) => {
              if (a.type === "proxy") {
                return `<span class="badge info" title="${a.message}">${ind.id === "sopr_30d" ? "T-7 延迟" : "口径替代"}</span>`;
              }
              if (a.type === "stale") {
                return `<span class="badge warn" title="${a.message}">数据滞后</span>`;
              }
              if (a.type === "missing" || a.type === "range") {
                return `<span class="badge not_met" title="${a.message}">${a.type === "missing" ? "暂缺" : "异常"}</span>`;
              }
              return "";
            })
            .join("");

          return `
            <article class="ind-card ${isSel ? "selected" : ""}" data-id="${ind.id}">
              <div class="card-top">
                <div>
                  <div class="card-name"><span class="card-num">#${String(ind.order).padStart(2, "0")}</span>${ind.name}</div>
                  <div class="card-cat">${ind.category} · ${ind.source}</div>
                </div>
                <span class="badge ${ind.status}">${STATUS_LABELS[ind.status]}</span>
              </div>

              <div class="card-value-row">
                <div>
                  <div class="card-main-val">${fmtNum(ind.display_value, ind.decimals, ind.unit)}</div>
                  <div style="font-size:11.5px;color:var(--text-muted);margin-top:2px">
                    截至 ${ind.latest_date || "—"}
                    ${ind.distance_pct !== null ? ` · 距阈值 ${fmtPct(ind.distance_pct)}` : ""}
                  </div>
                </div>
                ${buildSparklineSvg(ind.sparkline, ind.calibrated_threshold, ind.status)}
              </div>

              <div class="card-thresholds">
                <div class="thresh-row">
                  <span class="thresh-label">本站校准阈值</span>
                  <span class="mono"><strong>${calLabel}</strong>（${STATUS_LABELS[ind.status]}）</span>
                </div>
                <div class="thresh-row">
                  <span class="thresh-label">Galaxy 原阈值</span>
                  <span class="mono">${ind.galaxy_threshold_label}（${galMetText}）</span>
                </div>
              </div>

              <div class="card-meta">
                <span>本轮最近达成：${ind.last_reached_this_bear || "尚未触及"}</span>
                <div class="card-tags">
                  ${warnTags}
                  <span class="compare-check">${isSel ? "✓ 图表已选" : "+ 对比"}</span>
                </div>
              </div>
            </article>
          `;
        })
        .join("");

      grid.querySelectorAll(".ind-card").forEach((card) => {
        card.addEventListener("click", () => {
          const id = card.dataset.id;
          const ind = summary.indicators.find((x) => x.id === id);
          if (!ind || ind.status === "missing") return;
          if (!state.selectedIds.includes(id)) {
            state.selectedIds = [id];
          }
          renderChips();
          renderCards();
          updateMainChart();
          root.querySelector("#main-chart-section").scrollIntoView({ behavior: "smooth", block: "start" });
        });
      });
    }

    // Build BTC price map for quick alignment
    const btcMap = new Map(btcPriceData.series.map((r) => [r[0], r[1]]));

    async function updateMainChart() {
      const [startStr, endStr] = getDateRange();
      root.querySelector("#date-start").value = startStr;
      root.querySelector("#date-end").value = endStr;

      const loaded = await Promise.all(state.selectedIds.map((id) => loadIndicatorSeries(id)));
      const validLoaded = loaded.filter((d) => d && d.series && d.series.length > 0);
      if (!validLoaded.length) return;

      // Union of dates within [startStr, endStr]
      const dateSet = new Set();
      validLoaded.forEach((d) => {
        d.series.forEach(([dt]) => {
          if (dt >= startStr && dt <= endStr) dateSet.add(dt);
        });
      });
      const xDates = Array.from(dateSet).sort();

      const isSingle = validLoaded.length === 1;
      const useNorm = state.compareMode === "normalized" && !isSingle;

      const yAxes = [];
      const series = [];

      if (useNorm) {
        yAxes.push({
          type: "value",
          name: "区间标准化 (0–100)",
          min: 0,
          max: 100,
          splitLine: { lineStyle: { color: "#ece9e2" } },
          axisLabel: { fontFamily: "JetBrains Mono", fontSize: 11, color: "#6e6961" },
        });
      } else {
        validLoaded.forEach((ind, idx) => {
          yAxes.push({
            type: "value",
            name: idx === 0 ? `${ind.name}${ind.unit ? ` (${ind.unit})` : ""}` : "",
            position: idx === 0 ? "left" : "right",
            offset: idx > 1 ? (idx - 1) * 52 : 0,
            scale: true,
            splitLine: { show: idx === 0, lineStyle: { color: "#ece9e2" } },
            axisLine: { show: idx > 0, lineStyle: { color: CHART_COLORS[idx % CHART_COLORS.length] } },
            axisLabel: {
              fontFamily: "JetBrains Mono",
              fontSize: 11,
              color: idx === 0 ? "#6e6961" : CHART_COLORS[idx % CHART_COLORS.length],
            },
          });
        });
      }

      // Optional BTC log price axis
      let btcAxisIndex = -1;
      if (state.overlayBtc) {
        btcAxisIndex = yAxes.length;
        yAxes.push({
          type: "log",
          name: "BTC ($)",
          position: "right",
          offset: !useNorm && validLoaded.length > 1 ? (validLoaded.length - 1) * 52 : 0,
          splitLine: { show: false },
          axisLabel: {
            fontFamily: "JetBrains Mono",
            fontSize: 11,
            color: "#9a948a",
            formatter: (v) => (v >= 1000 ? `$${(v / 1000).toFixed(0)}k` : `$${v}`),
          },
        });
      }

      validLoaded.forEach((ind, idx) => {
        const map = new Map(ind.series);
        let rawVals = xDates.map((dt) => (map.has(dt) ? map.get(dt) : null));
        let plotVals = rawVals;

        if (useNorm) {
          const finite = rawVals.filter((v) => v !== null && Number.isFinite(v));
          const lo = Math.min(...finite);
          const hi = Math.max(...finite);
          const span = hi - lo || 1;
          plotVals = rawVals.map((v) => (v === null ? null : Number((((v - lo) / span) * 100).toFixed(2))));
        }

        const color = CHART_COLORS[idx % CHART_COLORS.length];
        const sObj = {
          name: ind.name,
          type: "line",
          yAxisIndex: useNorm ? 0 : idx,
          data: plotVals,
          showSymbol: false,
          smooth: false,
          lineStyle: { width: 2, color },
          itemStyle: { color },
        };

        // For single indicator in raw mode, draw threshold line + shaded bottom zone + prior lows
        if (isSingle && !useNorm) {
          const markLines = [];
          const markAreas = [];
          const cal = ind.calibrated_threshold;
          const gal = ind.galaxy_threshold;

          if (typeof cal === "number" && Number.isFinite(cal)) {
            markLines.push({
              yAxis: cal,
              name: "校准阈值",
              lineStyle: { color: "#146c43", type: "dashed", width: 1.5 },
              label: {
                formatter: `校准阈值: ${fmtNum(cal, ind.decimals, ind.unit)}`,
                position: "insideEndTop",
                color: "#146c43",
                fontFamily: "JetBrains Mono",
                fontSize: 11,
              },
            });
            const finite = rawVals.filter((v) => v !== null);
            const dataMin = Math.min(...finite, cal);
            const dataMax = Math.max(...finite, cal);
            if (ind.direction === "lte") {
              markAreas.push([{ yAxis: dataMin - Math.abs(dataMax - dataMin) * 0.05 }, { yAxis: cal }]);
            } else if (ind.direction === "gte") {
              markAreas.push([{ yAxis: cal }, { yAxis: dataMax + Math.abs(dataMax - dataMin) * 0.05 }]);
            }
          }

          if (!ind.is_proxy && typeof gal === "number" && Number.isFinite(gal) && Math.abs(gal - cal) > 1e-6) {
            markLines.push({
              yAxis: gal,
              name: "Galaxy 原阈值",
              lineStyle: { color: "#b45309", type: "dotted", width: 1.4 },
              label: {
                formatter: `Galaxy: ${fmtNum(gal, ind.decimals, ind.unit)}`,
                position: "insideStartBottom",
                color: "#b45309",
                fontFamily: "JetBrains Mono",
                fontSize: 11,
              },
            });
          }

          // Prior bear low vertical lines
          summary.prior_lows.forEach((lo) => {
            if (lo.date >= startStr && lo.date <= endStr) {
              markLines.push({
                xAxis: lo.date,
                lineStyle: { color: "#8c2d2d", type: "dashed", width: 1, opacity: 0.55 },
                label: {
                  formatter: lo.label,
                  position: "insideEndTop",
                  color: "#8c2d2d",
                  fontSize: 10.5,
                },
              });
            }
          });

          sObj.markLine = { symbol: "none", silent: true, data: markLines };
          if (markAreas.length) {
            sObj.markArea = {
              silent: true,
              itemStyle: { color: "rgba(20, 108, 67, 0.07)" },
              data: markAreas,
            };
          }
        }

        series.push(sObj);
      });

      if (state.overlayBtc) {
        series.push({
          name: "BTC 收盘价 ($)",
          type: "line",
          yAxisIndex: btcAxisIndex,
          data: xDates.map((dt) => (btcMap.has(dt) ? btcMap.get(dt) : null)),
          showSymbol: false,
          lineStyle: { width: 1.3, color: "#9a948a", type: "dashed" },
          itemStyle: { color: "#9a948a" },
          z: 1,
        });
      }

      mainChart.setOption(
        {
          animationDuration: 300,
          tooltip: {
            trigger: "axis",
            backgroundColor: "rgba(255,255,255,0.97)",
            borderColor: "#d8d4cb",
            textStyle: { color: "#1a1917", fontSize: 12, fontFamily: "JetBrains Mono" },
          },
          legend: {
            top: 0,
            left: 0,
            textStyle: { color: "#5c5852", fontSize: 12 },
          },
          grid: {
            left: 58,
            right: state.overlayBtc || (!useNorm && validLoaded.length > 1) ? 68 : 24,
            top: 40,
            bottom: 64,
          },
          xAxis: {
            type: "category",
            data: xDates,
            boundaryGap: false,
            axisLine: { lineStyle: { color: "#cfc9be" } },
            axisLabel: { fontFamily: "JetBrains Mono", fontSize: 11, color: "#6e6961" },
          },
          yAxis: yAxes,
          dataZoom: [
            { type: "inside", start: 0, end: 100 },
            {
              type: "slider",
              height: 24,
              bottom: 10,
              borderColor: "#e4e0d8",
              fillerColor: "rgba(30, 58, 95, 0.10)",
              handleStyle: { color: "#1e3a5f" },
            },
          ],
          series,
        },
        true
      );

      const foot = root.querySelector("#main-chart-footnote");
      if (isSingle) {
        const ind = validLoaded[0];
        foot.innerHTML = `
          <span>当前查看：<strong>${ind.name}</strong> · 绿色阴影为历史底部信号触发区；红色虚线标注 2015 / 2018 / 2022 熊市底部日</span>
          <span>支持鼠标滚轮缩放或拖动底部时间轴</span>
        `;
      } else {
        foot.innerHTML = `
          <span>多指标对比模式（已选 ${validLoaded.length} 项）：可切换“标准化对比 (0–100)”消除量纲差异</span>
          <span>取消选中至 1 项可显示阈值阴影区间</span>
        `;
      }
    }

    // Render 0-13 Signals Count Chart
    function renderCountChart() {
      const dates = signalsCountData.series.map((r) => r[0]);
      const counts = signalsCountData.series.map((r) => r[1]);
      const btcVals = dates.map((d) => btcMap.get(d) || null);

      countChart.setOption({
        animationDuration: 300,
        tooltip: {
          trigger: "axis",
          backgroundColor: "rgba(255,255,255,0.97)",
          borderColor: "#d8d4cb",
          textStyle: { color: "#1a1917", fontSize: 12, fontFamily: "JetBrains Mono" },
        },
        legend: { top: 0, left: 0, textStyle: { color: "#5c5852", fontSize: 12 } },
        grid: { left: 48, right: 62, top: 36, bottom: 56 },
        xAxis: {
          type: "category",
          data: dates,
          boundaryGap: false,
          axisLabel: { fontFamily: "JetBrains Mono", fontSize: 11, color: "#6e6961" },
        },
        yAxis: [
          {
            type: "value",
            name: "达成数",
            min: 0,
            max: 13,
            interval: 3,
            splitLine: { lineStyle: { color: "#ece9e2" } },
            axisLabel: { fontFamily: "JetBrains Mono", fontSize: 11, color: "#6e6961" },
          },
          {
            type: "log",
            name: "BTC ($)",
            position: "right",
            splitLine: { show: false },
            axisLabel: {
              fontFamily: "JetBrains Mono",
              fontSize: 11,
              color: "#9a948a",
              formatter: (v) => (v >= 1000 ? `$${(v / 1000).toFixed(0)}k` : `$${v}`),
            },
          },
        ],
        dataZoom: [
          { type: "inside", start: 40, end: 100 },
          { type: "slider", height: 22, bottom: 8, borderColor: "#e4e0d8", fillerColor: "rgba(20,108,67,0.12)" },
        ],
        series: [
          {
            name: "已达成信号数 (0–13)",
            type: "line",
            yAxisIndex: 0,
            data: counts,
            showSymbol: false,
            step: "end",
            lineStyle: { width: 1.8, color: "#146c43" },
            itemStyle: { color: "#146c43" },
            areaStyle: { color: "rgba(20, 108, 67, 0.14)" },
          },
          {
            name: "BTC 收盘价 ($)",
            type: "line",
            yAxisIndex: 1,
            data: btcVals,
            showSymbol: false,
            lineStyle: { width: 1.3, color: "#9a948a", type: "dashed" },
            itemStyle: { color: "#9a948a" },
          },
        ],
      });
    }

    // Bind toolbar controls
    root.querySelectorAll("#range-presets .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        root.querySelectorAll("#range-presets .pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.rangePreset = btn.dataset.range;
        updateMainChart();
      });
    });

    const onCustomDate = () => {
      state.customStart = root.querySelector("#date-start").value;
      state.customEnd = root.querySelector("#date-end").value;
      state.rangePreset = "custom";
      root.querySelectorAll("#range-presets .pill-btn").forEach((b) => b.classList.remove("active"));
      updateMainChart();
    };
    root.querySelector("#date-start").addEventListener("change", onCustomDate);
    root.querySelector("#date-end").addEventListener("change", onCustomDate);

    root.querySelectorAll("#mode-group .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        root.querySelectorAll("#mode-group .pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.compareMode = btn.dataset.mode;
        updateMainChart();
      });
    });

    root.querySelector("#overlay-btc-cb").addEventListener("change", (e) => {
      state.overlayBtc = e.target.checked;
      updateMainChart();
    });

    root.querySelectorAll("#cat-filter .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        root.querySelectorAll("#cat-filter .pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.filterCategory = btn.dataset.cat;
        renderCards();
      });
    });

    root.querySelectorAll("#status-filter .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        root.querySelectorAll("#status-filter .pill-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.filterStatus = btn.dataset.st;
        renderCards();
      });
    });

    // Initial render
    renderChips();
    renderCards();
    await updateMainChart();
    renderCountChart();

    const onResize = () => {
      mainChart.resize();
      countChart.resize();
    };
    window.addEventListener("resize", onResize);

    return () => {
      window.removeEventListener("resize", onResize);
      mainChart.dispose();
      countChart.dispose();
    };
  },
};
