---
name: autopilot
description: Keeps this chat working on its own until a deadline - it continues after every reply, compacts at turn boundaries and waits out API errors and usage limits. Use when the user asks to work unattended, overnight, while they are away, "until 11am", "for 3 hours", "until I stop you", or to turn autopilot on, off, pause it or show its status. Russian triggers - «автопилот», «работай до 11 утра», «работай без меня», «пока не остановлю», «выключи автопилот».
argument-hint: "[deadline] [task] | status | off | pause | resume | help"
---

# Autopilot

The plugin keeps one chat working until a deadline. Every setting belongs to the chat it was set in: a deadline set
here never reaches another chat, and another chat can run its own autopilot with its own deadline at the same time.

Arguments typed after the command, if any: $ARGUMENTS

## 1. Turn it on

**When the user typed `/autopilot ...`**, the plugin's hook has already handled it before this text loaded. If the
context says "AUTOPILOT is ON in this chat ... the plugin's hook armed it", do not arm it again: start the task that
came with the command.

**When the user asked in their own words** ("work on this until 11am", «включи автопилот до 9 утра и доделай
миграцию»), arm it with the command line, from the Bash tool:

```bash
autopilot on --until "11:00" --goal "finish the migration and make the tests pass"
```

- `--until` takes `11:00`, `11am`, `23:30`, `tomorrow 9am`, «до 11 утра», «завтра в 9»; `--for` takes `3h`, `90m`,
  `2h30m`, «2 часа»; `forever` means "until stopped" (capped at 24 hours by default).
- A time zone: `--until "11:00 UTC-8"` or a full ISO time `--until 2026-12-16T11:00-08:00`. Names such as `PT` or
  `Europe/Berlin` need a time-zone database on the machine; an offset always works.
- `--goal` is the task in a few words; the continuation messages repeat it. Without a goal and with a `NOW.md` queue
  in the project (see section 3), the autopilot works through the queue.
- If `autopilot` is not found, run `sh "${CLAUDE_PLUGIN_ROOT}/bin/autopilot" on ...` instead.

Tell the user the line the command printed: it shows the deadline with its time zone and how long is left. If the
deadline the user meant is ambiguous (11 in the morning or at night?), pick the nearer one and say so.

## 2. While it is on

- The user is away. Do not stop to ask and do not use AskUserQuestion: decide, and write down what you decided.
- When the whole task is finished and nothing is needed from the user, end your reply with the line `AUTOPILOT: DONE`.
  A DONE whose «Needed from you» still asks for something is not finished: the plugin gives one more turn, and the
  same answer again ends the run as BLOCKED.
- When only the user can unblock you (a password, 2FA, a payment, a signature, an irreversible step you must not take
  alone), end with `AUTOPILOT: BLOCKED <what you need>`.
- A hard decision you cannot settle from the code, the docs or the task: end with `AUTOPILOT: QUESTION <the question in
  one line>`. The chat gets one more turn in case the user answers (work on what does not depend on it); if the
  question is still open then, the plugin tells you to ask its two reviewer agents (`autopilot:opinion-opus-4-6`,
  `autopilot:opinion-opus-4-7`) for a second opinion, and you decide. Unless the user's settings turn this off; then a
  question stops the run like BLOCKED.
- Your FINAL answer (the one that ends the run or closes a task) uses the two-halves answer format the plugin gives you
  when it arms the chat: a half for the next AI session, then a half for the user, with a ready-to-paste block that
  starts the next step. A stricter format in the project's own instructions wins.
- Anything else you end with is followed by a continuation message from the plugin: keep going.
- Waiting for a long job? Start it in the background (`run_in_background`, Monitor). A turn that ends while background
  work runs is not continued, and the job's notification wakes the chat. Never sleep in a loop.
- Compaction is handled for you: the plugin lets it run at a turn boundary. Never stop to ask for `/compact`.
- Near the deadline, aim for a safe stopping point. After the deadline the plugin asks for one wrap-up reply and then
  turns itself off.

## 3. Queue mode (optional)

A project may keep its task queue in `NOW.md` (or a file named with `--queue`), in a block like:

```markdown
## NEXT
Status: READY
Prompt: `prompts/next-task.md`
```

With the autopilot on, the plugin sends the READY prompt when a turn ends. Mark the block `Status: TAKEN` while you
work on it; when it is done, put the next prompt there as `READY`, or write `Status: NONE` when nothing is left, which
ends the run. A queue that comes with the project (its `NOW.md` or its `.claude/autopilot.json`) may name only prompt
files inside the project; a prompt outside turns the autopilot off and says why.

## 4. Status, pause, off

- `autopilot status` - this chat's deadline, continuations used, what it works on, why it stopped.
- `autopilot pause` / `autopilot resume` - stop continuing for a while, then go on until the same deadline. The user
  can also type "pause", «пауза» or "pause the autopilot".
- `autopilot off` - turn it off in this chat. The user can also type `/autopilot off`, a short stop such as "stop",
  «стоп», «хватит», "don't continue", or "stop the autopilot".
- While the autopilot is on, every user message reaches you with a note that names the exact `off` command for this
  chat. When the user asks in other words or another language to end the unattended run, run that command before you
  answer. A correction or a new instruction («хватит рефакторить, займись тестами», "stop using tabs") is not a stop.
- In a chat whose run has ended, a user message that names the autopilot reaches you with a note that names the exact
  `on` command for this chat, and `resume` while the old deadline is still ahead. When the user asks in plain words to
  turn it on again, run `resume` for the same deadline or `on --until "<deadline>" --goal "<task>"` for a new one, then
  answer. A question or a remark about the autopilot is not such a request.
- `autopilot list` - every chat on this machine that has it on.
- `autopilot doctor` - checks Python, the state folder, time zones and compaction settings.
