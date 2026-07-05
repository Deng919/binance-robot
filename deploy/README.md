# VPS deployment

This guide deploys the bot on an Ubuntu VPS with two systemd services:

- `binance-bot-ui`: local dashboard on `127.0.0.1:8766`
- `binance-bot-paper`: long-running paper trading loop

The UI is intentionally bound to localhost. Use an SSH tunnel or Cloudflare Access/Tunnel instead of exposing it directly to the internet.

## 1. Prepare the server

Run on the VPS:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip ufw
sudo ufw allow OpenSSH
sudo ufw --force enable
sudo useradd --system --create-home --shell /usr/sbin/nologin binancebot || true
sudo mkdir -p /opt/binance-bot
sudo chown -R binancebot:binancebot /opt/binance-bot
```

## 2. Put the project under `/opt/binance-bot`

Recommended: push this repository to a private GitHub repository, then clone it:

```bash
sudo -u binancebot git clone <YOUR_PRIVATE_REPO_URL> /opt/binance-bot
```

Alternative: copy the project with `scp` or `rsync`, then make sure ownership is correct:

```bash
sudo chown -R binancebot:binancebot /opt/binance-bot
```

Do not upload local runtime data unless you explicitly want to migrate it. The repository ignores `.env`, `data/`, and `output/`.

## 3. Create the Python environment

```bash
cd /opt/binance-bot
sudo -u binancebot python3 -m venv .venv
sudo -u binancebot .venv/bin/python -m pip install --upgrade pip
sudo -u binancebot .venv/bin/python -m pip install -r requirements.txt
```

## 4. Add production environment variables

Create `/etc/binance-bot.env`:

```bash
sudo install -m 600 -o root -g root /dev/null /etc/binance-bot.env
sudo nano /etc/binance-bot.env
```

Use this template:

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

For paper trading and account monitoring, keep Binance API permissions read-only. Do not enable withdrawal permissions.

## 5. Install systemd services

```bash
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-ui.service /etc/systemd/system/
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-paper.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-bot-ui.service
sudo systemctl enable --now binance-bot-paper.service
```

## 6. Verify

```bash
systemctl status binance-bot-ui.service --no-pager
systemctl status binance-bot-paper.service --no-pager
sudo -u binancebot /opt/binance-bot/.venv/bin/python /opt/binance-bot/scripts/health_check.py
```

Watch logs:

```bash
journalctl -u binance-bot-ui.service -f
journalctl -u binance-bot-paper.service -f
```

## 7. Open the dashboard safely

From your local machine:

```bash
ssh -L 8766:127.0.0.1:8766 root@<VPS_IP>
```

Then open:

```text
http://127.0.0.1:8766/
```

If you use a non-root SSH user, replace `root` in the command.

## 8. Useful operations

Restart services:

```bash
sudo systemctl restart binance-bot-ui.service
sudo systemctl restart binance-bot-paper.service
```

Stop the long-running paper loop:

```bash
sudo systemctl stop binance-bot-paper.service
```

Update code after pulling new changes:

```bash
cd /opt/binance-bot
sudo -u binancebot git pull
sudo systemctl restart binance-bot-ui.service
sudo systemctl restart binance-bot-paper.service
```

## Notes

- The paper loop uses `config.paper-20usdt-aggressive.yaml` by default.
- The paper loop writes to `data/paper/paper-loop-events.jsonl`.
- The paper account state is saved to `data/paper/paper-loop.account-state.json`.
- Keep `ENABLE_REAL_ORDERS=false` unless real order execution is explicitly implemented and reviewed.
