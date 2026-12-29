# 项目改造规划书 · CodeJudge 评测体系与综合能力升级

> 版本：v1.0 ｜ 日期：2026-12-20 ｜ 状态：生效（仅项目改造规划，不含其他规划类型）
> 适用项目：`D:\1\CodeJudge`（分布式在线编程评测平台，8 个可运行服务，MIT）
> 配套文档：`docs/PLAN.md`（项目主规划）、`docs/ROADMAP.md`、`docs/ARCHITECTURE.md`、`docs/API-REFERENCE.md`、`docs/ai-eval/RUBRIC.md`、`docs/ai-eval/report-20261110.md`、`docs/quality/TEST-REPORT.md`、`docs/review/TESTABILITY-REVIEW-20261107.md`
> 日期口径：本文件日期为 v1.0 定稿日；周次按 **2026-12-21 起 16 周**估算，春节前后（W7–W8）留缓冲，具体以实际排期为准（TODO-1）。

---

## 0. 摘要

**改造定位**：保留 CodeJudge 现有编程测评核心（判题沙箱、MQ 异步链路、幂等、竞赛榜单、网关鉴权），在其上补齐两块短板——**评测质量的可度量能力（检索层 + 生成层 + 系统层）** 与 **评测前后的学习/教学闭环（反馈、统计、交互）**，把项目从“能判题的 OJ”升级为“可度量、可回归、可演示的综合评测平台”。

**路线决策**：原地增量改造，不重建。判题、沙箱、竞赛、网关、监控链路零改动；新增代码集中在 `judge-ai`、评测工具链、前端页面与评测数据表。

**改造前现状（已核对代码与文档）**

| 域 | 现状 |
|---|---|
| 判题核心 | 4 语言沙箱、MQ 集群、幂等（Redis + 唯一索引）、死信对账、故障转移、重判、草稿；但 `problem.submit_count/accepted_count` 无代码写入点（暂缓项 P4） |
| 竞赛/榜单 | ACM/IOI、封榜快照、终榜重建、ZSet 实时榜、WS 推送；无作业/练习集类型，`contest` 无 `type` 字段 |
| AI 与 RAG | pgvector 双路召回（topK=4 / historyTopK=3）、SSE 点评、降级模板、知识上传与切片预览、`RETRIEVAL` 事件推 `sources`；但演示知识库仅 **5 片且为 bigram 伪向量**，`minScore=0.0` 阈值关闭，无检索指标、无 groundedness、无 RAG 消融、无引用正文高亮 |
| 质量评测 | RUBRIC v3 四维（事实 4.07 / 可执行 2.98 / 相关 3.97 / 安全 4.87，40 条基线）、沙箱真实编译规则引擎、evidence 逐字校验、`judgement_invalid` 10 条；但人类 κ 未执行（仅脚手架）、评测未进 CI |
| 前端与统计 | 18 条路由、暗色主题、代码编辑器、SSE/WS 组合式函数；无用例 diff 视图、无错题本/学习报告、无教师题目看板、无评测报告页 |
| 工程与测试 | compose 全量编排、TLS compose、监控栈、CI、JaCoCo 30% 门禁；但 `problem` 单测 1 个 / `submission` 2 个 / `ai` 4 个，可测性 26 项中 20 项未验证，API 文档存在 A-01~A-06 契约冲突，无远端 git 回滚点 |

---

## 1. 改造目标

### 1.1 总目标

在不动判题核心的前提下，把 CodeJudge 改造成**带自动化质量度量与完整反馈闭环的综合评测平台**：检索准不准、点评好不好、有没有依据、改动后有没有退化，全部有指标、有报告、有门禁、可演示。

### 1.2 量化目标（逐项验收）

| # | 指标 | 现状 | 目标 | 验证方式 |
|---|---|---|---|---|
| G1 | 知识库规模与质量 | 5 片、3 题、伪向量 | ≥ 36 片，覆盖 9–12 题 × 4 类来源（STATEMENT / EDITORIAL / ERROR_PATTERN / TAG_NOTE），真实 embedding | `GET /ai/knowledge/count` ≥ 36；每题 `countByProblem` ≥ 3 |
| G2 | 检索评测集 | 0 | ≥ 60 条 query（5 类 verdict × 9 题），chunk 级 gold + 相关性分级 | PG `rag_eval_case` 覆盖率检查通过 |
| G3 | 检索指标 | 无 | Hit@1/3/4、Recall@4、MRR、nDCG@4、无命中率，dense 基线 + 策略对照 | `scripts/eval-rag-retrieval.py` 一条命令出报告，退出码 0 |
| G4 | 阈值/参数标定 | `minScore=0.0`，topK/chunkSize 凭经验 | 扫描表 + 选定值写回 `judge-ai/application.yml` 并留注释 | 配置可见选定值，报告含对照表 |
| G5 | 生成层评测 | RUBRIC v3 四维 | RUBRIC v4：新增 groundedness + 引用可追溯校验（v3 不修改，旧报告留档） | `docs/ai-eval/RUBRIC-v4.md`、新报告含“有依据率” |
| G6 | RAG 消融 | 无 | 同批 ≥ 40 条样本有/无 RAG 的四维 + groundedness 差值表 | `eval-ai-quality.py --no-rag` 与默认模式各跑一次并落盘 |
| G7 | 人类校准 | 脚手架就绪，未执行 | 30 条 × 2 人独立打分，二次加权 κ 每维 ≥ 0.6（不达标如实标注） | `docs/ai-eval/human/` 两份 CSV + κ 报表 |
| G8 | 评测门禁 | 无 | 评测退出码接入 CI（先 report-only 一周，再 blocking） | 人为改坏 Prompt 被流水线拦截的日志 |
| G9 | 系统回归与正确性 | 判题链路有验收脚本 | 改造后 `verify-p3/p4/p5.py` 全部通过；`problem.submit_count/accepted_count` 有写入点并与库一致 | 脚本输出 + 提交一次后计数增量断言 |
| G10 | 交付与可演示 | 无统一入口 | 一条命令跑全套评测并生成报告；改造点、接口、配置同步文档 | `scripts/run-eval-all.*` 一键脚本，记录可复跑 |
| G11 | 反馈与体验（P1） | 无 diff 视图/无引用高亮/无看板 | 提交详情可看非隐藏用例 diff；点评正文 `[n]` 高亮 + 来源卡；新增统计接口与看板 | 页面截图 + 接口断言 |
| G12 | 测试补强 | 新增模块少测；20/26 可测性缺口未验证 | 新增代码单测覆盖 ≥ 50%；可测性缺口闭环 ≥ 80% | JaCoCo 报告 + 缺口复核表 |

---

## 2. 改造范围

### 2.1 范围内

| 模块 | 改造内容 | 落点 |
|---|---|---|
| 知识供给 | 知识库扩容与真实向量重灌；切片 preview 自检；覆盖度查询 | `scripts/reset-demo-data.py`、`/ai/knowledge/upload`、`judge-ai` |
| 检索评测 | `rag_eval_case` 表与标注规范；检索评测脚本；dense 基线；阈值/参数扫描；（可选）`pg_trgm` + RRF 混合召回对照 | PG `judge_ai`、`scripts/eval-rag-retrieval.py`、`KnowledgeVectorRepository`、`application.yml` |
| 生成评测 | RUBRIC v4（groundedness、引用可追溯）；RAG 消融；无效判定率披露 | `docs/ai-eval/`、`scripts/eval-ai-quality.py`、`ai_review` 加列（Flyway 迁移） |
| 可信度与门禁 | 双人独立标注与 κ；评测结果落库；`/ai/eval/*` 只读接口；CI 门禁 | `docs/ai-eval/human/`、`rag_eval_run` / `eval_report`、`judge-ai`、`.github/workflows/ci.yml` |
| 反馈与交互 | 提交详情用例 diff；编译信息展示；点评 `[n]` 引用高亮 + 来源卡；SSE `ERROR.code` 契约；API 文档 A-01~A-06 修正 | `judge-web`（`SubmissionDetailView.vue`、`AiReviewPanel.vue`）、`docs/API-REFERENCE.md` |
| 统计基础 | 修复 `problem` 计数写入点或建 `problem_stat`；补 `(problem_id, verdict)` 索引；按角色统计接口 | `judge-submission` 终态消费处、`judge-problem`、`sql/init.sql` |
| 测试与部署 | 回归脚本纳入 CI 可选 job；评测脚本纯函数单测；vscode/CI 依赖扫描阻断；备份定时化 | `scripts/`、`pytest`/`unittest`、`.github/workflows/ci.yml` |

### 2.2 范围外（本期明确不做，写入 `ROADMAP` 或后续优化）

- 判题核心链路（沙箱镜像、MQ 判题、幂等、竞赛榜单、网关鉴权、监控栈）；
- `docs/ROADMAP.md` 中期/远期项：代码相似度检测、special judge、subtask、多租户、K8s、OpenTelemetry；
- `docs/LAUNCH-CHECKLIST.md` 暂缓项：refresh token 轮换/吊销、Python 语法错误预检、Java 堆内 MLE；
- 错题本、班级作业、题解讨论等大颗粒教学模块——列 §8 后续项，仅在 §4 全部节点提前完成时择一启动。

### 2.3 改造原则

1. **核心零改动**：不改判题语义与沙箱隔离策略；改动用开关或只加列/加表，保证可回退；
2. **只加不删**：数据库迁移只 `ADD COLUMN` / `CREATE TABLE`，不删改既有列；RUBRIC 只另起版本不改旧版；
3. **先度量后调优**：先有基线报告，再改参数/策略，否则没有对照；
4. **一条命令可复现**：所有报告必须有对应脚本、固定退出码、结果落盘。

---

## 3. 阶段安排（16 周）

> 起点 2026-12-21（周一）；W7–W8 覆盖春节，为缓冲周；周次调整只平移日期，不改阶段顺序与退出标准。

| 阶段 | 周次（参考日期） | 核心任务 | 退出标准 |
|---|---|---|---|
| **A · 基线复现与知识供给** | W1–W3（12-21 ~ 01-10） | 复现 20261110 评测基线（40 条口径）；定 `rag_eval_case` schema 与检索指标定义；编写 9–12 题 × 4 类知识切片入库并换真实 embedding；抽检检索 | 基线复现记录入 `docs/ai-eval/`；G1 达成（≥ 36 片、9 题覆盖） |
| **B · 检索层评测** | W4–W6（01-11 ~ 01-31） | 构造 ≥ 60 条评测 query 并完成 chunk 级标注（含分级）；实现 `eval-rag-retrieval.py`；跑 dense 基线；无命中/错召回误差分析 | G2、G3 达成；基线报告一键可复现，退出码 0 |
| **C · 标定与策略对照** | W7–W9（02-01 ~ 02-21，**春节缓冲**） | `minScore`/`topK`/`chunkSize` 网格扫描；选定值写回配置；（可选）`pg_trgm` + RRF 混合召回与 rerank 对照；记录时延影响 | G4 达成；对照表入报告；选型理由可追溯 |
| **D · 生成层评测与消融** | W10–W12（02-22 ~ 03-14） | RUBRIC v4 定稿（先定稿再跑）；`ai_review` Flyway 迁移加列；脚本支持 `--no-rag`；同批样本跑有/无 RAG 与旧/新口径对照；坏例归类更新 | G5、G6 达成；报告含差值表与失败模式分布 |
| **E · 可信度、门禁与反馈改造** | W13–W14（03-15 ~ 03-28） | 30 条双人标注与 κ；评测结果入库 + `/ai/eval/*` 只读接口；CI 门禁 report-only → blocking；`verify-p3/p4/p5` 回归；提交详情 diff + 引用高亮 + 来源卡；API 契约修正 | G7、G8、G9 达成；κ 报告、拦截日志、页面截图留档 |
| **F · 统计基础与收尾** | W15–W16（03-29 ~ 04-11） | 修复 `problem` 计数写入点/`problem_stat`；补索引与统计接口；单测补齐；依赖扫描改阻断；备份定时化；一条命令跑全套评测；更新文档与 CHANGELOG | G10–G12 达成；演示脚本可复跑；`CHANGELOG.md` 与 `API-REFERENCE.md` 同步 |

**持续项**：每项改动记 `CHANGELOG.md`；新增接口同步 `API-REFERENCE.md`；每阶段末在 `docs/PROGRESS-REFORM.md` 记一行（做了什么 / 证据 / 下周）。

---

## 4. 关键节点（Milestones）

| 节点 | 时点 | 判据（可检查） | 证据落点 |
|---|---|---|---|
| **M1 基线复现 + 知识库就绪** | W3 末 | 旧基线可复跑；`count ≥ 36`，9–12 题覆盖，真实向量 | 基线记录、`/ai/knowledge/count` 返回 |
| **M2 检索基线冻结** | W6 末 | 评测集 ≥ 60 条；dense 基线报告（Hit@K / Recall@4 / MRR / nDCG@4 / 无命中率） | `rag_eval_run` 记录 + `docs/ai-eval/rag-retrieval-YYYYMMDD.md` |
| **M3 参数与策略定稿** | W9 末 | 扫描表 + 选定配置提交；时延不劣化 | `application.yml` diff + 报告 |
| **M4 生成层结果冻结** | W12 末 | RUBRIC v4 + 消融差值表 + 新基线报告 | `docs/ai-eval/RUBRIC-v4.md`、`report-YYYYMMDD.md` |
| **M5 可信度、门禁与反馈就绪** | W14 末 | κ 每维 ≥ 0.6（或如实标注）；CI 拦截演示；回归脚本通过；diff/引用高亮可用 | `human/` CSV、κ 报告、CI 日志、截图 |
| **M6 改造收尾** | W16 末 | 统计计数正确；单测达标；依赖扫描阻断；一条命令出全套报告 | 回归输出、JaCoCo、演示脚本 |

---

## 5. 交付成果清单

| 类别 | 成果 | 位置 | 验收 |
|---|---|---|---|
| 文档 | 本改造规划书 | `docs/PROJECT-REFORM-PLAN.md` | 本文件 |
| 文档 | RUBRIC v4、检索评测报告、生成评测报告 | `docs/ai-eval/` | 与旧版并存留档 |
| 文档 | 改造说明与演示脚本 | `docs/REFORM-SUMMARY.md`（或 `docs/REFORM-DEMO.md`） | M6 可复跑 |
| 数据 | `rag_eval_case` 评测集（≥ 60 条，含 gold 与分级） | PG `judge_ai` + 导出 CSV | 可复现、可审阅 |
| 数据 | 检索 run、消融 run、人工标注 CSV + manifest | `rag_eval_run` / `eval_report` / `docs/ai-eval/human/` | 每个数字可回溯 |
| 代码 | `eval-rag-retrieval.py` | `scripts/` | 一条命令出报告，退出码 0 |
| 代码 | `eval-ai-quality.py` 扩展（groundedness、`--no-rag`、门槛退出码） | `scripts/` | 旧行为向后兼容 |
| 代码 | `judge-ai` 改动（检索/阈值/引用/评测接口）与 Flyway 迁移 | `judge-ai/`、迁移目录 | 单测 + 回归通过 |
| 代码 | 统计写入点修复、统计接口、索引 | `judge-submission`、`judge-problem`、`sql/` | 提交一次计数增 1 |
| 代码 | 提交详情 diff、引用高亮、来源卡 | `judge-web/` | 截图留档 |
| 代码 | CI 门禁 job 与回归 job | `.github/workflows/ci.yml` | report-only → blocking |
| 配置 | `cj.rag.*` 标定值 | `judge-ai/src/main/resources/application.yml` | 注释含依据与日期 |

---

## 6. 风险登记表

| # | 风险 | 触发信号 | 影响 | 应对 / 预案 |
|---|---|---|---|---|
| R1 | LLM judge 自评偏差 | κ 不达标 / judge 与被测同供应商 | 评测结论可信度不足 | 被测与 judge 分供应商；人工子集 κ 校准；报告如实披露边界；不宣称“准确率” |
| R2 | 评测集标注主观、标准漂移 | 两人对同一 chunk 判分分歧大 | 检索指标失真 | 先写标注规范（0/1/2 三级）再标；抽 20% 双人复核；分歧以题解原文裁决 |
| R3 | 样本量小、覆盖窄（40 条 / 9 题 / 仅 Java） | 置信区间过宽 | 结论代表性被质疑 | 扩样到 ≥ 100 条；覆盖 4 语言；报告“局限说明”逐条写明；可执行性仅 Java 如实标注 |
| R4 | LLM / Embedding API 不稳定、限流或费用超支 | 调用失败率上升、`judgement_invalid` 异常增多 | 实验中断、成本失控 | 结果落盘缓存、失败重试 1 次、`temperature=0`；先小规模冒烟；估算调用次数与预算 |
| R5 | 排期被春节/其他事务挤压 | W7–W8 净进度 < 30% | 延期 | 春节设缓冲周；P0 优先，P1 可裁量（引用高亮、接口可让位）；每阶段留 2 天机动 |
| R6 | 知识切片质量差 | 检索无命中率高、gold 稀缺 | 评测集难构造、指标偏低 | 先做 9 题 × 4 类最小集；`/ai/knowledge/preview` 自检；用误差分析反推补哪些知识 |
| R7 | 评测门禁误伤正常开发 | blocking 后频繁红灯 | 拖慢迭代 | 先 report-only 一周看分布，再把门槛设为“劣化不超过基线 − ε” |
| R8 | 隐藏用例 / 学员代码进入评测集或报告 | 样本含隐藏用例输入或他人源码 | 合规与隐私事故 | 评测集只用题面、公开样例、判题结论与错误模式；样本 ID 脱敏；报告中不出现隐藏用例内容 |
| R9 | 迁移或改配置破坏现有库/服务 | Flyway 迁移失败、`verify-p5.py` 失败 | 系统不可用 | 只加列/加表不删改；先在副本库验证；回归脚本作为退出条件；配置改动可一键回退 |

---

## 7. 任务与阶段映射（执行时按此勾选）

> 勾选规则沿用 `docs/quality/tasks.md`：`[ ]` 未开始 · `[-]` 进行中 · `[x]` 已完成（有命令证据）· `[!]` 阻塞；**未真实执行验收命令的项不得标 `[x]`**。

| 阶段 | 任务项 |
|---|---|
| A | 基线复现；`rag_eval_case` schema；知识库扩容 ≥ 36 片 + 真实 embedding；检索抽检 |
| B | 评测集 ≥ 60 条标注；`eval-rag-retrieval.py`；dense 基线报告；误差分析 |
| C | `minScore`/`topK`/`chunkSize` 扫描；写回配置；（可选）`pg_trgm` + RRF 对照 |
| D | RUBRIC v4 groundedness；`ai_review` 迁移；`--no-rag` 消融；新基线报告 |
| E | 双人 κ；`/ai/eval/*` 接口；CI 门禁；回归脚本；提交 diff；引用高亮；API 修正 |
| F | 计数写入点/`problem_stat`；索引；统计接口；单测补齐；依赖扫描阻断；备份定时化；演示脚本 |

---

## 8. 后续可优化项（不在本期）

| 优先级 | 项 | 说明 |
|---|---|---|
| 高 | 可执行性规则引擎扩语言 | 目前仅 Java 代码块（`javac`），Python/C++/Go 记中性 3 分；可加 `py_compile` / `g++ -fsyntax-only` 档位 |
| 高 | 学习闭环 | 错题本、知识点掌握度、学生/教师统计看板、班级作业（复用判题与榜单）、题解与讨论区 |
| 中 | 评测增强 | 多 judge 集成去偏、在线 A/B、失败模式自动聚类、评测集从真实 `ai_review` 回流扩充 |
| 中 | 检索增强 | `pg_trgm` + RRF 混合召回、交叉编码重排、query 改写、按知识点/难度元数据过滤 |
| 中 | 质量治理 | 代码相似度检测（ROADMAP 首项，复用 pgvector）、special judge、subtask 部分分 |
| 低 | 平台工程 | OpenTelemetry、`cj_judge_e2e_seconds` 埋点、JSON 日志、K8s、多租户、refresh token 吊销、Python CE 预检、Java MLE |

---

## 9. 待办与变更记录

**TODO**

- [ ] TODO-1：以实际排期校准 16 周日期（当前按 2026-12-21 起估算，W7–W8 为春节缓冲）。
- [ ] TODO-2：与导师/团队确认“评测体系改造”范围与优先级后冻结 v1.0 范围（范围外项不得临时插入本期）。

**变更记录**

| 版本 | 日期 | 变更 | 说明 |
|---|---|---|---|
| v1.0 | 2026-12-20 | 初稿 | 仅项目改造规划：依据 CodeJudge 现状代码核对结果与《综合评估》P0/P1/P2 清单；已移除所有非项目改造类规划内容 |
