# Eval dashboard — agent debugging benchmark

Judge: `claude-opus-4-5` (temperature=0, per-criterion PASS/FAIL; diagnosis and fix scored separately)

| model | case | finished | diagnosis | fix | steps | latency | tokens in→out | cost |
|---|---|---|---|---|---|---|---|---|
| claude-haiku-4-5-20251001 | blocking_sleep | ✅ | 0.00 | ❌ | 4 | 12.2s | 2229→360 | $0.00403 |
| claude-haiku-4-5-20251001 | frozen_default | ✅ | 1.00 | ✅ | 2 | 8.5s | 944→461 | $0.00325 |
| claude-haiku-4-5-20251001 | lock_ttl | ✅ | 1.00 | ❌ | 3 | 10.2s | 2591→1017 | $0.00768 |
| claude-haiku-4-5-20251001 | toctou | ✅ | 1.00 | ✅ | 2 | 9.7s | 935→411 | $0.00299 |
| deepseek-ai/DeepSeek-V3 | blocking_sleep | ✅ | 1.00 | ✅ | 2 | 5.3s | 852→274 | $0.00222 |
| deepseek-ai/DeepSeek-V3 | frozen_default | ✅ | 1.00 | ✅ | 2 | 7.8s | 785→307 | $0.00232 |
| deepseek-ai/DeepSeek-V3 | lock_ttl | ✅ | 1.00 | ❌ | 2 | 7.5s | 1011→539 | $0.00371 |
| deepseek-ai/DeepSeek-V3 | toctou | ✅ | 1.00 | ✅ | 3 | 12.9s | 1326→366 | $0.00316 |

## Per-model averages

| model | diagnosis avg | fix pass rate | completion rate | total cost |
|---|---|---|---|---|
| claude-haiku-4-5-20251001 | 0.75 | 2/4 | 4/4 | $0.0180 |
| deepseek-ai/DeepSeek-V3 | 1.00 | 3/4 | 4/4 | $0.0114 |
