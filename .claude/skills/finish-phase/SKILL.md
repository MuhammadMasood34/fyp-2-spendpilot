---
name: finish-phase
description: Check that the current roadmap phase is really finished before moving on. Use when the user says a phase is done or runs /finish-phase.
---

1. Find the current phase in `docs/ROADMAP.md` and read its prompt and "Done when" list.
2. Run `make check`. If the phase touched extraction or matching, run `make eval` and compare with the last recorded score.
3. Start the app and try every item in "Done when" yourself. Use the real interface, not only tests.
4. For any screen that changed, compare it with `design/prototype.html` at 1440 and 390 pixels wide, in light and dark.
5. Read the diff against the ten rules in `CLAUDE.md`. Look hardest at tenant filtering, money as integers, audit events and secrets.
6. Update `docs/ARCHITECTURE.md` and the command list in `CLAUDE.md` if anything changed.
7. Report a short table: each "Done when" item, pass or fail, and how it was checked. List anything skipped or uncertain. Do not call the phase finished if an item failed.
8. Suggest a commit message. Commit only when the user agrees. Never push without being asked.
