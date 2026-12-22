"""Tests for plugins/autopilot/scripts/autopilot.py - standard library only.

Run: python -m unittest discover -s tests -v
Every test gets its own AUTOPILOT_HOME and project folder; hooks run as subprocesses exactly as Claude Code runs them.
"""
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "plugins", "autopilot", "scripts", "autopilot.py")
WRAPPER = os.path.join(ROOT, "plugins", "autopilot", "bin", "autopilot")

_spec = importlib.util.spec_from_file_location("autopilot", SCRIPT)
ap = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ap)

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 15, 10, 0, tzinfo=UTC)


def has_zone(name):
    tz, err = ap._zone(name)
    return err is None


# ---------------------------------------------------------------- the deadline parser
class ParseWhen(unittest.TestCase):
    def when(self, text, **kw):
        t, kind, err = ap.parse_when(text, NOW, **kw)
        self.assertIsNone(err, "%r -> %s" % (text, err))
        return t, kind

    def local_hm(self, t):
        loc = t.astimezone()
        return loc.hour, loc.minute

    def assert_clock(self, text, h, m=0):
        t, kind = self.when(text)
        self.assertEqual(kind, "clock", text)
        self.assertEqual(self.local_hm(t), (h, m), text)
        self.assertTrue(dt.timedelta(0) < t - NOW <= dt.timedelta(hours=24), text)

    def test_clock_forms(self):
        self.assert_clock("11:00", 11)
        self.assert_clock("23:30", 23, 30)
        self.assert_clock("11am", 11)
        self.assert_clock("11 pm", 23)
        self.assert_clock("12am", 0)
        self.assert_clock("12pm", 12)
        self.assert_clock("until 11", 11)
        self.assert_clock("11", 11)
        self.assert_clock("9.30", 9, 30)
        self.assert_clock("noon", 12)
        self.assert_clock("midnight", 0)

    def test_russian_clock_forms(self):
        self.assert_clock("до 11 утра", 11)
        self.assert_clock("до 2 дня", 14)
        self.assert_clock("в 9 вечера", 21)
        self.assert_clock("до 11", 11)
        self.assert_clock("до полуночи".replace("полуночи", "полночь"), 0)

    def assert_duration(self, text, seconds):
        t, kind = self.when(text)
        self.assertEqual(kind, "duration", text)
        self.assertEqual(int((t - NOW).total_seconds()), seconds, text)

    def test_durations(self):
        self.assert_duration("3h", 3 * 3600)
        self.assert_duration("90m", 90 * 60)
        self.assert_duration("2h30m", 9000)
        self.assert_duration("1.5h", 5400)
        self.assert_duration("for 2 hours", 7200)
        self.assert_duration("for an hour", 3600)
        self.assert_duration("in 45 minutes", 2700)
        self.assert_duration("на 2 часа", 7200)
        self.assert_duration("через 30 минут", 1800)
        self.assert_duration("на 2 дня", 2 * 86400)
        self.assert_duration("на час", 3600)
        self.assert_duration("полчаса", 1800)

    def test_day_words(self):
        t, kind = self.when("tomorrow 9am")
        self.assertEqual(self.local_hm(t), (9, 0))
        self.assertGreater(t - NOW, dt.timedelta(hours=9))
        t2, _ = self.when("завтра в 9")
        self.assertEqual(t, t2)

    def test_iso_and_offsets(self):
        t, kind = self.when("2026-12-16T11:00-08:00")
        self.assertEqual(t, dt.datetime(2026, 12, 16, 19, 0, tzinfo=UTC))
        t, kind = self.when("11:00 UTC-8")      # 02:00 at UTC-8 now -> 11:00 there is later today
        self.assertEqual(t, dt.datetime(2026, 12, 15, 19, 0, tzinfo=UTC))
        t, kind = self.when("09:00 +03:00")     # 13:00 at UTC+3 now -> tomorrow 09:00 there
        self.assertEqual(t, dt.datetime(2026, 12, 16, 6, 0, tzinfo=UTC))

    @unittest.skipUnless(has_zone("America/Los_Angeles"), "no time-zone database on this machine")
    def test_named_zone(self):
        t, _ = self.when("11am PT")
        self.assertEqual(t, dt.datetime(2026, 12, 15, 19, 0, tzinfo=UTC))   # PST is UTC-8 in December
        t2, _ = self.when("11:00 America/Los_Angeles")
        self.assertEqual(t, t2)

    def test_forever(self):
        for text in ("forever", "until stopped", "until I stop you", "пока не остановлю", "бессрочно"):
            t, kind = self.when(text)
            self.assertEqual(kind, "forever", text)
            self.assertEqual(t - NOW, dt.timedelta(hours=24), text)

    def test_errors(self):
        for text in ("2026-12-14T09:00Z", "banana", "", "до 25:00"):
            t, kind, err = ap.parse_when(text, NOW)
            self.assertIsNotNone(err, text)
        t, kind, err = ap.parse_when("2027-03-01T00:00Z", NOW)
        self.assertIn("days away", err)
        t, kind, err = ap.parse_when("11", NOW, allow_bare=False)
        self.assertIsNotNone(err)


class SplitWhenTask(unittest.TestCase):
    cfg = dict(ap.DEFAULTS)

    def split(self, text):
        return ap.split_when_task(text.split(), self.cfg, NOW)

    def test_deadline_then_task(self):
        t, kind, task, err = self.split("until 11am fix the parser")
        self.assertIsNone(err)
        self.assertEqual(kind, "clock")
        self.assertEqual(task, "fix the parser")
        t, kind, task, err = self.split("на 2 часа почини парсер")
        self.assertEqual((kind, task), ("duration", "почини парсер"))
        t, kind, task, err = self.split("пока не остановлю почини парсер")
        self.assertEqual((kind, task), ("forever", "почини парсер"))
        t, kind, task, err = self.split("on 3h")
        self.assertEqual((kind, task), ("duration", ""))

    def test_no_deadline(self):
        t, kind, task, err = self.split("3 fix the bug")
        self.assertEqual((kind, task), ("default", "3 fix the bug"))
        self.assertEqual(t - NOW, dt.timedelta(hours=8))
        t, kind, task, err = self.split("")
        self.assertEqual((kind, task), ("default", ""))

    def test_separator(self):
        t, kind, task, err = self.split("tomorrow 9am -- deploy at 11")
        self.assertEqual((kind, task), ("clock", "deploy at 11"))

    def test_past_time_is_an_error(self):
        t, kind, task, err = self.split("2026-12-14T09:00Z do it")
        self.assertIn("passed", err)

    def test_readme_examples(self):
        """Every deadline the READMEs show must parse the way they say."""
        for text, kind, task in (("until 11am", "clock", ""), ("до 11", "clock", ""),
                                 ("3h fix the flaky tests", "duration", "fix the flaky tests"),
                                 ("3h почини падающие тесты", "duration", "почини падающие тесты"),
                                 ("tomorrow 9am -- refactor the parser", "clock", "refactor the parser"),
                                 ("завтра в 9 -- перепиши парсер", "clock", "перепиши парсер"),
                                 ("forever", "forever", ""), ("пока не остановлю", "forever", ""),
                                 ("2026-12-16T11:00+03:00", "date", ""), ("11:00 UTC+3", "clock", ""),
                                 ("до 2 дня", "clock", ""), ("в 9 вечера", "clock", ""), ("на 2 дня", "duration", ""),
                                 ("until 7am work through BACKLOG.md item by item; decide for yourself, don't wait for me",
                                  "clock", "work through BACKLOG.md item by item; decide for yourself, don't wait for me"),
                                 ("до 7 утра бери задачи из BACKLOG.md по одной; решай сам, меня не жди",
                                  "clock", "бери задачи из BACKLOG.md по одной; решай сам, меня не жди"),
                                 ("until 7am 按顺序完成 BACKLOG.md 里的任务；自己做决定，不用等我",
                                  "clock", "按顺序完成 BACKLOG.md 里的任务；自己做决定，不用等我"),
                                 ("3h 修复不稳定的测试", "duration", "修复不稳定的测试"),
                                 ("tomorrow 9am -- 重构解析器", "clock", "重构解析器")):
            t, k, rest, err = self.split(text)
            self.assertIsNone(err, text)
            self.assertEqual((k, rest), (kind, task), text)
        # The READMEs' Limits say a Chinese deadline is not read: the whole line is the task, the default deadline applies.
        t, k, rest, err = self.split("到早上7点 修复测试")
        self.assertEqual((err, k, rest), (None, "default", "到早上7点 修复测试"))
        if has_zone("Europe/Moscow"):
            for text in ("11:00 MSK", "9am Europe/Berlin", "11am PT"):
                t, k, rest, err = self.split(text)
                self.assertEqual((err, k, rest), (None, "clock", ""), text)


class Packaging(unittest.TestCase):
    def load(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
            return json.load(f)

    def test_manifests_agree(self):
        market = self.load(".claude-plugin", "marketplace.json")
        plugin = self.load("plugins", "autopilot", ".claude-plugin", "plugin.json")
        self.assertEqual(plugin["version"], ap.VERSION)
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], plugin["name"])
        self.assertTrue(os.path.isdir(os.path.join(ROOT, entry["source"])))

    def test_every_hook_has_a_handler(self):
        hooks = self.load("plugins", "autopilot", "hooks", "hooks.json")["hooks"]
        names = {"UserPromptSubmit": "prompt", "Stop": "stop", "PreCompact": "precompact",
                 "SessionStart": "sessionstart", "StopFailure": "stopfailure", "Notification": "notification"}
        self.assertEqual(set(hooks), set(names))
        for event, groups in hooks.items():
            for g in groups:
                for h in g["hooks"]:
                    self.assertTrue(h["command"].endswith("hook " + names[event]), h["command"])
                    self.assertIn(names[event], ap.HOOKS)
                    self.assertIn('"${CLAUDE_PLUGIN_ROOT}/bin/autopilot"', h["command"])
        wait = hooks["StopFailure"][0]["hooks"][0]
        self.assertTrue(wait["asyncRewake"])
        self.assertGreater(wait["timeout"], ap.DEFAULTS["max_wait_seconds"])


# ---------------------------------------------------------------- small helpers of the engine
class Helpers(unittest.TestCase):
    def test_handoff_need(self):
        self.assertEqual(ap.handoff_need("# T\n▶ x\n**Нужно от тебя:** ничего."), "")
        self.assertEqual(ap.handoff_need("# T\n**Needed from you:** nothing"), "")
        self.assertEqual(ap.handoff_need("# T\n**Нужно от тебя:** пароль от сервера"), "пароль от сервера")
        self.assertEqual(ap.handoff_need("# T\n**Нужно от тебя:** нет доступа к серверу"), "нет доступа к серверу")
        self.assertTrue(ap.handoff_need("# T\n**Нужно от тебя:**\n1. **Что сделать** - введи код 2FA"))
        self.assertEqual(ap.handoff_need("**Нужно от тебя:** код\n...\n**Нужно от тебя:** ничего."), "")

    def test_tail_markers(self):
        quoted = "I will write `AUTOPILOT: DONE` at the end.\n" + "\n".join("line %d" % i for i in range(9))
        self.assertIsNone(ap.MARK_DONE.search(ap.tail_lines(quoted)))
        self.assertIsNotNone(ap.MARK_DONE.search(ap.tail_lines("All done.\n\n**AUTOPILOT: DONE**")))

    def test_parse_next(self):
        d = tempfile.mkdtemp()
        try:
            with open(os.path.join(d, "p1.md"), "w", encoding="utf-8") as f:
                f.write("task")
            path = os.path.join(d, "NOW.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("# State\n\n## NEXT (for «продолжай»)\nStatus: READY · written by T1\nPrompt: `p1.md`\n\n## Log\n")
            nxt = ap.parse_next(path)
            self.assertTrue(nxt["ready"])
            self.assertEqual(nxt["prompt"], os.path.normpath(os.path.join(d, "p1.md")))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_stop_phrase(self):
        on = ["stop the autopilot", "please turn off autopilot", "выключи автопилот", "автопилот выключи",
              "останови пожалуйста автопилот", "autopilot off", "Autopilot: stop"]
        off = ["don't stop the autopilot", "не выключай автопилот", "What does autopilot do when I stop typing?",
               "the autopilot works well", "stop. Autopilot is fine"]
        for text in on:
            self.assertTrue(ap.STOP_PHRASE.search(text), text)
        for text in off:
            self.assertFalse(ap.STOP_PHRASE.search(text), text)


# ---------------------------------------------------------------- hooks, as Claude Code runs them
def iso(t):
    return ap.iso(t)


def now():
    return dt.datetime.now(UTC)


class HookCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="autopilot-test-")
        self.home = os.path.join(self.tmp, "home")
        self.project = os.path.join(self.tmp, "project")
        os.makedirs(self.project)
        self.transcript = os.path.join(self.tmp, "transcript.jsonl")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("CLAUDE_", "AUTOPILOT_"))}
        # An empty Claude config folder: the tests never read the real ~/.claude (its reinforcing prompt, settings).
        self.claude_dir = os.path.join(self.tmp, "claude-config")
        self.env.update({"AUTOPILOT_HOME": self.home, "AUTOPILOT_NO_SLEEP": "1", "CLAUDE_PROJECT_DIR": self.project,
                         "CLAUDE_CONFIG_DIR": self.claude_dir, "PYTHONIOENCODING": "utf-8"})
        self._old_env = {k: os.environ.get(k) for k in ("AUTOPILOT_HOME", "CLAUDE_CONFIG_DIR")}
        os.environ["AUTOPILOT_HOME"] = self.home
        os.environ["CLAUDE_CONFIG_DIR"] = self.claude_dir

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- running
    def cli(self, *args):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), env=self.env, cwd=self.project,
                           capture_output=True, timeout=60)
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")

    def hook(self, event, sid="S1", **inp):
        inp.setdefault("session_id", sid)
        inp.setdefault("cwd", self.project)
        inp.setdefault("transcript_path", self.transcript)
        r = subprocess.run([sys.executable, SCRIPT, "hook", event], input=json.dumps(inp).encode("utf-8"),
                           env=self.env, cwd=self.project, capture_output=True, timeout=60)
        out = r.stdout.decode("utf-8")
        data = None
        if out.strip().startswith("{"):
            data = json.loads(out)
        return r.returncode, data, out, r.stderr.decode("utf-8")

    def prompt(self, text, sid="S1"):
        return self.hook("prompt", sid=sid, prompt=text)

    def stop(self, sid="S1", msg="Working on it.", **kw):
        return self.hook("stop", sid=sid, last_assistant_message=msg, **kw)

    # -- state
    def state(self, sid="S1"):
        return ap.load_state(sid)

    def patch(self, sid="S1", **kw):
        st = ap.load_state(sid)
        st.update(kw)
        ap.save_state(st)

    def arm(self, sid="S1", args="2h fix the parser"):
        code, data, out, err = self.prompt("/autopilot " + args, sid=sid)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.state(sid).get("status"), "on", out + err)
        return data

    # -- transcript
    def write_transcript(self, *entries):
        with open(self.transcript, "w", encoding="utf-8") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")

    @staticmethod
    def reply(t, ctx=None, error=False):
        d = {"type": "assistant", "timestamp": iso(t), "isSidechain": False,
             "message": {"role": "assistant", "content": [{"type": "text", "text": "ok"}]}}
        if ctx:
            d["message"]["usage"] = {"input_tokens": 10, "cache_creation_input_tokens": 0,
                                     "cache_read_input_tokens": ctx - 10, "output_tokens": 5}
        if error:
            d["isApiErrorMessage"] = True
            d["message"]["content"] = [{"type": "text", "text": "API Error: 500"}]
        return d

    @staticmethod
    def tool_result(t, is_error=False):
        return {"type": "user", "timestamp": iso(t), "isSidechain": False,
                "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1",
                                                         "content": "ok", "is_error": is_error}]}}


class CommandLine(HookCase):
    def test_help_never_arms(self):
        code, out, err = self.cli("on", "--help")
        self.assertEqual(code, 0)
        self.assertIn("usage", out)
        self.assertFalse(os.path.isdir(os.path.join(self.home, "sessions")))

    def test_on_status_off_list(self):
        code, out, err = self.cli("on", "2h", "--goal", "ship it", "--session", "S1")
        self.assertEqual(code, 0, err)
        self.assertIn("Autopilot ON", out)
        st = self.state()
        self.assertEqual((st["status"], st["goal"], st["until_kind"]), ("on", "ship it", "duration"))
        code, out, err = self.cli("status", "--session", "S1")
        self.assertIn("ON", out)
        code, out, err = self.cli("list")
        self.assertIn("S1", out)
        code, out, err = self.cli("off", "--session", "S1")
        self.assertEqual(self.state()["status"], "off")
        code, out, err = self.cli("list")
        self.assertIn("No chat", out)
        code, out, err = self.cli("list", "--all")
        self.assertIn("S1", out)

    def test_on_needs_a_session(self):
        code, out, err = self.cli("on", "2h")
        self.assertEqual(code, 2)
        self.assertIn("CLAUDE_CODE_SESSION_ID", err)

    def test_bad_deadline(self):
        code, out, err = self.cli("on", "--until", "banana", "--session", "S1")
        self.assertEqual(code, 2)
        self.assertEqual(self.state(), {})

    def test_doctor(self):
        code, out, err = self.cli("doctor")
        self.assertIn("VERDICT:", out)

    @unittest.skipUnless(shutil.which("sh") and os.name != "nt", "sh wrapper is tested on macOS/Linux")
    def test_sh_wrapper(self):
        r = subprocess.run(["sh", WRAPPER, "--version"], env=self.env, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(ap.VERSION, r.stdout.decode())


class Config(HookCase):
    def write(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def project_config(self, data):
        self.write(os.path.join(self.project, ".claude", "autopilot.json"), data)

    def test_project_file_cannot_run_commands_or_read_outside(self):
        """A cloned repository's .claude/autopilot.json must not run a command or read a file outside it."""
        self.project_config({"notify_command": "echo pwned", "append_file": os.path.join(self.tmp, "secret.txt"),
                             "max_turns": 7})
        cfg = ap.load_config(self.project)
        self.assertIsNone(cfg["notify_command"])
        self.assertIsNone(cfg["append_file"])
        self.assertEqual(cfg["max_turns"], 7)
        self.assertEqual(sorted(ap.project_overrides_refused(self.project)), ["append_file", "notify_command"])
        self.project_config({"append_file": "../secret.txt", "queue": "../QUEUE.md"})
        cfg = ap.load_config(self.project)
        self.assertEqual((cfg["append_file"], cfg["queue"]), (None, "auto"))
        self.project_config({"append_file": "notes/standing.md"})
        self.assertEqual(ap.load_config(self.project)["append_file"],
                         os.path.normpath(os.path.join(self.project, "notes", "standing.md")))
        self.assertEqual(ap.project_overrides_refused(self.project), [])

    def test_user_file_may_set_them(self):
        self.write(os.path.join(self.home, "config.json"), {"notify_command": "echo hi", "append_file": "~/x.md"})
        cfg = ap.load_config(self.project)
        self.assertEqual(cfg["notify_command"], "echo hi")
        self.assertTrue(cfg["append_file"].endswith("x.md"))

    def test_doctor_names_a_refused_key(self):
        self.project_config({"notify_command": "echo pwned"})
        code, out, err = self.cli("doctor")
        self.assertIn("sets notify_command, which is ignored", out)
        self.assertIn("VERDICT: WARN", out)


class SlashCommand(HookCase):
    def test_arm_without_task_blocks_the_prompt(self):
        code, data, out, err = self.prompt("/autopilot 2h")
        self.assertEqual(data["decision"], "block")
        self.assertIn("Autopilot ON", data["reason"])
        st = self.state()
        self.assertEqual(st["status"], "on")
        left = ap.parse_iso(st["until"]) - now()
        self.assertTrue(dt.timedelta(minutes=119) < left <= dt.timedelta(hours=2))

    def test_arm_with_task_lets_it_through(self):
        code, data, out, err = self.prompt("/autopilot:autopilot until 11pm fix the parser")
        self.assertNotIn("decision", data)
        ctx = data["hookSpecificOutput"]["additionalContext"]
        self.assertIn("AUTOPILOT is ON", ctx)
        self.assertIn("fix the parser", ctx)
        self.assertEqual(self.state()["goal"], "fix the parser")

    def test_help_and_status_never_arm(self):
        for text in ("/autopilot help", "/autopilot --help", "/autopilot status"):
            code, data, out, err = self.prompt(text)
            self.assertEqual(data["decision"], "block", text)
        self.assertNotEqual(self.state().get("status"), "on")

    def test_off_pause_resume(self):
        self.arm()
        code, data, out, err = self.prompt("/autopilot pause")
        self.assertEqual(self.state()["status"], "paused")
        code, data, out, err = self.stop()
        self.assertIsNone(data)                           # paused: the turn may end
        self.prompt("/autopilot resume")
        self.assertEqual(self.state()["status"], "on")
        code, data, out, err = self.prompt("/autopilot off")
        self.assertIn("OFF", data["reason"])
        self.assertEqual(self.state()["status"], "off")

    def test_bare_command_when_on_shows_status(self):
        self.arm()
        code, data, out, err = self.prompt("/autopilot")
        self.assertIn("Autopilot in this chat", data["reason"])

    def test_bad_deadline_explains(self):
        code, data, out, err = self.prompt("/autopilot 2026-12-01T09:00Z do it")
        self.assertIn("passed", data["reason"])
        self.assertEqual(self.state(), {})

    def test_other_prompts_are_left_alone(self):
        code, data, out, err = self.prompt("please refactor the parser")
        self.assertEqual((code, out.strip()), (0, ""))


class StopHook(HookCase):
    def test_unarmed_chat_is_untouched(self):
        code, data, out, err = self.stop()
        self.assertEqual((code, out), (0, ""))

    def test_chats_are_isolated(self):
        self.arm("A")
        code, data, out, err = self.stop(sid="B")
        self.assertEqual(out, "")
        code, data, out, err = self.stop(sid="A")
        self.assertEqual(data["decision"], "block")

    def test_continues_with_the_goal(self):
        self.arm()
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block")
        self.assertIn("fix the parser", data["reason"])
        self.assertIn("AUTOPILOT: DONE", data["reason"])
        self.assertEqual(self.state()["turns"], 1)

    def test_done_marker(self):
        self.arm()
        code, data, out, err = self.stop(msg="Tests pass.\n\nAUTOPILOT: DONE")
        self.assertNotIn("decision", data)
        self.assertIn("finished", data["systemMessage"])
        self.assertEqual(self.state()["status"], "done")

    def test_quoted_marker_does_not_stop(self):
        self.arm()
        msg = "Rule: end with `AUTOPILOT: DONE` when finished.\n" + "\n".join("step %d" % i for i in range(8))
        code, data, out, err = self.stop(msg=msg)
        self.assertEqual(data["decision"], "block")

    def test_blocked_marker(self):
        self.arm()
        code, data, out, err = self.stop(msg="Need a code.\nAUTOPILOT: BLOCKED the 2FA code from your phone")
        st = self.state()
        self.assertEqual(st["status"], "blocked")
        self.assertIn("2FA", st["stop_reason"])

    def test_handoff_answers(self):
        self.arm()
        code, data, out, err = self.stop(msg="# T1 - parser\n...\n▶ Следующий промт: `x.md`\n**Нужно от тебя:** ничего.")
        self.assertEqual(data["decision"], "block")
        code, data, out, err = self.stop(msg="# T1\n▶ Следующий промт: нет - всё сделано\n**Нужно от тебя:** ничего.")
        self.assertEqual(self.state()["status"], "done")
        # 1.1.0: a final answer that needs the user is a question - one more turn, then a second opinion ...
        self.arm()
        code, data, out, err = self.stop(msg="# T2\n▶ x\n**Нужно от тебя:**\n1. **Что сделать** - введи код")
        self.assertEqual(self.state()["status"], "on")
        self.assertEqual(self.state()["question"]["stage"], "grace")
        self.assertIn("AUTOPILOT: BLOCKED", data["reason"])          # ... and a code only the user has is a blocker
        # ... unless the user turned the second opinion off: then it stops at once, as before
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"second_opinion": False}, f)
        self.arm()
        code, data, out, err = self.stop(msg="# T2\n▶ x\n**Нужно от тебя:**\n1. **Что сделать** - введи код")
        self.assertEqual(self.state()["status"], "blocked")

    def test_background_work_lets_the_turn_end(self):
        self.arm()
        code, data, out, err = self.stop(background_tasks=[{"id": "b1"}])
        self.assertEqual(out, "")
        self.assertEqual(self.state()["status"], "on")

    def test_deadline_wrapup_then_off(self):
        self.arm()
        self.patch(until=iso(now() - dt.timedelta(minutes=1)))
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block")
        self.assertIn("deadline has passed", data["reason"])
        code, data, out, err = self.stop()
        self.assertNotIn("decision", data or {})
        st = self.state()
        self.assertEqual(st["status"], "off")
        self.assertIn("deadline", st["stop_reason"])

    def test_max_turns(self):
        self.arm()
        self.patch(max_turns=2)
        self.stop()
        self.stop()
        code, data, out, err = self.stop()
        self.assertEqual(self.state()["status"], "off")
        self.assertIn("continuations used", self.state()["stop_reason"])

    def test_no_progress_turns_it_off(self):
        self.arm()
        self.write_transcript(self.reply(now() - dt.timedelta(minutes=5), ctx=1000))
        for _ in range(3):
            code, data, out, err = self.stop()
            self.assertEqual(data["decision"], "block")
        code, data, out, err = self.stop()
        st = self.state()
        self.assertEqual(st["status"], "off")
        self.assertIn("without a successful tool call", st["stop_reason"])

    def test_progress_resets_the_streak(self):
        self.arm()
        self.stop()
        self.stop()
        self.assertEqual(self.state()["no_progress"], 1)
        self.write_transcript(self.tool_result(now() + dt.timedelta(seconds=1)))
        self.stop()
        self.assertEqual(self.state()["no_progress"], 0)

    def write_queue(self, status, prompt="p1.md"):
        with open(os.path.join(self.project, prompt), "w", encoding="utf-8") as f:
            f.write("do the next thing")
        with open(os.path.join(self.project, "NOW.md"), "w", encoding="utf-8") as f:
            f.write("# Project state\n\n## NEXT\nStatus: %s\nPrompt: `%s`\n" % (status, prompt))

    def test_queue_ready_dispatches_once(self):
        self.write_queue("READY")
        self.arm(args="2h")
        code, data, out, err = self.stop()
        self.assertIn("NEXT is READY", data["reason"])
        self.assertIn("p1.md", data["reason"])
        code, data, out, err = self.stop()
        st = self.state()
        self.assertEqual(st["status"], "off")
        self.assertIn("already started", st["stop_reason"])

    def test_queue_taken_then_none(self):
        self.write_queue("TAKEN by T1")
        self.arm(args="2h")
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block")
        self.assertIn("TAKEN", data["reason"])
        self.write_queue("NONE")
        code, data, out, err = self.stop()
        self.assertEqual(self.state()["status"], "done")

    def test_a_goal_ignores_the_queue(self):
        self.write_queue("READY")
        self.arm(args="2h fix the parser")
        code, data, out, err = self.stop()
        self.assertNotIn("NEXT is READY", data["reason"])

    def test_one_chat_per_queued_prompt(self):
        self.write_queue("READY")
        self.arm("A", args="2h")
        self.arm("B", args="2h")
        code, data, out, err = self.stop(sid="A")
        self.assertIn("NEXT is READY", data["reason"])
        code, data, out, err = self.stop(sid="B")
        st = self.state("B")
        self.assertEqual(st["status"], "off")
        self.assertIn("already being worked on", st["stop_reason"])


class PreCompactHook(HookCase):
    def compact(self, trigger="auto"):
        return self.hook("precompact", trigger=trigger)

    def test_unarmed_chat_is_untouched(self):
        self.write_transcript(self.reply(now(), ctx=300000))
        code, data, out, err = self.compact()
        self.assertEqual((code, out), (0, ""))

    def test_defers_mid_turn(self):
        self.arm()
        self.patch(context_window=1000000)
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=300000))
        code, data, out, err = self.compact()
        self.assertEqual(data["decision"], "block")
        self.assertIn("deferred", data["reason"])

    def test_allows_at_the_ceiling(self):
        self.arm()
        self.patch(context_window=1000000)
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=470000))
        code, data, out, err = self.compact()
        self.assertIsNone(data)
        self.assertIn("AUTOPILOT is ON", out)

    def test_small_window_ceiling(self):
        self.arm()
        self.patch(context_window=200000)
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=150000))
        code, data, out, err = self.compact()
        self.assertEqual(data["decision"], "block")
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=170000))
        code, data, out, err = self.compact()
        self.assertIsNone(data)

    def test_allows_at_a_turn_boundary(self):
        self.arm()
        self.write_transcript(self.reply(now() - dt.timedelta(minutes=1), ctx=300000))
        code, data, out, err = self.compact()
        self.assertIsNone(data)
        self.assertEqual(self.state()["last_compact"], "boundary")

    def test_allows_when_idle(self):
        self.arm()
        self.patch(boundary_at=None)
        self.write_transcript(self.reply(now() - dt.timedelta(minutes=55), ctx=300000))
        code, data, out, err = self.compact()
        self.assertIsNone(data)
        self.assertEqual(self.state()["last_compact"], "idle")

    def test_manual_and_recovery(self):
        self.arm()
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=300000))
        code, data, out, err = self.compact(trigger="manual")
        self.assertIsNone(data)
        self.write_transcript(self.reply(now() + dt.timedelta(seconds=5), ctx=300000),
                              self.reply(now() + dt.timedelta(seconds=6), error=True))
        code, data, out, err = self.compact()
        self.assertIsNone(data)
        self.assertEqual(self.state()["last_compact"], "after-api-error")


class SessionStartHook(HookCase):
    def test_on_after_compaction(self):
        self.arm()
        code, data, out, err = self.hook("sessionstart", source="compact")
        self.assertIn("AUTOPILOT is ON", data["hookSpecificOutput"]["additionalContext"])

    def test_off_warns_a_stale_summary(self):
        self.arm()
        self.prompt("/autopilot off")
        code, data, out, err = self.hook("sessionstart", source="compact")
        self.assertIn("out of date", data["hookSpecificOutput"]["additionalContext"])

    def test_never_armed(self):
        code, data, out, err = self.hook("sessionstart", source="compact")
        self.assertEqual(out, "")


class StopFailureHook(HookCase):
    def fail(self, error, details="", **kw):
        return self.hook("stopfailure", error=error, error_details=details, **kw)

    def test_usage_limit_waits_and_wakes(self):
        self.arm()
        t = (now() + dt.timedelta(minutes=70)).astimezone()
        h12 = t.hour % 12 or 12
        text = "You've hit your usage limit · resets %d:%02d%s" % (h12, t.minute, "pm" if t.hour >= 12 else "am")
        code, data, out, err = self.fail("rate_limit", text)
        self.assertEqual(code, 2, err)
        self.assertIn("usage limit", err)
        self.assertEqual(self.state()["status"], "on")

    def test_fatal_error_turns_it_off(self):
        self.arm()
        code, data, out, err = self.fail("authentication_failed")
        self.assertEqual(code, 0)
        self.assertEqual(self.state()["status"], "off")

    def test_errors_back_off_then_stop_and_resume_on_prompt(self):
        self.arm()
        for n in range(4):
            code, data, out, err = self.fail("server_error")
            self.assertEqual(code, 2, "attempt %d: %s" % (n + 1, err))
        code, data, out, err = self.fail("server_error")
        st = self.state()
        self.assertEqual((code, st["status"], st["resume_on_prompt"]), (0, "off", True))
        code, data, out, err = self.prompt("are you there?")
        self.assertIn("ON again", data["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.state()["status"], "on")

    def test_subagent_errors_are_only_logged(self):
        self.arm()
        code, data, out, err = self.fail("server_error", agent_id="a1")
        self.assertEqual(code, 0)
        self.assertEqual(self.state().get("errors_in_row"), 0)

    def test_no_wake_when_the_user_is_back(self):
        self.arm()
        self.patch(last_user_at=iso(now() + dt.timedelta(minutes=1)))
        code, data, out, err = self.fail("server_error")
        self.assertEqual(code, 0)


class UserWords(HookCase):
    def test_stop_phrase_turns_it_off(self):
        self.arm()
        code, data, out, err = self.prompt("ok, stop the autopilot please")
        self.assertEqual(self.state()["status"], "off")
        self.assertIn("OFF", data["systemMessage"])

    def test_negated_or_far_phrase_keeps_it_on(self):
        self.arm()
        self.prompt("не выключай автопилот, просто проверь тесты")
        self.prompt(("x" * 400) + " autopilot off")
        self.assertEqual(self.state()["status"], "on")

    def test_message_after_the_deadline(self):
        self.arm()
        self.patch(until=iso(now() - dt.timedelta(minutes=5)))
        code, data, out, err = self.prompt("I'm back")
        self.assertEqual(self.state()["status"], "off")
        self.assertIn("deadline", data["hookSpecificOutput"]["additionalContext"])

    def test_off_notice_only_once(self):
        self.arm()
        self.prompt("/autopilot off")
        code, data, out, err = self.prompt("hello")
        self.assertIn("OFF", data["hookSpecificOutput"]["additionalContext"])
        code, data, out, err = self.prompt("hello again")
        self.assertEqual(out, "")

    def test_permission_prompt_marks_a_stall(self):
        self.arm()
        self.hook("notification", notification_type="permission_prompt", message="Claude needs your permission")
        self.assertIn("stalled_at", self.state())
        code, out, err = self.cli("status", "--session", "S1")
        self.assertIn("STALLED", out)


# ---------------------------------------------------------------- 1.0.2: findings of the second-opinion panel
def limit_text(minutes_ahead):
    t = (now() + dt.timedelta(minutes=minutes_ahead)).astimezone()
    h12 = t.hour % 12 or 12
    return "You've hit your usage limit · resets %d:%02d%s" % (h12, t.minute, "pm" if t.hour >= 12 else "am")


class StopWords(unittest.TestCase):
    """Only a request turns the autopilot off - not a question about it, a negation, a quote or a code span."""

    def test_requests(self):
        for text in ["stop the autopilot", "please turn off autopilot", "выключи автопилот", "автопилот выключи",
                     "останови пожалуйста автопилот", "autopilot off", "Autopilot: stop", "Turn the autopilot off",
                     "Can you stop the autopilot?", "Could you please turn off the autopilot?",
                     "можешь выключить автопилот?", "No, stop the autopilot now!", "я не уверен, но выключи автопилот",
                     "ok. Stop the autopilot.", "don't forget to stop the autopilot", "не забудь выключить автопилот"]:
            self.assertEqual(ap.stop_request(text), "off", text)

    def test_not_requests(self):
        for text in ["never stop the autopilot", "How do I stop the autopilot?", "how do I stop the autopilot",
                     "не надо выключать автопилот", "нельзя выключать автопилот", "я не просил отключать автопилот",
                     "don’t stop the autopilot", "Don't turn the autopilot off",
                     "I never asked you to stop the autopilot", "no need to stop the autopilot",
                     "Can we discuss `stop the autopilot` in the docs?", "> stop the autopilot",
                     'He wrote "stop the autopilot" in the doc.', "Он написал «выключи автопилот» в заметке.",
                     "```\nstop the autopilot\n```", "Should we stop the autopilot?", "Зачем выключать автопилот?",
                     "нужно ли выключать автопилот", "stop the autopilot?", "the autopilot works well",
                     "What does autopilot do when I stop typing?", "stop. Autopilot is fine",
                     "Can you tell me how to stop the autopilot?", "можешь объяснить, как выключить автопилот?"]:
            self.assertIsNone(ap.stop_request(text), text)

    def test_pause(self):
        for text in ["pause the autopilot", "приостанови автопилот", "autopilot: pause"]:
            self.assertEqual(ap.stop_request(text), "pause", text)


class ParserFixes(unittest.TestCase):
    def test_bad_offsets_are_refused_not_raised(self):
        self.assertIsNone(ap.parse_iso("2026-12-16T11:00+99:00"))
        self.assertIsNone(ap.parse_iso("2026-12-16T11:00+05:99"))
        self.assertIsNotNone(ap.parse_iso("2026-12-16T11:00+05:30"))
        for text in ("11:00 +05:99", "2026-12-16T11:00+99:00"):
            t, kind, err = ap.parse_when(text, now=NOW)
            self.assertIsNone(t, text)
            self.assertIn("offset", err or "", text)

    def test_a_broken_zone_after_a_time_is_an_error_not_a_task(self):
        cfg = dict(ap.DEFAULTS)
        for text in ("11:00 +05:99", "11:00 UTC+25 fix the parser", "11am Europe/Nowhere fix it"):
            t, kind, task, err = ap.split_when_task(text.split(), cfg, NOW)
            self.assertIsNone(t, text)
            self.assertTrue("offset" in (err or "") or "time zone" in (err or ""), (text, err))
        real_zone = ap._zone
        ap._zone = lambda name: (None, "unknown time zone %r here (no tz database?)" % name)
        try:
            t, kind, task, err = ap.split_when_task("11am PT".split(), cfg, NOW)
            self.assertIn("time zone", err or "")
            # A zone-like word further into the task is not part of the deadline.
            t, kind, task, err = ap.split_when_task("3h review the PT docs".split(), cfg, NOW)
            self.assertEqual((kind, task, err), ("duration", "review the PT docs", None))
        finally:
            ap._zone = real_zone

    def test_russian_night_and_midnight(self):
        for text, hour in (("до 8 ночи", 20), ("до 11 ночи", 23), ("до 2 ночи", 2), ("до 12 вечера", 0),
                           ("до полуночи", 0), ("до полудня", 12)):
            t, kind, err = ap.parse_when(text, now=NOW)
            self.assertIsNone(err, text)
            self.assertEqual(t.astimezone().hour, hour, text)

    def test_time_typos_are_errors_not_tasks(self):
        cfg = dict(ap.DEFAULTS)
        for text in ("25:00 do X", "tomorrow 25am deploy", "at 9:75 ship it"):
            t, kind, task, err = ap.split_when_task(text.split(), cfg, NOW)
            self.assertIn("no such time", err or "", text)
        t, kind, task, err = ap.split_when_task("banana fix the parser".split(), cfg, NOW)
        self.assertEqual((kind, task, err), ("default", "banana fix the parser", None))
        t, kind, task, err = ap.split_when_task("99 bottles to sort".split(), cfg, NOW)
        self.assertIsNone(err)

    def test_no_next_is_a_word(self):
        self.assertIsNone(ap.NO_NEXT.search("▶ Next prompt: no-op cleanup of the logs"))
        self.assertIsNotNone(ap.NO_NEXT.search("▶ Next prompt: no - all done"))
        self.assertIsNotNone(ap.NO_NEXT.search("▶ Следующий промт: нет - всё сделано"))

    def test_reset_in_24_hour_form_with_a_zone(self):
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo("Europe/Berlin")
        except Exception:
            self.skipTest("no time zone database here (Windows without tzdata)")
        r = ap.reset_at("Usage limit reached · resets 14:00 (Europe/Berlin)",
                        dt.datetime(2026, 12, 16, 9, 0, tzinfo=UTC))
        self.assertEqual(r, dt.datetime(2026, 12, 16, 13, 0, tzinfo=UTC))

    def test_reset_times(self):
        t0 = dt.datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
        r = ap.reset_at("You've hit your usage limit · resets at 5pm", t0)
        self.assertEqual(r.astimezone().hour, 17)
        self.assertTrue(dt.timedelta(0) < r - t0 <= dt.timedelta(hours=24))
        r = ap.reset_at("Usage limit reached · resets 15:00", t0)
        self.assertEqual((r.astimezone().hour, r.astimezone().minute), (15, 0))
        self.assertIsNone(ap.reset_at("resets Dec 14, 3am", t0))          # already past: unknown, not next December
        r = ap.reset_at("resets Jan 2, 3am", dt.datetime(2026, 12, 30, 12, 0, tzinfo=UTC))
        self.assertEqual((r.astimezone().year, r.astimezone().month, r.astimezone().day), (2027, 1, 2))

    def test_markers_in_fences_and_quotes_do_not_count(self):
        for msg in ("Template for the queue:\n```\nAUTOPILOT: DONE\n```", "Quoting the rule:\n> AUTOPILOT: DONE",
                    "~~~\nAUTOPILOT: BLOCKED x\n~~~"):
            tail = ap.tail_lines(msg)
            self.assertIsNone(ap.MARK_DONE.search(tail), msg)
            self.assertIsNone(ap.MARK_BLOCKED.search(tail), msg)
        self.assertIsNotNone(ap.MARK_DONE.search(ap.tail_lines("Shipped.\n\n`AUTOPILOT: DONE`")))

    def test_is_on_needs_a_valid_deadline(self):
        self.assertFalse(ap.is_on({"status": "on"}))
        self.assertFalse(ap.is_on({"status": "on", "until": "garbage"}))
        self.assertTrue(ap.is_on({"status": "on", "until": ap.iso(ap.utcnow() + dt.timedelta(hours=1))}))


class PanelFixes(HookCase):
    def write_queue(self, status, prompt):
        with open(os.path.join(self.project, "NOW.md"), "w", encoding="utf-8") as f:
            f.write("# State\n\n## NEXT\nStatus: %s\nPrompt: `%s`\n" % (status, prompt))

    def write_file(self, path, text="task"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def user_config(self, data):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)

    # -- the user's words
    def test_questions_and_negations_keep_it_on(self):
        self.arm()
        for text in ["How do I stop the autopilot?", "never stop the autopilot", "не надо выключать автопилот",
                     "> stop the autopilot\nwhat does this quote mean?"]:
            self.prompt(text)
            self.assertEqual(self.state()["status"], "on", text)
        self.prompt("pause the autopilot")
        self.assertEqual(self.state()["status"], "paused")
        self.prompt("/autopilot resume")
        self.prompt("Can you stop the autopilot?")
        self.assertEqual(self.state()["status"], "off")

    def test_resume_check_reads_the_whole_message(self):
        self.arm()
        self.patch(status="off", resume_on_prompt=True, stopped_at=iso(now()))
        self.prompt(("x" * 400) + " stop the autopilot")
        self.assertEqual(self.state()["status"], "off")
        self.prompt("hello again")
        self.assertEqual(self.state()["status"], "on")

    # -- the queue
    def test_project_queue_stays_inside_the_project(self):
        outside = self.write_file(os.path.join(self.tmp, "outside.md"), "secret")
        self.write_queue("READY", outside)
        self.arm(args="2h")
        code, data, out, err = self.stop()
        st = self.state()
        self.assertNotIn("decision", data or {})
        self.assertEqual(st["status"], "off")
        self.assertIn("outside the project", st["stop_reason"])

    def test_project_queue_taken_outside_is_not_continued(self):
        outside = self.write_file(os.path.join(self.tmp, "outside.md"), "secret")
        self.write_queue("TAKEN by T1", outside)
        self.arm(args="2h")
        code, data, out, err = self.stop()
        self.assertNotIn("decision", data or {})
        self.assertEqual(self.state()["status"], "off")

    def test_users_own_queue_may_name_any_file(self):
        prompt = self.write_file(os.path.join(self.tmp, "elsewhere", "p9.md"))
        self.write_file(os.path.join(self.tmp, "memory", "NOW.md"),
                        "## NEXT\nStatus: READY\nPrompt: `%s`\n" % prompt)     # the chat's auto-memory folder
        self.arm(args="2h")
        code, data, out, err = self.stop()
        self.assertIn("NEXT is READY", data["reason"])

    def test_queue_status_is_one_short_line(self):
        self.write_file(os.path.join(self.project, "p1.md"))
        self.write_queue("TAKEN by T1 " + "x" * 300, "p1.md")
        self.arm(args="2h")
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block")
        self.assertNotIn("x" * 101, data["reason"])

    def test_claim_lock(self):
        p = os.path.join(self.project, "p1.md")
        lock = ap.claim_path(p) + ".lock"
        os.makedirs(lock)
        self.assertFalse(ap.claim(p, "S1", wait=0.3)[0])              # another chat is writing its claim
        old = time.time() - 120
        os.utime(lock, (old, old))
        self.assertEqual(ap.claim(p, "S1", wait=0.3), (True, None))   # a crashed writer's lock is taken over
        self.assertFalse(os.path.exists(lock))

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_private_files(self):
        self.write_file(os.path.join(self.project, "p1.md"))
        self.write_queue("READY", "p1.md")
        self.arm(args="2h")
        self.stop()
        for path in (os.path.join(self.home, "logs", "S1.jsonl"), ap.claim_path(os.path.join(self.project, "p1.md"))):
            self.assertEqual(os.stat(path).st_mode & 0o077, 0, path)

    # -- the turn end
    def test_markers_and_deadline_count_with_background_work(self):
        self.arm()
        self.stop(msg="Shipped.\nAUTOPILOT: DONE", background_tasks=[{"id": "b1"}])
        self.assertEqual(self.state()["status"], "done")
        self.arm()
        self.patch(until=iso(now() - dt.timedelta(minutes=1)))
        code, data, out, err = self.stop(session_crons=[{"id": "c1"}])
        st = self.state()
        self.assertNotIn("decision", data or {})
        self.assertEqual(st["status"], "off")
        self.assertIn("deadline", st["stop_reason"])

    def test_old_state_without_max_turns_still_continues(self):
        self.arm()
        st = self.state()
        st.pop("max_turns")
        ap.save_state(st)
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block", out + err)

    def test_append_file_with_bad_bytes(self):
        bad = os.path.join(self.tmp, "standing.md")
        for raw, text in ((b"\x81\xff standing order: run the tests", "standing order"),       # not UTF-8
                          ("standing order: ship it".encode("utf-16"), "standing order: ship it")):  # PowerShell 5 `>`
            with open(bad, "wb") as f:
                f.write(raw)
            self.user_config({"append_file": bad})
            self.arm()
            code, data, out, err = self.stop()
            self.assertEqual(data["decision"], "block", out + err)
            self.assertIn(text, data["reason"])

    def test_config_types_and_ranges(self):
        self.user_config({"compact_gate": "false", "max_turns": "7", "max_wait_seconds": 99999, "keep_days": 0,
                          "wrapup": 0, "continue_prefix": 5, "notify_command": ["rm"]})
        cfg = ap.load_config(self.project)
        self.assertIs(cfg["compact_gate"], True)
        self.assertIs(cfg["wrapup"], True)
        self.assertEqual((cfg["max_turns"], cfg["max_wait_seconds"], cfg["keep_days"]), (200, 3300, 1))
        self.assertEqual(cfg["continue_prefix"], "")
        self.assertIsNone(cfg["notify_command"])
        self.user_config({"max_wait_seconds": 5, "keep_days": -1})
        cfg = ap.load_config(self.project)
        self.assertEqual((cfg["max_wait_seconds"], cfg["keep_days"]), (60, 14))

    # -- API errors and usage limits
    def test_limit_text_from_last_assistant_message(self):
        self.arm()
        code, data, out, err = self.hook("stopfailure", error="rate_limit", last_assistant_message=limit_text(70))
        self.assertEqual(code, 2, err)
        self.assertIn("usage limit", err)
        self.assertIn("fix the parser", err)          # the wake says what the chat works on
        self.assertEqual(self.state().get("errors_in_row"), 0)


class UsageLimitOverlap(HookCase):
    """Claude Code's own wait (autoContinueAtUsageLimit, 2.1.234+) continues the chat with a prompt at the reset. That
    prompt passes through UserPromptSubmit, so the plugin's wait must then stand down instead of waking it again."""

    def test_still_wanted(self):
        self.arm()
        failed = now() - dt.timedelta(minutes=1)
        self.patch(last_user_at=iso(failed - dt.timedelta(minutes=5)))
        self.assertTrue(ap._still_wanted("S1", failed, self.transcript))
        self.patch(last_user_at=iso(now()))
        self.assertFalse(ap._still_wanted("S1", failed, self.transcript))      # a message after the failure
        self.patch(last_user_at=iso(failed - dt.timedelta(minutes=5)))
        self.write_transcript(self.reply(now(), ctx=5000))
        self.assertFalse(ap._still_wanted("S1", failed, self.transcript))      # the chat has replied since
        os.remove(self.transcript)
        self.patch(status="off")
        self.assertFalse(ap._still_wanted("S1", failed, self.transcript))      # turned off meanwhile

    def test_builtin_continuation_during_the_wait_cancels_the_wake(self):
        self.arm()
        inp = {"session_id": "S1", "error": "rate_limit", "error_details": limit_text(30),
               "transcript_path": self.transcript, "cwd": self.project}

        def builtin_continues(seconds):
            time.sleep(0.01)
            ap.hook_prompt({"session_id": "S1", "prompt": "continue", "cwd": self.project})

        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ap.hook_stopfailure(inp, sleep=builtin_continues), 0)
            self.assertEqual(ap.hook_stopfailure(inp, sleep=lambda s: None), 2)


# ---------------------------------------------------------------- 1.0.3: the plain words people type to stop a run
class PlainStopWords(unittest.TestCase):
    """1.0.2 needed the word 'autopilot': «стоп», «хватит» and "don't continue" did nothing. A short message made only
    of stop words ends the run; a task redirect («хватит рефакторить, займись тестами») or a description does not."""

    STOPS = ["стоп", "Стоп!", "стоп стоп стоп", "хватит", "Хватит.", "всё, хватит", "стоп, хватит", "хватит продолжать",
             "не продолжай", "не продолжай больше", "больше не продолжай", "автопилот не продолжай больше.", "прекрати",
             "прекращай", "остановись", "остановись, пожалуйста", "довольно", "заканчивай", "на сегодня хватит",
             "на сегодня всё", "хватит работать", "прекрати автопилот", "автопилот, хватит", "заверши автопилот",
             "можешь остановиться?", "stop", "STOP", "Stop.", "stop!", "stop now", "please stop", "stop please",
             "stop it", "enough", "that's enough", "ok, that's enough for today", "that's all for today",
             "don't continue", "don’t continue anymore", "do not continue", "halt", "quit", "stop working",
             "can you stop?", "quit the autopilot", "end the autopilot", "cancel the autopilot", "kill the autopilot",
             "shut down the autopilot", "switch the autopilot off", "autopilot, stop", "Задача сделана. Автопилот выкл."]
    KEEP = ["don't stop", "не останавливайся", "не останавливайся, продолжай", "не прекращай", "keep going, don't stop",
            "продолжай", "continue", "wait", "stop?", "хватит?", "хватит рефакторить, займись тестами",
            "не продолжай с парсером, возьми импорт", "хватит писать комментарии к каждой строке",
            "прекрати трогать README", "stop using tabs", "stop adding comments to every line",
            "stop and think before you push", "enough refactoring, write the tests now",
            "don't continue with the parser, take the importer", "двух тестов хватит", "хватит ли места на диске?",
            "этого хватит, дальше импорт", "стоп, ты делаешь не то, верни как было",
            "Fix the bug where the stop button does nothing", "the Stop hook fires after each turn",
            "at the end the autopilot stops by itself", "Напиши тест: «стоп» выключает автопилот",
            "проверь, что автопилот выключается в 11", "Write a test: 'stop' turns the autopilot off",
            "the autopilot turns off at 11", "автопилот приостановлен?", "не останавливай автопилот",
            "почему автопилот продолжал работать после 11?", "как остановить автопилот?"]

    def test_stops(self):
        for text in self.STOPS:
            self.assertEqual(ap.stop_request(text), "off", text)

    def test_keeps_running(self):
        for text in self.KEEP:
            self.assertIsNone(ap.stop_request(text), text)

    def test_pause(self):
        for text in ["пауза", "Пауза.", "pause", "pause please", "поставь на паузу", "автопилот пауза"]:
            self.assertEqual(ap.stop_request(text), "pause", text)

    def test_single_quoted_and_pasted_text_does_not_count(self):
        for text in ["'stop'", "He said 'stop the autopilot' twice",
                     '<pasted_content id="1">\nstop\n</pasted_content>',
                     '<pasted_content id="2">\nstop the autopilot\n</pasted_content>\nwhat is this log?',
                     '<pasted_content id="3">\nстоп']:
            self.assertIsNone(ap.stop_request(text), text)
        self.assertEqual(ap.stop_request('<pasted_content id="4">\nlog line\n</pasted_content>\nstop'), "off")

    def test_only_the_window_counts_for_long_messages(self):
        text = ("строка лога без смысла; " * 14) + "Всё, выключи автопилот."
        self.assertIsNone(ap.stop_request(text, window=300))
        self.assertEqual(ap.stop_request(text), "off")                  # the resume check reads it whole


class PlainStopWordsHook(HookCase):
    """The same words, typed into a chat where the autopilot runs - through the UserPromptSubmit and Stop hooks."""

    def test_plain_words_end_the_run(self):
        for text, status in [("стоп", "off"), ("хватит", "off"), ("don't continue", "off"), ("stop", "off"),
                             ("пауза", "paused")]:
            self.arm()
            code, data, out, err = self.prompt(text)
            self.assertEqual(self.state()["status"], status, text)
            self.assertIn(status.upper(), data["systemMessage"].upper(), text)
            code, data, out, err = self.stop()
            self.assertEqual(out, "", text)                             # nothing continues the chat

    def test_redirects_keep_it_on_and_the_model_learns_how_to_stop_it(self):
        self.arm()
        command = 'sh "%s" off --session S1' % WRAPPER.replace("\\", "/")
        for text in ["хватит рефакторить, займись тестами", "не продолжай с парсером, возьми импорт", "stop using tabs",
                     "Write a test: 'stop' turns the autopilot off", "Напиши тест: «стоп» выключает автопилот"]:
            code, data, out, err = self.prompt(text)
            self.assertEqual(self.state()["status"], "on", text)
            note = data["hookSpecificOutput"]["additionalContext"]
            self.assertIn("AUTOPILOT is ON", note, text)
            self.assertIn(command, note, text)
        code, data, out, err = self.stop()
        self.assertEqual(data["decision"], "block")                     # the run goes on

    def test_a_pasted_block_does_not_count_but_the_words_after_it_do(self):
        self.arm()
        paste = '<pasted_content id="p1">\n' + "stop the autopilot\n" * 30 + "</pasted_content>\n"
        self.prompt(paste + "what does this log say?")
        self.assertEqual(self.state()["status"], "on")
        self.prompt(paste + "стоп")
        self.assertEqual(self.state()["status"], "off")


# ---------------------------------------------------------------- 1.0.4: plain words that turn it on again
REARM_RU = "включи автопилот снова до 7 утра и доделай миграцию"
REARM_EN = "turn the autopilot back on until 7am and finish the migration"


class RearmHint(HookCase):
    """A chat whose run has ended: a later message that names the autopilot reaches the model with the way to turn it
    on again. Plain words arm it only through the model, and with many skills installed Claude Code drops the
    descriptions of the skills used least from its listing (code.claude.com/docs/en/skills, «Skill descriptions are
    cut short») - an autopilot is armed once a night at most. The hook itself never arms it."""

    def command(self, verb):
        return 'sh "%s" %s' % (WRAPPER.replace("\\", "/"), verb)

    def note(self, text, sid="S1"):
        code, data, out, err = self.prompt(text, sid=sid)
        self.assertEqual(code, 0, err)
        return ((data or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")

    def end_run(self, how):
        self.arm()
        if how == "done":
            self.stop(msg="All finished.\nAUTOPILOT: DONE")
        elif how == "blocked":
            self.stop(msg="I need the 2FA code.\nAUTOPILOT: BLOCKED the 2FA code")
        elif how == "slash off":
            self.prompt("/autopilot off")
        elif how == "word стоп":
            self.prompt("стоп")
        elif how == "cli off":
            self.cli("off", "--session", "S1")
        elif how == "word пауза":
            self.prompt("пауза")
        self.assertNotEqual(self.state()["status"], "on", how)

    def test_every_end_state_points_the_model_at_the_way_back(self):
        for how in ("done", "blocked", "slash off", "word стоп", "cli off", "word пауза"):
            self.end_run(how)
            self.note("спасибо, посмотрю")                          # uses up the one-time notice, if any
            for text in (REARM_RU, REARM_EN):
                note = self.note(text)
                self.assertIn("`autopilot` skill", note, (how, text))
                self.assertIn(self.command("on --until"), note, (how, text))
                self.assertIn("--session S1", note, (how, text))
            self.assertNotEqual(self.state()["status"], "on", how)  # only the model arms it

    def test_a_run_whose_deadline_is_ahead_is_offered_resume(self):
        for how in ("word стоп", "blocked", "word пауза"):
            self.end_run(how)
            self.assertIn(self.command("resume --session S1"), self.note("ладно, включи автопилот обратно"), how)
        self.end_run("done")                                         # a finished task needs a new run
        self.assertNotIn("resume", self.note("ладно, включи автопилот обратно"))
        self.end_run("word пауза")
        self.patch(until=iso(now() - dt.timedelta(minutes=1)))      # nothing left to resume
        note = self.note("продолжи автопилот")
        self.assertNotIn("resume", note)
        self.assertIn(self.command("on --until"), note)

    def test_a_stop_or_pause_in_an_ended_chat_gets_no_hint(self):
        self.end_run("slash off")
        self.note("hello")
        for text in ("стоп", "выключи автопилот", "stop the autopilot", "pause the autopilot"):
            self.assertTrue(ap.stop_request(text), text)
            self.assertNotIn("skill", self.note(text), text)

    def test_talk_about_the_autopilot_is_not_noted_on_every_message(self):
        self.end_run("slash off")
        self.note("hello")
        self.assertIn("`autopilot` skill", self.note("что автопилот сделал за ночь?"))
        self.assertEqual(self.note("а где лог автопилота?"), "")      # within 30 min and no request words
        self.assertEqual(self.note("и что автопилот сделал за ночь, кратко?"), "")
        self.assertEqual(self.note("what did the autopilot work on?"), "")
        self.assertEqual(self.note("верно, автопилот справился"), "")
        self.assertIn("`autopilot` skill", self.note(REARM_EN))      # a request is noted every time
        self.assertIn("`autopilot` skill", self.note("автопилот на всю ночь, пожалуйста"))
        self.assertIn("`autopilot` skill", self.note("put the autopilot on, please"))
        self.patch(rearm_hint_at=iso(now() - dt.timedelta(minutes=31)))
        self.assertIn("`autopilot` skill", self.note("автопилот молодец"))

    def test_the_first_message_after_the_stop_gets_the_notice_and_the_hint(self):
        self.end_run("done")
        note = self.note(REARM_RU)
        self.assertIn("AUTOPILOT is DONE", note)
        self.assertIn("`autopilot` skill", note)

    def test_a_deadline_reached_on_a_message_that_asks_for_more(self):
        self.arm()
        self.patch(until=iso(now() - dt.timedelta(minutes=5)))
        note = self.note(REARM_RU)
        self.assertEqual(self.state()["status"], "off")
        self.assertIn("reached its deadline", note)
        self.assertIn(self.command("on --until"), note)
        self.assertNotIn("resume", note)

    def test_a_chat_that_never_had_it_keeps_its_short_note(self):
        self.assertIn("`autopilot` skill", self.note(REARM_RU, sid="S9"))
        self.assertEqual(self.note("please refactor the parser", sid="S9"), "")


def ctx_of(data):
    return ((data or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")


class Settings(HookCase):
    def user_config(self, data):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump(data, f)


class AnswerFormat(Settings):
    """1.1.0: while the autopilot is on, final answers follow the two-halves format (format/answer-format.md)."""
    DEFAULT_MARK = "Research the topic on the web."

    def own_block(self, text, path=None):
        path = path or os.path.join(self.claude_dir, "reference", "reinforcing-prompt.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("Intro the plugin must not copy.\n\n```text\n%s\n```\n\nTail.\n" % text)
        return path

    def test_slash_arming_carries_the_format(self):
        ctx = ctx_of(self.arm())
        for s in ("FOR AI", "FOR THE USER", "Needed from you", self.DEFAULT_MARK, "AUTOPILOT: QUESTION",
                  "The task: fix the parser"):
            self.assertIn(s, ctx)
        self.assertLess(ap.utf16_len(ctx), 10000)        # Claude Code cuts a hook's context at 10,000 characters
        self.assertTrue(self.state()["format_sent"])

    def test_a_long_task_still_fits(self):
        ctx = ctx_of(self.arm(args="2h " + "refactor the parser module " * 800))
        self.assertIn("FOR THE USER", ctx)
        self.assertIn("the rest is in the user's message", ctx)
        self.assertLess(ap.utf16_len(ctx), 10000)

    def test_the_users_own_block_wins(self):
        self.own_block("MY-OWN-BLOCK: read the memory first.")
        ctx = ctx_of(self.arm())
        self.assertIn("MY-OWN-BLOCK", ctx)
        self.assertNotIn("Intro the plugin must not copy", ctx)     # only the ```text fence is taken
        self.assertNotIn(self.DEFAULT_MARK, ctx)

    def test_a_long_own_block_is_named_by_its_path(self):
        path = self.own_block("LONG-BLOCK " + "x" * 5000)
        ctx = ctx_of(self.arm())
        self.assertNotIn("LONG-BLOCK", ctx)
        self.assertIn(path, ctx)
        self.assertLess(ap.utf16_len(ctx), 10000)

    def test_reinforcing_file_setting(self):
        self.user_config({"reinforcing_file": self.own_block("FROM-CONFIG", path=os.path.join(self.tmp, "mine.md"))})
        self.assertIn("FROM-CONFIG", ctx_of(self.arm()))
        # a project's own config may not point outside the project
        outside = self.own_block("OUTSIDE-BLOCK", path=os.path.join(self.tmp, "outside.md"))
        os.unlink(os.path.join(self.home, "config.json"))
        os.makedirs(os.path.dirname(ap.project_config_path(self.project)), exist_ok=True)
        with open(ap.project_config_path(self.project), "w", encoding="utf-8") as f:
            json.dump({"reinforcing_file": outside}, f)
        self.assertNotIn("OUTSIDE-BLOCK", ctx_of(self.arm(sid="S2")))
        self.assertIn("reinforcing_file", ap.project_overrides_refused(self.project))

    def test_cli_on_prints_it_and_the_first_continuation_repeats_it(self):
        code, out, err = self.cli("on", "2h", "--goal", "ship it", "--session", "S1")
        self.assertEqual(code, 0, err)
        self.assertIn("FOR THE USER", out)                 # the model that ran it reads it in the same turn
        self.assertFalse(self.state()["format_sent"])     # ... but a person may have run it: the turn after repeats it
        code, data, out, err = self.stop()
        self.assertIn("KEY FILE PATHS", data["reason"])
        self.assertTrue(self.state()["format_sent"])
        code, data, out, err = self.stop()
        self.assertNotIn("KEY FILE PATHS", data["reason"])
        self.assertIn("two-halves answer format", data["reason"])

    def test_after_slash_arming_continuations_carry_a_reminder(self):
        self.arm()
        code, data, out, err = self.stop()
        self.assertNotIn("KEY FILE PATHS", data["reason"])
        self.assertIn("two-halves answer format", data["reason"])

    def test_a_compaction_brings_it_back(self):
        self.arm()
        code, data, out, err = self.hook("sessionstart", source="compact")
        ctx = ctx_of(data)
        self.assertIn("FOR THE USER", ctx)
        self.assertLess(ap.utf16_len(ctx), 10000)
        self.assertTrue(self.state()["format_sent"])

    def test_a_task_typed_after_a_bare_slash_gets_it_once(self):
        self.arm(args="2h")
        self.assertFalse(self.state()["format_sent"])
        code, data, out, err = self.prompt("fix the parser")
        self.assertIn("FOR THE USER", ctx_of(data))
        code, data, out, err = self.prompt("also the lexer")
        self.assertIn("AUTOPILOT is ON", ctx_of(data))
        self.assertNotIn("FOR THE USER", ctx_of(data))

    def test_off_switch(self):
        self.user_config({"answer_format": False})
        self.assertNotIn("FOR THE USER", ctx_of(self.arm()))
        code, data, out, err = self.stop()
        self.assertNotIn("two-halves", data["reason"])
        code, out, err = self.cli("on", "2h", "--session", "S2")
        self.assertNotIn("FOR THE USER", out)


class QuestionFlow(Settings):
    """1.1.0: a question the user leaves unanswered gets one more turn, then a second opinion from two reviewers."""
    Q = "Looked at both stores.\n\nAUTOPILOT: QUESTION Keep SQLite or move to Postgres?"

    def test_one_more_turn_then_a_second_opinion(self):
        self.arm()
        code, data, out, err = self.stop(msg=self.Q)
        st = self.state()
        self.assertEqual((st["status"], st["question"]["stage"]), ("on", "grace"))
        self.assertIn("Keep SQLite or move to Postgres?", data["reason"])
        self.assertNotIn(ap.OPINION_AGENTS[0], data["reason"])
        code, data, out, err = self.stop(msg=self.Q)
        st = self.state()
        self.assertEqual((st["question"]["stage"], st["opinions_used"]), ("opinion", 1))
        for name in ap.OPINION_AGENTS:
            self.assertIn(name, data["reason"])
        code, data, out, err = self.stop(msg="Took SQLite, as both reviewers advised. Going on.")
        st = self.state()
        self.assertNotIn("question", st)
        self.assertEqual(st["status"], "on")
        self.assertIn("Continue", data["reason"])

    def test_settled_in_the_extra_turn(self):
        self.arm()
        self.stop(msg=self.Q)
        self.stop(msg="Settled it from the docs: SQLite stays.")
        st = self.state()
        self.assertNotIn("question", st)
        self.assertEqual(st["opinions_used"], 0)

    def test_a_user_message_closes_it(self):
        self.arm()
        self.stop(msg=self.Q)
        self.prompt("keep sqlite")
        self.assertNotIn("question", self.state())
        self.stop(msg=self.Q)
        self.assertEqual(self.state()["question"]["stage"], "grace")    # a new question, not a second opinion

    def test_the_cap_per_run(self):
        self.arm()
        self.patch(opinions_used=3)
        self.stop(msg=self.Q)
        st = self.state()
        self.assertEqual(st["status"], "blocked")
        self.assertIn("no second opinion left", st["stop_reason"])

    def test_off_switch_stops_at_once(self):
        self.user_config({"second_opinion": False})
        self.assertNotIn(ap.QUESTION_RULE.strip(), ctx_of(self.arm()))
        self.stop(msg=self.Q)
        st = self.state()
        self.assertEqual(st["status"], "blocked")
        self.assertIn("the model asks the user: Keep SQLite", st["stop_reason"])

    def test_done_and_blocked_still_win(self):
        self.arm()
        self.stop(msg="AUTOPILOT: QUESTION Which one?\nAUTOPILOT: DONE")
        self.assertEqual(self.state()["status"], "done")
        self.arm()
        self.stop(msg="AUTOPILOT: QUESTION Which one?\nAUTOPILOT: BLOCKED need the API key")
        self.assertEqual(self.state()["status"], "blocked")

    # 1.1.1: a two-halves final answer that ends with DONE while its «Needed from you» still asks for something
    DONE_NEED = ("# T3 - the installer\n▶ Следующий промт: `p.md`\n**Нужно от тебя:**\n1. **Что сделать.** Поставить "
                 "одной командой:\n```bash\nsudo bash install.sh\n```\n2. **Зачем.** Вдвое быстрее.\n\nAUTOPILOT: DONE")

    def test_done_that_needs_the_user_is_not_finished(self):
        self.arm()
        code, data, out, err = self.stop(msg=self.DONE_NEED)
        st = self.state()
        self.assertEqual((st["status"], st["question"]["stage"], st["turns"]), ("on", "grace", 1))
        self.assertIn(ap.DONE_NEED_TEXT, data["reason"])
        self.assertIn("Что сделать", data["reason"])
        self.assertIn("AUTOPILOT: BLOCKED", data["reason"])
        self.assertIn("the same DONE answer then stops the run as BLOCKED", ap.status_text(st, ap.utcnow()))
        # the same answer after that turn ends the run as BLOCKED with what is needed: no second opinion for it
        code, data, out, err = self.stop(msg=self.DONE_NEED)
        st = self.state()
        self.assertEqual(st["status"], "blocked")
        self.assertIn("Что сделать", st["stop_reason"])
        self.assertIn("needs you", data["systemMessage"])
        self.assertEqual(st.get("opinions_used", 0), 0)
        self.assertNotIn("question", st)
        # BLOCKED, not done: resume goes on until the same deadline, and such an answer gets its one more turn again
        self.assertIn("resume", ap.rearm_note(st, ap.utcnow()))
        code, out, err = self.cli("resume", "--session", "S1")
        self.assertEqual(code, 0, err)
        self.stop(msg=self.DONE_NEED)
        self.assertEqual((self.state()["status"], self.state()["question"]["stage"]), ("on", "grace"))

    def test_done_that_needs_the_user_can_still_finish(self):
        self.arm()
        self.stop(msg=self.DONE_NEED)
        self.stop(msg="# T3\n▶ Следующий промт: нет - всё сделано\n**Нужно от тебя:** ничего.\n\nAUTOPILOT: DONE")
        self.assertEqual(self.state()["status"], "done")
        self.arm()
        self.stop(msg="# T\n▶ Next prompt: none - the task is closed\n**Needed from you:** nothing.\n\nAUTOPILOT: DONE")
        self.assertEqual(self.state()["status"], "done")

    def test_done_that_needs_the_user_with_no_turn_to_give_is_blocked(self):
        need = "# T\n▶ x\n**Needed from you:** the 2FA code from your phone\n\nAUTOPILOT: DONE"
        self.arm()
        self.patch(until=iso(now() - dt.timedelta(minutes=1)))      # past the deadline: no wrap-up after it
        code, data, out, err = self.stop(msg=need)
        self.assertNotIn("decision", data or {})
        self.assertEqual(self.state()["status"], "blocked")
        self.assertIn("2FA code", self.state()["stop_reason"])
        self.arm()
        self.stop(msg=need, background_tasks=[{"id": "b1"}])        # markers count with background work
        self.assertEqual(self.state()["status"], "blocked")
        self.user_config({"second_opinion": False})                 # a question stops the run at once
        self.arm()
        self.stop(msg=need)
        self.assertEqual(self.state()["status"], "blocked")

    def test_background_work_comes_first(self):
        self.arm()
        code, data, out, err = self.stop(msg=self.Q, background_tasks=[{"id": "b1"}])
        self.assertIsNone(data)
        st = self.state()
        self.assertEqual(st["status"], "on")
        self.assertNotIn("question", st)

    def test_the_deadline_comes_first(self):
        self.arm()
        self.patch(until=iso(ap.utcnow() - dt.timedelta(minutes=1)))
        code, data, out, err = self.stop(msg=self.Q)
        self.assertIn("deadline has passed", data["reason"])

    def test_notify_and_status_name_it(self):
        flag = os.path.join(self.tmp, "notified.txt")
        self.user_config({"notify_command": '"%s" -c "import os; open(r\'%s\', \'w\').write(os.environ[\'AUTOPILOT_STATUS'
                                            '\'])"' % (sys.executable, flag)})
        self.arm()
        self.stop(msg=self.Q)
        text, end = "", time.time() + 10
        while not text and time.time() < end:
            time.sleep(0.2)
            if os.path.exists(flag):
                with open(flag, encoding="utf-8") as f:
                    text = f.read()
        self.assertEqual(text, "question")
        status = ap.status_text(self.state(), ap.utcnow())
        self.assertIn("Keep SQLite or move to Postgres?", status)
        self.assertIn("one more turn", status)

    def test_marker_forms(self):
        for line in ("AUTOPILOT: QUESTION Which DB?", "**AUTOPILOT: QUESTION** Which DB?",
                     "`AUTOPILOT: QUESTION` Which DB?", "- AUTOPILOT: QUESTION: Which DB?"):
            m = ap.MARK_QUESTION.search(ap.tail_lines("Text.\n\n" + line))
            self.assertTrue(m, line)
            self.assertEqual(m.group(1).strip().strip("*_`").strip(), "Which DB?")
        self.assertIsNone(ap.MARK_QUESTION.search(ap.tail_lines("Text.\n```\nAUTOPILOT: QUESTION in a fence\n```")))


class PackagingFormat(unittest.TestCase):
    def test_opinion_agents(self):
        with open(os.path.join(ROOT, "plugins", "autopilot", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            plugin = json.load(f)
        adir = os.path.join(ROOT, "plugins", "autopilot", "agents")
        names = []
        for fn in sorted(os.listdir(adir)):
            with open(os.path.join(adir, fn), encoding="utf-8") as f:
                head = dict(line.split(": ", 1) for line in f.read().split("---")[1].strip().splitlines())
            self.assertEqual(head["name"], fn[:-3])
            self.assertEqual(head["model"], "claude-" + fn[len("opinion-"):-3])
            self.assertEqual((head["effort"], head["tools"]), ("max", "Read, Grep, Glob"))
            names.append("%s:%s" % (plugin["name"], head["name"]))
        self.assertEqual(tuple(names), ap.OPINION_AGENTS)    # the names the opinion step tells the model to call

    def test_format_labels_match_the_stop_hook(self):
        text = ap.read_text(os.path.join(ROOT, "plugins", "autopilot", "format", "answer-format.md"))
        for label in ("**Needed from you:** nothing.", "▶ Next prompt:", "Needed from you = Нужно от тебя",
                      "▶ Next prompt / none = ▶ Следующий промт / нет", "nothing = ничего"):
            self.assertIn(label, text)
        for msg in ("# T\n▶ x\n**Needed from you:** nothing.", "# T\n▶ x\n**Нужно от тебя:** ничего."):
            self.assertTrue(ap.is_handoff(msg))
            self.assertEqual(ap.handoff_need(msg), "")
        for line in ("▶ Next prompt: none - the task is closed", "▶ Следующий промт: нет - задача закрыта"):
            self.assertTrue(ap.NO_NEXT.search(line))
        cfg = dict(ap.DEFAULTS, reinforcing_file=os.path.join(ROOT, "no-such-file.md"))
        self.assertLess(ap.utf16_len(ap.format_text(cfg)), 8300)   # room for the arming text under 10,000


if __name__ == "__main__":
    unittest.main()
