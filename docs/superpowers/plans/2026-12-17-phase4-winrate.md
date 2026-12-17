# MarketMonitor 阶段四（胜率跟踪）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 对策略运行产出的候选（行业/概念/ETF/股票）按交易日回填 T+1/T+3/T+5 收益、基准与超额收益，处理停牌/一字涨停无法成交，并提供按策略、版本、标的类型、分级的胜率统计。

**Architecture:** 新增 `backend/market_monitor/tracking/` 包：`backfill.py` 读取 `strategy_candidates` 与行情表写入 `strategy_returns`；`stats.py` 聚合统计返回结构化结果；`scripts/backfill_returns.py` 命令行入口通过 `run_job` 记录任务运行。

**Tech Stack:** Python 3.10+、DuckDB、pytest。

---

### Task 1: strategy_returns 表与收益回填

**Files:**
- Modify: `backend/market_monitor/store/schema.py`（追加表）
- Create: `backend/market_monitor/tracking/__init__.py`
- Create: `backend/market_monitor/tracking/backfill.py`
- Test: `tests/test_tracking_backfill.py`

新增表：

`strategy_returns(candidate_id VARCHAR, horizon_days INTEGER, strategy_id VARCHAR, strategy_version INTEGER, trade_date DATE, target_type VARCHAR, code VARCHAR, grade VARCHAR, filled BOOLEAN, unfilled_reason VARCHAR, entry_date DATE, entry_price DOUBLE, exit_date DATE, exit_price DOUBLE, return_pct DOUBLE, benchmark_code VARCHAR, benchmark_return_pct DOUBLE, excess_return_pct DOUBLE, computed_at TIMESTAMP, PRIMARY KEY (candidate_id, horizon_days))`

实现 `backfill_returns(conn, horizons=(1, 3, 5), trade_date: date | None = None) -> int`：

- 读取 `strategy_candidates`（可按 trade_date 过滤）。
- 交易日序列取自 `trade_calendar`（升序）；对候选的 `trade_date` 找到其后的第 horizon 个交易日 `exit_date` 与第 1 个交易日 `entry_date`；若 `trade_calendar` 中没有对应日期则跳过该 horizon（后续补跑）。
- 入口价 `entry_price` 取 `entry_date` 行情开盘价（无开盘价用收盘价，仍无则视为暂不可成交跳过？约定：股票/ETF T+1 无行情视为停牌 -> filled=False, reason="suspended"；指数无行情跳过）。
  - 股票：`daily_bars`（adjust='forward'）；ETF：`etf_bars`；行业/概念：`index_bars`。
  - 股票 T+1 一字涨停判定：bar 存在且 open==high==low==close 且 `close/prev_close - 1 >= limit_threshold - 0.005`；limit_threshold 主板 10%（instruments.is_st 为真 5%），创业板 20%；满足则 filled=False, reason="limit_up_unfillable"（ETF/指数不做该判定）。
- 出场价 `exit_price` 取 `exit_date` 收盘价；`return_pct = exit_price/entry_price - 1`（用百分数? 约定统一用小数，如 0.05 表示 5%）。
- 基准：股票主板 `000300.SH`、创业板 `399006.SZ`；ETF 取 `etf_mapping.index_code`（无映射用 `000300.SH`）；行业/概念用 `000300.SH`。基准收益用 `index_bars` 同一 `entry_date` 开盘价（无则收盘价）到 `exit_date` 收盘价计算；基准数据缺失时基准/超额为 None。
- `filled=False` 时 return_pct/benchmark/excess 均为 None。
- 写入 `strategy_returns`（replace_rows），返回写入行数；重复执行幂等。
- 测试：构造交易日历 10 天，分别覆盖股票（主板填写正常收益、创业板一字涨停、停牌无 T+1 行情）、ETF（有映射与无映射）、行业指数候选；验证 entry/exit 日期与价格、return_pct 与超额收益、unfilled 标记、数据未到位 horizon 跳过、幂等重跑。基准价格用已知数值便于断言。

提交：`feat: 增加候选收益回填`

---

### Task 2: 胜率统计与命令行入口

**Files:**
- Create: `backend/market_monitor/tracking/stats.py`
- Create: `scripts/backfill_returns.py`
- Test: `tests/test_tracking_stats.py`

实现：

- `summarize_returns(conn, strategy_id: str | None = None, horizon_days: int = 5) -> dict`：返回按分组键 `strategy_id/strategy_version/target_type/grade`（以及可选的 `trade_date` 分组，默认聚合）的统计列表：
  - 每组字段：`key`（dict 分组维度）、`sample_count`（全部候选数）、`filled_count`、`unfilled_count`、`positive_win_rate`（filled 中 return_pct>0 占比）、`excess_win_rate`（filled 且 excess_return_pct 非空时 >0 占比）、`avg_return`、`avg_excess_return`、`profit_loss_ratio`（平均正收益 / 平均亏损绝对值，无亏损则 None）、`horizon_days`。
  - 仅统计指定 horizon_days；返回 `{"horizon_days": horizon_days, "groups": [...]}`；空数据返回空 groups。
- `scripts/backfill_returns.py`：argparse `--date YYYY-MM-DD`（可选，默认 None 全量）、`--horizons`（默认 "1,3,5"）；load_settings/init_db；用 `run_job(..., "backfill_returns", date_str, fn)` 调用 `backfill_returns`；打印写入行数 JSON；failed 返回 1；关闭连接。
- 测试：构造 `strategy_returns` 测试数据（含 filled/unfilled、正/负/零收益、超额收益、不同 target_type/grade/strategy），断言分组统计数值与盈亏比 None 情况；测试 `--help` 可运行。

提交：`feat: 增加胜率统计与收益回填入口`

## 阶段四完成标准

- [ ] `python -m pytest -q` 全部通过。
- [ ] `python scripts/backfill_returns.py --help` 可运行。
- [ ] 重复回填幂等，无法成交样本单列且不进入胜率/均值统计。
