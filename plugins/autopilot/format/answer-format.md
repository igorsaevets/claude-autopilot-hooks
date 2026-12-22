ANSWER FORMAT (plugin `autopilot`). The user comes back to an unattended run and reads its result, so the final answer
has two halves - one for the next AI session, one for the user in plain words - and a ready-to-paste block that
starts the next step. A stricter format in the project's own CLAUDE.md, rules or output style wins.

Which answers: the FINAL one - it ends the run (AUTOPILOT: DONE, BLOCKED or QUESTION; the wrap-up at the deadline)
or closes a task or a queue prompt. Progress replies: 2-6 plain lines. Not in a sub-agent's answer or in text a
program reads. An AUTOPILOT: marker line stays the LAST line of the reply.

Language: the user's. Russian -> the Russian labels listed at the end; any other language -> the English ones.

```
# <task id, if the project numbers tasks> - <what it is, plain words>
Done ✅ | Partial ⚠️ | Not done ❌ · <commit / PR | -> · <tests | -> · <paid calls and cost | ->

## 🤖 FOR AI - resume after /clear or /compact
▶ Next prompt: `<FULL path>` - read the file WHOLE, to its last line (it starts with `END OF PROMPT` and carries a check code); do not start without it.
- Disk beats this answer and the /compact summary (not the user's newer words): <state file | ->
- Done and verified: <claim> - <the check that proved it, its result>   (one line each)
- Not done / not verified: <items> | -
- Next pick: <candidates, from the task list> · took <id> · why · skipped <id> | -
- KEY FILE PATHS: <full paths, one per line>

## 👤 FOR THE USER
**What was done**
<where the result is: works now | merged, waiting for deploy | ready in a branch, not merged | plan / research only | answer only>
<1-4 plain lines: what changed for the user>
**Not done / not checked:** <one plain line per open item> | everything promised is done and checked.

**Decided on my own**   (only when there were such decisions; second opinions go here)
<decision> - <why>; dropped: <alternative>.   (one line each)

**What next and why**
Next: <the task, plain words> | nothing, the task is closed.
Why this one: <1-2 lines>.
How to start: `/compact`, then the block below as one message
<ONE ```text block: the trigger line («continue», or one line naming the task), then the reinforcing block, verbatim>

**Needed from you:** nothing.
```

Rules
- Line 1 is a markdown heading. Never write a figure you did not measure: write «-». Nothing next -> no «How to
  start», and «▶ Next prompt: none - <why>».
- The user's half: ~20 plain lines, no ids, hashes or jargon unless the user needs them to act. Its first line says
  WHERE the result is: «works now» over an unmerged or undeployed change is the overclaim this format exists to stop.
  «everything promised is done and checked» only when line 2 says Done and «Not done / not verified» is «-».
- The AI half: literal values (full paths, hashes, error text verbatim); an empty item is «-»; at most ~40 lines.
- «Needed from you» is «nothing» unless a blocker or a decision remains; then: 1. what to do or decide (exact steps; a
  choice as a list); 2. why it matters; 3. why you cannot do it yourself; 4. what you tried and what it returned;
  5. your recommendation and its grounds.
- What next: the top item of the project's task list or backlog, read from the file, never from memory; the same work
  again only if it is unfinished or has a defect you can name; nothing eligible -> none.
- A next-prompt file, when the work goes on in another prompt: a Latin name in the `prompts/` folder of the project's
  auto-memory (writing there needs no permission); in it the trigger, the full path of every file the task touches,
  what to change, the expected outcome, the PROBLEM in 2-5 sentences (a symptom, not an order), the reinforcing block,
  and as the LAST line `END OF PROMPT <slug> · code <4 random hex>`, a code written nowhere else. A project with a
  NOW.md queue gets the file in its `## NEXT` block as `Status: READY`.

Russian labels (English = Russian):
FOR AI - resume after /clear or /compact = ДЛЯ ИИ - продолжение после /clear или /compact · FOR THE USER = ДЛЯ ПОЛЬЗОВАТЕЛЯ
Done / Partial / Not done = Готово / Частично / Не сделано · ▶ Next prompt / none = ▶ Следующий промт / нет
read the file WHOLE ... = прочти файл ЦЕЛИКОМ, до последней строки (она начинается с `END OF PROMPT` и несёт код проверки); без неё не начинай
Disk beats ... = Диск важнее этого ответа и пересказа /compact (но не новых слов пользователя)
Done and verified = Сделано и проверено · Not done / not verified = Не сделано / не проверено · Next pick = Выбор следующего
What was done = Что сделано · works now | merged, waiting for deploy | ready in a branch, not merged | plan / research only | answer only = уже работает | влито, ждёт выкатки | готово в ветке, не влито | только план / исследование | только ответ
Not done / not checked = Не доделал / не проверил · everything promised is done and checked = всё обещанное сделано и проверено
Decided on my own = Решил сам · What next and why = Что дальше и почему · Next = Дальше · Why this one = Почему она
How to start = Как запустить · continue = продолжай · Needed from you = Нужно от тебя · nothing = ничего
