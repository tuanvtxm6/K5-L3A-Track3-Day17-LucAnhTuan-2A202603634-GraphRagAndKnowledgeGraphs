# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên:** Luc Anh Tuan · **MSSV:** 2A202603634 · **Provider / model:** `LLM_PROVIDER=openai`, `MODEL_STRONG=gpt-5-mini`, `MODEL_FAST=gpt-5-mini` (`reasoning_effort=minimal`, giá 0,25 / 2 USD per 1M token vào / ra)

> Ghi chú cấu hình: lần chạy đầu dùng `MODEL_STRONG=gpt-5` nhưng 121/154 lời gọi trả về rỗng (token reasoning ăn hết `max_completion_tokens` 1200/2500) và còn bị cache. Đã dừng, sửa `kb/llm.py` (`reasoning_effort` + sàn `max_tokens` cho model reasoning, không cache câu trả lời rỗng), xoá cache hỏng và chạy lại toàn bộ bằng `gpt-5-mini` cho cả hai tầng. Mọi số liệu dưới đây là của lần chạy lại.

## 0. Đọc repo (mục 0.1)

1. **Công bằng:** mọi hệ thống đều gọi chung `llm.chat()` (cùng client, model, `max_tokens`) và chung `flat_rag.generate()` với `ANSWER_SYSTEM`; chỉ *context* khác nhau. Cache theo hash nội dung, cache hit vẫn cộng latency gốc nên chạy lại không "nhanh giả". **Token song song:** mỗi thread có `Usage` riêng (`threading.local`); `llm.imap` reset counter trong worker rồi `_merge` vào counter của thread gọi (có `_lock`). Benchmark `reset_usage()` quanh mỗi (hệ thống, câu) nên token thuộc đúng câu đó; chi phí judge bị loại.
2. **Metadata:** `url, title, section, prev, next, links, symbols` (+ `slug`, `markdown`). `prev/next` → cạnh `NEXT` (Part 5) và tool `follow_links` (Part 3, trang kế); `links` → `LINKS_TO` và `follow_links`; `symbols` → `MENTIONS`/`MEMBER_OF` (Part 5), qua đó thành seed GraphRAG (Part 6); `section` → `IN_SECTION` và điều kiện "khác section" khi tìm trang gần trùng (Part 4).
3. **Loại câu:** single_hop 13, multi_hop 4, cross_component 3, aggregation 2, unanswerable 2, conflict 1. Dự đoán flat thua ở *conflict* (q11, top-k dễ chỉ lấy một phía), *cross_component* và *aggregation*. Đối chiếu ở mục 7: flat chỉ thực sự mất điểm ở aggregation (q07) và — sau khi kiểm tay — ở conflict (q11).

## 1. Khám phá corpus

| Section | timeline-js | timeline-react | examples | features | installing | basics | best-practices | integrations | about | graph-nexus | site |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Số trang | 24 | 21 | 13 | 12 | 10 | 8 | 7 | 6 | 5 | 3 | 1 |

Dài nhất: `graph-nexus-timeline-js-api` (41 246 ký tự), `graph-nexus-timeline-react-api` (34 757). Ngắn nhất: `examples-teammessages` (105), `examples-projecttimeline` (119). Tổng 443 612 ký tự. **16 trang gần trùng** (Jaccard shingle 5 từ ≥ 0,5, khác section), toàn bộ là `timeline-react-*` ↔ `timeline-js-*`. Top symbol: `Chart.load` (12 trang), `Chart.layout` (10), `Chart.foreground` (8), `Chart.setProperties`/`options`/`merge`/`expand`, `Graph.neighbours` (6). Chỉ 34/110 trang có `symbols`.

**Nhận xét:** ~40% corpus là hai bản Timeline gần như giống nhau, nên top-k dễ bị lấp đầy bởi cặp chunk trùng (q14 trả về cả bản js lẫn react). Thông tin rải nhiều trang (q23 cần performance + combos + layout-basics) và có mâu thuẫn thật giữa trang (PDF export, Leaflet, obfuscation — mục 4), nên một chunk đơn lẻ có thể "đúng" nhưng thiếu phía còn lại.

## 2. Chunking, BM25, flat RAG

`fixed`: 499 chunk, median 1 200 ký tự · `heading`: 808 chunk, median 386, max 3 577.

| Câu hỏi | Gold page(s) | `fixed` top-6 (recall) | `heading` top-6 (recall) |
|---|---|---|---|
| q01 WebGL support | integrations-webgl | có (1/1) | có (1/1) |
| q09 combos ↔ map mode | basics-map-mode, basics-combos | có (1/2) | có (1/2) |
| q10 3D + map mode | features-3d-view, basics-map-mode | có (1/2) | có (1/2) |
| **q11 PDF dependency** | pdf-export, about-security, third-party-libraries | có (**2/3**) | có (**3/3**) |
| q18 deprecation | about-deprecation-process, installing-upgrading | có (1/2) | có (1/2) |
| q23 combos & performance | about-performance, basics-combos, basics-layout-basics | có (3/3) | có (3/3) |
| **Cả 23 câu có gold** | | 23/23 có ≥1 gold · recall TB **92,0%** | 23/23 · recall TB **93,5%** |

Chênh lệch nhỏ; khác biệt duy nhất là q11, nơi `heading` lấy thêm được trang `features-pdf-export` (chunk "PDF Export > Dependencies" ngắn, chứa đúng từ khoá). **Breadcrumb** đưa tên trang + heading vào mỗi chunk, nên một đoạn "None. The PDF writer is built in…" vẫn khớp truy vấn "PDF export … library" dù thân đoạn không lặp lại chữ "PDF export". **Tokenizer** tách `GraphNexus.webGLSupport` → `graphnexus`, `webglsupport`, `web`, `gl`, `support`, nên câu hỏi tự nhiên "check WebGL support" khớp được tên API viết liền (q01 vào top-1).

## 3. Agentic loop

| Câu | Số bước | Chuỗi hành động | Dừng vì |
|---|---|---|---|
| q01 (dừng ngay bước 1) | 1 | search ban đầu → judge: `answer` | judge thấy đủ |
| câu phụ "PDF Export link tới trang nào, trang CORS khuyên gì?" | 2 | search → `open_page(graph-nexus-features-pdf-export)` [+1] → `answer` | judge thấy đủ |
| q25 (Svelte, unanswerable) | 3 | search → `search(Svelte install…)` [+1] → `search(Svelte guide…)` [+1] → `search(…)` [+0] | **kẹt** (không thêm bằng chứng) → "The documentation does not cover this." |

**Không có câu nào dùng `follow_links`:** 23/25 câu benchmark dừng ngay bước 1, q24/q25 chỉ lặp `search`. Thử thêm 3 câu cố tình cần đi theo liên kết (chi phí $0,0035) cũng không ra `follow_links`; câu "trang ngay sau Map Mode nói gì?" lẽ ra phải `follow_links(basics-map-mode)` nhưng judge lại search hai lần rồi bỏ cuộc. Judge cũng vi phạm "never repeat" ở q24 (lặp đúng query cũ) — điều kiện dừng "kẹt" đã chặn được vòng lặp vô ích.

**Chi phí so với flat:** 2,12 lời gọi/câu (flat 1,0), 1 696 token vào (flat 1 004, **+69%**), $0,00069/câu (flat $0,00041, **+70%**), latency 3,86 s (flat 1,94 s, ×2). Accuracy 94% (flat 98%): trên corpus này agentic tốn thêm mà không lợi gì. Judge còn tự tin sai: q07 `sufficient=true` nhưng câu trả lời bịa "Degree bỏ qua hướng" (điểm 0).

## 4. Compiled wiki

`page_notes` → 22 topic, 16 trang gần trùng bị loại khỏi facts, 4 dòng `CONFLICT:` trong `data/wiki/_lint.md`:

- **dependencies-security** — `CONFLICT: "The PDF writer is built into Nexus and requires no additional dependencies to install or load" [graph-nexus-features-pdf-export] vs "PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins" [graph-nexus-about-security] [graph-nexus-integrations-third-party-libraries].` **Kiểm chứng: đúng.** `features-pdf-export` mục *Dependencies*: "None. The PDF writer is built into Nexus, so there is nothing extra to install…"; `about-security`: "Using PDF chart export requires importing PDFKit and optionally SVG-to-PDFKit as third-party plugins"; `third-party-libraries`: "PDF export uses PDFKit and can also use SVG-to-PDFKit".
- **map-mode** — Leaflet "ships inside the package" [site] vs "requires importing Leaflet as a third-party plugin" [about-security]. **Đúng một phần:** `site` FAQ nói đúng như trích; `basics-map-mode` nói "you need to load Leaflet.js into the page… We recommend using the version bundled", nên có thể hoà giải (bundled nhưng phải tự load).
- **dependencies-security** — obfuscation: `timeline-js-obfuscation-requirements` "Graph Nexus ships readable ES-module source and does not require obfuscation…" vs `best-practices-obfuscation-requirements` "Nexus source code must be obscured within your application". **Đúng** (mâu thuẫn thật giữa hai trang).
- **build-typescript** — UMD namespace trước 6.10 vs import mới từ 6.10. **Dương tính giả:** đây là thay đổi theo phiên bản, không phải mâu thuẫn.

Chi phí index wiki: **132 lời gọi, 205 079 token vào / 89 181 token ra, $0,2296**, 1 059 s thời gian LLM.

## 5. Knowledge graph

| Loại node | Số | | Quan hệ | Số | Lớp |
|---|---|---|---|---|---|
| Feature | 317 | | MENTIONS / LINKS_TO / MEMBER_OF | 434 / 347 / 256 | deterministic |
| Value | 286 | | IN_SECTION / NEXT | 110 / 95 | deterministic (1 242 cạnh) |
| Symbol | 266 | | CONFIGURED_BY / REQUIRES / DEFAULT_IS | 350 / 254 / 219 | llm |
| Option | 224 | | PART_OF / ALTERNATIVE_TO / IGNORES | 175 / 66 / 43 | llm |
| Page / Section / Object | 110 / 11 / 54 | | INCOMPATIBLE_WITH / REPLACED_BY | 32 / 14 | llm (1 153 cạnh) |
| Method / Component / Library / Mode / Event | 109 / 89 / 52 / 42 / 33 | | MENTIONED_IN / RELATED | 1 690 / 740 | derived (2 430 cạnh) |

Tổng 1 593 node / 4 825 cạnh; index graph: 107 lời gọi (+3 lời gọi smoke test), 122 451 / 80 255 token, **$0,1911**.

- **Tỉ lệ triple bị loại** (1 170 triple thô): sai ontology **0,8%** (9, ví dụ `SUPPORTS`, `RECOMMENDED_BY`, `USE`), sai evidence **0,7%** (8), thêm 10 triple có type lạ được ép về `Feature`. Các triple sai evidence đều trích *header của prompt* (`"Section: examples"`, `"Page title: Shipment lanes…"`) chứ không phải trang, nên bộ lọc bắt đúng.
- **3 triple hữu ích nhất:** `map mode -[INCOMPATIBLE_WITH]-> open combos` ("You can't open combos in map mode…", basics-map-mode — đúng đáp án q09); `PDF chart export -[REQUIRES]-> PDFKit` [about-security] đứng cạnh `PDF Export -[REQUIRES]-> None` [features-pdf-export] — mâu thuẫn q11 hiện ra ngay trong graph; `bind() events system -[REPLACED_BY]-> on() events system` [basics-events-basics].
- **Triple sai lọt lưới:** `Nexus -[REQUIRES]-> third party plugins` với evidence "The only features requiring third-party plugins are optional to use." [basics-architecture] — câu gốc nói *chỉ tính năng tuỳ chọn* mới cần plugin, triple đảo nghĩa thành "Nexus cần plugin". Tương tự `core library -[IGNORES]-> third-party dependencies` dùng `IGNORES` để mã hoá phủ định. Lọt vì `evidence_ok` chỉ kiểm câu trích *có trong trang*, không kiểm triple có *được câu đó hỗ trợ* hay không.

## 6. GraphRAG

- **q11:** seed = `ent:pdf export`, `ent:require`, `ent:nexus` (hai seed sau là nhiễu từ thực thể quá chung) + 3 trang BM25. Subgraph 2 hop: 249 node, 461 cạnh, chạm 39 trang (có cả `features-pdf-export`). Passages chọn 6 trang: about-security, third-party-libraries, basics-architecture, basics-loading-data, graph-nexus, installing-…-rollup — **không có** `features-pdf-export`, nhưng fact `PDF Export -[REQUIRES]-> None [graph-nexus-features-pdf-export] "None. The PDF writer is built into Nexus…"` lọt top-40 nên câu trả lời graph nêu rõ mâu thuẫn. Flat top-6 thì có **đủ 3 trang gold** (third-party-libraries, about-security, architecture, graph-nexus, chart-export, pdf-export) nhưng vẫn trả lời một phía "Yes — PDF export requires third-party libraries": recall đủ chưa chắc khiến generator nhận ra mâu thuẫn; facts đặt cạnh nhau thì có.
- **Bỏ hub cut-off** (`HUB_DEGREE = ∞`): subgraph q11 tăng lên 503 node / 1 103 cạnh (×2), đi xuyên các hub như `page:graph-nexus-api-signatures` (bậc 208), `graph-nexus-api` (127), `basics-map-mode` (124), `basics-combos` (123). Nhưng context **giống hệt** (2 754 token, cùng 6 trang) vì `MAX_FACTS=40` + `_edge_score` vẫn giữ cùng các fact khớp câu hỏi → câu trả lời không đổi. Ở cấu hình này cut-off tiết kiệm tính toán chứ không cứu chất lượng; nó sẽ quan trọng nếu tăng `MAX_FACTS` hoặc xếp hạng fact yếu hơn.

## 7. Benchmark

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 42% | 0% | 2.56 | 1.0 | 51 / 105 | 0.0002 | 0 |
| flat | 98% | 93% | 1.94 | 1.0 | 1004 / 78 | 0.0004 | 0 |
| agentic | 94% | 92% | 3.86 | 2.1 | 1696 / 133 | 0.0007 | 0 |
| wiki | 90% | 98% | 2.14 | 1.0 | 3517 / 67 | 0.0010 | 0 |
| graph | 96% | 88% | 2.25 | 1.0 | 2722 / 81 | 0.0008 | 0 |
| hybrid | 98% | 96% | 2.25 | 1.0 | 2814 / 81 | 0.0009 | 0 |

Theo loại (closed / flat / agentic / wiki / graph / hybrid): aggregation n=2: 0 / 75 / 50 / **100** / 75 / 75 · conflict n=1: 0 / 100 / 100 / 100 / 100 / 100 · cross_component n=3: 67 / 100 / 100 / **17** / 100 / 100 · multi_hop n=4: 62 / 100 / 100 / 100 / 88 / 100 · single_hop n=13: 38 / 100 / 96 / 100 / 100 / 100 · unanswerable n=2: 50 / 100 ×5.

1. **Thắng theo loại.** *single_hop / unanswerable:* mọi hệ có retrieval ≈ 100%, flat rẻ nhất. *aggregation:* wiki thắng nhờ q07 — bài `graph-analysis` đã gom đủ betweenness + PageRank (có hướng) và eigencentrality (không hướng); flat/graph/hybrid thiếu betweenness (0,5), agentic bịa "Degree" (0). *cross_component:* wiki thua nặng (17%): q09, q10 trả lời "The documentation does not cover this." vì bước biên dịch (≤ 10 facts/trang) làm rơi chi tiết "combos đóng khi sang map mode", "view3d bị bỏ qua khi có map". *conflict (q11):* judge cho cả 6 hệ 1 điểm, nhưng kiểm tay chỉ wiki/graph/hybrid thực sự nêu mâu thuẫn; flat/agentic chọn một phía (đúng ra 0,5). *multi_hop:* graph 88% vì q23 lấy nhầm chunk layout-basics nên thiếu "lens"; hybrid bổ sung chunk BM25 và gỡ lại.
2. **Recall giải thích accuracy kém.** 7 trường hợp recall = 1 mà vẫn < 1 điểm (q07 ×4 hệ, wiki q09, wiki q14, agentic q13), và 13 trường hợp recall < 1 mà vẫn 1 điểm (flat q09/q10/q18 recall 0,5). Wiki có recall cao nhất (98%) nhưng accuracy thấp nhất trong nhóm có retrieval, vì "pages" của wiki là slug được *trích trong bài wiki*, không phải văn bản gốc — trang có mặt nhưng chi tiết đã mất khi biên dịch.
3. **Hoà vốn.** N = chi phí index / (chi phí/câu của flat − chi phí/câu của hệ đó). Wiki đắt hơn flat $0,00061/câu (context 3 517 vs 1 004 token), graph đắt hơn $0,00044/câu → mẫu số âm → **không bao giờ hoà vốn** về token so với flat (cũng không so với agentic). Chỉ hoà vốn so với phương án nhồi cả corpus (~111K token ≈ $0,028/câu): wiki sau 0,2296 / (0,0277 − 0,0010) ≈ **9 câu**, graph ≈ **7 câu**. Về accuracy, wiki/graph không hơn flat, nên lý do duy nhất để trả tiền index là phát hiện mâu thuẫn (3 mâu thuẫn thật ở mục 4) và câu tổng hợp kiểu q07.
4. **Kiểm tra tay 5 câu — đồng ý 3/5:** flat q07 = 0,5 (đồng ý, thiếu betweenness) · agentic q07 = 0 (đồng ý, bịa Degree) · wiki q09 = 0 (đồng ý, từ chối sai) · **flat q11 = 1 (không đồng ý → 0,5)**: chỉ nêu PDFKit, không nêu mâu thuẫn, trái quy tắc trong `JUDGE_SYSTEM` (agentic q11 cũng vậy) · **agentic q13 = 0,5 (không đồng ý → 1)**: judge trừ điểm vì "priority option… has no effect" ngoài tham chiếu, nhưng câu đó có thật ở `timeline-js-migration` dòng 55. Thiên lệch thấy được: judge *dễ dãi* với câu trả lời tự tin một phía và *phạt* chi tiết đúng nhưng nằm ngoài reference; ngoài ra judge = generator = `gpt-5-mini` nên có rủi ro ưu tiên văn phong của chính mình (Panickssery et al. 2024) và ưu tiên câu dài (Zheng et al. 2023). Sau sửa tay: flat 96%, agentic 94%.
5. **Ý nghĩa thống kê** (bootstrap 1 000 lần trên 25 câu, KTC 95% của hiệu accuracy): flat − closed_book [+40, +72] điểm %; flat − agentic [0, +10]; flat − wiki [−2, +20]; flat − graph [0, +6]; hybrid − flat [0, 0] (điểm từng câu trùng hệt). Chỉ khác biệt "có retrieval vs không" là chắc chắn; giữa 5 hệ có retrieval chưa đủ bằng chứng. Nhóm multi_hop + cross_component + conflict (n=8): flat 100%, hybrid 100%, graph 94% → **không đạt bonus "graph thắng"** (kể cả sau sửa tay q11: hybrid 100% vs flat 94%, chỉ +6 điểm %).

**Giới hạn:** 25 câu, 1 lần chạy (cache cố định kết quả), judge cùng model với generator, cả hai tầng cùng một model nên không đo được lợi ích của fast/strong, `reasoning_effort=minimal` có thể làm yếu cả judge lẫn trích triple. Giá dùng giá niêm yết gpt-5-mini (0,25 / 2 USD per 1M token) đặt trong `.env`, không phải placeholder. Benchmark tốn thêm ~$0,10 (chưa tính judge).

## 8. Khuyến nghị

> *"Với một bộ tài liệu SDK thật của công ty, tôi sẽ chọn **flat RAG trên `heading_chunks` + BM25** làm đường trả lời mặc định, cộng **compiled wiki chạy offline như một công cụ lint tài liệu**, vì…"*

Flat đạt 98% (96% sau kiểm tay) với chi phí và latency thấp nhất ($0,0004, 1,9 s), và không hệ nào hơn nó có ý nghĩa thống kê. Wiki/graph không bao giờ hoà vốn về token so với flat, nhưng wiki phát hiện được 3 mâu thuẫn thật (PDF, Leaflet, obfuscation) chỉ với $0,23 — giá trị thật nằm ở việc sửa tài liệu, không phải ở lúc trả lời. Nếu người dùng hay hỏi câu "A có cần/hỗ trợ B không" thì nên dùng hybrid (+$0,0005/câu): q11 cho thấy chỉ khi các fact từ nhiều trang đặt cạnh nhau thì generator mới nêu mâu thuẫn. Agentic không đáng dùng với corpus nhỏ, gọi tên API rõ ràng như thế này.

## 9. Bonus: Global summaries (Microsoft GraphRAG Global Search)

- **Cài đặt (`kb/graph_rag.py`):** Chiếu đồ thị tri thức thành đồ thị vô hướng (bỏ cạnh cấu trúc `SKIP_RELATIONS`, trọng số `llm=3`, khác `=1`), gom cộng đồng bằng `nx.community.louvain_communities(seed=42)` thu được **30 cộng đồng** (kích thước ≥ 3 theo `min_size`, cộng đồng nhỏ nhất thực tế 8 node, phủ 1 528 node). Bước index tóm tắt từng cộng đồng (`--build-global`) tốn **30 lời gọi**, 82 044 / 38 087 token, **$0,0967** (đã lưu trong `out/index_costs.json`). Bước hỏi (`global_answer` / `graph_global`) chạy map-reduce: 30 lời gọi `fast` lọc điểm liên quan + trích ý theo từng cộng đồng, rồi 1 lời gọi `strong` tổng hợp câu trả lời.
- **Đo trên 2 câu `aggregation` (`q07`, `q21`):**

| Câu hỏi | `flat` | `wiki` | `graph` (local) | `graph_global` | Recall (`graph_global`) | Chi phí / câu (`graph_global`) |
|---|---|---|---|---|---|---|
| `q07` (centrality direction) | 0,5 | 1,0 | 0,5 | **0,5** | 100% | $0,0115 (31 calls, 34,3K in) |
| `q21` (≥5 ngôn ngữ WebGL không hỗ trợ) | 1,0 | 1,0 | 1,0 | **0,0** | 100% | $0,0099 (31 calls, 33,4K in) |
| **Trung bình `aggregation` (n=2)** | **75%** | **100%** | **75%** | **25%** | **100%** | **$0,0107** (~26× `flat`) |

- **Ghi chú đọc `out/benchmark.md`:** dòng `graph_global` trong bảng chính (accuracy 25%) chỉ tính trên 2 câu `aggregation` (q07, q21), không phải 25 câu, nên không so ngang được với các hệ khác trong bảng đó. Latency 47,45 s ở bảng là max(thời gian thực, tổng thời gian LLM): 31 lời gọi chạy song song cộng lại ~47 s, còn thời gian chờ thực tế mỗi câu là 13–15 s.
- **Nhận xét:** Dù `graph_global` đạt recall 100% trên cả hai câu, chất lượng tóm tắt bị mất chi tiết (lossy compression): ở `q21`, đoạn trích trang khi tóm tắt cộng đồng bị cắt ở 1 200 ký tự nên danh sách 17 ngôn ngữ bị rụng chỉ còn 3 ví dụ (Hindi, Thai, Urdu) → 0 điểm. Ở `q07`, `graph_global` tìm đủ PageRank, Betweenness và Eigenvector nhưng kèm thêm Closeness/Degree từ `examples-centrality` nên bị judge trừ xuống 0,5. Ngoài ra chi phí map-reduce (31 lời gọi/câu, ~33,8K token vào, 13–15 s) cao gấp ~26 lần `flat` trên corpus 110 trang, cho thấy Global Search chỉ hợp khi câu hỏi thực sự cần tổng hợp chủ đề rộng across-corpus mà chunk retrieval không chạm tới, chứ không thay thế được chunk nguyên văn cho câu liệt kê chi tiết.
