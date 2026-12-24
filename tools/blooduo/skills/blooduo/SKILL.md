---
name: blooduo
description: Inspect or playtest the BloodUO Blood client through its built-in UI, input, capture and fixture commands. Use for login, gump, game state, rendering and interaction regressions in this repository.
---

Run `tools/blooduo/blooduo sessions` from the repository root. Use `--session ID` before the command to select an existing client. For a fresh offline client use `launch`, then `fixture gump`. For isolated verification run `test tests/automation/gump.json`.

Use `snapshot` for visible controls, `inspect KEY` for geometry and hit results, and `observe --annotate` for a matched image and tree. References belong to one session, generation and screen. Re-query after a transition. Prefer semantic keys in scenarios. Use `click` through normal hit testing. Report a blocked control using `why`, `pick X Y` and `events`. Direct activation bypasses the pointer path and cannot prove the UI works.

A paused headless fixture advances on input. Use `step 1` to drain pending session output. Inspect `events --since N` to verify a gump reply. Use `reset` before selecting another fixture. Stop the client you launched when done.

Headless can also connect to a live server. Check `status` before sending input. Keep reproductions offline unless live interaction is requested. Use the credentials command with environment-provided values and avoid recording real login or chat data. Read tools/blooduo/README.md for additional commands and limitations.
