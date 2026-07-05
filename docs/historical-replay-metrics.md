# 历史市场结构指标 replay

这个功能解决的问题：以前 replay 里的 `metrics` 是整段回放共用的一份静态快照，回测会不够真实。现在可以把每个币种、每个时间点的市场结构指标写进 `metrics_history`。

## 采集命令

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-replay `
  --config .\config.paper-20usdt-aggressive.yaml `
  --output .\data\replay\latest-5m.json `
  --limit 500
```

常用参数：

- `--symbols DOGEUSDT,BNBUSDT,SOLUSDT`: 手动指定币种。不传时按配置里的成交额和候选数量自动筛选。
- `--interval 5m`: K 线和结构指标周期。
- `--limit 500`: K 线数量。结构指标受 Binance 限制，单次最多 500 条。
- `--no-metrics`: 只采集 K 线，不采集历史结构指标。

## replay 格式

```json
{
  "interval": "5m",
  "symbols": ["DOGEUSDT"],
  "candles": {
    "DOGEUSDT": [
      [1000, 1.0, 1.1, 0.9, 1.0, 100.0]
    ]
  },
  "metrics_history": {
    "DOGEUSDT": [
      {
        "timestamp": 1000,
        "oi_change": 0.03,
        "taker_buy_sell_ratio": 1.8,
        "long_short_ratio": 1.2,
        "funding_rate": 0.0001
      }
    ]
  }
}
```

`replay-strategy` 和 `walk-forward` 会在每一步选择 `timestamp <= 当前信号 K 线 open_time` 的最新一条指标，避免未来函数。

## 数据来源

使用 Binance USD-M Futures 公共接口，不需要 API Key：

- K 线：`/fapi/v1/klines`
- 持仓量历史：`/futures/data/openInterestHist`
- 主动买卖量：`/futures/data/takerlongshortRatio`
- 全市场多空账户比：`/futures/data/globalLongShortAccountRatio`
- 资金费率历史：`/fapi/v1/fundingRate`

官方文档限制里，结构指标一般只保留最近 30 天到 1 个月。更长周期回测需要自己持续采集，或使用专业历史数据源。
