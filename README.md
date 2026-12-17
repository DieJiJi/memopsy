# Memopsy

**fsck for your companion bot's brain.**

Your AI companion's long-term memory is silently rotting. It browses the
web, chats in groups, summarizes itself — and every week a little more
of what it "remembers" is duplicated, contradicted, expired, or plain
gossip it picked up from a forum. Then it starts forgetting your birthday
while recalling last month's game patch notes at full confidence.

Memopsy is an **offline, read-only audit tool** for LLM long-term memory
stores. Point it at the memory database you already have — no migration,
no proxy in your write path, no API keys — and get a health report:

- **Injection residue** — recall templates and tool JSON the bot memorized
  about itself, self-reinforcing every round
- **Near-duplicate clusters** — with an antonym guard, so "loves cilantro"
  and "hates cilantro" are never merged, and emotional-anchor protection,
  so repeated grief is treated as importance, not redundancy
- **Polarity conflicts** — high-similarity preference reversals flagged
  for human review, never auto-merged
- **Expired schedules & zombie memories** — "remind me tomorrow" from
  190 days ago, still active at high importance
- **Importance inflation** — when 85% of memories score ≥0.8, ranking is noise
- **Suspected browsing garbage** — five-signal provenance inference
  (community fingerprint words, write bursts, third-person reportage)
  for stores that never recorded where a memory came from

## Quickstart

```bash
git clone https://github.com/DieJiJi/memopsy
cd memopsy
PYTHONPATH=src python3 -m memopsy.cli scan ./livingmemory.db \
  --html report.html --out report.md --json report.json
```

Open `report.html` — a single self-contained file, works offline,
with a one-click redact mode for sharing screenshots safely.

## Adapters

Memopsy never imports your memory system's code. It reads store files
from the outside through adapters with capability negotiation: detectors
that need a signal your backend doesn't have degrade gracefully and say
so in the report.

| Adapter | Status |
|---|---|
| LivingMemory (AstrBot) | ✅ read-only snapshot |
| Generic SQLite (field mapping) | ✅ |
| JSONL export | ✅ |
| mem0 (history.db / JSON export) | ✅ |
| SillyTavern (chat JSONL + World Info) | ✅ |

## Principles

- **Read-only by default.** v0.1 cannot modify your store. Pruning is a
  declarative plan you review first; execution arrives behind snapshots,
  undo journals, and host-official APIs.
- **100% local.** Zero network calls in default scan. Your companion's
  diary never leaves your machine.
- **Inferred ≠ native.** Provenance guesses carry confidence and
  evidence, and are never eligible for auto-deletion.
- **Companion-first.** Repeated emotional mentions are anchors.
  Contradictions get five-way classification (true conflict / temporal
  evolution / conditional nuance / mood-or-joke / unrelated), because
  "I'm quitting this game" vs "new season is great" is not a data error.

## Roadmap

- Recall-hijack simulation: "26% of your Top-5 recall slots are held by
  forum gossip, burning ~640 tokens a round"
- Weekly memory diff reports (`memopsy diff last_week today`)
- DirtyMemory-Bench: synthetic gold-standard dirty-memory dataset
- Prune-plan execution via host APIs (LivingMemory soft-archive PR)
- mem0 and SillyTavern adapters

## License

Apache-2.0. LivingMemory is AGPL-3.0; this adapter only parses its
SQLite file format externally and shares no code with it.

## DirtyMemory-Bench

Synthetic gold-standard dataset (seeded, reproducible, no real diaries):
67 records across clean / near-duplicate / polarity-conflict /
expired-schedule / injection-residue / browse-garbage / emotional-anchor.

```bash
PYTHONPATH=src python3 -m memopsy.bench
```

Current detector scores (v0.1, honest numbers):

| Category | Recall | Precision |
|---|---|---|
| Injection residue | 1.00 | 1.00 |
| Near-duplicate | 0.87 | 0.87 |
| Browse garbage | 0.75 | 1.00 |
| Expired schedule | 0.75 | 1.00 |
| Polarity conflict | 0.50 | 0.67 |
| Clean false-alarm rate | 4.3% | — |
