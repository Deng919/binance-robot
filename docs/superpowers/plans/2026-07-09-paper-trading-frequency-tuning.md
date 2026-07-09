# 模拟盘开仓频率与多仓调整 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将主短线策略调整到每天约 1 至 3 次开仓的观察目标，允许最多 3 个并发仓位，并让所有模拟策略从 40 USDT 空仓重新开盘。

**Architecture:** 只调整现有 YAML 策略配置，不改变信号、经纪商和风控代码。配置测试先锁定目标值；部署时先验证代码，再停止写入服务，把旧模拟数据移动到独立归档目录，最后使用新配置启动全新账户。

**Tech Stack:** Python 3、`unittest`、YAML 配置、Git、OpenSSH、systemd

---

### Task 1: 为新配置写回归测试

**Files:**
- Modify: `tests/test_config.py`
- Test: `tests/test_config.py`

- [x] **Step 1: 更新主策略配置断言**

在 `test_20usdt_profiles_scan_broader_symbol_universe_with_cost_guards` 中加入或更新以下断言：

```python
self.assertEqual(aggressive.initial_equity_usdt, 40.0)
self.assertEqual(aggressive.max_concurrent_positions, 3)
self.assertEqual(aggressive.min_entry_score, 60)
self.assertEqual(aggressive.min_breakout_buffer_pct, 0.001)
self.assertEqual(aggressive.min_direct_breakout_close_position, 0.65)
self.assertEqual(aggressive.max_direct_breakout_wick_pct, 0.4)
self.assertEqual(aggressive.min_direct_breakout_volume_ratio, 1.5)
self.assertEqual(aggressive.min_break_retest_grade, "B")
```

- [x] **Step 2: 更新实验策略配置断言**

在 `test_experiment_profiles_load_distinct_strategy_shapes` 中加入：

```python
for profile in (trend, retest, range_reversion, conservative, medium):
    self.assertEqual(profile.initial_equity_usdt, 40.0)
    self.assertEqual(profile.max_concurrent_positions, 3)
```

删除旧的 `self.assertEqual(trend.initial_equity_usdt, 20.0)` 断言。

- [x] **Step 3: 运行测试并确认按预期失败**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_config.ConfigTests.test_20usdt_profiles_scan_broader_symbol_universe_with_cost_guards tests.test_config.ConfigTests.test_experiment_profiles_load_distinct_strategy_shapes -v
```

Expected: FAIL，实际值仍为旧配置中的 20 USDT、1 个仓位或旧入场门槛。

### Task 2: 实施主策略有限放宽和统一模拟本金

**Files:**
- Modify: `config.paper-20usdt-aggressive.yaml`
- Modify: `config.experiment-trend-breakout.yaml`
- Modify: `config.experiment-break-retest.yaml`
- Modify: `config.experiment-range-reversion.yaml`
- Modify: `config.experiment-conservative-momentum.yaml`
- Modify: `config.paper-medium-term.yaml`
- Test: `tests/test_config.py`

- [x] **Step 1: 修改主策略配置**

在 `config.paper-20usdt-aggressive.yaml` 使用以下值：

```yaml
initial_equity_usdt: 40
min_entry_score: 60
min_breakout_buffer_pct: 0.001
min_direct_breakout_close_position: 0.65
max_direct_breakout_wick_pct: 0.4
min_direct_breakout_volume_ratio: 1.5
min_break_retest_grade: B
max_concurrent_positions: 3
```

保持区间反转、风险比例、杠杆、费用、滑点、点差和止损参数不变。

- [x] **Step 2: 修改五个实验配置**

在以下每个文件中设置：

```yaml
initial_equity_usdt: 40
max_concurrent_positions: 3
```

文件：

```text
config.experiment-trend-breakout.yaml
config.experiment-break-retest.yaml
config.experiment-range-reversion.yaml
config.experiment-conservative-momentum.yaml
config.paper-medium-term.yaml
```

不修改这些实验配置的信号门槛。

- [x] **Step 3: 运行目标测试并确认通过**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_config.ConfigTests.test_20usdt_profiles_scan_broader_symbol_universe_with_cost_guards tests.test_config.ConfigTests.test_experiment_profiles_load_distinct_strategy_shapes -v
```

Expected: `Ran 2 tests` 和 `OK`。

- [x] **Step 4: 检查变更范围**

Run:

```powershell
git -c safe.directory='C:/Users/xun/Desktop/币安机器人' diff --check
git -c safe.directory='C:/Users/xun/Desktop/币安机器人' diff -- tests/test_config.py config.paper-20usdt-aggressive.yaml config.experiment-trend-breakout.yaml config.experiment-break-retest.yaml config.experiment-range-reversion.yaml config.experiment-conservative-momentum.yaml config.paper-medium-term.yaml
```

Expected: 无空白错误，差异只包含设计中列出的配置和测试。

### Task 3: 完整验证并提交

**Files:**
- Modify: `tests/test_config.py`
- Modify: six YAML configuration files from Task 2
- Include: `docs/superpowers/plans/2026-07-09-paper-trading-frequency-tuning.md`

- [x] **Step 1: 运行完整测试**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest discover -s tests -v
```

Expected: 全部测试通过，退出码为 0。

- [x] **Step 2: 验证配置可用于一次空循环**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m bot.cli dry-run --config config.paper-20usdt-aggressive.yaml --iterations 0
```

Expected: 退出码为 0，不产生网络请求或交易。

- [ ] **Step 3: 提交实现**

Run:

```powershell
git -c safe.directory='C:/Users/xun/Desktop/币安机器人' add tests/test_config.py config.paper-20usdt-aggressive.yaml config.experiment-trend-breakout.yaml config.experiment-break-retest.yaml config.experiment-range-reversion.yaml config.experiment-conservative-momentum.yaml config.paper-medium-term.yaml docs/superpowers/plans/2026-07-09-paper-trading-frequency-tuning.md
git -c safe.directory='C:/Users/xun/Desktop/币安机器人' commit -m "Tune paper trading frequency and capital"
git -c safe.directory='C:/Users/xun/Desktop/币安机器人' push origin main
```

Expected: 新提交创建成功并推送到 `origin/main`。

### Task 4: VPS 测试、归档和重新开盘

**Files:**
- Archive: `/opt/binance-bot/data/paper`
- Create: `/opt/binance-bot/data/archive/paper-<UTC timestamp>`
- Create: `/opt/binance-bot/data/paper/experiments`

- [ ] **Step 1: 拉取并验证 VPS 代码**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 "cd /opt/binance-bot && git pull --ff-only origin main && .venv/bin/python -m unittest discover -s tests -v"
```

Expected: Git 快进到 Task 3 的提交，VPS 完整测试退出码为 0。

- [ ] **Step 2: 检查归档目标并暂停写入服务**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 "set -eu; test -d /opt/binance-bot; test -d /opt/binance-bot/data/paper; mkdir -p /opt/binance-bot/data/archive; systemctl stop binance-bot-paper.service binance-bot-experiments.service"
```

Expected: 路径检查通过，主模拟盘和实验服务停止；UI 和免费行情采集服务继续运行。

- [ ] **Step 3: 将旧模拟盘移动到独立归档**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 'set -eu; src=/opt/binance-bot/data/paper; archive_root=/opt/binance-bot/data/archive; stamp=$(date -u +%Y%m%dT%H%M%SZ); dest=${archive_root}/paper-${stamp}; test "$(readlink -f "$src")" = /opt/binance-bot/data/paper; test "$(readlink -f "$archive_root")" = /opt/binance-bot/data/archive; test ! -e "$dest"; mv "$src" "$dest"; mkdir -p /opt/binance-bot/data/paper/experiments; chown -R binancebot:binancebot /opt/binance-bot/data/paper; printf "ARCHIVE=%s\n" "$dest"'
```

Expected: 输出唯一归档路径，新 `data/paper/experiments` 存在且归 `binancebot` 所有。命令不删除任何旧数据。

- [ ] **Step 4: 创建并验证六个空账户基线**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 'cd /opt/binance-bot && .venv/bin/python -c "import json; from pathlib import Path; from bot.account_state import build_account_snapshot, save_account_snapshot; from bot.config import load_config; from bot.experiments import default_experiment_strategies, experiment_paths; root=Path(\"data/paper\"); cfg=load_config(\"config.paper-20usdt-aggressive.yaml\"); save_account_snapshot(root/\"account-state.json\", build_account_snapshot(cfg,cfg.initial_equity_usdt,{},{})); exp=root/\"experiments\"; [(lambda c,p: save_account_snapshot(p,build_account_snapshot(c,c.initial_equity_usdt,{},{})))(load_config(s.config_path),experiment_paths(exp,s.name)[\"account_state\"]) for s in default_experiment_strategies()]; paths=[root/\"account-state.json\"]+sorted(exp.glob(\"*/account-state.json\")); rows=[json.loads(p.read_text()) for p in paths]; print(json.dumps([{\"path\":str(p),\"cash\":r[\"cash\"],\"positions\":len(r[\"positions\"])} for p,r in zip(paths,rows)])); assert len(paths)==6; assert all(abs(float(r[\"cash\"])-40.0)<1e-6 and not r[\"positions\"] for r in rows)" && chown -R binancebot:binancebot data/paper'
```

Expected: 输出 6 个账户，全部为 `cash: 40.0`、`positions: 0`。

- [ ] **Step 5: 启动服务**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 "systemctl start binance-bot-paper.service binance-bot-experiments.service; systemctl restart binance-bot-ui.service; systemctl is-active binance-bot-paper.service binance-bot-experiments.service binance-bot-ui.service binance-bot-free-capture.service"
```

Expected: 四行均为 `active`。

- [ ] **Step 6: 检查启动后的账户来源和错误**

Run:

```powershell
ssh -o BatchMode=yes root@206.189.87.14 'cd /opt/binance-bot && .venv/bin/python -c "import json; from pathlib import Path; root=Path(\"data/paper\"); paths=[root/\"account-state.json\"]+sorted((root/\"experiments\").glob(\"*/account-state.json\")); rows=[json.loads(p.read_text()) for p in paths]; print(json.dumps([{\"path\":str(p),\"equity\":r.get(\"equity\"),\"cash\":r.get(\"cash\"),\"positions\":len(r.get(\"positions\",[]))} for p,r in zip(paths,rows)])); assert len(paths)==6"; systemctl show binance-bot-paper.service binance-bot-experiments.service binance-bot-ui.service -p Id -p ActiveState -p SubState -p NRestarts --no-pager; journalctl -u binance-bot-paper.service -u binance-bot-experiments.service -u binance-bot-ui.service --since "15 minutes ago" -p warning --no-pager -n 80'
```

Expected: 仍有 6 个账户；服务为 `active/running`、无异常重启、无新增警告。服务启动后出现的新持仓必须对应新 `data/paper` 日志中的正常开仓事件。

### Task 5: 记录观察基线

**Files:**
- No repository changes

- [ ] **Step 1: 记录部署时间、归档路径和新账户基线**

在最终回复中记录：

```text
部署提交
UTC/北京时间
旧模拟盘归档路径
主策略和五个实验账户的初始权益
最大并发仓位
主策略新门槛
服务状态
```

- [ ] **Step 2: 明确后续评估窗口**

至少运行 24 小时后，按以下指标复查：

```text
每个策略的候选数、有效信号数、开仓数、完整交易周期数
净收益、交易成本、胜率、盈亏比、最大回撤
position_size_zero、score_below_min、entry_mode_none 的占比
同时持仓峰值和相关币种同时止损情况
```

只有当实际频率持续低于每天 1 次且成本后期望值未恶化时，才考虑下一轮放宽。
