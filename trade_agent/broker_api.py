"""
broker_api.py – 키움 REST/WebSocket 클라이언트
http://localhost:8082 기반
"""

import json
import time
import logging
import threading
from typing import Optional, Callable

import requests

try:
    import websocket  # pip install websocket-client
except ImportError:
    websocket = None

logger = logging.getLogger("BrokerAPI")

BASE_URL = "http://localhost:8082"
WS_REALTIME = "ws://localhost:8082/ws/realtime"
WS_EXECUTION = "ws://localhost:8082/ws/execution"


class BrokerAPI:
    """키움증권 REST API 래퍼"""

    def __init__(self, base_url: str = BASE_URL):
        self.base = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.timeout = 15
        self.account_no: str = ""
        self._logged_in = False

    # ──────────────────────────────────────
    # 내부 헬퍼
    # ──────────────────────────────────────
    def _get(self, path: str, params: dict = None) -> dict:
        url = f"{self.base}{path}"
        try:
            r = self.session.get(url, params=params)
            r.raise_for_status()
            j = r.json()
            if not j.get("Success", False):
                logger.warning(f"API 실패 {path}: {j.get('Message','')}")
            return j
        except Exception as e:
            logger.error(f"API 요청 실패 {path}: {e}")
            return {"Success": False, "Message": str(e), "Data": None}

    def _post(self, path: str, body: dict) -> dict:
        url = f"{self.base}{path}"
        try:
            r = self.session.post(url, json=body)
            r.raise_for_status()
            j = r.json()
            if not j.get("Success", False):
                logger.warning(f"API POST 실패 {path}: {j.get('Message','')}")
            return j
        except Exception as e:
            logger.error(f"API POST 실패 {path}: {e}")
            return {"Success": False, "Message": str(e), "Data": None}

    # ──────────────────────────────────────
    # 인증/상태
    # ──────────────────────────────────────
    def login(self) -> bool:
        j = self._get("/api/auth/login")
        if j.get("Success") and j.get("Data", {}).get("loggedIn"):
            self.account_no = j["Data"].get("account", "")
            self._logged_in = True
            logger.info(f"로그인 성공: {self.account_no}")
            return True
        logger.error(f"로그인 실패: {j.get('Message','')}")
        return False

    def status(self) -> dict:
        j = self._get("/api/status")
        data = j.get("Data", {})
        if data.get("IsLoggedIn"):
            self.account_no = data.get("AccountNo", self.account_no)
            self._logged_in = True
        return data

    @property
    def is_logged_in(self) -> bool:
        if not self._logged_in:
            self.status()
        return self._logged_in

    # ──────────────────────────────────────
    # 계좌
    # ──────────────────────────────────────
    def get_balance(self, account_no: str = None) -> list:
        acc = account_no or self.account_no
        j = self._get("/api/accounts/balance", {"accountNo": acc})
        return j.get("Data", []) if j.get("Success") else []

    def get_deposit(self, account_no: str = None) -> list:
        acc = account_no or self.account_no
        j = self._get("/api/accounts/deposit", {"accountNo": acc})
        return j.get("Data", []) if j.get("Success") else []

    def get_outstanding_orders(self, account_no: str = None, code: str = "") -> list:
        acc = account_no or self.account_no
        params = {"accountNo": acc}
        if code:
            params["code"] = code
        j = self._get("/api/accounts/orders", params)
        return j.get("Data", []) if j.get("Success") else []

    def get_dashboard(self, refresh: bool = False) -> dict:
        path = "/api/dashboard/refresh" if refresh else "/api/dashboard"
        j = self._get(path)
        return j.get("Data", {}) if j.get("Success") else {}

    # ──────────────────────────────────────
    # 시세
    # ──────────────────────────────────────
    def get_symbol_info(self, code: str) -> dict:
        j = self._get("/api/market/symbol", {"code": code})
        return j.get("Data", {}) if j.get("Success") else {}

    def get_daily_candles(self, code: str, date: str, stop_date: str) -> list:
        j = self._get("/api/market/candles/daily",
                       {"code": code, "date": date, "stopDate": stop_date})
        return j.get("Data", []) if j.get("Success") else []

    def get_minute_candles(self, code: str, tick: int = 1,
                           stop_time: str = "20180101090000") -> list:
        j = self._get("/api/market/candles/minute",
                       {"code": code, "tick": tick, "stopTime": stop_time})
        return j.get("Data", []) if j.get("Success") else []

    # ──────────────────────────────────────
    # 조건검색
    # ──────────────────────────────────────
    def get_conditions(self) -> list:
        j = self._get("/api/conditions")
        return j.get("Data", []) if j.get("Success") else []

    def search_condition(self, name: str, index: int) -> dict:
        j = self._get("/api/conditions/search", {"name": name, "index": index})
        return j.get("Data", {}) if j.get("Success") else {}

    def start_condition_stream(self, name: str, index: int, screen: str = "9001") -> bool:
        j = self._get("/api/conditions/start",
                       {"name": name, "index": index, "screen": screen})
        return j.get("Success", False)

    def stop_condition_stream(self, name: str, index: int, screen: str = "9001") -> bool:
        j = self._get("/api/conditions/stop",
                       {"name": name, "index": index, "screen": screen})
        return j.get("Success", False)

    # ──────────────────────────────────────
    # 실시간 구독
    # ──────────────────────────────────────
    def subscribe_realtime(self, codes: list[str], screen: str = "1000") -> bool:
        codes_str = ";".join(codes)
        j = self._get("/api/realtime/subscribe",
                       {"codes": codes_str, "screen": screen})
        return j.get("Success", False)

    def unsubscribe_realtime(self, screen: str = "ALL", code: str = "ALL") -> bool:
        j = self._get("/api/realtime/unsubscribe",
                       {"screen": screen, "code": code})
        return j.get("Success", False)

    # ──────────────────────────────────────
    # 주문
    # ──────────────────────────────────────
    def send_order(self, code: str, order_type: int, quantity: int,
                   price: int, quote_type: str = "00",
                   account_no: str = None) -> dict:
        """
        order_type: 1=신규매수, 2=신규매도, 3=매수취소, 4=매도취소, 5=매수정정, 6=매도정정
        quote_type: "00"=지정가, "03"=시장가
        """
        acc = account_no or self.account_no
        body = {
            "AccountNo": acc,
            "StockCode": code,
            "OrderType": order_type,
            "Quantity": quantity,
            "Price": price,
            "QuoteType": quote_type
        }
        logger.info(f"주문 전송: {body}")
        return self._post("/api/orders", body)


class RealtimeClient:
    """WebSocket 실시간 수신 클라이언트"""

    def __init__(self, on_tick: Callable = None, on_hoga: Callable = None,
                 on_condition: Callable = None, on_execution: Callable = None):
        self._on_tick = on_tick
        self._on_hoga = on_hoga
        self._on_condition = on_condition
        self._on_execution = on_execution
        self._ws_rt: Optional[websocket.WebSocketApp] = None
        self._ws_exec: Optional[websocket.WebSocketApp] = None
        self._threads: list[threading.Thread] = []
        self._running = False

    def start(self):
        if websocket is None:
            logger.error("websocket-client 패키지가 필요합니다: pip install websocket-client")
            return
        self._running = True

        # 실시간 시세 WS
        self._ws_rt = websocket.WebSocketApp(
            WS_REALTIME,
            on_message=self._on_rt_message,
            on_error=self._on_error,
            on_close=self._on_close
        )
        t1 = threading.Thread(target=self._ws_rt.run_forever, daemon=True)
        t1.start()
        self._threads.append(t1)

        # 체결 WS
        self._ws_exec = websocket.WebSocketApp(
            WS_EXECUTION,
            on_message=self._on_exec_message,
            on_error=self._on_error,
            on_close=self._on_close
        )
        t2 = threading.Thread(target=self._ws_exec.run_forever, daemon=True)
        t2.start()
        self._threads.append(t2)
        logger.info("WebSocket 클라이언트 시작됨")

    def stop(self):
        self._running = False
        if self._ws_rt:
            self._ws_rt.close()
        if self._ws_exec:
            self._ws_exec.close()
        logger.info("WebSocket 클라이언트 중지됨")

    def _on_rt_message(self, ws, message):
        try:
            data = json.loads(message)
            msg_type = data.get("type", "")
            if msg_type == "tick" and self._on_tick:
                self._on_tick(data)
            elif msg_type == "hoga" and self._on_hoga:
                self._on_hoga(data)
            elif msg_type == "condition" and self._on_condition:
                self._on_condition(data)
        except Exception as e:
            logger.error(f"실시간 메시지 파싱 오류: {e}")

    def _on_exec_message(self, ws, message):
        try:
            data = json.loads(message)
            if self._on_execution:
                self._on_execution(data)
        except Exception as e:
            logger.error(f"체결 메시지 파싱 오류: {e}")

    def _on_error(self, ws, error):
        logger.error(f"WS 오류: {error}")

    def _on_close(self, ws, code, msg):
        logger.info(f"WS 종료: {code} {msg}")
        # 자동 재연결
        if self._running:
            time.sleep(3)
            logger.info("WS 재연결 시도...")
