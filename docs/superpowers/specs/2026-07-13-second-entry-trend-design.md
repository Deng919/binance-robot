# 顺势二次入场策略设计

## 目标

为现有模拟实验增加第四种独立策略 `second_entry_trend`。策略只在明确趋势中识别两段回调后的 H2/L2 延续信号，并用铁丝网过滤器排除高度重叠、缺乏方向性的行情。

该策略只进入模拟实验，不替换 `trend_breakout`、`range_reversion` 或 `medium_term_trend`，也不启用实盘交易。

## 方案选择

采用纯规则实现，不接入大模型。规则复用现有 5 分钟 K 线、ATR、候选评分、市场状态、成本模型、仓位管理和退出管理。

未采用以下方案：

- 直接运行 PA_Agent 的提示词：结果不可重复，难以回测，也会给实时交易增加模型依赖。
- 将二次入场并入现有突破策略：会混淆实验收益，无法判断 H2/L2 是否具有独立优势。

## 入场模型

新增入场模式 `SECOND_ENTRY_TREND`，做多和做空完全对称。

### 趋势背景

- 使用 EMA20 判断方向。
- 最近 8 根已收盘 K 线中，至少 6 根收盘位于 EMA20 的趋势方向一侧。
- 当前 EMA20 必须高于或低于 3 根 K 线前的 EMA20，避免近似水平的均线。
- 将确认 K 线之前的最近 8 根 K 线分为前后各 4 根。做多要求后 4 根的最高价和最低价均高于前 4 根；做空要求后 4 根的最高价和最低价均低于前 4 根。

### 两段回调

- 在最近 12 根 K 线内统计逆趋势 K 线形成的连续回调段。
- 两段回调之间必须至少有一根顺趋势 K 线，避免把一段连续下跌或上涨错误拆成两段。
- 必须至少出现两段回调；超过窗口后信号自然失效并重新计数。
- 第二段回调相对最新入场价的结构距离不得超过 1.5 ATR。

### 确认 K 线

- 做多确认 K 线必须收阳并突破上一根 K 线高点；做空确认 K 线必须收阴并跌破上一根 K 线低点。
- 实体占整根 K 线至少 50%。
- 做多收盘位于 K 线顶部 35% 区域；做空收盘位于底部 35% 区域。
- 只使用已收盘 K 线。当前执行器没有条件止损入场单，因此在确认 K 线收盘后按现有市价执行模型进场。

## 铁丝网过滤

检查确认 K 线之前最近 5 根 K 线。若至少 3 组相邻 K 线的价格区间重叠率达到 60%，并且至少 3 根 K 线的实体占比不超过 35%，则判定为铁丝网并拒绝信号。

该过滤器是二次入场的硬条件，优先级高于 H2/L2 触发。

## 止损与退出

- 做多结构止损放在确认 K 线及其之前 3 根 K 线的最低点；做空放在对应最高点。
- 结构止损距离必须大于 0 且不超过 2 ATR，否则不产生入场模式。
- `SECOND_ENTRY_TREND` 信号使用该结构止损，不使用通用固定 ATR 止损。
- 入场后继续使用现有成本过滤、风险仓位、部分止盈、保本、ATR 跟踪、超时退出和止损冷却。
- 不复制 PA_Agent 中通过扩大止损压低盈亏比的规则。

## 配置与实验隔离

`BotConfig` 新增二次入场开关及阈值，默认开关关闭，确保现有主模拟配置行为不变。

默认参数为：

- `enable_second_entry_trend: false`
- `second_entry_ema_period: 20`
- `second_entry_trend_lookback: 8`
- `second_entry_min_aligned_closes: 6`
- `second_entry_pullback_window: 12`
- `second_entry_max_pullback_atr: 1.5`
- `second_entry_min_signal_body_pct: 0.5`
- `second_entry_min_signal_close_position: 0.65`
- `second_entry_barbwire_overlap_pct: 0.6`
- `second_entry_max_stop_atr: 2.0`

新增 `config.experiment-second-entry-trend.yaml`，仅开启 `SECOND_ENTRY_TREND`，关闭直接突破、突破回踩、区间反转和中期入场。实验使用独立目录：

- `data/paper/experiments/second_entry_trend/events.jsonl`
- `data/paper/experiments/second_entry_trend/account-state.json`

默认实验列表变为：

1. `trend_breakout`
2. `range_reversion`
3. `medium_term_trend`
4. `second_entry_trend`

## 归因与报告

持仓关闭时，将 `SECOND_ENTRY_TREND` 映射为策略名 `second_entry_trend`。同时补全现有入场模式的统一映射，避免新策略在综合报告里被默认归入 `breakout`。

## 测试标准

- H2/L2 正向样本能够触发。
- 只有一段回调、趋势不一致、确认 K 线质量不足、铁丝网以及结构止损超过 2 ATR时不得触发。
- 做多和做空规则对称。
- 配置默认关闭，新实验配置只启用二次入场。
- 默认实验列表包含第四种策略，且数据路径独立。
- 策略循环能生成 `SECOND_ENTRY_TREND` 信号并使用结构止损。
- 平仓报告正确归因为 `second_entry_trend`。
- 原有全量测试保持通过。

## 验收边界

完成代码和测试只表示策略能够稳定、可重复地运行模拟盘，不表示策略已经证明盈利。是否进入实盘仍需至少 30 笔样本外交易、净收益为正且 Profit Factor 不低于 1，并结合最大回撤和成本拖累复核。
