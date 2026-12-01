# AgentLab 60–90 秒 Demo 口播稿

- 视频：`docs/demo/agentlab-demo.mp4`（61.7s，1440×900，MP4）
- 截图：`docs/screenshots/`
- 录屏建议：1440×900、25fps、隐藏通知和个人信息；登录页可直接跳过，或用 alice/alice-pass。

## 0–8s 开场

画面：统一入口 `/`。

口播：这是 AgentLab，一个统一入口的 Agent 作品集。同一个页面里，知识问答和数据分析由薄路由自动判断；数据分析不会直接执行，必须先确认。

## 8–25s 自动判断

操作：切到「自动判断」，输入：

> tenant_a 在 2026 年 9 月的 GMV 是多少？

口播：我问一个明确的数据分析问题。路由只做分类，不执行任何图，也不向模型暴露 SQL 工具；它给出「数据分析」建议，置信度 98%，并等待我确认。

画面：路由确认卡。

## 25–50s 确认与执行

操作：点「切换到数据分析」。

口播：确认后才进入分析模式。SQL 先过 sqlglot 的单条 SELECT 和表白名单，再走只读角色和 PostgreSQL RLS；高成本查询会触发审批，没有 checkpointer 时 fail-closed。这里返回 GMV 39,806,745.125，带 SQL、表格和 audit_id。

画面：分析结果。

## 50–75s 知识问答

操作：切回「知识问答」，输入：

> LangGraph 的 checkpointer 有什么用？

口播：再问一个知识问题。RAG 走 BM25 + pgvector + RRF，再用 bge reranker 重排；回答带 `[来源:...]` 引用。两条线共享 JWT、SSE、PII 脱敏、工具白名单和 Phoenix trace。

画面：带引用的回答。

## 75–90s 收尾

口播：项目用 50 条 Analytics golden 和 27/100 条 RAG golden 做回归，CI 门禁拦截越权、PII 和成功率回退。完整评测、runbook 和项目说明都在 README 里。

## 一页版（如果只能讲 60 秒）

1. 统一入口 + 薄路由：只分类，不执行；数据分析必须确认。
2. 确认后进入只读 SQL：sqlglot → 只读角色 → RLS → 成本/审计。
3. 结果带 SQL、表格、audit_id。
4. 知识问答走 hybrid RAG + rerank，带引用。
5. 两条线共享评测、安全、成本、trace 和 CI 门禁。
