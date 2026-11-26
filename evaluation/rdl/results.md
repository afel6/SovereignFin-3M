# Anomaly model evaluation

## Setup

- Data snapshot: 1795552170
- Window train: start of data to 2023-06-30
- Window val: 2023-07-01 to 2023-09-30
- Window test: 2023-10-01 to 2023-12-31
- Positive class: the union of the five injected types (amount_spike, duplicate_invoice, split_payment, new_vendor_large, weekend_payment); late_payment is excluded.
- A transaction belongs to the window of its event time: the payment date, or the invoice date while it is unpaid. Features are computed from the data as it stood at the end of the window.
- B2 gets the same features as B1.
- B0f and B0w: five rules (spike, duplicate, split, weekend, new vendor) with the duplicate window chosen on the train window; B0f scores the share that fire, B0w a logistic regression on the five flags fitted on the train window.
- B1b and B2b: B1 and B2 without the features that restate an injection rule (see Features and the injection rules). The kept invoice weekday, payment terms and days late still give the payment weekday of a paid invoice exactly (their sum mod 7), so these arms could still learn the weekend rule.
- B1r, B2r, B2p and B2v: raw table fields only (amount, dates as age, terms, payment delay, weekdays, payment method, vendor and company columns); B1r is a tree on the transaction row joined with its vendor and company, B2r a graph network on the company-transaction-vendor graph, B2p adds edges from each invoice's 5 previous invoices of the same company-vendor pair, B2v adds vendor-vendor edges between vendors that bill a common company. B2p's edges run both ways, so through its two layers an invoice also draws on up to 10 later invoices of its pair that are in the window's snapshot (every graph arm, B2 included, draws on all of the snapshot's invoices of the invoice's vendor and company through those nodes). These arms see the payment weekday and the invoice and onboarding dates, so the weekend and new-vendor rules stay learnable from their inputs: they are free of hand-made features, not rule-blind.
- Alert budget: per month the top ceil(0.5% of the transactions) by score; transactions tied at the cut-off share the remaining slots equally. The recall ceiling is the share of positives an ideal ranking reaches with that budget.

| Split | Targets | Positives | Unpaid | amount_spike | duplicate_invoice | split_payment | new_vendor_large | weekend_payment |
|---|---|---|---|---|---|---|---|---|
| train | 101394 | 1766 | 0 | 397 | 303 | 319 | 211 | 539 |
| val | 19270 | 320 | 74 | 83 | 54 | 35 | 36 | 113 |
| test | 28622 | 421 | 9297 | 110 | 80 | 97 | 41 | 94 |

## Main results

Mean ± sd over the seeds (B0 rules, B0f and B0w are deterministic, sd 0).

| Model | val AUPRC | test AUPRC | test ROC-AUC | test recall@0.5%/month |
|---|---|---|---|---|
| B0 rules | 0.216 ± 0.000 | 0.168 ± 0.000 | 0.855 ± 0.000 | 0.080 ± 0.000 |
| B1 GBDT | 0.994 ± 0.006 | 0.999 ± 0.001 | 1.000 ± 0.001 | 0.342 ± 0.000 |
| B2 GNN | 0.984 ± 0.002 | 0.974 ± 0.004 | 0.999 ± 0.000 | 0.340 ± 0.002 |
| B0f fair rules | 0.905 ± 0.000 | 0.886 ± 0.000 | 0.950 ± 0.000 | 0.336 ± 0.000 |
| B0w weighted rules | 0.915 ± 0.000 | 0.896 ± 0.000 | 0.950 ± 0.000 | 0.342 ± 0.000 |
| B1b GBDT rule-blind | 0.330 ± 0.008 | 0.429 ± 0.007 | 0.822 ± 0.005 | 0.276 ± 0.006 |
| B2b GNN rule-blind | 0.326 ± 0.003 | 0.323 ± 0.003 | 0.754 ± 0.003 | 0.247 ± 0.005 |
| B1r GBDT raw fields | 0.676 ± 0.006 | 0.480 ± 0.009 | 0.886 ± 0.004 | 0.268 ± 0.002 |
| B2r GNN raw fields | 0.653 ± 0.030 | 0.365 ± 0.135 | 0.828 ± 0.028 | 0.252 ± 0.064 |
| B2p GNN raw + pair history | 0.768 ± 0.003 | 0.606 ± 0.038 | 0.863 ± 0.009 | 0.340 ± 0.002 |
| B2v GNN raw + vendor links | 0.641 ± 0.030 | 0.352 ± 0.069 | 0.823 ± 0.028 | 0.259 ± 0.031 |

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

## Features and the injection rules

The anomalies are injected into synthetic data by fixed rules (data_pipeline/synth), and several features compute the very quantity a rule is defined on, so B1 and B2 are told the rules; a feature marked direct is dropped in the rule-blind arms, a partial one is kept and still carries part of a rule.

| Feature | Types | Relation | Rule-blind arms (kept / dropped) | Note |
|---|---|---|---|---|
| `log_amount` | split_payment, amount_spike, new_vendor_large | partial | kept | The raw amount. Split members are drawn at 90-99.9% of the 10,000 approval threshold, so a model can learn that band from it; spikes and new-vendor first invoices are large. |
| `pair_median_ratio` | amount_spike | direct | dropped | Amount over the median of the pair's last 12 invoices; a spike is drawn as 8-25 times the median of the pair's earlier invoices. |
| `pair_prev_count` | amount_spike | partial | kept | Earlier invoices of the pair; a spike needs at least 3. |
| `days_since_prev_pair` | split_payment, duplicate_invoice | partial | kept | Days since the pair's previous invoice; split members fall within 3 days of each other and a duplicate 1-30 days after its original. |
| `days_since_same_amount` | duplicate_invoice | direct | dropped | Days since an earlier invoice of the pair with the same amount; a duplicate copies an invoice 1-30 days later. |
| `same_amount_prev_count` | duplicate_invoice | direct | dropped | Earlier invoices of the pair with the same amount; a duplicate always has its original. |
| `pair_within_3d` | split_payment | direct | dropped | Other invoices of the pair within 3 days; the window equals the 3-day span of a split event. |
| `near_threshold_within_3d` | split_payment | direct | dropped | Other invoices of the pair within 3 days at 90-100% of the 10,000 approval threshold: the split injection itself. |
| `vendor_age_days` | new_vendor_large | direct | dropped | Days from vendor onboarding to the invoice; an injected vendor's large first invoice comes 0-10 days after onboarding. |
| `vendor_prev_count` | new_vendor_large | partial | kept | Earlier invoices of the vendor; the large invoice is an injected vendor's first. |
| `company_p99_ratio` | new_vendor_large | direct | dropped | Amount over the company's nearest-rank 99th percentile in the snapshot; the injected first invoice is drawn at or above the company's whole-period 99th percentile of the invoices before it was added, which the snapshot's percentile can differ from. |
| `invoice_weekday` | - | none | kept | Weekday of the invoice date; no injection sets it. |
| `paid_is_weekend` | weekend_payment | direct | dropped | Payment on a Saturday or Sunday; ordinary payments are moved to the next business day, so only injected payments fall on a weekend. |
| `days_late` | new_vendor_large, weekend_payment | partial | kept | Payment date minus due date; an injected first invoice is paid 5-15 days after the invoice (then moved to a business day), well before its 30-day due date, and a weekend move delays a payment by 1-6 days. With invoice_weekday and payment_terms_days it gives the payment weekday exactly. It also defines late_payment, which is not a T1 type. |
| `payment_terms_days` | new_vendor_large | partial | kept | Vendor payment terms; every injected vendor has 30-day terms. |
| `payment_method` | - | none | kept | Payment method; no injection sets it. |
| `vendor_category` | - | none | kept | Vendor category; no injection sets it. |
| `size_tier` | - | none | kept | Company size tier; no injection sets it. |

## Rules baselines

B0 rules is the original baseline (the 4 rules in rdl_engine/rules.py with equal weight and a 1-30 day duplicate window, no split rule); its row is kept as it was.

The duplicate window of B0f and B0w is 1-24 days, the best F1 of the duplicate rule against duplicate_invoice on the train window: precision 0.890, recall 0.776 there, against 0.064 and 1.000 for the original 1-30 days (same-amount subscription invoices recur every 25-35 days).

The five rules use the generator's own constants (the 10,000 approval threshold, the weekend, the 99th percentile), so B0f and B0w are informed rules, not rule-blind ones.

## Test AUPRC with 95% intervals

The value is the mean over seeds (one run for B0, B0f and B0w); the interval is the 2.5-97.5 percentile range over 1000 bootstrap resamples of the target's rows, the same resamples for every model; the all column uses every test target, and a type column scores that type's positives against all normal test transactions (other anomaly types left out), resampling those rows.

| Model | all | amount_spike | duplicate_invoice | split_payment | new_vendor_large | weekend_payment |
|---|---|---|---|---|---|---|
| B0 rules | 0.168 [0.147, 0.192] | 0.069 [0.050, 0.093] | 0.061 [0.048, 0.074] | 0.004 [0.003, 0.006] | 0.026 [0.017, 0.036] | 0.130 [0.085, 0.180] |
| B1 GBDT | 0.999 [0.998, 1.000] | 1.000 [1.000, 1.000] | 0.996 [0.989, 0.999] | 0.994 [0.986, 1.000] | 1.000 [0.999, 1.000] | 1.000 [1.000, 1.000] |
| B2 GNN | 0.974 [0.961, 0.985] | 0.979 [0.957, 0.994] | 0.651 [0.547, 0.782] | 0.909 [0.855, 0.956] | 0.600 [0.486, 0.765] | 0.976 [0.952, 0.993] |
| B0f fair rules | 0.886 [0.853, 0.918] | 0.797 [0.719, 0.869] | 0.648 [0.534, 0.759] | 0.942 [0.894, 0.981] | 0.759 [0.609, 0.877] | 0.931 [0.879, 0.976] |
| B0w weighted rules | 0.896 [0.865, 0.925] | 0.855 [0.788, 0.915] | 0.648 [0.534, 0.759] | 0.974 [0.940, 1.000] | 0.795 [0.658, 0.905] | 1.000 [1.000, 1.000] |
| B1b GBDT rule-blind | 0.429 [0.380, 0.475] | 0.566 [0.479, 0.656] | 0.004 [0.003, 0.005] | 0.346 [0.270, 0.444] | 0.970 [0.932, 0.995] | 0.014 [0.006, 0.039] |
| B2b GNN rule-blind | 0.323 [0.277, 0.369] | 0.633 [0.549, 0.717] | 0.003 [0.002, 0.004] | 0.019 [0.012, 0.031] | 0.910 [0.834, 0.971] | 0.005 [0.004, 0.008] |
| B1r GBDT raw fields | 0.480 [0.435, 0.528] | 0.126 [0.095, 0.166] | 0.003 [0.002, 0.004] | 0.067 [0.050, 0.089] | 0.458 [0.344, 0.601] | 0.988 [0.973, 0.998] |
| B2r GNN raw fields | 0.365 [0.322, 0.410] | 0.260 [0.193, 0.341] | 0.003 [0.002, 0.006] | 0.011 [0.008, 0.018] | 0.175 [0.118, 0.259] | 0.781 [0.731, 0.827] |
| B2p GNN raw + pair history | 0.606 [0.562, 0.648] | 0.867 [0.823, 0.906] | 0.003 [0.002, 0.005] | 0.045 [0.029, 0.075] | 0.615 [0.466, 0.759] | 0.993 [0.985, 0.998] |
| B2v GNN raw + vendor links | 0.352 [0.305, 0.398] | 0.198 [0.135, 0.274] | 0.003 [0.002, 0.005] | 0.010 [0.007, 0.016] | 0.049 [0.030, 0.087] | 0.888 [0.848, 0.918] |

Base rate of each target (positives / rows of that target on test): all 0.015, amount_spike 0.004, duplicate_invoice 0.003, split_payment 0.003, new_vendor_large 0.001, weekend_payment 0.003.

## Comparisons

Differences use the same bootstrap resamples for both models. The interval resamples the test rows with the fitted models held fixed, so it does not cover seed-to-seed variance: Seeds agree says whether every seed of one model scores on the same side of every seed of the other (a deterministic model counts as one seed), and where it says no the reading is not settled.

The comparison B2p GNN raw + pair history minus B1r GBDT raw fields was chosen after the other results were known; the other comparisons were set in advance. The dropped rule-blind features follow the rule definitions in Features and the injection rules; one earlier candidate set, which kept vendor_age_days, had been scored on the test window.

| Comparison | Difference | 95% interval | Reading | Seeds agree |
|---|---|---|---|---|
| B1 GBDT minus B0w weighted rules | 0.103 | [0.074, 0.134] | above zero | yes |
| B2b GNN rule-blind minus B1b GBDT rule-blind | -0.106 | [-0.138, -0.074] | below zero | yes |
| B2r GNN raw fields minus B1r GBDT raw fields | -0.115 | [-0.147, -0.082] | below zero | no |
| B2p GNN raw + pair history minus B1r GBDT raw fields | 0.126 | [0.087, 0.164] | above zero | yes |
| B2p GNN raw + pair history minus B2r GNN raw fields | 0.241 | [0.208, 0.270] | above zero | yes |
| B2v GNN raw + vendor links minus B2r GNN raw fields | -0.013 | [-0.024, -0.003] | below zero | no |

## What the arms show

All features: B1 GBDT 0.999, B2 GNN 0.974; fair rules: B0f fair rules 0.886, B0w weighted rules 0.896.

Rule-blind: B1b GBDT rule-blind 0.429, B2b GNN rule-blind 0.323. B1b GBDT rule-blind per type: amount_spike 0.566, duplicate_invoice 0.004, split_payment 0.346, new_vendor_large 0.970, weekend_payment 0.014. B2b GNN rule-blind per type: amount_spike 0.633, duplicate_invoice 0.003, split_payment 0.019, new_vendor_large 0.910, weekend_payment 0.005.

Raw fields: B1r GBDT raw fields 0.480, B2r GNN raw fields 0.365, B2p GNN raw + pair history 0.606, B2v GNN raw + vendor links 0.352.

The full-feature scores measure how well the features restate the injection rules; the rule-blind and raw-field arms show what a model learns from generic fields. A type whose rule-blind value stays near its base rate is not detectable from generic features in this data. The rule-blind arms can still compute the payment weekday from kept features, and the raw-field arms see it and the dates behind a vendor's age, so a high weekend value there, or a high new-vendor value in a raw-field arm, is not evidence of detection without the rules.

## GNN vs GBDT

Test AUPRC difference (GNN minus GBDT, mean over seeds): -0.025, 95% CI [-0.038, -0.013] from 1000 paired bootstrap resamples of the test transactions (the same transactions are drawn for both models).

On the test window the GNN is worse than the GBDT: the interval for the AUPRC difference lies below zero.

## Production model

B1 GBDT, the model `python -m rdl_engine.train` stores: the higher validation AUPRC at seed 0 (B1 GBDT 0.997, B2 GNN 0.982); a tie goes to B1 GBDT.

It is fitted on the train window and then scores every transaction, so the stored scores of the 101394 train-window transactions (68% of 149286) are in-sample predictions. Only the test window's scores are fully held out; the validation window chose the model.

## Leak check

A decision tree sees only the invoice-number format and the transaction id and is scored out of fold, grouped by invoice month. A ratio of AUPRC to base rate of 1.5 or less means no leak.
It covers only the transaction id and the invoice-number format; it does not cover features that restate an injection rule (see Features and the injection rules).

| Target | AUPRC | Base rate | Ratio | Result |
|---|---|---|---|---|
| amount_spike | 0.004 | 0.004 | 0.962 | no leak |
| duplicate_invoice | 0.003 | 0.003 | 1.060 | no leak |
| split_payment | 0.003 | 0.003 | 1.078 | no leak |
| new_vendor_large | 0.002 | 0.002 | 1.042 | no leak |
| weekend_payment | 0.005 | 0.005 | 1.036 | no leak |
| union | 0.017 | 0.017 | 0.998 | no leak |

## Runtime and hardware

- splits: 2.9 s
- b0: 0.1 s
- b1: 46.3 s
- b2: 258.5 s
- rules_fair: 0.1 s
- rules_weighted: 0.2 s
- gbdt_blind: 27.4 s
- gnn_blind: 271.3 s
- gbdt_raw: 65.6 s
- gnn_raw: 205.4 s
- gnn_raw_pair: 544.5 s
- gnn_raw_vendor: 181.9 s
- bootstrap: 25.1 s
- intervals: 184.0 s
- leak_check: 8.4 s
- total: 1823.0 s
- processor: Intel64 Family 6 Model 158 Stepping 10, GenuineIntel
- cpu_count: 8
- torch_threads: 4
- torch: 2.14.1+cpu
- torch_geometric: 2.8.1
- scikit-learn: 1.9.1

## Seeds

0, 1, 2, 3, 4
