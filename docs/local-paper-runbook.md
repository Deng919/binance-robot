# 本地模拟盘运行说明

## 安全边界

- 当前版本只使用币安 USD-M 合约公开行情接口。
- 不读取 API Key，不做签名请求，不调用账户、下单、调杠杆接口。
- 所有开仓、平仓、手续费、滑点、保证金、浮动盈亏都只在本地模拟。
- `max_leverage` 只用于本地仓位大小和保证金估算，不会改交易所账户杠杆。

## Web 控制台

启动本地 Web 控制台：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli ui --host 127.0.0.1 --port 8765
```

打开：

```text
http://127.0.0.1:8765
```

控制台支持：

- 选择 `20U 激进`、`20U 保守` 或默认配置。
- 选择 LONG/SHORT 方向。
- 启动/停止本地模拟循环。
- 查看现金、权益、浮动盈亏、已用保证金、胜率、持仓、最高信号、最近事件、stdout/stderr。
- 在循环停止时，对本地持久化模拟持仓执行手动平仓。

## 更真实的模拟账户 V2

每次 UI 启动模拟循环时，会生成本地账户状态文件：

```text
data\paper\ui-<profile>-<run_id>.account-state.json
```

账户状态包含：

- `cash`：扣除手续费和已实现盈亏后的现金。
- `equity`：现金加浮动盈亏。
- `unrealized_pnl`：按最新标记价估算的浮动盈亏。
- `used_margin`：按本地杠杆估算的已用保证金。
- `free_margin`：权益减已用保证金。
- `positions`：当前本地模拟持仓，包括入场价、标记价、止损价、估算强平价、止损距离、强平距离。

这仍然只是模拟盘，不会控制真实账户。

## 常用命令

无网络启动检查：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --iterations 0
```

跑 1 轮公开行情模拟扫描和信号：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --iterations 1 --journal .\data\paper\paper-loop-events.jsonl
```

跑 20U 小资金激进模拟：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli paper-loop --config .\config.paper-20usdt-aggressive.yaml --iterations 10 --journal .\data\paper\paper-loop-20usdt-aggressive-events.jsonl --account-state .\data\paper\account-state.json
```

读取模拟盘报告：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli report --journal .\data\paper\paper-loop-events.jsonl
```

跑中期投资分析：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli medium-term
```

使用回放文件跑中期分析：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli medium-term --input .\data\replay\your-replay.json
```

中期分析只输出 `FAVORABLE`、`WATCH`、`AVOID` 等分析结果，不会开仓或平仓。

回放文件跑完整开平仓模拟：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli replay-strategy --input .\data\replay\your-replay.json --journal .\data\paper\replay-strategy-events.jsonl
```

## 回放 JSON 格式

`replay-strategy` 需要以下字段：

```json
{
  "market_regime": "STRONG",
  "tickers": [
    {
      "symbol": "DOGEUSDT",
      "last_price": 111.0,
      "quote_volume_24h": 80000000,
      "price_change_pct_24h": 0.18
    }
  ],
  "filters": {
    "DOGEUSDT": {
      "min_qty": 1,
      "step_size": 1,
      "min_notional": 5
    }
  },
  "candles": {
    "DOGEUSDT": [
      [0, 100.0, 101.0, 99.0, 100.0, 100.0]
    ]
  },
  "metrics": {
    "DOGEUSDT": {
      "oi_change": 0.03,
      "taker_buy_sell_ratio": 1.8,
      "funding_rate": 0.0001,
      "long_short_ratio": 1.2,
      "is_basket_leader": true
    }
  }
}
```

K 线数组格式：

```text
[open_time, open, high, low, close, volume]
```

回放策略会用倒数第二根及之前的 K 线生成入场信号，用最后一根 K 线模拟退出，避免用未来价格决定入场。
