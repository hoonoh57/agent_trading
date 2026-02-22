# AGENT_TRADING

AI 기반 자동 주식 매매 시스템 (한국 주식시장)

## 구조

    agent_trading/
    +-- main.py                 # 진입점
    +-- config.ini.example      # 설정 템플릿
    +-- requirements.txt        # 의존성
    +-- db/
    |   +-- db_manager.py       # MySQL 연결 관리
    +-- data_agent/
    |   +-- data_agent.py       # 데이터 수집
    |   +-- data_scheduler.py   # 수집 스케줄러
    +-- trade_agent/
    |   +-- config_loader.py    # DB 기반 설정
    |   +-- analyzer.py         # 기술적/기본적 분석
    |   +-- strategy.py         # 매매 전략
    |   +-- decision.py         # 의사결정 + 리스크
    |   +-- broker_api.py       # 키움 REST API
    |   +-- order_manager.py    # 주문 관리
    |   +-- agent_loop.py       # 자동매매 루프
    +-- ui/
        +-- main_window.py      # PySide6 GUI

## 에이전트

| 이름 | 전략 | 설명 |
|------|------|------|
| Alpha | Momentum | 기술적 분석 100%, 단기 추세추종 |
| Beta | Value | 기술 40% + 기본적 60%, 중장기 가치투자 |
| Gamma | Composite | Alpha+Beta 평균, 양쪽 동의시만 매수 |

## 핵심 기능

- 자동 캘리브레이션: 매수 후보 수에 따라 buy_score_min 자동 조정
- DB 기반 설정: trade_config 테이블에서 모든 매매 파라미터 관리
- 에피소딕 메모리: 과거 매매 결과를 학습에 반영
- 리스크 관리: 종목당 최대 비중, 손절/익절, 일일 거래 제한

## 설치

    pip install -r requirements.txt
    cp config.ini.example config.ini   # 실제 값으로 수정
    python main.py

## 필요 환경

- Python 3.11+
- MySQL 8.0+
- 키움증권 모의매매 REST API
- PySide6

## 라이선스

Private
