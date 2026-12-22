# Autopilot for Claude Code: keep Claude working while you sleep

[![CI](https://github.com/igorsaevets/claude-autopilot-hooks/actions/workflows/ci.yml/badge.svg)](https://github.com/igorsaevets/claude-autopilot-hooks/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-d97757.svg)](#install)
[![Python 3.9+, no dependencies](https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20no%20dependencies-brightgreen.svg)](#install)

**English** · [Русский](README.ru.md) · [简体中文](README.zh-CN.md)

**The pain.** A Claude plan refills on a clock, with a session limit every five hours and a weekly limit, and what you
don't use before a reset is gone ([how Claude usage limits work](https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work)).
At night the allowance sits idle while the project's backlog waits for someone to type "continue". **The value.** The
subscription you already pay for turns into finished work while you sleep, and in the morning you read one summary
instead of every reply. **The solution.** Type `/autopilot until 7am` and go to bed. The plugin keeps that one chat
working: it answers every stop with the next "continue, decide for yourself", carries the task through context
compaction, waits out usage limits and API errors, and stops at 7:00, when the work is done, or when it really needs
you.

<div itemscope itemtype="https://schema.org/SoftwareApplication">

<span itemprop="description"><strong itemprop="name">Autopilot for Claude Code</strong> is a free, open-source plugin
for Anthropic's Claude Code that keeps one chat working unattended until a deadline set in that chat. It is six Claude
Code hooks and one standard-library Python file that run on your computer (<span itemprop="operatingSystem">Windows,
macOS and Linux</span>) and send nothing over the network.</span> License:
<a itemprop="license" href="https://github.com/igorsaevets/claude-autopilot-hooks/blob/main/LICENSE">MIT</a>.

</div>

```text
/autopilot until 7am work through BACKLOG.md item by item; decide for yourself, don't wait for me
```

Every setting belongs to the chat it was given in. Two chats in the same project can run with different deadlines, or
one with the autopilot and one without, and neither affects the other.

## Install

In Claude Code:

```text
/plugin marketplace add igorsaevets/claude-autopilot-hooks
/plugin install autopilot@claude-autopilot-hooks
```

On Claude Code 2.1.275 or later, one line does both:

```text
/plugin install autopilot --marketplace igorsaevets/claude-autopilot-hooks
```

Or from a shell:

```bash
claude plugin marketplace add igorsaevets/claude-autopilot-hooks
claude plugin install autopilot@claude-autopilot-hooks
```

The install summary says whether the plugin is already active; if it asks for it, run `/reload-plugins`. Then check
the setup:

```bash
autopilot doctor
```

Run that from the chat's Bash tool (Claude can do it for you: "run autopilot doctor"). It ends with `VERDICT: OK` or
lists what to fix.

**Requirements**

- Claude Code with plugin support; tested on Claude Code 2.1.335 (December 2026). From 2.1.345 Claude Code tells the
  plugin the model's real context window; before that it assumes 200K. The usage-limit and error waiting needs the
  `StopFailure` hook, which works in interactive sessions. Claude Code only: claude.ai and Cowork don't install a
  plugin that has a `bin/` folder.
- Python 3.9 or newer on `PATH` as `python3`, `python` or `py -3`. No packages are installed. To use a specific
  interpreter, set `AUTOPILOT_PYTHON=/path/to/python`.
- Windows: Git for Windows, which Claude Code uses to run hooks. Named time zones such as `PT` also need
  `pip install tzdata` there; a UTC offset (`11:00 UTC-8`) works without it.

## Use

| You type | What happens |
|---|---|
| `/autopilot until 11am` | Arms this chat until 11:00 local time. The command doesn't go to the model; send the task next. |
| `/autopilot 3h fix the flaky tests` | Arms for 3 hours and starts on the task right away. |
| `/autopilot tomorrow 9am -- refactor the parser` | `--` separates the deadline from the task. |
| `/autopilot forever` | Runs until stopped, capped at 24 hours (`forever_hours`). |
| `/autopilot status` | Deadline, continuations used, what it works on, why it stopped. |
| `/autopilot pause` / `resume` | Stops continuing for a while, then goes on until the same deadline. "pause" or "pause the autopilot" in a message pauses it too. |
| `/autopilot off` | Turns it off in this chat. A message that asks for it, such as "stop", «стоп» or "stop the autopilot", does the same. |
| `/autopilot help` | Shows the usage. It never arms anything. |

Deadlines it understands: `11:00`, `23:30`, `11am`, `11 pm`, `noon`, `tomorrow 9am`, `3h`, `90m`, `2h30m`, `for 2
hours`, `in 45 minutes`, a full ISO time such as `2026-12-16T11:00-08:00`, a time with an offset (`11:00 UTC-8`,
`09:00 +03:00`) or a zone (`11am PT`, `11:00 Europe/Berlin`). Russian works too: «до 11 утра», «до 2 дня», «на 2
часа», «через 30 минут», «завтра в 9», «пока не остановлю». A number on its own is a clock time: `/autopilot 11` means
until 11:00. Followed by a task, a bare number is read as part of the task, so write `until 11` or `11:00` there. A
time that cannot exist (`25:00`) or a mistyped zone or offset (`11:00 UTC+25`) is an error, not part of the task. A
time that has already passed today means tomorrow. Deadlines more than 30 days out are refused. The task itself can be
in any language.

You can also ask in plain words: "keep working on this until 6 pm, I'm going out". Claude arms the autopilot through
the plugin's skill, using the command line:

```bash
autopilot on --until "18:00" --goal "finish the importer and its tests"
autopilot status
autopilot off
```

## When it stops

- **Deadline.** At the deadline it asks for one last reply, which should bring the work to a safe point and
  summarise it. Then it turns itself off. Turn this off with `"wrapup": false`.
- **The model says it is done or stuck.** A reply that ends with the line `AUTOPILOT: DONE` finishes the run. A reply
  that ends with `AUTOPILOT: BLOCKED <what is needed>` stops it until you come back. The markers count only in the last
  lines of a reply and outside code blocks and `>` quotes, so a quoted marker does not stop it. A question the model
  cannot settle does not stop it at once, and neither does a DONE whose "Needed from you" still asks you for
  something: see [Questions and the second opinion](#questions-and-the-second-opinion).
- **No progress.** Three continued turns in a row without one successful tool call (`no_progress_cap`).
- **Budget.** 200 continuations per arming (`max_turns`).
- **The queue is empty**, in queue mode (below).
- **Errors.** It turns off when an error needs you: authentication, billing, a model that isn't available. Other API
  errors are retried with a growing pause, up to 4 in a row (`error_cap`). A usage limit is waited out until it
  resets, for up to 6 hours (`limit_poll_hours`). When it gave up because of errors, your next message turns it back on,
  unless that message asks to stop it.
- **You.** `/autopilot off`, `autopilot off`, or a message that asks for it. A short message made only of stop words
  ends the run: "stop", "enough", "don't continue", "that's enough for today", «стоп», «хватит», «не продолжай
  больше». So does a request that names the autopilot: "stop the autopilot", "Can you turn off the autopilot?", "quit
  the autopilot", «выключи автопилот». "pause", «пауза» or "pause the autopilot" pauses it. A task redirect ("stop
  using tabs", «хватит рефакторить, займись тестами»), a question ("how do I stop the autopilot?"), a negation ("don't
  stop", «не надо выключать автопилот») and text in quotes, `code`, `>` quotes or a pasted block don't count. In a
  longer message the first 300 characters are checked. Every message you type while the autopilot is on also tells
  Claude that the chat will continue after its answer and gives it the command that stops the run, so a stop in other
  words or another language is Claude's call.

When you type a message while the autopilot is on, Claude answers it and the autopilot carries on afterwards, unless
the message stopped it. Esc interrupts the current reply, not the autopilot: the chat waits for you, and your next
message is answered and then continued, unless it asks to stop. A turn that ends while a background job runs (`run_in_background`, Monitor) is not continued; the job's notification wakes
the chat. The markers, the deadline and the continuation budget still count at such a turn end; past the deadline
the run turns off without a wrap-up turn.

## The final answer

You come back to an unattended run and read its result, so while the autopilot is on, the final answer (the one that
ends the run, or closes a task or a queued prompt) comes in two halves: one for the next AI session (what was done and
how it was checked, what is open, the next prompt's file, key paths), then one for you in plain words (what changed and
where it is, what is not done, what Claude decided on its own, what comes next and a ready-to-paste block that starts
it). Progress replies stay short. A stricter format in the project's own `CLAUDE.md`, rules or output style wins.

The ready-to-paste block ends with a reinforcing prompt: the fenced `text` block of
`~/.claude/reference/reinforcing-prompt.md` if you keep one (or the file you name in `reinforcing_file`), otherwise
the plugin's default in English and Russian. The format comes with the arming, again after each compaction, and as a
one-line reminder in each continuation. `"answer_format": false` turns it off.

## Questions and the second opinion

When Claude hits a decision it cannot settle from the code, the docs or the task, it ends its reply with
`AUTOPILOT: QUESTION <the question>`. A final answer whose "Needed from you" asks for something counts the same way,
even when it ends with `AUTOPILOT: DONE`. The run does not stop:

1. **One more turn.** Claude works on whatever does not depend on the answer, in case you come back. A message from
   you closes the question. Something only you can do (a password, 2FA, a payment, a signature, an irreversible step)
   ends the run as `BLOCKED` instead.
2. **Second opinion.** Still open after that turn, the question goes to two reviewer sub-agents that ship with the
   plugin, `autopilot:opinion-opus-4-6` and `autopilot:opinion-opus-4-7` (Claude Opus 4.6 and 4.7 at max effort). They
   read the project's files, cannot change anything, and answer independently.
3. **Claude decides**, never takes a step either reviewer calls unsafe or irreversible, names the decision and both
   verdicts under "Decided on my own" in its final answer, and goes on.

A DONE whose "Needed from you" still asks for something gets that one more turn and no second opinion: the same answer
after it ends the run as `BLOCKED`, with what is needed as the reason. Past the deadline, while background work runs,
or with `"second_opinion": false`, such an answer ends the run that way at once. `autopilot status`, `notify_command`
and the note on how to turn it on again then say that the run needs you, not that it finished, and `resume` goes on
until the same deadline once you have done your part.

At most 3 second opinions per arming (`opinion_max`); past that a question stops the run. A reviewer whose model your
account cannot use (an `availableModels` list, a provider without Opus 4.6 or 4.7) is skipped, and Claude decides with
the answers it has. `"second_opinion": false` makes a question stop the run at once, as before 1.1.0. Each question
also runs `notify_command` with the status `question`.

## How it works

Six hooks. In a chat where the autopilot was never turned on they do nothing, except one: a message that mentions the
autopilot gets a one-line note to the model that it is off there. In a chat where a run has ended (done, blocked, off,
paused), a message that mentions it tells the model how to turn it on again: the exact command for that chat, and
`resume` while the old deadline is still ahead. The hook never turns it on by itself and says nothing to a stop or a
pause; in a chat that keeps talking about the autopilot, the note comes back after 30 minutes, or sooner when the
message asks for a run ("again", "until 7", «снова», «до утра»).

| Hook | What it does while the autopilot is on |
|---|---|
| `Stop` | Decides whether the turn may end. If not, it sends the continuation: deadline, time left, the task or the queued prompt, and the rules ("don't wait for answers, decide; end with AUTOPILOT: DONE"). After a question it gives one more turn, then the second-opinion step. |
| `PreCompact` | Lets auto-compaction run at a turn boundary, and postpones it while a turn is in progress, but never past `ceiling_tokens` (460K) or 80% of the model's window. Recovery compaction after an error runs at once (see [Limits](#limits)), and so does compaction after 50 idle minutes. It also tells the summary to keep the autopilot's state. |
| `SessionStart` | After a compaction or `--resume`, reminds the model that the autopilot is on, what it works on, and the answer format. If it is off, it says so, so a summary that still says "on" is not mistaken for the truth. |
| `StopFailure` | Waits out a failed turn (API error or usage limit), then wakes the chat to continue. |
| `UserPromptSubmit` | Handles `/autopilot ...` without spending model tokens, notices a request such as "stop", "stop the autopilot" or "pause" in your messages, and tells Claude, while the autopilot is on, how to stop it. |
| `Notification` | Marks the run as stalled when Claude is waiting on a permission prompt, and runs your `notify_command`. |

State lives in `~/.claude/autopilot/` (or `$CLAUDE_CONFIG_DIR/autopilot/`, or `$AUTOPILOT_HOME`): one JSON file per
chat under `sessions/`, one log per chat under `logs/`. Finished chats are pruned after 14 days. The plugin sends
nothing over the network; a `notify_command` you set, such as a webhook, sends what you write in it.

## Compaction

Claude Code compacts on its own when the context fills up. The plugin only moves that moment to the end of a turn,
with a hard ceiling. You don't need to change anything. Two settings are worth knowing:

- On a 1M-context model, Claude Code picks its own compaction point. If you want compactions earlier, set
  [`autoCompactWindow`](https://code.claude.com/docs/en/settings-reference) in `~/.claude/settings.json`, for example
  `"autoCompactWindow": 250000`. The plugin still lets the turn in progress finish first. Its ceiling there is
  460K (`ceiling_tokens`), so a compaction postponed through a long turn can come well after Claude Code's own point
  (about 367K by default); lower `ceiling_tokens` if that matters to you.
- `"compact_gate": false` in the plugin's config, or `autopilot on --no-compact-gate`, leaves the timing to Claude
  Code.

## Permissions

The autopilot cannot answer a permission prompt. A run that hits one waits until you come back: `autopilot status`
shows it as STALLED, and `notify_command` can ping you. Before you leave, allow what the task needs, with
[permission rules](https://code.claude.com/docs/en/permissions) or a permission mode that fits the task.

## Queue mode

Without a task, the autopilot looks for a queue: `NOW.md` in the project folder, or in the chat's memory folder, with
a `## NEXT` block:

```markdown
## NEXT
Status: READY
Prompt: `prompts/next-task.md`
```

When a turn ends and `NEXT` is `READY`, it sends that prompt and records it: this chat does not start the same prompt
twice, and while one chat works on a prompt, another chat does not take it. A chat's claim lapses when its autopilot
turns off, so a prompt left `READY` can be sent again later. The model marks the block `TAKEN` while it works, writes
the next prompt as `READY` when it is done, and writes `Status: NONE` when nothing is left, which ends the run. Use
another file with `autopilot on --queue path/to/QUEUE.md`, or `"queue": "path"` in the config. The format matches the
[long-project-handoff](https://github.com/igorsaevets/long-project-handoff) plugin.

A queue that comes with the project (its `NOW.md`, or a queue named in its `.claude/autopilot.json`) may name only
prompt files inside the project: a cloned repository must not point the model at files elsewhere on your machine. A
prompt outside turns the autopilot off and says why. The `NOW.md` in the chat's memory folder, a queue in your own
config and `--queue` may name any file.

## Configuration

Settings are read in this order, later ones win:

1. the built-in defaults;
2. `~/.claude/autopilot/config.json` for every chat on this machine;
3. `<project>/.claude/autopilot.json` for one project;
4. what a chat was armed with (`--max-turns`, `--queue`, `--no-compact-gate`).

```json
{
  "default_hours": 4,
  "max_turns": 100,
  "continue_prefix": "Continue.",
  "notify_command": "notify-send \"Claude autopilot\" \"$AUTOPILOT_STATUS: $AUTOPILOT_REASON\""
}
```

| Key | Default | Meaning |
|---|---|---|
| `default_hours` | 8 | Deadline when `/autopilot` gets none. |
| `forever_hours` | 24 | What "forever" / "until stopped" means. |
| `max_days` | 30 | Deadlines further away are refused. |
| `max_turns` | 200 | Continuations per arming. |
| `no_progress_cap` | 3 | Continued turns in a row without a successful tool call before it stops. |
| `compact_gate` | true | Postpone auto-compaction to the end of the turn. |
| `ceiling_tokens` | 460000 | ...but never past this context size. |
| `ceiling_ratio` | 0.8 | ...nor past this share of the model's context window. |
| `assumed_window` | 200000 | Window size assumed until Claude Code reports the real one. |
| `idle_minutes` | 50 | A chat idle this long may compact at any time. |
| `boundary_minutes` | 30 | How long after a turn ends a compaction still counts as "at the boundary". |
| `queue` | `"auto"` | A queue file, `"auto"` (look for `NOW.md` when no task is given) or `null`. |
| `continue_prefix` | `""` | A first line for every continuation. |
| `append_file` | null | A file appended to every continuation, for your own standing instructions. A fenced `text` block inside it is used instead of the whole file. |
| `wrapup` | true | One wrap-up reply after the deadline. |
| `wrapup_minutes` | 15 | When to start warning the model that the deadline is near. |
| `error_cap` | 4 | API errors in a row it waits out. |
| `limit_poll_hours` | 6 | How long it waits for a usage limit to reset. |
| `max_wait_seconds` | 3300 | Longest single wait (the hook's own timeout is 3600 s). |
| `answer_format` | true | Final answers in two halves with a reinforcing block ([The final answer](#the-final-answer)). |
| `reinforcing_file` | null | The reinforcing block's file; a fenced `text` block inside it is used instead of the whole file. Default: `~/.claude/reference/reinforcing-prompt.md` when it exists, else the plugin's own. |
| `second_opinion` | true | A question left open after one more turn goes to two reviewer sub-agents ([Questions](#questions-and-the-second-opinion)). |
| `opinion_max` | 3 | Second opinions per arming; past it a question stops the run. |
| `notify_command` | null | A shell command run when the autopilot stops or stalls, or the model asks a question. It gets `AUTOPILOT_STATUS`, `AUTOPILOT_REASON`, `AUTOPILOT_SESSION`, `AUTOPILOT_PROJECT`. Read only from `~/.claude/autopilot/config.json`. |
| `keep_days` | 14 | Finished chats' files are deleted after this many days. |

A value of the wrong type, such as `"false"` or `"7"` in quotes, is ignored and the default applies.
`max_wait_seconds` is kept between 60 and 3300, `keep_days` at 1 or more.

Relative paths in a project's `autopilot.json` are read from the project folder. A project's file arrives with every
clone of that project, so it cannot run commands or read files elsewhere: there, `notify_command` is ignored, and
`append_file`, `queue` and `reinforcing_file` count only when they point inside the project. Set those in
`~/.claude/autopilot/config.json`. `autopilot doctor` names any key it ignored. This rule covers the plugin's own file;
a project's `.claude/settings.json` can define hooks of its own, which Claude Code runs only after you trust the
project.

`notify_command` examples. The `AUTOPILOT_*` values are text from the chat (a `BLOCKED` reason is the model's own
words), so pass them as data, never inside code. macOS: `osascript -e 'on run argv' -e 'display notification (item 1
of argv) with title "Claude autopilot"' -e 'end run' "$AUTOPILOT_REASON"`. Linux: `notify-send "Claude autopilot"
"$AUTOPILOT_REASON"`. On Windows the command runs through `cmd.exe`, which would run an `&` inside
`%AUTOPILOT_REASON%` as a second command, so let PowerShell read the variable: `powershell -NoProfile -WindowStyle
Hidden -Command "Add-Type -AssemblyName PresentationFramework;
[System.Windows.MessageBox]::Show($env:AUTOPILOT_REASON, 'Claude autopilot')"`.

## Autopilot vs /goal, /loop, Ralph Wiggum and built-in auto-continue

- [`/goal`](https://code.claude.com/docs/en/goal) keeps Claude working until a condition is met; after every turn a
  model checks the condition. Choose it when "done" can be judged from the conversation. Choose the autopilot when the
  limit is a clock time, when the work comes from a queue of prompts, or when you want compaction kept at turn
  boundaries. The autopilot decides in plain code, with no extra model call. Use one of the two per chat: both continue
  the turn after it ends, and their instructions would mix.
- [`/loop`](https://code.claude.com/docs/en/commands) runs a prompt again on an interval, such as checking a deploy
  every 5 minutes. The autopilot continues one piece of work turn after turn.
- [Ralph Loop](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/ralph-loop) (`/ralph-loop`, in
  Anthropic's official plugin marketplace) is Geoffrey Huntley's [Ralph Wiggum technique](https://ghuntley.com/ralph/)
  as a plugin: a Stop hook feeds the same prompt back after every turn, until a completion phrase or an iteration cap.
  The autopilot continues through the Stop hook too, but it stops at a clock time, sends a continuation or the next
  queued prompt instead of the same prompt, and also times compaction and waits out errors.
- Since Claude Code 2.1.234, an interactive session signed in with a claude.ai plan waits for a usage limit to reset
  and then continues the interrupted task by itself ([Wait for a usage limit to
  reset](https://code.claude.com/docs/en/interactive-mode#wait-for-a-usage-limit-to-reset); setting
  `autoContinueAtUsageLimit`, on by default; it stops after three automatic continuations without a prompt from you).
  It picks up a task that a limit cut off, not a reply that simply ended. Claude Code's own retries cover short network
  errors inside a request. The autopilot continues after every reply until your deadline, and after a failed turn it
  waits and wakes the chat itself. When both wait for the same limit, Claude Code's continuation reaches the plugin
  like a message from you, and the autopilot's own wake-up then stands down. Where Claude Code doesn't wait
  (`claude -p`, API keys, the setting off, a reset more than 24 hours away, after its three continuations), the
  autopilot's wait is the only one.

## FAQ

### How do I keep Claude Code working overnight while I sleep?

Install the plugin, allow the tools the task needs (see [Permissions](#permissions)), type
`/autopilot until 7am <task>` and leave the chat open with the computer awake. The chat continues turn after turn. At
7:00 it gets one last turn to reach a safe point and write a summary, and then the autopilot turns itself off.

### How do I stop Claude Code from pausing to ask whether to continue?

While the autopilot is on, its `Stop` hook answers every finished turn with the next continuation: the deadline, the
time left, the task and the rule "don't ask questions, decide". The run ends at the deadline, when the model writes
`AUTOPILOT: DONE` or `AUTOPILOT: BLOCKED <what it needs>`, or after three turns in a row without progress.

### Does the autopilot survive auto-compact?

Yes. Claude Code still compacts the context when it fills up. The plugin moves that moment to the end of a turn, and
after the compaction it tells the model that the autopilot is on and what it is working on. See
[Compaction](#compaction).

### What happens when the five-hour or weekly usage limit runs out?

Claude Code 2.1.234 and later can wait for a claude.ai usage limit to reset and continue the interrupted task on its
own (on by default). The autopilot has its own wait as well: it reads the reset time from the error message when it
has one, waits, and then wakes the chat to go on. It waits up to 6 hours (`limit_poll_hours`) and never past your
deadline. A limit that resets later turns the autopilot off, and your next message turns it back on. Waiting needs an
interactive session. With both on, Claude Code's continuation counts as your message and the autopilot does not wake
the chat a second time; see [Limits](#limits).

### Can each chat have its own deadline?

Yes. Settings are stored per chat (per `session_id`): "until 11am" in one chat never reaches another chat, even in the
same project.

### Does it work on Windows, macOS and Linux?

Yes. CI runs the tests on all three. On Windows, Claude Code runs hooks through Git for Windows, so that must be
installed.

### Does it send my code anywhere?

No. The plugin makes no network calls of its own; its state and logs stay in `~/.claude/autopilot/`. A
`notify_command` you configure runs whatever you put in it. Claude Code itself talks to Anthropic as it always does.

### How much does it cost?

The plugin is free (MIT). Every continued turn is an ordinary Claude Code turn, so it counts against your Claude plan
or your API bill. A nearer deadline or a lower `max_turns` caps it. A second opinion runs two Opus sub-agents at max
effort, which costs more than an ordinary turn; `opinion_max` caps how many one arming may ask for, and
`"second_opinion": false` turns them off.

### Is it safe to leave it running?

It cannot approve permission prompts: anything you did not allow in advance stops the run until you come back. The
hard stops are the deadline, 200 continuations per arming, three turns without progress, and errors that need you;
"forever" means 24 hours. Hooks fail open: if the plugin itself fails, the chat behaves as if it were not installed.

## Limits

- The chat must stay open: the autopilot runs inside Claude Code and does not start new sessions. Keep the computer
  awake, for example with `caffeinate` on macOS or the power settings on Windows.
- Waking up after an error relies on the `StopFailure` hook. It works in interactive sessions, but not in `claude -p`
  runs.
- Claude Code stops honouring a Stop hook after 8 continuations in a row without a tool call. The no-progress check
  stops the autopilot before that.
- A permission prompt stalls the run (see Permissions).
- Deadlines are read in English and Russian only. A task can be in any language, but a deadline such as «到早上7点»
  is not recognised: the whole line becomes the task and the default deadline (`default_hours`, 8 h) applies.
- The plugin itself recognises stop words in English and Russian only. A stop in another language, or in words it does
  not know, is left to Claude, which is told with every message how to stop the run: the model's judgment, not a
  guarantee. `/autopilot off` always works.
- Claude Code's built-in wait for a usage limit and the autopilot's own wait react to the same limit. Claude Code's
  continuation reaches the plugin as a message, so the autopilot's wake-up then stands down; this is covered by tests,
  not yet tried on a real limit. With a reset more than about an hour away, the autopilot also wakes the chat every 55
  minutes before it, and each of those wakes hits the limit again.
- The plugin cannot tell your messages from other prompts that reach the chat: a scheduled task or `/loop` firing, a
  background sub-agent's report, a message from another session, Claude Code's own continuation after a usage limit.
  Each counts as a message from you: after an error stop it turns the autopilot back on, and one that asks to stop
  the autopilot stops it.
- Claude Code does not say whether a compaction is a recovery from a context-limit error. The plugin recognises one by
  the error in the transcript; if the error is not written there yet, the gate can postpone the recovery, that request
  fails, and the autopilot waits it out like any other API error.

## Troubleshooting

- `autopilot doctor`: checks Python, the state folder, time zones and compaction settings. It also warns about other
  autopilot hooks in your `settings.json`, which would run alongside this plugin.
- `autopilot status`, `autopilot log -n 50`: what this chat's autopilot did and why it stopped.
- `autopilot list`: every chat with the autopilot on. `autopilot list --all` includes finished ones.
- `~/.claude/autopilot/errors.log`: hook failures. Hooks fail open: on an error the chat behaves as if the plugin were
  not installed.
- `/hooks` in Claude Code shows the plugin's six hooks.

## Update

```bash
claude plugin marketplace update claude-autopilot-hooks
claude plugin update autopilot@claude-autopilot-hooks
```

Then restart Claude Code or run `/reload-plugins`: chats that are already open keep the old version until then.
[CHANGELOG.md](CHANGELOG.md) lists what changed.

## Uninstall

```text
/plugin uninstall autopilot@claude-autopilot-hooks
```

Then delete `~/.claude/autopilot/` if you want the state and logs gone too.

## Development

```bash
python -m unittest discover -s tests -v
claude plugin validate .
```

The engine is one standard-library file, `plugins/autopilot/scripts/autopilot.py`. CI runs the tests on Linux,
macOS and Windows with Python 3.13, and on Linux with Python 3.9.

## License

MIT
