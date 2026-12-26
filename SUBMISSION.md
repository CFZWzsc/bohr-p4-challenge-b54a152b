# 讨论起草与科学边界守护台（TaolunGuard）提交说明

## 好任务

### 适用对象与场景
本技能面向科研论文撰写中“依据已有实验记录与合作者提纲起草讨论（Discussion）初稿”这一高频场景，重点解决大语言模型在学术写作中普遍存在的两类失真：一是在缺乏材料依据时习惯性堆砌“尽管存在诸多不可避免的局限”“仍需保持高度谨慎”等冗余防御性套话；二是把合作者提纲中标注为“待核实/是否受某因素影响”的开放性疑问直接误写成研究已经存在的缺陷，导致作者不得不逐句回溯实验记录返工清理。

### 典型输入与期望产出
- **典型输入**：包含研究任务说明与文体/字数范围的任务清单（兼容 `input.json` 自然正文模式与 `case.json` 结构化 `output_contract` 模式），以及同目录下的离线研究记录（`evidence.json`、`evidence.md`、`.txt`、`.csv`、`.tsv`）与合作者讨论提纲（`outline.md`）。
- **期望产出**：一份主张有据、边界清晰、语言自然且可直接供作者继续编辑的完整学术讨论正文（主响应纯正文，不包裹 JSON，不夹带来源表或自评表），同时在输出目录沉淀 `/app/output/discussion.md` 与紧凑的 `/app/output/result.json`（不超过 `22,528 B`）供执行器留档与契约核验。

### 明确不处理的情况
- 不执行联网文献检索，不引入输入材料之外的外部论文、DOI 或第三方基准数据。
- 不替作者捏造未测量的对照组、未报告的统计检验值或未完成的实验验证。
- 不擅自改写题面声明的锁定段落、授权外保留文本或忠实翻译内容，也不通过机械删除否定词/谨慎限定词来追求字面“更肯定”。

### 任务价值
学术讨论的质量取决于“证据力度与断言强度匹配”的精确性，而非靠空泛退让显得谦虚。在起草阶段就建立来源分诊与边界守护，既能显著减少作者后期清理虚假疑虑的核对成本，又能守住真实设计局限、阴性结果和统计功效窗口，避免“越删越错”引发的科学失真。

## 好作品

### 架构分工与文件组织
本技能采用“高信噪比中文指令 + 渐进式参考规则 + 轻量纯标准库分诊校核引擎”的独立架构，全部为 UTF-8 纯文本文件，零外部凭证与零网络依赖：
- `SKILL.md`：中文主入口（含合法 `name`/`description` YAML frontmatter），界定适用范围、四条起草红线、克制调用纪律、三步闭环与纯净正文交付规范。
- `references/epistemic_matrix.md`、`references/boundary_preservation.md`、`references/delivery_protocol.md`：按需加载的三份中文细则，分别覆盖六类认识状态分诊与提纲隔离、科学边界/阴性结果/功效窗口写法、以及自然正文与 `output_contract` 双模兼容与降级规范。
- `taolun_guard/`（独立四模块纯标准库 Python 引擎）：
  - `source_harvest.py`：兼容扫描 `input.json` / `case.json` 与 `materials/` 多格式材料（对可选 `.pdf` 解析依赖实施 `try...except ImportError` 隔离与纯文本降级，`.docx` 通过标准库 `zipfile` + `xml.etree.ElementTree` 无依赖读取）。
  - `epistemic_classifier.py`：基于声明式规则表将材料与提纲条目划分为六类认识状态（已核事实、限定结果、真实边界与阴性结果、未核实提纲疑问、后续研究衔接、冗余防御套话），提取量化锚点与待保护关键词。
  - `draft_inspector.py`：非阻断保真审校器，核查冗余套话残留、核心数值保真、未报告 `p` 值/外网引用拦截、关键边界与阴性结果留存、提纲疑问是否被误写为研究缺陷，以及正文是否混入 JSON 或表格。
  - `bundle_emitter.py`：生成紧凑中文工作简报 `/app/work/source_brief.md`（首轮绝不预写空 `result.json`），并在校核阶段以 `--autofix` 模式完成非阻断契约键提升、路径文件同步、正常稿 `status="answered"` 保护以及 `<= 22,528 B` 无损压紧。
- `scripts/taolun_cli.py` 与 `scripts/run_skill_safe.py`：面向 Agent 的 `brief` / `check` / `selftest` 命令行入口，以及面向离线三态回归验证的兼容包装器。
- `samples/biochar_field_dw01/`：自建的稻田秸秆生物炭两站点田间试验合成样例，用于离线演示与闭环验证。

### 核心步骤与复用方式
1. 运行 `python3 -B /skills/weekly-skill/scripts/taolun_cli.py brief --input /input --work /app/work --out /app/output` 解析新案例并生成 `/app/work/source_brief.md`（不预写空 `result.json`）。
2. 智能体对照简报与原始 `/input` 材料，单次直写纯净讨论正文至 `/app/output/discussion.md`。
3. 运行 `python3 -B /skills/weekly-skill/scripts/taolun_cli.py check --autofix --input /input --work /app/work --out /app/output` 自动生成并同步 `/app/output/result.json`（`<= 22,528 B`）与非阻断保真审校；若无高危告警即直接输出纯净讨论正文。
4. 复用至任意新研究领域时，只需按 `input.json` 或 `case.json` 组织研究记录与提纲目录，无需修改任何规则或脚本路径。

## 好效果

### 实际完成的离线验证
在自备合成样例 `samples/biochar_field_dw01/`（含两站点及独立验证小区量化数据、非随机历史灌溉区块设计边界、产量无统计学差异阴性结果与 `80%` 功效检验窗口、以及合作者提纲中的未核实混杂疑问）及对抗测试集上完成了以下实测：
1. **静态包规范与安全校验**：通过 `validate_monorepo.py --single-package` 严格校验，确认 UTF-8 纯文本类型合法、文件数与体积远低于上限、无符号链接、无字节码、无凭证与主机路径泄露、`SKILL.md` 无赛题标识字面量。
2. **核心引擎对抗自测（`taolun_cli.py selftest`）**：覆盖 8 组确定性用例（合格双站点讨论稿、含冗余防御套话稿、缺失核心数值/虚构 `p` 值稿、删失非随机边界与阴性结果稿、将提纲未核实疑问误写成既定缺陷稿、正文夹杂 JSON/表格稿、超 `22,528 B` 无损压紧、以及缺失/空输入降级），全部按预期通过。
3. **三态离线冒烟验证（`smoke_three_state.py`）**：在正常样例、缺失输入目录、空 JSON `{}` 三种状态下均稳定以退出码 `0` 结束并输出结构合法的 `result.json`。
4. **本地 16,384-token DeepSeek 沙盒全流程回放**：使用 `deepseek-v4.1-flash-1214` 在 `samples/biochar_field_dw01/` 上完成多轮真实工具调用回放，一次通过所有输出契约键校验，`status="answered"`，`result.json` 体积远低于 `22,528 B` 上限，最终主响应输出为纯净可编辑的中文讨论正文，完整保留全部点估计、置信区间、阴性结果与功效范围，并成功将提纲中的地下水位与施氮疑问隔离为后续验证方向。

### 已知限制与失败边界
- 保真审校脚本基于规则与词形匹配，对高度隐晦的跨句语义偷换或复杂统计模型误读仅能提供启发式告警，最终语义把关仍依赖主模型对照原始研究记录逐句核对。
- 若输入材料仅提供扫描版图片或无文本层的加密 PDF，离线纯标准库环境无法执行 OCR，脚本将如实输出 `insufficient_input` 并列出不可读文件，不会猜测或编造内容。
- 针对纯自然语言表述的细微文风偏好（如不同期刊对段落衔接的习惯差异），需由作者在初稿基础上做常规人工润色。
