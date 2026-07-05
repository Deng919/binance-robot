# 走步样本外验证使用说明

`walk-forward` 用来检查一组参数是不是只在训练区间表现好，还是能迁移到后面的样本外区间。

## 先生成更真实的 replay

推荐先用 `capture-replay` 从 Binance 公共行情生成带逐时间点市场结构指标的 replay：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-replay `
  --config .\config.paper-20usdt-aggressive.yaml `
  --output .\data\replay\latest-5m.json `
  --limit 500
```

指定币种：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-replay `
  --output .\data\replay\doge-bnb-sol-5m.json `
  --symbols DOGEUSDT,BNBUSDT,SOLUSDT `
  --interval 5m `
  --limit 500
```

生成的 replay 会包含：

- `candles`: K 线。
- `metrics_history`: 每个币种按 timestamp 对齐的 `oi_change`、`taker_buy_sell_ratio`、`long_short_ratio`、`funding_rate`。
- `metrics`: 最新一条指标，作为旧 replay 兼容字段。

回放时策略只会使用信号 K 线当时及之前的 `metrics_history`，不会用未来数据。

## 运行 walk-forward

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli walk-forward `
  --config .\config.paper-20usdt-aggressive.yaml `
  --input .\data\replay\latest-5m.json `
  --min-entry-scores 55,58,65,70 `
  --directions AUTO,LONG,SHORT `
  --train-window 240 `
  --test-window 120 `
  --step 120 `
  --min-oos-trades 30
```

## 输出怎么看

- `windows[*].train.best_config`: 每个训练窗口里选出的最优参数。
- `windows[*].test.report`: 该参数在下一段样本外窗口的表现。
- `aggregate`: 所有样本外交易合并后的报告。
- `verdict`:
  - `PASS`: 样本外交易数足够，净收益为正，profit factor 不低于 1，正收益窗口不少于负收益窗口。
  - `FAIL`: 样本数足够，但样本外表现不达标。
  - `INSUFFICIENT_SAMPLE`: 样本外交易数不够，不能下结论。

## 重要限制

Binance 免费公共接口能拉到的历史市场结构指标有限：

- `openInterestHist` 只有最近约 1 个月。
- `takerlongshortRatio` 和 `globalLongShortAccountRatio` 只有最近 30 天。
- 单次历史结构指标请求最多 500 条。

所以当前版本适合做“最近一段时间的真实 replay + 走步验证”。如果要做半年、一年级别的严肃回测，需要长期自己采集这些指标，或接入专业历史数据源。
