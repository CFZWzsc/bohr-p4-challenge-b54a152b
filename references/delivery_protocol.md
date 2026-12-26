# 双模输入交付、契约同步与缺失降级规范

本技能同时适配“自然正文交付模式（`input.json`）”与“结构化契约模式（`case.json` 含 `output_contract`）”，确保在不同评测或生产环境中均可无摩擦复用。

## 1. 输入识别规则

1. **自然正文模式（`input.json`）**：读取 `task`、`materials`、`material_base`、`output_mode` 与 `case_id`；按 `materials` 列表及同目录 `materials/` 子目录加载全部研究记录与提纲文件。
2. **结构化契约模式（`case.json`）**：读取 `case_id`、`task_instruction`（或 `task`）、`materials`、`output_contract` 及可选 `task.md`。
3. **路径与编码鲁棒性**：支持 `.json`、`.md`、`.txt`、`.csv`、`.tsv` 及 `.docx`（标准库 XML 提取）；若遇 `.pdf` 且运行容器未安装解析库，不抛出致命异常，自动降级并记录不可读说明。

## 2. 输出文件与主响应职责分离

| 交付载体 | 角色 | 内容要求 |
|---|---|---|
| **最终主响应** | 论文讨论正式正文 | **仅输出纯净、完整、可直接编辑的讨论正文**；绝不包裹 JSON 或 Markdown 代码块，绝不附带来源表、自评表、修改记录、校验指标或文件路径说明 |
| `/app/output/discussion.md` | 正文文件副本 | 与最终主响应完全一致的纯正文 UTF-8 文本，供执行器文件快照与后续编辑使用 |
| `/app/output/result.json` | 机器可读契约留档 | 体积严格控制在 `<= 22,528 B`；顶层包含 `case_id`、`status`、`discussion_text`、`sources`、`uncertainties`，并展开 `output_contract` 声明的全部顶层键 |

## 3. 非阻断 `--autofix` 收口机制

执行 `taolun_cli.py check --autofix` 时遵循以下确定性原则：
- **永远以退出码 `0` 结束**：脚本不强行中断写作流，只提供结构化校验与非阻断告警（`high_alerts` 与 `advisories`）。
- **绝不误降级正常稿**：只要存在有效输入材料且已生成完整可读正文，`status` 保持完成态（默认 `"answered"`，若契约枚举声明了 `"success"`/`"completed"` 则自动对齐），绝不因启发式风格提示篡改为 `"partial"`。
- **契约键提升与路径同步**：若智能体误将契约键嵌套在 `output_contract` 或 `payload` 子对象内，自动提升至顶层；若契约包含 `{"type": "path", "value": "..."}` 字段，自动校验并同步对应相对路径文件（如讨论正文 Markdown 或证据锚点 CSV）。
- **无损体积压紧**：若 `result.json` 超过 `22,528 B`，按优先级精简非契约诊断字段和冗长摘录，绝不破坏任何已声明的 `output_contract` 字段，也不截断 `/app/output/discussion.md`。

## 4. 缺失输入或实质冲突的诚实处理

- 当输入目录不存在、任务文件与材料均为空或全部材料无法读取时：
  - `check --autofix` 与 `run_skill_safe.py` 以退出码 `0` 输出合法的 `/app/output/result.json`，将 `status` 设为 `"insufficient_input"`（或契约对应的缺失枚举），并在 `uncertainties` 中列明实际缺失文件或损坏路径。
  - 主响应如实说明缺少的具体附件或数据冲突及当前可完成范围，绝不虚构任何研究数据、讨论段落或执行证明。
