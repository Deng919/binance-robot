# 山寨币模拟盘机器人进度快照

更新时间：2026-06-20

## 当前目标

实现本地 Binance USD-M 山寨币合约模拟盘机器人。第一版只使用公开市场数据，不接真实账户、不需要 API Key、不下真实订单。

## 关键文档

- 规格文档：`docs/superpowers/specs/2026-06-20-altcoin-momentum-paper-trading-design.md`
- 实现计划：`docs/superpowers/plans/2026-06-20-altcoin-momentum-paper-trading-implementation.md`

## 执行方式

用户选择：Subagent-Driven。

要求：

- 每个任务由独立 worker 实现。
- 每个任务后进行规格合规复查和代码质量复查。
- 使用 TDD。
- Python 命令：`D:\CodexTools\python\Scripts\python.exe`

## Git 状态

工作区路径：`C:\Users\xun\Desktop\新建文件夹`

`.git` 目录存在但不是有效 Git 仓库。`git status --short` 返回：

```text
fatal: not a git repository (or any of the parent directories): .git
```

因此计划中的 commit 步骤会失败或无法执行。不要执行破坏性 Git 修复，不要删除 `.git`，除非用户明确要求。

## 已完成

### Task 1: Config loader and project skeleton

状态：完成，已通过两轮复查。

文件：

- `bot/__init__.py`
- `bot/config.py`
- `config.example.yaml`
- `tests/test_config.py`

验证：

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config -v
```

结果：

```text
Ran 2 tests in 0.007s
OK
```

规格复查：APPROVED。

代码质量复查：APPROVED。

## 进行中

### Task 2: Domain models and indicators

实现 worker 初次返回：`DONE_WITH_CONCERNS`，原因是 ATR 为通过错误测试做了取整。

已要求 worker 修复：

- `tests/test_models_indicators.py::test_atr_uses_true_range_average` 改为期望真实均值 `10 / 3`。
- `bot/indicators.py::atr` 去掉取整，返回原始 true range 平均值。

worker 修复后返回：`DONE`。

文件：

- `bot/models.py`
- `bot/indicators.py`
- `tests/test_models_indicators.py`

worker 修复后报告测试：

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_models_indicators -v
```

结果：

```text
Ran 4 tests ... OK
```

并运行：

```powershell
D:\CodexTools\python\Scripts\python.exe -m unittest tests.test_config tests.test_models_indicators -v
```

结果：

```text
Ran 6 tests ... OK
```

待复查关注点：

- 主控需要独立运行 Task 1 + Task 2 测试。
- 派 Task 2 规格合规 reviewer。
- 派 Task 2 代码质量 reviewer。

## 下一步

1. 主控复查 Task 2 文件和测试。
2. 派 Task 2 规格合规 reviewer。
3. 如规格通过，派代码质量 reviewer。
4. 如果两轮复查通过，标记 Task 2 完成，关闭 Task 2 worker/reviewer。
5. 派发 Task 3: Binance public client。

## 不变边界

- 不接实盘。
- 不存 API Key。
- 不安装第三方依赖。
- 不使用马丁格尔、亏损加仓、自动提高杠杆。
- 强平流和拥挤度只做过滤或降级，不单独触发开仓。
