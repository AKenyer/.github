# Agent notes

Shared working log for agents in this repository. Stable rules live in `AGENTS.md`. Short, dated entries, no secrets,
never a private repository name (this repository is public).

## Active Work

- None.

## Key Decisions & Pitfalls

- 2026-12-17 (owner): the profile updates itself daily like BlockStorm's: metadata-only numbers (merged PR and
  workflow run counts dropped), A Kenyér's look and Hungarian texts kept (`profile/content.json`), the stack detected
  from repository languages and topics. Only `profile.yml`'s publish job commits `profile/` to `main`, through the
  publisher App, the main ruleset's only bypass actor.
- New technologies need a TECH entry in `scripts/profile.py` and the matching topic on the repository.

## Recent Handoffs

- **2026-12-17, Claude Code: self-updating profile.** Branch `feat/profile-self-updating`. Verified: 69 unit tests,
  a real generation (3 repositories, 76 commits, 23 technologies), the leak check, byte-identical reruns. Not verified
  before the merge: the workflows on GitHub (they need the two App keys in environment `stats`).
