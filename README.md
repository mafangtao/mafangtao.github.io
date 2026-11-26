# 市场周期研究笔记 · mafangtao.github.io

部署在 GitHub Pages 的无服务器、多标签自动更新研究看板。

## 当前页面

1. **BTC 熊市指标**（`#btc-bear`）：基于 Galaxy Research 2026-11-25 研报（Table 5: Thirteen Bottom Signals）追踪比特币熊市 13 项底部信号，支持历史时间轴缩放、时间筛选、多指标对比、更新状态与异常提示，以及 50W/200W 均线、已实现价格、$58,525 关键位等补充观察项。

## 自动更新机制

- 数据脚本：`scripts/fetch_data.py`（纯 Python 标准库，无第三方依赖）。
- 免费数据源（无需 API Key）：
  - Coin Metrics Community API v4（T+1 日更）
  - BGeometrics (`bitcoin-data.com/v1`，每日仅调用 4 次，低于 10 次/小时免费限额）
  - Alternative.me Fear & Greed Index（日更）
- 定时任务：`.github/workflows/update-and-deploy.yml` 每日 UTC 02:15 与 14:15 自动拉取最新数据、提交至 `data/` 目录并部署到 GitHub Pages。

## 新增标签页

在 `src/tabs/` 下新增模块并导出 `{ id, label, mount(root, headerMeta) }`，然后在 `src/app.js` 的 `TABS` 数组中注册即可。
