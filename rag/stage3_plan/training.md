# Training and compute runbook

[Stage 3 plan](README.md) · [Evaluation](evaluation.md) · [Model behavior observed locally](diagnostics.md)

**Design only.** No weights, paid resources, production settings or customer exports were changed. The pilot trains a text-only planner under supervision. Free-form model answers, private company inputs and evidence judgments are out of scope.

## 1 · Choose the correct base

| Role | Immutable input | Consequence |
| --- | --- | --- |
| Deployed comparator | Ollama `qwen3.5:9b` Q4_K_M, digest recorded in [diagnostics](diagnostics.md) | Preserve the production alias and prompt. Treat it as an independent reference. Its tag does not establish the exact conversion lineage. |
| Preferred trainable base | [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B/tree/c202236235762e1c871ad0ccb60c8ee5ba337b9a), 19,306,216,416 weight bytes in the index | BF16 LoRA on approved hardware. Build a matched untuned artifact from exactly this revision. |
| Local contingency | [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B/tree/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a), 9,319,737,856 weight bytes | First test the training pipeline with fictional rows. Any quality claim requires its own 4B control and comparison with the deployed 9B graph. |

Both upstream cards carry Apache 2.0 terms. Verify the exact license, notices and redistribution permissions of every derivative before release. Train from reviewed safetensors. The live Ollama GGUF is for inference. Match publisher revision, tokenizer, prompt and decoding as closely as possible. Quantization, prompt changes and model-size changes are separate treatments.

**Why LoRA first.** The [Qwen3.5-specific Unsloth guide](https://unsloth.ai/docs/models/qwen3.5/fine-tune) warns about 4-bit training differences and estimates about 22 GB VRAM for 9B BF16 LoRA and 10 GB for 4B with its stack. These are indicative, workload-specific figures. Reserve single-GPU headroom, preferably 40–80 GB for the reference implementation. [QLoRA](https://arxiv.org/abs/2305.14314) remains a fallback experiment if measured resources demand it. Test NF4, double quantization and BF16 compute against a separately pinned 4-bit control and the final serving artifact. Never assume a cheaper run or a successful load implies acceptable numerical behavior.

The observed laptop has an RTX 3080 Laptop GPU with 16 GiB, about 7.8 GiB free at inspection while services were active. WSL2 was present. Free memory and available disk can change. Leave the running server alone. Schedule a separate GPU window, confirm BF16 support, reserve recovery capacity and check CUDA, RAM and disk before loading weights. A 4B trial on this machine is conditional. Do not attempt an in-place 9B BF16 training run on 16 GiB. Budget at least 100 GB of free temporary storage for a 9B workflow with cached weights, checkpoints, a merged copy and conversions. Confirm actual sizes and choose a separate location before download.

## 2 · Freeze a reproducible environment

1. Use a separate Linux or WSL2 training environment. Do not install training packages in the FinChat runtime. Start from a supported PyTorch CUDA build with BF16, [Transformers v5 with Qwen3.5 support](https://huggingface.co/docs/transformers/en/model_doc/qwen3_5), [PEFT](https://huggingface.co/docs/peft/en/package_reference/lora), Accelerate, [TRL](https://huggingface.co/docs/trl/en/sft_trainer), Datasets and Safetensors. Use `Qwen3_5ForCausalLM` and the matched tokenizer for text only. No image processor, external teacher or hidden reasoning.
2. Pin exact dependency versions after testing import, frozen forward, backward, save, resume, merge and conversion. Capture container digest, Python, CUDA, driver, GPU model, attention kernel, package lock, model and tokenizer hashes, adapter target list, seeds, branch and commit. Abort on incompatible keys or unexpected trainable weights. Avoid executing downloaded dataset scripts or arbitrary model code. Disable external tracking and network access on the training worker.
3. Use a read-only manifest with an explicit allowlist of training files. Only the current approved synthetic messages may reach the collator. Refuse extra fields, unknown tool schemas or cross-split examples. The optional customer lane stays disabled. The blind evaluation service remains separate.

## 3 · Match the runtime prompt and labels

The live [structured call](../generation.py#L382) sends system and user messages with JSON Schema constraints at decode time, `think=false`, temperature 0, `num_ctx=8192` and `num_predict=600`. Do not inject unrelated tool XML, chain-of-thought text or a solution in the user input. Use the pinned [chat template](https://huggingface.co/docs/transformers/main/chat_templating) with `enable_thinking=False`. Tokenizer and template files matched across the two checked revisions. Verify again at run time and against the actual serving template.

| Positive diagnostics, 48 rows each | Full sequence tokens, min / median / max | Completion tokens, min / median / max |
| --- | --- | --- |
| Current list | 1,061 / 1,079.5 / 1,102 | 42 / 43 / 44 |
| Revised list | 1,160 / 1,178.5 / 1,201 | 42 / 43 / 44 |
| Initial ID dictionary | 1,115 / 1,133.5 / 1,156 | 48 / 49 / 50 |

A local template and tokenizer preflight checked 14 registry examples and 144 rendered contrast examples. A 1,024-token cap is too short for every full sequence in the table. The 144 prefix token counts matched the corresponding Ollama prompt counts exactly. This does not establish token-by-token identity or measure the final dataset.

- Render the prefix with the generation prompt and the complete conversation with the reviewed assistant JSON. Verify that prefix token IDs match exactly. Check for duplicate special tokens. Mask the prefix including any empty thinking preamble, system, user and padding with `-100`. Supervise the assistant JSON and the exact message terminator. Exclude trailing template whitespace outside the completion.
- The inspected template has no generation-block tags. Do not blindly switch on assistant-only loss. Prefer a tested prompt/completion collator or explicit labels and inspect decoded unmasked tokens. The checked `<|im_end|>` token is 248046, while the text config lists 248044 as EOS. The local GGUF metadata declares EOS 248046 and padding 248044. Check generation config, model stop strings and tokenizer on the actual build. Do not impose a generic EOS or ignore a real stop token just because it resembles padding.
- Start at 2,048 tokens with packing off. Measure p50, p95, p99 and maximum on all accepted rows including long conversation histories. Use a separately profiled 4,096 or 8,192 bucket if necessary. Stop on any silent truncation or empty target, and align the runtime's own history budget. A new schema requires rebuilding the token audit.
- Require that decoded target tokens reproduce the exact JSON object and stop. Verify the training harness never sees the expected Decimal result, reviewer note or future turn. Evaluate schema-constrained decoding on the deployed stack and unconstrained JSON validity separately.

## 4 · One deliberately small supervised run

| Parameter | Proposed starting point |
| --- | --- |
| Adapter | BF16 LoRA, rank 8, alpha 16, dropout 0.05, bias off, causal LM |
| Explicit targets | All 32 text MLPs, `gate_proj`, `up_proj`, `down_proj`. Add `q_proj` and `v_proj` on eight full attention layers, and `in_proj_qkv` on 24 linear attention layers. |
| Optimizer | AdamW, learning rate 5e-5, cosine decay, three warm-up updates, gradient norm clipped to 1.0, weight decay 0.01 |
| Batch | One sequence per device, one GPU, accumulate 16, no packing, dynamic padding, gradient checkpointing on, KV cache off during training |
| Schedule | 800 accepted rows, one epoch, 50 optimizer updates. Save and evaluate at updates 10, 25 and 50. Seed 41 first. Confirm promising development results with seed 97 before locking a candidate. |
| Default stop | Halt on NaN/Inf, label or source mismatch, privacy issue, unsafe output, resource cap or non-reproducible resume. Save only approved artifacts. |

The [9B model index](https://huggingface.co/Qwen/Qwen3.5-9B/blob/c202236235762e1c871ad0ccb60c8ee5ba337b9a/model.safetensors.index.json) and [4B index](https://huggingface.co/Qwen/Qwen3.5-4B/blob/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a/model.safetensors.index.json) each contained 136 named target matrices for this proposal. Enumerate exact loaded text-layer names first. The [reference implementation](https://github.com/huggingface/transformers/blob/main/src/transformers/models/qwen3_5/modeling_qwen3_5.py) includes gated queries. For this layout, summing rank × (input + output) per target estimates 16,056,320 trainable parameters on 9B and 12,025,856 on 4B. Validate counts against the pinned implementation. Freeze embeddings, final head, base, vision, MTP and unrelated components. Stop if the module names change or any other parameter receives gradients.

**Before the paid experiment**, run a tiny 8–16 example overfit check on separate disposable fictional fixtures after sign-off. Require finite loss, nonzero gradients only where intended, exact target reconstruction, no prompt leakage and successful reload. Throw away those weights and reinitialize from the pinned base. Warm the real sequence-length buckets and time a representative optimizer step including forward, backward and optimizer work across all microbatches. Track input and supervised tokens, examples/sec, peak memory, power or cost and wall time. The loss curve helps diagnose the run. Select on development behavior and safety.

## 5 · Estimate time and cost before provisioning

Use the exact sum of processed tokens including padding or measured step time. Do not substitute an Ollama generation speed for training throughput.

- Estimated training hours = total tokens per epoch × epochs / measured training tokens per second / 3,600.
- Budget separately for setup, calibration, evaluation, checkpoints, export, storage, idle allocation, bandwidth, taxes, any second seed and failed runs.
- **Illustration only.** 800 × 1,200 × 1 = 960,000 total tokens. At a hypothetical 100 training tokens/sec the epoch takes 2.67 h. Add 0.50 h overhead and the estimate becomes 3.17 h. At 50 tokens/sec it becomes 5.83 h including that same overhead. No GPU training throughput was measured during planning.

On 18 December 2026 the [Azure Retail Prices API](https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices) returned the following Linux pay-as-you-go meters for [Standard_NC24ads_A100_v4](https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/gpu-accelerated/nca100v4-series) with one 80 GB GPU. These exclude Spot, Windows and extras. Recheck the subscription offer, region, allowed SKU and both family and regional [quota](https://learn.microsoft.com/azure/virtual-machines/quotas) before use.

| Region | USD per VM hour | 4 allocated hours | 8 allocated hours |
| --- | ---: | ---: | ---: |
| [East US meter](https://prices.azure.com/api/retail/prices?%24filter=armRegionName+eq+%27eastus%27+and+armSkuName+eq+%27Standard_NC24ads_A100_v4%27+and+priceType+eq+%27Consumption%27) | 3.673 | $14.69 | $29.38 |
| [West Europe meter](https://prices.azure.com/api/retail/prices?%24filter=armRegionName+eq+%27westeurope%27+and+armSkuName+eq+%27Standard_NC24ads_A100_v4%27+and+priceType+eq+%27Consumption%27) | 4.775 | $19.10 | $38.20 |

The stated $100 student credit is unverified. A remaining balance does not guarantee GPU availability, sufficient vCPUs, permission to transfer data or coverage of ancillary charges. Before paid use, require an approved spending limit, permitted region and enough credit. Proposed initial limit is **$25 total for the first experiment window**, with at most four allocated GPU hours, a reserved allowance for non-compute costs, an external automatic deallocation timer and a manual stop check. If the estimate exceeds the cap, reduce scope or reschedule. A budget alert cannot enforce a cutoff. Verify [deallocation](https://learn.microsoft.com/en-us/azure/virtual-machines/states-billing), inventory remaining disks and snapshots and remove only approved temporary resources. No cloud resource is required to prepare data or run the current model probes. Use only reviewed synthetic data approved for cloud processing in any cloud run.

## 6 · Preserve the serving contract

1. Keep a frozen untouched base, restricted adapter, configuration and training manifest. Save hashes and test adapter-off parity. Confirm the adapter's base revision exactly.
2. Compare BF16 base, adapter-on and merged output. Merge once against the correct full-precision base, then use a pinned compatible conversion tool to build both untuned and merged GGUF artifacts with identical Q4_K_M settings. Verify tokenizer, stop tokens and template. If text-only export is unsupported, keep the experiment offline or use a validated compatible runtime. Do not assume native adapter import works for this architecture. Consult [Ollama import](https://docs.ollama.com/import) and [Modelfile](https://docs.ollama.com/modelfile).
3. Create a separate immutable alias for the experiment. The current [planner configuration](../app.py#L185) can affect several contracts. Isolate the candidate by the `ToolPlan` call site behind an off-by-default feature flag. Keep the original model for answer generation, evidence verification, context and other contracts. No extra model call in normal use. Measure cold loads and swaps if both artifacts compete for VRAM.
4. Evaluate the exact runtime candidate, base and deployed comparator via the [release protocol](evaluation.md). Any mismatch in schema, memory, privacy, results or stop behavior returns to review. Prove that disabling the feature flag restores the original digest, prompts, tool policy and regression behavior.
