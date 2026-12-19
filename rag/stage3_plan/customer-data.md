# Customer data and model improvement

[Stage 3 plan](README.md) · [Current feedback flow](../README.md#stage-210-reviewed-feedback) · [Source register](sources.md)

## What can cross each boundary

**Pilot v1 uses zero customer records, reports or linked templates.** It can proceed with independently reviewed fictional cases, including owner-supplied synthetic batches. People may still report issues. No continuous learning, nightly ingestion of chats, automatic preference training or online updates are proposed.

| Input | Permitted improvement workflow | May reach an offline trainer? |
| --- | --- | --- |
| Private upload, company JSON, cash flow, scenario or profile | Authorized, local company calculation and display only. Personalization stays inside that tenant's authorized evidence path. | Never for shared weights, including redacted files, embeddings or paraphrases. |
| Public question, conversation, generated answer, retrieved private text or logs | Process for the requested service within its own retention policy. Do not repurpose or sample. | Never. No external teacher or judge. |
| Category report | Triage the reported problem under the stated purpose. | Never. |
| Diagnostics opt-in | Reproduce an issue with the allowed fields, route it to the correct engineering team and fix the component. | Never. No example selection or expansion based on these records. |
| Separate training opt-in on an eligible public turn | After explicit reasoning classification, choose one existing independently written, synthetic scenario that exhibits the failure class. | Future optional lane only. The reviewed synthetic messages alone could enter a run. No report fields are trainer inputs. |
| Independently created fictional scenario | Independent task inventory, synthetic facts and a clean team provenance record. | Yes after two-person review, rights checks, split and executable verification. Never fabricate customer reports to authorize synthetic data. |

### Example of a permitted future case

A consenting public user flags an incorrect growth calculation. A reviewer reproduces a role reversal using fictional values, isolates a model interpretation failure, then selects an independently approved example of growth in the relevant language. Neither the original question nor the customer's figures are needed. If the engine accepted unlike units, fix the engine. If a source was stale, refresh the source. If a public search leaked sensitive material, stop the affected path and investigate. None of these last three is a training signal.

The current registry includes only eight calculation plans and six evidence verdicts. The first planner adapter cannot consume evidence rows. All existing registry examples are exposed development cases and quarantined for this plan. Any future eligible example needs a new independent family, code review, tests and exact approval under its current schema. Do not generate fifty variations from one opt-in.

## Current implementation and its limits

- [Projection and tickets](../feedback.py) limit the report to a closed vocabulary. The current service grants eligible single public turns a short-lived ticket. Tickets expire after 15 minutes or eviction. The optional diagnostic projection may include language, public source IDs, route and limited terms. It omits transcript text and raw amounts. Treat even this projection as sensitive. Pattern filters are imperfect.
- [Storage](../feedback_store.py) uses a local encrypted report body and a 30-day expiry, with clear operational metadata. [Review](../review.py) and [candidate generation](../stage3.py) operate locally. Deletion, expiry and rejection invalidate the managed export. The CLI can approve one digest and deduplicate by template. One operator can currently perform every action. This is insufficient for customer-facing deployment.
- The current manifest includes both `sha256` and `approvals`. `Store.load_stage3(expected_sha256)` rebuilds from live approvals and checks the file's size, digest and bytes. Its caller does not supply the expected approval-set digest. Different approval sets can yield identical JSONL when cases use the same template. Bind both digests, the policy version, validity time and run ID atomically before enabling this lane. A digest alone does not authenticate the reviewer.

### Optional future process

1. **Before collecting anything new**, issue a separate, plain-language notice for the exact purpose. Explain categories, storage, retention, recipients, location, how to opt out and how to withdraw. No default checkboxes or penalty for refusal. Leave private profiles and multi-turn histories ineligible. A customer's consent cannot authorize somebody else's bank details or third-party content.
2. **Triage locally** via [the existing command guide](../README.md#stage-210-reviewed-feedback). Use `python -m rag.review summary`, `list --state pending`, `show CASE_ID` and classify an independently reproduced reasoning failure. Close or reject unresolved, privacy, abuse, freshness, retrieval and calculator issues without an ML candidate.
3. **Approve the exact artifact.** Propose an eligible registered template, display the final messages, monetary assumptions and oracle, then have a second reviewer attest the same SHA-256. Any change to wording, target, schema or tokenizer contract triggers a fresh review. Do not run unattended approvals. Store the reviewer attestations separately from model inputs.
4. **Verify and quarantine.** Export with `python -m rag.review export`, verify with `python -m rag.review verify EXPORTED_JSONL_SHA256` and use the approved [loader](../feedback_store.py#L272) in a separate restricted worker. Fail closed on unknown fields, tampering, expired approval, missing mapping or unapproved source. Do not scan an export folder. Recheck approval state before every run, resume, evaluation, export and deployment. No customer-linked artifact goes to an external API, telemetry service or cloud GPU in this proposal.
5. **Cap influence.** In a separately approved comparison, replace at most 5% of 800 slots, up to 40 unique approved synthetic planner templates. Use one occurrence per template, one version per family and at most 8 slots per independently authenticated tenant. Use the smaller applicable cap. Today the service cannot enforce tenant identity, so its effective cap is zero. Reject duplicates and keep samples at normal weight regardless of votes. Replace rows only within the same task and language bucket. Report results with and without the entire optional subset.

### Withdrawal, expiry and incident handling

| Event | Required action in the proposed offline system |
| --- | --- |
| Before training | Revoke consent immediately, invalidate snapshot and pending job, purge affected caches, remove the case and rebuild from remaining eligible approvals. Reapprove if the set changes. |
| During training | Revoke the run lease, interrupt the worker, quarantine checkpoint, optimizer state, cached tokens and intermediate files. Restart from an unaffected base with a newly approved manifest. |
| After training, before distribution | Quarantine affected outputs and every derivative. Do not promote. Verify deletions and rebuild from clean data. |
| After serving | Disable the alias and route to a known unaffected release. Trace derivatives through a restricted dependency ledger, notify recipients where required, revoke replicas, invalidate backups on restore, retrain cleanly and repeat evaluation before reinstatement. Do not release linked weights publicly. |
| Purge or restore | Apply the same stop policy to expired approvals. Require a current revocation record before restore. Fail closed if the dependency map is missing. Keep only authorized minimal audit records under an approved schedule. |

Deleting a report cannot reverse gradient updates. The current 30-day window is deliberately restrictive. Under this proposal a dependent release must come out of service when its support expires, even if the question was synthetic. Long-lived shared releases should stay on the independently authored path. Do not lengthen retention merely to keep a model in service.

## Protect the data supply chain

- Separate intake, triage, authorship, approval, training and release privileges. Require authenticated reviewer accounts, independent approvals, tenant isolation, managed keys, transport encryption and a restricted audit ledger. Keep report tokens, fingerprints and tenant identifiers out of public model cards.
- Threats include duplicate voting, many accounts targeting a single trigger, hostile labels, hidden instructions in documents, malicious dataset code, poisoned teacher outputs and restored revoked records. Treat all retrieved text as untrusted content. Inspect Unicode controls without dropping legitimate Arabic. Reject role markers, unexpected tool names, hidden prompts and suspicious near-duplicates. Block untrusted code, shell commands and network access in the training worker.
- Require deterministic oracle, provenance and reviewer agreement. Sample frequency cannot change an accepted label. Inspect source concentration, shifts in function/role distributions and rare phrases linked to unsafe outputs. Revalidate after data or tokenizer changes. Use synthetic sentinel strings, cross-tenant simulation and paired trigger/no-trigger prompts. Any leakage, unexplained bypass, changed source digest or unauthorized training job stops promotion and quarantines descendants.
- Add automated tests for default exclusion, consent downgrade, absent training ticket, replay, expired ticket, duplicate approvals with unchanged bytes, withdrawal at each phase, malicious fields, skipped reviewer, tampered snapshot, poisoned sample burst, restoration after withdrawal, cross-tenant access and attempted external requests. The [existing tests](../tests/test_feedback.py) are a starting point. A mock or synthetic test must never read the real review queue.

### Governance gate

These proposed engineering safeguards need independent compliance review. Before any real customer program, obtain an authorized privacy and legal review of controller/processor roles, lawful purpose, data minimization, rights handling, sensitive financial data, sector rules, age restrictions, recipient terms, location, cross-border transfers and any required permissions. Document applicable retention and incident timelines. Follow Egypt's [Personal Data Protection Center](https://pdpc.gov.eg/en/laws-regulations), its [consent and withdrawal guidance](https://pdpc.gov.eg/assets/pdf-data/Guidelines/DSConsent.pdf#page=12) and [records of processing guidance](https://pdpc.gov.eg/assets/pdf-data/Guidelines/RoPA.pdf). Review [OWASP's poisoning risks](https://genai.owasp.org/llm2026/llm052026-data-and-model-poisoning/) and [sensitive information disclosure](https://genai.owasp.org/llmrisk/llm022025-sensitive-information-disclosure/) alongside the local threat model. Until the gate is signed, use isolated synthetic tests only.
