"""APScheduler wiring.

A single BackgroundScheduler holds a CronTrigger per enabled feed. Every
FEED_REFRESH_INTERVAL_S, we re-fetch feeds from the API and reconcile the
job set: add new, update changed, remove disabled/deleted.

Job id convention: f"feed:{feed.id}".
"""

import logging
import threading
import time

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from feed_loader import BatchFeed, FeedLoader
from runner import FeedRunner

logger = logging.getLogger(__name__)


class FeedScheduler:
    def __init__(self, loader: FeedLoader, runner: FeedRunner, refresh_interval_s: int = 30) -> None:
        self._loader = loader
        self._runner = runner
        self._refresh_interval_s = refresh_interval_s
        self._scheduler = BackgroundScheduler()
        self._known: dict[str, str] = {}  # feed_id -> updated_at signature
        self._stop_event = threading.Event()
        self._reconcile_thread: threading.Thread | None = None

    def start(self) -> None:
        self._scheduler.start()
        # initial load + spin up reconcile loop
        self._reconcile()
        self._reconcile_thread = threading.Thread(target=self._reconcile_loop, name="feed-reconcile", daemon=True)
        self._reconcile_thread.start()
        logger.info("FeedScheduler started (refresh=%ds)", self._refresh_interval_s)

    def stop(self) -> None:
        self._stop_event.set()
        try:
            self._scheduler.shutdown(wait=False)
        except Exception:
            logger.warning("Error shutting down APScheduler", exc_info=True)

    def trigger_now(self, feed_id: str, triggered_by: str = "manual") -> str:
        """Submit an immediate run on the scheduler's executor.

        Always refreshes from the API first so the run uses the latest
        feed config — the operator may have just saved a change a few
        seconds before clicking Run Now, and the 30s reconcile cache
        would otherwise serve a stale snapshot.
        """
        self._loader.refresh()
        feed = self._loader.get(feed_id)
        if feed is None:
            raise ValueError(f"feed not found: {feed_id}")
        job = self._scheduler.add_job(
            self._runner.run, args=[feed, triggered_by], id=f"adhoc:{feed_id}:{int(time.time()*1000)}"
        )
        return job.id

    def request_cancel(self, feed_id: str) -> None:
        self._runner.request_cancel(feed_id)

    def scheduled_feed_ids(self) -> list[str]:
        return list(self._known.keys())

    # --------- reconcile loop ---------

    def _reconcile_loop(self) -> None:
        while not self._stop_event.wait(self._refresh_interval_s):
            try:
                self._reconcile()
            except Exception:
                logger.exception("Reconcile failed")

    def _reconcile(self) -> None:
        feeds = self._loader.refresh()
        seen: set[str] = set()
        for feed in feeds:
            if not feed.enabled:
                continue
            if feed.load_mode == "cdc" or not feed.schedule_cron:
                # cdc feeds are fed continuously by cdc-service; only the manual
                # "Seed now" run (trigger_now) goes through this runner.
                continue
            seen.add(feed.id)
            sig = f"{feed.schedule_cron}|{feed.updated_at or ''}"
            job_id = f"feed:{feed.id}"

            if self._known.get(feed.id) == sig:
                continue  # unchanged

            # New or changed -> remove existing then add
            try:
                self._scheduler.remove_job(job_id)
            except Exception:
                pass

            try:
                trigger = CronTrigger.from_crontab(feed.schedule_cron)
            except Exception:
                logger.exception("Invalid cron for feed=%s: %r -- skipping", feed.name, feed.schedule_cron)
                self._known.pop(feed.id, None)
                continue

            self._scheduler.add_job(
                self._runner.run,
                trigger=trigger,
                id=job_id,
                args=[feed, "schedule"],
                max_instances=1,
                coalesce=True,
                misfire_grace_time=60,
            )
            self._known[feed.id] = sig
            logger.info("Scheduled feed=%s cron=%r", feed.name, feed.schedule_cron)

        # Remove jobs whose feeds are gone or disabled
        for feed_id in list(self._known.keys()):
            if feed_id not in seen:
                try:
                    self._scheduler.remove_job(f"feed:{feed_id}")
                except Exception:
                    pass
                self._known.pop(feed_id, None)
                logger.info("Removed schedule for feed_id=%s (disabled or deleted)", feed_id)
