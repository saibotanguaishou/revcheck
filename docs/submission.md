# 赛事作品提交材料（可直接复制）

> 用途：报名已由主人于 2026-12-17 提交（AI Agent 赛道）。报名≠作品提交；请在活动页面找到「提交作品/作品提交」入口，按页面要求填写以下内容（如页面字段名不同，按含义对应粘贴）。

## 1. 基本信息

- **项目名称**：RevCheck 改版审阅官——面向嘉立创EDA工程的可验证AI改版审阅Agent
- **参赛赛道**：AI Agent 赛道
- **GitHub 公开仓库**：<https://github.com/saibotanguaishou/revcheck>
- **演示视频（GitHub Release 页面）**：<https://github.com/saibotanguaishou/revcheck/releases/tag/v0.1.0-demo>
- **演示视频直接下载（MP4）**：<https://github.com/saibotanguaishou/revcheck/releases/download/v0.1.0-demo/RevCheck_demo.mp4>
- **统一参赛话题**：`#嘉立创EDA AI生态热身赛`（README 顶部/底部与 Release 简介均已保留）
- **接入模型**：DeepSeek（OpenAI 兼容接口；请求 `deepseek-chat`，API 实际响应 `model=deepseek-flash`）

## 2. 一句话简介

RevCheck 是硬件改版的「提审前独立审阅人」：确定性引擎先从嘉立创EDA `.eprj3` 两个版本的网表、BOM、DRC 中算出带证据编号的变更事实，再让大模型只基于事实给出风险、影响、人工确认问题与回归清单，并用证据接地校验拦截无证据或越界位号的 AI 结论。

## 3. 建议填写：项目简介 / 完成情况

已实现并实测：

1. **真实 EDA 接入**：嘉立创EDA专业版 4.1.60.198f38ab，Windows 无头模式；通过内置 `lceda-pro` CLI 的 `open` / `invoke` 调用编辑器 API 导出网表（`getNetlistFile`）、BOM（`getBomFile`）、原理图/PCB DRC（`sch_Drc.check` / `pcb_Drc.check`）；每个工程在临时副本上只读打开，不改写用户工程。支持实时工程路径、Git 仓库两版本（`git archive`）与已保存快照三种入口。
2. **规范化快照 + 确定性差异引擎**：覆盖参数/属性、封装、料号、器件增删、BOM 收录、引脚改接、网络合并/拆分、纯网络重命名、DRC 新增/消除；BOM 行号变化与编辑器同步噪声 `Import Changes` 不误报；纯重命名 `electrical=false`，不调用模型。
3. **AI 影响审阅（真实模型实测通过）**：DeepSeek 实测案例 1（R1 330R→33R）接受 2 条 findings / 拦截 0 条，并发现改版说明「降低亮度」与减小阻值方向矛盾；案例 2（删除 100nF 去耦电容 C1）接受 1 条 / 拦截 0 条；案例 3（仅改网络名）不调用模型、无误报；缺 Key 时降级为确定性报告（退出码 2，事实保留）。
4. **证据接地校验**：每条 AI finding 必须引用真实存在的证据编号；finding 中出现的位号必须属于所引证据；假编号、缺证据、越界位号被拦截并在报告记录；最终风险不低于规则提示下限。
5. **可运行交付**：3 个可运行案例（`python examples/run_cases.py` 全部通过）；55 项单元测试全部通过（`python -m unittest discover -s tests -t . -v`）；运行时零第三方 Python 依赖；报告输出 Markdown + JSON + 可审计快照。
6. **真实工程验证**：官方 AI 徽章工程（294 器件、74 网络、294 行 BOM）成功提取（无 DRC 17.7s，含 DRC 29.9s），并发现、过滤 DRC 同步噪声。
7. **模型兼容性**：OpenAI 兼容接口可配置多家厂商；截至提交，真实实测通过 1 家（DeepSeek，响应模型 `deepseek-flash`），未测厂商未计入、不虚报。

## 4. 真实运行记录（均在公开仓库内）

- 模型实测记录说明：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/model-validation.md>
- 参数变更报告（DeepSeek）：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/runs/deepseek-param/report.md>
- 删除电容报告（DeepSeek）：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/runs/deepseek-decap/report.md>
- 仅重命名报告（未调用模型）：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/runs/deepseek-rename/report.md>
- 缺 Key 降级报告：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/runs/degraded-no-key/report.md>
- 目标验收表：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/acceptance.md>
- 演示视频发布校验：<https://github.com/saibotanguaishou/revcheck/blob/main/docs/runs/video-publish.txt>

## 5. 如实说明的限制

- RevCheck 是提审前辅助审阅工具，不替代 DRC、仿真或人工签核；审阅范围是网表（器件、引脚→网络）、BOM 字段和原理图/PCB DRC，不包含走线/布局、铺铜、层叠/阻抗、载流、热、EMI、可靠性、完整 DFM 的几何审查。
- 证据接地校验是结构化/实体级校验，不是语义蕴含证明；AI 的推断性结论需要工程师确认。
- 当前演示视频是依据 2026-12-17 真实运行记录制作的 1080p 讲解演示（中文合成旁白，约 4 分 58 秒），**不是实时录屏**；视频中展示的命令、输出、模型结论与报告均来自仓库真实记录。
- 真实模型实测仅 DeepSeek 1 家；其他厂商接口可用但未测，不计入通过数量。
- 工程测试覆盖为原创 4 器件演示板 + 官方 294 器件徽章工程的单版本提取回归；多页/层次化工程、真实两版本复杂板改版尚未做回归。

## 6. 主人需要执行的最终提交步骤（本人操作）

1. 打开赛事活动页（嘉立创EDA AI驱动硬件开发工具生态热身赛），用报名时的账号登录。
2. 找到「提交作品 / 作品提交」入口（与报名立项同一活动页，按页面当前显示为准）。
3. 粘贴 GitHub 仓库链接、演示视频链接（建议填 Release 页面链接）；如要求填写简介/完成情况，复制上面第 2、3 节；如要求上传附件，可直接上传本仓库的 README 或验收表 PDF/截图（非必需按页面为准）。
4. 核对页面中的统一话题 `#嘉立创EDA AI生态热身赛` 与仓库/视频一致。
5. 点击提交，保存成功截图或提交编号。
6. 留意报名审核结果/群通知；如果页面提示报名尚未审核通过、链接无法访问或字段不匹配，截图发我，我帮你判断怎么补。
7. 截止时间：2027-02-12（建议现在/2 月上旬完成，不卡最后一天）。
