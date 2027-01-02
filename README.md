# 校园快递驿站包裹管理系统 (Campus Parcel Station Management System)

> **当前状态（2027-01-02）**：`main @ baba635`，PR #54—#61 已合并，最新 CI 成功，本地 104 条测试通过；`v0.1.0` 已发布。M2（迭代一）已于 2027-01-01 关闭，9 条故事 Issue 全部关闭；M3 还有 5 条、M4 还有 5 条 Issue 未关闭。
> **版本**：`v0.1.0` 已发布；`v0.2.0`、`v1.0.0` 待创建　|　CI：[![CI](https://github.com/Stonerxx/SECourseDesign2026/actions/workflows/ci.yml/badge.svg)](https://github.com/Stonerxx/SECourseDesign2026/actions)
> **下一步**：收口 M3/M4，补 NFR-01 压测、测试报告和 Release，准备答辩材料；部署复验见[部署验证记录](docs/process/部署验证记录.md)，进度见 [冲刺阶段分工方案](docs/process/冲刺阶段分工方案.md)，风险见 [风险登记册](docs/process/风险登记册.md)，M2 见 [M2 收口检查单](docs/process/M2收口检查单.md)。

## 📖 项目简介
本项目旨在为高校快递驿站提供一套轻量级、高效率的**微型仓储管理系统（Mini-WMS）**。系统聚焦于包裹"到件之后"的驿站内部流转环节，通过数字化手段解决取件排队、错拿丢件、滞留件堆积及代取不便等真实痛点。

> **系统边界说明**：本系统仅负责包裹到达驿站后的入库、上架、通知、出库及异常处理环节，不涉及上游快递公司的揽收与干线运输，不涉及支付交易行为。

## 🎯 业务背景与痛点
1. **高峰期拥堵**：取件排队时间长，人工核对效率低。
2. **找件困难**：包裹乱堆放，缺乏库位管理，员工找件耗时。
3. **代取安全**：简单截图取件码容易泄露，缺乏可信的代取授权机制。
4. **异常件难追溯**：错件、漏件、滞留件缺乏状态跟踪与申诉流转机制。

## 🚀 运行说明（clone 即跑）

首次运行请安装更新后的依赖。已有旧版 SQLite 数据时请先阅读 [P0 验收和迁移说明](docs/test/P0验收与脱敏核查.md)，避免直接在旧库上初始化。下列步骤适用于本机开发，生产密钥和 HTTPS 见 [部署说明](docs/process/部署说明.md)。

```bash
cd server
pip install -r requirements.txt
python scripts/init_db.py          # 建表 + 种子账号/库位/配置
python scripts/seed_demo.py        # 可选：演示数据（3 件包裹入库上架）
uvicorn app.main:app --port 8000   # 访问 http://localhost:8000
```

- 演示账号：`stu20260001/stu123`（学生）、`proxy01/proxy123`（代取人）、`staff01/staff123`（员工）、`manager01/manager123`（站长）
- 接口文档：`http://localhost:8000/api/docs`（自动生成的 OpenAPI，契约见 docs/api/openapi.yaml）
- 部署说明（服务器/客户端/数据库/网络拓扑）：[docs/design/部署图.md](docs/design/部署图.md)
- 开发/演示用 SQLite（零安装）；生产预留 MySQL（ADR-0003）

## 📂 八类交付物索引（评分标准·资料齐全）

| # | 交付物 | 位置 | 状态 |
|---|---|---|---|
| 1 | 调研材料 | [docs/requirements](docs/requirements)（访谈、问卷、调研报告） | ✅ |
| 2 | 用户故事 Issue | [26 条故事 Issue（story 标签）](https://github.com/Stonerxx/SECourseDesign2026/issues?q=label%3Astory) + [用户故事清单](docs/requirements/用户故事清单.md) | ✅ |
| 3 | SRS Release | [SRS v1.1 Release（指导教师评审通过）](https://github.com/Stonerxx/SECourseDesign2026/releases) + [需求规格说明书 v1.3](docs/requirements/需求规格说明书（SRS）.md) | ✅ |
| 4 | 分析模型源文件 | [models](models)（Mermaid .mmd 源 + 渲染 PNG） | ✅ |
| 5 | 设计文档与 ADR | [docs/design](docs/design)（概要/详细设计、数据库、接口）+ [docs/adr](docs/adr)（ADR-0001—0011） | ✅ |
| 6 | 部署图 | [docs/design/部署图.md](docs/design/部署图.md)（服务器/客户端/网络拓扑） | ✅ |
| 7 | 测试计划与 CI 记录 | [docs/test/测试计划.md](docs/test/测试计划.md) + [.github/workflows/ci.yml](.github/workflows/ci.yml) + [Actions 记录](https://github.com/Stonerxx/SECourseDesign2026/actions) | ✅ |
| 8 | AI 使用报告 | [需求分析与建模阶段](docs/AI使用报告-需求分析与建模阶段.md) + [编码与测试阶段](docs/AI使用报告-编码与测试阶段.md) | ⚠️ 编码/测试阶段文档已建（ze913 台账已填），各人台账待回填定稿 |

- **版本 Tag**：`v0.1.0` Release 已发布（迭代一核心闭环）；`v0.2.0`（M3）与 `v1.0.0`（M4）尚未创建
- **Milestones**：[M2 迭代一 / M3 迭代二 / M4 迭代三](https://github.com/Stonerxx/SECourseDesign2026/milestones)（验收标准见 [迭代计划](docs/process/迭代计划.md)）
- **缺陷跟踪**：`bug` 标签 Issue，修复 PR 合并前 CI 必须转绿（约定见 [测试计划](docs/test/测试计划.md) 5 节）

## 📂 项目文档索引

- [x] [`docs/requirements`](docs/requirements)：需求调研报告、访谈与问卷、[用户故事清单 v1.0](docs/requirements/用户故事清单.md)、[SRS v1.3](docs/requirements/需求规格说明书（SRS）.md)、[需求追踪矩阵 v1.4](docs/requirements/需求追踪矩阵.md)
- [x] [`docs/design`](docs/design)：[用例图](docs/design/用例图.md)、[分析模型 v1.0](docs/design/分析模型.md)、[概要设计 v1.0](docs/design/概要设计.md)、[数据库设计 v0.1](docs/design/数据库设计.md)、**[详细设计 v1.0](docs/design/详细设计.md)**、**[部署图 v1.0](docs/design/部署图.md)**
- [x] [`docs/adr`](docs/adr)：架构决策记录（ADR-0001—0011，选定方案/理由/放弃备选）
- [x] [`docs/api`](docs/api)：[接口文档 v0.2](docs/api/接口文档.md)、[OpenAPI 契约](docs/api/openapi.yaml)
- [x] [`docs/process`](docs/process)：[需求变更管理流程](docs/process/需求变更管理流程.md)、**[迭代计划 v1.0](docs/process/迭代计划.md)**、**[设计评审记录](docs/process/设计评审记录.md)**、[冲刺阶段分工方案](docs/process/冲刺阶段分工方案.md)、[风险登记册](docs/process/风险登记册.md)、[M2 收口检查单](docs/process/M2收口检查单.md)、[迭代一回顾](docs/process/迭代回顾-迭代一.md)、**[项目章程 v1.0](docs/process/项目章程.md)**、[组内贡献度互评表](docs/process/组内贡献度互评表.md)
- [x] [`docs/test`](docs/test)：**[测试计划 v1.0](docs/test/测试计划.md)**（每里程碑测试矩阵 + 故事↔测试对照）
- [x] [`server`](server)：后端（FastAPI/SQLAlchemy，模块化单体 M1—M7）+ 前端 SPA + 104 条自动化测试 + CI 工作流
- [x] [`models`](models)：模型源文件（Mermaid .mmd，class/sequence/state/use-case/design 分目录）

## 🔁 需求变更通道
**改需求 = 开 Issue + 提 PR，不走口头。**
- 任何对 SRS、用例图、追踪矩阵的修改，先按 [`需求变更请求` 模板](.github/ISSUE_TEMPLATE/需求变更请求.md)（`变更` 标签）开 Issue，经评审后以 PR 落库，并同步写入 SRS《修订记录》与附录 B。
- 完整流程见 [`docs/process/需求变更管理流程.md`](docs/process/需求变更管理流程.md)。

---
*声明：本项目为软件工程课程设计项目（2026—2027 学年）。*
