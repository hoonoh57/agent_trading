# ──────────────────────────────────────────────
# ui/main_window.py  –  AGENT_TRADE 종합 UI (PySide6 / Qt6)
# v5.0 · 자동매매 제어 + 진행률 바 + 일봉 기간 수집
# ──────────────────────────────────────────────
import sys, os, traceback, datetime
from functools import partial

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QTabWidget, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QComboBox, QLineEdit, QTextEdit,
    QGroupBox, QSpinBox, QMessageBox, QSplitter, QFrame, QStatusBar,
    QProgressBar, QSizePolicy, QDateEdit
)
from PySide6.QtCore import (
    Qt, QTimer, QThread, Signal, Slot, QSize, QDate,
    QMetaObject, Q_ARG
)
from PySide6.QtGui import QFont, QColor, QIcon, QAction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ───────── Dark Theme Stylesheet ─────────
DARK_STYLE = """
QMainWindow, QWidget {
    background-color: #1a1a2e; color: #e0e0e0;
    font-family: 'Malgun Gothic', 'Segoe UI', sans-serif; font-size: 13px;
}
QTabWidget::pane { border: 1px solid #333; background: #16213e; border-radius: 4px; }
QTabBar::tab {
    background: #0f3460; color: #aaa; padding: 10px 22px; margin-right: 2px;
    border-top-left-radius: 6px; border-top-right-radius: 6px; min-width: 100px;
}
QTabBar::tab:selected { background: #533483; color: #fff; font-weight: bold; }
QTabBar::tab:hover { background: #1a1a6e; }
QTableWidget {
    background-color: #16213e; alternate-background-color: #1a1a3e;
    gridline-color: #333; border: 1px solid #333; border-radius: 4px;
    selection-background-color: #533483;
}
QHeaderView::section {
    background-color: #0f3460; color: #e0e0e0; padding: 6px;
    border: 1px solid #333; font-weight: bold;
}
QPushButton {
    background-color: #0f3460; color: #e0e0e0; border: 1px solid #444;
    border-radius: 6px; padding: 8px 18px; font-weight: bold; min-height: 28px;
}
QPushButton:hover { background-color: #533483; }
QPushButton:pressed { background-color: #7b2ff7; }
QPushButton:disabled { background-color: #333; color: #666; }
QPushButton[class="danger"] { background-color: #c0392b; }
QPushButton[class="danger"]:hover { background-color: #e74c3c; }
QPushButton[class="success"] { background-color: #27ae60; }
QPushButton[class="success"]:hover { background-color: #2ecc71; }
QLineEdit, QComboBox, QSpinBox, QDateEdit {
    background-color: #16213e; border: 1px solid #444;
    border-radius: 4px; padding: 6px; color: #e0e0e0;
}
QTextEdit {
    background-color: #0d1b2a; border: 1px solid #333; border-radius: 4px;
    color: #00ff88; font-family: 'Consolas', 'D2Coding', monospace; font-size: 12px;
}
QGroupBox {
    border: 1px solid #444; border-radius: 6px; margin-top: 12px;
    padding-top: 18px; font-weight: bold; color: #aaa;
}
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; }
QProgressBar {
    border: 1px solid #444; border-radius: 4px; text-align: center;
    background: #16213e; color: #fff; min-height: 24px;
}
QProgressBar::chunk { background-color: #533483; border-radius: 3px; }
QStatusBar { background: #0f3460; color: #aaa; }
QSplitter::handle { background: #333; }
QScrollBar:vertical { background: #1a1a2e; width: 10px; border-radius: 5px; }
QScrollBar::handle:vertical { background: #533483; border-radius: 5px; min-height: 30px; }
QCalendarWidget { background-color: #16213e; color: #e0e0e0; }
"""


# ============================================================
# Worker Thread
# ============================================================
class WorkerThread(QThread):
    finished = Signal(object)
    error    = Signal(str)
    progress = Signal(int, str)

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self._func   = func
        self._args   = args
        self._kwargs = kwargs

    def run(self):
        try:
            result = self._func(*self._args, **self._kwargs)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(f"{e}\n{traceback.format_exc()}")


# ============================================================
# Dashboard Card
# ============================================================
class DashboardCard(QFrame):
    def __init__(self, title: str, value: str = "-", color: str = "#533483"):
        super().__init__()
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(f"""
            DashboardCard {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1,
                    stop:0 {color}, stop:1 #16213e);
                border-radius: 10px; padding: 12px;
            }}
        """)
        self.setMinimumSize(180, 100)
        layout = QVBoxLayout(self)
        self._title_lbl = QLabel(title)
        self._title_lbl.setStyleSheet("color: #aaa; font-size: 12px;")
        self._value_lbl = QLabel(value)
        self._value_lbl.setStyleSheet("color: #fff; font-size: 26px; font-weight: bold;")
        layout.addWidget(self._title_lbl)
        layout.addWidget(self._value_lbl)
        layout.addStretch()

    def set_value(self, v: str):
        self._value_lbl.setText(v)

    def set_color(self, color: str):
        self._value_lbl.setStyleSheet(f"color: {color}; font-size: 26px; font-weight: bold;")


# ============================================================
# Main Window
# ============================================================
class MainWindow(QMainWindow):

    def __init__(self, db=None):
        super().__init__()
        self.db = db
        self.broker = None          # main.py 에서 설정
        self.agent_loops = []       # main.py 에서 설정
        self._workers: list[WorkerThread] = []
        self._task_buttons = {}
        self._init_ui()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_dashboard)
        self._timer.start(30_000)

        QTimer.singleShot(500, self.refresh_dashboard)

    # ─────────────────────────────────────────────
    # UI 초기화
    # ─────────────────────────────────────────────
    def _init_ui(self):
        self.setWindowTitle("AGENT_TRADE  –  AI 주식 투자 에이전트 시스템")
        self.setMinimumSize(1400, 900)
        self.resize(1600, 1000)

        menubar = self.menuBar()
        file_menu = menubar.addMenu("파일(&F)")
        act_refresh = QAction("새로고침(&R)", self)
        act_refresh.setShortcut("F5")
        act_refresh.triggered.connect(self.refresh_dashboard)
        file_menu.addAction(act_refresh)
        file_menu.addSeparator()
        act_quit = QAction("종료(&Q)", self)
        act_quit.setShortcut("Ctrl+Q")
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        self._statusbar = QStatusBar()
        self.setStatusBar(self._statusbar)
        self._statusbar.showMessage("시스템 대기 중 …")

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(8, 8, 8, 8)

        header = QLabel("AGENT_TRADE  Dashboard")
        header.setStyleSheet("font-size: 22px; font-weight: bold; color: #fff; padding: 6px;")
        root_layout.addWidget(header)

        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs)

        self.tabs.addTab(self._build_dashboard_tab(), "  대시보드  ")
        self.tabs.addTab(self._build_agent_tab(),     "  에이전트  ")
        self.tabs.addTab(self._build_data_tab(),      "  데이터관리  ")
        self.tabs.addTab(self._build_trade_tab(),     "  매매내역  ")
        self.tabs.addTab(self._build_log_tab(),       "  로그  ")
        self.tabs.addTab(self._build_settings_tab(),  "  설정  ")

    # ============================================================
    #  TAB 1 – 대시보드
    # ============================================================
    def _build_dashboard_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        card_layout = QHBoxLayout()
        self.card_agents    = DashboardCard("활성 에이전트", "0", "#0f3460")
        self.card_capital   = DashboardCard("총 운용자본", "0", "#1a1a6e")
        self.card_pnl       = DashboardCard("총 수익률", "0%", "#27ae60")
        self.card_positions = DashboardCard("보유 포지션", "0", "#8e44ad")
        self.card_api       = DashboardCard("API 호출(오늘)", "0", "#c0392b")
        self.card_stocks    = DashboardCard("활성 종목 수", "0", "#2c3e50")
        for c in [self.card_agents, self.card_capital, self.card_pnl,
                  self.card_positions, self.card_api, self.card_stocks]:
            card_layout.addWidget(c)
        layout.addLayout(card_layout)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left)
        ll.addWidget(QLabel("최근 매매"))
        self.tbl_recent_trades = self._make_table(
            ["시간", "에이전트", "종목", "매매", "가격", "수량", "수익률"])
        ll.addWidget(self.tbl_recent_trades); splitter.addWidget(left)

        mid = QWidget(); ml = QVBoxLayout(mid)
        ml.addWidget(QLabel("토너먼트 랭킹"))
        self.tbl_ranking = self._make_table(
            ["순위", "에이전트", "수익률", "샤프", "MDD", "승률", "점수"])
        ml.addWidget(self.tbl_ranking); splitter.addWidget(mid)

        right = QWidget(); rl = QVBoxLayout(right)
        rl.addWidget(QLabel("전체 포지션"))
        self.tbl_positions = self._make_table(
            ["에이전트", "종목", "수량", "평단가", "현재가", "수익률"])
        rl.addWidget(self.tbl_positions); splitter.addWidget(right)
        splitter.setSizes([500, 450, 450])
        layout.addWidget(splitter)

        btn = QPushButton("대시보드 새로고침  (F5)")
        btn.clicked.connect(self.refresh_dashboard)
        layout.addWidget(btn)
        return w

    # ============================================================
    #  TAB 2 – 에이전트
    # ============================================================
    def _build_agent_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # ── 상단: 에이전트 선택 ──
        top = QHBoxLayout()
        top.addWidget(QLabel("에이전트 선택:"))
        self.combo_agent = QComboBox()
        self.combo_agent.setMinimumWidth(200)
        self.combo_agent.currentIndexChanged.connect(self._on_agent_selected)
        top.addWidget(self.combo_agent)

        btn_refresh_agents = QPushButton("새로고침")
        btn_refresh_agents.clicked.connect(self._load_agents)
        top.addWidget(btn_refresh_agents)

        self.btn_pause = QPushButton("일시정지")
        self.btn_pause.clicked.connect(self._toggle_agent_pause)
        top.addWidget(self.btn_pause)

        self.btn_analyze = QPushButton("수동 분석 실행")
        self.btn_analyze.clicked.connect(self._run_manual_analysis)
        top.addWidget(self.btn_analyze)

        top.addStretch()
        layout.addLayout(top)

        # ── 자동매매 제어 그룹 ──
        ctrl_grp = QGroupBox("자동매매 제어")
        ctrl_grp.setStyleSheet("""
            QGroupBox {
                color: #aaa; border: 1px solid #444;
                margin-top: 10px; padding-top: 20px; font-weight: bold;
            }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; }
        """)
        ctrl_h = QHBoxLayout(ctrl_grp)

        # 상태 표시
        self.lbl_agent_loop_status = QLabel("⏹ 대기중")
        self.lbl_agent_loop_status.setStyleSheet(
            "color:#ffcc00; font-weight:bold; font-size:13px; padding:4px 8px;")
        self.lbl_agent_loop_status.setMinimumWidth(120)
        ctrl_h.addWidget(self.lbl_agent_loop_status)

        # 키움 연결 상태
        self.lbl_broker_status = QLabel("키움: 미연결")
        self.lbl_broker_status.setStyleSheet(
            "color:#ff6666; font-size:12px; padding:4px 8px;")
        ctrl_h.addWidget(self.lbl_broker_status)

        ctrl_h.addSpacing(20)

        # 버튼 스타일
        BTN_GREEN  = ("QPushButton{background:#006400;color:white;padding:7px 18px;"
                      "border-radius:4px;font-weight:bold;font-size:12px;}"
                      "QPushButton:hover{background:#008000;}"
                      "QPushButton:disabled{background:#333;color:#666;}")
        BTN_RED    = ("QPushButton{background:#8B0000;color:white;padding:7px 18px;"
                      "border-radius:4px;font-weight:bold;font-size:12px;}"
                      "QPushButton:hover{background:#B22222;}"
                      "QPushButton:disabled{background:#333;color:#666;}")
        BTN_BLUE   = ("QPushButton{background:#1a3a5c;color:white;padding:7px 16px;"
                      "border-radius:4px;font-size:12px;}"
                      "QPushButton:hover{background:#245080;}"
                      "QPushButton:disabled{background:#333;color:#666;}")
        BTN_PURPLE = ("QPushButton{background:#5c1a5c;color:white;padding:7px 16px;"
                      "border-radius:4px;font-size:12px;}"
                      "QPushButton:hover{background:#7a2a7a;}"
                      "QPushButton:disabled{background:#333;color:#666;}")
        BTN_ORANGE = ("QPushButton{background:#8B4500;color:white;padding:7px 16px;"
                      "border-radius:4px;font-size:12px;}"
                      "QPushButton:hover{background:#A05500;}"
                      "QPushButton:disabled{background:#333;color:#666;}")

        self.btn_check_broker = QPushButton("키움 연결확인")
        self.btn_check_broker.setStyleSheet(BTN_BLUE)
        self.btn_check_broker.clicked.connect(self._check_broker_connection)
        ctrl_h.addWidget(self.btn_check_broker)

        self.btn_start_loop = QPushButton("▶ 자동매매 시작")
        self.btn_start_loop.setStyleSheet(BTN_GREEN)
        self.btn_start_loop.clicked.connect(self._start_agent_loop)
        ctrl_h.addWidget(self.btn_start_loop)

        self.btn_stop_loop = QPushButton("■ 자동매매 중지")
        self.btn_stop_loop.setStyleSheet(BTN_RED)
        self.btn_stop_loop.setEnabled(False)
        self.btn_stop_loop.clicked.connect(self._stop_agent_loop)
        ctrl_h.addWidget(self.btn_stop_loop)

        ctrl_h.addSpacing(10)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet("color:#444;"); ctrl_h.addWidget(sep)
        ctrl_h.addSpacing(10)

        self.btn_manual_scan = QPushButton("수동 스캔")
        self.btn_manual_scan.setStyleSheet(BTN_PURPLE)
        self.btn_manual_scan.clicked.connect(self._manual_scan)
        ctrl_h.addWidget(self.btn_manual_scan)

        self.btn_manual_exec = QPushButton("수동 주문실행")
        self.btn_manual_exec.setStyleSheet(BTN_ORANGE)
        self.btn_manual_exec.clicked.connect(self._manual_execute)
        ctrl_h.addWidget(self.btn_manual_exec)

        self.btn_sync_holdings = QPushButton("보유종목 동기화")
        self.btn_sync_holdings.setStyleSheet(BTN_BLUE)
        self.btn_sync_holdings.clicked.connect(self._sync_holdings_from_broker)
        ctrl_h.addWidget(self.btn_sync_holdings)

        ctrl_h.addStretch()
        layout.addWidget(ctrl_grp)

        # ── 정보 영역 ──
        splitter = QSplitter(Qt.Orientation.Vertical)

        upper = QSplitter(Qt.Orientation.Horizontal)
        info_grp = QGroupBox("에이전트 정보"); info_lay = QVBoxLayout(info_grp)
        self.lbl_agent_info = QTextEdit(); self.lbl_agent_info.setReadOnly(True)
        self.lbl_agent_info.setMaximumHeight(220)
        info_lay.addWidget(self.lbl_agent_info); upper.addWidget(info_grp)

        ep_grp = QGroupBox("에피소딕 메모리 (최근 매매 교훈)"); ep_lay = QVBoxLayout(ep_grp)
        self.tbl_episodic = self._make_table(
            ["날짜", "종목", "행동", "진입가", "청산가", "수익%", "교훈", "확신도"])
        ep_lay.addWidget(self.tbl_episodic); upper.addWidget(ep_grp)
        upper.setSizes([400, 700]); splitter.addWidget(upper)

        lower = QSplitter(Qt.Orientation.Horizontal)
        sem_grp = QGroupBox("시맨틱 메모리 (학습 패턴)"); sem_lay = QVBoxLayout(sem_grp)
        self.tbl_semantic = self._make_table(["패턴명", "설명", "적중횟수", "정확도", "골든룰"])
        sem_lay.addWidget(self.tbl_semantic); lower.addWidget(sem_grp)

        pos_grp = QGroupBox("보유 포지션"); pos_lay = QVBoxLayout(pos_grp)
        self.tbl_agent_pos = self._make_table(["종목", "수량", "평단가", "현재손익"])
        pos_lay.addWidget(self.tbl_agent_pos); lower.addWidget(pos_grp)

        api_grp = QGroupBox("API 사용량"); api_lay = QVBoxLayout(api_grp)
        self.tbl_api_usage = self._make_table(
            ["모델", "입력토큰", "출력토큰", "태스크", "지연(ms)", "시각"])
        api_lay.addWidget(self.tbl_api_usage); lower.addWidget(api_grp)

        lower.setSizes([400, 350, 400]); splitter.addWidget(lower)
        splitter.setSizes([320, 400])
        layout.addWidget(splitter)
        return w

    # ============================================================
    #  에이전트 자동매매 – 슬롯 메서드
    # ============================================================
    def _check_broker_connection(self):
        self._log("키움 연결 확인 중...")
        self.btn_check_broker.setEnabled(False)

        def do_check():
            broker = self.broker
            if broker is None:
                try:
                    from trade_agent.broker_api import BrokerAPI
                    broker = BrokerAPI()
                    self.broker = broker
                except Exception as e:
                    return {"connected": False, "error": str(e)}
            try:
                data = broker.status()
                return {
                    "connected": data.get("IsLoggedIn", False),
                    "account":   data.get("AccountNo", ""),
                    "server":    data.get("ServerName", ""),
                }
            except Exception as e:
                return {"connected": False, "error": str(e)}

        w = WorkerThread(do_check)
        w.finished.connect(self._on_broker_check_done)
        w.error.connect(self._on_broker_check_error)
        w.start()
        self._workers.append(w)

    @Slot(object)
    def _on_broker_check_done(self, result):
        self.btn_check_broker.setEnabled(True)
        if result.get("connected"):
            acc = result.get("account", "")
            srv = result.get("server", "")
            self.lbl_broker_status.setText(f"키움: 연결됨 ({acc})")
            self.lbl_broker_status.setStyleSheet("color:#00ff88; font-size:12px; padding:4px 8px;")
            self._log(f"키움 연결 확인: 계좌={acc} 서버={srv}")
            if not self.agent_loops:
                self._init_agent_loops()
        else:
            err = result.get("error", "알 수 없음")
            self.lbl_broker_status.setText("키움: 미연결")
            self.lbl_broker_status.setStyleSheet("color:#ff6666; font-size:12px; padding:4px 8px;")
            self._log(f"키움 연결 실패: {err}")

    @Slot(str)
    def _on_broker_check_error(self, error_msg):
        self.btn_check_broker.setEnabled(True)
        self.lbl_broker_status.setText("키움: 오류")
        self.lbl_broker_status.setStyleSheet("color:#ff4444; font-size:12px; padding:4px 8px;")
        self._log(f"키움 연결 오류: {error_msg}")

    def _init_agent_loops(self):
        broker = self.broker
        if not broker:
            return
        try:
            from trade_agent.agent_loop import AgentLoop
            rows = self.db.fetch_all(
                "SELECT agent_id, name, specialty FROM agent_trade.agents WHERE status='active'",
                db="agent_trade") or []
            self.agent_loops = []
            for r in rows:
                aid, aname, spec = r[0], r[1], r[2]
                loop = AgentLoop(aid, self.db, broker,
                                 progress_callback=self._agent_progress_callback)
                self.agent_loops.append(loop)
                self._log(f"  에이전트 루프 생성: {aname}(id={aid}, {spec})")
            self._log(f"총 {len(self.agent_loops)}개 에이전트 루프 준비 완료")
        except Exception as e:
            self._log(f"에이전트 루프 초기화 실패: {e}")

    def _agent_progress_callback(self, pct, msg):
        try:
            QMetaObject.invokeMethod(
                self, "_apply_agent_log",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, str(msg)))
        except Exception:
            pass

    @Slot(str)
    def _apply_agent_log(self, msg: str):
        self._log(msg)

    def _start_agent_loop(self):
        if not self.agent_loops:
            self._log("에이전트 루프가 없습니다. 먼저 '키움 연결확인'을 실행하세요.")
            return
        broker = self.broker
        if not broker or not broker.is_logged_in:
            self._log("키움에 먼저 로그인해야 합니다. '키움 연결확인' 버튼을 클릭하세요.")
            return
        idx = self.combo_agent.currentIndex()
        if 0 <= idx < len(self.agent_loops):
            loop = self.agent_loops[idx]
            loop.start()
            self._log(f"[{loop.agent_name}] 자동매매 시작")
        else:
            for loop in self.agent_loops:
                loop.start()
            self._log(f"전체 {len(self.agent_loops)}개 에이전트 자동매매 시작")
        self.lbl_agent_loop_status.setText("▶ 자동매매 실행중")
        self.lbl_agent_loop_status.setStyleSheet(
            "color:#00ff00; font-weight:bold; font-size:13px; padding:4px 8px;")
        self.btn_start_loop.setEnabled(False)
        self.btn_stop_loop.setEnabled(True)

    def _stop_agent_loop(self):
        for loop in self.agent_loops:
            loop.stop()
        self._log("전체 에이전트 자동매매 중지")
        self.lbl_agent_loop_status.setText("⏹ 중지됨")
        self.lbl_agent_loop_status.setStyleSheet(
            "color:#ff4444; font-weight:bold; font-size:13px; padding:4px 8px;")
        self.btn_start_loop.setEnabled(True)
        self.btn_stop_loop.setEnabled(False)

    def _manual_scan(self):
        if not self.agent_loops:
            self._log("에이전트 루프가 없습니다. 먼저 '키움 연결확인'을 실행하세요.")
            return
        idx = self.combo_agent.currentIndex()
        if idx < 0 or idx >= len(self.agent_loops):
            self._log("에이전트를 선택하세요.")
            return
        loop = self.agent_loops[idx]
        self._log(f"[{loop.agent_name}] 수동 스캔 시작...")
        self.btn_manual_scan.setEnabled(False)
        self.btn_manual_scan.setText("스캔 중...")

        w = WorkerThread(loop.run_scan_now)
        w.finished.connect(self._on_scan_result)
        w.error.connect(self._on_scan_error)
        w.start()
        self._workers.append(w)

    @Slot(object)
    def _on_scan_result(self, results):
        self.btn_manual_scan.setEnabled(True)
        self.btn_manual_scan.setText("수동 스캔")
        if not results:
            self._log("스캔 완료: 매수 후보 없음")
            return
        self._log(f"스캔 완료: {len(results)}개 매수 후보 발견")
        self.tbl_episodic.setRowCount(0)
        self.tbl_episodic.setRowCount(len(results))
        for i, r in enumerate(results):
            now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            vals = [
                now_str,
                f"{r.get('name','')}({r.get('code','')})",
                r.get('signal', 'BUY'),
                f"{r.get('price', 0):,}",
                "-",
                f"{r.get('score', 0):.0f}",
                r.get('reason', '')[:60],
                f"{r.get('quantity', 0)}주"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(str(v))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if r.get('signal') == 'BUY':
                    item.setForeground(QColor("#ff4444"))
                elif r.get('signal') == 'SELL':
                    item.setForeground(QColor("#4488ff"))
                self.tbl_episodic.setItem(i, c, item)
        self._log("스캔 결과가 '에피소딕 메모리' 테이블에 표시되었습니다")

    @Slot(str)
    def _on_scan_error(self, error_msg):
        self.btn_manual_scan.setEnabled(True)
        self.btn_manual_scan.setText("수동 스캔")
        self._log(f"스캔 오류: {error_msg}")

    def _manual_execute(self):
        if not self.agent_loops:
            self._log("에이전트 루프가 없습니다.")
            return
        idx = self.combo_agent.currentIndex()
        if idx < 0 or idx >= len(self.agent_loops):
            self._log("에이전트를 선택하세요.")
            return
        loop = self.agent_loops[idx]
        buy_cnt = len(loop._buy_signals)
        sell_cnt = len(loop._sell_signals)
        if buy_cnt == 0 and sell_cnt == 0:
            self._log("실행할 주문이 없습니다. 먼저 '수동 스캔'을 실행하세요.")
            return
        self._log(f"[{loop.agent_name}] 수동 주문 실행: 매수 {buy_cnt}건, 매도 {sell_cnt}건")
        self.btn_manual_exec.setEnabled(False)
        self.btn_manual_exec.setText("실행 중...")

        msg = f"매수 {buy_cnt}건, 매도 {sell_cnt}건"

        def do_exec():
            loop.run_execute_now()
            return msg

        w = WorkerThread(do_exec)
        w.finished.connect(self._on_exec_result)
        w.error.connect(self._on_exec_error)
        w.start()
        self._workers.append(w)

    @Slot(object)
    def _on_exec_result(self, msg):
        self.btn_manual_exec.setEnabled(True)
        self.btn_manual_exec.setText("수동 주문실행")
        self._log(f"주문 실행 완료: {msg}")
        self._refresh_agent_holdings()

    @Slot(str)
    def _on_exec_error(self, error_msg):
        self.btn_manual_exec.setEnabled(True)
        self.btn_manual_exec.setText("수동 주문실행")
        self._log(f"주문 실행 오류: {error_msg}")

    def _sync_holdings_from_broker(self):
        broker = self.broker
        if not broker or not broker.is_logged_in:
            self._log("키움 연결이 필요합니다.")
            return
        self._log("보유종목 동기화 시작...")
        self.btn_sync_holdings.setEnabled(False)
        self.btn_sync_holdings.setText("동기화 중...")

        db_ref = self.db  # 스레드에서 안전하게 참조

        def do_sync():
            balance = broker.get_balance()
            if not balance:
                return {"synced": 0, "items": []}
            synced = 0; items = []
            for row in balance:
                code = row.get("종목코드", row.get("종목번호", "")).strip()
                if not code or len(code) != 6:
                    continue
                name = row.get("종목명", "").strip()
                qty_str = row.get("보유수량", row.get("잔고수량", "0"))
                qty = int(str(qty_str).replace(",", "")) if qty_str else 0
                avg_str = row.get("평균매입가", row.get("매입평균가", "0"))
                avg = int(str(avg_str).replace(",", "")) if avg_str else 0
                cur_str = row.get("현재가", "0")
                cur = abs(int(str(cur_str).replace(",", ""))) if cur_str else 0
                if qty <= 0:
                    continue
                items.append({"code": code, "name": name,
                              "quantity": qty, "avg_price": avg, "current_price": cur})
                sql = """
                    INSERT INTO agent_trade.agent_holdings
                    (agent_id, code, name, quantity, avg_price,
                     current_price, eval_amount, buy_date)
                    VALUES (1, %s, %s, %s, %s, %s, %s, CURDATE())
                    ON DUPLICATE KEY UPDATE
                      quantity = VALUES(quantity), avg_price = VALUES(avg_price),
                      current_price = VALUES(current_price),
                      eval_amount = VALUES(eval_amount)
                """
                eval_amt = qty * cur
                db_ref.execute(sql, (code, name, qty, avg, cur, eval_amt), db="agent_trade")
                synced += 1
            return {"synced": synced, "items": items}

        w = WorkerThread(do_sync)
        w.finished.connect(self._on_sync_done)
        w.error.connect(self._on_sync_error)
        w.start()
        self._workers.append(w)

    @Slot(object)
    def _on_sync_done(self, result):
        self.btn_sync_holdings.setEnabled(True)
        self.btn_sync_holdings.setText("보유종목 동기화")
        synced = result.get("synced", 0)
        items = result.get("items", [])
        self._log(f"보유종목 동기화 완료: {synced}종목")
        self.tbl_agent_pos.setRowCount(0)
        self.tbl_agent_pos.setRowCount(len(items))
        for i, it in enumerate(items):
            pnl = (it["current_price"] - it["avg_price"]) * it["quantity"]
            pnl_pct = ((it["current_price"] - it["avg_price"]) / it["avg_price"] * 100
                       if it["avg_price"] > 0 else 0)
            vals = [
                f"{it['name']}({it['code']})",
                f"{it['quantity']:,}",
                f"{it['avg_price']:,}",
                f"{pnl:+,}원 ({pnl_pct:+.1f}%)"
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(str(v))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if c == 3:
                    item.setForeground(
                        QColor("#ff4444") if pnl >= 0 else QColor("#4488ff"))
                self.tbl_agent_pos.setItem(i, c, item)

    @Slot(str)
    def _on_sync_error(self, error_msg):
        self.btn_sync_holdings.setEnabled(True)
        self.btn_sync_holdings.setText("보유종목 동기화")
        self._log(f"동기화 오류: {error_msg}")

    def _refresh_agent_holdings(self):
        idx = self.combo_agent.currentIndex()
        agent_id = self.combo_agent.currentData()
        if agent_id is None:
            agent_id = 1
        try:
            rows = self.db.fetch_all(
                """SELECT code, name, quantity, avg_price, current_price, pnl_pct
                   FROM agent_trade.agent_holdings
                   WHERE agent_id = %s AND quantity > 0
                   ORDER BY eval_amount DESC""",
                (agent_id,), db="agent_trade") or []
            self.tbl_agent_pos.setRowCount(0)
            self.tbl_agent_pos.setRowCount(len(rows))
            for i, r in enumerate(rows):
                code, name, qty, avg, cur, pnl_pct = r
                pnl = (cur - avg) * qty if cur and avg else 0
                vals = [
                    f"{name}({code})",
                    f"{qty:,}",
                    f"{avg:,}",
                    f"{pnl:+,}원 ({float(pnl_pct or 0):+.1f}%)"
                ]
                for c, v in enumerate(vals):
                    item = QTableWidgetItem(str(v))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c == 3:
                        item.setForeground(
                            QColor("#ff4444") if pnl >= 0 else QColor("#4488ff"))
                    self.tbl_agent_pos.setItem(i, c, item)
        except Exception as e:
            self._log(f"보유 포지션 로드 실패: {e}")

    # ============================================================
    #  TAB 3 – 데이터관리
    # ============================================================
    def _build_data_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # ── 태스크 버튼 ──
        btn_grp = QGroupBox("DataAgent 태스크 실행")
        btn_lay = QGridLayout(btn_grp)
        tasks = [
            ("A1: 관리종목 갱신", "a1"), ("A2: 티커 동기화", "a2"),
            ("B1: 시가총액 갱신", "b1"), ("B2: 일봉(당일)", "b2"),
            ("B3: 외국인 소진율", "b3"), ("C1: 섹터 리더", "c1"),
            ("D1: WICS 섹터", "d1"),     ("D2: 유동비율", "d2"),
            ("E1: 재무제표", "e1"),       ("F1: 펀더멘탈", "f1"),
        ]
        for i, (label, task_id) in enumerate(tasks):
            btn = QPushButton(label)
            btn.clicked.connect(partial(self._run_data_task, task_id))
            btn_lay.addWidget(btn, i // 5, i % 5)
            self._task_buttons[task_id] = btn

        btn_all = QPushButton("전체 일일 수집 (Daily ALL)")
        btn_all.setProperty("class", "success")
        btn_all.clicked.connect(partial(self._run_data_task, "daily"))
        btn_lay.addWidget(btn_all, 2, 0, 1, 3)
        self._task_buttons["daily"] = btn_all
        btn_weekly = QPushButton("주간 수집")
        btn_weekly.clicked.connect(partial(self._run_data_task, "weekly"))
        btn_lay.addWidget(btn_weekly, 2, 3)
        self._task_buttons["weekly"] = btn_weekly
        btn_monthly = QPushButton("월간 수집")
        btn_monthly.clicked.connect(partial(self._run_data_task, "monthly"))
        btn_lay.addWidget(btn_monthly, 2, 4)
        self._task_buttons["monthly"] = btn_monthly
        layout.addWidget(btn_grp)

        # ── 진행률 표시 ──
        prog_grp = QGroupBox("작업 진행 상황")
        prog_lay = QVBoxLayout(prog_grp)
        self.lbl_task_status = QLabel("대기 중")
        self.lbl_task_status.setStyleSheet("color: #00ff88; font-size: 14px; font-weight: bold;")
        prog_lay.addWidget(self.lbl_task_status)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100); self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        prog_lay.addWidget(self.progress_bar)
        self.lbl_task_detail = QLabel("")
        self.lbl_task_detail.setStyleSheet("color: #aaa; font-size: 12px;")
        prog_lay.addWidget(self.lbl_task_detail)
        layout.addWidget(prog_grp)

        # ── 일봉 기간 보충 수집 ──
        candle_grp = QGroupBox("일봉 기간 보충 수집")
        candle_lay = QVBoxLayout(candle_grp)

        status_row = QHBoxLayout()
        self.lbl_candle_status = QLabel("일봉 상태: 조회 중…")
        self.lbl_candle_status.setStyleSheet("color: #00ff88; font-size: 13px;")
        status_row.addWidget(self.lbl_candle_status)
        status_row.addStretch()
        btn_check = QPushButton("DB 현황 조회")
        btn_check.clicked.connect(self._check_candle_status)
        status_row.addWidget(btn_check)
        candle_lay.addLayout(status_row)

        date_row = QHBoxLayout()
        date_row.addWidget(QLabel("수집 시작일:"))
        self.de_candle_start = QDateEdit()
        self.de_candle_start.setCalendarPopup(True)
        self.de_candle_start.setDisplayFormat("yyyy-MM-dd")
        self.de_candle_start.setDate(QDate.currentDate().addDays(-7))
        self.de_candle_start.setMaximumWidth(160)
        date_row.addWidget(self.de_candle_start)
        date_row.addWidget(QLabel("수집 종료일:"))
        self.de_candle_end = QDateEdit()
        self.de_candle_end.setCalendarPopup(True)
        self.de_candle_end.setDisplayFormat("yyyy-MM-dd")
        self.de_candle_end.setDate(QDate.currentDate())
        self.de_candle_end.setMaximumWidth(160)
        date_row.addWidget(self.de_candle_end)
        self.lbl_candle_gap = QLabel("")
        self.lbl_candle_gap.setStyleSheet("color: #ffaa00;")
        date_row.addWidget(self.lbl_candle_gap)
        date_row.addStretch()
        self.btn_candle_range = QPushButton("빠진 기간 일봉 수집")
        self.btn_candle_range.setProperty("class", "success")
        self.btn_candle_range.setMinimumWidth(180)
        self.btn_candle_range.clicked.connect(self._run_candle_range)
        date_row.addWidget(self.btn_candle_range)
        candle_lay.addLayout(date_row)
        layout.addWidget(candle_grp)

        # ── 종목 검색 ──
        search_grp = QGroupBox("종목 검색")
        search_lay = QHBoxLayout(search_grp)
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("종목코드 또는 이름 검색 …")
        self.txt_search.returnPressed.connect(self._search_stock)
        search_lay.addWidget(self.txt_search)
        self.combo_sector = QComboBox(); self.combo_sector.addItem("전체 섹터")
        self.combo_sector.setMinimumWidth(180)
        search_lay.addWidget(self.combo_sector)
        btn_search = QPushButton("검색")
        btn_search.clicked.connect(self._search_stock)
        search_lay.addWidget(btn_search)
        layout.addWidget(search_grp)

        # ── 검색 결과 / DB 통계 ──
        bottom = QSplitter(Qt.Orientation.Horizontal)
        result_grp = QGroupBox("검색 결과"); result_lay = QVBoxLayout(result_grp)
        self.tbl_search_result = self._make_table(
            ["코드", "이름", "시장", "섹터", "시총(억)", "PER", "PBR"])
        result_lay.addWidget(self.tbl_search_result); bottom.addWidget(result_grp)
        stats_grp = QGroupBox("DB 테이블 현황"); stats_lay = QVBoxLayout(stats_grp)
        self.tbl_db_stats = self._make_table(["테이블", "행 수", "DB"])
        stats_lay.addWidget(self.tbl_db_stats)
        btn_stats = QPushButton("DB 통계 갱신")
        btn_stats.clicked.connect(self._load_db_stats)
        stats_lay.addWidget(btn_stats); bottom.addWidget(stats_grp)
        bottom.setSizes([800, 400])
        layout.addWidget(bottom)
        return w

    # ============================================================
    #  TAB 4 – 매매내역
    # ============================================================
    def _build_trade_tab(self) -> QWidget:
        w = QWidget(); layout = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("에이전트:"))
        self.combo_trade_agent = QComboBox(); self.combo_trade_agent.addItem("전체", "all")
        top.addWidget(self.combo_trade_agent)
        top.addWidget(QLabel("기간(일):"))
        self.spin_trade_days = QSpinBox(); self.spin_trade_days.setRange(1, 365)
        self.spin_trade_days.setValue(30); top.addWidget(self.spin_trade_days)
        btn_load = QPushButton("조회"); btn_load.clicked.connect(self._load_trade_history)
        top.addWidget(btn_load); top.addStretch(); layout.addLayout(top)
        self.tbl_trades = self._make_table(
            ["ID", "에이전트", "날짜", "종목", "매수/매도", "가격", "수량", "수수료", "시뮬", "사유"])
        layout.addWidget(self.tbl_trades)
        return w

    # ============================================================
    #  TAB 5 – 로그
    # ============================================================
    def _build_log_tab(self) -> QWidget:
        w = QWidget(); layout = QVBoxLayout(w)
        self.txt_log = QTextEdit(); self.txt_log.setReadOnly(True)
        layout.addWidget(self.txt_log)
        btn_clear = QPushButton("로그 지우기"); btn_clear.clicked.connect(self.txt_log.clear)
        layout.addWidget(btn_clear)
        return w

    # ============================================================
    #  TAB 6 – 설정
    # ============================================================
    def _build_settings_tab(self) -> QWidget:
        w = QWidget(); layout = QVBoxLayout(w)
        db_grp = QGroupBox("Database 설정"); db_lay = QGridLayout(db_grp)
        self._cfg_labels = {}
        for name, row in [("host",0),("port",1),("db_stock",2),("db_agent",3),("db_candle",4),("pool_size",5)]:
            db_lay.addWidget(QLabel(name), row, 0)
            lbl = QLabel("-"); lbl.setStyleSheet("color: #00ff88;")
            db_lay.addWidget(lbl, row, 1); self._cfg_labels[f"db_{name}"] = lbl
        layout.addWidget(db_grp)
        gm_grp = QGroupBox("Gemini API 설정"); gm_lay = QGridLayout(gm_grp)
        for name, row in [("model",0),("max_rpm",1),("max_rpd",2),("max_tpm",3)]:
            gm_lay.addWidget(QLabel(name), row, 0)
            lbl = QLabel("-"); lbl.setStyleSheet("color: #ffaa00;")
            gm_lay.addWidget(lbl, row, 1); self._cfg_labels[f"gm_{name}"] = lbl
        layout.addWidget(gm_grp)
        sys_grp = QGroupBox("시스템 구성 (agent_trade.system_config)")
        sys_lay = QVBoxLayout(sys_grp)
        self.tbl_sys_config = self._make_table(["key", "value"])
        sys_lay.addWidget(self.tbl_sys_config); layout.addWidget(sys_grp)
        blay = QHBoxLayout()
        btn_health = QPushButton("Health Check"); btn_health.clicked.connect(self._run_health_check)
        blay.addWidget(btn_health)
        btn_reload = QPushButton("설정 새로고침"); btn_reload.clicked.connect(self._reload_config)
        blay.addWidget(btn_reload); blay.addStretch(); layout.addLayout(blay)
        layout.addStretch()
        return w

    # ============================================================
    #  Helpers
    # ============================================================
    def _make_table(self, headers):
        tbl = QTableWidget(0, len(headers))
        tbl.setHorizontalHeaderLabels(headers)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setDefaultSectionSize(28)
        tbl.verticalHeader().setVisible(False)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        return tbl

    def _fill_table(self, tbl, rows):
        tbl.setRowCount(0)
        for row_data in rows:
            r = tbl.rowCount(); tbl.insertRow(r)
            for c, val in enumerate(row_data):
                item = QTableWidgetItem(str(val) if val is not None else "")
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                tbl.setItem(r, c, item)

    def _log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.txt_log.append(f"[{ts}] {msg}")
        self._statusbar.showMessage(msg, 5000)

    def _run_bg(self, func, on_done=None, on_err=None):
        worker = WorkerThread(func)
        if on_done:
            worker.finished.connect(on_done)
        if on_err:
            worker.error.connect(on_err)
        else:
            worker.error.connect(lambda e: self._log(f"ERROR: {e}"))
        worker.finished.connect(lambda _: self._cleanup_worker(worker))
        self._workers.append(worker)
        worker.start()

    def _cleanup_worker(self, worker):
        if worker in self._workers:
            self._workers.remove(worker)

    def _enable_task_buttons(self):
        for btn in self._task_buttons.values():
            btn.setEnabled(True)
        if hasattr(self, 'btn_candle_range'):
            self.btn_candle_range.setEnabled(True)

    def _disable_task_buttons(self):
        for btn in self._task_buttons.values():
            btn.setEnabled(False)
        if hasattr(self, 'btn_candle_range'):
            self.btn_candle_range.setEnabled(False)

    # ============================================================
    #  진행률 업데이트 (스레드 안전)
    # ============================================================
    def _on_task_progress_raw(self, percent, message):
        QMetaObject.invokeMethod(
            self, "_apply_progress",
            Qt.ConnectionType.QueuedConnection,
            Q_ARG(int, int(percent)), Q_ARG(str, str(message)))

    @Slot(int, str)
    def _apply_progress(self, percent, message):
        self.progress_bar.setValue(min(percent, 100))
        self.lbl_task_detail.setText(message)

    def _on_task_done(self, task_id):
        self.progress_bar.setValue(100)
        self.lbl_task_status.setText(f"[{task_id}] 완료!")
        self.lbl_task_status.setStyleSheet("color: #2ecc71; font-size: 14px; font-weight: bold;")
        self.lbl_task_detail.setText("")
        self._log(f"태스크 [{task_id}] 완료")
        self._enable_task_buttons()
        if "b2" in task_id:
            QTimer.singleShot(500, self._check_candle_status)

    def _on_task_error(self, task_id, error):
        self.progress_bar.setValue(0)
        self.lbl_task_status.setText(f"[{task_id}] 실패!")
        self.lbl_task_status.setStyleSheet("color: #e74c3c; font-size: 14px; font-weight: bold;")
        self.lbl_task_detail.setText(str(error)[:200])
        self._log(f"태스크 [{task_id}] 실패: {error}")
        self._enable_task_buttons()

    # ============================================================
    #  Dashboard
    # ============================================================
    @Slot()
    def refresh_dashboard(self):
        if not self.db:
            return
        self._run_bg(self._fetch_dashboard, self._apply_dashboard)

    def _fetch_dashboard(self):
        data = {}
        try:
            data["summary"] = self.db.get_dashboard_summary()
        except Exception:
            data["summary"] = {}
        try:
            data["recent_trades"] = self.db.fetch_all(
                "SELECT t.trade_date, a.name, t.ticker, t.side, t.price, t.quantity, t.commission "
                "FROM agent_trade.agent_trades t JOIN agent_trade.agents a ON t.agent_id=a.agent_id "
                "ORDER BY t.id DESC LIMIT 20", db="agent_trade") or []
        except Exception:
            data["recent_trades"] = []
        try:
            data["ranking"] = self.db.fetch_all(
                "SELECT ts.ranking, a.name, ts.return_pct, ts.sharpe, ts.mdd, ts.win_rate, ts.total_score "
                "FROM agent_trade.tournament_scores ts JOIN agent_trade.agents a ON ts.agent_id=a.agent_id "
                "ORDER BY ts.week_start DESC, ts.ranking ASC LIMIT 20", db="agent_trade") or []
        except Exception:
            data["ranking"] = []
        try:
            data["positions"] = self.db.fetch_all(
                "SELECT a.name, p.ticker, p.quantity, p.avg_price, p.current_pnl "
                "FROM agent_trade.agent_positions p JOIN agent_trade.agents a ON p.agent_id=a.agent_id "
                "ORDER BY a.name", db="agent_trade") or []
        except Exception:
            data["positions"] = []
        return data

    @Slot(object)
    def _apply_dashboard(self, data):
        s = data.get("summary", {})
        self.card_agents.set_value(str(s.get("agent_count", 0)))
        cap = s.get("total_capital", 0)
        self.card_capital.set_value(f"{cap:,.0f}" if cap else "0")
        pnl = s.get("total_pnl", 0)
        self.card_pnl.set_value(f"{pnl:+,.0f}" if pnl else "0")
        self.card_pnl.set_color("#2ecc71" if (pnl or 0) >= 0 else "#e74c3c")
        self.card_positions.set_value(str(s.get("position_count", 0)))
        self.card_api.set_value(str(s.get("api_today", 0)))
        self.card_stocks.set_value(str(s.get("stock_count", 0)))
        self._fill_table(self.tbl_recent_trades,
                         [[str(c) for c in r] for r in data.get("recent_trades", [])])
        self._fill_table(self.tbl_ranking,
                         [[str(c) for c in r] for r in data.get("ranking", [])])
        self._fill_table(self.tbl_positions,
                         [[str(c) for c in r] for r in data.get("positions", [])])
        self._log("대시보드 갱신 완료")

    # ============================================================
    #  Agent tab – 로드 / 상세
    # ============================================================
    def _load_agents(self):
        if not self.db:
            return
        self._run_bg(
            lambda: self.db.fetch_all(
                "SELECT agent_id, name FROM agent_trade.agents ORDER BY agent_id",
                db="agent_trade") or [],
            self._apply_agents)

    @Slot(object)
    def _apply_agents(self, rows):
        self.combo_agent.clear()
        self.combo_trade_agent.clear()
        self.combo_trade_agent.addItem("전체", "all")
        for aid, name in rows:
            self.combo_agent.addItem(f"{name} (id={aid})", aid)
            self.combo_trade_agent.addItem(f"{name}", aid)

    def _on_agent_selected(self, idx):
        if idx < 0:
            return
        agent_id = self.combo_agent.currentData()
        if agent_id is None:
            return
        self._run_bg(lambda: self._fetch_agent_detail(agent_id),
                     self._apply_agent_detail)

    def _fetch_agent_detail(self, agent_id):
        d = {}
        try:
            d["info"] = self.db.fetch_dict(
                "SELECT * FROM agents WHERE agent_id=%s",
                (agent_id,), db="agent_trade")
        except Exception:
            d["info"] = {}
        try:
            d["episodic"] = self.db.fetch_all(
                "SELECT created_at, code, event_type, summary, score_impact "
                "FROM agent_memory_episodic WHERE agent_id=%s "
                "ORDER BY memory_id DESC LIMIT 50",
                (agent_id,), db="agent_trade") or []
        except Exception:
            d["episodic"] = []
        try:
            d["semantic"] = self.db.fetch_all(
                "SELECT pattern_name, description, hit_count, accuracy, last_code "
                "FROM agent_memory_semantic WHERE agent_id=%s "
                "ORDER BY accuracy DESC LIMIT 30",
                (agent_id,), db="agent_trade") or []
        except Exception:
            d["semantic"] = []
        try:
            d["positions"] = self.db.fetch_all(
                "SELECT code, quantity, avg_price, pnl_pct "
                "FROM agent_holdings WHERE agent_id=%s AND quantity>0",
                (agent_id,), db="agent_trade") or []
        except Exception:
            d["positions"] = []
        try:
            d["api"] = []
        except Exception:
            d["api"] = []
        return d

    @Slot(object)
    def _apply_agent_detail(self, d):
        info = d.get("info", {})
        if info:
            self.lbl_agent_info.setHtml(
                "<br>".join(f"<b>{k}:</b> {v}" for k, v in info.items()))
        self._fill_table(self.tbl_episodic,
                         [[str(c) for c in r] for r in d.get("episodic", [])])
        self._fill_table(self.tbl_semantic,
                         [[str(c) for c in r] for r in d.get("semantic", [])])
        self._fill_table(self.tbl_agent_pos,
                         [[str(c) for c in r] for r in d.get("positions", [])])
        self._fill_table(self.tbl_api_usage,
                         [[str(c) for c in r] for r in d.get("api", [])])

    def _toggle_agent_pause(self):
        agent_id = self.combo_agent.currentData()
        if agent_id is None:
            return
        self._run_bg(
            lambda: self.db.execute(
                "UPDATE agents SET status=IF(status='active','paused','active') "
                "WHERE agent_id=%s", (agent_id,), db="agent_trade"),
            lambda _: (self._log(f"에이전트 {agent_id} 상태 토글"),
                       self._on_agent_selected(self.combo_agent.currentIndex())))

    def _run_manual_analysis(self):
        agent_id = self.combo_agent.currentData()
        if agent_id is None:
            return
        self._log(f"에이전트 {agent_id} 수동 분석: 자동매매 제어의 '수동 스캔' 버튼을 이용하세요.")

    # ============================================================
    #  Data tab – 태스크 실행
    # ============================================================
    def _run_data_task(self, task_id):
        self._log(f"DataAgent 태스크 [{task_id}] 실행 중 …")
        self.progress_bar.setValue(0)
        self.lbl_task_status.setText(f"[{task_id}] 실행 중…")
        self.lbl_task_status.setStyleSheet("color: #ffaa00; font-size: 14px; font-weight: bold;")
        self.lbl_task_detail.setText("")
        self._disable_task_buttons()

        try:
            from data_agent.data_agent import DataAgent
            da = DataAgent(self.db)
            if hasattr(da, 'set_progress_callback'):
                da.set_progress_callback(self._on_task_progress_raw)

            task_map = {
                "a1": da.task_a1_update_sanctions,
                "a2": da.task_a2_sync_ticker_list,
                "b1": da.task_b1_update_market_cap,
                "b2": da.task_b2_update_daily_candles,
                "b3": da.task_b3_update_foreign_exhaustion_top,
                "c1": da.task_c1_recalc_sector_leader,
                "d1": da.task_d1_update_wics_sector,
                "d2": da.task_d2_update_free_float,
                "e1": da.task_e1_update_financial_statements,
                "f1": da.task_f1_update_fundamentals,
                "daily":   da.run_all_daily,
                "weekly":  da.run_all_weekly,
                "monthly": da.run_all_monthly,
            }
            func = task_map.get(task_id)
            if func:
                self._run_bg(func,
                             lambda _: self._on_task_done(task_id),
                             lambda e: self._on_task_error(task_id, e))
            else:
                self._log(f"알 수 없는 태스크: {task_id}")
                self._enable_task_buttons()
        except ImportError as e:
            self._log(f"DataAgent 임포트 실패: {e}")
            self._enable_task_buttons()

    # ============================================================
    #  일봉 기간 수집 – DB 현황 자동 조회
    # ============================================================
    def _check_candle_status(self):
        if not self.db:
            return
        self._run_bg(self._fetch_candle_status, self._apply_candle_status)

    def _fetch_candle_status(self):
        result = {}
        try:
            row = self.db.fetch_all(
                "SELECT MIN(date), MAX(date), COUNT(*), COUNT(DISTINCT date) "
                "FROM stock_info.daily_candles", db="stock_info")
            if row and row[0]:
                result["first_date"] = str(row[0][0])[:10] if row[0][0] else None
                result["last_date"]  = str(row[0][1])[:10] if row[0][1] else None
                result["total_rows"] = row[0][2]
                result["total_days"] = row[0][3]
        except Exception as e:
            result["error"] = str(e)

        today = datetime.date.today()
        wd = today.weekday()
        if wd == 5:
            today -= datetime.timedelta(days=1)
        elif wd == 6:
            today -= datetime.timedelta(days=2)
        result["latest_biz_date"] = today.strftime("%Y-%m-%d")

        if result.get("last_date"):
            try:
                last = datetime.datetime.strptime(result["last_date"], "%Y-%m-%d").date()
                gap = 0
                d = last + datetime.timedelta(days=1)
                while d <= today:
                    if d.weekday() < 5:
                        gap += 1
                    d += datetime.timedelta(days=1)
                result["gap_days"] = gap
                result["gap_start"] = (last + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
            except Exception:
                result["gap_days"] = 0
        return result

    @Slot(object)
    def _apply_candle_status(self, data):
        if "error" in data:
            self.lbl_candle_status.setText(f"조회 실패: {data['error']}")
            self.lbl_candle_status.setStyleSheet("color: #e74c3c;")
            return

        first = data.get("first_date", "없음")
        last  = data.get("last_date", "없음")
        total = data.get("total_rows", 0)
        days  = data.get("total_days", 0)
        gap   = data.get("gap_days", 0)

        txt = f"최초 {first}  |  최종 {last}  |  총 {total:,}건 ({days:,}거래일)  |  "
        if gap == 0:
            txt += "최신 상태"
            self.lbl_candle_status.setStyleSheet("color: #2ecc71; font-size: 13px;")
            self.lbl_candle_gap.setText("수집할 데이터 없음 (최신)")
            self.lbl_candle_gap.setStyleSheet("color: #2ecc71;")
        else:
            txt += f"미수집 {gap}영업일"
            self.lbl_candle_status.setStyleSheet("color: #ffaa00; font-size: 13px;")
            self.lbl_candle_gap.setText(f"미수집 {gap}영업일 → 수집 버튼 클릭")
            self.lbl_candle_gap.setStyleSheet("color: #ffaa00;")
        self.lbl_candle_status.setText(txt)

        # 날짜 자동 세팅
        if data.get("last_date") and gap > 0:
            gs = data.get("gap_start", "")
            if gs:
                p = gs.split("-")
                self.de_candle_start.setDate(QDate(int(p[0]), int(p[1]), int(p[2])))
        biz = data.get("latest_biz_date", "")
        if biz:
            p = biz.split("-")
            self.de_candle_end.setDate(QDate(int(p[0]), int(p[1]), int(p[2])))

    def _run_candle_range(self):
        start = self.de_candle_start.date().toString("yyyyMMdd")
        end   = self.de_candle_end.date().toString("yyyyMMdd")
        if start >= end:
            self._log("시작일이 종료일보다 같거나 큽니다.")
            return

        s = datetime.datetime.strptime(start, "%Y%m%d").date()
        e = datetime.datetime.strptime(end, "%Y%m%d").date()
        biz_count = sum(1 for i in range((e - s).days + 1)
                        if (s + datetime.timedelta(days=i)).weekday() < 5)

        self._log(f"일봉 기간 수집: {start} ~ {end} (약 {biz_count}영업일)")
        self.progress_bar.setValue(0)
        self.lbl_task_status.setText(f"[B-2] 기간 수집 {start}~{end} ({biz_count}일)")
        self.lbl_task_status.setStyleSheet("color: #ffaa00; font-size: 14px; font-weight: bold;")
        self._disable_task_buttons()

        try:
            from data_agent.data_agent import DataAgent
            da = DataAgent(self.db)
            if hasattr(da, 'set_progress_callback'):
                da.set_progress_callback(self._on_task_progress_raw)
            self._run_bg(
                lambda: da.task_b2_update_daily_candles(start_date=start, end_date=end),
                lambda _: self._on_task_done("b2-range"),
                lambda e: self._on_task_error("b2-range", e))
        except ImportError as e:
            self._log(f"DataAgent 임포트 실패: {e}")
            self._enable_task_buttons()

    # ============================================================
    #  Data tab – 검색 / DB통계
    # ============================================================
    def _search_stock(self):
        keyword = self.txt_search.text().strip()
        if not keyword and self.combo_sector.currentIndex() == 0:
            return
        self._run_bg(lambda: self._do_search(keyword),
                     lambda rows: self._fill_table(self.tbl_search_result, rows))

    def _do_search(self, keyword):
        conds, params = [], []
        if keyword:
            conds.append("(code LIKE %s OR name LIKE %s)")
            params += [f"%{keyword}%", f"%{keyword}%"]
        sector = self.combo_sector.currentText()
        if sector != "전체 섹터":
            conds.append("sector = %s")
            params.append(sector)
        where = " AND ".join(conds) if conds else "1=1"
        rows = self.db.fetch_all(
            f"SELECT code, name, market, sector, "
            f"ROUND(market_cap/100000000,0), per, pbr "
            f"FROM stock_information.stock_base_info WHERE {where} LIMIT 200",
            tuple(params), db="stock_information") or []
        return [[str(c) for c in r] for r in rows]

    def _load_db_stats(self):
        self._run_bg(self._fetch_db_stats,
                     lambda rows: self._fill_table(self.tbl_db_stats, rows))

    def _fetch_db_stats(self):
        result = []
        for db_name in ["stock_information", "stock_info", "agent_trade"]:
            try:
                tables = self.db.fetch_all(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema=%s",
                    (db_name,), db=db_name) or []
                for (tname,) in tables:
                    cnt = self.db.fetch_all(
                        f"SELECT COUNT(*) FROM `{db_name}`.`{tname}`",
                        db=db_name)
                    count_str = f"{cnt[0][0]:,}" if cnt and cnt[0] else "?"
                    result.append([tname, count_str, db_name])
            except Exception:
                pass
        return result

    # ============================================================
    #  Trade history / Settings
    # ============================================================
    def _load_trade_history(self):
        agent_id = self.combo_trade_agent.currentData()
        days = self.spin_trade_days.value()
        self._run_bg(lambda: self._fetch_trades(agent_id, days),
                     lambda rows: self._fill_table(self.tbl_trades, rows))

    def _fetch_trades(self, agent_id, days):
        sql = (
            "SELECT h.trade_id, a.name, h.ordered_at, h.code, h.action, "
            "h.price, h.quantity, h.fee, h.status, h.memo "
            "FROM agent_trade.trade_history h "
            "JOIN agent_trade.agents a ON h.agent_id=a.agent_id "
            "WHERE h.ordered_at >= DATE_SUB(CURDATE(), INTERVAL %s DAY) "
        )
        params = [days]
        if agent_id != "all":
            sql += "AND h.agent_id=%s "
            params.append(agent_id)
        sql += "ORDER BY h.trade_id DESC LIMIT 500"
        rows = self.db.fetch_all(sql, tuple(params), db="agent_trade") or []
        return [[str(c) for c in r] for r in rows]

    def _reload_config(self):
        if not self.db:
            return
        try:
            from db.db_manager import ConfigLoader
            cfg = ConfigLoader()
            for key in ["host", "port", "db_stock", "db_agent", "db_candle", "pool_size"]:
                lbl = self._cfg_labels.get(f"db_{key}")
                if lbl:
                    lbl.setText(str(cfg.get("database", key, fallback="-")))
            for key in ["model", "max_rpm", "max_rpd", "max_tpm"]:
                lbl = self._cfg_labels.get(f"gm_{key}")
                if lbl:
                    lbl.setText(str(cfg.get("gemini", key, fallback="-")))
        except Exception as e:
            self._log(f"설정 로드 실패: {e}")
        self._run_bg(
            lambda: self.db.fetch_all(
                "SELECT config_key, config_value FROM system_config",
                db="agent_trade") or [],
            lambda rows: self._fill_table(self.tbl_sys_config,
                                          [[str(c) for c in r] for r in rows]))
        self._log("설정 새로고침 완료")

    def _run_health_check(self):
        if not self.db:
            return
        self._run_bg(
            self.db.health_check,
            lambda res: QMessageBox.information(
                self, "Health Check",
                "\n".join(f"{k}: {v}" for k, v in res.items())
                if isinstance(res, dict) else str(res)),
            lambda e: QMessageBox.warning(self, "Health Check 실패", str(e)))


# ============================================================
#  Standalone launch
# ============================================================
def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(DARK_STYLE)
    db = None
    try:
        from db.db_manager import DBManager
        db = DBManager()
        print("[OK] DBManager 연결 성공")
    except Exception as e:
        print(f"[WARN] DB 연결 실패 – UI만 실행: {e}")
    win = MainWindow(db=db)
    win.show()
    if db:
        QTimer.singleShot(1000, win._load_agents)
        QTimer.singleShot(1200, win._reload_config)
        QTimer.singleShot(2000, win._check_candle_status)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
