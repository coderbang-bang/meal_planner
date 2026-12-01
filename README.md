# Smart Meal Planner & Grocery Assistant

CA6123 Agentic AI 小组作业：一个**多智能体**的周菜单规划 + 购物清单助手，覆盖
**Perceive → Reason → Action → Learn** 四阶段，带三处人在回路（HITL）与四检查点护栏。

核心原则：**LLM 只提议，Python 裁决**——人数、预算、包装数、过敏原结论全部由确定性代码计算与复核，
LLM 输出的数字不会被直接采信。

```
web/  ← 演示前端（静态页，零构建）        serve_web.py ← 桥接服务（唯一新增后端文件）
  │                                            │
  └──────────── http://127.0.0.1:8765 ─────────┘
                                               │
                          mp/ ← 后端引擎（21 个模块，未改动）
```

## 快速开始

```powershell
# 1) 依赖（Python 3.11+）
pip install -r requirements.txt            # 可选：google-genai（真实 Gemini）、chromadb、fastapi、uvicorn、pytest

# 2)（可选）把 key 放进 .env，取消静默离线
#    GOOGLE_API_KEY=...    ← 参考 .env.example

# 3) 起前端 + 后端
python serve_web.py                        # → http://127.0.0.1:8765/
```

浏览器打开后顶栏出现绿色 `live` 徽章，就是真的在跑 `mp/` 引擎；没有徽章说明后端没起来，
页面自动退回内置演示数据（不会白屏）。

### 只跑后端

```powershell
python -m mp.cli                           # 交互式对话
python -m mp.cli --input "两个人吃一周，预算 S$60，不吃花生" --backend offline
python -m pytest -q                        # 39 个用例
python -m eval.run_eval                    # 20 golden + 10 safety 评测
```

### 在 Google Colab 里跑

上传 zip 解压后：`!pip install -q pydantic scikit-learn requests` → 左侧 🔑 Secrets 里加
`GOOGLE_API_KEY` → 运行 `notebooks/colab_demo.ipynb`（本地 VS Code 里同一份 notebook 也能直接跑，
它会自动找包根、读 `.env`）。

## 目录

| 路径 | 内容 |
| --- | --- |
| `mp/` | 后端引擎：`orchestrator`（路由/重规划/HITL/Learn）、`agents`（三个子智能体）、`planner`（确定性裁决）、`tools`（检索/过敏原/换算/价格 + CP2/CP3）、`guardrails`（CP1/CP4）、`llm`（Gemini / 离线适配）、`memory`、`price_service` |
| `data/` | 79 种食材、65 道菜、78 条价格、过敏原映射（`data/build_data.py` 可重新生成） |
| `eval/` | 20 条 golden + 10 条安全用例与评测脚本 |
| `tests/` | 39 个 pytest 用例 |
| `notebooks/` | `colab_demo.ipynb`：Colab / 本地双模，S1–S5 逐格演示 |
| `web/` | **演示前端**：`index.html` + `assets/{css,js}` + `design-system/`，细节见 [web/README.md](web/README.md) |
| `serve_web.py` | **桥接服务**：把 `Session.run` 的结果翻成前端契约，并托管 `web/` |
| `interop/` | **MCP 互操作层**（bonus）：stdio JSON-RPC server + client + 运行时替换，`mp/` 不改 |
| `env_boot.py` | 本地读 `.env`（标准库实现，无第三方依赖） |

## 前端

`web/` 是静态单页：同一份代码既能用内置演示数据（双击 `index.html`），也能连真实引擎
（`python serve_web.py`）。三个区块对应四阶段的三处可见产出：

| 区块 | 对应 | 看到什么 |
| --- | --- | --- |
| 对话 + 需求确认卡 | Perceive / HITL-1 | 一句话需求 → 后端解析出的约束卡（人数/天数/预算/忌口/单餐上限） |
| 周计划 | Reason 结果 | 7 天 × 午晚餐，菜卡带时长、难度、过敏原；状态条常驻「过敏原 0 泄漏 / 预算 / 约束」 |
| 购物清单 | Action 结果 | 按超市六区折叠，**整包价 vs 折算价**双口径，超预算弹 HITL-3 三选一 |

每条回复底部有一行**实测账单**（后端名、llm 调用次数、工具次数、尝试轮数、status），
数字来自 `traces/*.jsonl`，可以直接当演示证据。

五个场景 chip（S1 标准 / S2 低预算 / S3 严重过敏 / S4 局部修改 / S5 越界请求）在两种模式下都能点。

## MCP 互操作（bonus 4）

工具层可以整层搬到独立的 MCP 进程里跑，**`mp/` 一行不改**：`interop/patch_runtime.py`
在运行时把 `ToolRunner` 换成 `McpToolRunner`，编排器、三个子智能体、测试导入的名字都不变。

```powershell
python -m interop.demo_mcp --list                    # tools/list：4 个只读工具
python -m interop.demo_mcp --call search_recipes -q "快手 面" -k 3
python -m interop.demo_mcp --run-s1                  # S1 整条链路，工具全部走 MCP
python -m interop.demo_mcp --parity                  # 本地 vs MCP 并排对比
python -m interop.selftest_guardrails                # 证明 CP2/CP3 没下沉
```

实测（同一条 S1）：本地 `done / 14 餐 / 整包 59.20 / llm 4 / 工具 12`；
MCP `done / 14 餐 / 整包 59.20 / llm 4 / 工具 12`，`trace` 里 12 条 `tool_call` 事件带 `reason="mcp"`。
**结果完全一致，只有传输方式变了**——这就是「协议是接缝、不是重写」的证据。

设计边界（写进报告和视频）：

| 位置 | 归属 | 理由 |
| --- | --- | --- |
| CP2 工具白名单 / 调用预算 / schema 校验 | 编排进程 | MCP server 被替换也不能绕过策略 |
| CP3 价格异常 / 过敏覆盖校验 | 编排进程 | 同上 |
| `save_preference`（写偏好） | 编排进程 | 写操作必须在 HITL 之后（PRD 10.4 最小权限） |
| 四个只读工具的实际能力 | MCP server | 可被任何 MCP host 复用 |

`interop/` 文件：`mcp_server.py`（stdio JSON-RPC 2.0，3 个方法）、`mcp_client.py`（子进程 + 读线程超时）、
`mcp_tools.py`（`ToolRunner` 子类，CP2/CP3 留在本地）、`patch_runtime.py`、`demo_mcp.py`、`selftest_guardrails.py`。

想在前端里看到它：`MP_TOOLS=mcp python serve_web.py`，顶栏 chip 会显示「工具 MCP」，
页面上的方案、价格、状态条全部来自 MCP 往返结果。

## 配置

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `GOOGLE_API_KEY` / `GEMINI_API_KEY` | 空 | 没有就用离线规则后端（功能完整、确定可复现） |
| `LLM_BACKEND` | `auto` | `auto` / `gemini` / `offline`；`auto` 在有 key 时用 Gemini |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | 换模型不改代码 |
| `RETRIEVAL_BACKEND` | 自动 | `chroma` / `tfidf` / `overlap` |

`serve_web.py --backend gemini` 会**强制**走 Gemini：缺 key 或缺包时直接报错，而不是静默降级
（`auto` 模式下缺包是静默退回离线的，调试时容易误判）。

## 与 PRD 的差异（请在报告中如实说明）

- **未使用 LangGraph**：编排用手写状态机（相同的节点 / 重试 / HITL 语义）；`config.use_langgraph` 是死开关。
- 价格服务默认用标准库 HTTP 服务；装了 fastapi 时可用 `create_fastapi_app`（未实测）。
- 基础调料（盐糖油酱油醋等）**默认假设家中已有、不计入预算**，在确认卡中显示，可用 `常备=否` 关闭。
- 价格与菜谱为**自编样本数据**（非真实超市价），输出中均标注“估算”。
- 已知缺陷：`_modify`（局部换菜）路径不复跑 CP4 校验，因此换菜后总价可能越过预算
  （前端会如实标红，不静默通过）。

## 文档

仓库外（同目录 `Assignment/`）还有课程交付文档：PRD v2.0（docx/pdf/md）、代码分析报告、
作业解读与排期。仓库内只保留可运行的代码与前端。
