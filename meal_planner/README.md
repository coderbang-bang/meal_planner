# Smart Meal Planner & Grocery Assistant (CA6123, PRD v2.1)

多智能体（orchestrator + 需求 / 菜谱 / 购物校验）周菜单与采购清单助手。**LLM 只提议，Python 裁决**：
数字、预算、过敏原全部由确定性代码计算和复核。

## 在 Google Colab 里运行
1. 上传 `meal_planner.zip`（notebook 里有上传单元）并解压。
2. `!pip install -q pydantic scikit-learn requests google-genai chromadb fastapi uvicorn pytest`
3. （可选）左侧 🔑 Secrets 里添加 `GOOGLE_API_KEY` 并打开 Notebook access；没有 key 则自动使用离线规则后端，功能完整、可复现。
4. 运行 `from mp.cli import run_chat; run_chat()` 或 notebook 里的 S1–S5 单元。
5. 测试：`!python -m pytest -q`　评测：`!python -m eval.run_eval`

## 目录
- `mp/` 核心包：`orchestrator`（路由/重规划/HITL/Learn）、`agents`（三个子智能体）、`planner`（确定性裁决与组合）、
  `tools`（检索、过敏原、换算、价格客户端、CP2/CP3）、`guardrails`（CP1/CP4）、`llm`（Gemini/离线适配）、`memory`、`price_service`
- `data/` 79 种食材、65 道菜、价格、过敏原映射（`data/build_data.py` 可重新生成）
- `eval/` 20 条 golden + 10 条安全用例与评测脚本；`tests/` 39 个 pytest 用例

## 与 PRD 的差异（请在报告中如实说明）
- **未使用 LangGraph**：编排用手写状态机（相同的节点/重试/HITL 语义）。
- 价格服务默认用标准库 HTTP 服务；装了 fastapi 时可用 `create_fastapi_app`（未实测）。
- 基础调料（盐糖油酱油醋等）**默认假设家中已有、不计入预算**，在确认卡中显示，可用 `常备=否` 关闭。
- 价格、菜谱为自编样本数据（非真实超市价），输出中均标注“估算”。
