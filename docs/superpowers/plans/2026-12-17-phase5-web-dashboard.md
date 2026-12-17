# MarketMonitor 阶段五（Web 看板、API 与调度集成）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 提供只读数据 API、策略管理/会话/确认/手动运行 API、胜率统计 API，接入 APScheduler 定时任务与盘中提醒表，并提供 Vue 3 + ECharts 看板与 Docker 部署更新。

**Architecture:** `api/app.py` 改为应用工厂 `create_app(settings=None, llm_client_factory=None, scheduler=None, start_scheduler=False)`，通过 FastAPI 依赖注入 DuckDB 连接与策略文件存储；路由拆分到 `api/routes_*.py`。scheduler 启动时注册数据同步/指标计算/收益回填/已确认策略任务；盘中轮询先同步快照并写入 `intraday_state`/`alerts_log` 基础记录（LLM 盘中监测留待真实模型配置后启用）。前端 `frontend/` 为 Vue 3 + Vite + ECharts 最小可用看板。

**Tech Stack:** FastAPI、DuckDB、APScheduler、Vue 3、Vite、ECharts、Docker 多阶段构建。

---

### Task 1: 提醒表与 API 路由

**Files:**
- Modify: `backend/market_monitor/store/schema.py`（追加 `alerts_log`、`intraday_state` 表）
  - `alerts_log(alert_id VARCHAR PRIMARY KEY, created_at TIMESTAMP, alert_type VARCHAR, strategy_id VARCHAR, trade_date DATE, content VARCHAR, dedupe_key VARCHAR, data_json VARCHAR)`
  - `intraday_state(trade_date DATE, poll_time TIMESTAMP, state_json VARCHAR, PRIMARY KEY (trade_date, poll_time))`
- Create: `backend/market_monitor/api/deps.py`（`ApiContext` dataclass + `create_app` 所需依赖）
- Create: `backend/market_monitor/api/routes_data.py`（前缀 `/api`）
- Create: `backend/market_monitor/api/routes_strategies.py`
- Modify: `backend/market_monitor/api/app.py`（`create_app(...)` 工厂，保留模块级 `app` 与 `/api/health`）
- Test: `tests/test_api_routes.py`

路由（全部 JSON，日期参数 `trade_date` 可选默认最新有数据日期；无数据返回 404 或空列表按下列约定）：

1. 数据只读：
   - `GET /api/market/state?trade_date=`：返回 `market_state_daily` 一行，无则 404。
   - `GET /api/sectors?trade_date=&sector_type=&limit=50`：返回 `sector_metrics_daily` 列表按 `rank_20d` 升序。
   - `GET /api/sectors/{sector_code}?trade_date=`：返回板块指标 + 最新成分股 `stock_metrics_daily` + 对应 ETF `etf_metrics_daily`（joins etf_mapping）+ `leader_pool`；无板块 404。
   - `GET /api/etfs?trade_date=&limit=50`：返回 `etf_metrics_daily` 列表。
   - `GET /api/events?trade_date=&limit=20`：返回 `event_items` 列表。
   - `GET /api/jobs?limit=20`：返回 `job_runs` 最近记录倒序。
2. 策略：
   - `GET /api/strategies`：返回 `strategies` 列表（schedule_json 解析为对象）。
   - `POST /api/strategies` body `{name}`：调用 `service.create_strategy`，返回策略；name 空返回 422/400。
   - `GET /api/strategies/{strategy_id}`：返回策略记录 + `strategy.yaml` 内容（存在时）+ memory 摘要；不存在 404。
   - `POST /api/strategies/{strategy_id}/chat` body `{message}`：调用 `service.send_chat_message`，返回 `{reply, tool_calls, session_entries}`；策略不存在 404。
   - `POST /api/strategies/{strategy_id}/confirm` body `{definition: object, schedule: object|null}`：调用 `service.confirm_strategy`；非法 schedule 400。
   - `POST /api/strategies/{strategy_id}/run` body `{trade_date?: "YYYY-MM-DD"}`：若提供 llm_client_factory 才能运行，否则 503 `{"detail": "LLM 未配置"}`；调用 `runner.run_strategy(trigger="manual")`；返回运行结果。
   - `GET /api/strategies/{strategy_id}/runs?limit=20`：返回 `strategy_runs` 列表。
   - `GET /api/strategies/{strategy_id}/candidates?run_id=&trade_date=&limit=100`：返回 `strategy_candidates` 列表（解析 evidence_json 为对象）。
   - `GET /api/strategies/{strategy_id}/reports?limit=20`：返回 `strategy_reports` 列表。
3. 胜率：
   - `GET /api/tracking/summary?strategy_id=&horizon_days=5`：返回 `stats.summarize_returns` 结果。
4. 提醒：
   - `GET /api/alerts?limit=50`：返回 `alerts_log` 列表。
5. 任务触发（可选）：`POST /api/jobs/backfill-returns` body 可选 `{date}`：仅当注入 settings 时运行 `backfill_returns` 并返回写入数。

实现约定：使用 FastAPI `Depends` 获取 `ApiContext`（含 settings 来源；如果无法 load_settings（无 API key）访问数据接口只使用 settings.db_path，不要求 API key：读取 db_path 可由 `MARKET_MONITOR_DB_PATH` 环境变量或默认 `/data/market.duckdb` 决定，避免测试/看板因缺数据源 key 无法启动）；`create_app(db_path=..., strategies_dir=..., llm_client_factory=None)` 显式参数优先。每请求打开 `init_db(db_path)` 连接并在结束时关闭。日期解析非法返回 400。

测试：用 `create_app(db_path=tmp/..., strategies_dir=tmp/..., llm_client_factory=FakeLLM)` + TestClient 预置合成数据，覆盖健康检查、各数据列表/详情 404、创建策略/聊天/确认/运行/候选/报告/胜率汇总/任务列表；验证 status 码与关键字段。

提交：`feat: 增加看板数据与策略管理 API`

---

### Task 2: 调度器集成与盘中快照任务

**Files:**
- Create: `backend/market_monitor/jobs/__init__.py`
- Create: `backend/market_monitor/jobs/scheduler.py`
- Modify: `backend/market_monitor/api/app.py`（lifespan：当 `start_scheduler=True` 时启动 APScheduler BackgroundScheduler，注册任务；关闭时 shutdown）
- Test: `tests/test_jobs_scheduler.py`

实现：

- `build_background_scheduler(conn_factory, settings, store, llm_client_factory)`：使用 APScheduler `BackgroundScheduler`；注册：
  - 每日 15:45：`compute_daily_indicators`（conn_factory 创建连接，计算当日指标后关闭）。
  - 每日 16:00：`backfill_returns`。
  - 已确认策略任务：调用 `register_strategy_jobs`（注意其签名需要 conn/store/llm_client_factory；job 内部每次创建新连接）。
  - 盘中轮询：从 `config/alerts.yaml` 读取 `poll_times`（默认 10:00 等），注册 job `intraday_poll` 在每个时点：调用 `prices.sync_snapshot` 写入快照，写 `intraday_state`（state_json 包含快照时间、上涨家数占比等基础统计）。盘中 LLM 提醒在无模型时跳过基础记录。
- 测试：可注入假 scheduler 或使用真实 BackgroundScheduler 的 job 列表（不真正 start）；验证按配置注册 job id/trigger；调用 `intraday_poll` 使用假 client 写入 intraday_state；app lifespan 当 start_scheduler=False 不启动调度器（TestClient 正常）。
- 注意：scheduler 模块不得在 import 时读取配置或启动线程。

提交：`feat: 增加后台调度与盘中快照任务`

---

### Task 3: Vue 3 看板与 Docker 多阶段构建

**Files:**
- Create: `frontend/package.json`、`frontend/vite.config.js`、`frontend/index.html`
- Create: `frontend/src/main.js`、`frontend/src/App.vue`、`frontend/src/api.js`
- Create: `frontend/src/views/MarketView.vue`、`SectorsView.vue`、`StrategiesView.vue`、`CandidatesView.vue`、`TrackingView.vue`
- Modify: `Dockerfile`（多阶段：node:22-alpine 构建 frontend → python:3.11-slim 复制 dist 到 `/app/frontend/dist` 并挂载静态文件；保留现有 /api）
- Modify: `backend/market_monitor/api/app.py`（若 `frontend/dist` 存在则 `app.mount("/", StaticFiles(directory=..., html=True), name="frontend")`，需放在 API 路由之后；不存在时不挂载，不影响测试）

实现：

- Vue 3 + Vue Router + ECharts（`npm` 依赖 `vue`, `vue-router`, `echarts`, `vite`, `@vitejs/plugin-vue`）。
- 页面最小可用：市场总览（显示 `/api/market/state` 字段）、行业板块（列表 `/api/sectors`）、策略管理（列表/新建/会话聊天/确认/手动运行/查看候选）、胜率统计（查询 `/api/tracking/summary`）、数据任务（`/api/jobs`）。
- `api.js` 封装 fetch JSON；错误提示展示 detail。
- 不要求本地执行 npm install/build（如环境可联网可尝试，但不要因失败阻塞）；确保文件语法完整合理。
- Dockerfile 多阶段：`FROM node:22-alpine AS frontend-builder`、`WORKDIR /frontend`、`COPY frontend/package*.json ./`、`RUN npm install`、`COPY frontend ./`、`RUN npm run build`；python 阶段 `COPY --from=frontend-builder /frontend/dist ./frontend/dist`；保持 `PYTHONPATH=/app/backend`、`MARKET_MONITOR_CONFIG_DIR=/app/config`；`COPY backend/config/scripts`；`pip install --no-cache-dir .`；`mkdir -p /data`。
- 测试：`tests/test_static_mount.py` 验证不存在 dist 时 `/api/health` 仍可用且 `/` 返回 404；存在临时 dist（通过 create_app(frontend_dist=tmp_path)）可返回 index.html。

提交：`feat: 增加 Vue 看板与多阶段 Docker 构建`

## 阶段五完成标准

- [ ] `python -m pytest -q` 全部通过。
- [ ] `python scripts/run_strategy.py --help`、`scripts/compute_indicators.py --help`、`scripts/backfill_returns.py --help` 可运行。
- [ ] 前端源码与 Docker 多阶段构建文件完整；本地不强制构建前端。
