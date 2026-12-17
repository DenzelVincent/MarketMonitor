# MarketMonitor 阶段三（LLM 接入与策略会话）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 实现 LLM 接入层、只读数据工具、策略会话文件存储与记忆压缩、策略确认→定时任务生命周期、以及定时选股运行器（读取会话记忆→工具查询→结构化候选/理由校验入库）。

**Architecture:** 新增 `backend/market_monitor/llm/`（OpenAI 兼容客户端、数据工具注册与执行、输出校验）与 `backend/market_monitor/strategies/`（会话文件存储、记忆与压缩、策略生命周期、运行器）。策略数据文件保存在 `settings.strategies_dir/<strategy_id>/`：`session.jsonl`、`strategy.yaml`、`memory.json`；运行结果与调用日志写 DuckDB。LLM 只通过只读工具查询数据库客观指标。

**Tech Stack:** Python 3.10+、httpx（OpenAI 兼容 /chat/completions、tool calling）、DuckDB、PyYAML、pytest；测试用假 LLM 客户端/固定响应，不依赖真实模型。

**范围说明：** 对应设计文档第 7、8 节与第 15 节阶段三。本阶段完成后：可创建策略、在策略会话中与模型对话（含工具调用）、确认策略生成定义与调度配置、执行策略任务产出校验后的候选与报告。FastAPI 流式会话接口、APScheduler 实际挂载与看板页面在阶段五实现；本阶段提供可被其调用的服务函数与调度配置保存。

---

### Task 1: LLM 配置与表结构扩展

**Files:**
- Modify: `backend/market_monitor/config.py`（Settings 末尾追加带默认值字段 `llm_base_url`, `llm_api_key`, `llm_model`, `llm_timeout_seconds: float = 60.0`, `llm_max_retries: int = 2`；`load_settings` 从环境变量 `LLM_API_BASE`、`LLM_API_KEY`、`LLM_MODEL` 读取，缺省为空字符串/默认值；不因缺失 LLM 配置报错）
- Modify: `.env.example`（补充 `LLM_TIMEOUT_SECONDS=60` 如需要保持不变即可）
- Modify: `backend/market_monitor/store/schema.py` 追加表：
  - `strategies(strategy_id VARCHAR PRIMARY KEY, name VARCHAR, status VARCHAR, version INTEGER, schedule_json VARCHAR, file_path VARCHAR, created_at TIMESTAMP, confirmed_at TIMESTAMP)`
  - `strategy_runs(run_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, strategy_version INTEGER, trade_date DATE, trigger VARCHAR, status VARCHAR, started_at TIMESTAMP, finished_at TIMESTAMP, model VARCHAR, call_count INTEGER, prompt_tokens INTEGER, completion_tokens INTEGER, summary VARCHAR, error VARCHAR)`
  - `strategy_candidates(candidate_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR, strategy_version INTEGER, trade_date DATE, target_type VARCHAR, code VARCHAR, name VARCHAR, grade VARCHAR, reason VARCHAR, evidence_json VARCHAR)`
  - `strategy_reports(report_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR, trade_date DATE, report_time TIMESTAMP, summary VARCHAR, changes_json VARCHAR, risks VARCHAR, raw_json VARCHAR)`
  - `llm_calls(call_id VARCHAR PRIMARY KEY, strategy_id VARCHAR, run_id VARCHAR, model VARCHAR, prompt_tokens INTEGER, completion_tokens INTEGER, latency_ms INTEGER, status VARCHAR, request_id VARCHAR, created_at TIMESTAMP)`
- Test: `tests/test_config.py` 追加默认 LLM 字段测试；`tests/test_store.py` 追加新表存在断言。

提交：`feat: 扩展 LLM 配置与策略运行相关表结构`

---

### Task 2: OpenAI 兼容 LLM 客户端

**Files:**
- Create: `backend/market_monitor/llm/__init__.py`
- Create: `backend/market_monitor/llm/client.py`
- Test: `tests/test_llm_client.py`

实现：

- `@dataclass LlmMessage` 或直接使用 dict messages；`@dataclass ToolCall(id, name, arguments_json)`；`@dataclass LlmResponse(content: str, tool_calls: list[ToolCall], prompt_tokens: int, completion_tokens: int, model: str)`。
- `class LlmError(RuntimeError)`。
- `class OpenAiCompatClient(settings: Settings, http_client: httpx.Client | None = None, sleep=time.sleep)`：
  - 校验 `settings.llm_base_url`、`settings.llm_model` 非空，缺失抛 `LlmError("LLM 未配置")`。
  - `chat(messages: list[dict], tools: list[dict] | None = None) -> LlmResponse`：POST `{base_url.rstrip('/')}/chat/completions`，headers `Authorization: Bearer {llm_api_key}`，body `{model, messages, temperature: 0, ...(tools -> tools + tool_choice:"auto")}`；解析 `choices[0].message.content`（可为 None）与 `tool_calls`（每个 function.name/arguments）；token 从 `usage.prompt_tokens/completion_tokens`。
  - 网络错误/5xx/429 重试 `settings.llm_max_retries` 次（指数退避，可注入 sleep）；4xx 与非 JSON 不重试直接 `LlmError`；响应缺少 choices 抛 `LlmError`。
  - `close()` 仅关闭自己创建的 http client。
- 测试用 `httpx.MockTransport`：纯文本响应；带 tool_calls 响应解析；HTTP 500 重试成功；HTTP 400 不重试抛 LlmError；空配置抛 LlmError；请求 body/headers 断言（含 model、messages、tools）。

提交：`feat: 增加 OpenAI 兼容 LLM 客户端`

---

### Task 3: 只读数据工具集

**Files:**
- Create: `backend/market_monitor/llm/tools.py`
- Test: `tests/test_llm_tools.py`

实现：

- `TOOL_SCHEMAS: list[dict]`：OpenAI function 工具定义，至少包含：
  - `get_market_state(trade_date)`：返回 `market_state_daily` 整行（dict，日期参数可选默认最新交易日）。
  - `get_sector_rankings(trade_date, sector_type=None, limit=10)`：按 `rank_20d` 升序（NULL 最后）返回板块指标摘要（sector_code, name, sector_type, pct_chg, ret_5d, ret_20d, rel_strength_20d, up_ratio, amount_share, vol_multiple_20d, dt_net_value, dt_org_net_value, hot_rank_count, event_count, rank_20d）。
  - `get_sector_detail(sector_code, trade_date)`：返回该板块指标 + 成分股 `stock_metrics_daily` 摘要 + 对应 ETF 指标（`etf_metrics_daily` join `etf_mapping` index_code=sector_code）+ 龙头（leader_pool）。
  - `get_stock_metrics(trade_date, thscode=None, limit=50)`：按 `stock_metrics_daily` 返回（可按 thscode 过滤）。
  - `get_etf_metrics(trade_date, limit=50)`：返回 ETF 指标及映射 index_code。
  - `get_events(trade_date, limit=20)`：返回 `event_items` 当日事件摘要（event_id, title, thscode, event_type）。
- `execute_tool(conn, name: str, arguments: dict | str) -> dict`：解析 JSON 参数字符串；未知工具抛 `ValueError`；结果必须 JSON 可序列化；对缺失表/无数据返回 `{"items": [], ...}` 或空对象而不是抛异常（查询错误除外）；限制行数最大 100。
- 测试构造合成指标数据，逐一调用工具验证返回字段/过滤/limit；验证未知工具报错；验证 arguments 支持 JSON 字符串。

提交：`feat: 增加 LLM 只读数据工具集`

---

### Task 4: 策略文件存储、会话记忆与自动压缩

**Files:**
- Create: `backend/market_monitor/strategies/__init__.py`
- Create: `backend/market_monitor/strategies/store.py`
- Create: `backend/market_monitor/strategies/memory.py`
- Test: `tests/test_strategy_store.py`

实现：

- `store.py`：
  - `StrategyFileStore(root: Path)`，`strategy_dir(strategy_id)` 创建目录；路径安全校验（仅允许字母数字下划线短横线）。
  - `append_session(strategy_id, entry: dict)`：追加一行 JSON 到 `session.jsonl`（ensure_ascii=False）；`read_session(strategy_id, limit=None) -> list[dict]`。
  - `save_strategy_definition(strategy_id, definition: dict, schedule: dict) -> int`：读取已有 `strategy.yaml`（若有）的 `version`，新版本 = 旧版本 + 1（首次为 1）；写入 `{version, definition, schedule, confirmed_at}` 到 `strategy.yaml`；保留历史文件 `strategy.v{version}.yaml`（复制/写入旧版）用于版本追溯；返回新版本号。
  - `load_strategy_definition(strategy_id) -> dict | None`（含 version/definition/schedule）。
  - `load_memory(strategy_id) -> dict`、`save_memory(strategy_id, memory: dict)`（`memory.json` 原子写：临时文件 + replace）。
- `memory.py`：
  - `build_context(store, strategy_id, chat_turns: int = 10, max_chars: int = 8000) -> dict`：读取策略定义、memory.json（strategy_summary/confirmed_points/recent_runs/memory_summary）、`session.jsonl` 末尾若干条对话；按优先级「策略定义 → memory_summary → 最近会话」组装并截断至 max_chars（保证策略定义不被截断，先裁会话再裁 memory，返回 `{system_context, session_messages}`）。
  - `estimate_chars(messages) -> int`。
  - `maybe_compress(store, strategy_id, llm_client, threshold_chars: int = 12000) -> bool`：当会话文件累计字符数超过阈值时调用 `llm_client.chat` 生成结构化摘要（prompt 要求保留策略版本变更、用户明确修正、被否决思路、风险约束，输出 JSON `{"memory_summary": "...", "confirmed_points": [...], "rejected_ideas": [...]}`），解析并合并写入 `memory.json`，并记录 `{"type":"compression","covers_until": 条数, "summary": ...}` 追加到 session.jsonl；不改写原始消息；解析失败返回 False 不破坏记忆。测试用 FakeLLM 返回固定 JSON，验证触发/不触发、原始 session 未被改写、记忆更新。
- 测试覆盖：目录创建与非法 strategy_id；session 追加与读取；定义版本升级与历史文件；memory 读写；build_context 截断优先级；maybe_compress 触发与失败路径。

提交：`feat: 增加策略会话文件存储与记忆压缩`

---

### Task 5: 策略生命周期服务（新建→会话→确认→调度配置）

**Files:**
- Create: `backend/market_monitor/strategies/service.py`
- Test: `tests/test_strategy_service.py`

实现：

- `create_strategy(conn, store, name: str) -> dict`：生成 `strategy_id`（`stg_` + uuid4 hex 前 8 位），写 `strategies` 表（status='draft', version=0, schedule_json=None, file_path=str(dir), created_at=now），创建目录与空 session/memory 文件；返回策略记录 dict。
- `send_chat_message(conn, store, llm_client, strategy_id: str, user_message: str, max_tool_rounds: int = 4) -> dict`：
  - 仅允许已存在策略（不存在抛 `StrategyNotFound`）；读取策略定义（若有）+ 记忆上下文 + 最近会话；把用户消息追加到 session.jsonl。
  - 构造 system prompt（说明是选股策略会话、可用工具、需在用户确认后给出策略定义；注明非投资建议）。
  - 调用 llm_client.chat(tools=TOOL_SCHEMAS) 循环：若有 tool_calls，执行 `execute_tool(conn, ...)`，把 assistant tool_calls 消息与 tool 结果消息追加；记录 tool 调用摘要到 session.jsonl（role="tool_summary"）；直到得到文本回复或达到 max_tool_rounds（超限追加提示并返回最后内容/报错）。
  - 追加 assistant 回复到 session.jsonl；返回 `{"reply": str, "tool_calls": [...], "session_entries": n}`。
- `confirm_strategy(conn, store, strategy_id: str, definition: dict, schedule: dict | None = None) -> dict`：
  - 校验 definition 为 dict 且非空；schedule 默认 `{"cron": "15:45", "intraday_monitor": False}`（简单 dict 保存）。
  - 调用 `store.save_strategy_definition` 得到 version；更新 `strategies` 表 status='confirmed', version=version, schedule_json=json.dumps(schedule), confirmed_at=now；追加 session.jsonl 记录 `{"type":"strategy_confirmed", "version": version, "definition": ..., "schedule": ...}`。返回 `{strategy_id, version, status, schedule}`。
- 仅 draft/confirmed 可聊天；确认前不存在定时任务（本阶段调度配置持久化在 strategies 表与 strategy.yaml，由阶段五 scheduler 读取）。
- 测试：新建→聊天（FakeLLM 返回 tool_call 再回复）→确认（版本 1）→再确认（版本 2）；未创建策略聊天报错；确认前 strategies.status 为 draft 且 schedule_json 为 None；确认后已更新；session.jsonl 内容完整。

提交：`feat: 增加策略生命周期服务`

---

### Task 6: 结构化输出校验与策略运行器

**Files:**
- Create: `backend/market_monitor/strategies/output.py`
- Create: `backend/market_monitor/strategies/runner.py`
- Test: `tests/test_strategy_runner.py`

实现：

- `output.py`：
  - `class OutputValidationError(ValueError)`。
  - `extract_json(text: str) -> dict`：支持去除 ```json 代码围栏、从首个 `{` 到最后一个 `}` 提取 JSON；解析失败抛 OutputValidationError。
  - `validate_strategy_output(conn, data: dict) -> dict`：
    - 顶层必须含 `summary`（非空字符串）、`candidates`（list）；可选 `changes`、`risks`。
    - 每个 candidate：`target_type` ∈ {industry, concept, etf, stock}；`code` 非空字符串；`grade` ∈ {观察, 关注, 候选}；`reason` 非空字符串；`evidence` 可为 list 或 dict/字符串（保存为 JSON）；同名标的不得重复。校验 code 存在性：industry/concept 查 `sector_catalog.index_code` 且类型匹配（若 index_type 为空则宽松）；etf 查 `etf_mapping.etf_code` 或 `etf_bars.thscode`；stock 查 `instruments.thscode`（不强制 board 过滤，但必须属于 instruments）。不存在抛 OutputValidationError。
    - 返回规范化 dict（candidates 补齐 name 从数据库或空串、evidence 序列化）。
  - 测试提取围栏 JSON、坏 JSON、缺字段、重复、非法类型/等级、不存在代码。
- `runner.py`：
  - `run_strategy(conn, store, llm_client, strategy_id: str, trade_date: date, trigger: str = "scheduled", max_tool_rounds: int = 6, max_output_retries: int = 1) -> dict`：
    - 读取 `strategies` 表与 `strategy.yaml`；策略不存在或未确认抛 ValueError；未确认不得运行。
    - 生成 `run_id`（`run_` + uuid hex 前 12 位），先写 `strategy_runs` 初始记录 status='running'。
    - 组装消息：system prompt 包含策略定义 JSON + memory 记忆摘要 + 要求输出严格 JSON schema（summary/candidates/changes/risks，code 需来自工具查询结果）；user 消息包含 trade_date 与运行指令；提供 TOOL_SCHEMAS。
    - 工具循环调用 llm_client.chat（记录每次调用到 `llm_calls` 表：call_id, strategy_id, run_id, model, prompt_tokens, completion_tokens, latency_ms, status, created_at）；tool_calls 执行并回填工具结果消息；循环结束得到最终文本内容。
    - `extract_json` + `validate_strategy_output`；校验失败时把错误信息作为 user 消息反馈再请求一次（最多 max_output_retries 次），仍失败则 run status='failed'、error 非空、返回结果 dict 中 ok=False，不写候选。
    - 成功：写 `strategy_reports`（summary、changes_json、risks、raw_json）与 `strategy_candidates`（candidate_id=`cand_`+uuid hex 前 12 位，target_type/code/name/grade/reason/evidence_json）；更新 strategy_runs status='success'、finished_at、call_count、tokens、summary；追加 session.jsonl `{"type":"run_summary","run_id", "trade_date", "summary", "candidate_count"}` 与 memory.json 的 `recent_runs`（保留最近 10 条）。
    - 异常（LlmError 等）记录 failed 与 error，返回 `{run_id, ok: False, error}`，不向上抛出（除参数/策略状态错误）。
  - 测试用 FakeLLM：场景1 直接返回合法 JSON（含 industry/etf/stock 候选，数据库预置目录和代码）→成功写报告/候选/运行记录/session/memory；场景2 第一次输出非法 JSON，第二次合法→重试成功、candidates 正常；场景3 一直非法→failed、无候选；场景4 未确认策略运行抛错；验证幂等/唯一 run_id；验证证据与理由入库。

---

### Task 7: 调度配置与阶段三集成入口

**Files:**
- Create: `backend/market_monitor/strategies/scheduler.py`
- Create: `scripts/run_strategy.py`
- Test: `tests/test_strategy_scheduler.py`

实现：

- `scheduler.py`：
  - `parse_schedule_time(schedule: dict) -> tuple[int, int]`：读取 `schedule["cron"]` 形如 "HH:MM"（默认 "15:45"），非法抛 ValueError。
  - `list_confirmed_strategies(conn) -> list[dict]`：查询 strategies status='confirmed' 及 schedule_json 解析。
  - `register_strategy_jobs(scheduler, conn, store, llm_client_factory, job_func=None)`：为每个 confirmed 策略按 parse_schedule_time 注册每日 cron 任务（APScheduler `CronTrigger(hour, minute)`），job id = `strategy:{strategy_id}`；任务函数默认调用 `run_strategy(conn, store, llm_client_factory(), strategy_id, date.today(), trigger="scheduled")`；可注入 job_func 便于测试；重复调用先移除已存在 job 再注册（幂等）。仅依赖 APScheduler 接口，测试可用假 scheduler 记录 add_job/remove_job 调用。
- `scripts/run_strategy.py`：argparse `--strategy-id`、`--date YYYY-MM-DD`；加载 settings/init_db/load_indicator_config 不需要；构造 `OpenAiCompatClient(settings)`、`StrategyFileStore(settings.strategies_dir)`；调用 `run_strategy(..., trigger="manual")`；打印结果 JSON；错误返回 2；关闭 client/conn。
- 测试 parse_schedule_time 合法/非法/缺省；list_confirmed_strategies 过滤；register_strategy_jobs 为 confirmed 策略注册、跳过 draft、重复注册幂等；脚本 --help。

提交：`feat: 增加策略调度配置与运行入口`

## 阶段三完成标准

- [ ] `python -m pytest -q` 全部通过（新增测试覆盖 LLM 客户端、工具、存储/压缩、生命周期、输出校验、运行器、调度）。
- [ ] 无真实模型调用依赖（全部使用 FakeLLM/模拟 HTTP）。
- [ ] `python scripts/run_strategy.py --help` 可运行。
