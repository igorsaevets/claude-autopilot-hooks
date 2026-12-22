# Claude Code 自动驾驶（Autopilot）：你睡觉时 Claude 继续工作

[![CI](https://github.com/igorsaevets/claude-autopilot-hooks/actions/workflows/ci.yml/badge.svg)](https://github.com/igorsaevets/claude-autopilot-hooks/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-d97757.svg)](#安装)
[![Python 3.9+, no dependencies](https://img.shields.io/badge/python-3.9%2B%20%C2%B7%20no%20dependencies-brightgreen.svg)](#安装)

[English](README.md) · [Русский](README.ru.md) · **简体中文**

**痛点。** Claude 订阅的额度按时钟刷新：会话限额每五小时重置一次，每周限额每周重置一次，重置前没用完的额度不会留到下一个周期（[Claude 用量限制说明](https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work)）。夜里额度闲置，项目的待办清单（backlog）却在等人输入“继续”。**价值。** 你已经付费的订阅在你睡觉时变成完成的工作，早上只需读一份总结，不必盯着每一条回复。**方案。** 输入 `/autopilot until 7am`，然后去睡觉。插件会让这个对话一直工作：每次停下都自动发送下一条“继续，自己做决定”，让任务挺过上下文压缩，等待用量限制重置和 API 错误恢复，到 7:00、工作完成或真正需要你时才停下。

<div itemscope itemtype="https://schema.org/SoftwareApplication">

<span itemprop="description"><strong itemprop="name">Autopilot for Claude Code</strong>（Claude Code 自动驾驶插件）是 Anthropic 的 Claude Code 的一个免费开源插件：它让一个对话在无人值守的情况下持续工作，直到你在该对话中设定的截止时间。它由六个 Claude Code hook（钩子）和一个只用 Python 标准库的文件组成，在你的电脑上运行（<span itemprop="operatingSystem">Windows、macOS 和 Linux</span>），不向网络发送任何数据。</span>许可证：<a itemprop="license" href="https://github.com/igorsaevets/claude-autopilot-hooks/blob/main/LICENSE">MIT</a>。

</div>

```text
/autopilot until 7am 按顺序完成 BACKLOG.md 里的任务；自己做决定，不用等我
```

截止时间请用英文或数字书写（`until 7am`、`7:00`、`3h`）；任务本身可以用中文写。中文时间说法（如“到早上7点”）目前还无法识别，见[限制](#限制)。

所有设置都只属于设置它的那个对话。同一个项目里的两个对话可以有不同的截止时间，也可以一个开着自动驾驶、一个不开，互不影响。

## 安装

在 Claude Code 中：

```text
/plugin marketplace add igorsaevets/claude-autopilot-hooks
/plugin install autopilot@claude-autopilot-hooks
```

Claude Code 2.1.275 及以上版本可以一行完成：

```text
/plugin install autopilot --marketplace igorsaevets/claude-autopilot-hooks
```

或者在终端中：

```bash
claude plugin marketplace add igorsaevets/claude-autopilot-hooks
claude plugin install autopilot@claude-autopilot-hooks
```

安装结果会显示插件是否已经生效；如果提示需要，运行 `/reload-plugins`。然后检查配置：

```bash
autopilot doctor
```

在对话的 Bash 工具中运行（也可以让 Claude 代劳：“run autopilot doctor”）。最后会输出 `VERDICT: OK`，或者列出需要修复的问题。

**环境要求**

- 支持插件的 Claude Code；已在 Claude Code 2.1.335（2026 年 12 月）上测试。从 2.1.345 起 Claude Code 会把模型真实的上下文窗口大小告诉插件；更早的版本上插件按 200K 计算。等待用量限制和错误恢复依赖 `StopFailure` hook，它在交互式会话中生效。只适用于 Claude Code：claude.ai 和 Cowork 不会安装带有 `bin/` 文件夹的插件。
- `PATH` 中有 Python 3.9 或更高版本（`python3`、`python` 或 `py -3`）。不需要安装任何包。要指定解释器，请设置 `AUTOPILOT_PYTHON=/path/to/python`。
- Windows：需要 Git for Windows，Claude Code 用它运行 hook。在 Windows 上使用 `Asia/Shanghai`、`PT` 这样的时区名称还需要 `pip install tzdata`；UTC 偏移（`11:00 UTC+8`）不需要。

## 使用方法

| 输入 | 效果 |
|---|---|
| `/autopilot until 11am` | 在当前对话中开启自动驾驶，直到本地时间 11:00。这条命令不会发给模型；接着发送任务即可。 |
| `/autopilot 3h 修复不稳定的测试` | 开启 3 小时，并立即开始这个任务。 |
| `/autopilot tomorrow 9am -- 重构解析器` | `--` 把截止时间和任务分开。 |
| `/autopilot forever` | 一直运行到被停止，最长 24 小时（`forever_hours`）。 |
| `/autopilot status` | 截止时间、已用的继续次数、正在做什么、为什么停止。 |
| `/autopilot pause` / `resume` | 暂停继续，之后按原来的截止时间接着工作。消息里写 “pause” 或 “pause the autopilot” 也会暂停。 |
| `/autopilot off` | 在当前对话中关闭自动驾驶。提出这个请求的消息（例如 “stop” 或 “stop the autopilot”）效果相同。 |
| `/autopilot help` | 显示用法，不会开启任何东西。 |

能识别的截止时间：`11:00`、`23:30`、`11am`、`11 pm`、`noon`、`tomorrow 9am`、`3h`、`90m`、`2h30m`、`for 2 hours`、`in 45 minutes`，完整的 ISO 时间（如 `2026-12-17T11:00+08:00`），带偏移的时间（`11:00 UTC+8`、`09:00 +08:00`）或带时区的时间（`11:00 Asia/Shanghai`、`11am PT`），以及俄语写法。单独一个数字表示钟点：`/autopilot 11` 表示到 11:00。如果数字后面跟着任务，这个数字会被当作任务的一部分，所以这时请写 `until 11` 或 `11:00`。不存在的时间（如 `25:00`）或写错的时区、偏移（如 `11:00 UTC+25`）会报错，而不会变成任务的一部分。今天已经过去的时间表示明天。超过 30 天的截止时间会被拒绝。

也可以直接用自然语言告诉 Claude，例如 “keep working on this until 6 pm, I'm going out”（插件 skill 的触发词目前是英文和俄文）。Claude 会通过插件的 skill 用命令行开启自动驾驶：

```bash
autopilot on --until "18:00" --goal "完成导入器及其测试"
autopilot status
autopilot off
```

## 何时停止

- **截止时间。** 到截止时间后，它会再要一条最后的回复：把工作推进到安全的节点并做总结，然后自行关闭。用 `"wrapup": false` 可以关掉这条收尾回复。
- **模型表示已完成或卡住。** 以 `AUTOPILOT: DONE` 这一行结尾的回复会结束运行。以 `AUTOPILOT: BLOCKED <需要什么>` 结尾的回复会让它停下，直到你回来。这些标记只在回复的最后几行、且不在代码块和 `>` 引用中时才算数，所以被引用的标记不会让它停止。模型自己无法决定的问题不会让运行立即停止；以 DONE 结尾、但“Needed from you”（需要你做的事）仍有请求的回复也一样：见[问题与第二意见](#问题与第二意见)。
- **没有进展。** 连续三个被继续的轮次都没有一次成功的工具调用（`no_progress_cap`）。
- **预算。** 每次开启最多 200 次继续（`max_turns`）。
- **队列已空**（队列模式，见下文）。
- **错误。** 遇到需要你处理的错误（身份验证、账单、模型不可用）时关闭。其他 API 错误会以逐渐增加的间隔重试，最多连续 4 次（`error_cap`）。用量限制会一直等到重置，最多 6 小时（`limit_poll_hours`）。如果因错误而放弃，你的下一条消息会重新开启它，除非这条消息要求关闭它。
- **你。** `/autopilot off`、`autopilot off`，或者一条提出这个请求的消息。只由停止用语组成的简短消息会结束运行：“stop”“enough”“don't continue”“that's enough for today”，以及俄文的 «стоп»、«хватит»、«не продолжай больше»。点名自动驾驶的请求也一样：“stop the autopilot”“Can you turn off the autopilot?”“quit the autopilot”。“pause” 或 “pause the autopilot” 会暂停它。改派任务（“stop using tabs”）、关于它的提问（“how do I stop the autopilot?”）、否定（“don't stop”）以及引号、`代码`、`>` 引用或粘贴块中的文字都不算。较长的消息只检查前 300 个字符。此外，自动驾驶开启时你发的每条消息都会附带一条给 Claude 的提示：回答之后对话会自动继续，并给出停止运行的命令。因此用其他说法或其他语言（包括中文）提出的停止请求，由 Claude 自己判断并执行。

自动驾驶开启时你发了消息，Claude 会先回答，之后自动驾驶继续，除非这条消息让它停止了。按 Esc 只会中断当前回复，不会关闭自动驾驶：对话会等你，你的下一条消息得到回答后运行会继续，除非那条消息要求停止。如果一个轮次结束时还有后台任务在运行（`run_in_background`、Monitor），它不会继续这个轮次；后台任务的通知会唤醒对话。此时标记、截止时间和继续次数上限照样生效；如果已过截止时间，自动驾驶会直接关闭，不再要收尾回复。

## 最终回复

你回来时读的是一段无人值守运行的结果，所以自动驾驶开启期间，最终回复（结束运行、或完成一个任务或队列提示词的那条回复）分为两半：一半给下一个 AI 会话（做了什么、如何验证、还有什么没做、下一个提示词的文件、关键路径），另一半用通俗的话给你（改了什么、结果在哪里、什么没做完、Claude 自己做了哪些决定、下一步是什么，以及一段可直接粘贴、用来启动下一步的文本块）。中间的进度回复保持简短。项目自己的 `CLAUDE.md`、规则或输出风格中更严格的格式优先。

这段可粘贴的文本块以“强化提示词”结尾：如果你有 `~/.claude/reference/reinforcing-prompt.md`（或在 `reinforcing_file` 中指定的文件），就使用其中的 `text` 代码块，否则使用插件自带的英文和俄文版本。格式在开启时发送，每次压缩后再发送一次，并在每条继续消息中以一行提醒出现。`"answer_format": false` 可以关闭它。

## 问题与第二意见

当 Claude 遇到无法根据代码、文档或任务自行决定的问题时，它会以 `AUTOPILOT: QUESTION <问题>` 这一行结束回复。如果最终回复中的“Needed from you”（需要你做的事）提出了请求，也按同样方式处理，即使它以 `AUTOPILOT: DONE` 结尾。运行不会停止：

1. **再多一个轮次。** Claude 先做不依赖答案的工作，以防你回来。你发来的任何消息都会关闭这个问题。只有你才能完成的事（密码、两步验证、付款、签名、不可逆的操作）会以 `BLOCKED` 结束运行。
2. **第二意见。** 如果这一轮之后问题仍未解决，它会交给插件自带的两个评审子代理：`autopilot:opinion-opus-4-6` 和 `autopilot:opinion-opus-4-7`（Claude Opus 4.6 和 4.7，最高推理强度）。它们读取项目文件，不能做任何修改，并各自独立作答。
3. **Claude 做出决定**：任何一位评审认为不安全或不可逆的步骤都不会执行；它会在最终回复的“Decided on my own”（自己做的决定）中写明决定和两份结论，然后继续工作。

以 DONE 结尾、但“Needed from you”仍有请求的回复只会多得到这一个轮次，不会请求第二意见：之后同样的回复会以 `BLOCKED` 结束运行，并把需要你做的事记为原因。截止时间之后、后台工作仍在运行时，或设置了 `"second_opinion": false` 时，这样的回复会立即以同样方式结束运行。此时 `autopilot status`、`notify_command` 和重新开启的提示都会说明运行在等你，而不是已经完成；你完成自己那部分后，`resume` 会让它继续运行到同一个截止时间。

每次开启最多 3 次第二意见（`opinion_max`）；超过之后，问题会停止运行。如果你的账户无法使用某位评审的模型（`availableModels` 列表限制，或提供商没有 Opus 4.6 或 4.7），该评审会被跳过，Claude 根据已有的回答做决定。`"second_opinion": false` 让问题立即停止运行，与 1.1.0 之前相同。每个问题还会以状态 `question` 运行 `notify_command`。

## 工作原理

六个 hook。在从未开启过自动驾驶的对话里，它们什么都不做，只有一个例外：消息里出现 autopilot 一词（或俄文 автопилот）时，模型会收到一行说明，告诉它这里没有开启自动驾驶。在一次运行已经结束的对话里（完成、受阻、关闭、暂停），出现这个词的消息会告诉模型如何重新开启：这个对话的确切命令，旧截止时间未到时还有 `resume`。hook 自己从不开启自动驾驶，遇到停止或暂停请求时不发说明；在一直谈论自动驾驶的对话里，说明隔 30 分钟才会再出现，消息要求运行时（"again"、"until 7"、«снова»）则立即出现。

| Hook | 自动驾驶开启时的作用 |
|---|---|
| `Stop` | 决定这个轮次能否结束。如果不能，就发送继续消息：截止时间、剩余时间、任务或队列中的提示词，以及规则（“不要等待回答，自己决定；完成时以 AUTOPILOT: DONE 结尾”）。遇到问题时先多给一个轮次，然后进入第二意见步骤。 |
| `PreCompact` | 让自动压缩在轮次之间进行，轮次进行中则推迟，但绝不超过 `ceiling_tokens`（460K）或模型窗口的 80%。出错后的恢复性压缩会立即执行（见[限制](#限制)），空闲 50 分钟后的压缩也会执行。它还会要求摘要保留自动驾驶的状态。 |
| `SessionStart` | 在压缩或 `--resume` 之后，提醒模型自动驾驶仍在运行、正在做什么，以及回复格式。如果已经关闭，也会明确说明，避免摘要里残留的“开启”被当真。 |
| `StopFailure` | 等过失败的轮次（API 错误或用量限制），然后唤醒对话继续。 |
| `UserPromptSubmit` | 处理 `/autopilot ...` 命令，不消耗模型 token；留意你消息中 “stop”“stop the autopilot”“pause” 这样的请求；自动驾驶开启时告诉 Claude 如何停止它。 |
| `Notification` | 当 Claude 停在权限对话框前等待时，把运行标记为停滞（STALLED），并执行你的 `notify_command`。 |

状态保存在 `~/.claude/autopilot/`（或 `$CLAUDE_CONFIG_DIR/autopilot/`、`$AUTOPILOT_HOME`）：每个对话在 `sessions/` 下有一个 JSON 文件，在 `logs/` 下有一个日志。结束的对话 14 天后清理。插件本身不向网络发送任何内容；你设置的 `notify_command`（例如 webhook）会发送你在其中写的内容。

## 上下文压缩

Claude Code 会在上下文快满时自行压缩（compact）。插件只是把这个时刻挪到轮次结束时，并设有硬上限。你不需要改任何设置。有两个设置值得了解：

- 在 1M 上下文的模型上，Claude Code 自己选择压缩时机。如果希望更早压缩，可以在 `~/.claude/settings.json` 中设置 [`autoCompactWindow`](https://code.claude.com/docs/en/settings-reference)，例如 `"autoCompactWindow": 250000`。插件仍会先让进行中的轮次完成。插件在这类模型上的上限是 460K（`ceiling_tokens`），所以在一个很长的轮次里被推迟的压缩，可能比 Claude Code 自己的压缩点（默认约 367K）晚很多；如果你在意这一点，请调低 `ceiling_tokens`。
- 在插件配置中设置 `"compact_gate": false`，或使用 `autopilot on --no-compact-gate`，就把时机完全交给 Claude Code。

## 权限

自动驾驶无法替你回答权限对话框。运行中一旦弹出权限对话框，就会停下等你回来：`autopilot status` 会显示 STALLED，`notify_command` 可以通知你。离开前，请用[权限规则](https://code.claude.com/docs/en/permissions)或适合任务的权限模式，预先允许任务需要的操作。

## 队列模式

没有给出任务时，自动驾驶会寻找队列：项目文件夹或该对话的记忆文件夹中的 `NOW.md`，其中包含 `## NEXT` 块：

```markdown
## NEXT
Status: READY
Prompt: `prompts/next-task.md`
```

当一个轮次结束且 `NEXT` 为 `READY` 时，它会发送那个提示词并记录下来：这个对话不会把同一个提示词开始两次，而且一个对话正在处理某个提示词时，另一个对话不会接手它。对话的认领在它的自动驾驶关闭时失效，所以仍停在 `READY` 的提示词之后可能被再次发送。模型工作时把该块标记为 `TAKEN`，完成后把下一个提示词写成 `READY`，没有剩余任务时写 `Status: NONE`，运行随之结束。可以用 `autopilot on --queue path/to/QUEUE.md` 或配置中的 `"queue": "path"` 指定其他文件。格式与 [long-project-handoff](https://github.com/igorsaevets/long-project-handoff) 插件一致。

随项目一起来的队列（项目的 `NOW.md`，或项目 `.claude/autopilot.json` 中指定的队列）只能指向项目内部的提示词文件：克隆下来的仓库不应该让模型去读你电脑上其他位置的文件。指向项目外的提示词会让自动驾驶关闭，并说明原因。该对话记忆文件夹中的 `NOW.md`、你自己配置中的队列以及 `--queue` 可以指向任何文件。

## 配置

设置按以下顺序读取，后面的覆盖前面的：

1. 内置默认值；
2. `~/.claude/autopilot/config.json`，适用于这台机器上的所有对话；
3. `<project>/.claude/autopilot.json`，适用于单个项目；
4. 对话开启时附带的参数（`--max-turns`、`--queue`、`--no-compact-gate`）。

```json
{
  "default_hours": 4,
  "max_turns": 100,
  "continue_prefix": "Continue.",
  "notify_command": "notify-send \"Claude autopilot\" \"$AUTOPILOT_STATUS: $AUTOPILOT_REASON\""
}
```

| 键 | 默认值 | 含义 |
|---|---|---|
| `default_hours` | 8 | `/autopilot` 没有给出截止时间时的时长。 |
| `forever_hours` | 24 | “forever” / “until stopped” 的实际时长。 |
| `max_days` | 30 | 更远的截止时间会被拒绝。 |
| `max_turns` | 200 | 每次开启最多继续多少次。 |
| `no_progress_cap` | 3 | 连续多少个没有成功工具调用的继续轮次后停止。 |
| `compact_gate` | true | 把自动压缩推迟到轮次结束。 |
| `ceiling_tokens` | 460000 | ……但上下文绝不超过这个大小。 |
| `ceiling_ratio` | 0.8 | ……也不超过模型上下文窗口的这个比例。 |
| `assumed_window` | 200000 | Claude Code 报告真实窗口大小之前假定的窗口大小。 |
| `idle_minutes` | 50 | 对话空闲这么久后，可以随时压缩。 |
| `boundary_minutes` | 30 | 轮次结束后多长时间内的压缩仍算“在轮次之间”。 |
| `queue` | `"auto"` | 队列文件、`"auto"`（没有任务时寻找 `NOW.md`）或 `null`。 |
| `continue_prefix` | `""` | 每条继续消息的第一行。 |
| `append_file` | null | 附加到每条继续消息末尾的文件，用于你自己的常设指令。如果文件里有 `text` 代码块，则只使用该代码块。 |
| `wrapup` | true | 截止后发送一条收尾回复。 |
| `wrapup_minutes` | 15 | 截止前多久开始提醒模型时间快到了。 |
| `error_cap` | 4 | 连续等待的 API 错误次数上限。 |
| `limit_poll_hours` | 6 | 等待用量限制重置的最长时间。 |
| `max_wait_seconds` | 3300 | 单次最长等待（hook 自身的超时是 3600 秒）。 |
| `answer_format` | true | 最终回复分为两半并带强化提示词（[最终回复](#最终回复)）。 |
| `reinforcing_file` | null | 强化提示词所在的文件；如果文件里有 `text` 代码块，则只使用该代码块。默认：存在时使用 `~/.claude/reference/reinforcing-prompt.md`，否则使用插件自带的版本。 |
| `second_opinion` | true | 多给一个轮次后仍未解决的问题交给两个评审子代理（[问题与第二意见](#问题与第二意见)）。 |
| `opinion_max` | 3 | 每次开启最多几次第二意见；超过后问题会停止运行。 |
| `notify_command` | null | 自动驾驶停止或停滞、或模型提出问题时运行的 shell 命令。它会收到环境变量 `AUTOPILOT_STATUS`、`AUTOPILOT_REASON`、`AUTOPILOT_SESSION`、`AUTOPILOT_PROJECT`。只从 `~/.claude/autopilot/config.json` 读取。 |
| `keep_days` | 14 | 结束的对话文件在这么多天后删除。 |

类型不对的值（例如带引号的 `"false"` 或 `"7"`）会被忽略，改用默认值。`max_wait_seconds` 保持在 60 到 3300 之间，`keep_days` 至少为 1。

项目 `autopilot.json` 中的相对路径从项目文件夹算起。项目文件会随项目的每一次克隆一起分发，所以它不能运行命令，也不能读取项目以外的文件：在项目文件里，`notify_command` 会被忽略，`append_file`、`queue` 和 `reinforcing_file` 只有指向项目内部时才生效。这些请在 `~/.claude/autopilot/config.json` 中设置。`autopilot doctor` 会列出每个被忽略的键。这条规则针对插件自己的文件；项目的 `.claude/settings.json` 可以定义自己的 hook，Claude Code 只有在你信任该项目之后才会运行它们。

`notify_command` 示例。`AUTOPILOT_*` 的值是来自对话的文本（`BLOCKED` 的原因就是模型自己写的），所以要把它们当作数据传递，不要拼进代码里。macOS：`osascript -e 'on run argv' -e 'display notification (item 1 of argv) with title "Claude autopilot"' -e 'end run' "$AUTOPILOT_REASON"`。Linux：`notify-send "Claude autopilot" "$AUTOPILOT_REASON"`。Windows 上命令通过 `cmd.exe` 运行，它会把 `%AUTOPILOT_REASON%` 里的 `&` 当作第二条命令执行，所以请让 PowerShell 读取这个变量：`powershell -NoProfile -WindowStyle Hidden -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show($env:AUTOPILOT_REASON, 'Claude autopilot')"`。

## 与 /goal、/loop、Ralph Wiggum 和内置自动继续的区别

- [`/goal`](https://code.claude.com/docs/en/goal) 让 Claude 一直工作到某个条件满足为止；每个轮次结束后由模型检查条件。如果“完成”可以从对话本身判断，就用它。如果期限是一个钟点、工作来自提示词队列，或者希望压缩发生在轮次之间，就用自动驾驶。自动驾驶用普通代码做判断，不额外调用模型。同一个对话里只用其中一个：两者都会在轮次结束后让它继续，指令会混在一起。
- [`/loop`](https://code.claude.com/docs/en/commands) 按固定间隔重复执行一个提示词，例如每 5 分钟检查一次部署。自动驾驶则是一个轮次接一个轮次地推进同一项工作。
- [Ralph Loop](https://github.com/anthropics/claude-plugins-official/tree/main/plugins/ralph-loop)（`/ralph-loop`，在 Anthropic 官方插件市场中）把 Geoffrey Huntley 的 [Ralph Wiggum 技法](https://ghuntley.com/ralph/)做成了插件：`Stop` hook 在每个轮次结束后把同一个提示词重新发回，直到出现约定的完成短语或达到迭代上限。自动驾驶同样通过 `Stop` hook 继续，但它按钟点停止，发送的是继续消息或队列中的下一个提示词，而不是同一个提示词，并且还会安排压缩时机、等待错误恢复。
- 从 2.1.234 版起，通过 claude.ai 订阅登录的交互式 Claude Code 会话会自己等待用量限制重置，然后继续被打断的任务（[Wait for a usage limit to reset](https://code.claude.com/docs/en/interactive-mode#wait-for-a-usage-limit-to-reset)；设置项 `autoContinueAtUsageLimit`，默认开启；在你没有发消息的情况下自动继续三次后就会停止）。它只接续被限额打断的任务，不会在一次回复正常结束后继续。Claude Code 自身的重试处理的是请求内部短暂的网络错误。自动驾驶则在每次回复后继续，直到你的截止时间；轮次失败后，它也会自己等待并唤醒对话。两者等待同一个限额时，Claude Code 的继续消息会像你发的消息一样到达插件，自动驾驶自己的唤醒随之取消。在 Claude Code 不等待的情况下（`claude -p`、API 密钥、关闭了该设置、重置在 24 小时以后、它已自动继续三次），自动驾驶的等待就是唯一的等待。

## 常见问题

### 怎样让 Claude Code 在我睡觉时通宵工作？

安装插件，预先允许任务需要的工具（见[权限](#权限)），输入 `/autopilot until 7am <任务>`，然后让对话保持打开、电脑保持唤醒。对话会一轮接一轮地继续。到 7:00 时，它还有最后一轮，用来把工作推进到安全的节点并写总结，然后自动驾驶自行关闭。

### 怎样让 Claude Code 不再停下来问“要不要继续”？

自动驾驶开启时，它的 `Stop` hook 会给每个结束的轮次发送下一条继续消息：截止时间、剩余时间、任务和规则“不要提问，自己决定”。只有到截止时间、模型写出 `AUTOPILOT: DONE` 或 `AUTOPILOT: BLOCKED <需要什么>`、或连续三轮没有进展时，运行才会结束。

### 自动驾驶能挺过自动压缩（auto-compact）吗？

能。上下文满了时 Claude Code 照常压缩。插件把这个时刻挪到轮次结束时，压缩之后再告诉模型自动驾驶仍在运行、正在做什么。见[上下文压缩](#上下文压缩)。

### 五小时或每周用量限制用完了会怎样？

Claude Code 2.1.234 及以上版本本身就会等待 claude.ai 用量限制重置，并继续被打断的任务（默认开启）。自动驾驶也有自己的等待：它会从错误信息中读出重置时间（如果有的话），等待，然后唤醒对话继续。它最多等 6 小时（`limit_poll_hours`），而且绝不超过你的截止时间。如果限额要更晚才重置，自动驾驶会关闭，你的下一条消息会重新开启它。等待需要交互式会话。两者都开启时，Claude Code 的继续消息算作你的消息，自动驾驶不会再唤醒对话第二次；见[限制](#限制)。

### 每个对话可以有自己的截止时间吗？

可以。设置按对话（按 `session_id`）保存：一个对话里的 “until 11am” 永远不会影响另一个对话，即使它们在同一个项目里。

### 可以用中文写截止时间吗？

目前不行。截止时间只识别英文和俄文写法，请写 `until 7am`、`7:00`、`3h` 这样的形式；任务本身可以用中文。如果写成“到早上7点”，整行都会被当作任务，并使用默认截止时间（`default_hours`，8 小时）。

### 支持 Windows、macOS 和 Linux 吗？

支持。CI 在这三个系统上运行测试。在 Windows 上，Claude Code 通过 Git for Windows 运行 hook，所以需要安装它。

### 会把我的代码发送到别处吗？

不会。插件本身不进行任何网络调用；状态和日志都保存在 `~/.claude/autopilot/`。你配置的 `notify_command` 会执行你写进去的命令。Claude Code 本身照常与 Anthropic 通信。

### 要花多少钱？

插件免费（MIT 许可证）。每个被继续的轮次都是普通的 Claude Code 轮次，所以会计入你的 Claude 订阅额度或 API 账单。设置更近的截止时间或更小的 `max_turns` 可以限制用量。第二意见会运行两个最高推理强度的 Opus 子代理，比普通轮次更贵；`opinion_max` 限制每次开启最多几次，`"second_opinion": false` 可以关闭它。

### 让它无人值守运行安全吗？

它无法替你批准权限对话框：任何没有预先允许的操作都会让运行停下，直到你回来。硬性停止条件包括截止时间、每次开启 200 次继续、连续三轮没有进展，以及需要你处理的错误；“forever” 实际是 24 小时。hook 出错时不会阻塞：如果插件本身出了问题，对话的表现就像没有安装插件一样。

## 限制

- 对话必须保持打开：自动驾驶在 Claude Code 内部运行，不会启动新的会话。请让电脑保持唤醒，例如在 macOS 上用 `caffeinate`，在 Windows 上调整电源设置。
- 出错后的唤醒依赖 `StopFailure` hook。它在交互式会话中生效，在 `claude -p` 运行中不生效。
- 连续 8 次继续都没有工具调用后，Claude Code 就不再执行 Stop hook 的要求。“没有进展”检查会在那之前停止自动驾驶。
- 权限对话框会让运行停滞（见[权限](#权限)）。
- 截止时间只识别英文和俄文。任务可以用任何语言书写，但像“到早上7点”这样的截止时间不会被识别：整行都会成为任务，并使用默认截止时间（`default_hours`，8 小时）。插件自己只识别英文和俄文的停止说法（如 “stop”“stop the autopilot”）；其他语言的停止请求由 Claude 根据每条消息附带的提示自行执行（运行 `autopilot off`），这取决于模型的判断。`/autopilot off` 在任何情况下都有效。
- Claude Code 内置的用量限制等待和自动驾驶自己的等待会对同一个限额作出反应。Claude Code 的继续消息会作为一条消息到达插件，所以自动驾驶的唤醒会取消；这一点有测试覆盖，但还没有在真实的限额上验证过。如果重置时间在大约一小时以后，自动驾驶在那之前还会每 55 分钟唤醒一次对话，每次都会再次撞上限额。
- 插件无法区分你的消息和进入对话的其他提示：计划任务或 `/loop` 的触发、后台子代理的汇报、来自另一个会话的消息、Claude Code 在用量限制后的自动继续。它们都被当作你的消息：在因错误停止之后，它们会重新开启自动驾驶；其中要求关闭自动驾驶的那一条会把它关掉。
- Claude Code 不会说明一次压缩是不是在从上下文超限错误中恢复。插件通过对话记录里的错误来识别这种压缩；如果错误还没写进记录，插件可能推迟这次恢复，那个请求会失败，自动驾驶会像对待其他 API 错误一样等过去。

## 故障排查

- `autopilot doctor`：检查 Python、状态文件夹、时区和压缩设置。它还会提醒你 `settings.json` 中是否有其他自动驾驶 hook，它们会和本插件同时运行。
- `autopilot status`、`autopilot log -n 50`：这个对话的自动驾驶做了什么、为什么停止。
- `autopilot list`：所有开启了自动驾驶的对话；`autopilot list --all` 也包括已结束的。
- `~/.claude/autopilot/errors.log`：hook 故障。hook 出错时不会阻塞：对话的表现就像没有安装插件一样。
- 在 Claude Code 中运行 `/hooks` 可以看到插件的六个 hook。

## 更新

```bash
claude plugin marketplace update claude-autopilot-hooks
claude plugin update autopilot@claude-autopilot-hooks
```

然后重启 Claude Code 或运行 `/reload-plugins`：在此之前，已经打开的对话仍使用旧版本。变更内容见 [CHANGELOG.md](CHANGELOG.md)。

## 卸载

```text
/plugin uninstall autopilot@claude-autopilot-hooks
```

如果也想删除状态和日志，再删除 `~/.claude/autopilot/`。

## 开发

```bash
python -m unittest discover -s tests -v
claude plugin validate .
```

整个引擎是一个只用标准库的文件：`plugins/autopilot/scripts/autopilot.py`。CI 在 Linux、macOS 和 Windows 上用 Python 3.13 运行测试，并在 Linux 上用 Python 3.9 运行。

## 许可证

MIT
