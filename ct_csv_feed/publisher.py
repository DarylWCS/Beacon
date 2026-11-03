"""Turn diff Changes into ct.replica entries and publish them, with backpressure.

The envelope is exactly the one the CDC poller writes (ct_csnx/poll.py:build_replica_message)
and the replica writers parse (ct_replica_writer/message.py:decode). Keeping it identical
is the whole trick: the writers apply the feed's column mapping, create the tables,
stamp the tenant, collapse per key and maintain both views without knowing a CSV was
involved.

    {"feed_id", "schema", "table", "op", "commitseq", "intentseq",
     "commit_ts", "captured_at", "row": {<SOURCE_COL>: value}}

`row` carries *source* column names, because the writers do the mapping. For a D it is
the last image the CSV supplied, which is what the baseline holds.
"""

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Iterator

from diff import Change
from sequence import load_commitseq, to_hex

logger = logging.getLogger(__name__)


def iso_z(dt: datetime) -> str:
    """UTC ISO-8601 with a Z suffix -- the form the poller emits and message._parse_ts
    accepts."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class LoadStamp:
    """The three timestamps/sequences every row of one load shares.

    commit_ts is the snapshot's *business* date, not the load time: <t>_raw partitions
    and expires by toYYYYMM(_commit_ts), so using the load time would pile every night's
    delta into the current month and age history out wrongly. captured_at stays the load
    time, which keeps captured_at - commit_ts meaningful as delivery lag, exactly as it
    is for DB2.
    """
    commitseq: int
    commit_ts: datetime
    captured_at: datetime

    @classmethod
    def for_load(cls, business_date: datetime, load_time: datetime | None = None,
                 final: bool = False) -> "LoadStamp":
        load_time = load_time or datetime.now(timezone.utc)
        return cls(
            commitseq=load_commitseq(load_time, final=final),
            commit_ts=business_date,
            captured_at=load_time,
        )


def build_message(
    feed_id: str,
    source_schema: str,
    source_table: str,
    change: Change,
    ordinal: int,
    stamp: LoadStamp,
) -> dict:
    """One ct.replica entry for one changed row.

    `ordinal` becomes intentseq: within a load the commitseq is constant, so the ordinal
    is what orders rows inside it -- the same role IBMSNAP_INTENTSEQ plays inside a DB2
    transaction.
    """
    return {
        "feed_id": feed_id,
        "schema": source_schema,
        "table": source_table,
        "op": change.op,
        "commitseq": to_hex(stamp.commitseq),
        "intentseq": to_hex(ordinal),
        "commit_ts": iso_z(stamp.commit_ts),
        "captured_at": iso_z(stamp.captured_at),
        "row": change.row,
    }


def messages(
    feed_id: str,
    source_schema: str,
    source_table: str,
    changes: Iterable[Change],
    stamp: LoadStamp,
) -> Iterator[dict]:
    for ordinal, change in enumerate(changes):
        yield build_message(feed_id, source_schema, source_table, change, ordinal, stamp)


class Publisher:
    """Chunked XADD onto ct.replica, throttled by the writers' unread backlog.

    A delta big enough to outrun the replica writers would push ct.replica toward its
    MAXLEN and trim entries nobody has consumed yet -- silent data loss, the one outcome
    worth spending wall-clock to avoid. Above the high-water mark the publisher stalls
    until the writers have caught up. A nightly job can always afford to be slow.
    """

    def __init__(self, redis_client, cfg):
        self._r = redis_client
        self._stream = cfg.replica_stream
        self._maxlen = cfg.replica_stream_maxlen
        self._chunk = cfg.publish_chunk_rows
        self._high_water = cfg.stream_high_water
        self._poll_s = cfg.backpressure_poll_s

    def _backlog(self) -> int:
        """Entries the replica writers have not consumed yet.

        Not XLEN: a stream keeps consumed entries until MAXLEN trims them, so once XLEN
        passes the high-water mark it never comes back down and the publisher waits for
        ever (seen 4 Oct 2026: XLEN stuck at 2,025,778 with both writers idle). Use the
        consumer groups' lag + pending instead; XLEN is the fallback when there are no
        groups, or Redis cannot compute lag (after an XDEL / XTRIM MINID).
        """
        try:
            groups = self._r.xinfo_groups(self._stream)
        except Exception:
            return self._r.xlen(self._stream)
        if not groups:
            return self._r.xlen(self._stream)
        worst = 0
        for g in groups:
            lag, pending = g.get("lag"), g.get("pending") or 0
            if lag is None:
                return self._r.xlen(self._stream)
            worst = max(worst, int(lag) + int(pending))
        return worst

    def _await_capacity(self, should_continue) -> None:
        waited = 0.0
        while should_continue():
            length = self._backlog()
            if length < self._high_water:
                if waited:
                    logger.info("%s drained to %d; resuming after %.0fs", self._stream, length, waited)
                return
            if not waited:
                logger.warning(
                    "%s at %d entries (high water %d); pausing publish until the replica "
                    "writers catch up", self._stream, length, self._high_water,
                )
            time.sleep(self._poll_s)
            waited += self._poll_s

    def publish(self, msgs: Iterable[dict], should_continue=lambda: True) -> int:
        """Publish every message, in order. Returns the count actually sent.

        Chunked through a pipeline: one round trip per `publish_chunk_rows` rows rather
        than per row, which is what the poller does for a poll batch.
        """
        sent = 0
        chunk: list[dict] = []
        for msg in msgs:
            if not should_continue():
                break
            chunk.append(msg)
            if len(chunk) >= self._chunk:
                sent += self._flush(chunk)
                chunk = []
                self._await_capacity(should_continue)
        if chunk and should_continue():
            sent += self._flush(chunk)
        return sent

    def _flush(self, chunk: list[dict]) -> int:
        pipe = self._r.pipeline(transaction=False)
        for msg in chunk:
            pipe.xadd(
                self._stream, {"data": json.dumps(msg, default=str)},
                maxlen=self._maxlen, approximate=True,
            )
        pipe.execute()
        return len(chunk)
