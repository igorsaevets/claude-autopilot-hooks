# Changelog

## 1.0.0 - 2026-12-15

First public release.

- `/autopilot <deadline> [task]` arms one chat until a deadline. It reads clock times, durations, day words, ISO times,
  UTC offsets and time-zone names, in English and Russian. `status`, `off`, `pause`, `resume` and `help` are handled
  by a hook, so they cost no model tokens.
- Every setting is per chat (`sessions/<session id>.json`). Config layers: built-in defaults, `~/.claude/autopilot/config.json`,
  `<project>/.claude/autopilot.json`, the chat's own arming.
- Stop hook: continues until the deadline, then sends one wrap-up turn. Stops on `AUTOPILOT: DONE` or
  `AUTOPILOT: BLOCKED`, after `max_turns` continuations, or after 3 turns in a row without a successful tool call.
  Leaves a turn alone while background work runs.
- Queue mode: a `NOW.md` `## NEXT` block (READY / TAKEN / NONE). It never sends one prompt twice, and never sends it
  to two chats.
- PreCompact gate: auto-compaction runs at turn boundaries and never past `ceiling_tokens` or 80% of the window. It
  never blocks recovery compaction after an API error.
- StopFailure: waits out usage limits (until the reset, up to 6 h) and other API errors (with backoff, up to 4 in a
  row), then wakes the chat. Errors that need the user turn the autopilot off.
- Notification hook: a permission prompt marks the run as stalled and runs `notify_command`.
- `autopilot doctor`, `status`, `list`, `log`. `--help` never arms anything.
