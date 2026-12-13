# 温斯坦阶段分析 (Weinstein Stage Analysis) — TradingView Pine Script v6

[![Pine Script](https://img.shields.io/badge/Pine%20Script-v6-blue.svg)](https://www.tradingview.com/pine-script-docs/)
[![License: MPL 2.0](https://img.shields.io/badge/License-MPL%202.0-brightgreen.svg)](https://opensource.org/licenses/MPL-2.0)

基于斯坦·温斯坦（Stan Weinstein）经典著作《Secrets for Profiting in Bull and Bear Markets》实现的 TradingView 阶段分析指标中文增强版，内置**右上角实时状态面板（Dashboard）**，支持多周期映射、K 线全量染色与阶段切换警报。

![指标预览](./assets/preview.png)

---

## ✨ 核心功能

- **多周期阶段映射**：默认在周线（`W`）计算 30 周期均线与阶段状态，并自动映射至日线或任意低级别图表。
- **实时状态面板（Dashboard）**：在图表右上角动态展示：
  - **当前阶段**：显示阶段编号、中文含义及对应颜色标签。
  - **均线方向**：实时判断阶段周期均线的斜率（向上 ↗ / 向下 ↘ / 走平 →）。
  - **价格偏离度**：计算当前收盘价相对阶段均线的百分比偏离，超出带宽时自动高亮提醒。
- **完整 K 线染色**：使用 `plotcandle()` 覆盖绘制 K 线实体、边框与影线，避免原生红绿边缘透出。
- **内置警报条件**：支持针对进入阶段 1 / 2 / 3 / 4 分别设置 TradingView 实时警报。

---

## 📊 阶段判定逻辑

| 阶段 | 含义 | 判定条件（基于阶段时间周期） | 默认颜色 |
| :--- | :--- | :--- | :--- |
| **阶段 1** | 筑底 / 吸筹 | 在确认的阶段 4 之后，价格不再满足阶段 4 条件，直至突破进入阶段 2 | 浅绿 (`#90EE90`) |
| **阶段 2** | 上涨趋势 | K 线实体完全高于 `均线 + 区间带宽`，且均线斜率向上 | 深绿 (`#008000`) |
| **阶段 3** | 顶部 / 派发 | 在确认的阶段 2 之后，价格不再满足阶段 2 条件，直至跌破进入阶段 4 | 橙色 (`#FFA500`) |
| **阶段 4** | 下跌趋势 | K 线实体完全低于 `均线 - 区间带宽`，且均线斜率向下 | 红色 (`#FF0000`) |

---

## ⚙️ 参数说明

| 分组 | 参数名称 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- |
| **移动平均线** | 阶段时间周期 | `W`（周线） | 计算阶段状态的高级别时间周期 |
| **移动平均线** | 均线周期 | `30` | 移动平均线回溯周期（经典为 30 周） |
| **移动平均线** | 均线类型 | `SMA` | 支持 `SMA` / `EMA` / `WMA` / `RMA` / `VWMA` / `HMA` |
| **移动平均线** | 区间带宽 % | `5.0%` | 围绕均线的确认带宽，用于过滤震荡假突破 |
| **显示设置** | K 线染色 | `开启` | 按当前阶段为 K 线实体、边框及影线着色 |
| **显示设置** | 显示均线 | `开启` | 在主图绘制阶段周期移动平均线 |
| **显示设置** | 显示阶段标签 | `关闭` | 在阶段切换的首根 K 线上方标注文字标签 |
| **显示设置** | 显示状态面板 | `开启` | 在图表右上角显示实时阶段、均线方向与偏离度面板 |

---

## 🚀 安装与使用

1. 打开 [TradingView](https://www.tradingview.com/) 并进入任意图表界面。
2. 点击底部的 **Pine 编辑器（Pine Editor）**。
3. 复制本仓库中 `weinstein-stage-analysis.pine` 的全部代码并粘贴至编辑器。
4. 点击 **保存**，然后点击 **添加到图表**。
5. 如需配置提醒，点击右侧「警报」图标，条件选择 **温斯坦阶段**，即可选择对应阶段的触发事件。

---

## 📚 参考文献与致谢

- Weinstein, S. (1988). *Secrets for Profiting in Bull and Bear Markets*. Dow Jones-Irwin.
- *The Professional Tape Reader* newsletter (1972–2000).
- 原版脚本作者：`© iLanat8` ([joveteo/trading-view-scripts](https://github.com/joveteo/trading-view-scripts/tree/main/Weinstein%20Stage%20Analysis/weinstein-stage-analysis))

## 📄 开源协议

本项目遵循 [Mozilla Public License 2.0 (MPL-2.0)](./LICENSE) 许可协议开源。
