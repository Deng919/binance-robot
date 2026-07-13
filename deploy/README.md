# VPS 部署说明

这份说明用于把机器人部署到 Ubuntu VPS，并用 `systemd` 长期运行交易服务和日志维护任务：

- `binance-bot-ui`：本地仪表盘，监听 `127.0.0.1:8766`
- `binance-bot-paper`：长期运行的模拟盘交易循环
- `binance-bot-journal-maintenance.timer`：每小时轮转并压缩 JSONL 日志

UI 默认只绑定服务器本机地址。不要直接暴露到公网，建议用 SSH 隧道、Cloudflare Access 或 Cloudflare Tunnel 访问。

## 1. 准备服务器

服务器地区不要选美国或其他 Binance 全球站限制地区。美国机房访问 `fapi.binance.com` 和 `api.binance.com` 可能直接返回 HTTP 451，模拟盘和账户读取都会不可用。

在 VPS 上执行：

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip ufw
sudo ufw allow OpenSSH
sudo ufw --force enable
sudo useradd --system --create-home --shell /usr/sbin/nologin binancebot || true
sudo mkdir -p /opt/binance-bot
sudo chown -R binancebot:binancebot /opt/binance-bot
```

## 2. 把项目放到 `/opt/binance-bot`

推荐做法：先把本地项目推到 GitHub 私有仓库，然后在服务器上克隆：

```bash
sudo -u binancebot git clone <YOUR_PRIVATE_REPO_URL> /opt/binance-bot
```

也可以用 `scp` 或 `rsync` 复制项目。复制完成后确认目录归属正确：

```bash
sudo chown -R binancebot:binancebot /opt/binance-bot
```

除非你明确要迁移本地运行数据，否则不要上传本地的运行数据。仓库已经忽略 `.env`、`data/` 和 `output/`。

## 3. 创建 Python 环境

```bash
cd /opt/binance-bot
sudo -u binancebot python3 -m venv .venv
sudo -u binancebot .venv/bin/python -m pip install --upgrade pip
sudo -u binancebot .venv/bin/python -m pip install -r requirements.txt
```

## 4. 配置生产环境变量

创建 `/etc/binance-bot.env`：

```bash
sudo install -m 600 -o root -g root /dev/null /etc/binance-bot.env
sudo nano /etc/binance-bot.env
```

按下面模板填写：

```env
BINANCE_API_KEY=
BINANCE_API_SECRET=
BINANCE_BASE_URL=https://fapi.binance.com
BINANCE_SPOT_BASE_URL=https://api.binance.com
BINANCE_RECV_WINDOW=5000
BINANCE_REQUEST_TIMEOUT=15
USDT_CNY_RATE=7.20
USDT_CNY_RATE_URL=https://open.er-api.com/v6/latest/USD
USDT_CNY_RATE_CACHE_SECONDS=3600
USDT_CNY_RATE_TIMEOUT_SECONDS=5
BINANCE_READ_ONLY=true
ENABLE_REAL_ORDERS=false
```

如果只是模拟盘和账户监控，Binance API 权限保持只读即可。不要开启提现权限。

## 5. 安装 systemd 服务

```bash
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-ui.service /etc/systemd/system/
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-paper.service /etc/systemd/system/
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-journal-maintenance.service /etc/systemd/system/
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-journal-maintenance.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-bot-ui.service
sudo systemctl enable --now binance-bot-paper.service
sudo systemctl enable --now binance-bot-journal-maintenance.timer
```

## 6. 验证服务状态

```bash
systemctl status binance-bot-ui.service --no-pager
systemctl status binance-bot-paper.service --no-pager
sudo -u binancebot /opt/binance-bot/.venv/bin/python /opt/binance-bot/scripts/health_check.py
systemctl status binance-bot-journal-maintenance.timer --no-pager
systemctl list-timers binance-bot-journal-maintenance.timer --no-pager
```

查看实时日志：

```bash
journalctl -u binance-bot-ui.service -f
journalctl -u binance-bot-paper.service -f
journalctl -u binance-bot-journal-maintenance.service -f
```

## 7. 日志维护

维护任务保留当前写入文件 `events.jsonl`，文件超过 128 MiB 时将其轮转为带 UTC 时间戳的历史分片；分片静置 10 分钟后压缩为 `.gz`。报表和 UI 会透明读取当前文件、未压缩分片和压缩分片。任务不会自动删除历史记录。

首次部署先预演，不修改文件：

```bash
sudo -u binancebot /opt/binance-bot/.venv/bin/python /opt/binance-bot/scripts/journal_maintenance.py \
  --root /opt/binance-bot/data --max-bytes 134217728 --min-compress-age-seconds 600 --dry-run
```

确认输出后手动执行一次：

```bash
sudo systemctl start binance-bot-journal-maintenance.service
sudo systemctl status binance-bot-journal-maintenance.service --no-pager
```

如需一次性压缩已冻结的 `data/archive` JSONL 文件：

```bash
sudo -u binancebot /opt/binance-bot/.venv/bin/python /opt/binance-bot/scripts/journal_maintenance.py \
  --root /opt/binance-bot/data --max-bytes 134217728 --min-compress-age-seconds 600 --compress-archive
```

回滚定时任务不会删除或还原数据分片，只会停止后续维护：

```bash
sudo systemctl disable --now binance-bot-journal-maintenance.timer
```

## 8. 安全打开仪表盘

在你自己的电脑上执行：

```bash
ssh -L 8766:127.0.0.1:8766 root@<VPS_IP>
```

然后在本机浏览器打开：

```text
http://127.0.0.1:8766/
```

如果你不是用 `root` 登录，把命令里的 `root` 换成实际用户名。

## 9. 常用操作

重启服务：

```bash
sudo systemctl restart binance-bot-ui.service
sudo systemctl restart binance-bot-paper.service
```

停止长期模拟盘循环：

```bash
sudo systemctl stop binance-bot-paper.service
```

拉取新代码后重启：

```bash
cd /opt/binance-bot
sudo -u binancebot git pull
sudo systemctl restart binance-bot-ui.service
sudo systemctl restart binance-bot-paper.service
```

## 注意事项

- 模拟盘默认使用 `config.paper-20usdt-aggressive.yaml`。
- 模拟盘事件日志写入 `data/paper/events.jsonl`，UI 会默认读取这个文件。
- 模拟盘账户状态保存到 `data/paper/account-state.json`，UI 会默认读取这个文件。
- 除非真实下单功能已经明确实现并经过检查，否则保持 `ENABLE_REAL_ORDERS=false`。
