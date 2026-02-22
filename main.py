"""
AGENT_TRADE – main.py (v3.0)
데이터 수집 + 자율 매매 에이전트 + UI 통합 실행
"""
import sys
import os
import logging

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s][%(name)s] %(levelname)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

print("[1] 모듈 임포트 중 …")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer

from db.db_manager import DBManager
from ui.main_window import MainWindow

# ────────────────────────────────────
# 2) DB 연결
# ────────────────────────────────────
print("[2] DB 연결 중 …")
try:
    db = DBManager()
    print("    → DBManager 연결 OK")
except Exception as e:
    print(f"    → DB 연결 실패: {e}")
    sys.exit(1)

# ────────────────────────────────────
# 3) DataScheduler
# ────────────────────────────────────
scheduler = None
try:
    from data_agent.data_agent import DataAgent
    from data_agent.data_scheduler import DataScheduler
    da = DataAgent(db)
    scheduler = DataScheduler(da)
    scheduler.start()
    print("[3] DataScheduler 시작됨")
except Exception as e:
    print(f"[3] DataScheduler 시작 실패 (무시): {e}")

# ────────────────────────────────────
# 4) 에이전트 확인/생성
# ────────────────────────────────────
try:
    rows = db.fetch_all("SELECT COUNT(*) FROM agent_trade.agents", db="agent_trade")
    cnt = rows[0][0] if rows else 0
    if cnt == 0:
        agents_data = [
            ("Alpha", "momentum", 100_000_000, 100_000_000),
            ("Beta",  "value",    100_000_000, 100_000_000),
            ("Gamma", "composite",100_000_000, 100_000_000),
        ]
        for name, spec, cap, init_cap in agents_data:
            db.execute(
                "INSERT INTO agent_trade.agents (name, specialty, status, capital, initial_capital) "
                "VALUES (%s, %s, 'active', %s, %s)",
                (name, spec, cap, init_cap), db="agent_trade"
            )
        print(f"[4] 에이전트 {len(agents_data)}개 생성됨")
    else:
        print(f"[4] 에이전트 {cnt}개 존재")
except Exception as e:
    print(f"[4] 에이전트 확인 실패: {e}")

# ────────────────────────────────────
# 5) 브로커 API 연결
# ────────────────────────────────────
broker = None
agent_loops = []
try:
    from trade_agent.broker_api import BrokerAPI
    from trade_agent.agent_loop import AgentLoop

    broker = BrokerAPI()
    status = broker.status()
    if status.get("IsLoggedIn"):
        print(f"[5] 키움 연결됨: 계좌 {broker.account_no}")

        # 각 에이전트 루프 생성
        agent_rows = db.fetch_all(
            "SELECT agent_id, name, specialty FROM agent_trade.agents WHERE status='active'",
            db="agent_trade"
        )
        for row in (agent_rows or []):
            aid, aname, spec = row[0], row[1], row[2]
            loop = AgentLoop(aid, db, broker)
            agent_loops.append(loop)
            print(f"    → {aname}(id={aid}, {spec}) 루프 준비 완료")
    else:
        print("[5] 키움 미연결 (UI에서 수동 시작 가능)")
except Exception as e:
    print(f"[5] 브로커 연결 실패 (무시): {e}")

# ────────────────────────────────────
# 6) UI 시작
# ────────────────────────────────────
print("[6] UI 시작 …")
app = QApplication(sys.argv)
win = MainWindow(db)
win.broker = broker
win.agent_loops = agent_loops
win.show()

# 일봉 상태 체크 (UI 로드 후)
QTimer.singleShot(2000, lambda: (
    win._check_candle_status() if hasattr(win, '_check_candle_status') else None
))

ret = app.exec()

# ────────────────────────────────────
# 7) 종료 정리
# ────────────────────────────────────
for loop in agent_loops:
    loop.stop()
if scheduler:
    scheduler.stop()
print("[7] 프로그램 종료")
sys.exit(ret)
