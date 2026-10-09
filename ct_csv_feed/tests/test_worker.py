"""Worker processes: each builds its own Redis client and service, keyed by pid."""

import multiprocessing
import os
import pickle
import sys
import threading
from concurrent.futures import ProcessPoolExecutor

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import service  # noqa: E402
from config import Config  # noqa: E402
from feeds import CsvFeed  # noqa: E402


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    for name, sub in (("CSV_ROOT", "drop"), ("CSV_STATE_DIR", "state"), ("CSV_WORK_DIR", "work")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(name, str(tmp_path / sub))
    return Config()


@pytest.fixture
def clients(monkeypatch):
    """redis.from_url returns a new fake per call; the list shows how many were made."""
    made = []

    class FakeRedis:
        def hset(self, *a):
            pass

    def from_url(url, decode_responses=False):
        made.append(FakeRedis())
        return made[-1]

    monkeypatch.setattr(service.redis, "from_url", from_url)
    monkeypatch.setattr(service, "_SERVICES", {})
    monkeypatch.setattr(service, "_STOP", None)
    return made


FEED = CsvFeed(
    id="f1", name="T", source_schema="CSV", source_table="t", file="T.csv",
    delimiter=",", encoding="utf-8", null_token="", business_date_from="filename",
    primary_key_columns=("K",), source_columns=("K", "NAME"),
)


def test_one_service_and_client_per_process(cfg, clients):
    a = service._worker_service(cfg)
    b = service._worker_service(cfg)
    assert a is b
    assert len(clients) == 1 and a._r is clients[0]


def test_another_pid_gets_its_own_client(cfg, clients, monkeypatch):
    first = service._worker_service(cfg)
    monkeypatch.setattr(service.os, "getpid", lambda: 999_999)
    second = service._worker_service(cfg)
    assert second is not first
    assert len(clients) == 2 and second._r is clients[1]


def test_running_follows_the_stop_event(cfg, clients, monkeypatch):
    stop = threading.Event()
    monkeypatch.setattr(service, "_STOP", stop)
    svc = service._worker_service(cfg)
    assert svc.running
    stop.set()
    assert not svc.running


def test_run_feed_delegates_by_mode(cfg, clients, monkeypatch):
    calls = []
    monkeypatch.setattr(service.CsvFeedService, "process", lambda self, f: calls.append(("p", f.id)) or {"status": "success"})
    monkeypatch.setattr(service.CsvFeedService, "adopt", lambda self, f: calls.append(("a", f.id)) or {"status": "adopted"})
    assert service._run_feed(cfg, FEED, "process") == {"status": "success"}
    assert service._run_feed(cfg, FEED, "adopt") == {"status": "adopted"}
    assert calls == [("p", "f1"), ("a", "f1")]
    with pytest.raises(ValueError, match="unknown mode"):
        service._run_feed(cfg, FEED, "delete-everything")


def test_feed_and_config_survive_pickling(cfg):
    """spawn sends both to the worker by pickle."""
    assert pickle.loads(pickle.dumps(FEED)) == FEED
    back = pickle.loads(pickle.dumps(cfg))
    assert (back.work_dir, back.workers, back.state_dir) == (cfg.work_dir, cfg.workers, cfg.state_dir)


def test_spawned_workers_import_the_service_and_run_the_initializer():
    """A real spawn pool of two: the module imports cleanly in a fresh process, the
    initializer runs there, and the workers are separate processes."""
    ctx = multiprocessing.get_context("spawn")
    stop = ctx.Event()
    with ProcessPoolExecutor(2, mp_context=ctx, initializer=service._init_worker, initargs=(stop,)) as ex:
        results = [f.result(timeout=120) for f in [ex.submit(service._ping) for _ in range(8)]]
    assert all(initialised for _, initialised in results)
    assert all(pid != os.getpid() for pid, _ in results)
