"""
analyzer.py – 기술적 분석 엔진
DB에 저장된 일봉 데이터를 기반으로 지표 계산 및 신호 생성
"""

import logging
import numpy as np
import pandas as pd
from typing import Optional

logger = logging.getLogger("Analyzer")


class TechnicalAnalyzer:
    """일봉 DataFrame 기반 기술적 분석"""

    def __init__(self):
        pass

    # ──────────────────────────────────────
    # 지표 계산
    # ──────────────────────────────────────
    @staticmethod
    def sma(series: pd.Series, period: int) -> pd.Series:
        return series.rolling(window=period, min_periods=period).mean()

    @staticmethod
    def ema(series: pd.Series, period: int) -> pd.Series:
        return series.ewm(span=period, adjust=False).mean()

    @staticmethod
    def rsi(series: pd.Series, period: int = 14) -> pd.Series:
        delta = series.diff()
        gain = delta.where(delta > 0, 0.0)
        loss = (-delta).where(delta < 0, 0.0)
        avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
        avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))

    @staticmethod
    def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
        ema_fast = series.ewm(span=fast, adjust=False).mean()
        ema_slow = series.ewm(span=slow, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=signal, adjust=False).mean()
        histogram = macd_line - signal_line
        return macd_line, signal_line, histogram

    @staticmethod
    def bollinger_bands(series: pd.Series, period: int = 20, std_dev: float = 2.0):
        sma = series.rolling(window=period).mean()
        std = series.rolling(window=period).std()
        upper = sma + std_dev * std
        lower = sma - std_dev * std
        return upper, sma, lower

    @staticmethod
    def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
        high = df["high"]
        low = df["low"]
        close = df["close"]
        tr1 = high - low
        tr2 = (high - close.shift(1)).abs()
        tr3 = (low - close.shift(1)).abs()
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        return tr.rolling(window=period).mean()

    @staticmethod
    def volume_ratio(volume: pd.Series, period: int = 20) -> pd.Series:
        avg_vol = volume.rolling(window=period).mean()
        return volume / avg_vol.replace(0, np.nan)

    @staticmethod
    def stochastic(df: pd.DataFrame, k_period: int = 14, d_period: int = 3):
        low_min = df["low"].rolling(window=k_period).min()
        high_max = df["high"].rolling(window=k_period).max()
        k = 100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)
        d = k.rolling(window=d_period).mean()
        return k, d

    # ──────────────────────────────────────
    # 종합 분석 (일봉 DataFrame 입력)
    # ──────────────────────────────────────
    def analyze(self, df: pd.DataFrame) -> dict:
        """
        df 컬럼: date, open, high, low, close, volume
        최소 60행 이상 권장
        반환: 지표값 + 종합 신호
        """
        if df is None or len(df) < 30:
            return {"error": "데이터 부족", "signal": "HOLD", "score": 0}

        close = df["close"].astype(float)
        volume = df["volume"].astype(float)

        result = {}

        # 이평선
        result["sma_5"] = self.sma(close, 5).iloc[-1]
        result["sma_20"] = self.sma(close, 20).iloc[-1]
        result["sma_60"] = self.sma(close, 60).iloc[-1] if len(df) >= 60 else None
        result["sma_120"] = self.sma(close, 120).iloc[-1] if len(df) >= 120 else None
        result["current_price"] = close.iloc[-1]

        # RSI
        rsi_val = self.rsi(close, 14)
        result["rsi_14"] = rsi_val.iloc[-1] if not rsi_val.empty else 50

        # MACD
        macd_line, sig_line, hist = self.macd(close)
        result["macd"] = macd_line.iloc[-1]
        result["macd_signal"] = sig_line.iloc[-1]
        result["macd_hist"] = hist.iloc[-1]
        result["macd_hist_prev"] = hist.iloc[-2] if len(hist) >= 2 else 0

        # 볼린저
        bb_upper, bb_mid, bb_lower = self.bollinger_bands(close)
        result["bb_upper"] = bb_upper.iloc[-1]
        result["bb_mid"] = bb_mid.iloc[-1]
        result["bb_lower"] = bb_lower.iloc[-1]
        bb_pos = (close.iloc[-1] - bb_lower.iloc[-1]) / \
                 (bb_upper.iloc[-1] - bb_lower.iloc[-1]) \
                 if (bb_upper.iloc[-1] - bb_lower.iloc[-1]) > 0 else 0.5
        result["bb_position"] = bb_pos

        # ATR
        atr_val = self.atr(df)
        result["atr_14"] = atr_val.iloc[-1] if not atr_val.empty else 0

        # 거래량 비율
        vr = self.volume_ratio(volume, 20)
        result["volume_ratio"] = vr.iloc[-1] if not vr.empty else 1.0

        # 스토캐스틱
        k, d = self.stochastic(df)
        result["stoch_k"] = k.iloc[-1]
        result["stoch_d"] = d.iloc[-1]

        # ──────────────────────────────────
        # 신호 스코어링 (DB 설정 기반)
        # ──────────────────────────────────
        try:
            from trade_agent.config_loader import TradeConfig
            cfg = TradeConfig()
        except Exception:
            cfg = None
        def _w(key, default):
            return cfg.get_int(key, default) if cfg else default

        score = 50  # 중립 시작

        # 1) 이평선 정배열 (5 > 20 > 60)
        if result["sma_5"] and result["sma_20"]:
            if result["sma_5"] > result["sma_20"]:
                score += _w("w_ma_align", 10)
            else:
                score -= abs(_w("w_ma_misalign", -8))
            if result["sma_60"] and result["sma_20"] > result["sma_60"]:
                score += _w("w_ma60_align", 5)
            elif result["sma_60"]:
                score -= 5

        # 2) 가격 vs 이평선
        if result["current_price"] > result["sma_20"]:
            score += _w("w_price_above_sma20", 7)
        else:
            score -= 5

        # 3) RSI
        rsi = result["rsi_14"]
        if rsi and not np.isnan(rsi):
            if rsi < 30:
                score += _w("w_rsi_oversold", 10)  # 과매도 → 반등 기대
            elif rsi < 40:
                score += 5
            elif rsi > 70:
                score -= abs(_w("w_rsi_overbought", -10))  # 과매수
            elif rsi > 60:
                score -= 3

        # 4) MACD
        if result["macd_hist"] > 0 and result["macd_hist_prev"] <= 0:
            score += _w("w_macd_golden", 15)  # 골든크로스
        elif result["macd_hist"] < 0 and result["macd_hist_prev"] >= 0:
            score -= abs(_w("w_macd_dead", -12))  # 데드크로스
        elif result["macd_hist"] > 0:
            score += _w("w_macd_positive", 5)
        else:
            score -= 3

        # 5) 볼린저밴드
        if bb_pos < 0.1:
            score += 8  # 하단 이탈 → 반등
        elif bb_pos > 0.9:
            score -= 5  # 상단 → 과열

        # 6) 거래량 급증
        vr_val = result["volume_ratio"]
        if vr_val and not np.isnan(vr_val):
            if vr_val > 2.5:
                score += _w("w_volume_surge", 7)  # 거래량 폭증
            elif vr_val > 1.5:
                score += 3

        # 7) 스토캐스틱
        sk = result["stoch_k"]
        sd = result["stoch_d"]
        if sk and sd and not np.isnan(sk) and not np.isnan(sd):
            if sk < 20 and sk > sd:
                score += _w("w_stoch_oversold", 6)  # 과매도에서 반전
            elif sk > 80 and sk < sd:
                score -= 6

        # 점수 제한
        score = max(0, min(100, score))

        # 신호 결정
        _buy_min = cfg.get_int("buy_score_min", 60) if cfg else 60
        _sell_max = cfg.get_int("sell_score_max", 35) if cfg else 35
        if score >= _buy_min:
            signal = "BUY"
        elif score <= _sell_max:
            signal = "SELL"
        else:
            signal = "HOLD"

        result["score"] = round(score, 2)
        result["signal"] = signal

        return result


class FundamentalAnalyzer:
    """기본적 분석 (DB 기반)"""

    def __init__(self, db_manager):
        self.db = db_manager

    def get_fundamentals(self, code: str) -> dict:
        sql = """
            SELECT market_cap, per, pbr, eps, bps, div_yield, dps,
                   foreign_ratio, free_float_ratio, sector, sector_role
            FROM stock_information.stock_base_info
            WHERE code = %s
        """
        rows = self.db.fetch_all(sql, (code,), db="stock_information")
        if not rows:
            return {}
        r = rows[0]
        keys = ["market_cap", "per", "pbr", "eps", "bps", "div_yield", "dps",
                "foreign_ratio", "free_float_ratio", "sector", "sector_role"]
        return dict(zip(keys, r))

    def score_value(self, code: str) -> dict:
        f = self.get_fundamentals(code)
        if not f:
            return {"score": 50, "signal": "HOLD", "reason": "펀더멘탈 데이터 없음"}

        score = 50

        # PER
        per = f.get("per")
        if per and per > 0:
            if per < 8:
                score += 10
            elif per < 12:
                score += 5
            elif per > 30:
                score -= 8
            elif per > 20:
                score -= 3

        # PBR
        pbr = f.get("pbr")
        if pbr and pbr > 0:
            if pbr < 0.7:
                score += 8
            elif pbr < 1.0:
                score += 4
            elif pbr > 3.0:
                score -= 5

        # 배당수익률
        div_y = f.get("div_yield")
        if div_y and div_y > 0:
            if div_y > 4.0:
                score += 8
            elif div_y > 2.0:
                score += 4

        # 외국인 보유비율
        fr = f.get("foreign_ratio")
        if fr and fr > 20:
            score += 3
        elif fr and fr < 3:
            score -= 3

        # 섹터 리더
        if f.get("sector_role") == "LEADER":
            score += 5

        score = max(0, min(100, score))
        signal = "BUY" if score >= 65 else ("SELL" if score <= 35 else "HOLD")

        return {"score": score, "signal": signal, "fundamentals": f}
