"""
strategy.py – 매매 전략
각 에이전트의 specialty에 맞는 전략 구현
"""

import logging
import pandas as pd
import numpy as np
from typing import Optional
from trade_agent.analyzer import TechnicalAnalyzer, FundamentalAnalyzer

logger = logging.getLogger("Strategy")


class StrategyResult:
    """전략 분석 결과"""
    def __init__(self, code: str, name: str, signal: str, score: float,
                 reason: str, target_price: int = 0, stop_loss: int = 0):
        self.code = code
        self.name = name
        self.signal = signal      # BUY / SELL / HOLD
        self.score = score        # 0~100
        self.reason = reason
        self.target_price = target_price
        self.stop_loss = stop_loss


class BaseStrategy:
    """전략 기본 클래스"""

    @staticmethod
    def _cfg():
        try:
            from trade_agent.config_loader import TradeConfig
            return TradeConfig()
        except Exception:
            return None

    def __init__(self, db_manager, broker_api=None):
        self.db = db_manager
        self.broker = broker_api
        self.ta = TechnicalAnalyzer()
        self.fa = FundamentalAnalyzer(db_manager)
        self.name = "base"

    def get_candles(self, code: str, days: int = 250) -> Optional[pd.DataFrame]:
        sql = f"""
            SELECT date, open, high, low, close, volume
            FROM stock_info.daily_candles
            WHERE code = %s AND close > 0
            ORDER BY date DESC
            LIMIT {days}
        """
        rows = self.db.fetch_all(sql, (code,), db="stock_info")
        if not rows or len(rows) < 30:
            return None
        df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
        df = df.sort_values("date").reset_index(drop=True)
        return df

    def get_candidates(self, market: str = None, limit: int = None) -> list:
        """매매 후보 종목 조회"""
        cfg = self._cfg()
        if limit is None:
            limit = cfg.get_int("scan_candidate_limit", 200) if cfg else 200
        where = "WHERE is_excluded = 0 AND is_common_stock = 1"
        if market:
            where += f" AND market = '{market}'"
        sql = f"""
            SELECT code, name, market, market_cap, sector
            FROM stock_information.stock_base_info
            {where}
            ORDER BY market_cap DESC
            LIMIT {limit}
        """
        rows = self.db.fetch_all(sql, db="stock_information")
        if not rows:
            return []
        return [{"code": r[0], "name": r[1], "market": r[2],
                 "market_cap": r[3], "sector": r[4]} for r in rows]

    def evaluate(self, code: str, name: str = "") -> Optional[StrategyResult]:
        cfg = self._cfg()
        raise NotImplementedError


class MomentumStrategy(BaseStrategy):
    """모멘텀 전략 – Alpha 에이전트용"""

    def __init__(self, db_manager, broker_api=None):
        super().__init__(db_manager, broker_api)
        self.name = "momentum"

    def evaluate(self, code: str, name: str = "") -> Optional[StrategyResult]:
        cfg = self._cfg()
        df = self.get_candles(code, 120)
        if df is None:
            return None

        ta_result = self.ta.analyze(df)
        if "error" in ta_result:
            return None

        score = ta_result["score"]
        reasons = []
        close = ta_result["current_price"]

        # 모멘텀 추가 조건: 20일 수익률
        sma20 = ta_result.get("sma_20", close)
        ret_20 = (close - sma20) / sma20 * 100 if sma20 else 0

        if ret_20 > 5:
            score += 5
            reasons.append(f"20일 수익률 +{ret_20:.1f}% 강세")
        elif ret_20 < -5:
            score -= 5
            reasons.append(f"20일 수익률 {ret_20:.1f}% 약세")

        # 5일 연속 양봉 확인
        last5 = df.tail(5)
        consecutive_up = sum(1 for _, r in last5.iterrows() if r["close"] > r["open"])
        if consecutive_up >= 4:
            score += 8
            reasons.append(f"최근 5일 중 {consecutive_up}일 양봉")

        # 거래량 증가 추세
        vr = ta_result.get("volume_ratio", 1.0)
        if vr and vr > 2.0:
            score += 5
            reasons.append(f"거래량 급증 {vr:.1f}배")

        # MACD 신호
        if ta_result.get("macd_hist", 0) > 0:
            reasons.append("MACD 양(+)")
        else:
            reasons.append("MACD 음(-)")

        # RSI
        rsi = ta_result.get("rsi_14", 50)
        reasons.append(f"RSI {rsi:.1f}")

        score = max(0, min(100, score))
        cfg = self._cfg()
        buy_min = cfg.get_int("buy_score_min", 65) if cfg else 65
        sell_max = cfg.get_int("sell_score_max", 35) if cfg else 35
        signal = "BUY" if score >= buy_min else ("SELL" if score <= sell_max else "HOLD")

        # 목표가 / 손절가
        atr = ta_result.get("atr_14", 0)
        target = int(close + atr * 2) if atr else int(close * 1.05)
        stop = int(close - atr * 1.5) if atr else int(close * 0.97)

        signal, score = self._apply_filters(signal, score, ta_result)
        return StrategyResult(
            code=code, name=name, signal=signal, score=score,
            reason=" | ".join(reasons),
            target_price=target, stop_loss=stop
        )



    def _apply_filters(self, signal, score, analysis):
        """DB 설정 기반 필터 적용"""
        cfg = self._cfg()
        rsi_ob = cfg.get_float("rsi_overbought", 75) if cfg else 75
        min_vr = cfg.get_float("min_volume_ratio", 0.5) if cfg else 0.5

        if signal == "BUY":
            rsi = analysis.get("rsi_14")
            if rsi and rsi > rsi_ob:
                signal = "HOLD"
                score -= 10

            vr = analysis.get("volume_ratio")
            if vr and vr < min_vr:
                signal = "HOLD"
                score -= 10

        return signal, score

class ValueStrategy(BaseStrategy):
    """가치투자 전략 – Beta 에이전트용"""

    def __init__(self, db_manager, broker_api=None):
        super().__init__(db_manager, broker_api)
        self.name = "value"

    def evaluate(self, code: str, name: str = "") -> Optional[StrategyResult]:
        cfg = self._cfg()
        df = self.get_candles(code, 120)
        if df is None:
            return None

        # 기술적 분석
        ta_result = self.ta.analyze(df)
        if "error" in ta_result:
            return None

        # 기본적 분석
        fa_result = self.fa.score_value(code)

        # 기술 40% + 기본 60% 가중평균
        ta_score = ta_result.get("score", 50)
        fa_score = fa_result.get("score", 50)
        score = ta_score * 0.4 + fa_score * 0.6

        reasons = []
        fund = fa_result.get("fundamentals", {})
        if fund.get("per"):
            reasons.append(f"PER {fund['per']:.1f}")
        if fund.get("pbr"):
            reasons.append(f"PBR {fund['pbr']:.2f}")
        if fund.get("div_yield"):
            reasons.append(f"배당 {fund['div_yield']:.1f}%")
        if fund.get("sector_role") == "LEADER":
            reasons.append("섹터리더")

        reasons.append(f"기술={ta_score:.0f} 기본={fa_score:.0f}")

        score = max(0, min(100, score))
        signal = "BUY" if score >= (cfg.get_int("buy_score_min",60) if cfg else 60) else ("SELL" if score <= (cfg.get_int("sell_score_max",35) if cfg else 35) else "HOLD")

        close = ta_result.get("current_price", 0)
        target = int(close * 1.10)
        stop = int(close * 0.95)

        return StrategyResult(
            code=code, name=name, signal=signal, score=score,
            reason=" | ".join(reasons),
            target_price=target, stop_loss=stop
        )


class CompositeStrategy(BaseStrategy):
    """복합 전략 – Gamma 에이전트용"""

    def __init__(self, db_manager, broker_api=None):
        super().__init__(db_manager, broker_api)
        self.name = "composite"
        self.momentum = MomentumStrategy(db_manager, broker_api)
        self.value = ValueStrategy(db_manager, broker_api)

    def evaluate(self, code: str, name: str = "") -> Optional[StrategyResult]:
        cfg = self._cfg()
        m_result = self.momentum.evaluate(code, name)
        v_result = self.value.evaluate(code, name)

        if m_result is None and v_result is None:
            return None

        m_score = m_result.score if m_result else 50
        v_score = v_result.score if v_result else 50

        # 두 전략 모두 동의하면 확신도 상승
        score = (m_score + v_score) / 2
        if m_score >= 60 and v_score >= 60:
            score += 5  # 합의 보너스
        elif m_score <= 35 and v_score <= 35:
            score -= 5

        score = max(0, min(100, score))
        signal = "BUY" if score >= (cfg.get_int("buy_score_min",60) if cfg else 60) else ("SELL" if score <= (cfg.get_int("sell_score_max",35) if cfg else 35) else "HOLD")

        reasons = []
        if m_result:
            reasons.append(f"모멘텀({m_score:.0f})")
        if v_result:
            reasons.append(f"가치({v_score:.0f})")
        reasons.append(f"종합={score:.0f}")

        target = m_result.target_price if m_result else (v_result.target_price if v_result else 0)
        stop = m_result.stop_loss if m_result else (v_result.stop_loss if v_result else 0)

        return StrategyResult(
            code=code, name=name, signal=signal, score=score,
            reason=" | ".join(reasons),
            target_price=target, stop_loss=stop
        )


def get_strategy(specialty: str, db_manager, broker_api=None) -> BaseStrategy:
    """에이전트 specialty에 맞는 전략 반환"""
    mapping = {
        "momentum": MomentumStrategy,
        "value": ValueStrategy,
        "composite": CompositeStrategy,
    }
    cls = mapping.get(specialty, CompositeStrategy)
    return cls(db_manager, broker_api)
