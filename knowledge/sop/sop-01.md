---
id: SOP-01
type: sop
title: Temperature limits
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [SOP-02, PROD-FRESH, PROD-FROZEN, PROD-MARINATED]
status: current
---

# Temperature limits

Source: section 1 of `data/sop/cold-chain-sop.md`. The numeric limits live in `data/sop/thresholds.json`. If the two ever disagree, the JSON wins.

| Category | Allowed temperature range | Allowed time out of range |
|---|---|---|
| Fresh | -2.0 C to 4.0 C | 60 minutes |
| Frozen | -18.0 C or colder (no lower bound) | 30 minutes |
| Marinated | -1.0 C to 3.0 C | 45 minutes |

[SOP-02](sop-02.md) explains how the time is counted.
