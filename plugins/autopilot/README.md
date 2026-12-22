# autopilot

Keeps one Claude Code chat working on its own until a deadline you give it: `/autopilot until 11am fix the parser`.
After each reply it sends the next continuation. It lets compaction run at turn boundaries, waits out API errors and
usage limits, and stops on `AUTOPILOT: DONE`, `AUTOPILOT: BLOCKED`, at the deadline, or when you say stop. Each chat
keeps its own deadline and settings. Final answers come in two halves (one for the next AI session, one for you),
and a question nobody answers gets one more turn, then a second opinion from two reviewer agents.

Install in Claude Code 2.1.275 or later:

```text
/plugin install autopilot --marketplace igorsaevets/claude-autopilot-hooks
```

Needs Python 3.9+ (and Git for Windows on Windows). Full documentation, older Claude Code versions, configuration and
troubleshooting: https://github.com/igorsaevets/claude-autopilot-hooks
