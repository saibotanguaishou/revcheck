# 真实模型实测记录

> 规则：同一作品版本、同一组测试快照与提示词下实测；记录厂商、模型名称/版本、运行命令、原始输出位置、用量与预期/实际结果。只把**实际跑通并检查过报告**的厂商计为「实测通过」；未获得额度/未测试的厂商不写入通过名单。

当前状态：**已实测通过 1 家厂商（DeepSeek）**。其他厂商的 OpenAI 兼容接口已实现，但截至本记录尚未实测，不计入通过数量。

## 测试环境

- RevCheck：`0.1.0`，工作树基于本地提交 `e8d0d1f`（本次实测后补交文档/忽略规则）；确定性层与 LLM 代码自该提交后未变。
- 快照：`examples/snapshots/revcheck-*.json`（由 JLCEDA Pro `4.1.60.198f38ab` CLI 导出，`backend.include_drc=true`）。
- 提示词：`revcheck/llm.py` 的 `SYSTEM_PROMPT`（1,118 字符，SHA-256 前 12 位 `a701437d4deb`）。
- 时间：2026-12-17 12:51–12:52（Asia/Shanghai）。
- 环境：Windows，Python 3.12.14（内置运行时），本机 `.env` 配置 DeepSeek API；网络为系统直连（无第三方模型代理）。
- 花费/额度：使用本人 DeepSeek API Key，费用未单独统计；记录 token 用量如下。`.env` 不进入 Git，报告不含 Key。

## 实测矩阵

| 厂商 | 请求模型 / API 实际返回 | 接入方式（BASE_URL） | 案例 | 状态 | 预期要点 | 实际结果摘要 | 运行记录（报告/JSON/快照） |
|---|---|---|---|---|---|---|---|
| DeepSeek | 请求 `deepseek-chat`；响应 `model=deepseek-flash` | `https://api.deepseek.com/v1`（OpenAI 兼容 Chat Completions） | 1 参数变更 R1 330R→33R | ✅ 实测通过 | 识别 R1 阻值大幅减小 → LED 电流可能显著增大；提示核对额定电流/驱动能力并复测 | `ai.status=ok`；接受 findings 2 条、拦截 0 条；规则=中，AI=中，最终=中；模型还发现改版说明「降低亮度」与「减小阻值」方向相反；用量 1,539 tokens（prompt 922 / completion 617）。 | `docs/runs/deepseek-param/` |
| DeepSeek | 同上 | 同上 | 2 移除去耦电容 C1（100nF，VCC–GND） | ✅ 实测通过 | 识别去耦/滤波电容被移除 → 供电去耦能力可能下降；建议确认其他去耦并复测纹波/瞬态 | `ai.status=ok`；接受 findings 1 条、拦截 0 条；规则=中，AI=中，最终=中；指出 C1 为电源去耦，提出是否有替代电容、负载瞬态、BOM/PCB 一致性检查；用量 1,554 tokens（prompt 1,098 / completion 456，cached 384）。 | `docs/runs/deepseek-decap/` |
| DeepSeek | 同上 | 同上 | 实机录屏中的实时路径运行（`--base/--head`，真实 EDA CLI 提取两版本 + 真实 API；20:27 +0800） | ✅ 实测通过 | 实时运行端到端成功：最终风险中，识别“330R→33R 与降低亮度说明方向相反”，1 条 finding 引用 E001；随后仅重命名案例确认不调用模型 | `ai.status=ok`；规则=中，AI=中，最终=中；接受 1 条 / 拦截 0 条；用量 1,423 tokens（prompt 922 / completion 501，cached 768）；API 返回 `deepseek-flash`。 | `docs/runs/live-recording-param/`、`docs/runs/live-recording-rename/`；录屏说明 `docs/runs/live-recording.txt` |
| —（确定性） | 不调用模型 | — | 3 仅重命名 LED_A→LED_DRIVE | ✅ 未调用且无误报 | 仅 `net_renamed`，无电气影响，最终风险=无 | `mode=deterministic`，`ai.status=skipped_info_only`，最终风险=`none`，facts=[`net_renamed`]，未发起网络请求。 | `docs/runs/deepseek-rename/` |

状态取值：✅ 实测通过；❌ 实测失败（写明原因）；🟡 已调用但结果存在需人工处理的问题；⬜ 未测试。

## 复现命令（同一组样例）

```bash
# 在 RevCheck 仓库根目录、已配置 .env（REVCHECK_LLM_API_KEY/BASE_URL/MODEL）时：
python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-param.json \
  --notes "为降低灯珠亮度，将限流电阻 R1 从 330R 调小到 33R" \
  --out docs/runs/deepseek-param

python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-decap.json \
  --notes "评估去掉电源去耦电容 C1（100nF），确认电源完整性是否仍可接受" \
  --out docs/runs/deepseek-decap

python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-rename.json \
  --notes "整理网络命名：将 LED_A 重命名为 LED_DRIVE，不改变任何连接" \
  --out docs/runs/deepseek-rename
```

> 说明：案例 1 的改版说明故意写成「为降低亮度而减小 R1」这一方向可疑的需求，用来检验模型是否只会顺着说明附和；实测中模型在摘要、findings 与 open_questions 中主动指出了方向矛盾（这是推断，报告已标注“需人工确认”）。

## 逐项检查记录

- **接地校验**：三次运行中被拦截 findings 均为 0；案例 1/2 的每条 finding 都引用了真实存在的 `E001`，text 中出现的位号（R1 / C1）均在所引事实的 `entities` 范围内。模型输出的 `basis` 在案例 2 中标为 `fact`（去耦电容被移除是事实），影响部分使用了“可能/若/需确认”措辞。
- **规则下限不被压低**：案例 1 的模型自评 `ai_overall_risk=medium`，与规则下限 `medium` 一致；未出现模型把结果说成“低风险”的情况。
- **token 用量 / 模型标识**：`report.json` 中保存了 `ai.usage`、`ai.model_requested=deepseek-chat`、`ai.model=deepseek-flash`。厂商实际返回的模型标识与请求名不同，本记录按响应原样记录，不推断其版本号。
- **无 Key 降级（实际 CLI 运行）**：使用仅缺 Key 的临时 env 文件运行快照模式，退出码 2；`docs/runs/degraded-no-key/` 中 `mode=degraded`、`ai.status=degraded`、`overall_risk=medium`，确定性事实仍完整输出，AI 小节给出缺失变量与恢复提示。未产生网络请求。
- **未测事项（不声称）**：未测试 DeepSeek 的 reasoner 模型；未测试其他厂商；未实测真实网络超时/HTTP 429 在 CLI 中的降级（本地 HTTP stub 单测覆盖 401/503/网络错误路径）；未测试真实多页/层次化工程。

## 其他厂商复现模板（待有额度时填）

与上面完全相同的快照、提示词与命令，只切换 `.env`（或用 `--env-file .env.<vendor>`）：

| 厂商 | 请求模型 | 实际返回模型标识 | 案例 1 | 案例 2 | 用量 | 备注 |
|---|---|---|---|---|---|---|
| （未测试） | | | ⬜ | ⬜ | | |
