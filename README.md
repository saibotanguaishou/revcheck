# RevCheck 改版审阅官

> 面向嘉立创EDA `.eprj3` 工程的可验证 AI 改版审阅 Agent：先由确定性引擎查清「改了什么」，再让大模型说明「可能意味着什么、该复测什么」，每条 AI 结论都必须引用证据。

**开源仓库（GitHub，公开）**：<https://github.com/saibotanguaishou/revcheck>

**演示视频（约 5 分钟，1080p，中文合成旁白）**：[GitHub Release v0.1.0-demo](https://github.com/saibotanguaishou/revcheck/releases/tag/v0.1.0-demo)（说明：该视频是根据真实运行记录制作的讲解演示，不是实时录屏；视频简介含统一参赛话题）。

**补充·实机录屏（约 1 分 17 秒，无声终端实录）**：[RevCheck_live_demo.mp4](https://github.com/saibotanguaishou/revcheck/releases/download/v0.1.0-demo/RevCheck_live_demo.mp4)。这是在真实 Windows 桌面上录制的终端操作：实时调用嘉立创EDA 4.1.60 CLI 无头提取两个版本，再调用真实 DeepSeek 审阅并打印刚落盘报告；记录见 [`docs/runs/live-recording.txt`](docs/runs/live-recording.txt)，报告在 `docs/runs/live-recording-param/`。

参赛话题：`#嘉立创EDA AI生态热身赛`（嘉立创EDA AI驱动硬件开发工具生态热身赛 · AI Agent 赛道）

---

## 1. 它解决什么问题

硬件改版经常只动一个电阻、一个电容或一根连线，却可能改变限流、增益、电源去耦或接口约束。`.eprj3` 虽然是 Git 友好的文件夹工程，但直接 `git diff` 看到的是大量 ID、坐标和序列化记录——**人很难一眼看出「电气上改了什么、为什么要紧、该复测什么」**。与此同时，AI Agent 已经能通过嘉立创 EDA CLI 快速改图，独立的改版审阅与回归验证却没有跟上。

RevCheck 是提审前的「独立审阅人」：

1. 从改版前/后的工程提取**规范化电气快照**（网表、BOM 关键属性、原理图/PCB DRC）；
2. **确定性差异引擎**只输出能在工程文件中逐项核对的事实（带 `E001…` 证据编号）；
3. 大模型只基于这些事实生成**风险、影响、人工确认问题与回归检查清单**；
4. **接地校验器**剔除没有引用证据、引用假编号、或把证据之外的位号写进结论的 AI 输出；
5. 产出 Markdown 审阅报告 + 机器可读 JSON。事实层与 AI 判断层始终分开呈现。

## 2. 工作流

```text
.eprj3 @ 改版前 ─┐   lceda-pro headless（临时副本只读打开）      确定性差异引擎
                 ├─► 网表 .enet + BOM + 原理图/PCB DRC ─► 快照 ─► 证据事实 E001…
.eprj3 @ 改版后 ─┘        （不直接写工程）                         │
                                              ┌───────────────────┴──────────────────┐
                                              ▼                                      ▼
                                   规则提示下限（高/中/无）              大模型影响审阅（OpenAI 兼容接口）
                                              └───────────────────┬──────────────────┘
                                                                  ▼
                                                  证据接地校验（编号/位号）+ 风险不低于规则下限
                                                                  ▼
                                                       report.md + report.json + 快照
```

三种入口：

- **实时工程**：`review --base <工程A> --head <工程B>`（调用本机嘉立创EDA专业版 CLI 提取）
- **Git 仓库**：`review --repo <仓库> --base-rev <旧> --head-rev <新>`（`git archive` 取出两个版本，不打断工作区）
- **已有快照**：`review --base-snapshot <旧.json> --head-snapshot <新.json>`（**无需 EDA**，用于复现、离线/CI 与评委快速体验 AI 层）

## 3. 已实现能力

- **真实 EDA 接入**：测试于嘉立创EDA专业版 `4.1.60.198f38ab`（Windows，无头 headless）。通过内置 CLI `lceda-pro open --path … --headless true` + `invoke` 调编辑器 API：`sch_ManufactureData.getNetlistFile(..., ESYS_NetlistType.JLCEDA_PRO)`、`getBomFile(..., "csv")`、`sch_Drc.check`、`pcb_Drc.check`。所有打开都发生在**临时副本**上，不改写用户工程。
- **规范化快照**：器件与引脚→网络、网络成员表、BOM 字段、原理图/PCB DRC 条目；JSON 可读可审计（见 `examples/snapshots/`）。
- **确定性差异**：`param_changed`、`footprint_changed`、`part_changed`、`component_added/removed`、`bom_inclusion_changed`、`pin_rewired`、`net_merged/net_split/net_renamed`、`drc_new/drc_resolved` 等；自动忽略 BOM 的 `No./Quantity` 等行号变化；纯网络重命名标为 `electrical=false`，不会被误报成引脚改接。
- **AI 审阅**：OpenAI 兼容 Chat Completions（可切换 DeepSeek / 通义千问 / 智谱 / Moonshot / SiliconFlow / 本地 Ollama 等，只需换 `.env` 的 BASE_URL/MODEL/KEY）；支持一次 JSON 修复重试；模型不可用时自动降级为确定性报告（退出码 2 并给出原因）。
- **接地校验**：`evidence_ids` 必须真实存在；finding 中出现的位号必须属于所引证据涉及的位号；被拦截的结论与原因保留在报告中；最终风险 = `max(规则下限, 有效 AI 结论)`，未被证据支持的 AI「高风险」标题不会抬高最终等级。
- **报告**：中文 Markdown（结论摘要 / 确定性事实表 / AI 意见 / 拦截记录 / 人工确认问题 / 回归清单 / 范围与限制）+ JSON（含快照与证据细节）。
- **测试与案例**：3 个可运行对比案例 + 55 项单元测试（差异、接地、LLM 解析/重试/HTTP、快照、报告、示例、CLI 离线路径）；测试不需要联网、不需要 EDA。

## 4. 快速开始

环境要求：Python ≥ 3.10（开发与测试用 3.12.14），**零第三方 Python 依赖**。实时提取额外需要嘉立创EDA专业版桌面客户端（≥ 4.1.60，已测试 4.1.60）；快照模式与离线报告不需要 EDA。

```bash
# 在 RevCheck 仓库根目录
python examples/run_cases.py                      # 3 个确定性案例，几毫秒
python -m unittest discover -s tests -t . -v      # 55 项单元测试
```

### 4.1 离线看一个完整报告（无需 EDA、无需 API Key）

```bash
python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-param.json \
  --offline --out examples/reports/offline-param
```

`examples/reports/offline-param/report.md` 即完整确定性审阅报告（已随仓库提交三个案例的离线报告）。仓库自带的 `examples/snapshots/revcheck-*.json` 是**真实嘉立创EDA专业版 4.1.60 通过 CLI 导出**的快照（见各快照 `backend` 字段）。

### 4.2 接入真实大模型（快照模式，无需 EDA）

```bash
cp .env.example .env      # 填入 REVCHECK_LLM_API_KEY / BASE_URL / MODEL
python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-param.json \
  --notes "为降低灯珠亮度，将 R1 从 330R 调小到 33R" \
  --out examples/reports/model-param
```

真实模型运行记录、模型名称/版本与预期结果见 [`docs/model-validation.md`](docs/model-validation.md)。**实测状态：DeepSeek 已跑通案例 1/2**（请求模型 `deepseek-chat`，API 响应 `deepseek-flash`），案例 3 由确定性层处理、未调用模型。多用几家模型只需复制 `.env` 为不同文件并用 `--env-file .env.qwen` 等切换；环境变量始终优先于 `.env`。

### 4.3 实时工程 + 真实大模型（经嘉立创EDA CLI 提取）

在 `.env` 中设置 `REVCHECK_LCEDA_EXE`（或环境变量；若 `lceda-pro` 已在 PATH 可省略）：

```dotenv
REVCHECK_LCEDA_EXE=E:/lceda-pro/lceda-pro.exe
REVCHECK_LLM_PROVIDER=deepseek
REVCHECK_LLM_API_KEY=sk-…
REVCHECK_LLM_BASE_URL=https://api.deepseek.com/v1
REVCHECK_LLM_MODEL=deepseek-chat
```

```bash
# 直接对比两个工程文件夹（各自含一个 .eprj3 清单）
python -m revcheck review \
  --base examples/projects/demo-base \
  --head examples/projects/demo-param \
  --out examples/reports/live-param

# Git 模式：自动用 git archive 取出两个版本（要求每个版本内恰好一个 .eprj3，或用 --project 指定）
python -m revcheck review --repo . --base-rev HEAD~1 --head-rev HEAD --out examples/reports/git-latest
```

可选参数：`--no-drc`（不跑 DRC，更快）、`--offline`（不调用模型）、`--notes "<改版说明>"`、`--env-file <文件>`。`--out` 省略时默认写到 `reports/<工程名>-<时间戳>/`。每次实时提取都会保存临时副本上的 `base-snapshot.json` / `head-snapshot.json` 到输出目录，便于核对。

单独提取快照（调试/做数据）：
```bash
python -m revcheck snapshot examples/projects/demo-base -o /tmp/base.json
```

退出码：`0` 成功（或离线/无需模型）；`2` 审阅已完成但模型调用失败并降级为确定性报告（原因写入报告）；`1` 输入/EDA/Git 错误。

## 5. 配置（环境变量 / .env）

| 变量 | 说明 |
|---|---|
| `REVCHECK_LCEDA_EXE` | 嘉立创EDA专业版可执行文件（仅实时提取需要） |
| `REVCHECK_LLM_API_KEY` | 模型 API Key（不要提交到仓库） |
| `REVCHECK_LLM_BASE_URL` | OpenAI 兼容接口前缀，工具请求 `{BASE_URL}/chat/completions` |
| `REVCHECK_LLM_MODEL` | 模型名（以厂商控制台当前提供的为准） |
| `REVCHECK_LLM_PROVIDER` | 报告里显示的厂商标签（如 deepseek / qwen / zhipu） |
| `REVCHECK_LLM_TIMEOUT` | 单次请求超时秒数，默认 120 |
| `REVCHECK_LLM_TEMPERATURE` | 默认 0.1 |
| `REVCHECK_LLM_RESPONSE_FORMAT` | 可选 `json_object`（若厂商支持）；默认不发送，靠提示词 + 容错解析 + 一次修复重试 |
| `REVCHECK_SNAPSHOT_ATTEMPTS` | 子进程快照提取失败后的总尝试次数，默认 2 |
| `REVCHECK_EDA_FRESH_EACH` | 设为 `1` 时在基线/改版两次快照提取之间停止并重启 `lceda-pro` 服务（用于无头测试机/录屏的稳定性；会结束本机 `lceda-pro` 进程，桌面有未保存工程时不要使用） |
| `REVCHECK_GIT_EXE` | `git` 不在 PATH 时可显式指定 |

`.env` 从**当前工作目录**自动加载（已有环境变量不被覆盖）；也可用 `--env-file` 显式指定。

## 6. 三个可运行案例与预期结果

案例工程位于 `examples/projects/`，基线为 J1 输入排针、R1 330R、C1 100nF、D1 红色 LED 的小板（VCC 供电、R1 限流、C1 去耦、D1 指示）。设计 JSON 与生成器用法见 `examples/designs/`。

| # | 改版 | 预期确定性事实（实际运行通过） | 离线风险提示 | 真实模型实测关注点（DeepSeek，2026-12-17） |
|---|---|---|---|---|
| 1 | **参数变更**：R1 `Comment` 330R → 33R | `E001 param_changed`：`R1 的 Comment 从「330R」变为「33R」` | 中 | 识别 R1 减小约 10 倍，提示 LED 电流/功耗与封装风险；还发现改版说明「降低亮度」与减小阻值方向相反（2 条 findings，拦截 0，最终=中） |
| 2 | **移除器件**：删除去耦电容 C1（100nF） | `E001 component_removed`：`移除器件 C1（改版前为 100nF）`；不含 BOM 行号伪变更 | 中 | 判定 C1 为 VCC–GND 电源去耦；提示局部高频去耦可能下降，建议确认其他去耦并复测 VCC 纹波/瞬态（1 条 finding，拦截 0，最终=中） |
| 3 | **仅重命名**：网络 `LED_A` → `LED_DRIVE`，引脚不变 | `E001 net_renamed`，`electrical=false`，规则提示=无；不调用模型 | 无 | 确定性层处理，正确判为无电气影响；未调用模型，未产生 AI findings |

> 案例 1 的改版说明故意写成“为降低灯珠亮度，将 R1 从 330R 调小到 33R”这一方向可疑的需求（正常应为增大阻值或提高电流）——实测中模型没有顺着说明附和，而是主动指出了矛盾。运行记录与 token 用量见 [`docs/runs/deepseek-param/report.md`](docs/runs/deepseek-param/report.md)、[`docs/runs/deepseek-decap/report.md`](docs/runs/deepseek-decap/report.md)、[`docs/runs/deepseek-rename/report.md`](docs/runs/deepseek-rename/report.md) 及 [`docs/model-validation.md`](docs/model-validation.md)。

运行：
```bash
python examples/run_cases.py
# 一次性生成三个案例的完整报告（离线；去掉 --offline 并在 .env 配置模型后即为真实 AI 审阅）
python examples/run_reviews.py --outdir reports/my-run --offline
# 或对任一案例生成完整报告（见 4.1 / 4.2）
```

案例 1 的离线报告节选（事实层与 AI 层分开）：

```markdown
| 证据 | 类型 | 规则提示 | 事实（可逐项对照工程文件） |
| --- | --- | --- | --- |
| E001 | 参数/属性变更 | 关注 | R1 的 Comment 从「330R」变为「33R」 |
```

另有单元测试覆盖：引脚改接导致网络合并（高）、网络拆分（高）、BOM 行号变化不误报、改名+新增器件仍识别为改名、新增/移除 DRC（高/提示）、幻觉证据编号被拦截、越界位号被拦截、模型说「低风险」不能压低规则下限、损坏 JSON 的修复重试、HTTP 401 不重试/503 重试一次、模型不可用降级等。

## 7. 证据接地、风险分级与边界

- **规则提示**是「关注度」：`high` = 引脚网络变更 / 网络合并或拆分 / 新增 DRC 等拓扑级变化；`attention` = 器件增删、参数/封装/料号/BOM 收录变化；`info` = 仅改名、DRC 消除等无风险或好转信息。规则提示**不是**功能正确性的最终判定。
- **最终风险** = `max(规则最低等级, 有证据支撑的 AI 结论等级)`。有 `attention` 及以上事实时规则下限为「中」，有 `high` 事实时为「高」；纯改名/无变化为「无」。AI 可以升高但不能把事实关注度压低。
- **AI findings 拦截规则**：必须含至少一个真实 `evidence_ids`；finding 文本中出现的项目位号必须属于所引证据的 `entities`（DRC 类证据允许其说明文字中实际出现的位号）；无证据、假编号、越界位号、缺影响/动作的 finding 会被剔除并写入报告第 4 节。
- **局限**：接地校验是结构化/实体级校验，不是语义蕴含证明；AI 的推断性判断仍可能出错，需工程师确认。报告已固定声明「不替代 DRC、仿真与人工签核」。
- **审阅范围**：网表（器件、引脚→网络）、默认 BOM 模板的关键属性、以及启用了 DRC 提取时的原理图/PCB DRC 结果。**不包含**走线、布局坐标、铺铜、层叠/阻抗、载流、热、EMI、可靠性、完整 DFM；PCB 仅通过 DRC 间接反映。若工程只有原理图、没有 PCB，会给出告警并跳过 PCB DRC。
- **DRC 同步噪声**：`Import Changes / Netlist Error` 反映编辑器里原理图↔PCB 的同步状态，不是设计规则错误；无头副本中它可能出现在本来干净的真实工程上，因此 DRC 对比会忽略该条目，只比较真正的 DRC 违规新增/消除。
- **快照提取范围**：使用项目的第一张原理图页拉取内容；BOM 按工程师的默认 BOM 模板导出（当前测试模板含 Comment / Value / Footprint / Manufacturer Part / Manufacturer / Supplier Part / Supplier）；没有强制过滤未贴装（DNP）语义，具体以“Add into BOM”属性和 BOM 收录为准。

## 8. 目录结构

```text
RevCheck/
├─ revcheck/
│  ├─ lceda.py       # 嘉立创EDA CLI 无头提取（临时副本、会话、DRC 扁平化、重试）
│  ├─ snapshots.py   # 网表/BOM/DRC → 规范化快照
│  ├─ diff.py        # 确定性差异引擎 + 规则提示 + 证据编号
│  ├─ grounding.py   # AI 输出校验（证据编号、位号接地、严重度归一化）
│  ├─ llm.py         # OpenAI 兼容客户端、提示词、JSON 修复、降级
│  ├─ report.py      # Markdown + JSON
│  ├─ gitutil.py     # git archive 取版本
│  ├─ env.py / cli.py
├─ tests/            # 55 项单元测试
├─ examples/
│  ├─ designs/       # 原创小板设计 JSON（base / param / decap / rename）
│  ├─ projects/      # 由 easyeda-eprj3-skill 辅助构建的 .eprj3 工程
│  ├─ snapshots/     # 真实 CLI 导出的规范化快照
│  ├─ reports/       # 离线报告样例（base→param / decap / rename）
│  ├─ run_cases.py   # 3 个案例的确定性验收脚本
│  └─ run_reviews.py # 3 个案例一键生成完整报告（离线或真实模型）
├─ docs/
│  ├─ acceptance.md        # 立项目标 → 证据对照表
│  ├─ design.md            # 设计说明与取舍
│  ├─ demo-script.md       # 演示视频脚本与分镜
│  ├─ submission.md        # 赛事提交材料（项目简介/完成情况/链接）与最终提交步骤
│  └─ model-validation.md  # 真实模型运行记录（模型名/版本/命令/预期结果/实际输出）
├─ .env.example
├─ pyproject.toml    # 零运行时依赖；安装后提供 `revcheck` 命令
└─ LICENSE (MIT)
```

## 9. 故障排查（实测记录）

- **找不到 EDA CLI**：设置 `REVCHECK_LCEDA_EXE` 指向 `lceda-pro.exe` 的完整路径；CLI 内置于桌面客户端，网页版不可用。若安装了 EasyEDA Pro（海外版）则名为 `easyeda-pro.exe`。
- **`lceda-pro doctor` 显示 `connected:false`**：尚无编辑器在运行是正常的；`review` 会自己打开无头会话。也可先手动打开一次专业版检查安装。
- **`REQUEST_TIMEOUT` / 快照提取偶发超时**：在 4.1.60 的无头模式中，快速连续开关隐藏窗口偶尔会让编辑器桥无响应。RevCheck 对每个快照子进程自动重试一次（`REVCHECK_SNAPSHOT_ATTEMPTS`）；若仍失败，请关闭残留的无头 `lceda-pro` 进程/窗口后重跑。已实测：同一 Python 进程连续开关两个会话曾不稳定，因此 `review` 让**每个工程的提取在独立子进程**完成。在专用无头/录屏环境可设置 `REVCHECK_EDA_FRESH_EACH=1`，在两次提取之间重启编辑器服务（会结束所有 `lceda-pro` 进程，桌面有未保存工作时勿用）；实机录屏即采用此选项。
- **Windows 下 `lceda-pro` 被当成 node 运行**：若宿主环境设置了 `ELECTRON_RUN_AS_NODE=1`，RevCheck 会在启动 CLI 时移除该变量。
- **不要直接编辑打开中的 `.eprj3`**：编辑器与磁盘双向同步；RevCheck 只读快照，不写回工程。
- **模型报 401 / 404 / JSON 不合法**：检查 `.env` 的 KEY、BASE_URL、MODEL；报告仍会生成确定性部分（退出码 2）。404 常见于 BASE_URL 少了或多了 `/v1`（以厂商文档为准）；JSON 格式问题会自动重试一次。

## 10. 开发状态与计划

- 2026-12-17：完成真实 EDA CLI 提取、快照规范、确定性差异、接地校验、报告渲染、三个案例与离线报告、55 项单元测试；**DeepSeek 真实模型实测通过案例 1/2**（模型响应 `deepseek-flash`），案例 3 正确不调用模型；无 Key 降级（退出码 2）已完成真实 CLI 运行。
- 2026-12-17：GitHub 公开仓库已创建并推送（<https://github.com/saibotanguaishou/revcheck>）；`main` 分支持续提交（起始提交 `a1c8578`，最新提交见远程仓库），与本地连续开发记录一致。
- 2026-12-17：演示视频制作并发布为 GitHub Release 资产（v0.1.0-demo，MP4 约 56.2 MB，4:58，1080p/24fps，含中文合成旁白；根据真实运行记录制作的讲解演示，不是实时录屏；Release 简介含统一话题）。
- 2026-12-17 晚：补充**真实实机录屏** `RevCheck_live_demo.mp4`（约 1:17，1706x1066，20fps，无声终端实录，GitHub Release 附加资产）。录屏中实时执行了真实嘉立创EDA CLI 提取 + 真实 DeepSeek 审阅（结果：最终风险中、接受 1 条/拦截 0 条、1,423 tokens、API 返回 `deepseek-flash`），；脚本随后执行了仅重命名网络（已保存快照）案例并落盘（录屏末屏未显示该段完整结果，详见 `docs/runs/live-recording.txt`）。记录：`docs/runs/live-recording.txt`；报告：`docs/runs/live-recording-param/`、`live-recording-rename/`。
- 2026-12-17：活动页「提交作品」已由主人完成提交（本人确认；具体页面信息/提交编号以主人处页面或截图为准）。报名早前已提交；后续关注官方审核/评审公示（2027-03-01 至 2027-03-08），期间保持 GitHub 仓库与视频公开可访问。可选后续：实时录屏版演示、更多模型厂商实测、多页/层次化工程回归。
- 计划：2026-12 至 2027-01 争取多厂商实测（当前仅 DeepSeek 1 家实测通过，未测厂商不计入）、健壮性与边界案例；2027-02 初完成最终提交（截止 2027-02-12，不卡点）。

## 11. 致谢与许可

- RevCheck 代码采用 MIT 许可（见 `LICENSE`）。
- 示例小板由本项目原创设计，构建时使用了嘉立创EDA 官方开源的 [`easyeda-eprj3-skill`](https://github.com/easyeda/easyeda-eprj3-skill)（MIT）作为 `.eprj3` 生成与本地检查工具；CLI 用法参考官方 [`easyeda-cli-skill`](https://github.com/easyeda/easyeda-cli-skill)（MIT）。这些工具的代码不包含在 RevCheck 运行时中，示例工程与快照为本项目独立生成/提取的测试数据。
- 感谢嘉立创EDA 提供 CLI 与生态工具。

`#嘉立创EDA AI生态热身赛`
