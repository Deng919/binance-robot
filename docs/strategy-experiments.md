# 多策略并行模拟盘

这个实验框架用于同时运行几套不同的模拟盘策略，并用同一套手续费、滑点、价差、资金费和账户状态口径比较结果。

## 当前策略

- `trend_breakout`：趋势突破，只接受直接突破形态，目标是抓短线强动量。
- `break_retest`：突破回踩，只接受突破后回踩确认，目标是减少假突破。
- `range_reversion`：区间反转，只在区间行情里做支撑/压力反转，目标是覆盖震荡盘。
- `conservative_momentum`：保守动量，同时允许突破和回踩，但分数、成本和流动性门槛更严格。

每个策略都有独立的 journal 和账户状态：

```text
data/paper/experiments/<策略名>/events.jsonl
data/paper/experiments/<策略名>/account-state.json
```

这样持仓、止损冷却、单日止损次数和收益不会互相污染。

## 本地运行

运行一轮：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli experiment-loop --root data/paper/experiments --iterations 1 --interval-seconds 0
```

持续运行：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli experiment-loop --root data/paper/experiments --forever --interval-seconds 300
```

查看排名报告：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli experiment-report --root data/paper/experiments
```

## VPS 运行

部署后启用服务：

```bash
sudo cp deploy/systemd/binance-bot-experiments.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-bot-experiments.service
sudo systemctl status binance-bot-experiments.service --no-pager
```

这个服务不会替代原来的 `binance-bot-paper.service`，而是额外跑一组并行实验。

## 怎么判断哪个策略更好

不要只看某一轮净收益。至少同时看：

- `total_net_pnl`：扣除成本后的净收益。
- `win_rate`：胜率，但胜率高不一定赚钱。
- `profit_factor`：盈利交易总额 / 亏损交易总额，越高越好。
- `max_drawdown`：最大回撤，越小越稳。
- `total_cost` 和 `cost_drag_pct`：手续费、滑点、价差、资金费带来的拖累。
- `trade_count`：交易次数太少时结果没有统计意义。

实盘前至少要连续跑多天，并且回放不同市场阶段的数据，避免只适配某一天行情。
