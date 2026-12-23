---
id: DD-CARRIER-NOTES
type: data-dictionary
title: The carrier_notes table
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [DD-CARRIERS, DD-SHIPMENTS]
---

# The carrier_notes table

Notes that carrier dispatchers wrote in the carrier portal, 20 rows in all. The table is in the Northfield warehouse, `warehouse/northfield.db`. `.claude/rules/carrier-notes.md` covers how to read them.

| Column | Meaning |
|---|---|
| `carrier_id` | The carrier that wrote the note. See [DD-CARRIERS](dd-carriers.md). |
| `shipment_id` | The shipment the note is about. See [DD-SHIPMENTS](dd-shipments.md). |
| `note_date` | The date of the note. It can be up to two days after the ship date. |
| `note` | The note, as the carrier wrote it. |
