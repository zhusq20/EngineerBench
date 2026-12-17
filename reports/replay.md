# 物理复算记录

本次 14 次独立复算中，14 次符合预期。生成时间为 2026-12-17T00:48:14.481189+00:00。
每道题都用两个合法方案重跑。正例应达标，反例应未达标。还要求每项测量结果与出题对照一致。两份额外方案未参与出题。

雨洪列给出 1 s 和 0.5 s 两档的合流溢流量。采光列给出两档采样达到 300 lx 的桌面点时。直晒列取 0.25 阈值。仅 D2 测量指定视点的眩光。点击判定可查本地回执。

| 题号 | 提交 | 判定 | 符合预期 | 溢流量 (m³) | 采光 (点时) | 直晒 (点时) | DGP | 模拟用时 (s) |
|---|---|---|---|---|---|---|---|---|
| R1 | 正例 | [PASS](../build/runs/R1/fffcf7ce94f649eaad4691db5c5f96b5/receipt.json) | 是 | 2341 / 2333 | — | — | — | 37.78 |
| R1 | 反例 | [FAIL](../build/runs/R1/dedf9ee38e5545159dd3a46770ee1427/receipt.json) | 是 | 2488 / 2477 | — | — | — | 38.49 |
| R1 | 额外方案 | [PASS](../build/runs/R1/f0db53c7041c48cbaba96e2dc7d5cdfd/receipt.json) | 是 | 2365 / 2356 | — | — | — | 37.64 |
| R2 | 正例 | [PASS](../build/runs/R2/eab9ee00df6d4414907105872b19a7cd/receipt.json) | 是 | 2341 / 2333 | — | — | — | 37.66 |
| R2 | 反例 | [FAIL](../build/runs/R2/c4b45366f92544099933b02abccc71ab/receipt.json) | 是 | 2578 / 2568 | — | — | — | 37.71 |
| R3 | 正例 | [PASS](../build/runs/R3/8f1772f3e71547539c9c24ce972c1e32/receipt.json) | 是 | 2488 / 2477 | — | — | — | 38.1 |
| R3 | 反例 | [FAIL](../build/runs/R3/fde478bd7c904544a1616260939dd19e/receipt.json) | 是 | 2679 / 2664 | — | — | — | 37.73 |
| D1 | 正例 | [PASS](../build/runs/D1/12715e9efe2e45aca8b649a9ea9fcb0a/receipt.json) | 是 | — | 8940 / 9142 | 174 | — | 46.16 |
| D1 | 反例 | [FAIL](../build/runs/D1/34cc5bd0d93949ce9dc2e5a2f77c5dd7/receipt.json) | 是 | — | 9498 / 9942 | 198 | — | 46.78 |
| D1 | 额外方案 | [PASS](../build/runs/D1/af12c6e5d92a480682466c0daf5f1a64/receipt.json) | 是 | — | 9170 / 9437 | 167 | — | 45.04 |
| D2 | 正例 | [PASS](../build/runs/D2/771cc9999f274535bc25ca2a903b5b01/receipt.json) | 是 | — | 8940 / 9142 | 174 | 0.285335 | 77.92 |
| D2 | 反例 | [FAIL](../build/runs/D2/926e8b03c61e48faae34dbb7a8a74ad8/receipt.json) | 是 | — | 10044 / 10707 | 232 | 1.0 | 77.16 |
| D3 | 正例 | [PASS](../build/runs/D3/f655422e3c6643f69e98c3f603fee177/receipt.json) | 是 | — | 8967 / 9196 | 173 | — | 46.02 |
| D3 | 反例 | [FAIL](../build/runs/D3/d64461b6fc434fada058b6061ca2cd03/receipt.json) | 是 | — | 9498 / 9942 | 198 | — | 46.68 |

完整摘要和 SHA-256 见 [replay.json](replay.json)。以上为软件验收测试，未运行答题模型。
