# October 2026 disposition register: progress

Source: `data/reference/shipments.csv`, rows with ship_date in 2026-10.

| Week | Oct rows | Shipments | Status |
|---|---|---|---|
| week-09 | 9 | SHP-0131 to SHP-0139 (Oct 1–3 only) | done: 9/9 rows returned, 8 release, 1 reject (SHP-0133: 195 min out vs 60 allowed, peak 6.6 C; subagent's judgment call for minor vs serious, supervisor to confirm) |
| week-10 | 15 | SHP-0140 to SHP-0154 | done: 15/15 rows returned, 15 release (SHP-0152 30/60 min out, SHP-0154 15/30 min out, both within allowance) |
| week-11 | 15 | SHP-0155 to SHP-0169 | done: 15/15 rows returned, 14 release, 1 hold (SHP-0156: frozen, 120 min out vs 30 allowed, peak -15.4 C; subagent leans reject, left for supervisor) |
| week-12 | 15 | SHP-0170 to SHP-0184 | done: 15/15 rows returned, 14 release, 1 hold (SHP-0175: fresh, 150 min out vs 60 allowed, peak 7.2 C; supervisor to decide hold vs reject) |
| week-13 | 15 | SHP-0185 to SHP-0198 (SHP-0191 appears twice) | done: 15/15 rows returned, 10 release, 5 hold (subagent's summary said 9/6; its rows show 10/5). Excursions: SHP-0185 (105/45 min, peak 4.9 C), SHP-0187 (150/60 min, peak 6.3 C). Not assessed: SHP-0189 (logger file missing), SHP-0191 x2 (duplicate ID; need another identifier) |

Total expected register rows: 69. Merged: 69. Written to `evals/register.csv`.

## Open items for supervisor

- Hold vs reject is applied inconsistently: SHP-0133 was rejected (195/60 min), while SHP-0156 (120/30), SHP-0175 (150/60), SHP-0185 (105/45) and SHP-0187 (150/60) were held. The SOP gives no cut-off between minor and serious.
- SHP-0189: logger file `data/raw/loggers/week-13/SHP-0189.csv` is missing.
- SHP-0191: two rows (CAR-01/LN-01 and CAR-05/LN-02) share one ID and one logger file. Need a logger serial or BOL to tell them apart.
- No carrier claims filed.
