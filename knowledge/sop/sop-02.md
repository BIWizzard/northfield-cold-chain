---
id: SOP-02
type: sop
title: Counting time out of range
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [SOP-01, GL-EXCURSION]
status: current
---

# Counting time out of range

Source: section 2 of `data/sop/cold-chain-sop.md`.

- A reading equal to a limit is in range. Only readings warmer than the upper limit or colder than the lower limit are out of range.
- The logger records a reading every 15 minutes. Each out-of-range reading counts as 15 minutes.
- Time out of range is cumulative across the whole trip, not the longest continuous stretch.
- A shipment has an excursion when its total time out of range is more than the allowance for its category. A total equal to the allowance is not an excursion.

The limits and allowances are in [SOP-01](sop-01.md).
