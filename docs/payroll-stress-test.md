# Which invoice protects payroll?

**Research owner** [Tarek Mohamed](https://github.com/tarek0026) · [UGRF milestone](https://github.com/Abdelrhman-Ameen/FinVision/milestone/5) · [Code and reproducibility notes](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/payroll-stress-test/research/payroll)

A founder can end the month above their cash floor and still dip below it on payday. Ask which single partial collection would protect every payment date if up to K customers pay late. Give the amount, last clearing date and a concrete failure case the founder can challenge.

## Try the experiment

The reference snapshot uses synthetic data. With a clone, download the tag and extract just the experiment into an empty folder. Run these commands from the repository root. The scripts use Python 3.12 and the existing [baseline](../contracts/examples.json).

~~~bash
git fetch origin tag reference/payroll-stress-test
git archive --format=zip --output=payroll-demo.zip reference/payroll-stress-test research/payroll contracts/examples.json
~~~

Unzip the archive outside your checkout. Open **research/payroll/payroll.html** locally. From the extracted folder run `python research/payroll/demo.py`, `python research/payroll/audit.py` and `python research/payroll/compare.py`. No keys or network access are needed after extraction.

## Let the reviewer change the answer

1. Set the amount to zero. February opens at EGP 450,000. With EGP 250,000 in receipts and 330,000 in payments, the month closes at **370,000**. The safety floor is 200,000. When A pays late, the low on payroll day is **170,000**.
2. Try EGP 30,000 from the largest invoice, A. This covers A's delay. If B pays late, A was already counted and EGP 10,000 is still missing.
3. Click **Find the minimum single collection**. Moving EGP 30,000 of C to clear by February 14 covers all four cases under one possible late payer. The remaining 35,000 stays on C. Try one piastre less, then restore the plan and try one day later. Payments settle before receipts on the same day.
4. Allow two late payers. A and B together create an EGP 80,000 gap before intervention. With a 50,000 cap per invoice, no single change is enough. The month still closes at 370,000.

The fixture supplies monthly totals. The payroll date, four customers, delay windows and caps are invented. All receipts settle within the month. An earlier collection is conditional on agreement and cleared funds. There is no prediction of payment behavior.

## What to test

For each payment date, group the receipts at risk by payer. Subtract the largest K group exposures from the on-time balance. Check all dates again after each candidate change. A fixed late group can explain a specific failure. Different dates can have different worst groups. The [method and proof](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/payroll-stress-test/research/payroll#why-a-single-amount-per-invoice-suffices) explain when the peak gap is sufficient and why a single change may fail.

| Exploratory check | Result | Limitation |
| --- | --- | --- |
| 10,000 small synthetic ledgers | No mismatch against exhaustive event replay and legal action enumeration | Tests the implementation under the stated assumptions |
| 14,000 larger synthetic ledgers | 2,251 verified single repairs. Largest eligible invoice first found 2,057. Highest grouped exposure first found 2,102 | One attempt per heuristic. Trying all candidates with the same verifier should recover the same plans |

The research question is whether checking alternative payers improves the first decision at a usable cost. Measure the extra work against a retry-all baseline. Do not present the difference as a prediction score or a measured effect on Egyptian firms. The primary evidence is a replayable decision and a case that rules out a proposed action.

## Tarek’s delivery order

1. [TM-06 · #32](https://github.com/Abdelrhman-Ameen/FinVision/issues/32) validates the data and reconciles timing with the monthly baseline.
2. [TM-07 · #33](https://github.com/Abdelrhman-Ameen/FinVision/issues/33) produces the tested solver and a replayable explanation.
3. [TM-08 · #34](https://github.com/Abdelrhman-Ameen/FinVision/issues/34) challenges it on unseen cases and prepares the live demonstration.

This optional study has its own acceptance checks. The monthly MVP remains independent. Tarek owns the research. Ahmed retains every product screen and endpoint. Abdelrhman retains monthly arithmetic. Keep real ledgers out of this public repository.

[UGRF’s 22nd edition](https://ugrf.nu.edu.eg/22nd-UGRF) describes its focus on innovation and impact. [Budgeted uncertainty](https://www.robustopt.com/references/Price%20of%20Robustness.pdf) and [robust planning for delayed payments](https://www.sciencedirect.com/science/article/pii/S0377221724003965) provide prior work. The testable contribution here is the specific single-collection decision and its failure demonstration.
