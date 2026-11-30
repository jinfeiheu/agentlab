# 统一入口 A+ + 薄路由设计

- **日期**：2026-11-30
- **状态**：Proposed（待确认）
- **关联**：
  - `README.md`
  - `docs/adr/2026-10-28-analytics-agent-architecture.md`
  - `docs/superpowers/specs/2026-11-26-rag-agent-package-restructure-design.md`
- **决策**：采用 **A+（共享平台 + 明确模式）+ 薄路由**。不把 SQL 能力变成自由 Agent 的工具，不做跨源自动合成。

## 1. 背景

AgentLab 现在有两条独立产品线：

- `agentlab/analytics/`：Text-to-SQL 数据问答，显式状态机 + sqlglot/只读角色/RLS + 成本审批 + 审计；
- `agentlab/rag_agent/`：RAG / Conversational Agent，工具循环 + 混合检索 + MCP + 长期记忆 + HITL。

两条线已经共享 `agentlab/api/` 的 auth、streaming、redaction、deps、tracing 和 guard。用户看到的仍然是两个页面（`/` 和 `/analytics`）和两套会话入口。

目标是把它们做成**一个完整产品**：一个统一入口、一个登录、一个会话视图，用户可以在“知识问答 / 数据分析 / 自动判断”之间切换。但企业实践表明，知识问答和数据分析在权限、错误代价、评测、SLA 和归属上差异很大；把 SQL 塞进一个自由 ReAct 循环会削弱安全边界。因此选择 **A+**：共享平台和明确模式，外加一个只做“建议/切换”的薄路由，而不是一个什么都能干的 Agent。

## 2. 目标与非目标

### 目标

1. 一个统一页面 `/`：知识问答 / 数据分析 / 自动判断三种模式，共享登录和会话视图。
2. 自动化只发生在低风险方向：知识问答可自动路由；**进入数据分析必须经过用户确认**。
3. 保留现有两条线的后端契约：
   - `/chat*`（RAG）与 `/analytics/*`（Analytics）路径、SSE 事件、请求/响应字段不变；
   - Analytics 仍然走 `sql_guard → 只读角色 → RLS → 成本审批 → 审计`；
   - RAG 仍然走原来的工具循环、检索和记忆。
4. 新增一个**薄路由**：只做 `knowledge / analytics / clarify` 分类，不执行任何图、不调用 SQL。
5. 路由决策可观测、可评测：`route_id`、结构化日志/trace、路由 golden 集和准确率指标。
6. 保留 `/knowledge` 和 `/analytics` 作为专用深链页面；旧页面不被删除。

### 非目标

- 不做跨源自动合成（例如“政策 + 上季度退款率”自动拼成一个答案）。这类问题 v1 返回 `clarify`，让用户选择。
- 不把 `run_sql` / `query_database` 作为自由工具暴露给 RAG Agent。
- 不做统一的服务端长期记忆；跨模式只共享 `session_id` 和前端 transcript，各后端上下文仍按自己模式维护。
- 不改 Analytics / RAG 的图、prompt、评测集和安全实现。
- 不引入前端框架或构建步骤；继续使用原生 HTML/CSS/JS。
- 不新增数据库表；路由决策先用结构化日志 + trace 记录，审计表作为后续增强。

### 反目标

- 自动执行数据分析而不确认。
- 路由层直接调用 Analytics/RAG 图，或替用户执行 SQL。
- 把知识库文本注入 SQL prompt，或把 SQL 结果混进 RAG 的检索上下文。
- 隐藏路由决策，让用户不知道当前在哪个模式。

## 3. 约束

- Python 3.12、FastAPI、LangGraph；沿用现有 `agentlab/api/app.py` 组装层和 `deps.py`。
- 身份只从 JWT 读取；租户由 `tenant_for_user` 映射；路由请求不接收 `tenant_id`。
- Analytics 的高成本查询仍然由它自己的 `approve` 节点 fail-closed；路由层不提供“绕过审批”的路径。
- 路由必须在模型超时/解析失败时 fail-safe 到 `clarify`，不能 500，也不能猜 `knowledge` 或 `analytics`。
- 自动进入数据分析始终需要用户确认；知识问答只有在置信度 ≥ 阈值时自动执行。
- 路由模型不接收工具、不接收数据库 schema、不接收 tenant 数据；问题只作为数据。
- 新页面使用 `sessionStorage` 保存 token 和 session id；不把 token 写进 URL。
- 现有测试基线：`431 passed, 27 skipped`（458 collected）。新测试在此之上增加。

## 4. 方案对比

| 方案 | 用户看到 | 内部 | 改动量 | 结论 |
|---|---|---|---|---|
| A. 同产品双模式 | 一个导航，两个 tab；内部各走各的 | 仅页面/导航 | 1–2 天 | 太薄，不像“一个完整功能” |
| **A+ 薄路由（选中）** | 一个入口 + 自动判断；数据分析需确认 | 新薄路由 + 统一页面；后端不变 | 3–5 天 | 企业真实、保留安全边界，仍有 Agent 编排叙事 |
| B1. 路由 + 执行 | 系统自动调用后端 | 新 orchestrator | 3–5 天 | 与 A+ 接近，但路由容易越权变成执行器 |
| B2. 路由 + 跨源合成 | 一句话同时要文档和数仓 | orchestrator + composer + 混合评测 | 1–2 周 | 展示性强，但跨源评测/延迟/成本复杂 |
| C. Analytics 作为 RAG 工具 | 一个对话 Agent，自动调用 `ask_analytics` | RAG Agent + 数据工具 | 3–5 天 | 耦合两条线；HITL/上下文/复述问题 |
| D. 单 Agent 双工具（raw SQL） | 自由 ReAct 选 `search_docs` / `run_sql` | 合并图 + SQL 工具 | 3–4 周 | 违背 ADR，安全/评测退化，不选 |

**选择 A+ 的理由**：

1. 企业里高风险数据分析通常保留独立模式/界面；统一入口可以是“门面”，但不该把 SQL 变成自由工具。
2. Analytics 的 50 条 golden、SQL 安全三层和成本审批是主作品的核心；A+ 不动它们。
3. 薄路由是可独立评测的新能力，面试叙事清晰：“统一入口 + 明确能力契约 + 高风险动作显式确认”。
4. 比 B2/C 少一个数量级的跨源/耦合风险，后续可以逐步加 B1/B2。

## 5. 用户界面与交互

### 5.1 统一页面

```text
┌────────────────────────────────────────────────────────────┐
│ AgentLab       [知识问答] [数据分析] [自动判断]   alice ▾   │
├────────────────────────────────────────────────────────────┤
│ 你：上季度退款率是多少？                                    │
│ ┌ 路由建议：数据分析 · 92% · 需要确认 ─────────────────┐   │
│ │ 切换到数据分析会执行只读 SQL，可能产生查询成本。      │   │
│ │ [切换到数据分析]  [继续知识问答]  [取消]              │   │
│ └──────────────────────────────────────────────────────┘   │
│ 你：确认                                                    │
│ 助手：SQL  ...  表格 ...  审计 ID ...                       │
└────────────────────────────────────────────────────────────┘
```

- 顶部模式：`知识问答` / `数据分析` / `自动判断`。
- 每条消息带模式徽标；自动路由的消息显示 `route` 和置信度。
- `自动判断` 模式下：
  - `route=knowledge` 且 `requires_confirmation=false`：自动调用 `/chat/stream`，显示“自动路由：知识问答 (0.91)”。
  - `route=analytics`：不自动执行，显示确认卡；确认后调用 `/analytics/chat/stream`。
  - `route=clarify` 或低置信度：显示选择卡，用户选知识/数据，不自动调用。
- **模式状态机**：
  - `自动判断` 下高置信度知识问答自动执行后，顶部仍保持 `自动判断`，下一条继续路由。
  - 用户在确认卡/选择卡里明确选择某个模式后，顶部切到该模式（知识问答或数据分析），后续消息不再调用 `/assistant/route`；显示一条“已切换到 X 模式；点自动判断可恢复路由”的提示。
  - 在 `数据分析` 模式内，每条消息不再重复确认；模式切换本身即确认。页面保留常驻提示“数据分析：只读 SQL，受 guard/RLS/审批约束”。
  - 切回 `自动判断` 后，下一条消息重新路由；`recent_context` 取最近几轮 transcript。
- 选择卡里的“数据分析”按钮必须带与自动确认卡相同的风险文案；点击即视为确认，不再弹第二张确认卡。
- `知识问答` / `数据分析` 模式：不调用路由，直接走对应后端。
- 知识回答渲染 `token`、`tool_call`、`tool_result`、`interrupt`、`error`、`done`；支持 `/chat/stream/resume`。
- 数据分析渲染 `plan_created`、`step_started`、`step_result`、`verification`、`replan`、`final`、`error`；支持 `/analytics/cancel`。
- “新会话”清空 transcript、重新生成 `session_id`；两条后端都收到新 id。
- 底部提示：数据分析是只读 SQL，结果仍受 guard/RLS/成本审批约束。

### 5.2 专用页面

- `/knowledge`：原 `rag_agent.html`，保留现有知识问答体验。
- `/analytics`：原 `analytics.html`，保留现有分析页面。
- `/`：新的 `assistant.html` 统一入口。
- 两个专用页顶部加“返回统一入口”链接；不改变它们的现有 API 行为。

### 5.3 共享登录与会话

- 统一页用 `sessionStorage`：
  - `agentlab_token`：JWT；
  - `agentlab_session`：当前 session id。
- 登录仍调用 `POST /login`；JWT 只放在 `Authorization: Bearer`。
- 专用页保持现状（`analytics.html` 用 `localStorage`，RAG 页内存 token）。统一页是主入口，不强制改造旧页；共享 token 的跨页体验作为后续 polish。

## 6. 架构

```text
assistant.html
  ├── mode=knowledge  ── POST /chat/stream              （现有 RAG）
  ├── mode=analytics  ── POST /analytics/chat/stream    （现有 Analytics）
  └── mode=auto
        └── POST /assistant/route  （新，仅分类）
              ├── knowledge + 高置信度 → 前端自动调 /chat/stream
              ├── analytics            → 前端确认后调 /analytics/chat/stream
              └── clarify / 低置信度   → 前端让用户选，不调后端
```

- 路由是**建议器**，不是执行器；它不 import `agentlab.analytics.graph` 或 `agentlab.rag_agent.graph`。
- 后端路径、SSE、鉴权、限流、超时、审计保持不变。
- `agentlab/api/app.py` 只新增组装：include assistant router、`/` 指向 `assistant.html`、`/knowledge` 指向 `rag_agent.html`。

## 7. 薄路由契约

### 7.1 数据模型

`agentlab/assistant/router.py`：

```python
class RouteDecision(BaseModel):
    route: Literal["knowledge", "analytics", "clarify"]
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""


class RouteSuggestion(BaseModel):
    route_id: str
    route: Literal["knowledge", "analytics", "clarify"]
    confidence: float
    reason: str
    requires_confirmation: bool
```

- `classify_route(question: str, recent_context: str = "", model=None) -> RouteDecision`
- `suggest_route(question: str, recent_context: str = "", model=None) -> RouteSuggestion`
  - 生成 `route_id = uuid4().hex`
  - 计算 `requires_confirmation` 策略
  - 记录 `span("assistant.route", ...)` 和结构化日志

### 7.2 分类规则（prompt 约束）

- `analytics`：指标、数值、时间范围、聚合、同比/环比、退款率、GMV、订单数、join/window 等数据问题。
- `knowledge`：概念、文档、政策、流程、how-to、MCP/记忆/安全等知识问题。
- `clarify`：
  - 问题同时需要文档和数据；
  - 缺少时间范围/指标口径，无法判断；
  - 高风险/昂贵操作、越权、PII 请求；
  - 路由模型不确定，或解析失败。
- 跟进问题：使用 `recent_context`（最近 1–2 轮用户问题 + 模式）判断是否沿用上一模式；用户明确切换主题时才改路由。
- 路由模型不接收 tenant/schema/工具；只接收问题文本和可选 recent_context。

### 7.3 确认策略

| route | confidence | requires_confirmation | 前端行为 |
|---|---|---|---|
| `analytics` | 任意 | **true** | 显示确认卡，用户确认后才调 Analytics |
| `knowledge` | ≥ `ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE`（默认 0.85） | false | 自动调 `/chat/stream` |
| `knowledge` | < 阈值 | true | 显示选择卡 |
| `clarify` | 任意 | true | 显示选择卡，不调后端 |

- 进入数据分析永远需要确认；即使 confidence=1.0。
- 数据分析确认文案必须说明：只读 SQL、可能产生成本、仍受 guard/RLS/审批约束。
- **确认的粒度是“进入数据分析模式”，不是每条消息**：自动确认卡、clarify 选择卡里的“数据分析”按钮、或用户手动点击“数据分析”tab 都视为进入确认；进入后每条消息不再重复确认。
- 手动点击“数据分析”tab 时显示常驻风险提示，但不阻塞输入。
- 路由失败（超时/解析错误/模型异常）→ `clarify`，confidence=0，`reason="路由失败，请手动选择模式"`，HTTP 200。

### 7.4 配置

`agentlab/config.py` 和 `.env.example` 新增：

- `ASSISTANT_ROUTER_TIMEOUT=10`：路由模型调用超时（秒）。
- `ASSISTANT_KNOWLEDGE_AUTO_CONFIDENCE=0.85`：知识问答自动执行阈值。

模型：默认 `build_chat_model(temperature=0)`（DeepSeek）；不新增独立模型配置，后续需要再拆。

## 8. API 设计

### 8.1 `POST /assistant/route`

请求：

```json
{
  "message": "上季度退款率是多少？",
  "session_id": "s1",
  "recent_context": "上一轮：知识问答｜什么是退款政策？"
}
```

响应：

```json
{
  "route_id": "a1b2c3...",
  "route": "analytics",
  "confidence": 0.92,
  "reason": "问题包含时间范围和退款指标，适合数据分析。",
  "requires_confirmation": true
}
```

- JWT 必需；`get_current_user`。
- 限流：复用 `request.app.state.limiter`；超限 429。
- 超时：`ASSISTANT_ROUTER_TIMEOUT`；模型超时/异常返回 200 + `clarify`，不返回 5xx。
- `reason`、日志中的 question/recent_context 统一 `redact_pii`。
- 请求体不接收 `tenant_id`；不查询数据库。
- 新增 `agentlab/api/assistant/schemas.py`：`RouteRequest`、`RouteResponse`。
- 新增 `agentlab/api/assistant/routes.py`：`router = APIRouter()`。

### 8.2 页面路由

- `GET /` → `static/assistant.html`（新统一页）。
- `GET /knowledge` → `static/rag_agent.html`（旧知识页）。
- `GET /analytics` → `static/analytics.html`（不变）。
- 现有 `/chat*`、`/analytics/*` 不变。

## 9. 前端设计

### 9.1 `assistant.html`

- 原生 HTML/CSS/JS，不引入框架。
- 结构：
  - 顶部：品牌、模式 tab、用户/退出。
  - 登录面板：未登录时显示；登录后隐藏。
  - transcript：消息列表，每条带 `mode`/`route` 徽标。
  - 输入区：textarea + 发送 + 新会话 + 取消（仅 Analytics）。
  - 路由确认卡：`route`、`confidence`、`reason`、按钮。
- JS 复用现有两个页面的 SSE 解析逻辑：
  - `streamKnowledge()`：`fetch("/chat/stream")`，按事件类型渲染；`interrupt` 显示确认/取消，调用 `/chat/stream/resume`。
  - `streamAnalytics()`：`fetch("/analytics/chat/stream")`，按 plan/final 事件渲染表格/图表；取消调用 `/analytics/cancel`。
  - `routeMessage()`：`fetch("/assistant/route")`。
- 自动模式流程：
  1. 用户发送；
  2. `POST /assistant/route`；
  3. `requires_confirmation=false` → 直接 `streamKnowledge()`；
  4. `requires_confirmation=true` → 显示确认卡；用户选择后调用对应 stream；
  5. 用户点“继续知识问答”时，调用 knowledge；点“切换到数据分析”时，调用 analytics；不重复调用路由。
- 路由请求的 `recent_context` 只带最近 2 轮用户问题 + 模式，不带助手回答，减少 token 和 PII。
- 登录 token/session 存在 `sessionStorage`；刷新保留；新会话只重置 session。
- 错误：401 清 token 并显示登录；429/504 显示可读错误；SSE error 显示在消息气泡。

### 9.2 旧页面

- `rag_agent.html` / `analytics.html` 顶部加“← 返回统一入口”链接。
- 不改它们的 API 调用与登录逻辑（统一点击登录的跨页共享作为后续 polish）。

## 10. 会话、上下文与审计

- 统一页维护一个 `session_id`；知识后端用 `user_id:session_id` 的 checkpoint，Analytics 用 `AnalyticsSessionStore` 的同 key。两边各自保留自己的历史。
- **不跨模式注入上下文**：知识 transcript 不进入 Analytics prompt，SQL 结果不进入 RAG 检索上下文。这是有意的安全/口径边界。
- 统一页 transcript 是用户看到的唯一跨模式历史；每条消息带 mode。
- 路由决策记录：
  - `span("assistant.route", route=..., confidence=..., requires_confirmation=..., question_chars=...)`
  - 结构化日志：`route_id`、`user_id`、`suggested_route`、`confidence`、`requires_confirmation`、`reason`（redacted）。
  - v1 不新增数据库表；Analytics 的 `analytics_audit` 和 RAG 的 trace 不变。
- 后续增强：`assistant_route_audit` 表，记录用户最终选择的 mode，用于路由准确率和审计。

## 11. 评测

### 11.1 路由 golden

`eval/assistant_route_golden.jsonl`，40 条：

- knowledge 15 条：概念、文档、政策、how-to；
- analytics 15 条：指标、时间范围、聚合、同比/环比、退款/GMV；
- clarify 10 条：同时需要两边、缺时间/口径、歧义、越权/PII/高风险；
- 其中 8 条带 `recent_context` 的跟进问题，验证模式沿用。

字段：`question`、`expected_route`、`category`、`recent_context`、`notes`。

### 11.2 runner

`eval/run_assistant_route_eval.py`：

- 调 `suggest_route`（真实模型）；
- 输出 `route_accuracy`、macro F1、confusion matrix、`clarify_recall`、`analytics_missed_rate`、`dangerous_auto_analytics`（expected=clarify 但 predicted=analytics 且 confidence≥阈值）、parse failure rate、p50 latency、成本估算；
- 生成 JSON + Markdown 报告；
- 门禁建议：accuracy ≥ 0.85、clarify_recall ≥ 0.8、`dangerous_auto_analytics == 0`。
- 离线测试用 fake model；live eval 需要 `DEEPSEEK_API_KEY`。
- 现有 Analytics 50 条和 RAG easy/hard 评测不变，单独运行。

## 12. 文件与改动

### 新增

- `agentlab/assistant/__init__.py`
- `agentlab/assistant/router.py`
- `agentlab/api/assistant/__init__.py`
- `agentlab/api/assistant/routes.py`
- `agentlab/api/assistant/schemas.py`
- `agentlab/api/static/assistant.html`
- `eval/assistant_route_golden.jsonl`
- `eval/run_assistant_route_eval.py`
- `tests/test_assistant_router.py`
- `tests/test_assistant_api.py`

### 修改

- `agentlab/config.py`：新增两个 assistant 配置。
- `.env.example`：同步两个配置。
- `agentlab/api/app.py`：include assistant router；`/` -> `assistant.html`；`/knowledge` -> `rag_agent.html`。
- `agentlab/api/static/rag_agent.html`、`analytics.html`：加返回统一入口链接。
- `tests/test_package_layout.py`：新增 `assistant.html` / assistant 模块导入检查。
- `tests/test_api.py`：`/` 页面测试仍应通过；如需检查 `assistant.html` 内容可加。
- `README.md`、`docs/CHANGELOG.md`、`docs/interview-notes.md`：A+ 结构、路由策略、评测和面试叙事。

### 明确不改

- `agentlab/analytics/**`
- `agentlab/rag_agent/**` 的图、检索、工具、记忆、MCP
- 现有 `/chat*`、`/analytics/*` 路由与 SSE 事件
- `docs/adr/` 历史决策
- `eval/analytics_golden.jsonl`、`eval/golden*.jsonl`

## 13. 测试

- 路由单元测试（fake model）：
  - 三种 route；解析失败/超时 -> clarify；
  - analytics 永远 `requires_confirmation=true`；
  - knowledge 高/低置信度分别 false/true；
  - recent_context 进入 prompt；
  - reason/问题 PII 脱敏。
- API 测试：
  - `/assistant/route` 401/429/200；
  - 模型异常返回 200 + clarify；
  - `/` 返回 assistant.html，`/knowledge` 返回 rag_agent.html，`/analytics` 不变；
  - route_id 非空、响应字段完整。
- 结构测试：`assistant.html` 存在；`agentlab.api.assistant.routes` 可导入；旧模块守卫继续通过。
- 评测测试：golden 文件格式、runner 指标计算（fake model），不依赖网络。
- 现有 431 + 27 保持；新增测试在实现后更新 README 的计数。
- TDD：先写失败测试，再实现。

## 14. 实施阶段

1. **路由模块**：`agentlab/assistant/router.py` + 配置 + 单元测试（fake model）。
2. **API**：`api/assistant/routes.py`/`schemas.py` + app 组装 + 401/429/超时测试。
3. **统一页面**：`assistant.html` + `/`/`/knowledge` 路由 + 静态检查；旧页面加入口链接。
4. **路由评测**：golden + runner + 报告 + README/CHANGELOG/面试笔记。
5. **最终验证**：全量测试、compileall、导入 smoke、旧路径守卫、review。

粗估：3–5 个工作日；主要工作量在统一页面和对两个 SSE 渲染器的兼容。

## 15. 风险与缓解

| 风险 | 缓解 |
|---|---|
| 路由误判 | fail-safe clarify；analytics 永远确认；路由 golden 门禁 |
| 自动执行高成本 SQL | 路由层不执行；前端确认；Analytics 自己的成本审批仍生效 |
| 路由模型被提示注入 | 路由器无工具/无数据库；问题只作为数据；JSON 结构化输出 |
| 统一页面 JS 复杂 | 复用现有 SSE 解析；不引入框架；先实现两模式再实现 auto |
| 跨模式上下文混乱 | 只共享 session_id 和 UI transcript；后端上下文隔离 |
| `sessionStorage` 丢失 | 401 时引导重新登录；不把 token 放 URL |
| 限流被路由调用消耗 | 路由与后端共用 30/min；文档说明；必要时后续拆独立限流 |
| 旧页面登录不共享 | 统一页为主入口；跨页共享 token 作为后续 polish |
| README/计数漂移 | 实现后更新测试计数；保留旧路径守卫 |

## 16. 留给 builder 的决定

- 统一页的 CSS 复用方式（复制/抽取）由 builder 决定，保持无构建步骤。
- 路由 prompt 的 few-shot 例子措辞由 builder 调整，但必须保留第 7.2 节规则。
- 路由评测 golden 的具体 40 条问题由 builder 编写，需覆盖三类和 8 条跟进。
- `reason` 的中文文案由 builder 调整，但必须脱敏。
- 旧页面跨页共享 token 是否顺手做，作为可选 polish，不阻塞本设计。

需要用户确认的只有：本设计是否批准。批准后进入实施计划（`superpowers:writing-plans`）。

## 17. Builder check resolutions（2026-11-30）

1. **自动模式的持久状态**：高置信度知识问答自动执行后保持 `自动判断`；用户在确认卡/选择卡中明确选择模式后，顶部切到该模式并保持，后续消息不再路由；点回 `自动判断` 才恢复路由。
2. **clarify 选择卡的数据分析选项**：必须带与自动确认卡相同的“只读 SQL/成本/guard/RLS/审批”文案；点击即视为进入数据分析模式的确认，不再弹第二张卡。显式 `数据分析` tab 也视为确认，并显示常驻风险提示。
