# 免费数据采集方案

这个方案不需要付费数据源，也不需要 Binance API Key。它用两类免费数据：

- Binance Data Vision：下载官方历史 K 线、成交、聚合成交、标记价格 K 线、溢价指数 K 线。
- Binance 公共 REST：持续采集最近时点的持仓量变化、主动买卖量、多空比、资金费率和盘口快照。

## 1. 下载 Binance Data Vision 历史文件

下载 USD-M Futures 的 5m K 线：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli binance-vision-download `
  --symbols DOGEUSDT,SOLUSDT,BNBUSDT `
  --data-type klines `
  --interval 5m `
  --start-date 2026-07-01 `
  --end-date 2026-07-05 `
  --output-dir .\data\free\binance-vision
```

下载聚合成交：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli binance-vision-download `
  --symbols DOGEUSDT,SOLUSDT `
  --data-type aggTrades `
  --start-date 2026-07-01 `
  --end-date 2026-07-05 `
  --output-dir .\data\free\binance-vision
```

支持的 `--data-type`：

- `klines`
- `aggTrades`
- `trades`
- `premiumIndexKlines`
- `markPriceKlines`
- `indexPriceKlines`

## 2. 单次采集结构指标

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-free-snapshot `
  --symbols DOGEUSDT,SOLUSDT,BNBUSDT `
  --store .\data\free\metrics-history.jsonl `
  --depth-limit 20
```

写入的是 JSONL，每行是一次采集，包含：

- `metrics`: OI 变化、主动买卖比、多空比、资金费率。
- `order_book`: bid/ask 前 N 档、mid price、spread。

## 3. 长期采集

本地测试可以先跑 3 次：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-free-loop `
  --symbols DOGEUSDT,SOLUSDT,BNBUSDT `
  --store .\data\free\metrics-history.jsonl `
  --interval-seconds 300 `
  --iterations 3
```

VPS 长期运行用 systemd：

```bash
sudo cp /opt/binance-bot/deploy/systemd/binance-bot-free-capture.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-bot-free-capture.service
```

查看状态：

```bash
systemctl status binance-bot-free-capture.service --no-pager
journalctl -u binance-bot-free-capture.service -f
```

默认每 5 分钟写一次：

```text
data/free/metrics-history.jsonl
```

## 4. 合并到 replay

先用 `capture-replay` 或其他方式生成基础 replay：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli capture-replay `
  --output .\data\replay\latest-5m.json `
  --symbols DOGEUSDT,SOLUSDT,BNBUSDT `
  --limit 500
```

再把长期采集的结构指标合并进去：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli free-store-to-replay `
  --input-replay .\data\replay\latest-5m.json `
  --store .\data\free\metrics-history.jsonl `
  --output .\data\replay\latest-5m-with-free-store.json
```

然后继续跑：

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli walk-forward `
  --config .\config.paper-20usdt-aggressive.yaml `
  --input .\data\replay\latest-5m-with-free-store.json `
  --train-window 240 `
  --test-window 120
```

## 限制

- 免费方案无法补齐过去很久的 OI、主动买卖、多空比和盘口历史，只能从现在开始自己积累。
- Binance Data Vision 可以补长周期 K 线和成交，但不是完整机构级 order book。
- 真正要做 tick/order book 级别严肃回测，仍然需要 Tardis、CoinAPI、Kaiko 这类专业数据源。
