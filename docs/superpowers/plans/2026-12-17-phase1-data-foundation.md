# MarketMonitor 阶段一（数据底座与容器骨架）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在空仓库中搭建可 Docker 运行的 MarketMonitor 后端骨架，完成同花顺数据客户端、DuckDB 表结构、标的/日历与行情/指数/ETF/特色数据同步及数据校验，为后续指标与 LLM 层提供确定性数据底座。

**Architecture:** 分层 Python 包：配置加载 → 同花顺 REST 客户端（限流、重试、错误码分级）→ 同步器（按数据域分文件）→ DuckDB 仓储；FastAPI 提供健康检查接口，同步任务可通过脚本运行并记录 `job_runs`。缺失字段保留空值，原始记录统一保存 `raw_json` 便于后续扩展字段。

**Tech Stack:** Python 3.11+、httpx、DuckDB、FastAPI、Uvicorn、PyYAML、tzdata、pytest、Docker / docker-compose。

**范围说明：** 对应设计文档第 15 节阶段一。设计共五个阶段，本计划只覆盖阶段一，完成后阶段二至阶段五各自另写计划。接口参数以同花顺官方文档 `docs/api/` 为准：已核对接口（A 股快照/历史 K 线、涨停池/跌停池/炸板池/连板天梯、龙虎榜、热股榜/飙升榜/历史热股榜）按文档实现；需要按文档再核对查询参数的接口（标的代码表、交易日历、指数目录/成分、指数与场内基金历史行情）在对应任务中先核对 `docs/api/` 再跑联调，单元测试使用固定样例响应。

**文件结构：**

- `pyproject.toml`、`.gitignore`、`.env.example`、`Dockerfile`、`docker-compose.yml`
- `config/settings.yaml`、`config/universe.yaml`、`config/sectors.yaml`、`config/indicators.yaml`、`config/alerts.yaml`
- `backend/market_monitor/config.py`：配置与环境变量加载
- `backend/market_monitor/datasource/client.py`：同花顺 REST 客户端
- `backend/market_monitor/datasource/sync.py`：同步任务运行器与 `job_runs` 记录
- `backend/market_monitor/store/schema.py`、`repo.py`：DuckDB 建表与通用写入
- `backend/market_monitor/syncers/meta.py`、`prices.py`、`indices.py`、`funds.py`、`special.py`：按数据域同步
- `backend/market_monitor/validation.py`：数据校验报告
- `backend/market_monitor/api/app.py`、`backend/market_monitor/main.py`：FastAPI 入口
- `scripts/run_sync.py`：命令行同步入口
- `tests/`：单元测试

---

### Task 1: 项目骨架与配置加载

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `.env.example`
- Create: `config/settings.yaml`
- Create: `config/universe.yaml`
- Create: `config/sectors.yaml`
- Create: `config/indicators.yaml`
- Create: `config/alerts.yaml`
- Create: `backend/market_monitor/__init__.py`
- Create: `backend/market_monitor/config.py`
- Test: `tests/test_config.py`

- [ ] **Step 1: 创建项目元数据与配置文件，并编写失败的配置测试**

`pyproject.toml`：

```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "market-monitor"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "duckdb>=1.1",
  "fastapi>=0.115",
  "httpx>=0.27",
  "apscheduler>=3.10",
  "pyyaml>=6.0",
  "tzdata>=2024.1",
  "uvicorn>=0.30",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[tool.setuptools]
package-dir = {"" = "backend"}

[tool.setuptools.packages.find]
where = ["backend"]

[tool.pytest.ini_options]
pythonpath = ["backend"]
testpaths = ["tests"]
```

`.gitignore`：

```gitignore
__pycache__/
*.pyc
.pytest_cache/
.env
data/
out/
```

`.env.example`：

```dotenv
HITHINK_FINANCE_API_KEY=replace-me
LLM_API_BASE=http://127.0.0.1:3000/v1
LLM_API_KEY=replace-me
LLM_MODEL=
```

`config/settings.yaml`：

```yaml
api:
  base_url: "https://fuyao.aicubes.cn"
  key_env: "HITHINK_FINANCE_API_KEY"
  timeout_seconds: 20
  interval_seconds: 0.2
  max_retries: 3
storage:
  db_path: "/data/market.duckdb"
  strategies_dir: "/data/strategies"
timezone: "Asia/Shanghai"
```

`config/universe.yaml`：

```yaml
boards: ["main", "chinext"]
exclude_st: true
min_listing_days: 60
min_avg_turnover_20d: 100000000
max_gain_20d: 0.8
```

`config/sectors.yaml`：

```yaml
industry_index_type: "industry"
concept_index_type: "concept"
etf_mapping: {}
```

`config/indicators.yaml`：

```yaml
# 指标参数在阶段二补充
```

`config/alerts.yaml`：

```yaml
poll_times: ["10:00", "10:30", "11:00", "11:30", "13:30", "14:00", "14:30", "14:50"]
cooldown_minutes: 120
```

`backend/market_monitor/__init__.py`：

```python
"""MarketMonitor backend package."""
```

`tests/test_config.py`：

```python
from pathlib import Path

import pytest

from market_monitor.config import ConfigError, load_settings


def write_settings(tmp_path: Path) -> Path:
    (tmp_path / "settings.yaml").write_text(
        "api:\n"
        "  base_url: 'https://example.test'\n"
        "  key_env: 'TEST_API_KEY'\n"
        "  timeout_seconds: 10\n"
        "  interval_seconds: 0.5\n"
        "  max_retries: 2\n"
        "storage:\n"
        "  db_path: '/tmp/market.duckdb'\n"
        "  strategies_dir: '/tmp/strategies'\n"
        "timezone: 'Asia/Shanghai'\n",
        encoding="utf-8",
    )
    return tmp_path


def test_load_settings_from_yaml_and_env(tmp_path):
    cfg = write_settings(tmp_path)
    settings = load_settings(cfg, env={"TEST_API_KEY": "secret"})
    assert settings.api_base_url == "https://example.test"
    assert settings.api_key == "secret"
    assert settings.request_timeout_seconds == 10.0
    assert settings.request_interval_seconds == 0.5
    assert settings.max_retries == 2
    assert str(settings.db_path).endswith("market.duckdb")


def test_load_settings_missing_key_raises(tmp_path):
    cfg = write_settings(tmp_path)
    with pytest.raises(ConfigError):
        load_settings(cfg, env={})
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_config.py -v`（或 `py -m pytest tests/test_config.py -v`）
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor'`

- [ ] **Step 3: 实现配置加载**

`backend/market_monitor/config.py`：

```python
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

import yaml


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    api_base_url: str
    api_key: str
    api_key_env: str
    db_path: Path
    strategies_dir: Path
    timezone: str
    request_timeout_seconds: float
    request_interval_seconds: float
    max_retries: int


def load_settings(
    config_dir: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    if config_dir is None:
        config_dir = Path(os.environ.get("MARKET_MONITOR_CONFIG_DIR", "config"))
    env_map = os.environ if env is None else env
    settings_file = Path(config_dir) / "settings.yaml"
    raw = yaml.safe_load(settings_file.read_text(encoding="utf-8")) or {}
    api = raw.get("api", {})
    storage = raw.get("storage", {})
    key_env = str(api.get("key_env", "HITHINK_FINANCE_API_KEY"))
    api_key = str(env_map.get(key_env, "")).strip()
    if not api_key:
        raise ConfigError(f"missing API key environment variable: {key_env}")
    return Settings(
        api_base_url=str(api.get("base_url", "https://fuyao.aicubes.cn")).rstrip("/"),
        api_key=api_key,
        api_key_env=key_env,
        db_path=Path(storage.get("db_path", "/data/market.duckdb")),
        strategies_dir=Path(storage.get("strategies_dir", "/data/strategies")),
        timezone=str(raw.get("timezone", "Asia/Shanghai")),
        request_timeout_seconds=float(api.get("timeout_seconds", 20)),
        request_interval_seconds=float(api.get("interval_seconds", 0.2)),
        max_retries=int(api.get("max_retries", 3)),
    )
```

- [ ] **Step 4: 安装依赖并运行测试确认通过**

Run: `python -m pip install -e ".[dev]"`，然后 `python -m pytest tests/test_config.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
git add pyproject.toml .gitignore .env.example config backend/market_monitor/__init__.py backend/market_monitor/config.py tests/test_config.py
git commit -m "feat: 初始化项目骨架与配置加载"
```

---

### Task 2: 同花顺 REST 客户端（错误码分级、重试与限流）

**Files:**
- Create: `backend/market_monitor/datasource/__init__.py`
- Create: `backend/market_monitor/datasource/client.py`
- Test: `tests/test_client.py`

- [ ] **Step 1: 编写失败的客户端测试**

`tests/test_client.py`：

```python
import httpx
import pytest

from market_monitor.config import Settings
from market_monitor.datasource.client import ApiError, HithinkClient


def make_settings(**overrides):
    values = dict(
        api_base_url="https://example.test",
        api_key="test-key",
        api_key_env="TEST_API_KEY",
        db_path=None,
        strategies_dir=None,
        timezone="Asia/Shanghai",
        request_timeout_seconds=5.0,
        request_interval_seconds=0.0,
        max_retries=2,
    )
    values.update(overrides)
    return Settings(**values)


def make_client(handler, **overrides):
    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://example.test",
        headers={"X-api-key": "test-key"},
    )
    return HithinkClient(make_settings(**overrides), http_client=http_client, sleep=lambda _: None)


def test_get_success_returns_data():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["X-api-key"] == "test-key"
        return httpx.Response(200, json={"code": 0, "message": "ok", "request_id": "r1", "data": {"item": [1]}})

    client = make_client(handler)
    assert client.get("/api/x", params={"a": 1}) == {"item": [1]}
    assert len(calls) == 1


def test_auth_error_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 2001, "message": "未认证", "request_id": "r2", "data": None})

    client = make_client(handler)
    with pytest.raises(ApiError) as exc:
        client.get("/api/x")
    assert exc.value.code == 2001
    assert exc.value.request_id == "r2"
    assert len(calls) == 1


def test_server_error_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, json={"code": 5001, "message": "busy", "request_id": "r3", "data": None})
        return httpx.Response(200, json={"code": 0, "message": "ok", "request_id": "r4", "data": {"value": 1}})

    client = make_client(handler, max_retries=2)
    assert client.get("/api/x") == {"value": 1}
    assert len(calls) == 2


def test_rate_limit_exhausts_retries():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"code": 4001, "message": "limit", "request_id": "r5", "data": None})

    client = make_client(handler, max_retries=2)
    with pytest.raises(ApiError) as exc:
        client.get("/api/x")
    assert exc.value.code == 4001
    assert len(calls) == 3
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_client.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.datasource'`

- [ ] **Step 3: 实现客户端**

`backend/market_monitor/datasource/__init__.py`：

```python
"""DataSource clients and sync framework."""
```

`backend/market_monitor/datasource/client.py`：

```python
from __future__ import annotations

import logging
import time
from typing import Any, Callable

import httpx

from market_monitor.config import ConfigError, Settings

logger = logging.getLogger(__name__)


class ApiError(RuntimeError):
    def __init__(self, code: int, message: str, request_id: str | None = None, path: str = ""):
        super().__init__(f"api error code={code} message={message} path={path}")
        self.code = code
        self.message = message
        self.request_id = request_id
        self.path = path


def is_retryable_code(code: int) -> bool:
    return code == 4001 or 5000 <= code <= 5999


class HithinkClient:
    def __init__(
        self,
        settings: Settings,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._settings = settings
        self._sleep = sleep
        self._last_request_at = 0.0
        self._http = http_client or httpx.Client(
            base_url=settings.api_base_url,
            timeout=settings.request_timeout_seconds,
            headers={"X-api-key": settings.api_key},
        )

    def close(self) -> None:
        self._http.close()

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self._settings.api_key:
            raise ConfigError("missing API key")
        attempt = 0
        while True:
            self._throttle()
            try:
                response = self._http.get(path, params=params)
                response.raise_for_status()
                payload = response.json()
            except httpx.HTTPError as exc:
                if attempt < self._settings.max_retries:
                    attempt += 1
                    self._sleep(min(2 ** attempt * 0.5, 8.0))
                    continue
                raise RuntimeError(f"request failed path={path}: {exc}") from exc

            code = payload.get("code")
            if code == 0:
                return payload.get("data")

            err = ApiError(
                code=int(code) if code is not None else -1,
                message=str(payload.get("message", "")),
                request_id=payload.get("request_id"),
                path=path,
            )
            logger.warning("api error path=%s code=%s request_id=%s", path, err.code, err.request_id)
            if is_retryable_code(err.code) and attempt < self._settings.max_retries:
                attempt += 1
                self._sleep(min(2 ** attempt * 0.5, 8.0))
                continue
            raise err

    def _throttle(self) -> None:
        now = time.monotonic()
        wait = self._settings.request_interval_seconds - (now - self._last_request_at)
        if wait > 0:
            self._sleep(wait)
        self._last_request_at = time.monotonic()
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_client.py -v`
Expected: 4 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/datasource tests/test_client.py
git commit -m "feat: 增加同花顺 REST 客户端与错误重试处理"
```

---

### Task 3: DuckDB 表结构与通用仓储

**Files:**
- Create: `backend/market_monitor/store/__init__.py`
- Create: `backend/market_monitor/store/schema.py`
- Create: `backend/market_monitor/store/repo.py`
- Test: `tests/test_store.py`

- [ ] **Step 1: 编写失败的表结构与幂等写入测试**

`tests/test_store.py`：

```python
from datetime import date

from market_monitor.store.repo import replace_rows
from market_monitor.store.schema import init_db


EXPECTED_TABLES = {
    "job_runs", "trade_calendar", "instruments", "daily_bars", "snapshots",
    "sector_catalog", "sector_constituents", "index_bars", "etf_snapshots", "etf_bars",
    "limit_up_pool", "limit_down_pool", "limit_break_pool", "limit_up_ladder",
    "dragon_tiger", "hot_rank", "hot_rank_history",
}


def test_init_db_creates_all_tables(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    tables = {row[0] for row in conn.execute(
        "SELECT table_name FROM information_schema.tables"
    ).fetchall()}
    assert EXPECTED_TABLES <= tables
    conn.close()


def test_replace_rows_is_idempotent(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    cols = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
    first = ("600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.5, 100.0, 150.0)
    assert replace_rows(conn, "daily_bars", cols, [first]) == 1
    updated = ("600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.6, 100.0, 160.0)
    assert replace_rows(conn, "daily_bars", cols, [updated]) == 1
    rows = conn.execute("SELECT close, turnover FROM daily_bars").fetchall()
    assert rows == [(1.6, 160.0)]
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_store.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.store'`

- [ ] **Step 3: 实现表结构与仓储函数**

`backend/market_monitor/store/__init__.py`：

```python
"""DuckDB storage layer."""
```

`backend/market_monitor/store/schema.py`：

```python
from __future__ import annotations

from pathlib import Path

import duckdb

DDL_STATEMENTS = [
    """CREATE TABLE IF NOT EXISTS job_runs (
        job_name VARCHAR, trade_date VARCHAR, status VARCHAR,
        started_at TIMESTAMP, finished_at TIMESTAMP, error VARCHAR, request_id VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS trade_calendar (
        trade_date DATE PRIMARY KEY
    )""",
    """CREATE TABLE IF NOT EXISTS instruments (
        thscode VARCHAR PRIMARY KEY, ticker VARCHAR, name VARCHAR,
        exchange VARCHAR, board VARCHAR, is_st BOOLEAN, listing_date DATE
    )""",
    """CREATE TABLE IF NOT EXISTS daily_bars (
        thscode VARCHAR, trade_date DATE, adjust VARCHAR,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date, adjust)
    )""",
    """CREATE TABLE IF NOT EXISTS snapshots (
        poll_time TIMESTAMP, thscode VARCHAR, last_price DOUBLE, price_change DOUBLE,
        change_pct DOUBLE, open DOUBLE, high DOUBLE, low DOUBLE, prev_close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (poll_time, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS sector_catalog (
        index_code VARCHAR PRIMARY KEY, name VARCHAR, index_type VARCHAR, raw_json VARCHAR
    )""",
    """CREATE TABLE IF NOT EXISTS sector_constituents (
        index_code VARCHAR, thscode VARCHAR, effective_date DATE,
        PRIMARY KEY (index_code, thscode, effective_date)
    )""",
    """CREATE TABLE IF NOT EXISTS index_bars (
        thscode VARCHAR, trade_date DATE,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date)
    )""",
    """CREATE TABLE IF NOT EXISTS etf_snapshots (
        poll_time TIMESTAMP, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, volume DOUBLE, turnover DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (poll_time, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS etf_bars (
        thscode VARCHAR, trade_date DATE,
        open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
        volume DOUBLE, turnover DOUBLE,
        PRIMARY KEY (thscode, trade_date)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_up_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, limit_up_time VARCHAR, limit_up_reason VARCHAR,
        continue_day_cnt INTEGER, continue_day_text VARCHAR, seal_money DOUBLE,
        max_seal_money DOUBLE, is_st BOOLEAN, is_new BOOLEAN, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_down_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, first_limit_time VARCHAR, last_limit_time VARCHAR,
        turnover_ratio_pct DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_break_pool (
        trade_date DATE, thscode VARCHAR, name VARCHAR, last_price DOUBLE,
        change_pct DOUBLE, open_times INTEGER, turnover DOUBLE,
        turnover_ratio_pct DOUBLE, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode)
    )""",
    """CREATE TABLE IF NOT EXISTS limit_up_ladder (
        trade_date DATE, thscode VARCHAR, name VARCHAR, board VARCHAR,
        board_num INTEGER, seal_nextday BOOLEAN, sign_level INTEGER, raw_json VARCHAR,
        PRIMARY KEY (trade_date, thscode, board)
    )""",
    """CREATE TABLE IF NOT EXISTS dragon_tiger (
        trade_date DATE, board_type VARCHAR, thscode VARCHAR, name VARCHAR,
        change_pct DOUBLE, net_value DOUBLE, net_rate DOUBLE, buy_value DOUBLE,
        sell_value DOUBLE, org_net_value DOUBLE, hot_money_net_value DOUBLE,
        range_days INTEGER, limit_reason VARCHAR, raw_json VARCHAR,
        PRIMARY KEY (trade_date, board_type, thscode, range_days)
    )""",
    """CREATE TABLE IF NOT EXISTS hot_rank (
        captured_at TIMESTAMP, source VARCHAR, period VARCHAR, rank INTEGER,
        thscode VARCHAR, name VARCHAR, heat VARCHAR, rank_change INTEGER,
        rank_trend VARCHAR, raw_json VARCHAR,
        PRIMARY KEY (captured_at, source, period, rank)
    )""",
    """CREATE TABLE IF NOT EXISTS hot_rank_history (
        trade_date DATE, thscode VARCHAR, name VARCHAR, rank INTEGER,
        PRIMARY KEY (trade_date, thscode)
    )""",
]


def init_db(db_path: Path | str) -> duckdb.DuckDBPyConnection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(path))
    for statement in DDL_STATEMENTS:
        conn.execute(statement)
    return conn
```

`backend/market_monitor/store/repo.py`：

```python
from __future__ import annotations

from typing import Sequence

import duckdb


def replace_rows(
    conn: duckdb.DuckDBPyConnection,
    table: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[object]],
) -> int:
    if not rows:
        return 0
    placeholders = ", ".join(["?"] * len(columns))
    column_list = ", ".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({column_list}) VALUES ({placeholders})"
    conn.executemany(sql, rows)
    return len(rows)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_store.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/store tests/test_store.py
git commit -m "feat: 增加 DuckDB 表结构与幂等写入仓储"
```

---

### Task 4: 同步任务运行器与 job_runs 记录

**Files:**
- Create: `backend/market_monitor/datasource/sync.py`
- Test: `tests/test_sync.py`

- [ ] **Step 1: 编写失败的运行器测试**

`tests/test_sync.py`：

```python
from market_monitor.datasource.client import ApiError
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db


def test_run_job_records_success_and_failure(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    ctx = SyncContext(conn=conn, client=None, settings=None)

    assert run_job(ctx, "ok_job", "2026-12-16", lambda _: None) is True

    def boom(_):
        raise ApiError(2001, "未认证", "req-1", "/api/x")

    assert run_job(ctx, "bad_job", "2026-12-16", boom) is False

    ok_row = conn.execute(
        "SELECT status FROM job_runs WHERE job_name = 'ok_job'"
    ).fetchone()
    bad_row = conn.execute(
        "SELECT status, error, request_id FROM job_runs WHERE job_name = 'bad_job'"
    ).fetchone()
    assert ok_row == ("success",)
    assert bad_row[0] == "failed"
    assert "2001" in bad_row[1]
    assert bad_row[2] == "req-1"
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_sync.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.datasource.sync'`

- [ ] **Step 3: 实现同步上下文与任务运行器**

`backend/market_monitor/datasource/sync.py`：

```python
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

import duckdb

from market_monitor.config import Settings
from market_monitor.datasource.client import ApiError, HithinkClient


@dataclass
class SyncContext:
    conn: duckdb.DuckDBPyConnection
    client: HithinkClient | None
    settings: Settings | None


def run_job(
    ctx: SyncContext,
    job_name: str,
    trade_date: str | None,
    fn: Callable[[SyncContext], Any],
) -> bool:
    started_at = datetime.now()
    status = "success"
    error: str | None = None
    request_id: str | None = None
    try:
        fn(ctx)
    except ApiError as exc:
        status = "failed"
        error = str(exc)
        request_id = exc.request_id
    except Exception as exc:  # noqa: BLE001 - record any task failure
        status = "failed"
        error = repr(exc)
    finished_at = datetime.now()
    ctx.conn.execute(
        "INSERT INTO job_runs (job_name, trade_date, status, started_at, finished_at, error, request_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [job_name, trade_date, status, started_at, finished_at, error, request_id],
    )
    return status == "success"
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_sync.py -v`
Expected: 1 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/datasource/sync.py tests/test_sync.py
git commit -m "feat: 增加同步任务运行器与运行记录"
```

---

### Task 5: 同步公共工具、标的表与交易日历

**Files:**
- Create: `backend/market_monitor/syncers/__init__.py`
- Create: `backend/market_monitor/syncers/common.py`
- Create: `backend/market_monitor/syncers/meta.py`
- Test: `tests/test_meta.py`

说明：`/api/meta/tickers/list` 与 `/api/a-share/calendar/trading-days` 的查询参数在联调前需按 `docs/api/meta/` 再核对一次；以下实现兼容数组与 `item` 包装、日期字符串与毫秒时间戳两种返回形态。

- [ ] **Step 1: 编写失败的公共工具与元数据同步测试**

`tests/test_meta.py`：

```python
from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms, extract_items, ms_to_date, parse_date, raw_json
from market_monitor.syncers.meta import classify_board, select_stock_universe, sync_instruments, sync_trade_calendar


class FakeClient:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responses[path]


def test_common_helpers():
    day = date(2026, 12, 16)
    assert ms_to_date(date_to_ms(day)) == day
    assert parse_date("2026-12-16") == day
    assert parse_date("20261216") == day
    assert parse_date(date_to_ms(day)) == day
    assert parse_date("") is None
    assert extract_items({"item": [1]}) == [1]
    assert extract_items(None) == []
    assert raw_json({"a": "中文"}) == '{"a":"中文"}'


def test_classify_board():
    assert classify_board("600519.SH") == "main"
    assert classify_board("000001.SZ") == "main"
    assert classify_board("300750.SZ") == "chinext"
    assert classify_board("688981.SH") == "other"


def test_sync_instruments_and_calendar(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    client = FakeClient({
        "/api/meta/tickers/list": {"item": [
            {"thscode": "600519.SH", "name": "贵州茅台", "is_st": False},
            {"thscode": "300750.SZ", "name": "宁德时代"},
            {"thscode": "688981.SH", "name": "中芯国际"},
        ]},
        "/api/a-share/calendar/trading-days": {"item": [
            {"trade_date": "2026-12-15"},
            {"trade_date": "2026-12-16"},
        ]},
    })
    ctx = SyncContext(conn=conn, client=client, settings=None)

    assert sync_instruments(ctx) == 3
    assert sync_trade_calendar(ctx, date(2026, 12, 15), date(2026, 12, 16)) == 2
    assert select_stock_universe(conn) == ["300750.SZ", "600519.SH"]
    assert conn.execute("SELECT count(*) FROM trade_calendar").fetchone()[0] == 2
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_meta.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.syncers'`

- [ ] **Step 3: 实现公共工具与元数据同步**

`backend/market_monitor/syncers/__init__.py`：

```python
"""Data sync modules."""
```

`backend/market_monitor/syncers/common.py`：

```python
from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

CN_TZ = ZoneInfo("Asia/Shanghai")


def date_to_ms(day: date) -> int:
    start = datetime(day.year, day.month, day.day, tzinfo=CN_TZ)
    return int(start.timestamp() * 1000)


def ms_to_date(ms: int | float) -> date:
    return datetime.fromtimestamp(float(ms) / 1000, tz=CN_TZ).date()


def parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        return ms_to_date(value)
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(text[:10] if fmt == "%Y-%m-%d" else text, fmt).date()
        except ValueError:
            continue
    return None


def extract_items(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        items = data.get("item")
        return items if isinstance(items, list) else []
    if isinstance(data, list):
        return data
    return []


def raw_json(item: Any) -> str:
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))
```

`backend/market_monitor/syncers/meta.py`：

```python
from __future__ import annotations

from datetime import date

import duckdb

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import extract_items, parse_date

MAIN_PREFIXES = ("600", "601", "603", "605", "000", "001", "002", "003")
CHINEXT_PREFIXES = ("300", "301")


def classify_board(thscode: str) -> str:
    ticker = thscode.split(".")[0]
    if ticker.startswith(MAIN_PREFIXES):
        return "main"
    if ticker.startswith(CHINEXT_PREFIXES):
        return "chinext"
    return "other"


def sync_instruments(ctx: SyncContext) -> int:
    data = ctx.client.get("/api/meta/tickers/list")
    rows = []
    for item in extract_items(data):
        thscode = item.get("thscode") or item.get("code")
        if not thscode:
            continue
        thscode = str(thscode)
        ticker = str(item.get("ticker") or thscode.split(".")[0])
        exchange = str(item.get("exchange") or (thscode.split(".")[-1] if "." in thscode else ""))
        rows.append((
            thscode,
            ticker,
            item.get("name"),
            exchange,
            classify_board(thscode),
            bool(item.get("is_st", False)),
            parse_date(item.get("listing_date") or item.get("list_date")),
        ))
    return replace_rows(ctx.conn, "instruments", [
        "thscode", "ticker", "name", "exchange", "board", "is_st", "listing_date",
    ], rows)


def sync_trade_calendar(ctx: SyncContext, start_date: date, end_date: date) -> int:
    data = ctx.client.get("/api/a-share/calendar/trading-days", params={
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
    })
    rows = []
    for item in extract_items(data):
        if isinstance(item, dict):
            day = parse_date(item.get("trade_date") or item.get("date") or item.get("date_ms"))
        else:
            day = parse_date(item)
        if day is not None:
            rows.append((day,))
    return replace_rows(ctx.conn, "trade_calendar", ["trade_date"], rows)


def select_stock_universe(conn: duckdb.DuckDBPyConnection) -> list[str]:
    rows = conn.execute(
        "SELECT thscode FROM instruments WHERE board IN ('main', 'chinext') "
        "AND (is_st IS NULL OR is_st = FALSE) ORDER BY thscode"
    ).fetchall()
    return [row[0] for row in rows]
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_meta.py -v`
Expected: 3 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/syncers/__init__.py backend/market_monitor/syncers/common.py backend/market_monitor/syncers/meta.py tests/test_meta.py
git commit -m "feat: 增加同步公共工具、标的表与交易日历同步"
```

---

### Task 6: A 股日线与实时快照同步

**Files:**
- Create: `backend/market_monitor/syncers/prices.py`
- Test: `tests/test_prices.py`

接口依据（已核对文档 `docs/api/a-share/prices.md`）：
- 批量历史 K 线：`GET /api/a-share/prices/historical-batch`，参数 `thscodes`（最多 10 个）、`interval=1d`、`start`/`end`（毫秒）、`adjust`。
- 行情快照：`GET /api/a-share/prices/snapshot`，省略 `thscodes` 时按 `limit`/`offset` 分页全市场。

- [ ] **Step 1: 编写失败的日线与快照同步测试**

`tests/test_prices.py`：

```python
from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.prices import sync_daily_bars, sync_snapshot


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_daily_bars_chunks_codes(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    codes = [f"60000{i}.SH" for i in range(11)]

    def responder(path, params):
        assert path == "/api/a-share/prices/historical-batch"
        assert params["interval"] == "1d"
        assert params["adjust"] == "forward"
        groups = []
        for code in params["thscodes"].split(","):
            groups.append({
                "thscode": code,
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1.0, "high_price": 2.0, "low_price": 0.5,
                    "close_price": 1.5, "volume": 100.0, "turnover": 150.0,
                }],
            })
        return {"item": groups}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    total = sync_daily_bars(ctx, codes, date(2026, 12, 15), date(2026, 12, 16))
    assert total == 11
    assert len(client.calls) == 2
    assert conn.execute("SELECT count(*) FROM daily_bars").fetchone()[0] == 11
    conn.close()


def test_sync_snapshot_paginates(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        assert path == "/api/a-share/prices/snapshot"
        start = params["offset"]
        count = 2 if start == 0 else 1
        items = [{
            "thscode": f"60000{start + i}.SH",
            "last_price": 10.0, "price_change": 0.5, "price_change_ratio_pct": 5.0,
            "open_price": 9.5, "high_price": 10.2, "low_price": 9.4, "prev_price": 9.5,
            "volume": 1000.0, "turnover": 10000.0,
        } for i in range(count)]
        return {"total": 3, "item": items}

    client = FakeClient(responder)
    ctx = SyncContext(conn=conn, client=client, settings=None)
    assert sync_snapshot(ctx, "2026-12-16 10:00:00") == 3
    assert len(client.calls) == 2
    assert conn.execute("SELECT count(*) FROM snapshots").fetchone()[0] == 3
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_prices.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.syncers.prices'`

- [ ] **Step 3: 实现日线与快照同步**

`backend/market_monitor/syncers/prices.py`：

```python
from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import date_to_ms, extract_items, ms_to_date

BAR_COLUMNS = ["thscode", "trade_date", "adjust", "open", "high", "low", "close", "volume", "turnover"]
SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "last_price", "price_change", "change_pct",
    "open", "high", "low", "prev_close", "volume", "turnover",
]


def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def sync_daily_bars(
    ctx: SyncContext,
    thscodes: list[str],
    start_date: date,
    end_date: date,
    adjust: str = "forward",
) -> int:
    total = 0
    for chunk in _chunks(sorted(set(thscodes)), 10):
        data = ctx.client.get("/api/a-share/prices/historical-batch", params={
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
            "adjust": adjust,
        })
        for group in extract_items(data):
            thscode = group.get("thscode")
            rows = []
            for bar in group.get("item", []):
                rows.append((
                    thscode,
                    ms_to_date(bar["date_ms"]),
                    adjust,
                    bar.get("open_price"),
                    bar.get("high_price"),
                    bar.get("low_price"),
                    bar.get("close_price"),
                    bar.get("volume"),
                    bar.get("turnover"),
                ))
            total += replace_rows(ctx.conn, "daily_bars", BAR_COLUMNS, rows)
    return total


def sync_snapshot(
    ctx: SyncContext,
    poll_time: datetime | str,
    page_size: int = 100,
) -> int:
    poll_ts = poll_time.isoformat(sep=" ") if isinstance(poll_time, datetime) else str(poll_time)
    total_written = 0
    offset = 0
    while True:
        data = ctx.client.get("/api/a-share/prices/snapshot", params={
            "limit": page_size,
            "offset": offset,
        })
        items = extract_items(data)
        rows = [(
            poll_ts,
            item.get("thscode"),
            item.get("last_price"),
            item.get("price_change"),
            item.get("price_change_ratio_pct"),
            item.get("open_price"),
            item.get("high_price"),
            item.get("low_price"),
            item.get("prev_price"),
            item.get("volume"),
            item.get("turnover"),
        ) for item in items if item.get("thscode")]
        total_written += replace_rows(ctx.conn, "snapshots", SNAPSHOT_COLUMNS, rows)
        if not items:
            break
        offset += len(items)
        total = int(data.get("total") or 0) if isinstance(data, dict) else 0
        if total and offset >= total:
            break
    return total_written
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_prices.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/syncers/prices.py tests/test_prices.py
git commit -m "feat: 增加 A 股日线与实时快照同步"
```

---

### Task 7: 指数（行业/概念）与场内 ETF 同步

**Files:**
- Create: `backend/market_monitor/syncers/indices.py`
- Create: `backend/market_monitor/syncers/funds.py`
- Test: `tests/test_indices.py`
- Test: `tests/test_funds.py`

说明：指数目录、成分股与场内基金行情接口参数需按 `docs/api/index/`、`docs/api/fund/` 核对，单元测试使用与文档响应字段一致的固定样例。

- [ ] **Step 1: 编写失败的指数与 ETF 同步测试**

`tests/test_indices.py`：

```python
from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.indices import sync_index_bars, sync_index_catalog, sync_index_constituents


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_catalog_constituents_and_bars(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path.endswith("/catalog/ths-index-list"):
            return {"item": [{"thscode": "881101.TI", "name": "半导体", "type": "industry"}]}
        if path.endswith("/constituents/ths-stock-list"):
            return {"item": [{"thscode": "600519.SH"}, {"thscode": "000001.SZ"}]}
        if path.endswith("/prices/historical-batch"):
            return {"item": [{
                "thscode": "881101.TI",
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1000.0, "high_price": 1020.0, "low_price": 990.0,
                    "close_price": 1010.0, "volume": 100.0, "turnover": 200.0,
                }],
            }]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    assert sync_index_catalog(ctx) == 1
    assert sync_index_constituents(ctx, "881101.TI", date(2026, 12, 16)) == 2
    assert sync_index_bars(ctx, ["881101.TI"], date(2026, 12, 15), date(2026, 12, 16)) == 1
    assert conn.execute("SELECT count(*) FROM sector_catalog").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM sector_constituents").fetchone()[0] == 2
    assert conn.execute("SELECT close FROM index_bars").fetchone()[0] == 1010.0
    conn.close()
```

`tests/test_funds.py`：

```python
from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.common import date_to_ms
from market_monitor.syncers.funds import sync_etf_bars, sync_etf_snapshot


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_etf_snapshot_and_bars(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/fund/market/snapshot":
            return {"item": [{
                "thscode": "512480.SH", "name": "半导体ETF", "last_price": 1.5,
                "price_change_ratio_pct": 2.1, "volume": 100.0, "turnover": 150.0,
            }]}
        if path == "/api/fund/market/historical-batch":
            return {"item": [{
                "thscode": "512480.SH",
                "item": [{
                    "date_ms": date_to_ms(date(2026, 12, 16)),
                    "open_price": 1.4, "high_price": 1.6, "low_price": 1.3,
                    "close_price": 1.5, "volume": 100.0, "turnover": 150.0,
                }],
            }]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    assert sync_etf_snapshot(ctx, ["512480.SH"], "2026-12-16 10:00:00") == 1
    assert sync_etf_bars(ctx, ["512480.SH"], date(2026, 12, 15), date(2026, 12, 16)) == 1
    assert conn.execute("SELECT name FROM etf_snapshots").fetchone()[0] == "半导体ETF"
    assert conn.execute("SELECT close FROM etf_bars").fetchone()[0] == 1.5
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_indices.py tests/test_funds.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.syncers.indices'`

- [ ] **Step 3: 实现指数与 ETF 同步**

`backend/market_monitor/syncers/indices.py`：

```python
from __future__ import annotations

from datetime import date

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import date_to_ms, extract_items, ms_to_date, raw_json

INDEX_BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]


def sync_index_catalog(ctx: SyncContext, index_type: str | None = None) -> int:
    params = {"index_type": index_type} if index_type else None
    data = ctx.client.get("/api/a-share-index/catalog/ths-index-list", params=params)
    rows = []
    for item in extract_items(data):
        code = item.get("thscode") or item.get("index_code") or item.get("code")
        if not code:
            continue
        rows.append((
            str(code),
            item.get("name"),
            item.get("index_type") or item.get("type"),
            raw_json(item),
        ))
    return replace_rows(ctx.conn, "sector_catalog", ["index_code", "name", "index_type", "raw_json"], rows)


def sync_index_constituents(ctx: SyncContext, index_code: str, effective_date: date) -> int:
    data = ctx.client.get("/api/a-share-index/constituents/ths-stock-list", params={"thscode": index_code})
    rows = []
    for item in extract_items(data):
        code = item.get("thscode") if isinstance(item, dict) else item
        if code:
            rows.append((index_code, str(code), effective_date))
    return replace_rows(ctx.conn, "sector_constituents", ["index_code", "thscode", "effective_date"], rows)


def sync_index_bars(ctx: SyncContext, index_codes: list[str], start_date: date, end_date: date) -> int:
    total = 0
    unique = sorted(set(index_codes))
    for start in range(0, len(unique), 10):
        chunk = unique[start:start + 10]
        data = ctx.client.get("/api/a-share-index/prices/historical-batch", params={
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
        })
        for group in extract_items(data):
            rows = [(
                group.get("thscode"),
                ms_to_date(bar["date_ms"]),
                bar.get("open_price"),
                bar.get("high_price"),
                bar.get("low_price"),
                bar.get("close_price"),
                bar.get("volume"),
                bar.get("turnover"),
            ) for bar in group.get("item", [])]
            total += replace_rows(ctx.conn, "index_bars", INDEX_BAR_COLUMNS, rows)
    return total
```

`backend/market_monitor/syncers/funds.py`：

```python
from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import date_to_ms, extract_items, ms_to_date, raw_json

ETF_SNAPSHOT_COLUMNS = [
    "poll_time", "thscode", "name", "last_price", "change_pct", "volume", "turnover", "raw_json",
]
ETF_BAR_COLUMNS = ["thscode", "trade_date", "open", "high", "low", "close", "volume", "turnover"]


def sync_etf_snapshot(ctx: SyncContext, thscodes: list[str], poll_time: datetime | str) -> int:
    if not thscodes:
        return 0
    poll_ts = poll_time.isoformat(sep=" ") if isinstance(poll_time, datetime) else str(poll_time)
    data = ctx.client.get("/api/fund/market/snapshot", params={
        "thscodes": ",".join(sorted(set(thscodes))),
    })
    rows = [(
        poll_ts,
        item.get("thscode"),
        item.get("name"),
        item.get("last_price"),
        item.get("price_change_ratio_pct"),
        item.get("volume"),
        item.get("turnover"),
        raw_json(item),
    ) for item in extract_items(data) if item.get("thscode")]
    return replace_rows(ctx.conn, "etf_snapshots", ETF_SNAPSHOT_COLUMNS, rows)


def sync_etf_bars(ctx: SyncContext, thscodes: list[str], start_date: date, end_date: date) -> int:
    total = 0
    unique = sorted(set(thscodes))
    for start in range(0, len(unique), 10):
        chunk = unique[start:start + 10]
        data = ctx.client.get("/api/fund/market/historical-batch", params={
            "thscodes": ",".join(chunk),
            "interval": "1d",
            "start": date_to_ms(start_date),
            "end": date_to_ms(end_date),
        })
        for group in extract_items(data):
            rows = [(
                group.get("thscode"),
                ms_to_date(bar["date_ms"]),
                bar.get("open_price"),
                bar.get("high_price"),
                bar.get("low_price"),
                bar.get("close_price"),
                bar.get("volume"),
                bar.get("turnover"),
            ) for bar in group.get("item", [])]
            total += replace_rows(ctx.conn, "etf_bars", ETF_BAR_COLUMNS, rows)
    return total
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_indices.py tests/test_funds.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/syncers/indices.py backend/market_monitor/syncers/funds.py tests/test_indices.py tests/test_funds.py
git commit -m "feat: 增加指数与场内 ETF 同步"
```

---

### Task 8: 特色数据同步（涨跌停池、连板天梯、龙虎榜、热榜）

**Files:**
- Create: `backend/market_monitor/syncers/special.py`
- Test: `tests/test_special.py`

接口依据（已核对 `docs/api/a-share/` 对应文档）：
- 涨停/跌停/炸板池：`GET /api/a-share/special-data/limit-up-pool`、`limit-down-pool`、`limit-break-pool`，参数 `date_ms`（交易日上海零点毫秒）、`page`、`size`（最大 200），返回 `pagination.pages`。
- 连板天梯：`GET /api/a-share/special-data/limit-up-ladder`，无参数，返回近 30 交易日 `item[].boards`（六个板位）。
- 龙虎榜：`GET /api/a-share/special-data/dragon-tiger-list`，参数 `board_type=all/org`、`date=yyyy-MM-dd`；同步 `all` 与 `org` 两类，字段 `change` 为小数需乘 100 转百分比入库。
- 热榜：`/api/a-share/special-data/hot-stock-list`、`skyrocket-list`，参数 `period=day/hour`、`limit`。

异动与资讯类接口参数需按 `docs/api/a-share/` 与 `docs/api/news/` 核对，安排在阶段二（事件指标）对应的计划中实现，阶段一只保留表结构与已核对接口。

- [ ] **Step 1: 编写失败的特色数据同步测试**

`tests/test_special.py`：

```python
from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.schema import init_db
from market_monitor.syncers.special import (
    sync_dragon_tiger,
    sync_hot_lists,
    sync_limit_break_pool,
    sync_limit_down_pool,
    sync_limit_up_ladder,
    sync_limit_up_pool,
)


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        return self.responder(path, params)


def test_sync_limit_pools_and_ladder(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/limit-up-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "603986.SH", "name": "兆易创新", "last_price": 118.23,
                "price_change_ratio_pct": 10.0, "limit_up_time": "09:34",
                "limit_up_reason": "存储芯片", "continue_day_cnt": 2,
                "continue_day_text": "2连板", "seal_money": 123.0, "max_seal_money": 234.0,
                "is_st": False, "is_new": False,
            }]}
        if path == "/api/a-share/special-data/limit-down-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "000001.SZ", "name": "示例", "last_price": 9.8,
                "price_change_ratio_pct": -10.0, "first_limit_time": "09:35",
                "last_limit_time": "14:56", "turnover_ratio_pct": 4.2,
            }]}
        if path == "/api/a-share/special-data/limit-break-pool":
            return {"pagination": {"pages": 1}, "item": [{
                "thscode": "000002.SZ", "name": "示例二", "last_price": 12.5,
                "price_change_ratio_pct": 7.6, "open_times": 3,
                "turnover_ratio_pct": 8.1, "turnover": 1250000000.0,
            }]}
        if path == "/api/a-share/special-data/limit-up-ladder":
            return {"item": [{"date": "20261216", "boards": {
                "two_board": [{
                    "thscode": "603986.SH", "name": "兆易创新", "board_num": 2,
                    "seal_nextday": None, "sign_level": 1,
                }],
                "three_board": [], "four_board": [], "five_board": [],
                "six_board": [], "seven_over": [],
            }}]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_limit_up_pool(ctx, day) == 1
    assert sync_limit_down_pool(ctx, day) == 1
    assert sync_limit_break_pool(ctx, day) == 1
    assert sync_limit_up_ladder(ctx) == 1
    assert conn.execute("SELECT continue_day_cnt FROM limit_up_pool").fetchone()[0] == 2
    assert conn.execute("SELECT board FROM limit_up_ladder").fetchone()[0] == "two_board"
    conn.close()


def test_sync_dragon_tiger_and_hot_lists(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")

    def responder(path, params):
        if path == "/api/a-share/special-data/dragon-tiger-list":
            return {"stock_items": [{
                "thscode": "002407.SZ", "name": "多氟多", "change": 0.0999,
                "net_value": 178.0, "net_rate": 0.119, "buy_value": 267.0,
                "sell_value": 88.0, "org_net_value": 10.0, "hot_money_net_value": 20.0,
                "range_days": 1, "limit_reason": "半导体",
            }]}
        if path in (
            "/api/a-share/special-data/hot-stock-list",
            "/api/a-share/special-data/skyrocket-list",
        ):
            return {"item": [{
                "thscode": "603822.SH", "name": "嘉澳环保", "rank": 1,
                "heat": "1941909", "rank_change": 7, "rank_trend": "up",
            }]}
        raise AssertionError(path)

    ctx = SyncContext(conn=conn, client=FakeClient(responder), settings=None)
    day = date(2026, 12, 16)
    assert sync_dragon_tiger(ctx, day) == 2
    assert sync_hot_lists(ctx, datetime(2026, 12, 16, 10, 0)) == 4
    assert conn.execute("SELECT count(*) FROM dragon_tiger").fetchone()[0] == 2
    assert conn.execute("SELECT change_pct FROM dragon_tiger LIMIT 1").fetchone()[0] == 9.99
    assert conn.execute("SELECT count(*) FROM hot_rank").fetchone()[0] == 4
    conn.close()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_special.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.syncers.special'`

- [ ] **Step 3: 实现特色数据同步**

`backend/market_monitor/syncers/special.py`：

```python
from __future__ import annotations

from datetime import date, datetime

from market_monitor.datasource.sync import SyncContext
from market_monitor.store.repo import replace_rows
from market_monitor.syncers.common import date_to_ms, extract_items, parse_date, raw_json

BOARD_KEYS = ("two_board", "three_board", "four_board", "five_board", "six_board", "seven_over")
HOT_SOURCES = (
    ("hot_stock", "/api/a-share/special-data/hot-stock-list"),
    ("skyrocket", "/api/a-share/special-data/skyrocket-list"),
)


def _fetch_pages(client, path: str, base_params: dict, page_size: int = 200) -> list[dict]:
    items: list[dict] = []
    page = 1
    while True:
        data = client.get(path, params={**base_params, "page": page, "size": page_size})
        batch = extract_items(data)
        items.extend(batch)
        pages = 1
        if isinstance(data, dict) and isinstance(data.get("pagination"), dict):
            pages = int(data["pagination"].get("pages") or 1)
        if not batch or page >= pages:
            break
        page += 1
    return items


def sync_limit_up_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-up-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("limit_up_time"),
        item.get("limit_up_reason"), item.get("continue_day_cnt"),
        item.get("continue_day_text"), item.get("seal_money"),
        item.get("max_seal_money"), item.get("is_st"), item.get("is_new"), raw_json(item),
    ) for item in items if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct", "limit_up_time",
        "limit_up_reason", "continue_day_cnt", "continue_day_text", "seal_money",
        "max_seal_money", "is_st", "is_new", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_up_pool", columns, rows)


def sync_limit_down_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-down-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("first_limit_time"),
        item.get("last_limit_time"), item.get("turnover_ratio_pct"), raw_json(item),
    ) for item in items if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct",
        "first_limit_time", "last_limit_time", "turnover_ratio_pct", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_down_pool", columns, rows)


def sync_limit_break_pool(ctx: SyncContext, trade_date: date) -> int:
    items = _fetch_pages(
        ctx.client,
        "/api/a-share/special-data/limit-break-pool",
        {"date_ms": date_to_ms(trade_date)},
    )
    rows = [(
        trade_date, item.get("thscode"), item.get("name"), item.get("last_price"),
        item.get("price_change_ratio_pct"), item.get("open_times"),
        item.get("turnover"), item.get("turnover_ratio_pct"), raw_json(item),
    ) for item in items if item.get("thscode")]
    columns = [
        "trade_date", "thscode", "name", "last_price", "change_pct",
        "open_times", "turnover", "turnover_ratio_pct", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_break_pool", columns, rows)


def sync_limit_up_ladder(ctx: SyncContext) -> int:
    data = ctx.client.get("/api/a-share/special-data/limit-up-ladder")
    rows = []
    for day_item in extract_items(data):
        trade_date = parse_date(day_item.get("date"))
        boards = day_item.get("boards") or {}
        for board in BOARD_KEYS:
            for stock in boards.get(board, []) or []:
                if not stock.get("thscode"):
                    continue
                rows.append((
                    trade_date, stock.get("thscode"), stock.get("name"), board,
                    stock.get("board_num"), stock.get("seal_nextday"),
                    stock.get("sign_level"), raw_json(stock),
                ))
    columns = [
        "trade_date", "thscode", "name", "board", "board_num",
        "seal_nextday", "sign_level", "raw_json",
    ]
    return replace_rows(ctx.conn, "limit_up_ladder", columns, rows)


def sync_dragon_tiger(ctx: SyncContext, trade_date: date) -> int:
    total = 0
    for board_type in ("all", "org"):
        data = ctx.client.get(
            "/api/a-share/special-data/dragon-tiger-list",
            params={"board_type": board_type, "date": trade_date.isoformat()},
        )
        stock_items = data.get("stock_items", []) if isinstance(data, dict) else []
        rows = []
        for item in stock_items:
            change = item.get("change")
            rows.append((
                trade_date, board_type, item.get("thscode"), item.get("name"),
                None if change is None else round(float(change) * 100, 4),
                item.get("net_value"), item.get("net_rate"), item.get("buy_value"),
                item.get("sell_value"), item.get("org_net_value"),
                item.get("hot_money_net_value"), item.get("range_days"),
                item.get("limit_reason"), raw_json(item),
            ))
        columns = [
            "trade_date", "board_type", "thscode", "name", "change_pct",
            "net_value", "net_rate", "buy_value", "sell_value", "org_net_value",
            "hot_money_net_value", "range_days", "limit_reason", "raw_json",
        ]
        total += replace_rows(ctx.conn, "dragon_tiger", columns, rows)
    return total


def sync_hot_lists(ctx: SyncContext, captured_at: datetime | str) -> int:
    captured_ts = captured_at.isoformat(sep=" ") if isinstance(captured_at, datetime) else str(captured_at)
    total = 0
    for source, path in HOT_SOURCES:
        for period in ("day", "hour"):
            data = ctx.client.get(path, params={"period": period})
            rows = [(
                captured_ts, source, period, item.get("rank"), item.get("thscode"),
                item.get("name"), item.get("heat"), item.get("rank_change"),
                item.get("rank_trend"), raw_json(item),
            ) for item in extract_items(data) if item.get("thscode")]
            columns = [
                "captured_at", "source", "period", "rank", "thscode", "name",
                "heat", "rank_change", "rank_trend", "raw_json",
            ]
            total += replace_rows(ctx.conn, "hot_rank", columns, rows)
    return total
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_special.py -v`
Expected: 2 passed

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/syncers/special.py tests/test_special.py
git commit -m "feat: 增加涨跌停、连板、龙虎榜与热榜同步"
```

---

### Task 9: 数据校验报告、健康接口、同步入口与 Docker 骨架

**Files:**
- Create: `backend/market_monitor/validation.py`
- Create: `backend/market_monitor/api/__init__.py`
- Create: `backend/market_monitor/api/app.py`
- Create: `backend/market_monitor/main.py`
- Create: `scripts/run_sync.py`
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Test: `tests/test_validation.py`
- Test: `tests/test_api.py`

- [ ] **Step 1: 编写失败的数据校验与健康接口测试**

`tests/test_validation.py`：

```python
from datetime import date

from market_monitor.store.schema import init_db
from market_monitor.validation import build_validation_report


def test_validation_report_flags_missing_data(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    report = build_validation_report(conn, date(2026, 12, 16))
    assert "instruments is empty" in report["issues"]
    assert report["tables"]["daily_bars"] == 0
    conn.close()


def test_validation_report_ok_with_core_data(tmp_path):
    conn = init_db(tmp_path / "market.duckdb")
    conn.execute(
        "INSERT INTO instruments (thscode, ticker, name, exchange, board, is_st) "
        "VALUES ('600519.SH', '600519', '贵州茅台', 'SH', 'main', FALSE)"
    )
    conn.execute("INSERT INTO trade_calendar (trade_date) VALUES (?)", [date(2026, 12, 16)])
    conn.execute(
        "INSERT INTO daily_bars (thscode, trade_date, adjust, open, high, low, close, volume, turnover) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ["600519.SH", date(2026, 12, 16), "forward", 1.0, 2.0, 0.5, 1.5, 100.0, 150.0],
    )
    report = build_validation_report(conn, date(2026, 12, 16))
    assert report["issues"] == []
    assert report["tables"]["daily_bars"] == 1
    conn.close()
```

`tests/test_api.py`：

```python
from fastapi.testclient import TestClient

from market_monitor.api.app import app


def test_health():
    client = TestClient(app)
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_validation.py tests/test_api.py -v`
Expected: FAIL，`ModuleNotFoundError: No module named 'market_monitor.validation'`

- [ ] **Step 3: 实现校验、接口、入口与容器文件**

`backend/market_monitor/validation.py`：

```python
from __future__ import annotations

from datetime import date

import duckdb


def build_validation_report(conn: duckdb.DuckDBPyConnection, trade_date: date) -> dict:
    def count(sql: str, params: list | None = None) -> int:
        return int(conn.execute(sql, params or []).fetchone()[0])

    tables = {
        "instruments": count("SELECT count(*) FROM instruments"),
        "trade_calendar": count("SELECT count(*) FROM trade_calendar"),
        "daily_bars": count("SELECT count(*) FROM daily_bars WHERE trade_date = ?", [trade_date]),
        "snapshots": count("SELECT count(*) FROM snapshots"),
        "sector_catalog": count("SELECT count(*) FROM sector_catalog"),
        "sector_constituents": count("SELECT count(*) FROM sector_constituents"),
        "index_bars": count("SELECT count(*) FROM index_bars WHERE trade_date = ?", [trade_date]),
        "etf_bars": count("SELECT count(*) FROM etf_bars WHERE trade_date = ?", [trade_date]),
        "limit_up_pool": count("SELECT count(*) FROM limit_up_pool WHERE trade_date = ?", [trade_date]),
        "limit_down_pool": count("SELECT count(*) FROM limit_down_pool WHERE trade_date = ?", [trade_date]),
        "limit_break_pool": count("SELECT count(*) FROM limit_break_pool WHERE trade_date = ?", [trade_date]),
        "dragon_tiger": count("SELECT count(*) FROM dragon_tiger WHERE trade_date = ?", [trade_date]),
        "hot_rank": count("SELECT count(*) FROM hot_rank"),
    }
    issues: list[str] = []
    if tables["instruments"] == 0:
        issues.append("instruments is empty")
    if tables["trade_calendar"] == 0:
        issues.append("trade_calendar is empty")
    if tables["daily_bars"] == 0:
        issues.append(f"daily_bars empty for {trade_date.isoformat()}")
    return {"trade_date": trade_date.isoformat(), "tables": tables, "issues": issues}
```

`backend/market_monitor/api/__init__.py`：

```python
"""FastAPI application."""
```

`backend/market_monitor/api/app.py`：

```python
from fastapi import FastAPI

app = FastAPI(title="MarketMonitor", version="0.1.0")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
```

`backend/market_monitor/main.py`：

```python
from market_monitor.api.app import app

__all__ = ["app"]
```

`scripts/run_sync.py`：

```python
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from market_monitor.config import load_settings
from market_monitor.datasource.client import HithinkClient
from market_monitor.datasource.sync import SyncContext, run_job
from market_monitor.store.schema import init_db
from market_monitor.syncers import meta, prices, special
from market_monitor.validation import build_validation_report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MarketMonitor 阶段一同步入口")
    parser.add_argument("--date", default=date.today().isoformat(), help="交易日 YYYY-MM-DD")
    parser.add_argument("--history-start", default=None, help="日线同步起始日，默认只同步 --date 当天")
    parser.add_argument("--skip-hot", action="store_true", help="跳过实时热榜同步")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    day = date.fromisoformat(args.date)
    start = date.fromisoformat(args.history_start) if args.history_start else day
    settings = load_settings()
    conn = init_db(settings.db_path)
    client = HithinkClient(settings)
    ctx = SyncContext(conn=conn, client=client, settings=settings)

    def sync_prices(c: SyncContext) -> int:
        codes = meta.select_stock_universe(c.conn)
        return prices.sync_daily_bars(c, codes, start, day)

    jobs = [
        ("sync_instruments", lambda c: meta.sync_instruments(c)),
        ("sync_trade_calendar", lambda c: meta.sync_trade_calendar(c, date(day.year, 1, 1), day)),
        ("sync_daily_bars", sync_prices),
        ("sync_limit_up_pool", lambda c: special.sync_limit_up_pool(c, day)),
        ("sync_limit_down_pool", lambda c: special.sync_limit_down_pool(c, day)),
        ("sync_limit_break_pool", lambda c: special.sync_limit_break_pool(c, day)),
        ("sync_limit_up_ladder", lambda c: special.sync_limit_up_ladder(c)),
        ("sync_dragon_tiger", lambda c: special.sync_dragon_tiger(c, day)),
    ]
    for name, fn in jobs:
        ok = run_job(ctx, name, day.isoformat(), fn)
        print(f"[{name}] {'ok' if ok else 'failed'}")

    if not args.skip_hot and day == date.today():
        ok = run_job(ctx, "sync_hot_lists", day.isoformat(), lambda c: special.sync_hot_lists(c, datetime.now()))
        print(f"[sync_hot_lists] {'ok' if ok else 'failed'}")

    report = build_validation_report(conn, day)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    client.close()
    conn.close()
    return 0 if not report["issues"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

`Dockerfile`：

```dockerfile
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    MARKET_MONITOR_CONFIG_DIR=/app/config \
    TZ=Asia/Shanghai

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir \
    "duckdb>=1.1" "fastapi>=0.115" "httpx>=0.27" "apscheduler>=3.10" \
    "pyyaml>=6.0" "tzdata>=2024.1" "uvicorn>=0.30"

COPY backend ./backend
COPY config ./config
COPY scripts ./scripts

RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "market_monitor.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
```

`docker-compose.yml`：

```yaml
services:
  market-monitor:
    build: .
    env_file: .env
    environment:
      TZ: Asia/Shanghai
      MARKET_MONITOR_CONFIG_DIR: /app/config
    ports:
      - "8000:8000"
    volumes:
      - ./data:/data
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]
      interval: 30s
      timeout: 5s
      retries: 3
    restart: unless-stopped
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest -v`
Expected: 全部通过（配置 2、客户端 4、存储 2、同步运行器 1、元数据 3、行情 2、指数与 ETF 2、特色数据 2、校验 2、接口 1）

- [ ] **Step 5: 提交**

```bash
git add backend/market_monitor/validation.py backend/market_monitor/api backend/market_monitor/main.py scripts/run_sync.py Dockerfile docker-compose.yml tests/test_validation.py tests/test_api.py
git commit -m "feat: 增加数据校验、健康接口、同步入口与 Docker 骨架"
```

---

## 阶段一完成标准

- [ ] `python -m pytest -v` 全部通过。
- [ ] 在能访问同花顺接口的环境设置 `HITHINK_FINANCE_API_KEY` 后，先按 `docs/api/` 核对 `meta.py`、`indices.py`、`funds.py` 中的查询参数与响应字段，再运行 `python scripts/run_sync.py --date <交易日> --skip-hot`，输出校验报告 `issues` 为空。
- [ ] 在有 Docker 的环境执行 `docker compose up -d --build`，`curl http://127.0.0.1:8000/api/health` 返回 `{"status":"ok"}`，`/data` 数据卷中生成 DuckDB 文件；如执行机器没有 Docker，由用户或 CI 完成该步验证。
