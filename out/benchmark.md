# Benchmark results

25 questions · generator = MODEL_STRONG (`gpt-5-mini`) · judge = same model, judge cost excluded

prices (USD per 1M tokens in / out, as recorded per row): strong 0.25 / 2 · fast 0.25 / 2

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 42% | 0% | 2.56 | 1.0 | 51 / 105 | 0.0002 | 0 |
| flat | 98% | 93% | 1.94 | 1.0 | 1004 / 78 | 0.0004 | 0 |
| agentic | 94% | 92% | 3.86 | 2.1 | 1696 / 133 | 0.0007 | 0 |
| wiki | 90% | 98% | 2.14 | 1.0 | 3517 / 67 | 0.0010 | 0 |
| graph | 96% | 88% | 2.25 | 1.0 | 2722 / 81 | 0.0008 | 0 |
| hybrid | 98% | 96% | 2.25 | 1.0 | 2814 / 81 | 0.0009 | 0 |
| graph_global | 25% | 100% | 47.45 | 31.0 | 33846 / 1096 | 0.0107 | 0 |

## Accuracy by question type

| type | closed_book | flat | agentic | wiki | graph | hybrid | graph_global |
|---|---|---|---|---|---|---|---|
| aggregation (n=2) | 0% | 75% | 50% | 100% | 75% | 75% | 25% |
| conflict (n=1) | 0% | 100% | 100% | 100% | 100% | 100% | – |
| cross_component (n=3) | 67% | 100% | 100% | 17% | 100% | 100% | – |
| multi_hop (n=4) | 62% | 100% | 100% | 100% | 88% | 100% | – |
| single_hop (n=13) | 38% | 100% | 96% | 100% | 100% | 100% | – |
| unanswerable (n=2) | 50% | 100% | 100% | 100% | 100% | 100% | – |

## One-off indexing cost

| index | LLM calls | tokens in / out | LLM time (s) | cost (USD) |
|---|---|---|---|---|
| wiki | 132 | 205079 / 89181 | 1059.0 | 0.2296 |
| graph | 107 | 122451 / 80255 | 939.1 | 0.1911 |
| global_communities | 30 | 82044 / 38087 | 447.7 | 0.0967 |

## Per-question scores

| id | type | closed_book | flat | agentic | wiki | graph | hybrid | graph_global |
|---|---|---|---|---|---|---|---|---|
| q01 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q02 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q03 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q04 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q05 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q06 | multi_hop | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q07 | aggregation | 0.0 | 0.5 | 0.0 | 1.0 | 0.5 | 0.5 | 0.5 |
| q08 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q09 | cross_component | 0.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 | – |
| q10 | cross_component | 1.0 | 1.0 | 1.0 | 0.0 | 1.0 | 1.0 | – |
| q11 | conflict | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q12 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q13 | single_hop | 0.0 | 1.0 | 0.5 | 1.0 | 1.0 | 1.0 | – |
| q14 | cross_component | 1.0 | 1.0 | 1.0 | 0.5 | 1.0 | 1.0 | – |
| q15 | single_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q16 | single_hop | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q17 | multi_hop | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q18 | multi_hop | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q19 | single_hop | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q20 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q21 | aggregation | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 0.0 |
| q22 | single_hop | 0.5 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q23 | multi_hop | 0.5 | 1.0 | 1.0 | 1.0 | 0.5 | 1.0 | – |
| q24 | unanswerable | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |
| q25 | unanswerable | 0.0 | 1.0 | 1.0 | 1.0 | 1.0 | 1.0 | – |

Prices come from PRICE_* in .env at run time (placeholders unless you set them); indexing cost is priced when the index is built. Latency = max(wall time, recorded LLM time): cache hits replay the original call latency.
