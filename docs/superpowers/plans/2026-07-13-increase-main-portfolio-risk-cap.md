# Main Portfolio Risk Cap Increase Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Increase only the main paper strategy's aggregate stop-risk cap from 2% to 2.5% without changing per-trade risk or resetting trading state.

**Architecture:** Keep the existing `RiskManager` behavior unchanged and adjust the main paper YAML profile consumed by `binance-bot-paper.service`. Lock the intended value with the existing profile test, then deploy only that configuration file with a remote backup, service restart, account-continuity checks, and rollback on failure.

**Tech Stack:** Python 3, `unittest`, YAML configuration, PowerShell, SSH/SCP, systemd

---

### Task 1: Lock and apply the main profile risk cap

**Files:**
- Modify: `tests/test_config.py:193`
- Modify: `config.paper-20usdt-aggressive.yaml:32`

- [ ] **Step 1: Change the profile expectation first**

In `tests/test_config.py`, change only the aggressive-profile assertion:

```python
self.assertEqual(aggressive.max_portfolio_risk_pct, 0.025)
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_config.ConfigTests.test_20usdt_profiles_scan_broader_symbol_universe_with_cost_guards -v
```

Expected: `FAIL`, showing `0.02 != 0.025`.

- [ ] **Step 3: Apply the minimal configuration change**

In `config.paper-20usdt-aggressive.yaml`, replace:

```yaml
max_portfolio_risk_pct: 0.02
```

with:

```yaml
max_portfolio_risk_pct: 0.025
```

Do not change `a_grade_risk_pct`, `b_grade_risk_pct`, `max_leverage`, `max_concurrent_positions`, or `max_same_direction_positions`.

- [ ] **Step 4: Run focused configuration and risk tests**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest tests.test_config tests.test_risk_broker -v
```

Expected: all configuration and risk tests pass.

- [ ] **Step 5: Run the complete local test suite**

Run:

```powershell
& 'D:\CodexTools\python\Scripts\python.exe' -m unittest discover -s tests -v
```

Expected: all tests pass with no failures or errors.

- [ ] **Step 6: Commit the tested configuration change**

Run:

```powershell
git add -- config.paper-20usdt-aggressive.yaml tests/test_config.py
git commit -m "chore: raise main portfolio risk cap"
```

Expected: one commit containing only the main profile and its assertion.

### Task 2: Deploy the configuration safely to the VPS

**Files:**
- Deploy: `config.paper-20usdt-aggressive.yaml`
- Remote backup: `/opt/binance-bot/deploy/backups/main-risk-2p5-4216ee0/config.paper-20usdt-aggressive.yaml`

- [ ] **Step 1: Record the current remote account and service state**

Run:

```powershell
ssh root@206.189.87.14 "cd /opt/binance-bot && cat data/paper/account-state.json && grep -E '^(a_grade_risk_pct|b_grade_risk_pct|max_portfolio_risk_pct|max_leverage|max_concurrent_positions|max_same_direction_positions):' config.paper-20usdt-aggressive.yaml && systemctl show binance-bot-paper.service -p ActiveState -p SubState -p NRestarts --no-pager"
```

Expected: valid account JSON, old aggregate cap `0.02`, unchanged per-trade limits, and active service.

- [ ] **Step 2: Upload the candidate file without replacing the active config**

Run:

```powershell
scp config.paper-20usdt-aggressive.yaml root@206.189.87.14:/tmp/config.paper-20usdt-aggressive.2p5.yaml
```

Expected: upload succeeds.

- [ ] **Step 3: Validate the uploaded configuration using the remote application**

Run:

```powershell
ssh root@206.189.87.14 'cd /opt/binance-bot && .venv/bin/python -c "from bot.config import load_config; c=load_config(\"/tmp/config.paper-20usdt-aggressive.2p5.yaml\"); assert c.max_portfolio_risk_pct == 0.025; assert c.a_grade_risk_pct == 0.008; assert c.b_grade_risk_pct == 0.004; print(\"candidate config valid\")"'
```

Expected: `candidate config valid`.

- [ ] **Step 4: Stop only the main service, back up the old config, and install the candidate**

Run:

```powershell
ssh root@206.189.87.14 "systemctl stop binance-bot-paper.service && install -d -m 0755 /opt/binance-bot/deploy/backups/main-risk-2p5-4216ee0 && cp /opt/binance-bot/config.paper-20usdt-aggressive.yaml /opt/binance-bot/deploy/backups/main-risk-2p5-4216ee0/config.paper-20usdt-aggressive.yaml && install -o binancebot -g binancebot -m 0644 /tmp/config.paper-20usdt-aggressive.2p5.yaml /opt/binance-bot/config.paper-20usdt-aggressive.yaml && systemctl start binance-bot-paper.service"
```

Expected: command exits successfully and only the main paper service is restarted.

- [ ] **Step 5: Verify deployed parameters, account continuity, and service health**

Run:

```powershell
ssh root@206.189.87.14 "cd /opt/binance-bot && .venv/bin/python -c 'from bot.config import load_config; c=load_config(\"config.paper-20usdt-aggressive.yaml\"); assert c.max_portfolio_risk_pct == 0.025; assert c.a_grade_risk_pct == 0.008; assert c.b_grade_risk_pct == 0.004; print(\"deployed config valid\")' && cat data/paper/account-state.json && systemctl show binance-bot-paper.service binance-bot-experiments.service binance-bot-ui.service binance-bot-free-capture.service -p Id -p ActiveState -p SubState -p NRestarts --no-pager && journalctl -u binance-bot-paper.service --since '5 minutes ago' -p warning --no-pager -n 80"
```

Expected: deployed config is valid, account JSON retains its cash/history and any pre-existing positions, all four services are active, and no new warnings appear.

- [ ] **Step 6: Roll back if any deployment verification fails**

Run only after a failed Step 4 or Step 5:

```powershell
ssh root@206.189.87.14 "install -o binancebot -g binancebot -m 0644 /opt/binance-bot/deploy/backups/main-risk-2p5-4216ee0/config.paper-20usdt-aggressive.yaml /opt/binance-bot/config.paper-20usdt-aggressive.yaml && systemctl restart binance-bot-paper.service && systemctl is-active binance-bot-paper.service"
```

Expected: `active` with the previous 2% configuration restored.

- [ ] **Step 7: Remove the temporary remote upload after successful verification**

Run:

```powershell
ssh root@206.189.87.14 "rm -f /tmp/config.paper-20usdt-aggressive.2p5.yaml"
```

Expected: temporary candidate file is removed; the permanent backup remains available.
