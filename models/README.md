# 模型源文件（models/）

> 依据第 4 课（项目分析建模讨论）要求建立：模型源文件（.mmd / .puml）入库 `models/` 目录，图随时重新生成——「为再生成而设计」。

## 目录结构

| 目录 | 图类型 | 对应文档 |
|---|---|---|
| [`class/`](class/) | 分析类图（7 张，图 3-1—3-7） | 《分析模型》第 3 章 |
| [`sequence/`](sequence/) | 分析级顺序图（5 张，图 4-1—4-5） | 《分析模型》第 5 章 |
| [`state/`](state/) | 状态机（3 张，图 5-1—5-3） | 《分析模型》第 6 章 |
| [`use-case/`](use-case/) | 用例图（3 张，图 3-1—3-3） | 《用例图与用例清单》第 3 章 |

文件名与文档图号一一对应，如 `class/AM-图3-2_入库与库位类图.mmd` ↔ 《分析模型》图 3-2。

## 再生成 PNG

本目录是**源**，`docs/design/diagrams/` 下的 PNG 是**渲染产物**。修改模型时先改这里的 `.mmd`，再重新生成 PNG：

```bash
# 安装 mermaid-cli（一次）
npm install -g @mermaid-js/mermaid-cli

# 逐张渲染（示例）
mmdc -i models/class/AM-图3-2_入库与库位类图.mmd -o docs/design/diagrams/AM-图3-2_入库与库位类图.png -b white -s 2
```

## 维护约定

- 分析模型变更（改图）→ 先改 `models/` 源文件 → 重新渲染 PNG → 同步更新《分析模型》/《用例图与用例清单》文档与《需求追踪矩阵》。
- 图中类名、关系、多重性必须与《分析模型》第 2—7 章表格一致；未定义的业务概念不得上墙。
- 用例图源文件为 Mermaid flowchart 近似（Mermaid 无原生用例图语法），«include»/«extend» 关系以虚线箭头标注；如需正式 UML 用例图，可另配 PlantUML（.puml）源文件。
