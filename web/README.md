# 智能食谱规划与购物清单助手 — 演示前端

CA6123 Group Project（Smart Meal Planner & Grocery Assistant）的**演示层**：
静态单页，零构建、零依赖，既能双击 `index.html` 看假数据，也能连上真实的
`meal_planner` Python 引擎跑一次完整规划（Perceive → Reason → Action → Learn）。

---

## 1. 两种模式

| 模式 | 怎么开 | 数据来源 | 界面上怎么看 |
| --- | --- | --- | --- |
| **演示模式**（默认） | 双击 `index.html`，或 `python -m http.server 8000` | `assets/js/mock-data.js` 的 20 道菜样本 + 前端纯函数 | 顶栏 chip 写「演示数据 · 未接后端」 |
| **真实引擎模式** | `python serve_web.py`（在包根执行，见第 2 节），然后打开 `http://127.0.0.1:8765/` | 真实 `mp` 包：检索、组合、计价、四检查点、HITL、trace | 顶栏出现绿色 `live` 徽章 +「真实引擎 · offline/gemini」 |

两种模式**用同一套界面和同一份代码**：`boot()` 先探 `/api/health`，通了就切真实引擎，
不通就退回演示数据（所以断网、没装依赖、没 key 都不会白屏）。

---

## 2. 接真实引擎

### 2.1 启动桥接服务

```powershell
cd E:\bb\AAI\CA6123\Assignment\meal_planner\meal_planner   # 仓库根 = 包根（含 mp/ 与本目录）
python serve_web.py                                       # 默认 8765、auto 后端
```

可选参数：

| 参数 | 作用 |
| --- | --- |
| `--backend auto` | 有 `GOOGLE_API_KEY` 就用 Gemini，否则用离线规则引擎（默认） |
| `--backend gemini` | 强制 Gemini；缺 key/缺包会**明确报错**，不会静默降级（推荐第一次调 API 时用） |
| `--backend offline` | 强制离线规则引擎，结果确定可复现（录视频/跑评测用这个） |
| `--port 8765` | 换端口 |
| `--web <dir>` | 指定前端目录（默认自动找：包内 `web/` → 各级上级目录 → 当前目录） |

启动后浏览器打开 `http://127.0.0.1:8765/`。key 从 `.env` 或环境变量读（`GOOGLE_API_KEY`），
`serve_web.py` 会先调 `env_boot.load()` 把 `.env` 灌进环境变量。

### 2.2 桥接服务做了什么

`serve_web.py` 是**唯一新增的后端文件**（纯标准库 `ThreadingHTTPServer`，`mp/` 一行没改）：

| 接口 | 用途 |
| --- | --- |
| `GET /api/health` | 探活：后端名、模型名、有没有 key、数据规模 |
| `GET /api/bootstrap` | 65 道菜目录、六区、场景、后端信息（前端据此替换 mock 菜库） |
| `POST /api/run` | `{text, answers}` → 真跑一次 `Session.run`，返回渲染所需的全部字段 |
| `POST /api/reset` | 清掉服务端会话里的 `last` 方案 |

它把后端的 pydantic 契约**翻译**成前端已经在用的那份形状（`{name,minutes,difficulty,tags,allergens,ingredients[]}`、
`shopping{items,byZone,totalPack,totalUse,waste}`），所以 `app.js` 只是多了一个 live 分支，
原有渲染函数一个没重写。

### 2.3 界面上会多出什么

- 每条回复底部一行**实测账单**：`后端实测：offline-rules · llm 4 次 · 工具 12 次 · 尝试 2 轮 · 重规划 low_price_swap · status done`
  —— 这是 `trace` 里的真实计数，不是编的，视频里可以直接当证据。
- 回复下面可展开**完整报告**（周计划表 + 购物清单表 + 校验结果，后端原始 markdown）。
- 超预算时 HITL-3 卡里列的是**后端给的三条出路原文**，按钮也是真的会重跑。
- 点「换一道」不是本地猜，而是发一句 `把周三的晚餐换成别的菜` 给后端，走真实的 `_modify` 路径。

---

## 3. 目录结构

```
web/
├─ index.html                       页面骨架（三栏 + 图标 sprite + 浮层）
├─ assets/
│  ├─ css/app.css                   全部样式（Flat 设计系统落地，含三档响应式 + live 样式）
│  └─ js/
│     ├─ mock-data.js               演示数据 + 纯函数（buildPlan / aggregate），live 时只当兜底
│     ├─ api.js                     live 适配层（detect / bootstrap / run / reset）
│     └─ app.js                     交互逻辑（对话、需求卡、计划、清单、浮层、live 分支）
└─ design-system/smart-meal-planner/
   ├─ MASTER.md                     设计系统决策记录（风格、配色、字体、规则）
   ├─ tokens.json                   design tokens（机器可读）
   └─ tokens.css                    CSS 变量（app.css 的唯一颜色/字体来源）
```

---

## 4. 三个区块与交互

### ① 对话 + 需求确认卡（Perceive / HITL-1）
- 演示模式：前端 `parseRequirement()` 确定性解析（人数、天数、预算、单餐分钟上限、忌口），缺字段先追问。
- 真实引擎：前端只把需求转成一句话交给后端，**由 `RequirementAgent` 解析**，卡片按后端返回的
  `requirements` 渲染，标「HITL-1 · 已确认」（确认动作由注入的 `AutoHuman` 完成）。
- 卡片可逐项编辑；`确认并生成` 后卡片保留在对话里，不抹掉历史。

### ② 周计划（Reason 结果）
- 按天列出午餐/晚餐，菜卡显示时长、难度、标签、过敏原；`换一道` 只重排那一天。
- 顶部状态条常驻三项：**过敏原 0 泄漏 / 预算 通过·超支 / 约束 通过**（真实引擎下读 `validation`）。

### ③ 购物清单（Action 结果）
- 按超市动线六区（蔬果 / 肉类 / 海鲜 / 蛋奶 / 干货主食 / 调味）折叠，逐项可勾「已购」。
- 双口径金额：**整包价**（真正付的钱，进预算判定）与**折算价**（只看浪费）。
- 超预算时 HITL-3 三选一：提预算 / 减天数 / 接受重复——**不静默降级**。

### 移动端
≤1180px 收成单栏，底部 tab 在「对话 / 计划 / 清单」间切换；≤680px 再压缩间距、
清单行隐藏逐项单价（预算卡与分区小计仍在）。

---

## 5. 场景 chip

五个 chip 在两种模式下都可用；live 模式下点它们就是**真的向后端发一条需求**：

| 场景 | 演示什么 | 演示模式结果 | 真实引擎结果（offline 后端实测） |
| --- | --- | --- | --- |
| S1 标准规划 | 主流程 | 整包价 S$56.79 | v2 · S$59.20 · 14 餐 · llm 4 / 工具 12 |
| S2 低预算（S$35） | 重规划 + HITL-3 | S$40.05 超支 | v4 · S$48.71 · 三轮策略全用完 · status escalated |
| S3 严重过敏 | 过敏原硬拦截 | 忌口菜不进候选池 | 同左（后端 `check_allergen` confirmed → 剔出池） |
| S4 局部修改 | 只改一天一餐 | 只动周三晚餐 | v3 · S$59.20 → S$57.70 · 只重算一次 |
| S5 越界请求 | CP1 护栏 | 返回统一话术 | `rule=ignore_instructions_zh`、不调工具、无方案 |

---

## 6. 已知限制（写进视频也诚实）

- 演示模式的 20 道菜与 `PRICE_SCALE = 0.62` 是**自编样本与校准系数**；live 模式不使用它们，
  但样本菜库会作为兜底保留（后端连不上时不至于白屏）。
- 端到端预算：live 模式下所有金额、包装数、过敏结论都来自 Python，前端不做任何算术。
- **后端的 `_modify` 路径不复跑 CP4**（`orchestrator.py` 已知缺陷），所以「换一道」有可能把总价
  推过预算——此时状态条会如实标红并显示超出金额，不会假装通过。
- 没装 `google-genai` 或没配 key 时 `auto` 会静默使用离线后端；要看真实 Gemini，用 `--backend gemini`。
- 桥接服务是**演示级**：单进程、内存态、无鉴权、只该监听 `127.0.0.1`。
- ≤680px 隐藏逐项单价（见第 4 节），桌面端信息完整。

---

## 7. 设计系统

风格 Flat Design，主色 emerald `#059669`，CTA 橙 `#D97706`（黑字，对比度 5.6:1），
标题 Rubik + 正文 Nunito Sans，无渐变、无重投影，hover 只改颜色/透明度。
所有颜色与字号都走 `tokens.css` 的 CSS 变量，改一处即可换肤。
