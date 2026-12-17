# Payroll stress test · research starter

Can the same month close above a cash floor while the business crosses it on payday? Can one partial collection protect the floor if any one customer pays late?

This is a synthetic reference experiment for Tarek. It runs offline and does not implement an application endpoint. Use it to challenge the method before packaging it. Ahmed owns product design, browser code and HTTP. Abdelrhman owns the original monthly calculations. No money moves.

## Reproduce it

Open [payroll.html](payroll.html) locally in a browser. From the repository root use CPython 3.12 with assertions enabled. The scripts use only the standard library.

~~~bash
python research/payroll/demo.py
python research/payroll/audit.py
python research/payroll/compare.py
~~~

- The demo reads the [baseline](../../contracts/examples.json), reconciles the February totals and checks the boundary examples below. The dates and split into invoices are invented. The browser is a stand-alone copy of this one exercise.
- The audit uses seed 421709. For each small ledger it independently enumerates fixed sets of late payers, then replays the events. For a breach it enumerates every eligible invoice, day and positive integer amount through its cap. It checks the peak gap, all winning invoice IDs and the latest day for each minimum plan.
- The comparison uses seed 943050. Each of seven case families has 2,000 draws with 1–10 receipts, 1–6 payments and 1–3 allowed late payers, capped by payer count. Families vary shared customers, date collisions, caps and the timing of payments or delays. Inspect [the generator](audit.py) before citing results. Machine timings vary.

## Try to break it

The business starts with EGP 450,000 and a floor of EGP 200,000. Model all February payments as a single EGP 330,000 payroll on day 15. The founder expects EGP 250,000 in total receipts. Every case closes at EGP 370,000.

| Payer | EGP | Expected day | Late day | Earliest secured day | Cap in EGP |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 70,000 | 4 | 20 | 2 | 50,000 |
| B | 50,000 | 12 | 24 | 7 | 50,000 |
| C | 65,000 | 22 | 27 | 10 | 50,000 |
| D | 65,000 | 25 | 25 | 25 | 0 |

1. Set the amount to zero. If A pays late, only B clears before payroll. The low is EGP 170,000. If B pays late, the low is EGP 190,000.
2. Try securing EGP 30,000 from A by its expected day. A's own delay is covered. If B is late the business still misses the floor by EGP 10,000 because A's original receipt was already counted.
3. Find the minimum. Move EGP 30,000 of C to clear by February 14. C's remaining EGP 35,000 still follows its original timing. The worst balance is exactly EGP 200,000. One piastre less fails by one piastre. One day later misses payroll under debit-first ordering.
4. Allow two delays. If A and B both pay late, the gap is EGP 80,000 before any change. Even the best single capped collection leaves EGP 30,000. Decline to offer a complete fix.

## Why a single amount per invoice suffices

Use integer piastres. All debits on a day settle before all credits. All receipts arrive within the month. A stress case selects up to K distinct payers whose unsecured receipts move to their late dates. All invoices from a payer move together. The amount secured is removed from the original receipt. It clears unconditionally between the earliest permitted and expected dates. Limits are continuous in whole piastres from zero to the cap. No fees, interest, discounts, split actions or payment delays are allowed on the debit side.

At each payment cut, compute the on-time balance. For each payer sum the unsecured amounts expected strictly before the cut but late on or after it. Subtract the largest K such sums. This gives the exact lowest balance at this cut. The outer minimum over cuts and the minimum over payer subsets commute. A different subset may attain each cut, so replay a single fixed subset to illustrate a concrete failure. Connecting unrelated minima would invent a path.

Let G be the largest positive deficit over all cuts. Any single secured amount x improves a fixed path at a fixed cut by either zero or x. Thus x must be at least G. If x works then G works at the same date, since every originally deficient cut must benefit and its deficit is at most G. A successful amount must clear before the first possible breach. Delaying its clearance up to the earlier of the due day and the day before that first breach cannot hurt a deficient cut. Re-evaluate all cuts and customer groups for each eligible invoice at this date. Prefer the latest successful date, then the stable invoice index. No breach, no feasible single action and missing information are distinct outcomes.

## Exploratory results

| Check | Observations |
| --- | --- |
| Exhaustive audit | 10,000 small ledgers, no discrepancies. 3,281 already covered, 912 repairable, 5,807 without a single repair |
| Larger synthetic run | 14,000 ledgers. 4,382 already covered and 9,618 with a possible breach. 2,620 met the initial amount and date filter. 2,251 had a verified single collection |
| Single attempt with identical cap, gap and timing rules | Largest eligible invoice worked in 2,057 cases, earliest due in 1,775, highest cap in 2,008, largest grouped exposure at the worst cut in 2,102 |
| Difference | Checking all eligible choices found 194 additional valid plans over largest first and 149 over the grouped rule. In 1,287 repairable cases there was a choice of multiple eligible invoices |

These comparisons measure the cost of stopping after one choice. A heuristic that retries every eligible choice with the same verifier should match the solution count. Report evaluation counts and latency against that stronger baseline. The 14,000-case run verifies proposed actions by replay. Exhaustive amount and date search applies to the separate 10,000-case audit. Both runs are exploratory. There is no estimate of how often customers pay late or whether a negotiation succeeds.

Use synthetic inputs only. This starter assumes valid data and a full ledger. An agreed clearing date is a hypothetical condition, never an instruction to transfer funds. A business would need to confirm settlement dates, holidays and commitments. If data are missing or settlements cross a month boundary, withhold the result. The Polish bankruptcy benchmark and annual WDI observations cannot calibrate this test.

## Context and prior work

[Budgeted uncertainty](https://www.robustopt.com/references/Price%20of%20Robustness.pdf) and [cash planning with payment delays](https://www.sciencedirect.com/science/article/pii/S0377221724003965) are established subjects. Test the narrower contribution of a verifiable smallest single collection with grouped customer delays, a fixed month close and a replayable failure. [OECD coverage of SME finance in Egypt](https://www.oecd.org/en/publications/2025/06/sme-and-entrepreneurship-policy-in-egypt_cc4bfa71/full-report/the-business-environment-for-smes-and-entrepreneurship-in-egypt_cb33b535.html) motivates the user setting. Local usefulness still needs independent validation.
