# 演示视频脚本与分镜（草稿，待真实模型运行后录屏）

目标时长：3 分钟左右；不要求露脸/专业剪辑。视频简介必须包含 `#嘉立创EDA AI生态热身赛`。
录屏前检查：关闭无关窗口；终端字号足够大；不要显示 `.env`、API Key、个人路径之外的信息；先跑一遍确保模型可用。

## 0:00–0:20 场景与问题（10–20 秒口播 + 标题页）

- 口播：硬件改版常只改一个电阻、一个电容或一根线，却可能改变限流、去耦或电源裕量。`.eprj3` 能用 Git，但直接看 diff 只有 ID、坐标和序列化记录。AI 已经能快速改图，独立审阅却没跟上。RevCheck 就是改版提审前的独立审阅人。
- 画面：标题「RevCheck 改版审阅官」+ 一句定位；可并排显示 `.eprj3` 源文件的 diff 片段（密密麻麻）与最终报告的一行事实。

## 0:20–0:45 输入与预期（展示真实工程）

- 画面：用嘉立创EDA专业版打开 `examples/projects/demo-base` 和 `demo-param`（或直接显示两个工程文件树）。说明：小球板由 J1 输入、R1 330R 限流、C1 100nF 去耦、D1 红色 LED 组成；改版把 R1 从 330R 改成 33R。
- 字幕：输入 = 改版前/后 `.eprj3`；目标 = 查清改了什么 + 判断影响 + 给回归清单。

## 0:45–1:30 真实操作：一条命令（镜头给终端 + 实时结果）

- 命令（二选一，推荐先展示实时提取再切结果）：
  ```bash
  python -m revcheck review --base examples/projects/demo-base --head examples/projects/demo-param \
      --notes "为降低灯珠亮度，将 R1 从 330R 调小到 33R" --out reports/demo-param
  ```
  等待时可剪掉，字幕注明「lceda-pro 无头提取网表/BOM/DRC → 确定性差异 → 真实大模型审阅 → 接地校验」。
- 画面：终端输出摘要：最终风险「高/中」；确定性事实 1 条（关注）；模型厂商与模型名、接受结论条数、拦截条数。
- 备选（若实时无头出现超时）：改用仓库已保存的真实 CLI 快照运行
  ```bash
  python -m revcheck review --base-snapshot examples/snapshots/revcheck-base.json \
      --head-snapshot examples/snapshots/revcheck-param.json --notes "..." --out reports/demo-param
  ```
  口播如实说明快照是此前由同一 CLI 实时导出的。

## 1:30–2:15 打开报告，对照事实与 AI 判断

- 画面打开 `reports/demo-param/report.md`，依次指出：
  1. 顶部元信息：快照来源 `lceda-cli 4.1.60...`、DRC 已提取、最终风险（规则下限 + AI）；
  2. 第 2 节事实表：`E001 | 参数/属性变更 | 关注 | R1 的 Comment 从「330R」变为「33R」`；指出这条可以在 BOM/网表里逐项核对；
  3. 第 3 节 AI 意见：标题、`证据：E001`、`性质：工程推断`、影响（LED 电流可能显著增大）、建议（核对 LED/驱动额定值并实测）；强调 AI 不能引用证据外位号；
  4. 第 4 节拦截记录：如果本次真实模型产生了被拦截结论，展示并解释原因；若没有，随后演示一次人为注入的「幻觉输出」测试（见 2:15–2:40）。
- 画面切到 `report.json` 摘要中的 `rule_risk`、`ai_overall_risk`、有效 `findings`、`rejected`、`usage`。

## 2:15–2:40 条件变化与异常处理

- **改名不误报**：运行 `--head examples/snapshots/revcheck-rename.json`（或 snapshot 模式），展示报告：`E001 net_renamed（LED_A→LED_DRIVE，无电气影响）`，最终风险「无」，AI 未调用。
- **模型不可用降级**：演示一次缺少 Key/断网的运行（例如临时使用空的 env 文件），退出码 2；报告仍写出确定性事实表，并在 AI 小节标明降级原因与恢复方法；口播强调「事实不依赖模型」。
- **幻觉拦截（可选，若已准备）**：用测试用例/本地 stub 让模型输出「引用了不存在的 E999」或「引用了证据外位号 C1」，展示被拦截的结论与原因保留在报告第 4 节，而不会当成正式结论。

## 2:40–3:05 交付与边界

- 画面：README 的「已实现能力 / 3 个案例 / 证据接地与边界」；展示 GitHub 仓库目录（或 `git log --oneline` 连续提交）。
- 口播：已完成真实 EDA 接入、3 个可运行案例、单测；本版本实测通过的模型厂商/模型名（见 `docs/model-validation.md`）；诚实说明范围——只审网表/BOM/DRC 事实，不检查走线/热/SI/PI，不替代 sign-off；最终由工程师确认。
- 结尾字幕：仓库地址、话题 `#嘉立创EDA AI生态热身赛`、致谢嘉立创EDA CLI 与官方开源工具。

## 录屏前命令清单（按需）

```bash
# 单元测试 + 案例（几秒）
python -m unittest discover -s tests -t . -v
python examples/run_cases.py
# 真实模型三个案例（快照模式，约几十秒/需 Key）
python examples/run_reviews.py --outdir docs/runs/model-<vendor>
# 实时提取版本（需 EDA，约 30–45 秒；失败时按 README 故障排查重启无头会话）
python -m revcheck review --base examples/projects/demo-base --head examples/projects/demo-param --notes "..." --out docs/runs/live-param
```

录制建议：使用 OBS 或 Windows 录屏工具；1080p；先录终端命令与报告浏览，再剪掉长等待；不可伪造结果，若某步失败重录或如实说明。
