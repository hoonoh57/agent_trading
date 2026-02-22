"""
agent_loop.py – 에이전트 자율 매매 루프
장 시작 전 분석 → 장중 실행 → 장 마감 후 정리
"""

import time
import logging
import datetime
import threading
from typing import Optional, Callable

from trade_agent.broker_api import BrokerAPI, RealtimeClient
from trade_agent.strategy import get_strategy, StrategyResult
from trade_agent.decision import DecisionEngine
from trade_agent.order_manager import OrderManager

logger = logging.getLogger("AgentLoop")

# 장 시간 (한국 시간)
def _parse_time(s, default_h, default_m):
    try:
        parts = s.split(":")
        return datetime.time(int(parts[0]), int(parts[1]))
    except Exception:
        return datetime.time(default_h, default_m)

# 기본값 (config_loader에서 오버라이드)
MARKET_OPEN = datetime.time(9, 0)
MARKET_CLOSE = datetime.time(15, 30)
PRE_MARKET = datetime.time(8, 30)
POST_MARKET = datetime.time(15, 40)


class AgentLoop:
    """에이전트 자율 매매 메인 루프"""

    def __init__(self, agent_id: int, db_manager, broker_api: BrokerAPI,
                 progress_callback: Callable = None):
        self.agent_id = agent_id
        self.db = db_manager
        self.broker = broker_api
        self.progress = progress_callback
        self._running = False
        self._thread: Optional[threading.Thread] = None

        # 에이전트 정보 로드
        self.agent_info = self._load_agent_info()
        # 설정 로드
        try:
            from trade_agent.config_loader import TradeConfig
            self.cfg = TradeConfig(db_manager)
        except Exception:
            self.cfg = None

        self.agent_name = self.agent_info.get("name", f"Agent-{agent_id}")
        self.specialty = self.agent_info.get("specialty", "composite")

        # 모듈 초기화
        self.strategy = get_strategy(self.specialty, db_manager, broker_api)
        self.decision = DecisionEngine(db_manager)
        self.order_mgr = OrderManager(db_manager, broker_api)

        # 실시간 클라이언트
        self.realtime = RealtimeClient(
            on_tick=self._on_tick,
            on_execution=self._on_execution
        )

        # 상태
        self._buy_signals: list[dict] = []
        self._sell_signals: list[dict] = []
        self._scan_done = False
        self._daily_summary_done = False

    def _load_agent_info(self) -> dict:
        sql = """SELECT agent_id, name, specialty, capital, initial_capital
                 FROM agent_trade.agents WHERE agent_id = %s"""
        rows = self.db.fetch_all(sql, (self.agent_id,), db="agent_trade")
        if rows:
            r = rows[0]
            return {"id": r[0], "name": r[1], "specialty": r[2],
                    "capital": int(r[3]), "initial_capital": int(r[4])}
        return {}

    def _log(self, msg: str):
        full = f"[{self.agent_name}] {msg}"
        logger.info(full)
        if self.progress:
            self.progress(0, full)

    # ──────────────────────────────────────
    # 메인 루프
    # ──────────────────────────────────────
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._main_loop, daemon=True)
        self._thread.start()
        self._log("에이전트 루프 시작")

    def stop(self):
        self._running = False
        self.realtime.stop()
        self.broker.unsubscribe_realtime()
        self._log("에이전트 루프 중지")

    def _main_loop(self):
        """장 전체 사이클 루프"""
        while self._running:
            now = datetime.datetime.now()
            current_time = now.time()

            try:
                # ① 장 시작 전 (08:30 ~ 09:00): 분석 및 매매 준비
                if PRE_MARKET <= current_time < MARKET_OPEN and not self._scan_done:
                    self._pre_market_scan()
                    self._scan_done = True

                # ② 장중 (09:00 ~ 15:30): 주문 실행
                elif MARKET_OPEN <= current_time < MARKET_CLOSE:
                    if not self._scan_done:
                        # 장중에 시작했으면 바로 스캔
                        self._pre_market_scan()
                        self._scan_done = True
                    self._execute_orders()
                    self._check_holdings()
                    time.sleep(self.cfg.get_int("check_interval_sec", 30) if self.cfg else 30)

                # ③ 장 마감 후 (15:40~): 일일 정리
                elif current_time >= POST_MARKET and not self._daily_summary_done:
                    self._post_market_summary()
                    self._daily_summary_done = True
                    # 다음 날 초기화
                    self._scan_done = False

                # ④ 대기
                else:
                    time.sleep(10)

                # 날짜가 바뀌면 리셋
                if current_time < PRE_MARKET:
                    self._scan_done = False
                    self._daily_summary_done = False

            except Exception as e:
                logger.error(f"[{self.agent_name}] 루프 오류: {e}", exc_info=True)
                time.sleep(60)

    # ──────────────────────────────────────
    # ① 장 시작 전: 종목 스캔 & 신호 생성
    # ──────────────────────────────────────
    def _pre_market_scan(self):
        self._log("===== 장 시작 전 분석 시작 =====")
        self._buy_signals.clear()
        self._sell_signals.clear()

        # 후보 종목 가져오기
        candidates = self.strategy.get_candidates(limit=self.cfg.get_int("scan_candidate_limit", 200) if self.cfg else 200)
        self._log(f"후보 종목 {len(candidates)}개 분석 중...")

        for i, c in enumerate(candidates):
            try:
                result = self.strategy.evaluate(c["code"], c["name"])
                if result is None:
                    continue

                if result.signal == "BUY" and result.score >= (self.cfg.get_int("buy_score_min", 60) if self.cfg else 60):
                    # 의사결정 엔진 통과
                    decision = self.decision.decide_buy(self.agent_id, result)
                    if decision["action"] == "BUY":
                        self._buy_signals.append({
                            "strategy_result": result,
                            "decision": decision
                        })
                        self._log(f"  매수 후보: {c['name']}({c['code']}) "
                                  f"점수={result.score:.0f} 수량={decision['quantity']}")

                        # DB 기록
                        self._save_signal(result, decision["quantity"])

            except Exception as e:
                logger.debug(f"  {c['code']} 분석 오류: {e}")

            if (i + 1) % 20 == 0:
                self._log(f"  {i + 1}/{len(candidates)} 분석 완료...")

        # 보유종목 매도 체크
        holdings = self.decision.get_holdings(self.agent_id)
        for h in holdings:
            try:
                df = self.strategy.get_candles(h["code"], 60)
                if df is not None:
                    from trade_agent.analyzer import TechnicalAnalyzer
                    ta = TechnicalAnalyzer()
                    ta_result = ta.analyze(df)
                    ta_score = ta_result.get("score", 50)
                else:
                    ta_score = 50

                sell_decision = self.decision.decide_sell(self.agent_id, h, ta_score)
                if sell_decision["action"] == "SELL":
                    self._sell_signals.append({
                        "holding": h,
                        "decision": sell_decision
                    })
                    self._log(f"  매도 후보: {h['name']}({h['code']}) - {sell_decision['reason']}")
            except Exception as e:
                logger.debug(f"  보유 {h['code']} 매도 분석 오류: {e}")


        # ── 자동 캘리브레이션 + 상위 N개 필터 ──
        max_buy = self.cfg.get_int('max_holding_count', 5) if self.cfg else 5
        target_count = max_buy * 2  # 보유가능 수의 2배까지만
        if len(self._buy_signals) > target_count:
            # 점수 높은 순으로 정렬 후 상위만 남김
            self._buy_signals.sort(key=lambda x: x.get('decision', {}).get('score', 0), reverse=True)
            dropped = len(self._buy_signals) - target_count
            self._buy_signals = self._buy_signals[:target_count]
            self._log(f'[자동필터] {dropped}건 제외, 상위 {target_count}건만 유지')
            # buy_score_min 자동 상향
            if self.cfg:
                cur_min = self.cfg.get_int('buy_score_min', 65)
                if cur_min < 90:
                    new_min = min(90, cur_min + 3)
                    self.cfg.set('buy_score_min', str(new_min), f'자동상향: 후보과다')
                    self._log(f'[자동캘리브] buy_score_min {cur_min}→{new_min}')
        elif len(self._buy_signals) < 3 and self.cfg:
            cur_min = self.cfg.get_int('buy_score_min', 65)
            if cur_min > 50:
                new_min = max(50, cur_min - 3)
                self.cfg.set('buy_score_min', str(new_min), f'자동하향: 후보부족')
                self._log(f'[자동캘리브] buy_score_min {cur_min}→{new_min}')

        self._log(f"===== 분석 완료: 매수 {len(self._buy_signals)}건, "
                  f"매도 {len(self._sell_signals)}건 =====")

    # ──────────────────────────────────────
    # ② 장중: 주문 실행
    # ──────────────────────────────────────
    def _execute_orders(self):
        """대기 중인 신호를 주문으로 전환"""
        # 매도 우선
        while self._sell_signals:
            sig = self._sell_signals.pop(0)
            h = sig["holding"]
            d = sig["decision"]
            try:
                result = self.order_mgr.execute_sell(
                    agent_id=self.agent_id,
                    code=h["code"], name=h["name"],
                    quantity=d["quantity"], price=d["price"],
                    reason=d["reason"], use_market=True
                )
                self._log(f"매도 실행: {h['name']} {d['quantity']}주 → "
                          f"{'성공' if result['success'] else '실패'}")
            except Exception as e:
                logger.error(f"매도 실행 오류: {e}")

        # 매수 (점수 높은 순으로 정렬)
        self._buy_signals.sort(key=lambda x: x["strategy_result"].score, reverse=True)
        while self._buy_signals:
            sig = self._buy_signals.pop(0)
            sr = sig["strategy_result"]
            d = sig["decision"]

            # 자본금 재확인
            agent = self.decision.get_agent_info(self.agent_id)
            if agent["capital"] < d["price"] * d["quantity"]:
                self._log(f"  {sr.name} 자본금 부족 → 스킵")
                continue

            try:
                result = self.order_mgr.execute_buy(
                    agent_id=self.agent_id,
                    code=sr.code, name=sr.name,
                    quantity=d["quantity"], price=d["price"],
                    reason=d["reason"]
                )
                self._log(f"매수 실행: {sr.name} {d['quantity']}주 @{d['price']:,} → "
                          f"{'성공' if result['success'] else '실패'}")
                time.sleep(1)  # 주문 간격
            except Exception as e:
                logger.error(f"매수 실행 오류: {e}")

    def _check_holdings(self):
        """보유종목 실시간 체크 (장중 손절 감시)"""
        holdings = self.decision.get_holdings(self.agent_id)
        for h in holdings:
            current = self._get_live_price(h["code"])
            if current > 0:
                h["current_price"] = current
                should_stop, pnl_pct = self.decision.risk.should_stop_loss(
                    h["avg_price"], current)
                if should_stop:
                    self._log(f"긴급 손절: {h['name']} PnL={pnl_pct:.1f}%")
                    self._sell_signals.append({
                        "holding": h,
                        "decision": {
                            "action": "SELL",
                            "quantity": h["quantity"],
                            "price": 0,
                            "reason": f"장중 손절 {pnl_pct:.1f}%"
                        }
                    })

    def _get_live_price(self, code: str) -> int:
        """현재가 조회 (키움 API)"""
        try:
            info = self.broker.get_symbol_info(code)
            return info.get("last_price", 0)
        except:
            return 0

    # ──────────────────────────────────────
    # ③ 장 마감: 일일 정리
    # ──────────────────────────────────────
    def _post_market_summary(self):
        self._log("===== 장 마감 정리 시작 =====")

        agent = self.decision.get_agent_info(self.agent_id)
        holdings = self.decision.get_holdings(self.agent_id)
        trade_count = self.decision.get_today_trade_count(self.agent_id)

        eval_total = sum(h.get("current_price", 0) * h.get("quantity", 0)
                         for h in holdings)
        total_value = agent["capital"] + eval_total
        initial = agent["initial_capital"]
        cum_pnl = total_value - initial
        cum_pnl_pct = cum_pnl / initial * 100 if initial > 0 else 0

        # 일일 스냅샷 저장
        sql = """
            INSERT INTO agent_trade.daily_snapshot
            (agent_id, snap_date, capital, eval_total, holding_cnt,
             cum_pnl, cum_pnl_pct, trade_count)
            VALUES (%s, CURDATE(), %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
              capital = VALUES(capital), eval_total = VALUES(eval_total),
              holding_cnt = VALUES(holding_cnt), cum_pnl = VALUES(cum_pnl),
              cum_pnl_pct = VALUES(cum_pnl_pct), trade_count = VALUES(trade_count)
        """
        self.db.execute(sql, (self.agent_id, agent["capital"], eval_total,
                              len(holdings), cum_pnl, round(cum_pnl_pct, 2),
                              trade_count), db="agent_trade")

        self._log(f"자본금={agent['capital']:,} 평가액={eval_total:,} "
                  f"총={total_value:,} 누적PnL={cum_pnl:,}({cum_pnl_pct:.1f}%) "
                  f"거래={trade_count}건 보유={len(holdings)}종목")
        self._log("===== 장 마감 정리 완료 =====")

    # ──────────────────────────────────────
    # 신호 저장
    # ──────────────────────────────────────
    def _save_signal(self, result: StrategyResult, quantity: int):
        sql = """
            INSERT INTO agent_trade.trade_signals
            (agent_id, code, name, signal_type, strategy, score,
             reason, target_price, stop_loss, quantity)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        self.db.execute(sql, (
            self.agent_id, result.code, result.name,
            result.signal, self.strategy.name, result.score,
            result.reason, result.target_price, result.stop_loss, quantity
        ), db="agent_trade")

    # ──────────────────────────────────────
    # 실시간 콜백
    # ──────────────────────────────────────
    def _on_tick(self, data):
        """실시간 체결 데이터"""
        pass  # 향후 실시간 전략 트리거

    def _on_execution(self, data):
        """체결 알림"""
        msg_type = data.get("type", "")
        if msg_type == "order":
            self._log(f"체결 알림: {data.get('data', {})}")

    # ──────────────────────────────────────
    # 수동 실행 (UI에서 직접 호출)
    # ──────────────────────────────────────
    def run_scan_now(self) -> list:
        """수동 스캔 실행 (결과 반환)"""
        self._pre_market_scan()
        results = []
        for sig in self._buy_signals:
            sr = sig["strategy_result"]
            d = sig["decision"]
            results.append({
                "code": sr.code, "name": sr.name,
                "signal": sr.signal, "score": sr.score,
                "reason": sr.reason, "quantity": d["quantity"],
                "price": d["price"]
            })
        return results

    def run_execute_now(self):
        """수동 주문 실행"""
        self._execute_orders()
