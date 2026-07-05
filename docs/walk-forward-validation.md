# 走样本外验证使用说明

`walk-forward` 用来检查一组参数是否只是在训练区间表现好，还是能迁移到后面的样本外区间。

## 命令

```powershell
D:\CodexTools\python\Scripts\python.exe -m bot.cli walk-forward `
  --config .\config.paper-20usdt-aggressive.yaml `
  --input .\data\replay\your-history.json `
  --min-entry-scores 55,58,65,70 `
  --directions AUTO,LONG,SHORT `
  --train-window 240 `
  --test-window 120 `
  --step 120 `
  --min-oos-trades 30
```

## 输出怎么看

- `windows[*].train.best_config`: 每个训练窗口里选出的最优参数。
- `windows[*].test.report`: 该参数在下一段样本外窗口的表现。
- `aggregate`: 所有样本外交易合并后的报告。
- `verdict`:
  - `PASS`: 样本外交易数足够，净收益为正，profit factor 不低于 1，正收益窗口不少于负收益窗口。
  - `FAIL`: 样本数足够，但样本外表现不达标。
  - `INSUFFICIENT_SAMPLE`: 样本外交易数不够，不能下结论。

## 重要限制

当前 replay 文件里的 `metrics` 是静态字段，不是每根 K 线对应的历史持仓量、主动买卖和多空比。因此这个验证已经比单段回放可靠，但还不是完整机构级回测。

下一步如果继续增强，应把历史 `openInterestHist`、`takerlongshortRatio`、`globalLongShortAccountRatio` 按时间写入 replay，让每一步只使用当时已经发生的数据。
