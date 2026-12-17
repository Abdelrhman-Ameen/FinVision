# FinVision local RAG comparison

November 29, 2026 · RTX 3080 Laptop GPU with 16 GiB VRAM · Ollama 0.34.4

## Setup

The runs used Qwen 3.5 9B Q4_K_M and Gemma 4 12B Q4_K_M. Both used an 8,192-token context. Ollama loaded one model at a time and received a warm-up before timing. Timings report the median wall-clock time per turn, including failed turns. The initial model load is excluded.

- Fixed evidence used the same nine factual turns, previous user questions, and ordered excerpts for both models. It called the application's answer generator directly without retrieval, evidence review, or web search. Several excerpts included similar figures for other periods or groups.
- Live runs used the FastAPI chat endpoint, the same nine factual turns and five calculation turns, and the same local index with 91,848 records. Each model handled intent classification, follow-up resolution, answer generation, and semantic evidence review. The backend performed arithmetic. Exa ran against the public web. The query and returned sources could vary by run or model.
- A factual turn counted when it returned the requested figure, with the correct scope and unit, and a source that supported it. A calculation turn counted when it returned the correct result or identified the missing input or inconsistent units and avoided asserting a numerical result.

## Results

| Measurement | Qwen 3.5 9B | Gemma 4 12B |
| --- | ---: | ---: |
| Correct with fixed evidence | 9/9 | 9/9 |
| Median with fixed evidence | 1.77 s | 1.73 s |
| Correct facts in the live run | 6/9 | 7/9 |
| Correct calculation or clarification | 5/5 | 5/5 |
| Fully correct in the live run | 11/14 | 12/14 |
| Median across all live turns | 3.61 s | 3.47 s |
| Median across the six web facts both got right | 6.67 s | 7.91 s |

Both models read the fixed evidence accurately. The one-turn difference in the live run came from search, routing and interpreting returned passages. The live timings include early failures. Comparing the six shared successful factual requests controls for which questions succeeded.

- **Qwen** searched for the first Suez Canal figure and the net-tonnage follow-up but returned neither. It found the right duration for the population follow-up yet described it as both a million and 500,000, so that answer was scored partial.
- **Gemma** asked for clarification without making a web call on the first Suez Canal question. On the population follow-up it cited a passage with several intervals and chose 82 days for the last 500,000. The correct interval was 154 days. The earlier `*-before-date-filter.jsonl` files show results before evidence from an unrelated release date was filtered out.
- **Arithmetic** passed all five checks with both planners. The backend returned EGP 5,000 per installment for an all-in EGP 75,000 over 15 months and EGP 26,000 in operating cash surplus. It requested missing terms for an installment purchase and blocked incompatible currencies and time bases.

Ollama's runner logs show all language-model layers went to the GPU for both runs. Its Gemma `size_vram` API value appears to omit the language-model CUDA buffer and is unsuitable for comparing total memory. The runner logged CUDA model buffers of 4,812 MiB for Qwen and 7,024 MiB for Gemma, excluding other allocations.

The project test directory passed all 110 tests. The workspace `tmp` folder contains ad hoc and vendored tests that are outside the project suite.

## References for factual questions

- Remittances in FY 2024/2025 and June 2025. [Central Bank of Egypt release](https://www.cbe.org.eg/en/news-publications/news/2025/08/26/09/42/remittances-of-june-2025)
- Vessels attracted by the 2025 incentives, the revenue from those vessels, and their net tonnage. [Suez Canal Authority release](https://www.suezcanal.gov.eg/English/MediaCenter/News/Pages/Sca_10-2-2026.aspx)
- Domestic population on April 5, 2025 and days taken for the latest increase of 500,000. [State Information Service release citing CAPMAS](https://sis.gov.eg/en/media-center/news/egypts-population-witness-500k-increase-in-5-months/)
- Change in mobile and fixed internet use in a 24-hour period in Ramadan 2024 compared with Ramadan 2023. [National Telecom Regulatory Authority release](https://www.tra.gov.eg/الجهاز-القومي-لتنظيم-الاتصالات-يصدر-م-4/)

The JSONL results in this directory preserve every prompt, response, citation, search status and latency. Model metadata records the exact tag, digest and active index.
