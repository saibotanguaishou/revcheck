# 真实模型实测记录

> 规则：同一作品版本、同一组测试快照与提示词下实测；记录厂商、模型名称/版本、运行命令、原始输出位置、用量与预期/实际结果。只把**实际跑通并检查过报告**的厂商计为「实测通过」；未获得额度的厂商不写入通过名单。

当前状态：**尚未进行真实厂商调用**（等待本地 `.env` 填入可用 API Key）。在完成至少一家真实模型的端到端实测前，本项目不声称任何“已验证兼容”的模型。

## 测试环境（待填）

- RevCheck 版本 / Git commit：
- 快照版本：`examples/snapshots/revcheck-*.json`（由 JLCEDA Pro 4.1.60 导出）
- 提示词版本：`revcheck/llm.py` 的 `SYSTEM_PROMPT`
- 时间（Asia/Shanghai）：
- 网络/环境：

## 实测矩阵

| 厂商 | 模型（名称+版本） | 接入方式 / BASE_URL | 案例 | 状态 | 预期要点 | 实际结果摘要 | 运行记录 |
|---|---|---|---|---|---|---|---|
| （待填） | | | | ⬜ 未测试 | | | |

状态取值：✅ 实测通过；❌ 实测失败（写明原因）；🟡 已调用但结果存在需人工处理的问题；⬜ 未测试。

## 记录模板

```bash
# 1) 准备（不提交 .env）
cp .env.example .env    # 填 REVCHECK_LLM_PROVIDER / KEY / BASE_URL / MODEL

# 2) 同一组案例、同一版本
python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-param.json \
  --notes "为降低灯珠亮度，将限流电阻 R1 由 330R 调小到 33R" \
  --out docs/runs/<vendor>-param
python -m revcheck review \
  --base-snapshot examples/snapshots/revcheck-base.json \
  --head-snapshot examples/snapshots/revcheck-decap.json \
  --notes "去掉输入去耦电容 C1，评估是否可以省料" \
  --out docs/runs/<vendor>-decap
```

每次运行记录：

- 退出码；`report.json` 中 `ai.status`、`ai.provider`、`ai.model_requested`、`ai.model`、`ai.usage`、`ai.rule_risk`、`ai.ai_overall_risk`、`overall_risk`；
- `findings` 数量、被拦截数量；逐条检查：是否引用真实证据、是否只使用证据中的位号与数值、推断措辞是否恰当；
- 与预期要点对照：是否指出参数变更/去耦移除的主要风险；改名案例是否未调用模型且无误报；
- 截图或纯文本日志归档到 `docs/runs/`（不包含 API Key）。

## 已知限制（所有厂商共用）

- 提示词要求“只输出 JSON”，但不强制使用 `response_format`（部分厂商/模型不支持）；若两次 JSON 解析失败会降级为确定性报告（退出码 2），该次不计为通过。
- 不同厂商的模型对中文工程术语与“推断 vs 事实”的把握可能不同；若出现越界位号，`grounding.py` 会拦截，但语义级误判仍可能发生，需人工检查。
