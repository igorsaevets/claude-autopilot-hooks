# Changelog

## 1.1.1 - 2026-12-22

A final answer that ends with `AUTOPILOT: DONE` while its "Needed from you" still asks for something no longer ends the
run as finished.

- 1.1.0 handles a final answer whose "Needed from you" asks for something as a question, but the Stop hook checked the
  `DONE` marker first, and the answer format puts a marker on the last line of every final answer. So an answer that
  ended with `AUTOPILOT: DONE` and asked for a `sudo` install, a 2FA code or a decision ended the run as finished:
  `autopilot status` and `notify_command` said "done", the note on how to turn it on again offered no `resume`, and the
  time left before the deadline went unused.
- Such an answer now gets the one more turn of a question, and the continuation says why the run goes on. The same
  answer after that turn ends the run as `BLOCKED`, with what is needed as the reason, without a second opinion. Past
  the deadline, while background work runs, with `"second_opinion": false` or with no continuation left, it ends that
  way at once.
- A `DONE` whose "Needed from you" is "nothing", or that comes without the two-halves answer, finishes the run as
  before, and `DONE` still wins over an `AUTOPILOT: QUESTION` line in the same reply.
- The rules sent to Claude, and the skill, now say that `AUTOPILOT: DONE` is for a finished task that needs nothing
  from the user.

## 1.1.0 - 2026-12-22

Final answers in a fixed two-halves format, and a second opinion instead of a stop when Claude has a question nobody
answers.

- While the autopilot is on, the final answer (the one that ends the run, or closes a task or a queued prompt) comes in
  two halves: one for the next AI session (what was done and how it was checked, what is open, the next prompt's file,
  key paths), then one for the user in plain words, with a ready-to-paste block that starts the next step and ends with
  a reinforcing prompt: the user's own `~/.claude/reference/reinforcing-prompt.md` (or `reinforcing_file`), else the
  plugin's default in English and Russian. The format comes with the arming, after each compaction and as a one-line
  reminder in each continuation; it stays under Claude Code's 10,000-character limit for hook context. A stricter
  format in the project's own instructions wins. `"answer_format": false` turns it off.
- New marker `AUTOPILOT: QUESTION <the question>` for a decision Claude cannot settle from the code, the docs or the
  task. The run does not stop: Claude gets one more turn (a message from the user closes the question); still open
  after it, Claude asks two reviewer sub-agents that ship with the plugin, `autopilot:opinion-opus-4-6` and
  `autopilot:opinion-opus-4-7` (Opus 4.6 and 4.7 at max effort, read-only tools), decides, and names the decision and
  both verdicts in its final answer. At most 3 per arming (`opinion_max`); `"second_opinion": false` restores the old
  stop. `notify_command` runs with the status `question`.
- Behaviour change: a final answer whose "Needed from you" asks for something no longer stops the run at once; it is
  handled as a question. Something only the user can do still ends the run through `AUTOPILOT: BLOCKED`.
- `autopilot status` shows an open question; `autopilot doctor` checks the format files and names the reinforcing
  block and the second-opinion setting.

## 1.0.4 - 2026-12-16

Asking in plain words to turn the autopilot on again, in a chat whose run has ended, now reaches Claude with the way to
do it.

- In a chat where a run ended (done, blocked, off, paused), a message that names the autopilot tells Claude how to turn
  it on again: the `autopilot` skill or the exact `on` command for this chat, and `resume` (same deadline) while the old
  deadline is still ahead and the task was not finished. 1.0.3 said this once, on the first message after the stop, and
  only as "/autopilot <deadline>"; after a stop typed in words («стоп», "pause") it said nothing at all. Plain words
  then depended on Claude finding the skill by itself, and Claude Code drops the descriptions of the skills used least
  when many are installed.
- The hook still never turns it on by itself, and says nothing to a stop or pause request.
- A chat that keeps talking about the autopilot gets the note again after 30 minutes, or sooner when the message asks
  for a run ("again", "until 7", «снова», «до утра»).
- A deadline reached on a message that asks for more now comes with the same note, and the one-time notice after a stop
  says the user can also ask Claude to turn it on again.

## 1.0.3 - 2026-12-16

The plain words people type to stop a run now stop it.

- Stop words: a short message made only of stop words ends the run - "stop", "enough", "that's enough for today",
  "don't continue", «стоп», «хватит», «не продолжай больше», «на сегодня всё». 1.0.2 needed the word "autopilot", so
  these did nothing and the run went on. "pause" / «пауза» pauses it. More verbs work with the autopilot named: "quit",
  "end", "cancel" or "kill the autopilot", "turn the autopilot off", «заверши» / «прекрати автопилот». A task redirect
  ("stop using tabs", «хватит рефакторить, займись тестами»), "don't stop" and «не останавливайся» keep it running.
- A description no longer turns it off: «тест: «стоп» выключает автопилот», "'stop' turns the autopilot off". Russian
  verbs count only as a request (imperative or infinitive), text in single quotes and pasted blocks
  (`<pasted_content>`) is skipped, and "autopilot off" counts only at the start of a clause.
- The 300-character window now applies to your own words, after quotes and pasted blocks are removed, so a stop typed
  after a long paste is seen.
- Every message you type while the autopilot is on now tells Claude that the chat continues after its answer and names
  the exact command that turns it off in this chat, so a stop in other words or another language can end the run too.
- README: Esc interrupts the current reply, not the autopilot; the next message is answered and then continued, unless
  it asks to stop.

## 1.0.2 - 2026-12-16

Fixes from an external review of 1.0.1.

- Security: a queue that comes with the project (its `NOW.md`, or a queue in its `.claude/autopilot.json`) may name
  only prompt files inside the project. A prompt outside turns the autopilot off and says how to allow it (your own
  config or `--queue`). Log files are created readable by you only (0600 on macOS and Linux).
- Stop words: a question about the autopilot ("how do I stop the autopilot?"), a negation ("never stop the
  autopilot", «не надо выключать автопилот») and text in quotes, code or `>` quotes no longer turn it off. A polite
  request ("Can you turn off the autopilot?") still does. "pause the autopilot" / «приостанови автопилот» pauses it.
  The resume-on-prompt check reads the whole message, so a long message that asks to stop it no longer turns it back
  on.
- Queue: a claim is taken under a lock, so two chats that end a turn at the same moment no longer both send the same
  prompt.
- Background work: `AUTOPILOT: DONE` / `BLOCKED`, the deadline and `max_turns` are now checked before the
  background-work bail-out. Past the deadline with background work still running, it turns off without a wrap-up turn.
- `AUTOPILOT: DONE` / `BLOCKED` inside a code block or a `>` quote no longer count.
- Deadlines: `25:00`, `9:75` and a mistyped zone or offset (`11:00 UTC+25`, `11:00 +05:99`, `11am PT` without
  tzdata) are errors instead of becoming part of the task. ISO offsets out of range are refused instead of crashing.
  «полудня», «полуночи», «12 вечера» and «8 ночи» read correctly.
- Usage limits: the reset time is also read from `last_assistant_message`, and from 24-hour forms such as
  `resets 14:00 (Europe/Berlin)`. Impossible times are ignored. The wake-up message repeats the deadline and the rules.
- Config: a value of the wrong type (`"false"`, `"7"`) is ignored and the default applies; `max_wait_seconds` is kept
  between 60 and 3300, `keep_days` at 1 or more.
- `append_file` written by PowerShell (UTF-16) or with bad bytes is read instead of being skipped.
- A state file from an older version without `max_turns` no longer breaks the continuation.
- README: how Claude Code's own usage-limit wait (`autoContinueAtUsageLimit`) and the autopilot's wait combine; safe
  `notify_command` examples (the `AUTOPILOT_*` values are untrusted text); what counts as a stop request; prompts the
  plugin cannot tell from yours; claude.ai and Cowork don't install plugins with `bin/`.

## 1.0.1 - 2026-12-15

- Security: a project's `.claude/autopilot.json` can no longer set `notify_command`, and its `append_file` and `queue`
  count only inside the project. That file arrives with every clone, so in 1.0.0 a cloned repository could run a
  shell command on the machine when the autopilot stopped there. These keys still work from
  `~/.claude/autopilot/config.json`. `autopilot doctor` names a key it ignored.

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
