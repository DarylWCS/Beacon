"""CLI orchestrator: replay WMS table exports as business events to Redis.

Run from the simulate/ directory:
    python main.py --mapping config/mapping.yaml --exports ./data
"""
import argparse
import logging
import os
import time
from datetime import datetime, timezone

import redis

from builder import build_event
from emitter import Emitter
from mapping import SimMapping, load_mapping
from pacer import compute_delays, order_events
from readers import read_rows
from timeshift import compute_shift

logger = logging.getLogger(__name__)


def build_all_events(mapping: SimMapping, exports_dir: str, limit: int | None = None) -> list[dict]:
    events: list[dict] = []
    for tm in mapping.tables:
        path = os.path.join(exports_dir, tm.file)
        if not os.path.exists(path):
            logger.warning("[%s] export file not found, skipping: %s", tm.name, path)
            continue
        rows = read_rows(path)
        built = 0
        row_count = 0
        for row in rows:
            row_count += 1
            ev = build_event(row, tm)
            if ev is not None:
                events.append(ev)
                built += 1
                if limit is not None and len(events) >= limit:
                    logger.info("[%s] reached limit %d", tm.name, limit)
                    return events
        logger.info("[%s] %d rows read, %d filtered, %d events built", tm.name, row_count, row_count - built, built)
    return events


def run(args, redis_client, now: datetime) -> int:
    mapping = load_mapping(args.mapping)
    events = build_all_events(mapping, args.exports, args.limit)
    if not events:
        logger.warning("No events built; nothing to emit.")
        return 0

    events = order_events(events)

    if args.shift_to_now:
        delta = compute_shift([e["timestamp"] for e in events], now)
        for e in events:
            e["timestamp"] = e["timestamp"] + delta
        logger.info("Shift-to-now applied: delta=%s", delta)

    delays = compute_delays(events, args.mode, args.speed)
    emitter = Emitter(redis_client, args.stream, dry_run=args.dry_run)

    lo = events[0]["timestamp"]
    hi = events[-1]["timestamp"]
    logger.info("Emitting %d events (mode=%s speed=%s) range %s .. %s%s",
                len(events), args.mode, args.speed, lo, hi,
                " [DRY RUN]" if args.dry_run else "")

    for delay, event in zip(delays, events):
        if delay > 0 and not args.dry_run:
            time.sleep(delay)
        emitter.emit(event)

    logger.info("Done. Emitted %d events to %s.", emitter.count, args.stream)
    return emitter.count


def main():
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)-8s [%(name)s] %(message)s")
    parser = argparse.ArgumentParser(description="Replay WMS table exports as business events to Redis.")
    parser.add_argument("--mapping", required=True, help="Path to mapping YAML")
    parser.add_argument("--exports", default=".", help="Directory containing export files")
    parser.add_argument("--mode", choices=["bulk", "paced"], default="bulk")
    parser.add_argument("--speed", type=float, default=1.0, help="Acceleration factor in paced mode")
    parser.add_argument("--shift-to-now", action="store_true", dest="shift_to_now",
                        help="Shift timestamps so the latest event lands at ~now")
    parser.add_argument("--redis", default="redis://localhost:6379", help="Redis URL")
    parser.add_argument("--stream", default="ct.events", help="Target stream")
    parser.add_argument("--limit", type=int, default=None, help="Cap total events")
    parser.add_argument("--dry-run", action="store_true", dest="dry_run",
                        help="Build and count only; do not write to Redis")
    args = parser.parse_args()

    client = redis.from_url(args.redis, decode_responses=True)
    now = datetime.now(timezone.utc)
    run(args, client, now)


if __name__ == "__main__":
    main()
