# Knowledge bundle

This folder holds what the desk needs to know, with one document for each topic. Start with [index.md](index.md).

Everything here is fictional. It is not food-safety guidance.

## Folders

| Folder | `type` | Example ID |
|---|---|---|
| `sop/` | `sop` | `SOP-01` |
| `products/` | `product` | `PROD-FRESH` |
| `carriers/` | `carrier` | `CAR-01` |
| `lanes/` | `lane` | `LN-01` |
| `data-dictionary/` | `data-dictionary` | `DD-SHIPMENTS` |
| `glossary/` | `glossary` | `GL-LOGGER` |

## Frontmatter

Every document except this one and the index starts with a block like this:

```
---
id: LN-01
type: lane
title: Northfield Alder Glen Plant to Briarhaven DC
owner: Cold-Chain Exception Desk
updated: 2026-12-23
related: [CAR-01, SOP-01]
---
```

| Field | What to write |
|---|---|
| `id` | The document's ID. No other document has the same one. |
| `type` | One of the six types in the table above. |
| `title` | The name of the topic. |
| `owner` | The team that keeps the document right. |
| `updated` | The date of the last change, as `YYYY-MM-DD`. |
| `related` | The IDs of related documents. Write `[]` if there are none. |
| `status` | For SOPs only: `current` or `superseded`. |

## Write a document

1. Cover one topic.
2. Name the file after its ID, in lower case, such as `lanes/ln-01.md`.
3. Say where each fact comes from.
4. Link to another document instead of copying it. Match the capital and small letters in its file name, because the check on GitHub does.
5. Add one line to [index.md](index.md).

## Check the bundle

```
python tools/validate_bundle.py
```

The script checks frontmatter, links, and duplicate IDs. It prints one line for each problem. If there are none, it prints `OK` and the number of files. To check only some documents, add their paths to the command.
