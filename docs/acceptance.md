# RevCheck 目标验收表

> 本表把立项时的承诺逐项映射到可复现的证据。状态标记：✅ 已完成并有证据；🟡 部分完成/待真实环境补证；⬜ 尚未完成。每次里程碑更新本表；最终提交前应全部有结论。

更新时间：2026-12-17（开发中，持续更新）

| # | 立项目标 / 交付要求 | 可核验标准 | 状态 | 证据 / 复现方式 |
|---|---|---|---|---|
| 1 | 赛事期间新立项、选题真实 | 报名立项已提交并审核通过 | 🟡 | 主人已确认提交报名（2026-12-17，AI Agent 赛道）；**官方审核结果/群通知待本人确认**，如需修改立项信息按页面/群指引处理 |
| 2 | 实质接入嘉立创EDA（`lceda-pro` CLI / `.eprj3`） | 无头会话打开真实 `.eprj3`，调编辑器 API 导出网表/BOM/DRC；只读、不写回工程 | ✅ | `examples/snapshots/revcheck-*.json` 的 `backend` 为 `lceda-cli` + `4.1.60.198f38ab`；四个示例工程与离线报告由实时提取生成；`revcheck/lceda.py` 在临时副本上操作 |
| 3 | 规范化快照正确 | 网表引脚→网络、BOM 字段、DRC 条目、内部 UUID 剔除、BOM 合并位号展开 | ✅ | `tests/test_snapshots.py`；`examples/snapshots/revcheck-base.json`（4 器件、3 网络、4 行 BOM） |
| 4 | 确定性差异引擎 | 参数、封装、料号、器件增删、BOM 收录、引脚改接、网络合并/拆分、仅改名、DRC 新增/消除均被覆盖；BOM 行号变化与 DRC 同步噪声不误报 | ✅ | `tests/test_diff.py`（11 项）；`examples/run_cases.py` 三个真实案例全部 PASS |
| 5 | 三个可运行测试案例 | 案例 1 参数 330R→33R；案例 2 删去耦电容 C1；案例 3 仅改网络名；预期结果明确 | ✅ | `python examples/run_cases.py` 输出见 `docs/runs/unit-tests.txt`；离线报告在 `examples/reports/offline-*`；真实模型报告在 `docs/runs/deepseek-param/`、`docs/runs/deepseek-decap/`、`docs/runs/deepseek-rename/` |
| 6 | AI 是核心能力且接入真实大模型（AI Agent 赛道必备） | 同一版本在至少一家厂商的真实模型上跑通并留存运行记录 | ✅ | DeepSeek API 实测通过：请求 `deepseek-chat`、响应 `model=deepseek-flash`；案例 1 接受 2 条 findings/拦截 0、最终风险中；案例 2 接受 1/拦截 0、最终风险中；记录与 token 用量见 `docs/model-validation.md`、`docs/runs/deepseek-param/`、`docs/runs/deepseek-decap/` |
| 7 | AI 结论可验证（每条 finding 有证据） | 缺证据/假编号/越界位号/空泛结论被拦截；规则下限不被 AI 压低；被拦截理由可见 | ✅ | 实现与单测：`tests/test_grounding.py`、`tests/test_llm.py`、`revcheck/grounding.py`；真实 DeepSeek 两次运行被拦截 0 条、所有 findings 均引用真实存在的 E001（见 `docs/runs/deepseek-*/report.json`）；被拦截理由在报告第 4 节 |
| 8 | 模型可切换、多厂商兼容性 | OpenAI 兼容接口可配置；记录实测通过的厂商/模型版本，未测不虚报 | 🟡 | 接口与配置已完成（`revcheck/llm.py`、`.env.example`）；**实测通过 1 家：DeepSeek（响应模型 `deepseek-flash`，请求 `deepseek-chat`）**；其他厂商未测、不计入通过数量；记录见 `docs/model-validation.md` |
| 9 | 异常与降级处理 | 缺 Key/网络/HTTP 错误/非法 JSON 时仍产出确定性报告并给出明确原因；缺文件/非法工程给出可读错误 | ✅ | 缺 Key 降级真实运行：退出码 2，`docs/runs/degraded-no-key/report.json`（mode=degraded，事实保留）；`tests/test_llm.py`（401 不重试、503 重试一次、两次非法 JSON、降级函数）；`tests/test_report.py` 降级渲染；真实网络超时/429 未实测（仅本地 stub 与单测） |
| 10 | 开源交付：中文 README、安装/运行步骤 | 新用户能照 README 复现案例 | 🟡 | `README.md` 初稿完成；发 GitHub 前做一次干净目录复现 |
| 11 | 开源交付：目标验收表 | 本文件 | ✅（持续更新） | `docs/acceptance.md` |
| 12 | 开源交付：≥3 个可运行测试案例 | 仓库自带案例、命令与预期结果 | ✅ | `examples/run_cases.py`、`tests/`、README 第 6 节 |
| 13 | GitHub 公开仓库与真实连续提交记录 | 赛事期间新建公开仓库；从启动起保留连续提交，不能截止前一次性上传 | ✅（持续提交中） | 公开仓库 <https://github.com/saibotanguaishou/revcheck>；`main` 已推送 5 个提交（`a1c8578` → `8152e6d`），`private=false`；验证记录见 `docs/runs/github-publish.txt`；后续里程碑继续推送 |
| 14 | 项目演示视频 | 展示使用场景、真实输入/操作/可核验结果、条件变化/异常处理、完成情况与限制 | ✅ | ① GitHub Release `v0.1.0-demo` <https://github.com/saibotanguaishou/revcheck/releases/tag/v0.1.0-demo>：`RevCheck_demo.mp4` 约 56.2 MB、4:58、1080p/24fps、中文合成旁白，是根据真实运行记录制作的讲解演示（非实时录屏，已如实标注）。② **补充实机录屏** `RevCheck_live_demo.mp4`（同一 Release 附加资产，约 1:17、1706x1066、20fps、无声终端实录）：真实桌面捕获，实时调用嘉立创EDA CLI 提取两个版本 + 真实 DeepSeek 审阅（最终中，1 finding/0 拦截，1,423 tokens，响应 deepseek-flash）；脚本随后执行仅重命名网络（已保存快照）案例并落盘（录屏末屏未显示该段完整结果，详见 `docs/runs/live-recording.txt`）。Release 简介与 README 均含 `#嘉立创EDA AI生态热身赛`；记录：`docs/runs/video-publish.txt`、`docs/runs/live-recording.txt` |
| 15 | 真实工程回归 | 至少一个非玩具/较大真实 `.eprj3` 工程可被提取并审阅 | 🟡 | 官方 AI 徽章工程（294 器件、74 网络、294 行 BOM）已用最终 CLI 实测导出成功：无 DRC 17.7s、含 DRC 29.9s；发现 `Import Changes` 同步噪声并已从 DRC 差异中过滤（复现记录：`docs/runs/badge-snapshot.txt`）。真实两版本差异审阅尚未做 |
| 16 | 最终提交前独立复核 | 从干净副本按 README 重跑单测 + 3 案例 + 真实模型案例；核对仓库公开、README 话题、视频话题 | ✅（提交前最终版本仍需再跑一次） | 从公开 GitHub API zipball 下载干净归档（main@`848018d`）后重跑：55 项测试 OK、3 案例 PASS、DeepSeek 真实审阅 exit 0（live，deepseek-flash，2 findings / 0 rejected，最终中）；记录见 `docs/runs/clean-archive-verify.txt`。远端 clone 经代理两次 TLS 中断，改用公开 zipball 成功 |

## 已完成的可复现证据（截至 2026-12-17）

| 检查 | 结果 | 位置 |
|---|---|---|
| 单元测试 | 55 项通过（0.5s 左右） | `python -m unittest discover -s tests -t . -v` |
| 三个确定性案例 | 3/3 PASS | `python examples/run_cases.py` |
| 实时 CLI 快照（四个示例工程） | 成功；每个约 15–17 秒（含 DRC） | `examples/snapshots/`；`examples/reports/offline-*/report.json` 中 `backend` |
| 实时路径模式（base→param/decap/rename） | 成功；离线报告已生成 | `examples/reports/offline-param/`、`offline-decap/`、`offline-rename/` |
| Git 模式（两 commit 测试仓库，工程目录跨版本改名） | 成功；事实正确（R1 Comment 330R→33R） | `docs/runs/git-mode-param/`（真实 CLI 提取、含 DRC、HEAD~1→HEAD） |
| 真实大模型（DeepSeek） | 案例 1、2 成功（`status=ok`，模型响应 `deepseek-flash`，接受 2/1 条，拦截 0）；案例 3 未调用；缺 Key 降级退出码 2 | `docs/runs/deepseek-param/`、`deepseek-decap/`、`deepseek-rename/`、`degraded-no-key/`；记录见 `docs/model-validation.md` |
| GitHub 公开仓库 | `saibotanguaishou/revcheck`，`private=false`，默认分支 `main`，从 `a1c8578` 起持续推送（最新以远程 main 为准） | <https://github.com/saibotanguaishou/revcheck>；`docs/runs/github-publish.txt` |
| 演示视频（GitHub Release 资产） | `v0.1.0-demo` 已发布为公开 release；资产 `RevCheck_demo.mp4` 58,946,872 bytes，297.83s，含音视频轨；`RevCheck_live_demo.mp4` 2,015,695 bytes，76.5s，1706x1066 无声实机录屏；Release 简介含参赛话题 | <https://github.com/saibotanguaishou/revcheck/releases/tag/v0.1.0-demo>；`docs/runs/video-publish.txt`、`docs/runs/live-recording.txt` |
| 实机录屏对应运行 | 2026-12-17 20:27 +0800：实时 EDA CLI（临时副本）+ 真实 DeepSeek；最终风险中，1 finding / 0 rejected，1,423 tokens，模型响应 `deepseek-flash`；仅重命名案例未调用模型 | `docs/runs/live-recording-param/`、`docs/runs/live-recording-rename/`、`docs/runs/live-recording.txt` |

## 最终提交前必须补齐（Checklist）

- [x] 活动页提交报名立项（2026-12-17 已提交，主人确认；官方审核结果待本人关注群/页面）
- [x] 创建 GitHub 公开仓库，推送本地连续提交；确认赛事期间公开可访问（<https://github.com/saibotanguaishou/revcheck>，公开，持续推送）
- [x] 完成活动页“提交作品”步骤（主人于 2026-12-17 确认已提交；报名≠作品提交；具体页面内容/提交编号以主人保存的页面或截图为准）
- [x] `.env` / `.github_token` 不进仓库；2026-12-17 `git grep` 扫描无 Key/Token 形态字符串（见 `docs/runs/github-publish.txt`）；每次提交前复核
- [x] 至少一家真实模型端到端运行成功并落盘 JSON/Markdown/日志（DeepSeek，`docs/runs/deepseek-param/`、`deepseek-decap/`；响应模型 `deepseek-flash`）
- [x] 制作并发布演示视频（GitHub Release v0.1.0-demo，简介含统一话题）；README 含统一话题。注：当前是依据真实运行记录制作的讲解视频（非实时录屏），如评审需要可补实时录屏版
- [x] 从公开 GitHub API zipball 下载干净归档并重跑：55 项测试、3 案例、DeepSeek 真实审阅全部通过（`docs/runs/clean-archive-verify.txt`）；提交前最终版本再跑一次
- [x] 核对 `docs/model-validation.md` 中每条“实测通过”都有对应运行记录（DeepSeek：param / decap / 无 Key 降级）
- [x] 活动页最终作品提交已于 2026-12-17 完成（主人确认，早于 2027-02-12 截止）；后续：关注审核/评审公示（2027-03-01 至 2027-03-08），评审期间保持仓库与视频公开可访问
