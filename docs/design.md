# RevCheck 设计说明

## 1. 选题与定位

**一句话**：RevCheck 是硬件改版的「提审前独立审阅人」——把 `.eprj3` 两个版本之间的电气差异变成带证据的事实，再让大模型只基于这些事实做影响分析与回归建议。

为什么不做「全自动画板 / 全自动改版」：

- 官方 FAQ 明确说明不需要实现完整的 AI 画板流程，聚焦一个具体环节、稳定解决问题并方便他人复用的工具同样有参赛价值。
- 自动改图工具在生成/修改后，最缺少的是一个**独立的验收者**。RevCheck 不修改设计，专注「改版后到底安不安全、该测什么」，与自动改版是互补关系。
- 可验证性：差异事实完全由确定性引擎从工程数据计算，可以脱离大模型复核；大模型只负责解释、排序与建议，不参与“事实认定”。这使「AI 审阅」不只是聊天，而是有边界的工程工作流。

## 2. 数据流与关键决策

### 2.1 提取（lceda.py）

测试环境：Windows，JLCEDA Pro `4.1.60.198f38ab`（`lceda-pro.exe` 位于非 PATH 目录），Python 3.12.14。实测 CLI 与在线文档版本存在差异（例如 4.1.60 没有 `--code-file`、`invoke --timeout` 上限 60000ms、`getNetlist` 在无头模式下会挂起），因此只使用**实测可用**的接口，并以 `lceda-pro --help` 为准：

- 打开隐藏会话：`lceda-pro open --path "<project>.eprj3" --headless true`。
- `invoke --session <id> --code <JS> --args '{"include_drc": true}'`：
  - 轮询 `eda.dmt_Schematic.getAllSchematicsInfo()` 直到出现带 `page` 的原理图（不等待 `waitForReady()`：冷启动时可能永久 pending）；
  - `eda.dmt_EditorControl.openDocument(page.uuid)` 后等待文档内容渲染完成；
  - `eda.sch_ManufactureData.getNetlistFile("revcheck-net", ESYS_NetlistType.JLCEDA_PRO)` → `File.text()`（网表 v2.0.0 JSON）；
  - `eda.sch_ManufactureData.getBomFile("revcheck-bom", "csv")` → `File.text()`（编辑器默认 BOM，实际为 TSV/CSV 文本）；
  - `eda.sch_Drc.check(true, false, true)` 和 `eda.pcb_Drc.check(true, false, true)`（先打开第一张 PCB 文档）；结果递归展开为 `{rule, type, explanation, obj1, obj2}` 列表。
- `session close --session <id> --destroy` 关闭会话。

工程会被复制到临时目录后再打开，用户工作区永不被编辑器保存动作触及。`REVCHECK_LCEDA_EXE` 指向实际可执行文件；启动时移除 `ELECTRON_RUN_AS_NODE`（宿主的 Electron 运行时变量会让 `lceda-pro.exe` 变成纯 node）。

**稳定性经验（实测）**：在同一 Python 进程中，第一个无头会话关闭后立刻打开第二个会话，`invoke` 容易永久挂起，并让后续调用继续超时；把每个工程的提取放进**独立 Python 子进程**、在关闭后留出清理时间、把文档等待从 1.9s 提高到 2.6s，并自动重试一次后，在干净服务状态下完成了多轮提取（参数/删电容/改名/Git 模式）。无头 Electron 编辑器仍偶有超时，因此保留了一次自动子进程重试与明确的排障说明。若仍出现 `REQUEST_TIMEOUT`，说明编辑器服务已被残留无头会话占住，需先结束残留的 `lceda-pro` 进程。

### 2.2 规范化快照（snapshots.py）

`revcheck.snapshot/v1`：

```json
{
  "schema": "revcheck.snapshot/v1",
  "project": "revcheck-demo",
  "backend": {"name": "lceda-cli", "cli_version": "4.1.60.198f38ab", "include_drc": true},
  "generated_at": "…",
  "components": {
    "R1": {"ref": "R1", "props": {"Add into BOM": "yes", "Name": "330R", "...": "..."},
           "pins": {"1": "VCC", "2": "LED_A"}}
  },
  "nets": {"VCC": ["C1.1", "J1.1", "R1.1"], "GND": ["C1.2", "D1.2", "J1.2"], "LED_A": ["D1.1", "R1.2"]},
  "bom": {"R1": {"No.": "2", "Quantity": "1", "Comment": "330R", "Footprint": "R0603", "Value": "", "…": ""}},
  "drc": {"schematic": [], "pcb": [{"source": "pcb", "rule": "Import Changes", "type": "Netlist Error", "explanation": "…", "obj1": "Schematic Netlist", "obj2": "PCB Netlist"}]}
}
```

- 从网表 `components[uid].pinInfoMap` 取引脚→网络；`Designator` 作为位号；重复位号（多单元器件等）按现有规则合并，冲突引脚以 `pin#uid` 保留；不把 `Device/Footprint/Symbol/Unique ID/3D Model` 等内部字段当作变化。
- BOM 表头按实际返回自适应（`Designator` 必需；`C1, C2` 这类合并位号会展开到每个位号；同时兼容 TSV 与带引号的 CSV）。BOM 的 `Comment/Value/Footprint/Manufacturer Part/Manufacturer/Supplier Part/Supplier` 与网表其它电气属性均进入快照。
- DRC 条目在快照中排序；同一规则/说明/对象类型的多条错误按多重集比较（`Counter`）。

### 2.3 确定性差异（diff.py）

| 事实类型 | 触发条件 | 规则提示 | 说明 |
|---|---|---|---|
| `component_added` / `component_removed` | 位号仅在改版后/前存在 | info / attention | 新增器件默认无提示（信息），移除器件提示关注；引脚变化不再级联产生 pin_rewired |
| `param_changed` | 两个版本 BOM 同一字段值不同 | attention | 忽略 `No./Quantity` 等展示列；字段名原样保留（Comment、Value、Footprint…） |
| `footprint_changed` / `part_changed` | Footprint / MPN、厂商、供应商字段变化 | attention | 独立类型便于阅读与规则扩展 |
| `bom_inclusion_changed` | 某位号仅一侧在 BOM 中，或 `Add into BOM` 变化 | attention | 用于表达 DNP/不贴变化 |
| `pin_rewired` | 两版本共有器件的共有引脚，其网络（经纯改名映射后）不同 | high | 含连接到未连接/从未连接变化 |
| `net_merged` / `net_split` | 在**共有器件的共有引脚**上，一个改版后网络汇聚了多个旧网络，或一个旧网络分散到多个新网络 | high | 只统计稳定引脚，避免增删器件造成误报 |
| `net_renamed` | 仅一侧存在的网络名，且双方在稳定引脚上的签名相同 | info，`electrical=false` | 不计为电气变更，不调用模型 |
| `drc_new` / `drc_resolved` | 多重集比较出现新增/消失条目 | high / info | 仅比较同来源（原理图或 PCB）内的条目 |
| `pin_added` / `pin_removed` / `attribute_changed` | 共有器件引脚集合变化、`PCB Layer` 等非 BOM 属性变化 | attention | 兜底覆盖 |

**纯重命名的处理**：先按稳定引脚签名建立旧网络名→新网络名的映射，再做引脚比较；重命名网络的引脚不会产生 `pin_rewired`；不再按名字直接算“删除+新增”。这消除了 `git diff` 中大量无电气意义的改写噪声。改名同时新增了器件（新器件引脚不参与稳定签名）仍然被正确识别为改名 + 新增器件。

**证据编号**：`number_facts()` 按引擎固定顺序赋 `E001…`；同一输入每次结果一致。每个事实含 `kind / severity_hint / subject / attribute / before / after / summary / entities / nets / details / electrical`，报告中事实表可逐项对照 `.enet`/BOM/DRC 复核。

### 2.4 规则下限与 AI 有效结论（grounding.py / llm.py / report.py）

- 规则下限：`high` 若任一 electrical 事实为 high；`medium` 若任一为 attention；否则 `none`。
- AI 输出结构：`overall_risk, summary, findings[{title, severity, evidence_ids, basis, impact, action}], open_questions[], regression_checks[]`。
- 校验：
  1. 每条 finding 必须引用至少一个真实存在的 `evidence_ids`；
  2. finding 文本（title/impact/action/basis）中所有命中项目位号集合的 token 必须在所引证据的 `entities` 中（DRC 证据还允许其自身说明文字里出现的位号）；
  3. 缺 impact 且缺 action 的 finding 被丢弃；
  4. 合法 findings 超过 25 条、列表超长、严重度别名等均被归一化/截断并记录 warning；被拦截的 finding 与原因保存在 `report.json` 并显示在报告第 4 节。
- AI 综合等级：仅当至少有一条**被接受**的 finding 时才采用 AI 的 `overall_risk`；最终风险 = `max(规则下限, AI overall（若有有效 findings）, 有效 findings 的最高严重度)`。这样未被证据支持的 AI 高风险/低风险标题都不会改变最终等级；规则下限也不会被“模型认为低风险”压低。
- 调用：`POST {BASE_URL}/chat/completions`，`Authorization: Bearer KEY`，`temperature` 默认 0.1，无第三方 SDK；429/5xx/网络错误重试一次（等待 2s），4xx 不重试；响应不是合法 JSON 时带原输出要求模型仅返回 JSON 一次，两次失败则抛出 `LLMError`；`review` 捕获配置/调用异常后仍输出确定性报告并把 `ai.status` 标为 `degraded`、退出码 2。纯改名/无变化不调用模型（`skipped_info_only` / `skipped_no_facts`），避免无意义 token 消耗与过度解读。
- 无外部依赖：`urllib.request`, `json`, `argparse`, `subprocess`, `tarfile` 等标准库。

### 2.5 Git 模式

- `git archive --format=tar <rev> -- <project>` 只读导出指定版本下的工程目录到临时目录，解包前逐个检查 tar 成员路径，拒绝绝对路径/`..`。
- `--project` 缺省时通过 `git ls-tree -r --name-only <rev>` 自动探测唯一的 `.eprj3` 清单，取其所在目录；两个版本各探测一次，允许目录改名/移动（项目名变化不影响比较，报告中仍显示各自名字）。
- 不 `git checkout`、不改工作区、不依赖未提交修改；提交记录与二进制附件不会进入上下文。仅支持 `.eprj3` 文件夹工程（不支持旧的单文件 `.eprj`/`.eprj2`）。

## 3. 验收思路与测试

- `examples/run_cases.py`：对仓库自带的真实 CLI 快照执行 3 个案例断言。
- `python -m unittest discover -s tests -t . -v`：55 项单元/本地 HTTP/CLI 离线路径测试（见 README 第 6 节）。
- 真实模型验证：用同一快照与同一提示词版本，对每家厂商记录 provider label、model 名称与版本、命令、原始 `report.json`、token 用量与预期/实际结果；测试通过才在 `docs/model-validation.md` 记入「实测通过」，不以未测厂商充数。真实模型测试样例至少包含案例 1（参数变更）与案例 2（去耦电容移除），以及一个「模型编造证据」的接地测试（可由本地 stub/修改模型输出验证，分数仅记真实厂商）。
- 补充的现场/视频演示：展示改版前/后工程界面、执行实时 `review`、打开报告、展示参数变更被关注/改名不误报、以及删去模型 Key 或断网时的降级报告。

## 4. 已知限制与后续可做

- 4.1.60 的 CLI 在部分环境/工程类型上可能超时；当前通过子进程隔离+一次重试处理，仍建议演示前保留一次成功实时提取。
- 只打开第一张原理图页来触发导出；`getNetlistFile`/`getBomFile` 是项目级导出接口，但**当前实测工程都是单页原理图**，多页/层次化工程、多单元器件、仅有 PCB 没有原理图等情形尚未做回归验证。
- 不解析 PCB 布局/布线几何（除 DRC 结果）；不提取叠层、阻抗、热、载流、仿真数据。
- DRC 的默认基线可能包含既有错误；RevCheck 只比较新增/消失。另：`Import Changes / Netlist Error` 描述的是编辑器同步状态而非设计规则错误，在无头副本里即使网表一致也可能出现（294 器件真实徽章工程实测到该条目），因此差异引擎显式忽略它，避免伪 DRC 回归。
- 接地校验不证明语义正确性；大模型仍可能做出错误的工程推断，报告固定包含风险声明与“需人工确认”的结构化字段。
- 后续可扩展：按工程自动生成校验用的 golden 快照；真实 `.eprj3` 开源项目上的大规模回归；模型兼容性评测；可选 GitHub PR 评论输出；保存/对比多个模型结论的评审摘要。优先级以“稳定、可复现、诚实”为先，不为加功能牺牲可核验性。
