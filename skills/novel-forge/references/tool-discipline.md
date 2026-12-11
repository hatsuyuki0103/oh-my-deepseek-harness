# 工具调用纪律（写长篇时最容易踩的坑）

> 本文件是 SKILL.md「前置检查 · 工具调用纪律」的详细版。目标：把「工具调用失败」从会话噪音里消掉——长篇动辄几百次工具调用，每次失败都在吃上下文与时间。
> 用法：开工前扫一遍 §1–§3；遇到工具报错先对照 §8 的对照表，不要连续重试同一种错法。

## 1. pwsh：每次必带 description + command

- 两个参数缺一个都是无效调用（长篇会话里最常见的两类 tool error 就是「缺 command」与「缺 description」）。
- `command` 是完整可执行命令，不是自然语言意图；`description` 一句话写清这条命令做什么（5–10 词）。
- 一条命令只做一件事；不要把三个不相关检查塞进一行。命令返回非 0 时先读错误再决定是否重试。

## 2. 中文正文不要内联进 shell

- 原因：引号、全角标点、换行在 PowerShell 里极易被解析成参数或截断；命令一长无法复用，也留不下证据。
- 正确做法：正文用 `write` 工具落成 `.md`/`.txt`；要批量处理的文本先写脚本文件；临时产物放项目 `reports/` 或系统 temp 目录。
- 反例：`node -e "……猫在窗台上……"`；正例：`write` 出 `scripts/xxx.mjs`，再 `node scripts/xxx.mjs`。

## 3. 优先 node 脚本，不写长行管道

- 解析 JSON、遍历目录、批量改 frontmatter → 写 `.mjs`；PowerShell 只负责起进程与看退出码。
- 脚本必须：幂等（可重复跑）、有 dry-run 模式先看 diff、退出码明确（0 成功 / 非 0 失败）。
- 长管道（`|` 串联三段以上）失败时定位困难，拆成脚本；脚本里不要依赖当前目录（显式传 `--dir` 或 `process.argv`）。

## 4. edit：先读、再锚、扩上下文、二次失败改策略

- 步骤：`read` 目标文件/行范围 → 复制 **≥8 字**且唯一的锚点（中文引号「」、全角逗号、空格都要逐字一致）→ `edit`。
- 同一锚点命中 2 次 → 扩上下文（带上前一句/后一句）再试。
- 失败 2 次 → 停止猜锚点，改用「`read` 行范围 + 整段替换」或重写整个小节。
- 改完 `read` 回看 diff 区域，确认没有误伤相邻内容。

## 5. read_image：先验文件签名

- 合法 magic：PNG `89 50 4E 47 0D 0A 1A 0A`、JPEG `FF D8 FF`、WebP `52 49 46 46 ... 57 45 42 50`。
- 扩展名与实际内容不符（`.png` 实为 JPEG/WebP、`.jpg` 实为 PNG、空文件、文本文件）→ 先转码成正确格式或换文件；**扩展名不可信**。
- 不得静默跳过：读不到就在交付里写明「参考图 a-1.png 签名不符，未能读取」，并请用户提供可读文件。
- 参考图路径登记进 `bible/wardrobe.jsonl` 的 `ref`，下次直接复用。

## 6. 本机 PowerShell 5.1 的编码坑

- **不存在** `-Encoding utf8NoBOM`（pwsh 7+ 才有）；5.1 的 `Out-File -Encoding utf8` 会写 BOM。
- 写 UTF-8 无 BOM 文件：

  ```powershell
  [System.IO.File]::WriteAllText($path, $text, [System.Text.UTF8Encoding]::new($false))
  ```

- 读中文文件用 `read`/grep 工具或 `[System.IO.File]::ReadAllText($path)`；**不要**用 `Get-Content` 校验内容（按 ANSI 解码 → 乱码 + 错行号）。
- 无 BOM 核验：`[System.IO.File]::ReadAllBytes($path)[0..2]` 不等于 `239 187 191` 即无 BOM。

## 7. 证据与复跑

- 每个「已完成」的判断后面都要跟命令 + 关键输出（退出码、计数、grep 命中行）。
- 中文文件的行数/字节数用 node 或 `read` 工具核；PowerShell 5.1 的 `Get-Content` 计数不可信。
- 失败命令不要原样重试两次以上：先读错误信息，换命令形态（脚本 / 绝对路径 / 减少参数）。

## 8. 常见错误对照表

| 症状 | 根因 | 修法 |
|---|---|---|
| `pwsh` 报缺 command / description | 参数没给 | 两个都写；不要用空 command 探测 |
| `edit` old_string not found | 锚点含全角/引号不一致，或跨了前后行 | 重新 `read` 目标行，逐字复制 ≥8 字 |
| `edit` 命中多处 | 锚点太短 | 扩到带上下文的唯一片段 |
| 中文文件看起来是乱码/行号错 | 用 `Get-Content`/`Select-String` 读 | 改用 `read`/grep 或 `ReadAllText` |
| 写出的文件有 BOM | 用了 `Out-File -Encoding utf8` | `WriteAllText` + `UTF8Encoding($false)` |
| `read_image` 报格式/读不出 | 扩展名与实际内容不符 | 校验 magic，转码或换文件 |
| node 脚本参数被吞 | 中文/空格没加引号 | 路径与标题加引号；长文本进文件 |
| 同一命令反复失败 | 没读错误信息就重试 | 换形态一次；仍失败就报告，不空转 |

## 9. 一句话总结

先想「这一步要不要写脚本/落文件」，再动手；锚点先读后复制；失败两次就换策略；每个结论都能用命令复跑。
