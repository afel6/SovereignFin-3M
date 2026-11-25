# Anomaly model evaluation

## Setup

- Data snapshot: 1795552170
- Window train: start of data to 2023-06-30
- Window val: 2023-07-01 to 2023-09-30
- Window test: 2023-10-01 to 2023-12-31
- Positive class: the union of the five injected types (amount_spike, duplicate_invoice, split_payment, new_vendor_large, weekend_payment); late_payment is excluded.
- A transaction belongs to the window of its event time: the payment date, or the invoice date while it is unpaid. Features are computed from the data as it stood at the end of the window.
- B2 gets the same features as B1.
- Alert budget: per month the top ceil(0.5% of the transactions) by score; transactions tied at the cut-off share the remaining slots equally. The recall ceiling is the share of positives an ideal ranking reaches with that budget.

| Split | Targets | Positives | Unpaid | amount_spike | duplicate_invoice | split_payment | new_vendor_large | weekend_payment |
|---|---|---|---|---|---|---|---|---|
| train | 101394 | 1766 | 0 | 397 | 303 | 319 | 211 | 539 |
| val | 19270 | 320 | 74 | 83 | 54 | 35 | 36 | 113 |
| test | 28622 | 421 | 9297 | 110 | 80 | 97 | 41 | 94 |

## Main results

Mean ± sd over the seeds (B0 is deterministic, sd 0).

| Model | val AUPRC | test AUPRC | test ROC-AUC | test recall@0.5%/month |
|---|---|---|---|---|
| B0 rules | 0.216 ± 0.000 | 0.168 ± 0.000 | 0.855 ± 0.000 | 0.080 ± 0.000 |
| B1 GBDT | 0.994 ± 0.006 | 0.999 ± 0.001 | 1.000 ± 0.001 | 0.342 ± 0.000 |
| B2 GNN | 0.984 ± 0.002 | 0.974 ± 0.004 | 0.999 ± 0.000 | 0.340 ± 0.002 |

Base rate (test): 0.015. Recall ceiling at 0.5% per month: 0.342.

## Per-type recall at 0.5% per month (test)

All types share one budget per month, so a type's recall shows how many of its positives rank inside that shared budget, not whether the model can detect the type; the per-type ceiling assumes the whole budget goes to that type, and the overall ceiling is 0.342.

| Type | B0 rules | B1 GBDT | B2 GNN | Ceiling |
|---|---|---|---|---|
| amount_spike | 0.084 | 0.274 | 0.578 | 1.000 |
| duplicate_invoice | 0.089 | 0.057 | 0.014 | 1.000 |
| split_payment | 0.012 | 0.075 | 0.236 | 1.000 |
| new_vendor_large | 0.080 | 0.220 | 0.000 | 1.000 |
| weekend_payment | 0.148 | 1.000 | 0.598 | 1.000 |

## GNN vs GBDT

Test AUPRC difference (GNN minus GBDT, mean over seeds): -0.025, 95% CI [-0.038, -0.013] from 1000 paired bootstrap resamples of the test transactions (the same transactions are drawn for both models).

On the test window the GNN is worse than the GBDT: the interval for the AUPRC difference lies below zero.

## Production model

B1 GBDT, the model `python -m rdl_engine.train` stores: the higher validation AUPRC at seed 0 (B1 GBDT 0.997, B2 GNN 0.982); a tie goes to B1 GBDT.

It is fitted on the train window and then scores every transaction, so the stored scores of the 101394 train-window transactions (68% of 149286) are in-sample predictions. Only the test window's scores are fully held out; the validation window chose the model.

## Leak check

A decision tree sees only the invoice-number format and the transaction id and is scored out of fold, grouped by invoice month. A ratio of AUPRC to base rate of 1.5 or less means no leak.

| Target | AUPRC | Base rate | Ratio | Result |
|---|---|---|---|---|
| amount_spike | 0.004 | 0.004 | 0.962 | no leak |
| duplicate_invoice | 0.003 | 0.003 | 1.060 | no leak |
| split_payment | 0.003 | 0.003 | 1.078 | no leak |
| new_vendor_large | 0.002 | 0.002 | 1.042 | no leak |
| weekend_payment | 0.005 | 0.005 | 1.036 | no leak |
| union | 0.017 | 0.017 | 0.998 | no leak |

## Runtime and hardware

- splits: 3.1 s
- b0: 0.1 s
- b1: 71.6 s
- b2: 267.5 s
- bootstrap: 31.8 s
- leak_check: 12.8 s
- total: 388.3 s
- processor: Intel64 Family 6 Model 158 Stepping 10, GenuineIntel
- cpu_count: 8
- torch_threads: 4
- torch: 2.14.1+cpu
- torch_geometric: 2.8.1
- scikit-learn: 1.9.1

## Seeds

0, 1, 2, 3, 4
