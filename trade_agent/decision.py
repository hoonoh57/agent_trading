"""
decision.py – 의사결정 모듈
전략 신호 + 리스크 관리 + 메모리 참조 → 최종 매매 결정
"""

import logging
import datetime
from typing import Optional

logger = logging.getLogger("Decision")


class RiskManager:
    """리스크 관리"""

    def __init__(self, config: dict = None, db_manager=None):
        try:
            from trade_agent.config_loader import TradeConfig
            tc = TradeConfig(db_manager)
        except Exception:
            tc = None
        cfg = config or {}
        def _v(key, default):
            if tc:
                return tc.get_float(key, cfg.get(key, default))
            return cfg.get(key, default)
        self.max_position_pct = _v("max_position_pct", 10.0)
        self.max_holding_count = int(_v("max_holding_count", 10))
        self.max_loss_pct = _v("stop_loss_pct", -5.0)
        self.max_daily_trades = int(_v("max_daily_trades", 20))
        self.min_order_amount = int(_v("min_order_amount", 100000))
        self.max_order_amount = int(_v("max_order_amount", 10000000))

    def check_buy_allowed(self, capital: int, holdings_count: int,
                          daily_trade_count: int, code: str,
                          current_holdings: list) -> tuple[bool, str]:
        if holdings_count >= self.max_holding_count:
            return False, f"최대 보유 종목 수 {self.max_holding_count} 초과"
        if daily_trade_count >= self.max_daily_trades:
            return False, f"일 최대 거래 수 {self.max_daily_trades} 초과"
        if capital < self.min_order_amount:
            return False, f"가용 자금 부족 ({capital:,}원)"
        for h in current_holdings:
            if h.get("code") == code:
                return False, f"{code} 이미 보유 중"
        return True, "OK"

    def calc_position_size(self, capital: int, price: int, score: float) -> int:
        if price <= 0:
            return 0
        if score >= 90:
            pct = self.max_position_pct
        elif score >= 80:
            pct = 8.0
        elif score >= 70:
            pct = 6.0
        else:
            pct = 5.0
        max_amount = min(capital * pct / 100, self.max_order_amount)
        qty = int(max_amount / price)
        return max(1, qty) if qty > 0 else 0

    def should_stop_loss(self, avg_price: int, current_price: int) -> tuple[bool, float]:
        if avg_price <= 0:
            return False, 0.0
        pnl_pct = (current_price - avg_price) / avg_price * 100
        return pnl_pct <= self.max_loss_pct, pnl_pct


class DecisionEngine:
    """최종 매매 의사결정"""

    def __init__(self, db_manager, risk_config: dict = None):
        self.db = db_manager
        self.risk = RiskManager(risk_config, db_manager)

    def get_agent_info(self, agent_id: int) -> dict:
        sql = "SELECT name, specialty, capital, initial_capital FROM agent_trade.agents WHERE agent_id=%s"
        rows = self.db.fetch_all(sql, (agent_id,), db="agent_trade")
        if not rows:
            return {}
        r = rows[0]
        return {"name": r[0], "specialty": r[1], "capital": int(r[2]), "initial_capital": int(r[3])}

    def get_holdings(self, agent_id: int) -> list:
        sql = """
            SELECT code, name, quantity, avg_price, current_price, pnl_pct
            FROM agent_trade.agent_holdings
            WHERE agent_id = %s AND quantity > 0
        """
        rows = self.db.fetch_all(sql, (agent_id,), db="agent_trade")
        if not rows:
            return []
        return [{"code": r[0], "name": r[1], "quantity": r[2],
                 "avg_price": r[3], "current_price": r[4], "pnl_pct": float(r[5] or 0)}
                for r in rows]

    def get_today_trade_count(self, agent_id: int) -> int:
        sql = """
            SELECT COUNT(*) FROM agent_trade.trade_history
            WHERE agent_id = %s AND DATE(ordered_at) = CURDATE()
        """
        rows = self.db.fetch_all(sql, (agent_id,), db="agent_trade")
        return rows[0][0] if rows else 0

    def get_episodic_memory(self, agent_id: int, code: str, limit: int = 10):
        """에피소딕 메모리 조회 – 실제 테이블 컬럼 기준"""
        sql = """
            SELECT id, agent_id, ticker, action,
                   entry_price, exit_price, pnl_pct,
                   reason, lesson, confidence, created_at
            FROM agent_trade.agent_memory_episodic
            WHERE agent_id = %s AND ticker = %s
            ORDER BY created_at DESC
            LIMIT %s
        """
        try:
            rows = self.db.fetch_all(sql, (agent_id, code, limit), db="agent_trade")
            return rows if rows else []
        except Exception as e:
            logger.warning(f"episodic memory 조회 실패: {e}")
            return []

    def decide_buy(self, agent_id: int, strategy_result) -> dict:
        """
        매수 의사결정
        반환: {"action": "BUY"|"SKIP", "quantity": int, "price": int, "reason": str}
        """
        agent = self.get_agent_info(agent_id)
        if not agent:
            return {"action": "SKIP", "quantity": 0, "price": 0, "reason": "에이전트 정보 없음"}

        holdings = self.get_holdings(agent_id)
        trade_count = self.get_today_trade_count(agent_id)
        capital = agent["capital"]

        # 리스크 체크
        allowed, reason = self.risk.check_buy_allowed(
            capital, len(holdings), trade_count,
            strategy_result.code, holdings
        )
        if not allowed:
            return {"action": "SKIP", "quantity": 0, "price": 0, "reason": reason}

        # 에피소딕 메모리 참조 (과거 매매 교훈)
        memories = self.get_episodic_memory(agent_id, strategy_result.code)
        memory_penalty = 0
        for m in memories:
            # m은 tuple: (id, agent_id, ticker, action, entry_price, exit_price, pnl_pct, ...)
            try:
                pnl = float(m[6] or 0) if len(m) > 6 else 0
                if pnl < -3:
                    memory_penalty += 5
            except (ValueError, TypeError):
                pass

        adjusted_score = strategy_result.score - memory_penalty
        if adjusted_score < 55:
            return {"action": "SKIP", "quantity": 0, "price": 0,
                    "reason": f"메모리 보정 후 점수 부족 ({strategy_result.score}→{adjusted_score:.0f})"}

        # 수량 계산
        price = strategy_result.target_price if hasattr(strategy_result, 'target_price') and strategy_result.target_price else 0
        if price <= 0:
            # 현재가 사용
            try:
                sql = "SELECT close FROM stock_info.daily_candles WHERE code=%s AND close>0 ORDER BY date DESC LIMIT 1"
                rows = self.db.fetch_all(sql, (strategy_result.code,), db="stock_info")
                price = int(rows[0][0]) if rows else 0
            except Exception:
                price = 0

        if price <= 0:
            return {"action": "SKIP", "quantity": 0, "price": 0, "reason": "현재가 조회 실패"}

        quantity = self.risk.calc_position_size(capital, price, adjusted_score)
        if quantity <= 0:
            return {"action": "SKIP", "quantity": 0, "price": 0, "reason": "수량 계산 실패"}

        order_amount = price * quantity
        if order_amount < self.risk.min_order_amount:
            return {"action": "SKIP", "quantity": 0, "price": 0,
                    "reason": f"주문금액 {order_amount:,}원 < 최소 {self.risk.min_order_amount:,}원"}

        return {
            "action": "BUY",
            "quantity": quantity,
            "price": price,
            "reason": f"점수 {adjusted_score:.0f} (원 {strategy_result.score:.0f}, 메모리보정 -{memory_penalty}), "
                      f"수량 {quantity}주, 금액 {order_amount:,}원",
            "code": strategy_result.code,
            "name": getattr(strategy_result, 'name', ''),
            "score": adjusted_score,
            "stop_loss": getattr(strategy_result, 'stop_loss', price * 0.95),
        }

    def decide_sell(self, agent_id: int, holding: dict, current_price: int) -> dict:
        """
        매도 의사결정
        반환: {"action": "SELL"|"HOLD", "quantity": int, "price": int, "reason": str}
        """
        avg_price = holding.get("avg_price", 0)
        quantity = holding.get("quantity", 0)
        code = holding.get("code", "")

        if quantity <= 0:
            return {"action": "HOLD", "quantity": 0, "price": 0, "reason": "보유수량 없음"}

        # 손절 체크
        should_stop, pnl_pct = self.risk.should_stop_loss(avg_price, current_price)
        if should_stop:
            return {
                "action": "SELL",
                "quantity": quantity,
                "price": current_price,
                "reason": f"손절 ({pnl_pct:.1f}%)",
                "code": code,
                "sell_type": "STOP_LOSS",
            }

        # 익절 체크 (+10% 이상이면 절반 익절)
        if avg_price > 0:
            pnl_pct = (current_price - avg_price) / avg_price * 100
            if pnl_pct >= 10:
                sell_qty = max(1, quantity // 2)
                return {
                    "action": "SELL",
                    "quantity": sell_qty,
                    "price": current_price,
                    "reason": f"익절 ({pnl_pct:.1f}%, {sell_qty}주 부분매도)",
                    "code": code,
                    "sell_type": "TAKE_PROFIT",
                }

        return {"action": "HOLD", "quantity": 0, "price": 0, "reason": f"유지 (수익률 {pnl_pct:.1f}%)"}

    def record_trade(self, agent_id: int, code: str, name: str,
                     action: str, quantity: int, price: int, reason: str):
        """거래 기록 저장"""
        try:
            sql = """
                INSERT INTO agent_trade.trade_history
                (agent_id, code, name, action, quantity, price, amount, reason, ordered_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            """
            amount = price * quantity
            self.db.execute(sql, (agent_id, code, name, action, quantity, price, amount, reason),
                           db="agent_trade")

            # 자본금 업데이트
            if action == "BUY":
                self.db.execute(
                    "UPDATE agent_trade.agents SET capital = capital - %s WHERE agent_id = %s",
                    (amount, agent_id), db="agent_trade")
            elif action == "SELL":
                self.db.execute(
                    "UPDATE agent_trade.agents SET capital = capital + %s WHERE agent_id = %s",
                    (amount, agent_id), db="agent_trade")
            logger.info(f"거래기록: agent={agent_id} {action} {code} {name} {quantity}주 @{price:,}")
        except Exception as e:
            logger.error(f"거래기록 실패: {e}")
