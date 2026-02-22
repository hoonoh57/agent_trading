"""
config_loader.py – trade_config 테이블에서 설정 로드
캐시 + 자동 갱신
"""
import logging
import time
from typing import Optional

logger = logging.getLogger("TradeConfig")

# 기본값 (DB 연결 안 될 때 폴백)
DEFAULTS = {
    "buy_score_min": "60", "sell_score_max": "35",
    "min_candle_rows": "30", "candle_lookback": "120",
    "scan_candidate_limit": "200", "scan_market": "ALL",
    "max_position_pct": "10.0", "max_holding_count": "10",
    "stop_loss_pct": "-5.0", "take_profit_pct": "10.0",
    "take_profit_sell_pct": "50",
    "max_daily_trades": "20", "min_order_amount": "100000",
    "max_order_amount": "10000000",
    "default_quote_type": "00", "sell_quote_type": "03",
    "order_price_adj": "0.98",
    "w_ma_align": "10", "w_ma_misalign": "-8", "w_ma60_align": "5",
    "w_price_above_sma20": "7", "w_rsi_oversold": "10",
    "w_rsi_overbought": "-10", "w_macd_golden": "15",
    "w_macd_dead": "-12", "w_macd_positive": "5",
    "w_bb_lower": "12", "w_bb_upper": "-5",
    "w_volume_surge": "7", "w_stoch_oversold": "6",
    "value_tech_weight": "0.4", "value_fund_weight": "0.6",
    "market_open": "09:00", "market_close": "15:30",
    "pre_market": "08:30", "post_market": "15:40",
    "check_interval_sec": "30",
    "scan_top_n": "200",
    "min_volume_ratio": "0.3",
}


class TradeConfig:
    """DB 기반 매매 설정 로더 (싱글턴 패턴)"""

    _instance: Optional["TradeConfig"] = None
    _cache: dict = {}
    _last_load: float = 0
    _ttl: float = 60  # 60초마다 자동 갱신

    def __new__(cls, db_manager=None):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._db = db_manager
            cls._instance._cache = dict(DEFAULTS)
            if db_manager:
                cls._instance._load_from_db()
        return cls._instance

    def set_db(self, db_manager):
        self._db = db_manager
        self._load_from_db()

    def _load_from_db(self):
        if not self._db:
            return
        try:
            rows = self._db.fetch_all(
                "SELECT config_key, config_value FROM agent_trade.trade_config",
                db="agent_trade"
            )
            if rows:
                for key, val in rows:
                    self._cache[key] = val
                self._last_load = time.time()
                logger.debug(f"TradeConfig 로드: {len(rows)}개")
        except Exception as e:
            logger.warning(f"TradeConfig DB 로드 실패: {e}")

    def _check_refresh(self):
        if time.time() - self._last_load > self._ttl:
            self._load_from_db()

    def get(self, key: str, default: str = "") -> str:
        self._check_refresh()
        return self._cache.get(key, DEFAULTS.get(key, default))

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get(key, str(default)))
        except (ValueError, TypeError):
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(self.get(key, str(default)))
        except (ValueError, TypeError):
            return default

    def set(self, key: str, value: str, description: str = ""):
        """설정값 변경 (DB + 캐시 동시 업데이트)"""
        self._cache[key] = value
        if self._db:
            try:
                self._db.execute(
                    "INSERT INTO agent_trade.trade_config (config_key, config_value, description) "
                    "VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE config_value=VALUES(config_value)",
                    (key, value, description), db="agent_trade"
                )
            except Exception as e:
                logger.error(f"TradeConfig 저장 실패 [{key}]: {e}")

    def reload(self):
        self._load_from_db()

    def all(self) -> dict:
        self._check_refresh()
        return dict(self._cache)
