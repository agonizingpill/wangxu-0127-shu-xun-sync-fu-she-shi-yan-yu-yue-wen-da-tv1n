"""Open the small SQLite store and apply local migrations atomically."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import threading

from runtime.errors import BusinessError

BASE = Path(__file__).resolve().parents[1]
DOMAIN = BASE / "domain"


def location():
    return Path(os.environ.get("SERVICE_DATABASE", "./data/service.sqlite3"))


def statements(path):
    buffer = []
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        buffer.append(line)
        value = "".join(buffer)
        if sqlite3.complete_statement(value):
            yield value.strip()
            buffer.clear()
    if any(line.strip() and not line.lstrip().startswith("--") for line in buffer):
        raise RuntimeError(f"Incomplete SQL in {path.name}")


def initialize(conn):
    schema = DOMAIN / "schema.sql"
    migrations = sorted((DOMAIN / "migrations").glob("*.sql"))
    metadata_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='service_metadata'"
    ).fetchone()
    if metadata_table is not None:
        applied = {row[0] for row in conn.execute("SELECT name FROM service_metadata")}
        pending = []
        if schema.is_file() and "schema:domain" not in applied:
            pending.append(("schema:domain", schema))
        for path in migrations:
            key = f"schema:{path.name}"
            if key not in applied:
                pending.append((key, path))
        # 常见热路径：运行时表与全部迁移都已就位，无需再加写锁、DDL 与事务。
        if not pending:
            return
    else:
        pending = [("schema:domain", schema),
                   *((f"schema:{path.name}", path) for path in migrations)]
    conn.execute("BEGIN IMMEDIATE")
    try:
        for sql in statements(BASE / "runtime" / "schema.sql"):
            conn.execute(sql)
        for key, path in pending:
            if not path.is_file():
                continue
            for sql in statements(path):
                conn.execute(sql)
            conn.execute("INSERT INTO service_metadata VALUES (?, 'applied')", (key,))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def connect(path=None, *, shared=False):
    path = Path(path) if path is not None else location()
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    # 连接池中的长连接会被 ThreadingHTTPServer 的工作线程复用，需关闭线程归属检查；
    # 所有访问仍由连接池上的锁串行化。
    conn = sqlite3.connect(path, timeout=8, check_same_thread=not shared)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        # WAL 下 NORMAL 只在检查点处 fsync，突发核问的提交延迟稳定在毫秒内；
        # 已提交事务不会因应用崩溃丢失，仅极端掉电可能丢最后一个事务。
        conn.execute("PRAGMA synchronous=NORMAL")
        if shared:
            # 常驻连接服务连续核问突发：把自动检查点门槛抬高，避免百次调用
            # 中途的检查点 fsync 造成十毫秒级毛刺；快照任务仍会安全备份。
            conn.execute("PRAGMA wal_autocheckpoint=4000")
        initialize(conn)
    except BaseException:
        conn.close()
        raise
    return conn


class _ConnectionPool:
    """每个数据库路径一条常驻连接 + 一把可重入锁。

    短连接模式下每次请求关闭最后一个 WAL 连接都会触发检查点与 fsync，
    使连续核问出现数十毫秒毛刺；常驻连接让热路径稳定在亚毫秒~1ms。
    """

    def __init__(self, key):
        self.key = key
        self.lock = threading.RLock()
        self.conn = None
        self.depth = 0


_POOLS = {}
_POOLS_GUARD = threading.Lock()


def _pool(key):
    with _POOLS_GUARD:
        pool = _POOLS.get(key)
        if pool is None:
            pool = _ConnectionPool(key)
            _POOLS[key] = pool
        return pool


@contextmanager
def transaction(path=None, *, write=True):
    resolved = Path(path) if path is not None else location()
    pool = _pool(str(resolved))
    pool.lock.acquire()
    nested = pool.depth > 0
    pool.depth += 1
    conn = pool.conn
    try:
        if conn is None:
            conn = connect(resolved, shared=True)
            pool.conn = conn
        if not nested:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield conn
        if not nested:
            conn.commit()
    except sqlite3.IntegrityError as error:
        if not nested:
            conn.rollback()
        raise BusinessError("This record conflicts with persistent constraints", code="constraint") from error
    except BaseException:
        if not nested:
            conn.rollback()
        raise
    finally:
        pool.depth -= 1
        pool.lock.release()
