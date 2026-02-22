# ============================================================
#  data_agent.py  –  데이터 관리 에이전트 (v1.0)
#  역할: stock_base_info / 섹터 / 외국인 / 제재플래그 / 재무제표
#        등 모든 기초 데이터를 수집·갱신하는 자율 관리 모듈
#  외부 의존: pykrx, requests, BeautifulSoup, pandas, mysql
#  내부 의존: db/db_manager.py (DBManager)
# ============================================================

import time
import re
import logging
from datetime import datetime, timedelta
from typing import Optional

import requests
import pandas as pd
from bs4 import BeautifulSoup
from pykrx import stock as krx

logger = logging.getLogger("DataAgent")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("[%(asctime)s][%(name)s] %(levelname)s  %(message)s"))
    logger.addHandler(_h)


# ─────────────────────────────────────────
#  상수 / WICS 중분류 코드
# ─────────────────────────────────────────
WICS_MC = {
    1010: "에너지", 1510: "소재", 2010: "자본재",
    2020: "상업서비스와공급품", 2030: "운송",
    2510: "자동차와부품", 2520: "내구소비재와의류",
    2530: "호텔,레스토랑,레저 등", 2550: "소매(유통)", 2560: "교육서비스",
    3010: "식품과기본식료품소매", 3020: "식품,음료,담배",
    3030: "가정용품과개인용품",
    3510: "건강관리장비와서비스", 3520: "제약과생물공학",
    4010: "은행", 4020: "증권", 4030: "다각화된금융",
    4040: "보험", 4050: "부동산",
    4510: "소프트웨어와서비스", 4520: "기술하드웨어와장비",
    4530: "반도체와반도체장비", 4535: "전자와전기제품",
    4540: "디스플레이",
    5010: "전기통신서비스", 5020: "미디어와엔터테인먼트",
    5510: "유틸리티",
}

# KIND 제재 페이지 (JSON endpoint)
KIND_BASE = "https://kind.krx.co.kr"
KIND_PAGES = {
    "invest_warning":   "/investwarn/investattentwarnrisky.do?method=investattentwarnriskyMainJSON",
    "management":       "/investwarn/managementissue.do?method=searchManagementIssueMainJSON",
    "trading_halt":     "/investwarn/tradinghaltissue.do?method=searchTradingHaltIssueMainJSON",
    "caution_alert":    "/investwarn/cautionalert.do?method=searchCautionAlertMainJSON",
    "overheated":       "/investwarn/overheated.do?method=searchOverheatedMainJSON",
}

# KRX data.krx.co.kr OTP 방식
KRX_OTP_URL  = "http://data.krx.co.kr/comm/fileDn/GenerateOTP/generate.cmd"
KRX_DOWN_URL = "http://data.krx.co.kr/comm/fileDn/download_csv/download.cmd"
KRX_HEADERS  = {"User-Agent": "Mozilla/5.0", "Referer": "http://data.krx.co.kr"}

# 요청 간 최소 대기(초) – 차단 방지
CRAWL_DELAY = 1.5


class DataAgent:
    """주식 기초 데이터를 수집·갱신하는 에이전트."""

    def __init__(self, db_manager, progress_callback=None):
        self.db = db_manager
        self._session = requests.Session()
        self._session.headers.update(KRX_HEADERS)
        # progress_callback(percent:int, message:str) 형태
        self._progress = progress_callback or (lambda p, m: None)

    def set_progress_callback(self, callback):
        """UI에서 나중에 콜백을 설정할 수 있도록"""
        self._progress = callback or (lambda p, m: None)


    # =============================================
    #  A-1  KIND 제재종목 갱신  (매일 06:00)
    # =============================================
    def task_a1_update_sanctions(self):
        """
        KIND 에서 관리종목 / 투자경고 / 매매정지 / 투자주의환기 / 단기과열 목록을
        크롤링하여 DB 플래그를 갱신한다.
        1) 모든 플래그를 0 으로 초기화
        2) 해당 종목에 1 설정
        3) is_restricted = OR(모든 제재 플래그)
        4) is_excluded 재계산
        """
        logger.info("[A-1] KIND 제재종목 갱신 시작")

        # ── 1) 플래그 초기화 ──
        flag_cols = [
            "is_trading_halt", "is_management", "is_caution_alert",
            "is_invest_warning", "is_invest_danger",
            "is_short_term_overheat", "is_restricted"
        ]
        set_clause = ", ".join(f"{c}=0" for c in flag_cols)
        self.db.execute(f"UPDATE stock_base_info SET {set_clause}", db="stock_information")
        logger.info("  플래그 초기화 완료")

        # ── 2) KIND 크롤링 → 플래그 설정 ──
        flag_map = {
            "management":     "is_management",
            "trading_halt":   "is_trading_halt",
            "invest_warning": "is_invest_warning",
            "caution_alert":  "is_caution_alert",
            "overheated":     "is_short_term_overheat",
        }

        for page_key, col_name in flag_map.items():
            codes = self._crawl_kind_page(page_key)
            if codes:
                placeholders = ",".join(["%s"] * len(codes))
                sql = f"UPDATE stock_base_info SET {col_name}=1 WHERE code IN ({placeholders})"
                self.db.execute(sql, codes, db="stock_information")
                logger.info(f"  {col_name}: {len(codes)}개 종목 설정")
            time.sleep(CRAWL_DELAY)

        # ── 3) is_restricted = OR ──
        or_expr = " OR ".join(
            f"{c}=1" for c in flag_cols if c not in ("is_restricted",)
        )
        self.db.execute(
            f"UPDATE stock_base_info SET is_restricted = CASE WHEN ({or_expr}) THEN 1 ELSE 0 END",
            db="stock_information"
        )

        # ── 4) is_excluded 재계산 ──
        self._recalc_excluded()
        logger.info("[A-1] KIND 제재종목 갱신 완료")

    def _crawl_kind_page(self, page_key: str) -> list:
        """KIND JSON 엔드포인트에서 종목코드 리스트 추출."""
        url = KIND_BASE + KIND_PAGES.get(page_key, "")
        try:
            resp = self._session.get(url, timeout=15)
            if resp.status_code != 200:
                logger.warning(f"  KIND {page_key} HTTP {resp.status_code}")
                return []
            data = resp.json()
            # KIND JSON 구조: 보통 'list' 키 내 [{...}, ...]
            items = data if isinstance(data, list) else data.get("list", data.get("block1", []))
            codes = []
            for item in items:
                raw = item.get("isu_cd", "") or item.get("ISU_CD", "") or item.get("shrt_isu_cd", "")
                code = raw.replace("KR", "").replace("A", "")[:6]
                if code and code.isdigit():
                    codes.append(code)
            return codes
        except Exception as e:
            logger.error(f"  KIND {page_key} 크롤링 실패: {e}")
            return []

    # =============================================
    #  A-2  신규/상폐 종목 확인  (매일 07:00)
    # =============================================
    def task_a2_sync_ticker_list(self):
        """
        pykrx 전체 티커 목록과 DB stock_base_info 비교
        - 신규: INSERT (기본값)
        - 상폐: is_excluded = 1
        """
        logger.info("[A-2] 신규/상폐 종목 동기화 시작")
        today_str = self._latest_biz_date()

        # pykrx 에서 KOSPI + KOSDAQ 전체 티커
        kospi  = set(krx.get_market_ticker_list(today_str, market="KOSPI"))
        kosdaq = set(krx.get_market_ticker_list(today_str, market="KOSDAQ"))
        all_tickers = kospi | kosdaq

        # DB 에 있는 티커
        rows = self.db.fetch_all(
            "SELECT code FROM stock_base_info", db="stock_information"
        )
        db_tickers = set(r[0] for r in rows)

        # ── 신규 종목 ──
        new_tickers = all_tickers - db_tickers
        if new_tickers:
            for code in new_tickers:
                name = krx.get_market_ticker_name(code)
                market = "KOSPI" if code in kospi else "KOSDAQ"
                self.db.execute(
                    """INSERT IGNORE INTO stock_base_info
                       (code, name, market, instrument_type, is_common_stock)
                       VALUES (%s, %s, %s, 'stock', 1)""", (code, name, market),
                    db="stock_information"
                )
                time.sleep(0.1)
            logger.info(f"  신규 {len(new_tickers)}개 INSERT: {list(new_tickers)[:10]}...")

        # ── 상폐 종목 ──
        delisted = db_tickers - all_tickers
        if delisted:
            placeholders = ",".join(["%s"] * len(delisted))
            self.db.execute(
                f"UPDATE stock_base_info SET is_excluded=1 WHERE code IN ({placeholders})",
                list(delisted),
                db="stock_information"
            )
            logger.info(f"  상폐 {len(delisted)}개 is_excluded=1")

        logger.info("[A-2] 신규/상폐 종목 동기화 완료")

    # =============================================
    #  B-1  시가총액 / 외국인 보유량 일괄 갱신  (매일 16:30)
    # =============================================
    def task_b1_update_market_cap(self):
        """
        pykrx.get_market_cap() → market_cap, listed_shares, volume, trade_value
        pykrx.get_exhaustion_rates_of_foreign_investment()
            → foreign_shares, foreign_limit_shares, foreign_ratio, foreign_limit_ratio
        """
        logger.info("[B-1] 시가총액·외국인 보유량 갱신 시작")
        self._progress(0, "[B-1] 시가총액 갱신 시작")
        date_str = self._latest_biz_date()

        # ── 시가총액 ──
        for mkt in ("KOSPI", "KOSDAQ"):
            try:
                df_cap = krx.get_market_cap(date_str, market=mkt)
            except Exception as e:
                logger.error(f"  get_market_cap({mkt}) 실패: {e}")
                continue

            if df_cap.empty:
                logger.warning(f"  get_market_cap({mkt}) 비어 있음 (날짜 확인)")
                continue

            for code, row in df_cap.iterrows():
                self.db.execute(
                    """UPDATE stock_base_info
                       SET market_cap=%s, listed_shares=%s
                       WHERE code=%s""", (
                        int(row.get("시가총액", 0)),
                        int(row.get("상장주식수", 0)),
                        code
                    ),
                    db="stock_information"
                )
            logger.info(f"  {mkt} 시가총액 {len(df_cap)}건 갱신")
            time.sleep(CRAWL_DELAY)

        # ── 외국인 보유 ──
        for mkt in ("KOSPI", "KOSDAQ"):
            try:
                df_for = krx.get_exhaustion_rates_of_foreign_investment(date_str, mkt)
            except Exception as e:
                logger.error(f"  외국인보유({mkt}) 실패: {e}")
                continue

            if df_for.empty:
                continue

            for code, row in df_for.iterrows():
                self.db.execute(
                    """UPDATE stock_base_info
                       SET foreign_limit_shares=%s,
                           foreign_shares=%s,
                           foreign_limit_ratio=%s,
                           foreign_ratio=%s
                       WHERE code=%s""", (
                        int(row.get("한도수량", 0)),
                        int(row.get("보유수량", 0)),
                        float(row.get("한도소진율", 0)),
                        float(row.get("지분율", 0)),
                        code
                    ),
                    db="stock_information"
                )
            logger.info(f"  {mkt} 외국인보유 {len(df_for)}건 갱신")
            time.sleep(CRAWL_DELAY)

        logger.info("[B-1] 시가총액·외국인 보유량 갱신 완료")

    # =============================================
    #  B-2  일봉(OHLCV) 갱신  (매일 16:50)
    # =============================================
    def task_b2_update_daily_candles(self, start_date: str = None, end_date: str = None):
        """
        일봉 OHLCV 수집.
        - start_date/end_date 미지정: 최근 영업일 1일만 수집
        - start_date/end_date 지정: 해당 기간 전체 수집 (보충용)
        - 형식: 'YYYYMMDD'
        """
        logger.info("[B-2] 일봉(OHLCV) 갱신 시작")

        if start_date and end_date:
            # ── 기간 수집 모드 ──
            self._collect_candles_range(start_date, end_date)
        else:
            # ── 당일 수집 모드 ──
            date_str = self._latest_biz_date()
            self._collect_candles_single(date_str)

        # is_short_history 재계산
        self._progress(95, "[B-2] is_short_history 재계산 중…")
        self.db.execute(
            """UPDATE stock_base_info sbi
               LEFT JOIN (
                   SELECT code, COUNT(*) AS cnt
                   FROM daily_candles
                   WHERE date >= DATE_SUB(CURDATE(), INTERVAL 2 YEAR)
                   GROUP BY code
               ) dc ON sbi.code = dc.code
               SET sbi.is_short_history = CASE
                   WHEN dc.cnt IS NULL OR dc.cnt < 250 THEN 1 ELSE 0 END""",
            db="stock_info"
        )
        self._progress(100, "[B-2] 완료")
        logger.info("[B-2] 일봉(OHLCV) 갱신 완료")

    def _collect_candles_single(self, date_str: str):
        """1일치 전종목 OHLCV 수집"""
        self._progress(0, f"[B-2] {date_str} 일봉 수집 시작")

        markets = ["KOSPI", "KOSDAQ"]
        for mi, mkt in enumerate(markets):
            base_pct = mi * 45
            self._progress(base_pct, f"[B-2] {mkt} OHLCV 조회 중…")

            try:
                df = krx.get_market_ohlcv(date_str, market=mkt)
            except Exception as e:
                logger.error(f"  OHLCV({mkt}) 실패: {e}")
                continue

            if df.empty:
                continue

            rows = []
            total = len(df)
            for idx, (code, r) in enumerate(df.iterrows()):
                rows.append((
                    date_str, code,
                    int(r.get("시가", 0)), int(r.get("고가", 0)),
                    int(r.get("저가", 0)), int(r.get("종가", 0)),
                    int(r.get("거래량", 0)),
                    int(r.get("거래대금", 0)) if "거래대금" in r.index else 0,
                    float(r.get("등락률", 0)) if "등락률" in r.index else 0.0,
                ))
                if idx % 300 == 0:
                    pct = base_pct + int((idx / total) * 40)
                    self._progress(pct, f"[B-2] {mkt} {idx}/{total}")

            if rows:
                self._progress(base_pct + 40, f"[B-2] {mkt} DB 저장 중… ({len(rows)}건)")
                self.db.execute_many(
                    """INSERT INTO daily_candles
                       (date, code, open, high, low, close, volume, tramount, change_pct)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE
                         open=VALUES(open), high=VALUES(high), low=VALUES(low),
                         close=VALUES(close), volume=VALUES(volume),
                         tramount=VALUES(tramount), change_pct=VALUES(change_pct)""",
                    rows,
                    db="stock_info"
                )
            logger.info(f"  {date_str} {mkt} OHLCV {len(rows)}건 UPSERT")
            time.sleep(CRAWL_DELAY)

    def _collect_candles_range(self, start_date: str, end_date: str):
        """기간 지정 전종목 OHLCV 수집 (날짜별 순회)"""
        from datetime import datetime, timedelta

        start = datetime.strptime(start_date, "%Y%m%d")
        end = datetime.strptime(end_date, "%Y%m%d")
        total_days = (end - start).days + 1

        # 영업일만 필터 (주말 제외)
        biz_days = []
        d = start
        while d <= end:
            if d.weekday() < 5:  # 월~금
                biz_days.append(d.strftime("%Y%m%d"))
            d += timedelta(days=1)

        if not biz_days:
            logger.warning("[B-2] 기간 내 영업일 없음")
            return

        logger.info(f"[B-2] 기간 수집: {start_date} ~ {end_date} ({len(biz_days)}일)")
        self._progress(0, f"[B-2] {len(biz_days)}일 수집 시작")

        for di, date_str in enumerate(biz_days):
            pct = int((di / len(biz_days)) * 90)
            self._progress(pct, f"[B-2] {date_str} ({di+1}/{len(biz_days)})")

            for mkt in ("KOSPI", "KOSDAQ"):
                try:
                    df = krx.get_market_ohlcv(date_str, market=mkt)
                except Exception as e:
                    logger.warning(f"  {date_str} {mkt} 실패: {e}")
                    continue

                if df.empty:
                    continue

                rows = []
                for code, r in df.iterrows():
                    rows.append((
                        date_str, code,
                        int(r.get("시가", 0)), int(r.get("고가", 0)),
                        int(r.get("저가", 0)), int(r.get("종가", 0)),
                        int(r.get("거래량", 0)),
                        int(r.get("거래대금", 0)) if "거래대금" in r.index else 0,
                        float(r.get("등락률", 0)) if "등락률" in r.index else 0.0,
                    ))

                if rows:
                    self.db.execute_many(
                        """INSERT INTO daily_candles
                           (date, code, open, high, low, close, volume, tramount, change_pct)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE
                             open=VALUES(open), high=VALUES(high), low=VALUES(low),
                             close=VALUES(close), volume=VALUES(volume),
                             tramount=VALUES(tramount), change_pct=VALUES(change_pct)""",
                        rows,
                        db="stock_info"
                    )

                time.sleep(0.5)  # KRX 차단 방지

            logger.info(f"  {date_str} 수집 완료")
            time.sleep(CRAWL_DELAY)

    # =============================================
    #  B-3  외국인 한도소진율 상위 300 갱신  (매일 17:10)
    # =============================================
    # =============================================
    #  B-3  외국인 한도소진율 상위 300 갱신  (매일 17:10)
    # =============================================
    def task_b3_update_foreign_exhaustion_top(self):
        logger.info("[B-3] 외국인 한도소진율 상위 300 갱신 시작")
        date_str = self._latest_biz_date()

        frames = []
        for mkt in ("KOSPI", "KOSDAQ"):
            try:
                df = krx.get_exhaustion_rates_of_foreign_investment(date_str, mkt)
                if not df.empty:
                    df = df.copy()
                    df["market"] = mkt
                    frames.append(df)
            except Exception as e:
                logger.error(f"  B-3 {mkt} 실패: {e}")
            time.sleep(CRAWL_DELAY)

        if not frames:
            logger.warning("[B-3] 데이터 없음")
            return

        df_all = pd.concat(frames)

        # 한도소진율 컬럼 찾기
        exh_col = None
        for candidate in ["한도소진율", "소진율", "지분율"]:
            if candidate in df_all.columns:
                exh_col = candidate
                break
        if exh_col is None:
            exh_col = df_all.columns[-2]  # market 직전 컬럼
            logger.warning(f"  소진율 컬럼 자동 선택: {exh_col}")

        # 숫자 변환 후 정렬로 Top-300 (nlargest 호환 문제 회피)
        df_all[exh_col] = pd.to_numeric(df_all[exh_col], errors="coerce")
        df_all = df_all.dropna(subset=[exh_col])
        df_top = df_all.sort_values(exh_col, ascending=False).head(300)

        # 한도수량/보유수량 컬럼 찾기
        limit_col = None
        for c in ["한도수량", "LimitShares"]:
            if c in df_top.columns:
                limit_col = c
                break

        held_col = None
        for c in ["보유수량", "HeldShares", "보유량"]:
            if c in df_top.columns:
                held_col = c
                break

        # UPSERT
        count = 0
        for code, row in df_top.iterrows():
            self.db.execute(
                """INSERT INTO foreign_exhaustion_top
                   (trade_date, code, market, limit_shares, held_shares, exhaustion_rate)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON DUPLICATE KEY UPDATE
                     limit_shares=VALUES(limit_shares),
                     held_shares=VALUES(held_shares),
                     exhaustion_rate=VALUES(exhaustion_rate)""",
                (
                    date_str, code, row.get("market", ""),
                    int(row[limit_col]) if limit_col and pd.notna(row.get(limit_col)) else 0,
                    int(row[held_col]) if held_col and pd.notna(row.get(held_col)) else 0,
                    float(row[exh_col]),
                ),
                db="stock_information"
            )
            count += 1
        logger.info(f"[B-3] 상위 {count}건 갱신 완료")

    # =============================================
    #  C-1  섹터 리더 재계산  (매일 17:30)
    # =============================================
    def task_c1_recalc_sector_leader(self):
        """
        각 sector 내 시가총액 1위 종목을 sector_role='LEADER' 로 설정.
        나머지는 NULL 또는 기존 유지.
        """
        logger.info("[C-1] 섹터 리더 재계산 시작")
        # 기존 리더 초기화
        self.db.execute(
            "UPDATE stock_base_info SET sector_role=NULL WHERE sector_role='LEADER'",
            db="stock_information"
        )
        # 섹터별 시가총액 1위
        self.db.execute(
            """UPDATE stock_base_info sbi
               INNER JOIN (
                   SELECT sector, code
                   FROM (
                       SELECT sector, code, market_cap,
                              ROW_NUMBER() OVER (PARTITION BY sector ORDER BY market_cap DESC) AS rn
                       FROM stock_base_info
                       WHERE sector IS NOT NULL AND is_excluded=0
                   ) ranked WHERE rn=1
               ) leader ON sbi.code = leader.code
               SET sbi.sector_role = 'LEADER'""",
            db="stock_information"
        )
        logger.info("[C-1] 섹터 리더 재계산 완료")

    # =============================================
    #  D-1  WICS 섹터 전체 갱신  (토요일 09:00)
    # =============================================
    def task_d1_update_wics_sector(self):
        """
        wiseindex.com GetIndexComponets API 에서
        WICS 중분류 섹터 → stock_base_info.sector 갱신.
        """
        logger.info("[D-1] WICS 섹터 전체 갱신 시작")
        date_str = self._latest_biz_date()
        total_updated = 0

        for wics_code, sector_name in WICS_MC.items():
            url = (
                f"http://www.wiseindex.com/Index/GetIndexComponets"
                f"?ceil_yn=0&dt={date_str}&sec_cd=G{wics_code}"
            )
            try:
                resp = self._session.get(url, timeout=15)
                if resp.status_code != 200:
                    logger.warning(f"  WICS {wics_code} HTTP {resp.status_code}")
                    continue

                data = resp.json()
                items = data.get("list", data) if isinstance(data, dict) else data

                for item in items:
                    code = item.get("CMP_CD", "")
                    sec_large = item.get("SEC_NM_KOR", "")  # 대분류
                    sec_mid = item.get("IDX_NM_KOR", "")     # 중분류 (WICS xxxx)
                    if sec_mid and len(sec_mid) > 5:
                        sec_mid = sec_mid[5:]  # "WICS 반도체와반도체장비" → "반도체와반도체장비"

                    if code:
                        self.db.execute(
                            """UPDATE stock_base_info
                               SET sector=%s, sector_large=%s
                               WHERE code=%s""", (sec_mid or sector_name, sec_large, code),
                            db="stock_information"
                        )
                        total_updated += 1

            except Exception as e:
                logger.error(f"  WICS {wics_code} 크롤링 실패: {e}")

            time.sleep(CRAWL_DELAY)

        logger.info(f"[D-1] WICS 섹터 {total_updated}건 갱신 완료")

    # =============================================
    #  D-2  유통비율(free-float) 갱신  (토요일 10:00)
    # =============================================
    def task_d2_update_free_float(self):
        """
        외국인 보유 + 5% 이상 대주주 지분 등을 근사적으로 계산하거나
        FnGuide 크롤링으로 유통비율 업데이트.
        여기서는 간이 방식: (상장주식수 - 외국인한도수량) / 상장주식수
        실제로는 FnGuide/DART 에서 대주주 지분을 빼야 정확함.
        """
        logger.info("[D-2] 유통비율 갱신 시작")
        self.db.execute(
            """UPDATE stock_base_info
               SET free_float_ratio = CASE
                   WHEN listed_shares > 0
                   THEN ROUND(
                       (listed_shares - COALESCE(foreign_limit_shares,0)) * 100.0
                       / listed_shares, 2
                   )
                   ELSE NULL END
               WHERE is_excluded=0""",
            db="stock_information"
        )
        logger.info("[D-2] 유통비율 갱신 완료")

    # =============================================
    #  E-1  FnGuide 재무제표 갱신  (월초, 상위 200 종목)
    # =============================================
    def task_e1_update_financial_statements(self, top_n: int = 200):
        """
        comp.fnguide.com 에서 재무제표(포괄손익/재무상태/현금흐름) 크롤링.
        시가총액 상위 top_n 종목 대상.
        """
        logger.info(f"[E-1] FnGuide 재무제표 갱신 시작 (상위 {top_n})")

        # 시가총액 상위 종목 조회
        rows = self.db.fetch_all(
            f"""SELECT code FROM stock_base_info
                WHERE is_excluded=0 AND market_cap > 0
                ORDER BY market_cap DESC
                LIMIT {top_n}""",
            db="stock_information"
        )
        tickers = [r[0] for r in rows]

        error_list = []
        success_count = 0

        for ticker in tickers:
            try:
                fs_data = self._crawl_fnguide_fs(ticker)
                if fs_data is not None and not fs_data.empty:
                    self._save_financial_data(ticker, fs_data)
                    success_count += 1
            except Exception as e:
                logger.warning(f"  {ticker} 재무제표 실패: {e}")
                error_list.append(ticker)

            time.sleep(2)  # FnGuide 요청 제한

        logger.info(
            f"[E-1] 재무제표 갱신 완료: 성공 {success_count}, 실패 {len(error_list)}"
        )
        if error_list:
            logger.info(f"  실패 종목: {error_list[:20]}...")

    def _crawl_fnguide_fs(self, ticker: str) -> Optional[pd.DataFrame]:
        """FnGuide 에서 연간 + 분기 재무제표를 크롤링하여 long-form DataFrame 반환."""
        url = f"http://comp.fnguide.com/SVO2/ASP/SVD_Finance.asp?pGB=1&gicode=A{ticker}"

        try:
            data = pd.read_html(url, displayed_only=False)
        except Exception:
            return None

        if len(data) < 6:
            return None

        # ── 결산월 추출 ──
        try:
            page = requests.get(url, timeout=10)
            soup = BeautifulSoup(page.content, "html.parser")
            fiscal_els = soup.select("div.corp_group1 > h2")
            fiscal_month = re.findall(r"[0-9]+", fiscal_els[1].text) if len(fiscal_els) >= 2 else []
        except Exception:
            fiscal_month = []

        # ── 연간 재무제표 ──
        data_y = pd.concat([
            data[0].iloc[:, ~data[0].columns.str.contains("전년동기")],
            data[2],
            data[4],
        ])
        data_y = data_y.rename(columns={data_y.columns[0]: "계정"})

        if fiscal_month:
            data_y = data_y.loc[
                :, (data_y.columns == "계정") |
                   (data_y.columns.str[-2:].isin(fiscal_month))
            ]

        data_y_clean = self._clean_fs(data_y, ticker, "y")

        # ── 분기 재무제표 ──
        data_q = pd.concat([
            data[1].iloc[:, ~data[1].columns.str.contains("전년동기")],
            data[3],
            data[5],
        ])
        data_q = data_q.rename(columns={data_q.columns[0]: "계정"})
        data_q_clean = self._clean_fs(data_q, ticker, "q")

        return pd.concat([data_y_clean, data_q_clean], ignore_index=True)

    @staticmethod
    def _clean_fs(df: pd.DataFrame, ticker: str, frequency: str) -> pd.DataFrame:
        """재무제표 DataFrame 을 long-form 으로 변환·클렌징."""
        # 모든 값이 NaN 인 행 제거
        value_cols = [c for c in df.columns if c != "계정"]
        df = df[~df[value_cols].isna().all(axis=1)]
        # 중복 계정명 제거
        df = df.drop_duplicates(["계정"], keep="first")
        # melt
        df = pd.melt(df, id_vars="계정", var_name="기준일", value_name="값")
        df = df[df["값"].notna()]
        # 계정명 정리
        df["계정"] = df["계정"].str.replace("계산에 참여한 계정 펼치기", "", regex=False)
        # 날짜 변환
        try:
            df["기준일"] = pd.to_datetime(df["기준일"], format="%Y/%m") + pd.tseries.offsets.MonthEnd()
        except Exception:
            df["기준일"] = pd.to_datetime(df["기준일"], errors="coerce") + pd.tseries.offsets.MonthEnd()
        df["종목코드"] = ticker
        df["공시구분"] = frequency
        return df

    def _save_financial_data(self, ticker: str, df: pd.DataFrame):
        """재무제표 데이터를 DB 에 UPSERT."""
        rows = df[["계정", "기준일", "값", "종목코드", "공시구분"]].values.tolist()
        if not rows:
            return
        self.db.execute_many(
            """INSERT INTO financial_statements
               (account, base_date, value, code, frequency)
               VALUES (%s,%s,%s,%s,%s)
               ON DUPLICATE KEY UPDATE value=VALUES(value)""",
            rows,
            db="stock_information"
        )

    # =============================================
    #  F-1  PER / PBR / 배당 갱신  (매일 17:20, B-1 이후)
    # =============================================
    def task_f1_update_fundamentals(self):
        """
        pykrx.get_market_fundamental_by_ticker() →
        PER, PBR, EPS, BPS, DIV, DPS
        """
        logger.info("[F-1] PER/PBR/배당 갱신 시작")
        date_str = self._latest_biz_date()

        for mkt in ("KOSPI", "KOSDAQ"):
            try:
                df = krx.get_market_fundamental(date_str, market=mkt)
            except Exception as e:
                logger.error(f"  Fundamental({mkt}) 실패: {e}")
                continue

            if df.empty:
                continue

            for code, row in df.iterrows():
                self.db.execute(
                    """UPDATE stock_base_info
                       SET per=%s, pbr=%s, eps=%s, bps=%s, div_yield=%s, dps=%s
                       WHERE code=%s""", (
                        float(row.get("PER", 0)),
                        float(row.get("PBR", 0)),
                        float(row.get("EPS", 0)),
                        float(row.get("BPS", 0)),
                        float(row.get("DIV", 0)),
                        float(row.get("DPS", 0)),
                        code,
                    ),
                    db="stock_information"
                )
            logger.info(f"  {mkt} Fundamental {len(df)}건 갱신")
            time.sleep(CRAWL_DELAY)

        logger.info("[F-1] PER/PBR/배당 갱신 완료")

    # =============================================
    #  유틸리티
    # =============================================
    def _recalc_excluded(self):
        """is_excluded 종합 재계산: 제재 OR 상폐 OR 비보통주 등."""
        self.db.execute(
            """UPDATE stock_base_info
               SET is_excluded = CASE
                   WHEN is_restricted=1
                     OR is_liquidation=1
                     OR is_common_stock=0
                     OR is_short_history=1
                   THEN 1 ELSE 0 END""",
            db="stock_information"
        )

    @staticmethod
    def _latest_biz_date() -> str:
        """가장 최근 영업일을 YYYYMMDD 문자열로 반환."""
        now = datetime.now()
        # 주말이면 금요일로
        if now.weekday() == 5:  # 토
            d = now - timedelta(days=1)
        elif now.weekday() == 6:  # 일
            d = now - timedelta(days=2)
        else:
            # 장 마감 전이면 전일
            if now.hour < 16:
                d = now - timedelta(days=1)
                if d.weekday() == 5:
                    d -= timedelta(days=1)
                elif d.weekday() == 6:
                    d -= timedelta(days=2)
            else:
                d = now
        return d.strftime("%Y%m%d")

    # =============================================
    #  통합 실행 (수동 / 테스트용)
    # =============================================
    def run_all_daily(self):
        """하루 전체 작업을 순차 실행 (스케줄러 없이 수동 테스트용)."""
        logger.info("=" * 60)
        logger.info("  데이터 관리 에이전트 – 일일 전체 실행")
        logger.info("=" * 60)
        self.task_a1_update_sanctions()
        self.task_a2_sync_ticker_list()
        self.task_b1_update_market_cap()
        self.task_b2_update_daily_candles()
        self.task_b3_update_foreign_exhaustion_top()
        self.task_f1_update_fundamentals()
        self.task_c1_recalc_sector_leader()
        logger.info("일일 작업 완료")

    def run_all_weekly(self):
        """주간 작업 (토요일)."""
        logger.info("=" * 60)
        logger.info("  데이터 관리 에이전트 – 주간 전체 실행")
        logger.info("=" * 60)
        self.task_d1_update_wics_sector()
        self.task_d2_update_free_float()
        logger.info("주간 작업 완료")

    def run_all_monthly(self):
        """월간 작업 (월초)."""
        logger.info("=" * 60)
        logger.info("  데이터 관리 에이전트 – 월간 전체 실행")
        logger.info("=" * 60)
        self.task_e1_update_financial_statements(top_n=200)
        logger.info("월간 작업 완료")