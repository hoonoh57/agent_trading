# ──────────────────────────────────────────────
# data_agent/data_scheduler.py – DataScheduler (v2.1)
# ──────────────────────────────────────────────
import logging

logger = logging.getLogger("DataScheduler")

try:
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger
    HAS_APSCHEDULER = True
except ImportError:
    HAS_APSCHEDULER = False
    logger.warning("apscheduler 미설치 – pip install apscheduler")


class DataScheduler:
    """DataAgent 태스크를 정해진 시간에 자동 실행"""

    def __init__(self, data_agent):
        self.da = data_agent
        self._scheduler = None

        if not HAS_APSCHEDULER:
            logger.error("apscheduler가 없어 스케줄러를 시작할 수 없습니다.")
            return

        self._scheduler = BackgroundScheduler(timezone="Asia/Seoul")

        # ── 일일 (월~금) ──
        daily_tasks = [
            ("a1", "06:00", self.da.task_a1_update_sanctions),
            ("a2", "06:05", self.da.task_a2_sync_ticker_list),
            ("b1", "16:10", self.da.task_b1_update_market_cap),
            ("b2", "16:20", self.da.task_b2_update_daily_candles),
            ("b3", "16:40", self.da.task_b3_update_foreign_exhaustion_top),
            ("c1", "17:00", self.da.task_c1_recalc_sector_leader),
            ("f1", "17:10", self.da.task_f1_update_fundamentals),
        ]
        for job_id, time_str, func in daily_tasks:
            h, m = time_str.split(":")
            self._scheduler.add_job(
                func, CronTrigger(day_of_week="mon-fri", hour=int(h), minute=int(m)),
                id=job_id, name=job_id, replace_existing=True,
                misfire_grace_time=300
            )

        # ── 주간 (토요일) ──
        weekly_tasks = [
            ("d1", "09:00", self.da.task_d1_update_wics_sector),
            ("d2", "09:30", self.da.task_d2_update_free_float),
        ]
        for job_id, time_str, func in weekly_tasks:
            h, m = time_str.split(":")
            self._scheduler.add_job(
                func, CronTrigger(day_of_week="sat", hour=int(h), minute=int(m)),
                id=job_id, name=job_id, replace_existing=True,
                misfire_grace_time=600
            )

        # ── 월간 (매월 1일) ──
        self._scheduler.add_job(
            self.da.task_e1_update_financial_statements,
            CronTrigger(day=1, hour=7, minute=0),
            id="e1", name="e1", replace_existing=True,
            misfire_grace_time=3600
        )

        logger.info(f"DataScheduler 초기화 완료 – 등록 작업 {len(self._scheduler.get_jobs())}개")

    def start(self):
        if self._scheduler and not self._scheduler.running:
            self._scheduler.start()
            logger.info("DataScheduler 시작됨")

    def stop(self):
        if self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("DataScheduler 종료됨")

    def print_schedule(self):
        if self._scheduler:
            self._scheduler.print_jobs()

    def run_now(self, job_id: str):
        """특정 작업을 즉시 실행"""
        if self._scheduler:
            job = self._scheduler.get_job(job_id)
            if job:
                job.func()
                logger.info(f"작업 [{job_id}] 즉시 실행 완료")
            else:
                logger.warning(f"작업 [{job_id}]를 찾을 수 없습니다")