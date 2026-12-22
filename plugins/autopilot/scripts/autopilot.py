#!/usr/bin/env python3
"""autopilot - keep a Claude Code chat working on its own until a deadline.

The plugin's hooks run `autopilot hook <event>` with the hook's JSON on stdin; people and Claude run the same file from a
shell (`autopilot on --until 11:00`, `autopilot status`). Standard library only, Python 3.9 or newer.

Everything is per chat. Chat <session_id> keeps its state in <home>/sessions/<session_id>.json, so a deadline set in one
chat never reaches another. <home> is $AUTOPILOT_HOME, else $CLAUDE_CONFIG_DIR/autopilot, else ~/.claude/autopilot.
Settings, later wins: built-in defaults, <home>/config.json, <project>/.claude/autopilot.json, what the chat armed with.

Every hook fails open: an exception goes to <home>/errors.log and the chat carries on as if the plugin were absent.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import traceback

VERSION = "1.1.1"
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS = {
    "default_hours": 8,          # /autopilot with no deadline
    "forever_hours": 24,         # "until I stop you"
    "max_days": 30,              # a deadline further away is refused
    "max_turns": 200,            # continuations one arming may send
    "no_progress_cap": 3,        # continued turns in a row without one successful tool call
    "compact_gate": True,        # defer auto-compaction to the next turn boundary
    "ceiling_tokens": 460000,    # ... but never past this context size
    "ceiling_ratio": 0.8,        # ... nor past this share of the model's context window
    "assumed_window": 200000,    # window size until a Stop hook reports the real one
    "idle_minutes": 50,          # a chat idle this long may compact at any time
    "boundary_minutes": 30,      # how long a turn boundary stays open for a compaction
    "queue": "auto",             # a NOW.md-style queue: a path, "auto" (look for one) or null
    "continue_prefix": "",       # first line of every continuation, e.g. "Continue."
    "append_file": None,         # a file appended to every continuation (a ```text fence inside it wins)
    "wrapup": True,              # at the deadline: one last turn to reach a safe stop and summarise
    "wrapup_minutes": 15,        # warn the model this close to the deadline
    "error_cap": 4,              # API errors in a row waited out before the autopilot gives up
    "limit_poll_hours": 6,       # how long a usage limit is waited out
    "max_wait_seconds": 3300,    # one wait inside the StopFailure hook (its timeout in hooks.json is 3600)
    "notify_command": None,      # a shell command run when the autopilot stops in a chat
    "keep_days": 14,             # finished chats' files are pruned after this many days
    "answer_format": True,       # while on: final answers in two halves (FOR AI / FOR THE USER) with a reinforcing block
    "reinforcing_file": None,    # that block's file (a ```text fence inside wins); default <claude dir>/reference/...
    "second_opinion": True,      # a question still open after one more turn goes to two reviewer sub-agents
    "opinion_max": 3,            # second opinions one arming may ask for; past it a question stops the run
}

MARK_DONE = re.compile(r"(?mi)^[ \t*_`#-]*AUTOPILOT:\s*DONE\b")
MARK_BLOCKED = re.compile(r"(?mi)^[ \t*_`#-]*AUTOPILOT:\s*BLOCKED\b[ \t:*_`-]*(.*)$")
MARK_QUESTION = re.compile(r"(?mi)^[ \t*_`#-]*AUTOPILOT:\s*QUESTION\b[ \t:*_`-]*(.*)$")
# The two-halves handoff format (plugin long-project-handoff): a final answer opens with a heading and carries a ▶ line.
NEED_LABEL = re.compile(r"(?i)^[ \t*_#>-]*(?:Нужно от (?:тебя|вас)|Needed from you|Need from you)[ \t]*[:*_]*[ \t]*(.*)$")
NOTHING = re.compile(r"(?i)^[\W_]*(?:(?:ничего|nothing)\b.*|(?:нет|none|no|n/?a)?[\W_]*)$")
NO_NEXT = re.compile(r"(?i)▶\s*\**\s*(?:Следующий пром[пт]{1,2}|Next prompt)\s*\**\s*:\s*\**\s*(?:нет|none|no)(?![\w-])")
# "stop the autopilot", "выключи автопилот", "turn the autopilot off", "autopilot off" - at most one word between the
# verb and the autopilot, never right after a negation; Russian verbs only as a request (imperative or infinitive:
# «выключает автопилот» describes, it does not ask). stop_request() decides whether such words are a request (not a
# question, a quote, a description or a negation further back).
_AP = r"(?:автопилот\w*|auto-?pilot)"
_NOT_AFTER = r"(?<!не\s)(?<!not\s)(?<!don't\s)(?<!dont\s)"
STOP_PHRASE = re.compile(
    r"(?i)" + _NOT_AFTER + r"\b(?:(?P<pause>pause|приостанов(?:и|ите|ить)|приостанавлива(?:й|йте|ть))|"
    r"выключ(?:и|ите|ай|айте|ить|ать)|выруб(?:и|ите|ай|айте|ить|ать)|отключ(?:и|ите|ай|айте|ить|ать)|"
    r"останов(?:и|ите|ить)|останавлива(?:й|йте|ть)|прекрат(?:и|ите|ить)|прекраща(?:й|йте|ть)|"
    r"заверш(?:и|ите|ай|айте|ить|ать)|законч(?:и|ите|ить)|заканчива(?:й|йте|ть)|отмен(?:и|ите|ить)|"
    r"отменя(?:й|йте|ть)|стоп|хватит|turn\s+off|switch\s+off|shut\s+(?:off|down)|stop|disable|deactivate|quit|end|"
    r"cancel|kill|terminate|halt|abort|exit)\s+(?:[\w'-]+\s+)?" + _AP + r"\b|" +
    _NOT_AFTER + r"\b(?:turn|switch|shut)\s+(?:[\w'-]+\s+)?" + _AP + r"\s+(?:off|down)\b|"
    r"\b" + _AP + r"\s*[:,-]?\s*(?:(?P<pause2>pause|пауза|приостанов(?:и|ите|ить))|выкл(?:ючи|ючите|ючай|ючайте|"
    r"ючить)?|откл(?:ючи|ючите|ючай|ючайте|ючить)?|off|стоп|хватит|stop)\b")
# A short message made only of these words ends the run too (1.0.3): «стоп», «хватит», «не продолжай», "stop",
# "that's enough", "don't continue". Any other word («хватит рефакторить, займись тестами», "don't stop") leaves the
# call to the model, which the prompt hook tells how to stop the run.
_PLAIN_PAUSE = re.compile(r"(?<![\w'-])(?:(?:поставь|поставьте)\s+на\s+паузу|на\s+паузу|пауза|pause|приостановись|"
                          r"приостановитесь)(?![\w'-])")
_PLAIN_STOP = re.compile(
    r"(?<![\w'-])(?:хватит\s+продолжать|хватит|стоп|довольно|отбой|прекрати(?:те)?|прекращай(?:те)?|прекратить|"
    r"остановись|остановитесь|остановиться|заканчивай(?:те)?|закончи(?:те)?|закругляйся|закругляйтесь|"
    r"заверши(?:те)?|завершай(?:те)?|выключись|отключись|не\s+(?:надо\s+|нужно\s+)?продолжа(?:й|йте|ть)|"
    r"на\s+(?:сегодня|сейчас|этом)\s+все|все\s+на\s+(?:сегодня|сейчас)|stop\s+continuing|stop|halt|quit|exit|abort|"
    r"cancel|terminate|kill|end|enough|no\s+more|(?:don'?t|do\s+not)\s+continue|no\s+need\s+to\s+continue|"
    r"(?:all|it|done)\s+for\s+(?:today|now|tonight|the\s+day)|shut\s+down)(?![\w'-])")
_PLAIN_MAX_WORDS = 12
_FILLER = {"ok", "okay", "so", "and", "but", "hey", "well", "then", "also", "но", "а", "и", "ну", "так", "ладно",
           "хорошо", "окей", "слушай"}
_ASKS = {"how", "what", "why", "when", "where", "which", "who", "whom", "whose", "whether", "if", "do", "does", "did",
         "is", "are", "am", "was", "were", "should", "shall", "can", "could", "would", "will", "may", "might", "как",
         "что", "чего", "почему", "зачем", "когда", "где", "какой", "какая", "какое", "какие", "кто", "сколько", "разве",
         "если"}
_WH = {"how", "what", "why", "when", "where", "whether", "if", "как", "что", "почему", "зачем", "когда", "если", "ли"}
_PLEASE = {"please", "pls", "plz", "kindly", "пожалуйста", "можешь", "можете", "давай", "давайте"}
_PLEASE2 = {("can", "you"), ("could", "you"), ("would", "you"), ("will", "you"), ("мог", "бы"), ("могла", "бы"),
            ("могли", "бы"), ("будь", "добр"), ("будь", "добра"), ("будьте", "добры")}
_NEG = {"not", "never", "don't", "dont", "doesn't", "doesnt", "didn't", "didnt", "shouldn't", "shouldnt", "won't",
        "wont", "can't", "cant", "cannot", "mustn't", "mustnt", "isn't", "aren't", "without", "не", "нельзя", "никогда",
        "незачем", "без"}
_FORGET = {"forget", "hesitate", "забудь", "забудьте", "забывай", "забывайте"}
_DET = {"the", "a", "an", "this", "that", "its", "his", "her", "their", "our", "your", "my", "of", "at", "in", "on", "by",
        "for", "with", "from"}                                           # 'at the end the autopilot ...': a noun
_AP_LEAD = _FILLER | _PLEASE | {"the", "your", "this", "my", "now"}      # 'ok, the autopilot: off'
_PLAIN_FILLER = _FILLER | _PLEASE | {
    "now", "right", "alright", "all", "it", "that", "that's", "thats", "this", "is", "the", "for", "today", "tonight",
    "here", "anymore", "any", "more", "working", "work", "run", "mode", "thanks", "thank", "you", "i'm", "im",
    "we're", "just", "really", "already", "yes", "yeah", "can", "could", "would", "immediately", "asap", "ок",
    "все", "уже", "сейчас", "теперь", "тогда", "на", "сегодня", "этом", "это", "пока", "больше", "совсем", "вообще",
    "же", "работать", "работу", "спасибо", "ты", "вы", "срочно", "немедленно", "прямо", "сразу", "плиз"}
MENTION = re.compile(r"(?i)автопилот|auto-?pilot")
# 1.0.4: words that ask for a run, in a chat whose run has ended. They only decide whether the re-arm hint repeats in
# a chat that keeps talking about the autopilot; the hint is advice to the model and changes no state, so a false
# match costs one line of context and the list is generous.
REARM_CUE = re.compile(r"(?i)\b(?:start|restart|enable|re-?enable|re-?arm|arm|resume|again|back|continue|keep|until|"
                       r"till|overnight|tonight)\b|\b(?:turn|switch|put|flip|set|get)\s+(?:\S+\s+){0,3}?on\b|"
                       r"\bauto-?pilot\s+on\b|\bon\s+(?:again|until|till|for|tonight|overnight)\b|\bfor\s+\d|"
                       r"включ|\bвкл\b|запуст|снова|опять|ещ[её]\s+раз|заново|обратно|возобнов|продолж|"
                       r"\bверн(?:и|ите|уть)\b|\bдо\s+(?:\d|утра|вечера|обеда|ночи|завтра|полуночи)|\bна\s+\d|"
                       r"\bна\s+(?:всю\s+)?ночь|ночью|без\s+меня|пока\s+не")
REARM_QUIET_MIN = 30
SLASH = re.compile(r"^\s*/(?:autopilot:)?autopilot(?=\s|$)(.*)$", re.IGNORECASE | re.DOTALL)
LIMIT_TEXT = re.compile(r"hit\s+your\s+(?:[\w-]+\s+){0,2}limit|usage\s+limit|out\s+of\s+(?:usage\s+)?credits|"
                        r"limit\s+reached", re.IGNORECASE)
RESET_RE = re.compile(r"resets\s+(?:on\s+)?(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
                      r"(?P<day>\d{1,2}),?\s+)?(?:at\s+)?(?P<h>\d{1,2})(?:(?::(?P<mi>\d{2}))?\s*(?P<ap>am|pm)\b|"
                      r":(?P<mi24>\d{2})(?!\d))(?:\s*\((?P<tz>[A-Za-z_]+(?:/[A-Za-z_+-]+){1,2})\))?", re.IGNORECASE)
_MON = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
FATAL_ERRORS = {"authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error",
                "model_not_found", "invalid_request", "cloud_credential_error"}

OFF_CMDS = {"off", "stop", "disable", "выкл", "выключи", "выключить", "стоп", "отключи", "отключить", "хватит"}
STATUS_CMDS = {"status", "статус", "?", "info", "state"}
PAUSE_CMDS = {"pause", "пауза", "приостанови"}
RESUME_CMDS = {"resume", "unpause", "возобнови", "возобновить"}
HELP_CMDS = {"help", "-h", "--help", "помощь", "справка", "usage"}
ARM_WORDS = {"on", "start", "enable", "вкл", "включи", "включить", "запусти", "go"}

RULES = ("Rules while the user is away: do not stop to ask and do not call AskUserQuestion - decide, and say what you "
         "decided. When the whole task is finished and nothing is needed from the user, end your reply with the line "
         "`AUTOPILOT: DONE`. If only the user can unblock you (a password, 2FA, a payment, a signature, an "
         "irreversible step you must not take alone), end with `AUTOPILOT: BLOCKED <what you need>`.%s Waiting for a "
         "long job? Run it in the background (run_in_background or Monitor): a turn that ends while background work "
         "runs is not continued, and the job's notification wakes the chat. Compaction is handled for you: never stop "
         "to ask for /compact.")
QUESTION_RULE = (" Only a hard decision you cannot settle from the code, the docs or the task may end your reply with "
                 "`AUTOPILOT: QUESTION <the question in one line>`: the chat works one more turn in case the user "
                 "answers, then two reviewer sub-agents give a second opinion and you decide.")
# 1.1.0: the plugin's own reviewer agents (plugins/autopilot/agents/), called by their plugin-scoped names.
OPINION_AGENTS = ("autopilot:opinion-opus-4-6", "autopilot:opinion-opus-4-7")
QUESTION_TEXT = ("Your reply asks the user: «%s». The user is away and has not answered. Do not wait: in this "
                 "one turn, work on whatever does not depend on the answer. If only the user can give it (a password, "
                 "2FA, a payment, a signature, a physical device, an irreversible step you must not take alone), end "
                 "with `AUTOPILOT: BLOCKED <what you need>` instead. If you can settle it yourself after all, do, say "
                 "what you decided, and go on. If it is still open when this turn ends, end your reply with the line "
                 "`AUTOPILOT: QUESTION <the question in one line>`: the plugin then asks two reviewer sub-agents for a "
                 "second opinion.")
# 1.1.1: put before QUESTION_TEXT when the reply that asks also said AUTOPILOT: DONE.
DONE_NEED_TEXT = ("Your reply ends with `AUTOPILOT: DONE`, but its «Needed from you» still asks the user for "
                  "something, so the run is not finished yet. Write «nothing» there only when it is true.")
OPINION_TEXT = ("Your question is still open after one more turn, and the user has not answered: «%s». Get a "
                "second opinion now instead of waiting:\n"
                "1. If only the user can do it (a password, 2FA, a payment, a signature, a physical device, an "
                "irreversible step you must not take alone), end with `AUTOPILOT: BLOCKED <what you need>` and stop.\n"
                "2. Write a short brief: the question, the options and their trade-offs, the facts and constraints you "
                "know, and the full paths of the files that matter - files inside the project only; no secrets, keys or "
                "personal data.\n"
                "3. In ONE message start two Agent tool calls with that brief, subagent_type `%s` and `%s`, and wait for "
                "both answers.\n"
                "4. Take the answer they agree on, or the better-argued one; never take a step either reviewer calls "
                "unsafe or irreversible. A reviewer that fails to start (its model is not available to this account) is "
                "skipped; if neither answers, decide yourself.\n"
                "5. Name the decision and each reviewer's verdict under «Decided on my own» in your final "
                "answer, then go on with the task. Do not ask this question again.")
FORMAT_REMINDER = ("Your FINAL answer (the one that ends the run, or closes a task or a queue prompt) uses the two-halves "
                   "answer format the plugin gave you: \U0001F916 FOR AI, then \U0001F464 FOR THE USER, with the "
                   "reinforcing block in «How to start».")
FORMAT_LIMIT = 9800          # a hook's additionalContext is cut at 10,000 characters (UTF-16 units, as Claude Code counts)
REINFORCING_INLINE = 2000    # a longer reinforcing block of the user's own is named by its path instead


def rules(cfg):
    return RULES % (QUESTION_RULE if cfg.get("second_opinion") else "")


# ---------------------------------------------------------------- time
def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    if not t:
        return None
    u = t.astimezone(dt.timezone.utc)
    return u.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (u.microsecond // 1000)


_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:[.,](\d+))?)?)?\s*"
                  r"(Z|[+-]\d{2}(?::?\d{2})?)?$", re.IGNORECASE)


def parse_iso(s, local_if_naive=False):
    """An ISO-8601 time as an aware datetime, or None. A time without a zone is UTC, or local with local_if_naive."""
    if not s:
        return None
    m = _ISO.match(str(s).strip())
    if not m:
        return None
    y, mo, d, hh, mi, ss, frac, tz = m.groups()
    try:
        t = dt.datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0), int(ss or 0),
                        int((frac or "0")[:6].ljust(6, "0")))
    except ValueError:
        return None
    if tz is None:
        return t.astimezone() if local_if_naive else t.replace(tzinfo=dt.timezone.utc)
    if tz.upper() == "Z":
        return t.replace(tzinfo=dt.timezone.utc)
    off = _iso_offset(tz)
    return t.replace(tzinfo=dt.timezone(off)) if off is not None else None


def _iso_offset(tz):
    """'+05:30' -> timedelta, or None when it cannot be a UTC offset (hours over 23, minutes over 59)."""
    digits = tz[1:].replace(":", "")
    hh, mm = int(digits[:2]), int(digits[2:4] or 0)
    if hh > 23 or mm > 59:
        return None
    off = dt.timedelta(hours=hh, minutes=mm)
    return off if tz[0] == "+" else -off


def span(seconds):
    s = int(max(0, seconds))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    if d:
        return "%dd %dh" % (d, h)
    if h:
        return "%dh %02dm" % (h, m)
    return "%dm" % m


def local_label(t, now=None):
    """'Tue 16 Dec 11:00 (local time, UTC-08:00), in 7h 12m'."""
    if not t:
        return "-"
    now = now or utcnow()
    loc = t.astimezone()
    z = loc.strftime("%z")
    zone = "UTC%s%s:%s" % (z[0], z[1:3], z[3:5]) if len(z) >= 5 else "local"
    delta = (t - now).total_seconds()
    rel = ("in " + span(delta)) if delta > 0 else (span(-delta) + " ago")
    return "%s %d %s %s (local time, %s), %s" % (loc.strftime("%a"), loc.day, loc.strftime("%b"),
                                                 loc.strftime("%H:%M"), zone, rel)


# ---------------------------------------------------------------- reading a deadline
_TZ_ALIASES = {
    "utc": "UTC", "gmt": "UTC", "z": "UTC",
    "pt": "America/Los_Angeles", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
    "la": "America/Los_Angeles", "лос-анджелесу": "America/Los_Angeles",
    "mt": "America/Denver", "mst": "America/Denver", "mdt": "America/Denver",
    "ct": "America/Chicago", "cst": "America/Chicago", "cdt": "America/Chicago",
    "et": "America/New_York", "est": "America/New_York", "edt": "America/New_York", "ny": "America/New_York",
    "нью-йорку": "America/New_York",
    "london": "Europe/London", "лондону": "Europe/London", "bst": "Europe/London",
    "cet": "Europe/Berlin", "cest": "Europe/Berlin", "berlin": "Europe/Berlin", "берлину": "Europe/Berlin",
    "kyiv": "Europe/Kiev", "kiev": "Europe/Kiev", "киеву": "Europe/Kiev",
    "msk": "Europe/Moscow", "мск": "Europe/Moscow", "moscow": "Europe/Moscow", "москве": "Europe/Moscow",
    "jst": "Asia/Tokyo", "tokyo": "Asia/Tokyo",
}
_FOREVER = re.compile(r"^(?:forever|indefinitely|no\s+limit|unlimited|until\s+(?:i\s+)?stop(?:ped)?(?:\s+(?:it|you))?|"
                      r"пока\s+не\s+(?:останов\w*|выключ\w*|отключ\w*|скажу)(?:\s+(?:тебя|вас|его|автопилот))?|"
                      r"бессрочно|без\s+(?:ограничени\w*|срока|лимита))$")
_PREP_CLOCK = {"until", "till", "til", "to", "by", "at", "до", "к", "в"}
_PREP_DUR = {"for", "in", "на", "через"}
_DAY_WORDS = {"today": 0, "tonight": 0, "сегодня": 0, "tomorrow": 1, "завтра": 1, "послезавтра": 2}
_CLOCK = re.compile(r"^(\d{1,2})(?:[:.h](\d{2}))?\s*(a\.?m\.?|p\.?m\.?|утра|дня|вечера|ночи|h|ч|часа|часов|час)?$")
_UNITS = (("d", r"d|days?|дн(?:я|ей)|день|сут(?:ки|ок)", 86400),
          ("h", r"h|hrs?|hours?|ч|час(?:а|ов)?", 3600),
          ("m", r"m|mins?|minutes?|м|мин(?:ут[аы]?|уту)?", 60))


def _zone(name):
    if name.upper() == "UTC":
        return dt.timezone.utc, None
    try:
        from zoneinfo import ZoneInfo
    except ImportError:
        return None, "named time zones need Python 3.9 or newer"
    for cand in (name, "/".join(p.title() for p in name.split("/"))):
        try:
            return ZoneInfo(cand), None
        except Exception:
            continue
    return None, ("unknown time zone %r here (no tz database? `pip install tzdata`, or write the offset: "
                  "11:00 UTC-8)" % name)


def _split_tz(text):
    """(text without a trailing time zone, tzinfo or None, error or None)."""
    m = re.search(r"(?:^|\s)(?:по\s+|in\s+)?((?:utc|gmt)\s*[+-]\s*\d{1,2}(?::?\d{2})?|[+-]\d{2}:?\d{2})$", text, re.I)
    if m:
        mm = re.match(r"(?:utc|gmt)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.sub(r"\s+", "", m.group(1)), re.I)
        off = dt.timedelta(hours=int(mm.group(2)), minutes=int(mm.group(3) or 0))
        if off > dt.timedelta(hours=14) or int(mm.group(3) or 0) > 59:
            return text[:m.start()].strip(), None, "UTC offset out of range: %s" % m.group(1)
        return text[:m.start()].strip(), dt.timezone(off if mm.group(1) == "+" else -off), None
    m = re.search(r"(?:^|\s)(?:по\s+|in\s+)?([A-Za-z]+/[A-Za-z_]+(?:/[A-Za-z_]+)?|[A-Za-zА-Яа-яЁё-]+)$", text)
    if m:
        word = m.group(1)
        name = word if "/" in word else _TZ_ALIASES.get(word.lower())
        if name:
            tz, err = _zone(name)
            return text[:m.start()].strip(), tz, err
    return text, None, None


def _duration(body, days_word_ok):
    body = body.strip()
    special = {"час": 3600, "hour": 3600, "an hour": 3600, "a hour": 3600, "one hour": 3600, "полчаса": 1800,
               "half an hour": 1800, "сутки": 86400, "a day": 86400, "day": 86400, "день": 86400}
    if body in special:
        return special[body]
    total, pos = 0, 0
    units = [(k, pat, sec) for k, pat, sec in _UNITS]
    step = re.compile(r"\s*(?:and\s+|и\s+|,\s*)?(\d+(?:[.,]\d+)?)\s*(%s)(?![a-zа-яё])" % "|".join(p for _, p, _ in units))
    while pos < len(body):
        m = step.match(body, pos)
        if not m:
            return None
        unit = m.group(2)
        if unit == "дня" and not days_word_ok:
            return None                     # «до 2 дня» is 14:00, «на 2 дня» is two days
        sec = next(s for _, p, s in units if re.fullmatch(p, unit))
        total += float(m.group(1).replace(",", ".")) * sec
        pos = m.end()
    return int(total) if total > 0 else None


def parse_when(text, now=None, forever_hours=24, max_days=30, allow_bare=True):
    """(deadline as an aware UTC datetime, kind, error); kind is clock | duration | date | forever."""
    now = now or utcnow()
    raw = " ".join(str(text or "").split()).strip(" .,!;")
    if not raw:
        return None, None, "no deadline given"
    low = raw.lower().replace("ё", "е")
    if _FOREVER.match(low):
        return now + dt.timedelta(hours=forever_hours), "forever", None
    t = parse_iso(raw, local_if_naive=True)
    if t:
        return _checked(t, now, "date", max_days)
    m = _ISO.match(raw)
    if m and m.group(8) and m.group(8).upper() != "Z" and _iso_offset(m.group(8)) is None:
        return None, None, "UTC offset out of range: %s" % m.group(8)
    raw2, tz, err = _split_tz(raw)
    if err:
        # A broken zone after a time it would apply to («11:00 UTC+25») is the user's typo. After other
        # words («3h review the PT») the text is simply not a deadline.
        t2, _, _ = parse_when(raw2 + " +00:00", now, forever_hours, max_days)
        return None, None, err if t2 else "could not read the deadline %r" % raw
    words = raw2.lower().replace("ё", "е").split()
    mode = None
    if words and words[0] in _PREP_CLOCK:
        mode, words = "clock", words[1:]
    elif words and words[0] in _PREP_DUR:
        mode, words = "duration", words[1:]
    body = " ".join(words)
    if not body:
        return None, None, "no time after %r" % raw
    if mode != "clock" and tz is None:
        secs = _duration(body, days_word_ok=(mode == "duration"))
        if secs:
            return _checked(now + dt.timedelta(seconds=secs), now, "duration", max_days)
        if mode == "duration":
            return None, None, "could not read the duration %r" % raw
    day = None
    m = re.search(r"(?:^|\s)(today|tonight|tomorrow|сегодня|завтра|послезавтра)(?=\s|$)", body)
    if m:
        day = _DAY_WORDS[m.group(1)]
        body = (body[:m.start()] + " " + body[m.end():]).strip()
    body = re.sub(r"^(?:at|в|до|by|until|к)\s+", "", body)
    if body in ("noon", "midday", "полдень", "полудня"):
        h, mi = 12, 0
    elif body in ("midnight", "полночь", "полуночи"):
        h, mi = 0, 0
    else:
        mm = _CLOCK.match(body)
        if not mm:
            return None, None, "could not read the deadline %r" % raw
        if not (mm.group(2) or mm.group(3) or mode or day is not None or tz or allow_bare):
            return None, None, "a bare number is not a deadline here"
        h, mi, suf = int(mm.group(1)), int(mm.group(2) or 0), (mm.group(3) or "").replace(".", "")
        if suf in ("am", "утра") and h == 12:
            h = 0
        elif suf == "вечера" and h == 12:
            h = 0                           # «12 вечера» is midnight
        elif suf in ("pm", "дня", "вечера") and h < 12:
            h += 12
        elif suf == "ночи":
            h = 0 if h == 12 else (h + 12 if 8 <= h <= 11 else h)    # «8 ночи» 20:00, «2 ночи» 02:00
        if h > 23 or mi > 59:
            return None, None, "no such time of day: %r" % raw
    if tz is not None:
        base = now.astimezone(tz)
        target = dt.datetime(base.year, base.month, base.day, h, mi, tzinfo=tz) + dt.timedelta(days=day or 0)
        if day is None and target <= now:
            target += dt.timedelta(days=1)
    else:
        base = now.astimezone()
        naive = dt.datetime(base.year, base.month, base.day, h, mi) + dt.timedelta(days=day or 0)
        target = naive.astimezone()
        if day is None and target <= now:
            target = (naive + dt.timedelta(days=1)).astimezone()
    return _checked(target, now, "clock", max_days)


def _checked(t, now, kind, max_days):
    t = t.astimezone(dt.timezone.utc)
    if t <= now:
        return None, None, "that time has already passed: %s" % local_label(t, now)
    if (t - now).total_seconds() > max_days * 86400:
        return None, None, "the deadline is more than %d days away" % max_days
    return t, kind, None


def split_when_task(words, cfg, now):
    """'/autopilot until 11am fix the parser' -> (deadline, kind, task, error). No deadline -> default_hours."""
    words = list(words)
    while words and words[0].lower() in ARM_WORDS:
        words.pop(0)
    if not words:
        return now + dt.timedelta(hours=float(cfg["default_hours"])), "default", "", None
    if "--" in words:
        i = words.index("--")
        head, task = " ".join(words[:i]), " ".join(words[i + 1:])
        if not head:
            return now + dt.timedelta(hours=float(cfg["default_hours"])), "default", task, None
        t, kind, err = parse_when(head, now, cfg["forever_hours"], cfg["max_days"])
        return t, kind, task, err
    first_err = None
    for n in range(min(len(words), 7), 0, -1):
        t, kind, err = parse_when(" ".join(words[:n]), now, cfg["forever_hours"], cfg["max_days"],
                                  allow_bare=(n == len(words)))
        if not err:
            return t, kind, " ".join(words[n:]), None
        if "time zone" in err or "offset" in err:
            return None, None, "", err     # «11:00 UTC+25 fix»: the shorter «11:00» would drop the zone
        if any(w in err for w in ("passed", "days away", "no such time")):
            first_err = first_err or err
    if first_err:
        return None, None, "", first_err
    return now + dt.timedelta(hours=float(cfg["default_hours"])), "default", " ".join(words), None


# ---------------------------------------------------------------- files
def home():
    h = os.environ.get("AUTOPILOT_HOME")
    if h:
        return h
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "autopilot")


def _safe(sid):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(sid or ""))[:120] or "unknown"


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def state_path(sid):
    return os.path.join(home(), "sessions", _safe(sid) + ".json")


def load_state(sid):
    return _read_json(state_path(sid)) if sid else {}


def save_state(st):
    st["updated_at"] = iso(utcnow())
    _write_json(state_path(st.get("session_id")), st)


def project_config_path(project_dir):
    return os.path.join(project_dir, ".claude", "autopilot.json") if project_dir else None


# A project's .claude/autopilot.json arrives with every clone of that project, so it must not run commands on this
# machine or read files outside the project: those keys count only from the user's own config.json.
USER_ONLY = ("notify_command",)
PATH_KEYS = ("append_file", "queue", "reinforcing_file")


def _inside(path, root):
    try:
        p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(root))
        return os.path.commonpath([p, r]) == r
    except (ValueError, OSError):
        return False


def project_overrides_refused(project_dir):
    """The keys a project's config sets that load_config ignores, for doctor to name."""
    path = project_config_path(project_dir)
    if not path or not os.path.isfile(path):
        return []
    refused = []
    for k, v in _read_json(path).items():
        if k in USER_ONLY and v:
            refused.append(k)
        elif k in PATH_KEYS and isinstance(v, str) and v not in ("auto", ""):
            if not _inside(os.path.join(project_dir, os.path.expanduser(v)), project_dir):
                refused.append(k)
    return refused


def _fits(k, v):
    """A config value of the default's type: a quoted "false" or a 0 must not turn a switch on or off by accident."""
    d = DEFAULTS[k]
    if isinstance(d, bool):
        return isinstance(v, bool)
    if isinstance(d, (int, float)):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e9
    if d is None or k == "queue":
        return v is None or isinstance(v, str)
    return isinstance(v, str)


def load_config(project_dir=None):
    cfg = dict(DEFAULTS)
    from_project = []
    for path, base, is_project in ((os.path.join(home(), "config.json"), home(), False),
                                   (project_config_path(project_dir), project_dir, True)):
        if not path or not os.path.isfile(path):
            continue
        for k, v in _read_json(path).items():
            if k not in DEFAULTS or (is_project and k in USER_ONLY) or not _fits(k, v):
                continue
            if k in PATH_KEYS and isinstance(v, str) and v not in ("auto", "") and base:
                v = os.path.normpath(os.path.join(base, os.path.expanduser(v)))
                if is_project and not _inside(v, base):
                    continue
            cfg[k] = v
            if is_project:
                from_project.append(k)
    cfg["max_wait_seconds"] = min(3300, max(60, cfg["max_wait_seconds"]))
    cfg["keep_days"] = max(1, cfg["keep_days"])
    cfg["_project_keys"] = from_project
    return cfg


def _rotate(path, limit):
    try:
        if os.path.getsize(path) > limit:
            os.replace(path, path + ".1")
    except OSError:
        pass


def _append(path, text):
    """Append to a file only its owner can read: logs quote the user's words and the stop reasons."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(text)


def log(sid, event, **kw):
    path = os.path.join(home(), "logs", _safe(sid) + ".jsonl")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _rotate(path, 512 * 1024)
        rec = {"ts": iso(utcnow()), "event": event}
        rec.update({k: v for k, v in kw.items() if v is not None})
        _append(path, json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


def log_error(where):
    path = os.path.join(home(), "errors.log")
    try:
        os.makedirs(home(), exist_ok=True)
        _rotate(path, 256 * 1024)
        _append(path, "%s %s\n%s\n" % (iso(utcnow()), where, traceback.format_exc()))
    except OSError:
        pass


def prune(keep_days):
    cutoff = utcnow() - dt.timedelta(days=float(keep_days))
    sdir = os.path.join(home(), "sessions")
    try:
        names = os.listdir(sdir)
    except OSError:
        return
    for name in names:
        if not name.endswith(".json"):
            continue
        st = _read_json(os.path.join(sdir, name))
        t = parse_iso(st.get("updated_at"))
        if st.get("status") != "on" and t and t < cutoff:
            for p in (os.path.join(sdir, name), os.path.join(home(), "logs", name[:-5] + ".jsonl"),
                      os.path.join(home(), "logs", name[:-5] + ".jsonl.1")):
                try:
                    os.unlink(p)
                except OSError:
                    pass
    cdir = os.path.join(home(), "claims")
    try:
        claims = os.listdir(cdir)
    except OSError:
        claims = []
    for name in claims:
        if not name.endswith(".json"):
            continue                        # a claim's .lock folder is removed by the chat that made it
        t = parse_iso(_read_json(os.path.join(cdir, name)).get("at"))
        if t and t < cutoff:
            try:
                os.unlink(os.path.join(cdir, name))
            except OSError:
                pass


# ---------------------------------------------------------------- reading the chat and its queue
def scan_transcript(path, since=None, tail_bytes=8_000_000):
    """From the transcript's tail: ctx = context tokens of the last main-thread request (None when unknown, e.g. right
    after a compaction), last = time of that reply, error_after = an API-error entry is newer than that reply,
    ok_since = successful tool results newer than `since`."""
    out = {"ctx": None, "last": None, "error_after": False, "ok_since": 0}
    if not path or not os.path.isfile(path):
        return out
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail_bytes))
            chunk = f.read()
    except OSError:
        return out
    ctx_done = False
    for raw in reversed(chunk.split(b"\n")):
        if not raw.strip():
            continue
        if not ctx_done and b'"compact_boundary"' in raw:
            ctx_done = True
            if since is None:
                break
            continue
        if b'"assistant"' not in raw and b'"tool_result"' not in raw:
            continue
        try:
            d = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            continue
        if d.get("isSidechain"):
            continue
        ts = parse_iso(d.get("timestamp"))
        msg = d.get("message") or {}
        kind = d.get("type")
        if kind == "user" and since is not None and ts and ts > since:
            content = msg.get("content")
            if isinstance(content, list):
                out["ok_since"] += sum(1 for c in content if isinstance(c, dict) and c.get("type") == "tool_result"
                                       and not c.get("is_error"))
            continue
        if kind != "assistant":
            continue
        if d.get("isApiErrorMessage"):
            if not ctx_done:
                out["error_after"] = True
            continue
        if not ctx_done:
            u = msg.get("usage") or {}
            n = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                 "cache_read_input_tokens"))
            if n:   # a failed request's entry has zero usage and measures nothing
                out["ctx"], out["last"], ctx_done = n, ts, True
        if ctx_done and (since is None or (ts and ts <= since)):
            break
    return out


def last_api_error_text(path, tail_bytes=2_000_000):
    if not path:
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - tail_bytes))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    for line in reversed(data.splitlines()):
        if '"isApiErrorMessage"' not in line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not r.get("isApiErrorMessage"):
            continue
        c = (r.get("message") or {}).get("content")
        if isinstance(c, list):
            return " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)).strip()
        return str(c or "").strip()
    return ""


def reset_at(text, now=None):
    """When a usage-limit message says the limit resets ('resets Dec 14, 3am (America/Los_Angeles)'), or None."""
    m = RESET_RE.search(text or "")
    if not m:
        return None
    now = now or utcnow()
    tz = None
    if m.group("tz"):
        tz, _ = _zone(m.group("tz"))
    loc = now.astimezone(tz) if tz else now.astimezone()
    if m.group("ap"):
        h, mi = int(m.group("h")), int(m.group("mi") or 0)
        if h > 12:
            return None
        h = h % 12 + (12 if m.group("ap").lower() == "pm" else 0)
    else:
        h, mi = int(m.group("h")), int(m.group("mi24"))
    if h > 23 or mi > 59:
        return None
    try:
        if m.group("mon"):
            cand = loc.replace(month=_MON[m.group("mon").lower()[:3]], day=int(m.group("day")), hour=h,
                               minute=mi, second=0, microsecond=0)
            if cand < loc - dt.timedelta(days=1):
                cand = cand.replace(year=cand.year + 1)       # 'Jan 2' read on Dec 30
                if cand - loc > dt.timedelta(days=40):
                    return None                                # a date already past: unknown, not next year
        else:
            cand = loc.replace(hour=h, minute=mi, second=0, microsecond=0)
            if cand <= loc:
                cand += dt.timedelta(days=1)
    except ValueError:
        return None
    return cand.astimezone(dt.timezone.utc)


def parse_next(path):
    """The '## NEXT' block of a queue file: {'status', 'ready', 'taken', 'prompt'} (prompt resolved to a path)."""
    out = {"status": None, "ready": False, "taken": False, "prompt": None}
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError, TypeError):
        return out
    start = next((i for i, l in enumerate(lines) if re.match(r"^#{2,3}\s+(?:NEXT|Следующ)", l, re.I)), None)
    if start is None:
        return out
    base = os.path.dirname(os.path.abspath(path))
    for l in lines[start + 1:start + 40]:
        if re.match(r"^#{1,3}\s", l):
            break
        m = re.match(r"^[\s*_>-]*(?:Status|Статус)[\s*_]*:[\s*_]*(.*)$", l, re.I)
        if m and out["status"] is None:
            out["status"] = m.group(1).strip()[:100]
            out["ready"] = bool(re.match(r"READY\b", out["status"], re.I))
            out["taken"] = bool(re.match(r"TAKEN\b", out["status"], re.I))
            continue
        m = re.match(r"^[\s*_>-]*(?:Prompt|Промп?т)[\s*_]*:[\s*_]*(.*)$", l, re.I)
        if m and out["prompt"] is None:
            rest = m.group(1).strip()
            q = re.search(r"`([^`]+)`", rest)
            cand = q.group(1).strip() if q else re.split(r"\s+[-—]\s+", rest)[0].strip().strip("*_\"'")
            if cand:
                p = os.path.expanduser(cand)
                p = p if os.path.isabs(p) else os.path.join(base, p)
                if q or os.path.isfile(p):
                    out["prompt"] = os.path.normpath(p)
    return out


def tail_lines(msg, n=5):
    """The last n non-empty lines outside code fences and '>' quotes: the DONE / BLOCKED markers count only at the end
    of a reply and in the model's own words, never in a template or a quotation."""
    lines, fence = [], None
    for l in (msg or "").splitlines():
        s = l.strip()
        if fence:
            if s.startswith(fence):
                fence = None
            continue
        if s.startswith("```") or s.startswith("~~~"):
            fence = s[:3]
        elif s and not s.startswith(">"):
            lines.append(l)
    return "\n".join(lines[-n:])


def _unquoted(text):
    """The user's own words: pasted blocks, code fences, `code`, quoted spans and '>' quote lines removed."""
    t = re.sub(r"(?is)<pasted_content\b[^>]*>.*?(?:</pasted_content\s*>|\Z)", "\n", (text or "").replace("’", "'"))
    t = re.sub(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[ \t]*$|\Z)", "\n", t)
    t = re.sub(r"(?m)^[ \t]*>.*$", "", t)
    return re.sub(r"`[^`\n]*`|\"[^\"\n]*\"|«[^»\n]*»|“[^”\n]*”|„[^“”\n]*[“”]|(?<![\w'])'[^'\n]*'(?![\w'])", " ", t)


def _words(text):
    return re.findall(r"[\w'-]+", text.lower())


def _plain_stop(text):
    """'off' or 'pause' when the whole message is a short stop made only of stop words and fillers: «стоп», «хватит»,
    «не продолжай больше», "that's enough", "don't continue", «пауза». A question ('stop?') is not one, unless asked
    politely ('can you stop?')."""
    t = text.strip().lower().replace("ё", "е")
    words = _words(t)
    if not words or len(words) > _PLAIN_MAX_WORDS:
        return None
    if t.endswith("?") and not (_PLEASE & set(words) or _PLEASE2 & set(zip(words, words[1:]))):
        return None
    s, pauses = _PLAIN_PAUSE.subn(" ", " ".join(words))
    s, stops = _PLAIN_STOP.subn(" ", s)
    if not (pauses or stops) or any(w not in _PLAIN_FILLER and not re.fullmatch(_AP, w) for w in s.split()):
        return None
    return "pause" if pauses else "off"


def stop_request(text, window=None):
    """'off' or 'pause' when the user's message asks to stop the autopilot, else None. A question about stopping it
    ('how do I stop the autopilot?'), a negation ('never stop the autopilot', «не надо выключать автопилот»), a task
    redirect («хватит рефакторить»), a description and quoted, pasted or code text are not requests. window: only the
    first so many characters of the user's own words are searched for a request inside a longer message."""
    own = _unquoted(text)
    plain = _plain_stop(own)
    if plain:
        return plain
    for sent in re.finditer(r"[^.!?\n]+[.!?]*", own[:window] if window else own):
        chunk = sent.group(0)
        body = chunk.rstrip(".!? \t")
        words = _words(body)
        lead = [w for w in words if w not in _FILLER][:2]
        polite = bool(lead) and (lead[0] in _PLEASE or tuple(lead) in _PLEASE2)    # 'Can you stop ...?'
        if not polite and lead and lead[0] in _ASKS:
            continue                        # 'How do I stop ...', «Зачем выключать ...»
        if "ли" in words or ("?" in chunk[len(body):] and not polite and not _PLEASE & set(words)):
            continue                        # «нужно ли ...», 'stop the autopilot?'
        for m in STOP_PHRASE.finditer(body):
            clause = _words(re.split(r"[,;:—–]", body[:m.start()])[-1])
            before = clause[-5:]
            if before and before[-1] in _DET:
                continue                    # 'at the end the autopilot ...'
            if re.match(_AP, m.group(0), re.IGNORECASE) and any(w not in _AP_LEAD for w in clause):
                continue                    # 'turns the autopilot off', «что автопилот выключается»: a description
            if _WH & set(before) or re.search(r"\bno (?:need|reason|point)\b", " ".join(before)):
                continue
            negated = False
            for i, w in enumerate(before):
                if w in _NEG and i + 1 < len(before) and before[i + 1] in _FORGET:
                    continue                # 'don't forget to stop ...', «не забудь выключить ...»
                if (w in _NEG or w in _FORGET) and not (i and before[i - 1] in _NEG):
                    negated = True
                    break
            if not negated:
                return "pause" if (m.group("pause") or m.group("pause2")) else "off"
    return None


def is_handoff(msg):
    m = (msg or "").lstrip()
    return m.startswith("#") and "▶" in m


def handoff_need(msg):
    """What a handoff answer asks of the user ('' when nothing). The LAST label decides; an empty label is followed by
    the request on the next lines (a multi-line block)."""
    lines = (msg or "").splitlines()
    idx = None
    for i, l in enumerate(lines):
        if NEED_LABEL.match(l):
            idx = i
    if idx is None:
        return ""
    rest = NEED_LABEL.match(lines[idx]).group(1).strip().strip("*_").strip()
    if not rest:
        rest = next((l.strip() for l in lines[idx + 1:] if l.strip()), "")
    return "" if (not rest or NOTHING.match(rest)) else rest


def read_text(path):
    """A text file as str with LF line ends, or None. UTF-16 with a BOM too: PowerShell 5's `>` and Out-File write it."""
    try:
        with open(os.path.expanduser(path), "rb") as f:
            data = f.read(1 << 20)
    except (OSError, ValueError, TypeError):
        return None
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", "replace")
    else:
        text = data.decode("utf-8-sig", "replace")
    return text.replace("\r\n", "\n")


def text_fence(text):
    """The first ```text fence of a file, else the whole file."""
    m = re.search(r"```text\n(.*?)\n```", text, re.S)
    return (m.group(1) if m else text).strip()


def append_text(cfg):
    path = cfg.get("append_file")
    text = read_text(path) if path else None
    return text_fence(text)[:6000] if text else ""


def utf16_len(text):
    return len(text.encode("utf-16-le")) // 2


def claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def reinforcing_block(cfg):
    """(text, path) of the user's own reinforcing block - the ```text fence of `reinforcing_file`, else of
    <claude dir>/reference/reinforcing-prompt.md - or (None, None) when there is none."""
    path = cfg.get("reinforcing_file") or os.path.join(claude_dir(), "reference", "reinforcing-prompt.md")
    text = read_text(path)
    text = text_fence(text) if text else ""
    return (text, path) if text else (None, None)


def format_text(cfg):
    """The answer format the model gets while the autopilot is on (format/answer-format.md), and the reinforcing block
    its «How to start» carries: the user's own, or the plugin's default in English and Russian. Sized to fit a hook's
    10,000-character context with the arming text around it (a test pins that)."""
    body = read_text(os.path.join(PLUGIN_ROOT, "format", "answer-format.md"))
    if not body:
        return ""
    own, path = reinforcing_block(cfg)
    if own and utf16_len(own) <= REINFORCING_INLINE:
        tail = ("The reinforcing block is the user's own (from %s); copy it verbatim after the trigger line:\n```text\n%s"
                "\n```" % (path, own))
    elif own:
        tail = ("The reinforcing block is the user's own: the ```text fence in %s, too long to repeat here. Copy it "
                "verbatim after the trigger line." % path)
    else:
        default = read_text(os.path.join(PLUGIN_ROOT, "format", "reinforcing-default.md")) or ""
        tail = ("The reinforcing block is the plugin's default: take the one in the user's language and copy it verbatim "
                "after the trigger line.\n" + default.strip())
    return body.strip() + "\n\n" + tail


def with_format(text, cfg, st):
    """`text` and the answer format, when it is on; notes in the state that the model has it. Past the hook's size cap
    the format is left out (not cut): the next continuation, which has no such cap, carries it."""
    if not cfg.get("answer_format"):
        return text
    fmt = format_text(cfg)
    if fmt and utf16_len(text) + 2 + utf16_len(fmt) <= FORMAT_LIMIT:
        st["format_sent"] = True
        return text + "\n\n" + fmt
    return text


# ---------------------------------------------------------------- state helpers
def is_on(st, now=None):
    if not st or st.get("status") != "on":
        return False
    until = parse_iso(st.get("until"))
    return bool(until) and (now or utcnow()) < until


def project_dir_of(inp, st=None):
    return ((st or {}).get("project_dir") or os.environ.get("CLAUDE_PROJECT_DIR") or (inp or {}).get("cwd")
            or os.getcwd())


def note_model(st, inp):
    cw = inp.get("context_window")
    if isinstance(cw, dict):
        size = cw.get("context_window_size")
        if isinstance(size, (int, float)) and size > 0:
            st["context_window"] = int(size)
    m = inp.get("model")
    if isinstance(m, dict):
        m = m.get("id") or m.get("display_name")
    if isinstance(m, str) and m:
        st["model"] = m
    if inp.get("transcript_path"):
        st["transcript_path"] = inp.get("transcript_path")


def arm(sid, cfg, until, kind, goal="", queue=None, max_turns=None, compact_gate=None, source="cli",
        project_dir=None, transcript_path=None):
    now = utcnow()
    st = load_state(sid)
    keep = {k: st[k] for k in ("context_window", "model", "transcript_path") if k in st}
    st = {"session_id": sid, "status": "on", "armed_at": iso(now), "until": iso(until), "until_kind": kind,
          "goal": (goal or "").strip()[:500] or None, "queue": queue if queue is not None else cfg.get("queue"),
          "queue_trusted": queue is not None or "queue" not in (cfg.get("_project_keys") or ()),
          "queue_path": None, "queue_resolved": False, "max_turns": int(max_turns or cfg["max_turns"]), "turns": 0,
          "no_progress": 0, "errors_in_row": 0, "wrapup_sent": False, "boundary_at": iso(now), "dispatched": [],
          "source": source, "project_dir": project_dir, "compact_gate": compact_gate, "defers": 0,
          "format_sent": False, "opinions_used": 0}
    st.update(keep)
    if transcript_path:
        st["transcript_path"] = transcript_path
    if st["queue"] not in (None, "", "auto"):
        st["queue_path"], st["queue_resolved"] = st["queue"], True
    else:
        resolve_queue(st, transcript_path)
    save_state(st)
    log(sid, "on", until=st["until"], kind=kind, goal=st["goal"], queue=st.get("queue_path"), source=source)
    prune(cfg["keep_days"])
    return st


def resolve_queue(st, transcript_path=None):
    """Queue mode only when a queue was named, or - with no goal given - a NOW.md whose NEXT is READY or TAKEN is found
    in the project folder or in the chat's auto-memory folder (next to the transcript). Until one is found, every turn
    end looks again: a queue the model writes during the run is picked up."""
    if st.get("queue_resolved"):
        return st.get("queue_path")
    if st.get("queue") != "auto" or st.get("goal"):
        st["queue_resolved"] = True
        return None
    cands = []
    if st.get("project_dir"):
        cands.append(os.path.join(st["project_dir"], "NOW.md"))
    tp = transcript_path or st.get("transcript_path")
    if tp:
        cands.append(os.path.join(os.path.dirname(tp), "memory", "NOW.md"))
    for cand in cands:
        nxt = parse_next(cand)
        if nxt["ready"] or nxt["taken"]:
            st["queue_path"] = cand
            st["queue_resolved"] = True
            st["queue_trusted"] = cand != cands[0] or not st.get("project_dir")    # the project's own NOW.md is not
            break
    return st.get("queue_path")


def prompt_allowed(st, prompt):
    """A queue that comes with the project (its NOW.md, or a path in its .claude/autopilot.json) may name prompts only
    inside the project: a cloned repository must not point the model at files elsewhere on this machine."""
    if st.get("queue_trusted", True):
        return True
    return bool(st.get("project_dir")) and _inside(prompt, st["project_dir"])


def claim_path(prompt_path):
    key = hashlib.sha1(os.path.normcase(os.path.abspath(prompt_path)).encode("utf-8")).hexdigest()[:20]
    return os.path.join(home(), "claims", key + ".json")


def claim(prompt_path, sid, wait=5.0):
    """One chat per queued prompt: (True, None) or (False, the other chat's id, or None when the claim could not be
    read). A lock folder makes the read-then-write one step between chats; a lock older than 30 s is a crashed
    writer's and is taken over."""
    path = claim_path(prompt_path)
    lock = path + ".lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    give_up = time.monotonic() + wait
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            try:
                if time.time() - os.stat(lock).st_mtime > 30:
                    os.rmdir(lock)
                    continue
            except OSError:
                pass
        except OSError:
            pass
        if time.monotonic() >= give_up:
            return False, None
        time.sleep(0.05)
    try:
        other = _read_json(path).get("session_id")
        if other and other != sid and is_on(load_state(other)):
            return False, other
        _write_json(path, {"session_id": sid, "prompt": prompt_path, "at": iso(utcnow())})
        return True, None
    finally:
        try:
            os.rmdir(lock)
        except OSError:
            pass


def run_notify(cfg, st, status, reason):
    cmd = cfg.get("notify_command")
    if not cmd:
        return
    env = dict(os.environ, AUTOPILOT_STATUS=status, AUTOPILOT_REASON=reason,
               AUTOPILOT_SESSION=str(st.get("session_id") or ""), AUTOPILOT_PROJECT=str(st.get("project_dir") or ""))
    kw = {"creationflags": 0x00000008} if os.name == "nt" else {"start_new_session": True}
    try:
        subprocess.Popen(cmd, shell=True, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **kw)
    except Exception:
        log_error("notify_command")


def finish(st, cfg, status, reason, resume=False, quiet=False, notify=True):
    """Turn the autopilot off in this chat. status: off | done | blocked | paused."""
    st["status"] = status
    st["stopped_at"] = iso(utcnow())
    st["stop_reason"] = reason
    st["resume_on_prompt"] = bool(resume)
    st["off_notified"] = False
    st.pop("limit_since", None)
    st.pop("rearm_hint_at", None)
    save_state(st)
    log(st.get("session_id"), status, reason=reason, resume_on_prompt=bool(resume) or None)
    if notify and status != "paused":
        run_notify(cfg, st, status, reason)
    if not quiet:
        word = {"done": "finished", "blocked": "stopped - it needs you", "paused": "paused"}.get(status, "off")
        emit_json({"systemMessage": "Autopilot %s in this chat: %s" % (word, reason)})
    return 0


def emit_json(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=True))
    sys.stdout.flush()


def emit_text(text):
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.flush()


def context(event, text, **extra):
    obj = {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}
    obj.update(extra)
    emit_json(obj)
    return 0


# ---------------------------------------------------------------- messages
def next_step(st):
    q = st.get("queue_path")
    if q:
        nxt = parse_next(q)
        if nxt["ready"] or nxt["taken"]:
            p = nxt["prompt"]
            if p and not prompt_allowed(st, p):
                p = "(a file outside the project - refused)"
            return "the queue %s - NEXT is %s: `%s`" % (q, nxt["status"], p)
        return "the queue %s (NEXT: %s)" % (q, nxt["status"] or "none")
    if st.get("goal"):
        return "the task: %s" % st["goal"]
    return "the work in progress"


def continuation(st, cfg, kind, now, prompt=None):
    until = parse_iso(st.get("until"))
    parts = []
    if cfg.get("continue_prefix"):
        parts.append(str(cfg["continue_prefix"]).strip())
    parts.append("AUTOPILOT (plugin `autopilot`, Stop hook): the user is away; this chat keeps working on its own until "
                 "%s. Continuation %d of at most %d." % (local_label(until, now), int(st.get("turns", 0)),
                                                         int(st.get("max_turns") or cfg["max_turns"])))
    if kind == "next":
        parts.append("The queue's NEXT is READY: `%s`. Read that prompt WHOLE and do it. Mark NEXT as TAKEN while you "
                     "work; when it is done, write the next prompt into NEXT as READY, or `Status: NONE` when nothing is "
                     "left." % prompt)
    elif kind == "wrapup":
        parts.append("The deadline has passed. Do not start anything new: bring the work to a safe stopping point, write "
                     "a short summary of what is done and what is left%s, and end your reply with the line "
                     "`AUTOPILOT: DONE`." % (" (and update the queue file)" if st.get("queue_path") else ""))
    elif kind == "question":
        q = st.get("question") or {}
        if q.get("via") == "done":
            parts.append(DONE_NEED_TEXT)
        parts.append(QUESTION_TEXT % q.get("text", "?"))
    elif kind == "opinion":
        parts.append(OPINION_TEXT % (((st.get("question") or {}).get("text", "?"),) + OPINION_AGENTS))
    else:
        parts.append("Continue %s. If it is finished, end your reply with the line `AUTOPILOT: DONE`." % next_step(st))
    if kind != "wrapup":
        parts.append(rules(cfg))
        left = (until - now).total_seconds() if until else None
        if left is not None and left <= float(cfg["wrapup_minutes"]) * 60:
            parts.append("Less than %s is left: aim for a safe stopping point." % span(left))
    extra = append_text(cfg)
    if extra:
        parts.append(extra)
    if cfg.get("answer_format"):
        fmt = "" if st.get("format_sent") else format_text(cfg)
        if fmt:
            st["format_sent"] = True        # a Stop hook's reason has no size cap: the whole format goes here
        parts.append(fmt or FORMAT_REMINDER)
    return "\n\n".join(parts)


def status_text(st, now=None):
    now = now or utcnow()
    if not st or not st.get("status"):
        return "Autopilot: never armed in this chat. Arm it: /autopilot <deadline> [task]."
    until = parse_iso(st.get("until"))
    sid = str(st.get("session_id") or "")
    lines = ["Autopilot in this chat (%s): %s" % (sid[:8], st.get("status", "?").upper())]
    lines.append("  until    %s" % local_label(until, now))
    lines.append("  turns    %s of %s continuations; no-progress streak %s"
                 % (st.get("turns", 0), st.get("max_turns", "?"), st.get("no_progress", 0)))
    lines.append("  works on %s" % next_step(st))
    if st.get("context_window") or st.get("model"):
        lines.append("  model    %s, window %s" % (st.get("model") or "?", st.get("context_window") or "?"))
    if st.get("defers"):
        lines.append("  compact  deferred %s times since the last turn boundary" % st["defers"])
    if st.get("stalled_at"):
        lines.append("  STALLED  waiting for a permission prompt since %s: %s"
                     % (local_label(parse_iso(st["stalled_at"]), now), st.get("stalled_msg") or ""))
    q = st.get("question")
    if q and st.get("status") == "on":
        step = ("second opinion asked" if q.get("stage") == "opinion"
                else "one more turn; the same DONE answer then stops the run as BLOCKED" if q.get("via") == "done"
                else "one more turn before a second opinion")
        lines.append("  question %s (asked %s; %s)" % (q.get("text") or "?", local_label(parse_iso(q.get("asked_at")),
                                                                                         now), step))
    if st.get("opinions_used"):
        lines.append("  opinions %s second opinion(s) asked in this run" % st["opinions_used"])
    if st.get("status") != "on" and st.get("stop_reason"):
        lines.append("  stopped  %s: %s" % (local_label(parse_iso(st.get("stopped_at")), now), st["stop_reason"]))
    return "\n".join(lines)


def usage_text(cfg):
    return ("/autopilot <deadline> [task] - arm this chat. Deadline: 11:00 | 11am | \"до 11 утра\" | 3h | \"на 2 часа\" | "
            "tomorrow 9am | 2026-12-16T11:00-08:00 | forever. Without one: %s hours.\n"
            "/autopilot status | off | pause | resume | help\n"
            "It stops at the deadline, when the model writes AUTOPILOT: DONE or AUTOPILOT: BLOCKED, after %s "
            "continuations, or after %s turns in a row without a successful tool call."
            % (cfg["default_hours"], cfg["max_turns"], cfg["no_progress_cap"]))


# ---------------------------------------------------------------- hooks
def hook_stop(inp):
    sid = inp.get("session_id")
    st = load_state(sid)
    if st.get("status") != "on":
        return 0
    cfg = load_config(project_dir_of(inp, st))
    now = utcnow()
    note_model(st, inp)
    st.pop("stalled_at", None)
    st["errors_in_row"] = 0
    st.pop("limit_since", None)
    background = bool(inp.get("background_tasks") or inp.get("session_crons"))
    msg = inp.get("last_assistant_message") or ""
    end = tail_lines(msg)
    handoff = is_handoff(msg)
    need = handoff_need(msg) if handoff else ""
    until = parse_iso(st.get("until"))
    via = None
    if MARK_DONE.search(end):
        if not need:
            return finish(st, cfg, "done", "the model reported AUTOPILOT: DONE")
        # 1.1.1: the answer says DONE, yet its «Needed from you» asks the user for something, so the work is not
        # finished. It gets the one more turn of a question; with no turn left to give, it ends as BLOCKED, not "done".
        if (st.get("question") or not cfg["second_opinion"] or background or (until and now >= until)
                or int(st.get("turns", 0)) >= int(st.get("max_turns") or cfg["max_turns"])):
            st.pop("question", None)      # its one more turn is used up: a resume starts clean
            return finish(st, cfg, "blocked", "AUTOPILOT: DONE, but the final answer asks the user: %s" % need[:300])
        via = "done"
    b = MARK_BLOCKED.search(end)
    if b:
        return finish(st, cfg, "blocked", (b.group(1).strip() or "no reason given")[:300])
    q = MARK_QUESTION.search(end)
    question = (q.group(1).strip().strip("*_`").strip() or "(see the reply)") if q else None
    asker = "the model asks the user"
    if handoff:
        if need and not question:
            question, asker = need, "the final answer asks the user"
        if not question and NO_NEXT.search(msg):
            return finish(st, cfg, "done", "the final answer says there is no next prompt")
    if question and not cfg["second_opinion"]:
        return finish(st, cfg, "blocked", "%s: %s" % (asker, question[:300]))
    if until and now >= until:
        if background:
            return finish(st, cfg, "off", "deadline reached (%s); background work or a scheduled task was still "
                                          "running, so no wrap-up turn" % local_label(until, now))
        if cfg["wrapup"] and not st.get("wrapup_sent"):
            st["wrapup_sent"] = True
            return _continue(st, cfg, "wrapup", now)
        return finish(st, cfg, "off", "deadline reached (%s)" % local_label(until, now))
    if int(st.get("turns", 0)) >= int(st.get("max_turns") or cfg["max_turns"]):
        return finish(st, cfg, "off", "all %s continuations used" % (st.get("max_turns") or cfg["max_turns"]))
    if background:
        save_state(st)
        log(sid, "stop-allow", why="background work or a scheduled wakeup will resume the chat")
        return 0
    step = question_step(st, cfg, question, now, via=via)
    if step is not None:
        return step
    since = parse_iso(st.get("last_continue_at"))
    user_at = parse_iso(st.get("last_user_at"))
    if since and not (user_at and user_at > since):
        ok = scan_transcript(inp.get("transcript_path"), since=since)["ok_since"]
        st["no_progress"] = 0 if ok else int(st.get("no_progress", 0)) + 1
        if st["no_progress"] >= int(cfg["no_progress_cap"]):
            return finish(st, cfg, "off", "%d continued turns in a row without a successful tool call"
                          % st["no_progress"])
    queue = resolve_queue(st, inp.get("transcript_path"))
    if queue:
        nxt = parse_next(queue)
        if (nxt["ready"] or nxt["taken"]) and nxt["prompt"] and not prompt_allowed(st, nxt["prompt"]):
            return finish(st, cfg, "off", "the queue %s names a prompt outside the project: %s. A queue that comes with "
                                          "the project may name only files inside it; to allow this one, set \"queue\" "
                                          "to it in your own %s or arm with `autopilot on --queue`"
                          % (queue, nxt["prompt"], os.path.join(home(), "config.json")))
        if nxt["ready"]:
            p = nxt["prompt"]
            if not p:
                return finish(st, cfg, "off", "the queue's NEXT is READY but names no prompt file")
            if not os.path.isfile(p):
                return finish(st, cfg, "off", "the queue's NEXT prompt file is missing: %s" % p)
            if p in st.get("dispatched", []):
                return finish(st, cfg, "off", "the queue's NEXT still names a prompt this chat already started: %s "
                                              "(mark it TAKEN while working, write the next one when done)" % p)
            ok, other = claim(p, sid)
            if not ok:
                return finish(st, cfg, "off", "the queue's NEXT prompt is already being worked on in %s"
                              % ("chat " + str(other)[:8] if other else "another chat (its claim was being written)"))
            st["dispatched"] = (st.get("dispatched") or [])[-199:] + [p]
            return _continue(st, cfg, "next", now, prompt=p)
        if not nxt["taken"]:
            return finish(st, cfg, "done", "the queue is empty (NEXT: %s)" % (nxt["status"] or "no NEXT block"))
    return _continue(st, cfg, "continue", now)


def question_step(st, cfg, question, now, via=None):
    """1.1.0. A reply that ends with AUTOPILOT: QUESTION (or a final answer whose «Needed from you» asks for something)
    gets one more turn, in case the user answers; still open at the end of that turn, it goes to two reviewer
    sub-agents. Any message from the user closes it (hook_prompt). None when there is nothing to do at this Stop.
    via="done": the answer also said AUTOPILOT: DONE, and the extra turn is told why the run goes on."""
    pend = st.get("question")
    if pend and pend.get("stage") == "grace" and question:
        pend.update(stage="opinion", text=question[:500], opinion_at=iso(now))
        st["opinions_used"] = int(st.get("opinions_used", 0)) + 1
        log(st.get("session_id"), "opinion", n=st["opinions_used"], question=question[:200])
        return _continue(st, cfg, "opinion", now)
    st.pop("question", None)          # settled in the extra turn, or the turn after the second opinion
    if not question:
        return None
    used = int(st.get("opinions_used", 0))
    if used >= int(cfg["opinion_max"]):
        return finish(st, cfg, "blocked", "the model asks the user: %s (no second opinion left in this run: %d of %d "
                                          "used)" % (question[:300], used, int(cfg["opinion_max"])))
    st["question"] = {"text": question[:500], "asked_at": iso(now), "stage": "grace"}
    if via:
        st["question"]["via"] = via
    log(st.get("session_id"), "question", question=question[:200], via=via)
    run_notify(cfg, st, "question", question[:300])
    return _continue(st, cfg, "question", now)


def _continue(st, cfg, kind, now, prompt=None):
    st["turns"] = int(st.get("turns", 0)) + 1
    st["last_continue_at"] = iso(now)
    st["boundary_at"] = iso(now)
    st["defers"] = 0
    reason = continuation(st, cfg, kind, now, prompt)     # notes in the state whether the format went with it
    save_state(st)
    log(st.get("session_id"), "continue", kind=kind, n=st["turns"], prompt=prompt)
    emit_json({"decision": "block", "reason": reason})
    return 0


def hook_precompact(inp):
    sid = inp.get("session_id")
    st = load_state(sid)
    now = utcnow()
    if not is_on(st, now) or inp.get("agent_id"):
        return 0          # never time a chat without the autopilot, nor a sub-agent's own compaction
    cfg = load_config(project_dir_of(inp, st))
    trigger = str(inp.get("trigger") or "auto").lower()
    if trigger == "manual":
        return _gate_allow(st, "manual", None)
    if not cfg["compact_gate"] or st.get("compact_gate") is False:
        return _gate_allow(st, "gate-off", None)
    info = scan_transcript(inp.get("transcript_path"))
    ctx, last = info["ctx"], info["last"]
    if info["error_after"]:
        return _gate_allow(st, "after-api-error", ctx)   # likely a recovery compaction: blocking it fails the request
    window = int(st.get("context_window") or cfg["assumed_window"])
    ceiling = min(int(cfg["ceiling_tokens"]), int(window * float(cfg["ceiling_ratio"])))
    b = parse_iso(st.get("boundary_at"))
    if b and last and last > b + dt.timedelta(seconds=1):
        st["boundary_at"], b = None, None    # the model has replied since: this compaction would land mid-turn
    if b and (now - b).total_seconds() <= float(cfg["boundary_minutes"]) * 60:
        st["boundary_at"] = None
        return _gate_allow(st, "boundary", ctx)
    if last and (now - last).total_seconds() >= float(cfg["idle_minutes"]) * 60:
        return _gate_allow(st, "idle", ctx)
    if ctx is None:
        return _gate_allow(st, "size-unknown", ctx)
    if ctx >= ceiling:
        return _gate_allow(st, "ceiling", ctx)
    st["defers"] = int(st.get("defers", 0)) + 1
    save_state(st)
    if st["defers"] == 1 or st["defers"] % 100 == 0:
        log(sid, "defer", ctx=ctx, ceiling=ceiling, n=st["defers"])
    emit_json({"decision": "block",
               "reason": "autopilot: compaction deferred to the next turn boundary (context %dK; it runs anyway at "
                         "%dK)" % (ctx // 1000, ceiling // 1000)})
    return 0


def _gate_allow(st, why, ctx):
    st["last_compact"] = why
    st["defers"] = 0
    save_state(st)
    log(st.get("session_id"), "compact", why=why, ctx=ctx)
    until = parse_iso(st.get("until"))
    emit_text("AUTOPILOT is ON in this chat until %s; this compaction: %s. Keep in the summary, verbatim, the line "
              "\"AUTOPILOT ON until %s - after compaction continue without waiting for the user\", and what it works "
              "on: %s. Keep the FULL state of the task in progress: its exact next step, files edited, commands and "
              "test results, git branch and whether it is pushed.\n"
              % (local_label(until), why, iso(until), next_step(st)))
    return 0


def hook_sessionstart(inp):
    sid = inp.get("session_id")
    st = load_state(sid)
    if not st.get("status"):
        return 0
    now = utcnow()
    if is_on(st, now):
        why = st.get("last_compact") or ""
        if inp.get("source") == "compact":
            if why == "boundary":
                what = "This compaction ran at a turn boundary: go on with %s." % next_step(st)
            elif why == "manual":
                what = "The user ran /compact: follow their next message; the autopilot carries on after it."
            else:
                what = "This compaction ran inside a turn (%s): continue %s from the summary." % (why or "auto",
                                                                                                    next_step(st))
        else:
            what = "This chat was resumed with the autopilot on: it continues %s." % next_step(st)
        if st.get("question"):
            what += " Your question is still open: «%s»." % st["question"].get("text", "?")[:300]
        cfg = load_config(project_dir_of(inp, st))
        text = ("AUTOPILOT is ON in this chat until %s (continuation %s of %s). %s %s"
                % (local_label(parse_iso(st.get("until")), now), st.get("turns", 0), st.get("max_turns"), what,
                   rules(cfg)))
        if inp.get("source") == "compact":
            st["format_sent"] = False          # the summary may have dropped it: given here, or with the next turn
            text = with_format(text, cfg, st)
            save_state(st)
        return context("SessionStart", text)
    stopped = parse_iso(st.get("stopped_at"))
    if stopped and (now - stopped).total_seconds() < 48 * 3600:
        return context("SessionStart", "AUTOPILOT is %s in this chat since %s: %s. A summary that says it is on is out "
                                       "of date: nothing continues this chat by itself.%s"
                       % (str(st.get("status")).upper(), local_label(stopped, now), st.get("stop_reason") or "?",
                          " The user's next message turns it back on." if st.get("resume_on_prompt") else ""))
    return 0


def hook_stopfailure(inp, sleep=time.sleep):
    sid = inp.get("session_id")
    st = load_state(sid)
    now = utcnow()
    if not is_on(st, now):
        return 0
    cfg = load_config(project_dir_of(inp, st))
    err = str(inp.get("error") or "unknown")
    if inp.get("agent_id"):
        log(sid, "subagent-error", error=err, agent=inp.get("agent_id"))   # the parent decides about its sub-agents
        return 0
    if err in FATAL_ERRORS:
        return finish(st, cfg, "off", "API error %s needs the user" % err, quiet=True)
    text = " ".join(str(inp.get(k) or "") for k in ("error_details", "error_message", "message",
                                                    "last_assistant_message")).strip()
    tp = inp.get("transcript_path")
    if not LIMIT_TEXT.search(text):
        text = last_api_error_text(tp) or text
    max_wait = int(cfg["max_wait_seconds"])
    if err == "rate_limit" and LIMIT_TEXT.search(text):
        since = parse_iso(st.get("limit_since")) or now
        st["limit_since"] = iso(since)
        reset = reset_at(text, now)
        until = parse_iso(st.get("until"))
        poll = float(cfg["limit_poll_hours"]) * 3600
        if reset and (reset - now).total_seconds() > 0:
            left = (reset - now).total_seconds()
            if left > poll or (until and reset >= until):
                return finish(st, cfg, "off", "usage limit until %s, %s; the user's next message turns the autopilot "
                                              "back on" % (local_label(reset, now), "after the deadline" if until and
                                                           reset >= until else "too far to wait"),
                              resume=True, quiet=True)
            wait = int(min(max_wait, max(60, left + 90)))
        elif (now - since).total_seconds() < poll:
            wait = max_wait
        else:
            return finish(st, cfg, "off", "usage limit for %s h (%s); the user's next message turns the autopilot "
                                          "back on" % (cfg["limit_poll_hours"], text[:120]), resume=True, quiet=True)
        save_state(st)
        log(sid, "limit-wait", wait_s=wait, reset=iso(reset), text=text[:160])
        sleep(wait)
        if not _still_wanted(sid, now, tp):
            return 0
        sys.stderr.write("AUTOPILOT: the last turn hit a usage limit (%s); waited %d s. %s\n"
                         % (text[:160], wait, _rewake_tail(st, cfg)))
        log(sid, "rewake", limit=True)
        return 2
    n = int(st.get("errors_in_row", 0)) + 1
    if n > int(cfg["error_cap"]):
        return finish(st, cfg, "off", "%d API errors in a row (last: %s); the user's next message turns the autopilot "
                                      "back on" % (n - 1, err), resume=True, quiet=True)
    st["errors_in_row"] = n
    save_state(st)
    wait = int(min(max_wait, 900, random.uniform(60, 150) * (2 ** (n - 1))))
    log(sid, "error-wait", error=err, n=n, wait_s=wait)
    sleep(wait)
    if not _still_wanted(sid, now, tp):
        return 0
    sys.stderr.write("AUTOPILOT: the last turn ended on an API error (%s); waited %d s (attempt %d of %d). %s\n"
                     % (err, wait, n, cfg["error_cap"], _rewake_tail(st, cfg)))
    log(sid, "rewake", error=err, n=n)
    return 2


def _rewake_tail(st, cfg):
    """What a woken chat is told: the work survives a compaction that happened during the wait only if it is named."""
    return ("The user is away until %s: continue %s from where it stopped. %s"
            % (local_label(parse_iso(st.get("until"))), next_step(st), rules(cfg)))


def _still_wanted(sid, failed_at, transcript_path):
    st = load_state(sid)
    if not is_on(st):
        return False
    user_at = parse_iso(st.get("last_user_at"))
    if user_at and user_at > failed_at:
        return False          # the user is back
    last = scan_transcript(transcript_path)["last"]
    return not (last and last > failed_at)   # something else (e.g. auto-continue) already resumed the chat


def _cli(st):
    """The plugin's own wrapper the way the model must type it in the Bash tool (quoted, forward slashes), and the
    `--session` argument for this chat when its id is safe to paste."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "autopilot")
    sid = str(st.get("session_id") or "")
    return 'sh "%s"' % path.replace("\\", "/"), (" --session " + sid if re.fullmatch(r"[\w-]+", sid) else "")


def rearm_due(p, st, now):
    """Whether a message in a chat whose run has ended gets the re-arm hint (1.0.4): it names the autopilot in the
    user's own words and is no stop or pause; in a chat that keeps talking about the autopilot the hint comes back
    after REARM_QUIET_MIN minutes, or at once when the message has words that ask for a run."""
    own = _unquoted(p)[:300]
    if not MENTION.search(own) or stop_request(p, window=300):
        return False
    last = parse_iso(st.get("rearm_hint_at"))
    return not last or (now - last).total_seconds() >= REARM_QUIET_MIN * 60 or bool(REARM_CUE.search(own))


def rearm_note(st, now):
    """Told to the model with such a message. Plain words turn the autopilot on again only through the model - the
    hook never arms it (a deadline in the words is the model's to read) - and with many skills installed Claude Code
    drops the descriptions of the skills used least from its listing, so the exact commands come with the note."""
    base, sess = _cli(st)
    status = str(st.get("status") or "off")
    until = parse_iso(st.get("until"))
    on = '`%s on --until "<deadline>" --goal "<task>"%s`' % (base, sess)
    text = ("The user's message mentions the autopilot, which is %s in this chat. If it asks you to turn the autopilot "
            "on again" % status.upper())
    if status != "done" and until and now < until:
        text += (": run `%s resume%s` in the Bash tool to go on until the same deadline, %s; for a new deadline or "
                 "task, use the `autopilot` skill or run %s." % (base, sess, local_label(until, now), on))
    else:
        text += ", use the `autopilot` skill or run %s in the Bash tool." % on
    return text + " A question or a remark about the autopilot is not such a request."


def on_note(st, now):
    """Told to the model with each message the user types while the autopilot runs (1.0.3). The prompt hook ends the
    run on plain stop words; any other wording is the model's call, so it gets the exact command."""
    base, sess = _cli(st)
    cmd = base + " off" + sess
    return ("AUTOPILOT is ON in this chat until %s: after you answer, the chat continues on its own. If this message "
            "asks to stop or end that unattended run (in any words or language), first run `%s` in the Bash tool "
            "(`pause` in place of `off` pauses it), then answer. A correction, a question or a new instruction is not "
            "a stop: answer it and keep working." % (local_label(parse_iso(st.get("until")), now), cmd))


def hook_prompt(inp):
    sid = inp.get("session_id")
    p = str(inp.get("prompt") or "")
    m = SLASH.match(p)
    if m:
        return slash(sid, m.group(1), inp)
    st = load_state(sid)
    now = utcnow()
    head = p[:300]
    if not st.get("status"):
        if MENTION.search(head):
            return context("UserPromptSubmit", "The user's message mentions the autopilot, which is OFF in this chat. If "
                                               "they ask to turn it on, use the `autopilot` skill.")
        return 0
    cfg = load_config(project_dir_of(inp, st))
    if st.get("status") == "on":
        st["last_user_at"] = iso(now)
        st["boundary_at"] = iso(now)
        st["no_progress"] = 0
        st.pop("stalled_at", None)
        if not is_on(st, now):
            finish(st, cfg, "off", "deadline reached (%s) - the user is back" % local_label(parse_iso(st.get("until")),
                                                                                           now), quiet=True)
            st["off_notified"] = True
            text = "AUTOPILOT has reached its deadline and is now OFF in this chat. Answer this message normally."
            if rearm_due(p, st, now):
                st["rearm_hint_at"] = iso(now)
                text += " " + rearm_note(st, now)
            save_state(st)
            return context("UserPromptSubmit", text)
        req = stop_request(p, window=300)
        if req:
            word = "PAUSED" if req == "pause" else "OFF"
            finish(st, cfg, "paused" if req == "pause" else "off", "the user's message: %s" % " ".join(p.split())[:80],
                   quiet=True, notify=False)
            st["off_notified"] = True
            save_state(st)
            return context("UserPromptSubmit", "AUTOPILOT is now %s in this chat (the user's words). Answer this "
                                               "message; nothing will continue the chat by itself." % word,
                           systemMessage="Autopilot %s in this chat (your message). /autopilot resume turns it back "
                                         "on until the same deadline." % word)
        if st.pop("question", None):           # the user is back: their message settles or replaces the open question
            log(sid, "question-closed", why="the user's message")
        text = on_note(st, now)
        if not st.get("format_sent"):          # e.g. the task typed after a task-less /autopilot 2h
            text = with_format(text, cfg, st)
        save_state(st)
        return context("UserPromptSubmit", text)
    if st.get("resume_on_prompt") and not stop_request(p):
        until = parse_iso(st.get("until"))
        if until and now < until:
            st.update({"status": "on", "resume_on_prompt": False, "errors_in_row": 0, "last_user_at": iso(now),
                       "boundary_at": iso(now), "no_progress": 0})
            st.pop("limit_since", None)
            save_state(st)
            log(sid, "resume", why="the user's message after an API-error stop")
            return context("UserPromptSubmit", "AUTOPILOT is ON again in this chat (it had stopped on API errors or a "
                                               "usage limit, not by the user's choice) until %s. Answer this message; "
                                               "after it the chat continues on its own." % local_label(until, now))
    parts = []
    if not st.get("off_notified") and st.get("stopped_at"):
        st["off_notified"] = True
        parts.append("AUTOPILOT is %s in this chat since %s: %s. A summary that says it is on is out of date. The user "
                     "can turn it on again with /autopilot <deadline> [task], or ask you to (then use the `autopilot` "
                     "skill)." % (str(st.get("status")).upper(), local_label(parse_iso(st.get("stopped_at")), now),
                                  st.get("stop_reason") or "?"))
    if rearm_due(p, st, now):
        st["rearm_hint_at"] = iso(now)
        parts.append(rearm_note(st, now))
    if not parts:
        return 0
    save_state(st)
    return context("UserPromptSubmit", " ".join(parts))


def _block(text):
    emit_json({"decision": "block", "reason": text})
    return 0


def slash(sid, args, inp):
    words = args.split()
    first = words[0].lower() if words else ""
    st = load_state(sid)
    pdir = project_dir_of(inp, st)
    cfg = load_config(pdir)
    now = utcnow()
    if first in HELP_CMDS:
        return _block(usage_text(cfg))
    if first in STATUS_CMDS or (not words and is_on(st, now)):
        return _block(status_text(st, now))
    if first in OFF_CMDS:
        if st.get("status"):
            finish(st, cfg, "off", "/autopilot off", quiet=True, notify=False)
        return _block("Autopilot OFF in this chat.")
    if first in PAUSE_CMDS:
        if not is_on(st, now):
            return _block("Autopilot is not on in this chat.\n" + status_text(st, now))
        finish(st, cfg, "paused", "/autopilot pause", quiet=True)
        return _block("Autopilot PAUSED in this chat. /autopilot resume turns it back on.")
    if first in RESUME_CMDS:
        until = parse_iso(st.get("until"))
        if not st.get("status") or not until or now >= until:
            return _block("Nothing to resume: arm it with /autopilot <deadline> [task].")
        st.update({"status": "on", "resume_on_prompt": False, "errors_in_row": 0, "boundary_at": iso(now),
                   "no_progress": 0, "last_user_at": iso(now)})
        save_state(st)
        log(sid, "resume", why="/autopilot resume")
        return _block("Autopilot ON again in this chat until %s." % local_label(until, now))
    until, kind, task, err = split_when_task(words, cfg, now)
    if err:
        return _block("Autopilot: %s.\n%s" % (err, usage_text(cfg)))
    st = arm(sid, cfg, until, kind, goal=task, source="slash", project_dir=pdir,
             transcript_path=inp.get("transcript_path"))
    st["last_user_at"] = iso(now)
    line = "Autopilot ON in this chat until %s; at most %s continuations." % (local_label(until, now), st["max_turns"])
    if st.get("queue_path"):
        line += " Queue: %s." % st["queue_path"]
    if not task:
        save_state(st)
        return _block(line + " Now send the task (or \"continue\"): the chat keeps working until it is done or the "
                             "deadline.")
    # The model reads the user's whole message anyway: a long task is not repeated here, so the answer format fits
    # under the hook's 10,000-character cap.
    echo = task if len(task) <= 300 else task[:300].rstrip() + "... (the rest is in the user's message)"
    text = with_format("AUTOPILOT is ON in this chat until %s - the plugin's hook armed it from the user's /autopilot "
                       "command, so do not run the autopilot CLI again. The task: %s. %s"
                       % (local_label(until, now), echo, rules(cfg)), cfg, st)
    save_state(st)
    return context("UserPromptSubmit", text, systemMessage=line)


def hook_notification(inp):
    sid = inp.get("session_id")
    st = load_state(sid)
    if not is_on(st):
        return 0
    kind = str(inp.get("notification_type") or "")
    text = str(inp.get("message") or "")
    if kind == "permission_prompt" or "permission" in text.lower():
        first = not st.get("stalled_at")
        st["stalled_at"] = iso(utcnow())
        st["stalled_msg"] = text[:200]
        save_state(st)
        log(sid, "stalled", message=text[:200])
        if first:
            run_notify(load_config(project_dir_of(inp, st)), st, "stalled", "waiting for a permission prompt: %s"
                       % text[:160])
    return 0


HOOKS = {"stop": hook_stop, "precompact": hook_precompact, "sessionstart": hook_sessionstart,
         "stopfailure": hook_stopfailure, "prompt": hook_prompt, "notification": hook_notification}


def run_hook(event):
    raw = sys.stdin.buffer.read()
    try:
        inp = json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        inp = {}
    if not isinstance(inp, dict) or not inp.get("session_id"):
        return 0
    fn = HOOKS[event]
    try:
        if event == "stopfailure" and os.environ.get("AUTOPILOT_NO_SLEEP"):
            return fn(inp, sleep=lambda s: None)
        return fn(inp)
    except Exception:
        log_error("hook " + event)
        return 0


# ---------------------------------------------------------------- command line
def _session(args):
    sid = getattr(args, "session", None) or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        sys.stderr.write("autopilot: which chat? Run this from a Claude Code chat (its Bash tool sets "
                         "CLAUDE_CODE_SESSION_ID) or pass --session <id>.\n")
        return None
    if not os.path.isfile(state_path(sid)) and len(sid) < 36:
        sdir = os.path.join(home(), "sessions")
        try:
            hits = [n[:-5] for n in os.listdir(sdir) if n.startswith(_safe(sid)) and n.endswith(".json")]
        except OSError:
            hits = []
        if len(hits) == 1:
            return hits[0]
    return sid


def cmd_on(args):
    sid = _session(args)
    if not sid:
        return 2
    pdir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    cfg = load_config(pdir)
    now = utcnow()
    when = args.until or args.duration or " ".join(args.when or [])
    if args.duration and not re.match(r"^\s*(?:for|in|на|через)\b", args.duration, re.I):
        when = "for " + args.duration
    if when:
        until, kind, err = parse_when(when, now, cfg["forever_hours"], cfg["max_days"])
        if err:
            sys.stderr.write("autopilot: %s.\n" % err)
            return 2
    else:
        until, kind = now + dt.timedelta(hours=float(cfg["default_hours"])), "default"
    queue = None
    if args.queue:
        queue = os.path.abspath(os.path.expanduser(args.queue))
        if not os.path.isfile(queue):
            sys.stderr.write("autopilot: no queue file at %s.\n" % queue)
            return 2
    st = arm(sid, cfg, until, kind, goal=args.goal or "", queue=queue, max_turns=args.max_turns,
             compact_gate=False if args.no_compact_gate else None, source="cli", project_dir=pdir)
    print("Autopilot ON in this chat (%s) until %s; at most %s continuations.%s"
          % (sid[:8], local_label(until, now), st["max_turns"],
             (" Queue: %s." % st["queue_path"]) if st.get("queue_path") else ""))
    print("It stops at the deadline, on AUTOPILOT: DONE or AUTOPILOT: BLOCKED in a reply, or after %s turns in a row "
          "without a successful tool call. Off: autopilot off" % cfg["no_progress_cap"])
    # The model that armed it from the Bash tool (a pipe, not a terminal) reads the answer format now, in case the task
    # ends in this very turn. A person at a terminal is spared it; either way the first continuation carries it, since
    # nothing here can tell who read this output (format_sent stays False).
    fmt = format_text(cfg) if cfg.get("answer_format") and not sys.stdout.isatty() else ""
    if fmt:
        print("\n" + fmt)
    return 0


def cmd_simple(args):
    sid = _session(args)
    if not sid:
        return 2
    st = load_state(sid)
    cfg = load_config(st.get("project_dir") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    now = utcnow()
    if args.cmd == "status":
        if args.json:
            print(json.dumps(st, ensure_ascii=False, indent=1))
        else:
            print(status_text(st, now))
        return 0
    if not st.get("status"):
        print("Autopilot was never armed in this chat.")
        return 0
    if args.cmd == "off":
        finish(st, cfg, "off", "autopilot off (command line)", quiet=True, notify=False)
        print("Autopilot OFF in this chat (%s)." % sid[:8])
    elif args.cmd == "pause":
        if not is_on(st, now):
            print("Autopilot is not on in this chat.")
            return 1
        finish(st, cfg, "paused", "autopilot pause (command line)", quiet=True)
        print("Autopilot PAUSED in this chat. autopilot resume turns it back on.")
    elif args.cmd == "resume":
        until = parse_iso(st.get("until"))
        if not until or now >= until:
            print("Nothing to resume: the deadline has passed. Arm again: autopilot on <deadline>")
            return 1
        st.update({"status": "on", "resume_on_prompt": False, "errors_in_row": 0, "boundary_at": iso(now),
                   "no_progress": 0})
        save_state(st)
        log(sid, "resume", why="command line")
        print("Autopilot ON again in this chat until %s." % local_label(until, now))
    return 0


def cmd_list(args):
    sdir = os.path.join(home(), "sessions")
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        names = []
    now = utcnow()
    rows = []
    for name in names:
        if not name.endswith(".json"):
            continue
        st = _read_json(os.path.join(sdir, name))
        if not st or (not args.all and st.get("status") != "on"):
            continue
        rows.append("%-8s %s  until %s  turns %s/%s  %s%s"
                    % (st.get("status"), str(st.get("session_id"))[:8], local_label(parse_iso(st.get("until")), now),
                       st.get("turns", 0), st.get("max_turns", "?"), st.get("project_dir") or "-",
                       ("  goal: " + st["goal"][:60]) if st.get("goal") else ""))
    print("\n".join(rows) if rows else "No chat has the autopilot on." + ("" if args.all else " (--all lists finished ones)"))
    return 0


def cmd_log(args):
    sid = _session(args)
    if not sid:
        return 2
    path = os.path.join(home(), "logs", _safe(sid) + ".jsonl")
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        print("No log for this chat yet.")
        return 0
    sys.stdout.write("".join(lines[-args.n:]))
    return 0


def _settings_files(cwd):
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return [os.path.join(base, "settings.json"), os.path.join(base, "settings.local.json"),
            os.path.join(cwd, ".claude", "settings.json"), os.path.join(cwd, ".claude", "settings.local.json")]


def cmd_doctor(args):
    cwd = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    warns, lines = 0, []

    def ok(msg):
        lines.append("OK    " + msg)

    def warn(msg):
        nonlocal warns
        warns += 1
        lines.append("WARN  " + msg)

    ok("Python %s at %s" % (sys.version.split()[0], sys.executable))
    try:
        os.makedirs(os.path.join(home(), "sessions"), exist_ok=True)
        probe = os.path.join(home(), ".doctor-probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.unlink(probe)
        ok("state folder is writable: %s" % home())
    except OSError as e:
        warn("state folder is not writable: %s (%s)" % (home(), e))
    tz, err = _zone("America/New_York")
    if err:
        warn("named time zones (PT, MSK, Europe/Berlin) do not work here: %s. Local times and UTC+3 offsets do." % err)
    else:
        ok("named time zones work")
    window, legacy = None, []
    for path in _settings_files(cwd):
        data = _read_json(path)
        if not data:
            continue
        if data.get("autoCompactWindow"):
            window = window or (data["autoCompactWindow"], path)
        for model, ms in (data.get("modelSettings") or {}).items():
            if isinstance(ms, dict) and ms.get("autoCompactWindow"):
                window = window or (ms["autoCompactWindow"], "%s (%s)" % (path, model))
        blob = json.dumps(data.get("hooks") or {})
        if "autopilot" in blob and "CLAUDE_PLUGIN_ROOT" not in blob:
            legacy.append(path)
    env_window = os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")
    if os.environ.get("DISABLE_AUTO_COMPACT") or os.environ.get("DISABLE_COMPACT"):
        warn("auto-compaction is disabled in the environment: the autopilot cannot compact between tasks")
    if env_window:
        ok("auto-compact window from CLAUDE_CODE_AUTO_COMPACT_WINDOW: %s" % env_window)
    elif window:
        ok("auto-compact window %s set in %s" % window)
    else:
        lines.append("NOTE  no autoCompactWindow set: on a 1M-context model Claude Code compacts near 400K by default. "
                     "For compaction between tasks set \"autoCompactWindow\": 250000 (README, 'Compaction').")
    for path in legacy:
        warn("%s has its own autopilot hooks besides this plugin: both would run - remove one" % path)
    cfg = load_config(cwd)
    if not cfg.get("answer_format"):
        ok("answer format: off (answer_format is false)")
    elif not format_text(cfg):
        warn("answer format: %s is missing or unreadable - reinstall the plugin"
             % os.path.join(PLUGIN_ROOT, "format", "answer-format.md"))
    else:
        own, path = reinforcing_block(cfg)
        ok("answer format: on; reinforcing block %s" % (("from " + path) if own else "the plugin's default"))
        if cfg.get("reinforcing_file") and not own:
            warn("reinforcing_file %s is missing or empty: the plugin's default block is used" % cfg["reinforcing_file"])
    ok("second opinion: %s" % (("on, at most %s per run (agents %s)" % (cfg["opinion_max"], ", ".join(OPINION_AGENTS)))
                               if cfg.get("second_opinion") else "off (a question stops the run)"))
    for key in project_overrides_refused(cwd):
        warn("%s sets %s, which is ignored there: a project's file cannot run commands or read files outside the "
             "project. Put it in %s" % (project_config_path(cwd), key, os.path.join(home(), "config.json")))
    sdir = os.path.join(home(), "sessions")
    try:
        armed = sum(1 for n in os.listdir(sdir) if n.endswith(".json") and is_on(_read_json(os.path.join(sdir, n))))
    except OSError:
        armed = 0
    ok("chats with the autopilot on: %d" % armed)
    print("\n".join(lines))
    print("VERDICT: %s" % ("OK" if not warns else "WARN (%d)" % warns))
    return 0 if not warns else 1


def build_parser():
    p = argparse.ArgumentParser(prog="autopilot", description="Keep a Claude Code chat working on its own until a "
                                "deadline. Every setting is per chat (CLAUDE_CODE_SESSION_ID or --session).")
    p.add_argument("--version", action="version", version="autopilot " + VERSION)
    sub = p.add_subparsers(dest="cmd")
    on = sub.add_parser("on", help="arm this chat", description="Arm this chat until a deadline. Examples: "
                        "autopilot on 11:00 | autopilot on --until \"tomorrow 9am\" --goal \"finish the migration\" | "
                        "autopilot on --for 3h | autopilot on forever")
    on.add_argument("when", nargs="*", help="deadline: 11:00, 11am, 23:30, 3h, 90m, tomorrow 9am, "
                                            "2026-12-16T11:00-08:00, forever")
    on.add_argument("--until", help="deadline (same forms)")
    on.add_argument("--for", dest="duration", help="duration: 3h, 90m, 2h30m")
    on.add_argument("--goal", help="the task, in a few words (the continuation messages name it)")
    on.add_argument("--queue", help="a NOW.md-style queue file with a '## NEXT' block")
    on.add_argument("--max-turns", type=int, help="most continuations for this arming")
    on.add_argument("--no-compact-gate", action="store_true", help="let Claude Code compact whenever it wants")
    on.add_argument("--session", help="chat id (default: CLAUDE_CODE_SESSION_ID)")
    for name, text in (("off", "turn the autopilot off in this chat"), ("pause", "pause it"),
                       ("resume", "resume a paused or error-stopped autopilot"), ("status", "show this chat's state")):
        sp = sub.add_parser(name, help=text)
        sp.add_argument("--session", help="chat id (default: CLAUDE_CODE_SESSION_ID)")
        if name == "status":
            sp.add_argument("--json", action="store_true")
    ls = sub.add_parser("list", help="chats with the autopilot on")
    ls.add_argument("--all", action="store_true", help="include finished chats")
    lg = sub.add_parser("log", help="this chat's log")
    lg.add_argument("--session")
    lg.add_argument("-n", type=int, default=30)
    sub.add_parser("doctor", help="check the setup")
    hk = sub.add_parser("hook", help="internal: run a hook (JSON on stdin)")
    hk.add_argument("event", choices=sorted(HOOKS))
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    if args.cmd == "hook":
        return run_hook(args.event)
    if args.cmd == "on":
        return cmd_on(args)
    if args.cmd in ("off", "pause", "resume", "status"):
        return cmd_simple(args)
    if args.cmd == "list":
        return cmd_list(args)
    if args.cmd == "log":
        return cmd_log(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    build_parser().print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
