# MarketMonitor 阶段二（指标层）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在阶段一数据底座之上，计算并落库确定性客观指标：个股指标、行业与概念板块指标（含资金代理与事件计数）、场内 ETF 指标、龙头股池、市场风格与情绪指标，供后续 LLM 数据工具与看板使用。

**Architecture:** 新增 `backend/market_monitor/indicators/` 纯计算包：从 DuckDB 原始表读取数据，按交易日计算指标并写入 `stock_metrics_daily`、`sector_metrics_daily`、`etf_metrics_daily`、`leader_pool`、`market_state_daily`；全部写入按 `replace_rows` 幂等覆盖；参数来自 `config/indicators.yaml`。新增 `scripts/compute_indicators.py` 作为每日指标计算入口。

**Tech Stack:** Python 3.10+、DuckDB、PyYAML、pytest；不使用 pandas（用 DuckDB 查询 + Python 标准库统计）。

**范围说明：** 对应设计文档第 15 节阶段二与第 6 节指标定义。事件维度先以 `event_items` 表为数据源做板块事件计数；真实资讯/异动采集接口参数需按官方文档核对后在后续补充采集器，本阶段不阻塞指标计算（表为空时事件计数为 0/NULL）。

---

### Task 1: 指标表结构扩展与指标配置

**Files:**
- Modify: `backend/market_monitor/store/schema.py`（在 DDL_STATEMENTS 末尾追加新表）
- Create: `backend/market_monitor/indicators/__init__.py`
- Create: `backend/market_monitor/indicators/config.py`
- Modify: `config/indicators.yaml`
- Test: `tests/test_indicator_config.py`

新增表（`CREATE TABLE IF NOT EXISTS`）：

- `etf_mapping(etf_code VARCHAR PRIMARY KEY, index_code VARCHAR, name VARCHAR)`
- `event_items(event_id VARCHAR PRIMARY KEY, trade_date DATE, event_time TIMESTAMP, source VARCHAR, event_type VARCHAR, thscode VARCHAR, title VARCHAR, content VARCHAR, raw_json VARCHAR)`
- `stock_metrics_daily(trade_date DATE, thscode VARCHAR, name VARCHAR, close DOUBLE, pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE, ret_60d DOUBLE, ma20 DOUBLE, ma60 DOUBLE, above_ma20 BOOLEAN, above_ma60 BOOLEAN, avg_turnover_20d DOUBLE, vol_multiple_5d DOUBLE, vol_multiple_20d DOUBLE, is_st BOOLEAN, board VARCHAR, PRIMARY KEY (trade_date, thscode))`
- `sector_metrics_daily(trade_date DATE, sector_code VARCHAR, sector_type VARCHAR, name VARCHAR, close DOUBLE, pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE, ret_60d DOUBLE, rel_strength_20d DOUBLE, up_ratio DOUBLE, above_ma20_ratio DOUBLE, divergence DOUBLE, amount_share DOUBLE, vol_multiple_5d DOUBLE, vol_multiple_20d DOUBLE, dt_net_value DOUBLE, dt_org_net_value DOUBLE, dt_hot_money_net_value DOUBLE, dt_stock_count INTEGER, hot_rank_count INTEGER, hot_rank_change_sum INTEGER, event_count INTEGER, rank_20d INTEGER, rank_change_5d INTEGER, raw_json VARCHAR, PRIMARY KEY (trade_date, sector_code))`
- `etf_metrics_daily(trade_date DATE, thscode VARCHAR, name VARCHAR, index_code VARCHAR, close DOUBLE, pct_chg DOUBLE, ret_5d DOUBLE, ret_20d DOUBLE, rel_strength_20d DOUBLE, vol_multiple_5d DOUBLE, vol_multiple_20d DOUBLE, turnover DOUBLE, PRIMARY KEY (trade_date, thscode))`
- `leader_pool(trade_date DATE, sector_code VARCHAR, thscode VARCHAR, name VARCHAR, rank INTEGER, avg_turnover_20d DOUBLE, ret_20d DOUBLE, PRIMARY KEY (trade_date, sector_code, thscode))`
- `market_state_daily(trade_date DATE PRIMARY KEY, style_label VARCHAR, hs300_above_ma20 BOOLEAN, hs300_above_ma60 BOOLEAN, hs300_vol_20d DOUBLE, small_large_ratio_20d DOUBLE, growth_value_ratio_20d DOUBLE, total_turnover DOUBLE, turnover_percentile_60d DOUBLE, limit_up_count INTEGER, limit_down_count INTEGER, limit_break_count INTEGER, seal_rate DOUBLE, max_board_height INTEGER, promotion_rate DOUBLE, up_ratio DOUBLE, median_pct_chg DOUBLE, sentiment_score DOUBLE, sentiment_label VARCHAR, raw_json VARCHAR)`

`config/indicators.yaml` 默认内容：

```yaml
windows:
  return_days: [1, 5, 20, 60]
  ma_days: [20, 60]
  volume_days: [5, 20]
benchmark_index: "000300.SH"
broad_indices: ["000001.SH", "000300.SH", "000905.SH", "000852.SH", "399006.SZ"]
small_index: "000852.SH"
large_index: "000300.SH"
growth_index: "399006.SZ"
value_index: "000300.SH"
leaders_per_sector: 3
```

`indicators/config.py` 提供：

```python
@dataclass(frozen=True)
class IndicatorConfig:
    return_days: tuple[int, ...] = (1, 5, 20, 60)
    ma_days: tuple[int, ...] = (20, 60)
    volume_days: tuple[int, ...] = (5, 20)
    benchmark_index: str = "000300.SH"
    broad_indices: tuple[str, ...] = ("000001.SH", "000300.SH", "000905.SH", "000852.SH", "399006.SZ")
    small_index: str = "000852.SH"
    large_index: str = "000300.SH"
    growth_index: str = "399006.SZ"
    value_index: str = "000300.SH"
    leaders_per_sector: int = 3


def load_indicator_config(config_dir: Path | None = None) -> IndicatorConfig:
    """读取 config_dir/indicators.yaml（默认 MARKET_MONITOR_CONFIG_DIR 或 "config"）；文件缺失用默认值，字段缺失用默认值。"""
```

- [ ] 编写 `tests/test_indicator_config.py`：加载临时 YAML 覆盖默认值；空/缺失 YAML 返回默认值；断言新表存在（init_db 后检查 information_schema）。
- [ ] 运行测试确认失败→实现→通过；提交 `feat: 增加指标表结构与指标配置`。

---

### Task 2: 个股指标、ETF 指标与龙头股池

**Files:**
- Create: `backend/market_monitor/indicators/stocks.py`
- Create: `backend/market_monitor/indicators/etf.py`
- Create: `backend/market_monitor/indicators/leaders.py`
- Test: `tests/test_stock_metrics.py`
- Test: `tests/test_etf_metrics.py`
- Test: `tests/test_leaders.py`

约定：读 `daily_bars`/`etf_bars`/`index_bars` 时使用 `adjust='forward'`（指数/ETF 无 adjust 列）；所有窗口按交易日升序取最近 N 根（含当日）；数据不足返回 `None`。

1. `stocks.compute_stock_metrics(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> int`
   - 读取 `daily_bars` 中 `trade_date <= 目标日` 的全部前复权日线（按 thscode, trade_date 排序；至少覆盖目标日前 60 个交易日窗口，直接读取全部前复权数据即可）。
   - 对每个含目标日日线的股票：`pct_chg = close/prev_close - 1`（前一根日线存在时）；`ret_5d/20d/60d = close/close_n_days_ago - 1`（取序列中向前 N 根，若不足为 None）；`ma20/ma60` = 最近 20/60 根收盘均值；`above_ma20/above_ma60` = close > 均线（均线 None 时为 None）；`avg_turnover_20d` = 最近 20 根 turnover 均值；`vol_multiple_5d/20d` = 当日 volume / 最近 5/20 根 volume 均值（均值为 0/None 时为 None）；`name/is_st/board` 来自 `instruments`（缺失则 None/False/None）。
   - 写入 `stock_metrics_daily`（replace_rows），返回行数。
   - 测试构造 3 只股票 70 个交易日合成日线（价格线性递增、成交量恒定或翻倍），验证第 70 日各项数值；验证不足窗口返回 None；验证重复计算幂等。

2. `etf.compute_etf_metrics(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> int`
   - 由 `etf_bars` 计算 `pct_chg`、`ret_5d`、`ret_20d`、`vol_multiple_5d`、`vol_multiple_20d`、`turnover`。
   - 名称：优先取 `etf_snapshots` 该代码最新记录名称，否则 `etf_mapping.name`，否则 None。
   - 映射：从 `etf_mapping` 取 `index_code`；若存在且 `index_bars` 有对应指数的 20 日收益，则 `rel_strength_20d = etf_ret_20d - index_ret_20d`，否则 None。
   - 写入 `etf_metrics_daily` 返回行数。
   - 测试合成 25 日 ETF 与指数日线 + etf_mapping，验证收盘/收益/相对强度/量能倍数；无映射时 rel_strength_20d 为 None。

3. `leaders.compute_leader_pool(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> int`
   - 取每个 `sector_code` 在 `sector_constituents` 中 `effective_date <= trade_date` 的最新一组成分股（每个 industry_code 取最大 effective_date）。
   - 与 `stock_metrics_daily`（trade_date 当日）关联，按 `avg_turnover_20d DESC`（NULL 最后）排序，每行业取前 `cfg.leaders_per_sector` 只；rank 从 1 开始；写入 `leader_pool(trade_date, sector_code, thscode, name, rank, avg_turnover_20d, ret_20d)`，返回写入行数。
   - 测试两个行业、各自 4 只成分股，验证各取前 3 且按均额降序；历史 effective_date 取最新一组。

---

### Task 3: 行业与概念板块指标（含资金代理与事件计数）

**Files:**
- Create: `backend/market_monitor/indicators/sectors.py`
- Test: `tests/test_sector_metrics.py`

`compute_sector_metrics(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> int`：

- 遍历 `sector_catalog` 的每个指数（`sector_code = index_code`、`sector_type = index_type`、`name`）。
- 指数行情来自 `index_bars`：`close`、`pct_chg`、`ret_5d/20d/60d`（同股票窗口口径）；`vol_multiple_5d/20d` 用指数 `turnover` 相对 5/20 日均值；`rel_strength_20d = sector_ret_20d - benchmark_ret_20d`（基准来自 `index_bars` 的 `cfg.benchmark_index`，缺失为 None）。
- 最新成分股（同 Task 2 口径），关联 `stock_metrics_daily` 当日：
  - `up_ratio` = pct_chg > 0 的数量 / pct_chg 非空数量（无数据 None）
  - `above_ma20_ratio` = above_ma20 为 True 的数量 / above_ma20 非空数量
  - `divergence` = 成分股 pct_chg 的总体标准差（少于 2 个有效值为 None）
  - `amount_share` = 成分股当日 turnover 之和 / 全市场当日 daily_bars turnover 之和（分母 0 或成分无数据时 None）
- 资金代理：
  - 龙虎榜：`dragon_tiger` 当日 `board_type='all'` 且 `range_days=1`，按成分股匹配；`dt_net_value` 合计、`dt_org_net_value` 合计、`dt_hot_money_net_value` 合计、`dt_stock_count` 去重股票数（无记录时 0 或 None？约定：无记录时计数 0，金额类 None）。
  - 热榜：`hot_rank` 中 `CAST(captured_at AS DATE) = trade_date` 且 `source='hot_stock'` 且 `period='day'`，按成分股匹配；`hot_rank_count` 去重股票数，`hot_rank_change_sum` = rank_change 数值之和（无记录 0/None 约定同上：计数 0，change 和无记录 None）。
  - 事件：`event_items` 中 `trade_date = 目标日` 且 `thscode` 属于成分股的数量（`event_count`，无记录 0）。
- 排名：按 `ret_20d` 在全部板块中降序生成 `rank_20d`（None 排最后）；`rank_change_5d`：用 `trade_calendar` 找目标日前第 5 个交易日，若该日 `sector_metrics_daily` 已有该板块 `rank_20d`，则 `rank_change_5d = 前排名 - 当前排名`，否则 None。
- `raw_json` 存 None；所有写入 `sector_metrics_daily` 幂等 replace_rows，返回行数。
- 测试：构造 2 个行业指数各 25 日行情、3 只成分股、1 条龙虎榜、1 条热榜、1 条事件，验证收益、宽度、分化度、成交额占比、龙虎榜/热榜/事件计数、相对强度和排名；验证无映射/无数据显示 None/0 符合约定；验证重算幂等。

---

### Task 4: 市场风格与情绪指标

**Files:**
- Create: `backend/market_monitor/indicators/market.py`
- Test: `tests/test_market_state.py`

`compute_market_state(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> int`：

- 风格：
  - 基准指数 `cfg.benchmark_index`（默认 000300.SH）在 `index_bars` 截至目标日的 `close` 与 20/60 日均线：`hs300_above_ma20`、`hs300_above_ma60`（布尔，数据不足 None）。
  - `hs300_vol_20d`：基准指数最近 20 个交易日收益率（相邻收盘）的标准差 × sqrt(252)（不足 2 个收益率 None）。
  - `small_large_ratio_20d` = 小盘指数 `cfg.small_index` 20 日收益 − 大盘指数 `cfg.large_index` 20 日收益（数据不足 None）；`growth_value_ratio_20d` = 成长 `cfg.growth_index` 20 日收益 − 价值 `cfg.value_index` 20 日收益。
  - `style_label`：基准两条均线都满足为 True -> "多头"；都为 False -> "空头"；否则 "震荡"；均线缺失时 None。
- 情绪：
  - `limit_up_count`/`limit_down_count`/`limit_break_count`：当日对应池表计数；`seal_rate = limit_up/(limit_up + limit_break)`（分母 0 则 None）；`max_board_height = max(limit_up_pool.continue_day_cnt)`（无涨停 None）。
  - `promotion_rate`：`limit_up_ladder` 当日记录中 `seal_nextday IS NOT NULL` 的行，True 数量 / 非空数量（无样本 None）。
  - `up_ratio`/`median_pct_chg`：`stock_metrics_daily` 当日全部有效 `pct_chg`（无样本 None）。
  - `sentiment_score`（0-100 双精度，保留 2 位）：基准 50；若 up_ratio 非空加 `(up_ratio - 0.5) * 100`；若 seal_rate 非空加 `(seal_rate - 0.5) * 40`；若涨停跌停计数存在加 `clamp((limit_up - limit_down) / max(limit_up + limit_down, 1) * 20, -20, 20)`；结果 clamp 0-100。
  - `sentiment_label`：score < 20 "冰点"、< 40 "偏冷"、<= 60 "中性"、<= 80 "偏热"、> 80 "过热"；score 为 None 时 None。
  - `total_turnover`：当日 `daily_bars` turnover 之和（无数据 None）；`turnover_percentile_60d`：截至目标日最近 60 个交易日全市场成交额序列中，当日成交额的分位（<=当日值的数量 / 总数，0-1；数据不足 None 或按现有数据计算，测试中用 3 天简单数据断言）。
  - `raw_json`：JSON 字符串包含各分项（up_ratio、seal_rate、limit_up、limit_down 等）。
- 写入 `market_state_daily` 幂等 replace_rows，返回 1。
- 测试：构造基准/小盘/成长指数 25 日行情、涨停/跌停/炸板池、连板天梯、5 只股票指标，验证风格标签、波动率、情绪分数与标签、promotion_rate、成交额分位；重复计算幂等。

---

### Task 5: 指标计算管道、命令行入口与集成测试

**Files:**
- Create: `backend/market_monitor/indicators/pipeline.py`
- Create: `scripts/compute_indicators.py`
- Test: `tests/test_indicators_pipeline.py`

1. `indicators/pipeline.py`：`compute_daily_indicators(conn, trade_date: date, cfg: IndicatorConfig | None = None) -> dict[str, int]`
   - 顺序：`stock_metrics` → `etf_metrics` → `leader_pool` → `sector_metrics` → `market_state`；返回各步写入行数字典；单步异常直接抛出（由调用方 job 记录）。
2. `scripts/compute_indicators.py`：argparse `--date YYYY-MM-DD`；`load_settings`、`init_db`；`load_indicator_config()`；try/except 打印错误返回 2；调用 `compute_daily_indicators` 并通过 `run_job` 记录 `job_runs`（job_name="compute_indicators"）；打印结果 JSON 并关闭连接。
3. `tests/test_indicators_pipeline.py`：构造最小但完整的合成数据集（指数、成分、个股、ETF+映射、涨跌停池、连板、龙虎榜、热榜、事件），运行 `compute_daily_indicators` 两次，断言返回字典各表行数 >0、第二次结果行数不翻倍（幂等）、跨表字段一致（如 market_state.up_ratio 与 stock_metrics 一致）。运行完整 pytest 全部通过。
4. 提交 `feat: 增加指标计算管道与命令行入口`。

## 阶段二完成标准

- [ ] `python -m pytest -q` 全部通过。
- [ ] `scripts/compute_indicators.py --help` 可运行。
- [ ] 合成数据集成测试证明 5 步管道可重复执行且结果幂等。
