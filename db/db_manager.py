# ──────────────────────────────────────────────
# db/db_manager.py  –  Dual-Pool DB Manager (v2.2)
# stock_info → stock_information 전환 완료
# ──────────────────────────────────────────────
import logging
import configparser
from pathlib import Path
from contextlib import contextmanager

import mysql.connector
from mysql.connector import pooling

logger = logging.getLogger("DBManager")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter(
        "[%(asctime)s][%(name)s] %(levelname)-5s %(message)s"))
    logger.addHandler(_h)


# ============================================================
# ConfigLoader
# ============================================================
class ConfigLoader:
    """config.ini 로더 (Fernet 암호화 선택 지원)"""

    def __init__(self, path: str = "config.ini"):
        self._cfg = configparser.ConfigParser()
        found = self._cfg.read(path, encoding="utf-8")
        if not found:
            raise FileNotFoundError(f"설정 파일을 찾을 수 없습니다: {path}")

        # 선택적 Fernet 복호화
        self._fernet = None
        if self._cfg.getboolean("security", "encrypt_secrets", fallback=False):
            key_file = self._cfg.get("security", "key_file",
                                     fallback="secrets/.fernet.key")
            try:
                from cryptography.fernet import Fernet
                key = Path(key_file).read_bytes().strip()
                self._fernet = Fernet(key)
            except Exception as e:
                logger.warning(f"Fernet 키 로드 실패 (평문 모드): {e}")

    # ── helpers ──
    def get(self, section: str, key: str, fallback=None) -> str:
        return self._cfg.get(section, key, fallback=fallback)

    def getint(self, section: str, key: str, fallback=0) -> int:
        return self._cfg.getint(section, key, fallback=fallback)

    def get_secret(self, section: str, key: str) -> str:
        raw = self._cfg.get(section, key, fallback="")
        if self._fernet and raw.startswith("gAAAAA"):
            return self._fernet.decrypt(raw.encode()).decode()
        return raw

    def sections(self):
        return self._cfg.sections()

    def items(self, section):
        return self._cfg.items(section)


# ============================================================
# DBManager
# ============================================================
class DBManager:
    """
    3-Pool DB 매니저
      - stock_information  (주식 기본정보, 재무제표 등)
      - agent_trade        (에이전트, 매매, 메모리 등)
      - stock_info         (daily_candles VIEW 원본 – 읽기 전용)
    """

    # 기본 DB 이름 상수
    DB_STOCK  = "stock_information"   # ← 변경됨!
    DB_AGENT  = "agent_trade"
    DB_CANDLE = "stock_info"          # daily_candles 원본

    def __init__(self, config_path: str = "config.ini"):
        cfg = ConfigLoader(config_path)

        host      = cfg.get("database", "host", fallback="localhost")
        port      = cfg.getint("database", "port", fallback=3306)
        user      = cfg.get("database", "user", fallback="root")
        password  = cfg.get_secret("database", "password")
        pool_size = cfg.getint("database", "pool_size", fallback=5)

        # config.ini 에서 DB 이름 오버라이드 허용
        self.DB_STOCK  = cfg.get("database", "db_stock",  fallback="stock_information")
        self.DB_AGENT  = cfg.get("database", "db_agent",  fallback="agent_trade")
        self.DB_CANDLE = cfg.get("database", "db_candle", fallback="stock_info")

        common = dict(host=host, port=port, user=user, password=password,
                      charset="utf8mb4", autocommit=False)

        # ── Pool 생성 ──
        self._pools = {}
        for db_name in [self.DB_STOCK, self.DB_AGENT, self.DB_CANDLE]:
            try:
                self._pools[db_name] = pooling.MySQLConnectionPool(
                    pool_name=f"pool_{db_name}",
                    pool_size=pool_size,
                    database=db_name,
                    **common
                )
            except mysql.connector.Error as e:
                logger.warning(f"Pool 생성 실패 [{db_name}]: {e}")

        active = list(self._pools.keys())
        logger.info(f"DBManager 초기화 완료  host={host}  port={port}  "
                     f"pool={pool_size}  DBs={active}")

    # ── Connection ──
    @contextmanager
    def _conn(self, db: str = None):
        """커넥션 컨텍스트 매니저"""
        db = db or self.DB_STOCK
        pool = self._pools.get(db)
        if pool is None:
            raise ConnectionError(f"DB pool이 없습니다: {db}")
        conn = pool.get_connection()
        try:
            yield conn
        finally:
            try:
                conn.close()
            except Exception:
                pass

    # ── Execute (INSERT / UPDATE / DELETE) ──
    def execute(self, sql: str, params=None, db: str = None) -> int:
        db = db or self.DB_STOCK
        try:
            with self._conn(db) as conn:
                cur = conn.cursor()
                cur.execute(sql, params)
                conn.commit()
                return cur.rowcount
        except mysql.connector.Error as e:
            logger.error(f"execute 실패 [{db}]: {e}\nSQL: {sql}")
            raise

    def execute_many(self, sql: str, params_list=None, db: str = None) -> int:
        db = db or self.DB_STOCK
        try:
            with self._conn(db) as conn:
                cur = conn.cursor()
                cur.executemany(sql, params_list or [])
                conn.commit()
                return cur.rowcount
        except mysql.connector.Error as e:
            logger.error(f"execute_many 실패 [{db}]: {e}\nSQL: {sql}")
            raise

    # ── SELECT ──
    def fetch_one(self, sql: str, params=None, db: str = None):
        db = db or self.DB_STOCK
        with self._conn(db) as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            return cur.fetchone()

    def fetch_all(self, sql: str, params=None, db: str = None) -> list:
        db = db or self.DB_STOCK
        with self._conn(db) as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            return cur.fetchall()

    def fetch_dict(self, sql: str, params=None, db: str = None) -> dict:
        db = db or self.DB_STOCK
        with self._conn(db) as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute(sql, params)
            row = cur.fetchone()
            return row or {}

    def fetch_all_dict(self, sql: str, params=None, db: str = None) -> list:
        db = db or self.DB_STOCK
        with self._conn(db) as conn:
            cur = conn.cursor(dictionary=True)
            cur.execute(sql, params)
            return cur.fetchall()

    # ============================================================
    #  stock_information 전용 헬퍼
    # ============================================================
    def get_stock_info(self, code: str) -> dict:
        return self.fetch_dict(
            "SELECT * FROM stock_base_info WHERE code = %s",
            (code,), db=self.DB_STOCK)

    def search_stocks(self, keyword: str, limit: int = 50) -> list:
        return self.fetch_all_dict(
            "SELECT code, name, market, sector_large, market_cap "
            "FROM stock_base_info "
            "WHERE code LIKE %s OR name LIKE %s LIMIT %s",
            (f"%{keyword}%", f"%{keyword}%", limit),
            db=self.DB_STOCK)

    def get_sector_list(self) -> list:
        rows = self.fetch_all(
            "SELECT DISTINCT sector_large FROM stock_base_info "
            "WHERE sector_large IS NOT NULL ORDER BY sector_large",
            db=self.DB_STOCK)
        return [r[0] for r in rows] if rows else []

    def get_sector_stocks(self, sector: str) -> list:
        return self.fetch_all_dict(
            "SELECT code, name, market_cap, per, pbr "
            "FROM stock_base_info WHERE sector_large = %s "
            "ORDER BY market_cap DESC",
            (sector,), db=self.DB_STOCK)

    def get_daily_candles(self, code: str, limit: int = 200) -> list:
        """daily_candles는 VIEW(→stock_info) 또는 stock_info 직접 접근"""
        return self.fetch_all_dict(
            "SELECT * FROM daily_candles "
            "WHERE code = %s ORDER BY trade_date DESC LIMIT %s",
            (code, limit), db=self.DB_CANDLE)

    def get_daily_candles_range(self, code: str, start: str, end: str) -> list:
        return self.fetch_all_dict(
            "SELECT * FROM daily_candles "
            "WHERE code = %s AND trade_date BETWEEN %s AND %s "
            "ORDER BY trade_date",
            (code, start, end), db=self.DB_CANDLE)

    def get_financial_statements(self, code: str) -> list:
        return self.fetch_all_dict(
            "SELECT * FROM financial_statements WHERE code = %s "
            "ORDER BY base_date DESC",
            (code,), db=self.DB_STOCK)

    def get_foreign_exhaustion_top(self, date: str = None) -> list:
        if date:
            return self.fetch_all_dict(
                "SELECT * FROM foreign_exhaustion_top WHERE trade_date = %s",
                (date,), db=self.DB_STOCK)
        return self.fetch_all_dict(
            "SELECT * FROM foreign_exhaustion_top "
            "WHERE trade_date = (SELECT MAX(trade_date) FROM foreign_exhaustion_top)",
            db=self.DB_STOCK)

    # ============================================================
    #  agent_trade 전용 헬퍼
    # ============================================================
    def get_agent(self, agent_id: int) -> dict:
        return self.fetch_dict(
            "SELECT * FROM agents WHERE agent_id = %s",
            (agent_id,), db=self.DB_AGENT)

    def get_all_agents(self) -> list:
        return self.fetch_all_dict(
            "SELECT * FROM agents ORDER BY agent_id",
            db=self.DB_AGENT)

    def create_agent(self, name, specialty, capital) -> int:
        return self.execute(
            "INSERT INTO agents (name, specialty, status, capital) "
            "VALUES (%s, %s, 'active', %s)",
            (name, specialty, capital), db=self.DB_AGENT)

    def update_agent_status(self, agent_id: int, status: str) -> int:
        return self.execute(
            "UPDATE agents SET status = %s WHERE agent_id = %s",
            (status, agent_id), db=self.DB_AGENT)

    def update_agent_capital(self, agent_id: int, capital: float) -> int:
        return self.execute(
            "UPDATE agents SET capital = %s WHERE agent_id = %s",
            (capital, agent_id), db=self.DB_AGENT)

    def save_trade(self, agent_id, trade_date, ticker, side, price,
                   quantity, commission=0, is_sim=1, reason="") -> int:
        return self.execute(
            "INSERT INTO agent_trades "
            "(agent_id, trade_date, ticker, side, price, quantity, "
            " commission, is_sim, reason) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (agent_id, trade_date, ticker, side, price,
             quantity, commission, is_sim, reason),
            db=self.DB_AGENT)

    def get_trades(self, agent_id=None, days=30) -> list:
        sql = ("SELECT * FROM agent_trades "
               "WHERE trade_date >= DATE_SUB(CURDATE(), INTERVAL %s DAY) ")
        params = [days]
        if agent_id:
            sql += "AND agent_id = %s "
            params.append(agent_id)
        sql += "ORDER BY id DESC"
        return self.fetch_all_dict(sql, tuple(params), db=self.DB_AGENT)

    def upsert_position(self, agent_id, ticker, quantity, avg_price, pnl=0):
        return self.execute(
            "INSERT INTO agent_positions (agent_id, ticker, quantity, avg_price, current_pnl) "
            "VALUES (%s,%s,%s,%s,%s) "
            "ON DUPLICATE KEY UPDATE quantity=%s, avg_price=%s, current_pnl=%s",
            (agent_id, ticker, quantity, avg_price, pnl,
             quantity, avg_price, pnl),
            db=self.DB_AGENT)

    def get_positions(self, agent_id=None) -> list:
        if agent_id:
            return self.fetch_all_dict(
                "SELECT * FROM agent_positions WHERE agent_id = %s",
                (agent_id,), db=self.DB_AGENT)
        return self.fetch_all_dict(
            "SELECT * FROM agent_positions", db=self.DB_AGENT)

    def log_api_call(self, agent_id, model, in_tok, out_tok, task, latency):
        return self.execute(
            "INSERT INTO api_call_log "
            "(agent_id, model_used, input_tokens, output_tokens, "
            " task_type, latency_ms) VALUES (%s,%s,%s,%s,%s,%s)",
            (agent_id, model, in_tok, out_tok, task, latency),
            db=self.DB_AGENT)

    def update_realtime_cache(self, ticker, price, change_pct, volume,
                              ask_vol=0, bid_vol=0):
        return self.execute(
            "REPLACE INTO realtime_cache "
            "(ticker, current_price, change_pct, volume, "
            " ask_total_volume, bid_total_volume, updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s, NOW())",
            (ticker, price, change_pct, volume, ask_vol, bid_vol),
            db=self.DB_AGENT)

    def get_config(self, key: str, default: str = "") -> str:
        row = self.fetch_one(
            "SELECT config_value FROM system_config WHERE config_key = %s",
            (key,), db=self.DB_AGENT)
        return row[0] if row else default

    def set_config(self, key: str, value: str):
        return self.execute(
            "INSERT INTO system_config (config_key, config_value) "
            "VALUES (%s, %s) ON DUPLICATE KEY UPDATE config_value = %s",
            (key, value, value), db=self.DB_AGENT)

    # ============================================================
    #  유틸리티
    # ============================================================
    def table_exists(self, table_name: str, db: str = None) -> bool:
        db = db or self.DB_STOCK
        row = self.fetch_one(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name = %s",
            (db, table_name), db=db)
        return row[0] > 0 if row else False

    def get_row_count(self, table_name: str, db: str = None) -> int:
        db = db or self.DB_STOCK
        row = self.fetch_one(f"SELECT COUNT(*) FROM `{table_name}`", db=db)
        return row[0] if row else 0

    def health_check(self) -> dict:
        result = {}
        for db_name, pool in self._pools.items():
            try:
                conn = pool.get_connection()
                cur = conn.cursor()
                cur.execute("SELECT 1")
                cur.fetchone()
                conn.close()
                result[db_name] = "OK"
            except Exception as e:
                result[db_name] = f"FAIL: {e}"
        return result

    def get_dashboard_summary(self) -> dict:
        s = {}
        try:
            r = self.fetch_one("SELECT COUNT(*) FROM agents WHERE status='active'",
                               db=self.DB_AGENT)
            s["agent_count"] = r[0] if r else 0
        except Exception:
            s["agent_count"] = 0

        try:
            r = self.fetch_one("SELECT COALESCE(SUM(capital),0) FROM agents",
                               db=self.DB_AGENT)
            s["total_capital"] = r[0] if r else 0
        except Exception:
            s["total_capital"] = 0

        try:
            r = self.fetch_one(
                "SELECT COALESCE(SUM(current_pnl),0) FROM agent_positions",
                db=self.DB_AGENT)
            s["total_pnl"] = r[0] if r else 0
        except Exception:
            s["total_pnl"] = 0

        try:
            r = self.fetch_one("SELECT COUNT(*) FROM agent_positions",
                               db=self.DB_AGENT)
            s["position_count"] = r[0] if r else 0
        except Exception:
            s["position_count"] = 0

        try:
            r = self.fetch_one(
                "SELECT COUNT(*) FROM api_call_log WHERE DATE(called_at)=CURDATE()",
                db=self.DB_AGENT)
            s["api_today"] = r[0] if r else 0
        except Exception:
            s["api_today"] = 0

        try:
            r = self.fetch_one("SELECT COUNT(*) FROM stock_base_info",
                               db=self.DB_STOCK)
            s["stock_count"] = r[0] if r else 0
        except Exception:
            s["stock_count"] = 0

        return s
