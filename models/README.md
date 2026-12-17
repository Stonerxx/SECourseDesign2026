# 模型源文件（models/）

> 依据第 4 课（项目分析建模讨论）要求建立：模型源文件（.mmd / .puml）入库 `models/` 目录，图随时重新生成——「为再生成而设计」。

## 目录结构

| 目录 | 图类型 | 对应文档 |
|---|---|---|
| [`class/`](class/) | 分析类图（7 张编号图，图 3-1—3-7；另含 1 张补充总图 `分析类总图.mmd`） | 《分析模型》第 3 章 |
| [`sequence/`](sequence/) | 分析级顺序图（5 张，图 4-1—4-5） | 《分析模型》第 5 章 |
| [`state/`](state/) | 状态机（3 张，图 5-1—5-3） | 《分析模型》第 6 章 |
| [`use-case/`](use-case/) | 用例图（3 张，图 3-1—3-3） | 《用例图与用例清单》第 3 章 |
| [`design/architecture/`](design/architecture/) | 概要设计架构图（3 张：HD-图1-1—1-3） | 《概要设计》第 3 章 |
| [`design/er/`](design/er/) | 数据库逻辑 ER（2 张：DB-图2-1—2-2） | 《数据库设计》第 2 章 |

编号图的文件名与文档图号一一对应，如 `class/AM-图3-2_入库与库位类图.mmd` ↔ 《分析模型》图 3-2；设计阶段的图源位于 `design/architecture/` 与 `design/er/`，同样使用 Mermaid 源 + PNG 渲染产物。

**图 3-1 与补充总图的区别**：`class/AM-图3-1_分析类总览.mmd` 是文档图 3-1，只展示 10 个核心实体及其关系；`class/分析类总图.mmd` 是完整 37 类总图（14 实体 + 8 枚举 + 12 控制 + 3 服务），不占编号，供汇报和后续扩展使用，渲染产物为 `docs/design/diagrams/分析类总图.png`。

## 再生成 PNG

本目录是**源**，`docs/design/diagrams/` 下的 PNG 是**渲染产物**。修改模型时先改这里的 `.mmd`，再重新生成 PNG。本稿使用 **`@mermaid-js/mermaid-cli@12.2.0`** 重新渲染并核对（2026-12-17）。

```bash
# 安装 mermaid-cli（一次；固定版本）
npm install -g @mermaid-js/mermaid-cli@12.2.0

# 逐张渲染（示例）
mmdc -i models/class/AM-图3-2_入库与库位类图.mmd -o docs/design/diagrams/AM-图3-2_入库与库位类图.png -b white -s 2 -c models/config/mermaid-class.json
mmdc -i models/sequence/AM-图4-2_出库核销顺序图.mmd -o docs/design/diagrams/AM-图4-2_出库核销顺序图.png -b white -s 2 -c models/config/mermaid-sequence.json
mmdc -i models/state/AM-图5-1_包裹状态机.mmd -o docs/design/diagrams/AM-图5-1_包裹状态机.png -b white -s 2 -c models/config/mermaid-state.json

# 概要设计架构图 / ER 图（沿用类图字号配置）
mmdc -i models/design/architecture/HD-图1-2_逻辑架构.mmd -o docs/design/diagrams/HD-图1-2_逻辑架构.png -b white -s 2 -c models/config/mermaid-class.json
mmdc -i models/design/er/DB-图2-1_全局ER.mmd -o docs/design/diagrams/DB-图2-1_全局ER.png -b white -s 2 -c models/config/mermaid-class.json
```

- 类图使用 `models/config/mermaid-class.json`（字号 18）；顺序图使用 `models/config/mermaid-sequence.json`（字号 20）；状态机使用 `models/config/mermaid-state.json`（字号 26）；概要设计架构图与 ER 图沿用 `mermaid-class.json`。
- 如果本机没有 Chrome/Chromium，可加 `-p <puppeteer-config.json>` 指向本机 Edge/Chrome 的 `executablePath`；该配置文件含本机路径，不入库。
- 渲染后检查 `docs/design/diagrams/` 中的 PNG 是否覆盖全部图号，并同步更新文档与《需求追踪矩阵》。

## 维护约定

- 分析模型变更（改图）→ 先改 `models/` 源文件 → 重新渲染 PNG → 同步更新《分析模型》/《用例图与用例清单》文档与《需求追踪矩阵》。
- 图中类名、关系、多重性必须与《分析模型》第 2—7 章表格一致；未定义的业务概念不得上墙。
- 分析图按《分析模型》第 10 节控制抽象水位：类图只保留概念属性与职责，不写属性类型、函数签名、数据库字段级细节；顺序图保留业务消息与 `alt` 分支，不写实现级异常捕获。
- 用例图源文件为 Mermaid flowchart 近似（Mermaid 无原生用例图语法），«include»/«extend» 关系以虚线箭头标注；如需正式 UML 用例图，可另配 PlantUML（.puml）源文件。
