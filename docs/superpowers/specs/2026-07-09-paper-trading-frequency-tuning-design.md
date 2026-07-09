# 模拟盘开仓频率与多仓调整设计

## 目标

将短线策略的目标开仓频率调整为每天约 1 至 3 次，并允许同时持有最多 3 个仓位。所有模拟策略使用 40 USDT 初始资金重新开盘，旧数据完整归档。

该频率是观察目标，不是收益承诺。策略仍以信号质量、交易成本和风险约束优先，市场没有合格机会时允许不交易。

## 调整范围

### 主短线策略

调整 `config.paper-20usdt-aggressive.yaml`：

- `initial_equity_usdt`: 20 调整为 40
- `max_concurrent_positions`: 1 调整为 3
- `min_entry_score`: 62 调整为 60
- `min_breakout_buffer_pct`: 0.0012 调整为 0.001
- `min_direct_breakout_close_position`: 0.70 调整为 0.65
- `max_direct_breakout_wick_pct`: 0.30 调整为 0.40
- `min_direct_breakout_volume_ratio`: 1.8 调整为 1.5
- `min_break_retest_grade`: A 调整为 B

不放宽区间反转参数。该策略当前样本为负收益，继续降低其门槛会把更多弱势反弹当成入场机会。

### 对比策略

以下配置的初始资金统一调整为 40 USDT，并允许最多 3 个并发仓位：

- `config.experiment-trend-breakout.yaml`
- `config.experiment-break-retest.yaml`
- `config.experiment-range-reversion.yaml`
- `config.experiment-conservative-momentum.yaml`
- `config.paper-medium-term.yaml`

对比策略各自的信号条件保持不变，避免同时修改太多变量后无法判断收益变化来自哪个因素。

## 保持不变的风险约束

- A 级和 B 级信号的单笔风险比例保持不变。
- 最大杠杆保持 3 倍；中线策略保持 2 倍。
- 总持仓名义金额继续受账户权益乘最大杠杆限制。
- 每日最大亏损、连续亏损暂停、单币种止损次数和冷却时间保持不变。
- 手续费、滑点、点差、资金费率和成本收益比过滤保持开启。
- 同一币种不能重复持仓。

三个 A 级仓位同时触发止损时，理论风险可能达到约 2.4% 账户权益。该风险低于现有 8% 每日停止线，但需要在重新运行后的日报中单独监控组合回撤和币种相关性。

## 重新开盘流程

1. 停止主模拟盘和实验服务，防止归档过程中继续写入账户文件。
2. 将 VPS 的 `/opt/binance-bot/data/paper` 整体移动到带时间戳的 `/opt/binance-bot/data/archive/` 子目录。
3. 创建新的 `data/paper/experiments` 目录并保持 `binancebot` 用户可写。
4. 部署新配置和测试通过的代码。
5. 启动主模拟盘、实验和 UI 服务。
6. 确认每个新账户以 40 USDT、空仓状态生成。

旧日志和账户状态只归档，不删除。免费行情采集服务的数据不参与本次重置。

## 验证

- 配置测试明确断言主策略的放宽参数、40 USDT 初始资金和 3 个并发仓位。
- 配置测试断言所有实验策略均为 40 USDT 和 3 个并发仓位。
- 运行完整单元测试。
- 在 VPS 再次运行完整测试。
- 重启后检查四个 systemd 服务均为 `active`，且没有新增警告。
- 检查主账户和五个实验账户均为空仓、权益为 40 USDT。
- 后续至少观察 24 小时，再根据实际开仓数、净收益、成本占比、胜率和最大回撤决定是否继续调整。

## 不包含的改动

- 不接入真实下单。
- 不使用马丁加仓。
- 不提高单笔风险或杠杆。
- 不关闭市场环境过滤。
- 不保证每天必须成交。
