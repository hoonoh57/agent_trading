"""
order_manager.py – 주문 실행 및 관리
키움 모의매매 REST API 연동
"""

import logging
import datetime

logger = logging.getLogger("OrderManager")

FEE_RATE = 0.00015    # 수수료 0.015%
TAX_RATE = 0.0018     # 매도세 0.18% (2026 기준)


class OrderManager:
    """주문 생성·전송·추적·기록"""

    def __init__(self, db_manager, broker_api):
        self.db = db_manager
        self.broker = broker_api

    def execute_buy(self, agent_id: int, code: str, name: str,
                    quantity: int, price: int, reason: str,
                    signal_id: int = None, use_market: bool = False) -> dict:
        """매수 주문 실행"""
        quote_type = "03" if use_market else "00"
        order_price = 0 if use_market else price

        # 1) 키움 API 주문 전송
        resp = self.broker.send_order(
            code=code, order_type=1, quantity=quantity,
            price=order_price, quote_type=quote_type
        )

        success = resp.get("Success", False)
        status = "ORDERED" if success else "FAILED"
        order_no = ""
        if success and resp.get("Data"):
            order_no = str(resp.get("Data", ""))

        total = quantity * price
        fee = int(total * FEE_RATE)

        # 2) DB 기록
        sql = """
            INSERT INTO agent_trade.trade_history
            (agent_id, signal_id, code, name, action, quantity, price,
             total_amount, fee, order_no, status, memo)
            VALUES (%s, %s, %s, %s, 'BUY', %s, %s, %s, %s, %s, %s, %s)
        """
        self.db.execute(sql, (agent_id, signal_id, code, name,
                              quantity, price, total, fee, order_no, status, reason),
                        db="agent_trade")

        if success:
            logger.info(f"매수 주문 전송: {name}({code}) {quantity}주 @{price:,} = {total:,}원")

            # 3) 보유종목 업데이트 (UPSERT)
            self._update_holding_buy(agent_id, code, name, quantity, price)

            # 4) 자본금 차감
            self._update_capital(agent_id, -(total + fee))

        else:
            logger.error(f"매수 주문 실패: {name}({code}) - {resp.get('Message','')}")

        return {"success": success, "order_no": order_no, "status": status}

    def execute_sell(self, agent_id: int, code: str, name: str,
                     quantity: int, price: int, reason: str,
                     signal_id: int = None, use_market: bool = True) -> dict:
        """매도 주문 실행"""
        quote_type = "03" if use_market else "00"
        order_price = 0 if use_market else price

        resp = self.broker.send_order(
            code=code, order_type=2, quantity=quantity,
            price=order_price, quote_type=quote_type
        )

        success = resp.get("Success", False)
        status = "ORDERED" if success else "FAILED"
        order_no = ""
        if success and resp.get("Data"):
            order_no = str(resp.get("Data", ""))

        # 매도대금 계산 (현재가 기준 추정)
        sell_price = price if price > 0 else self._get_current_price(code)
        total = quantity * sell_price
        fee = int(total * FEE_RATE)
        tax = int(total * TAX_RATE)

        # 실현손익 계산
        holding = self._get_holding(agent_id, code)
        avg_price = holding.get("avg_price", sell_price) if holding else sell_price
        pnl = (sell_price - avg_price) * quantity - fee - tax
        pnl_pct = (sell_price - avg_price) / avg_price * 100 if avg_price > 0 else 0

        sql = """
            INSERT INTO agent_trade.trade_history
            (agent_id, signal_id, code, name, action, quantity, price,
             total_amount, fee, tax, order_no, status, pnl, pnl_pct, memo)
            VALUES (%s, %s, %s, %s, 'SELL', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        self.db.execute(sql, (agent_id, signal_id, code, name,
                              quantity, sell_price, total, fee, tax,
                              order_no, status, pnl, round(pnl_pct, 2), reason),
                        db="agent_trade")

        if success:
            logger.info(f"매도 주문 전송: {name}({code}) {quantity}주 PnL={pnl:,}원 ({pnl_pct:.1f}%)")
            self._update_holding_sell(agent_id, code, quantity)
            self._update_capital(agent_id, total - fee - tax)

            # 메모리 기록
            self._record_memory(agent_id, code, pnl, pnl_pct, reason)
        else:
            logger.error(f"매도 주문 실패: {name}({code}) - {resp.get('Message','')}")

        return {"success": success, "order_no": order_no, "pnl": pnl, "pnl_pct": pnl_pct}

    # ──────────────────────────────────────
    # 내부 헬퍼
    # ──────────────────────────────────────
    def _get_current_price(self, code: str) -> int:
        info = self.broker.get_symbol_info(code)
        return info.get("last_price", 0)

    def _get_holding(self, agent_id: int, code: str) -> dict:
        sql = """
            SELECT quantity, avg_price FROM agent_trade.agent_holdings
            WHERE agent_id = %s AND code = %s
        """
        rows = self.db.fetch_all(sql, (agent_id, code), db="agent_trade")
        if rows:
            return {"quantity": rows[0][0], "avg_price": rows[0][1]}
        return {}

    def _update_holding_buy(self, agent_id: int, code: str, name: str,
                            qty: int, price: int):
        sql = """
            INSERT INTO agent_trade.agent_holdings
            (agent_id, code, name, quantity, avg_price, current_price,
             eval_amount, buy_date)
            VALUES (%s, %s, %s, %s, %s, %s, %s, CURDATE())
            ON DUPLICATE KEY UPDATE
              quantity = quantity + VALUES(quantity),
              avg_price = CAST(
                  (avg_price * quantity + VALUES(avg_price) * VALUES(quantity))
                  / (quantity + VALUES(quantity)) AS UNSIGNED),
              current_price = VALUES(current_price),
              eval_amount = (quantity + VALUES(quantity)) * VALUES(current_price)
        """
        self.db.execute(sql, (agent_id, code, name, qty, price, price, qty * price),
                        db="agent_trade")

    def _update_holding_sell(self, agent_id: int, code: str, qty: int):
        # 수량 차감
        sql = """
            UPDATE agent_trade.agent_holdings
            SET quantity = quantity - %s,
                eval_amount = (quantity - %s) * current_price
            WHERE agent_id = %s AND code = %s
        """
        self.db.execute(sql, (qty, qty, agent_id, code), db="agent_trade")

        # 수량 0이면 삭제
        sql2 = """
            DELETE FROM agent_trade.agent_holdings
            WHERE agent_id = %s AND code = %s AND quantity <= 0
        """
        self.db.execute(sql2, (agent_id, code), db="agent_trade")

    def _update_capital(self, agent_id: int, amount: int):
        sql = "UPDATE agent_trade.agents SET capital = capital + %s WHERE agent_id = %s"
        self.db.execute(sql, (amount, agent_id), db="agent_trade")

    def _record_memory(self, agent_id: int, code: str, pnl: int, pnl_pct: float,
                       reason: str):
        if pnl >= 0:
            event_type = "PROFIT"
            summary = f"수익 실현 {pnl:,}원 ({pnl_pct:.1f}%) | {reason}"
            impact = min(5.0, pnl_pct / 2)
        else:
            event_type = "LOSS"
            summary = f"손실 발생 {pnl:,}원 ({pnl_pct:.1f}%) | {reason}"
            impact = max(-5.0, pnl_pct / 2)

        sql = """
            INSERT INTO agent_trade.agent_memory_episodic
            (agent_id, code, event_type, summary, score_impact)
            VALUES (%s, %s, %s, %s, %s)
        """
        self.db.execute(sql, (agent_id, code, event_type, summary, impact),
                        db="agent_trade")
