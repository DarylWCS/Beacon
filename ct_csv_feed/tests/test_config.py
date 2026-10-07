import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config  # noqa: E402


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    root, state, work = tmp_path / "drop", tmp_path / "drop" / ".state", tmp_path / "work"
    monkeypatch.setenv("CSV_ROOT", str(root))
    monkeypatch.setenv("CSV_STATE_DIR", str(state))
    monkeypatch.setenv("CSV_WORK_DIR", str(work))
    monkeypatch.delenv("CSV_WORKERS", raising=False)
    return root, state, work


def test_defaults(monkeypatch):
    for v in ("CSV_WORKERS", "CSV_WORK_DIR", "CSV_ROOT", "CSV_STATE_DIR"):
        monkeypatch.delenv(v, raising=False)
    cfg = Config()
    assert cfg.workers == 3
    assert cfg.work_dir == "/work"


def test_workers_from_env(dirs, monkeypatch):
    monkeypatch.setenv("CSV_WORKERS", "2")
    assert Config().workers == 2


def test_zero_workers_refused(dirs, monkeypatch):
    monkeypatch.setenv("CSV_WORKERS", "0")
    with pytest.raises(ValueError, match="at least 1"):
        Config()


@pytest.mark.parametrize("which", ["state", "inside_state", "parent_of_state", "root", "inside_root"])
def test_work_dir_overlapping_baselines_or_drops_is_refused(dirs, monkeypatch, which):
    root, state, _ = dirs
    bad = {
        "state": state,
        "inside_state": state / "work",
        "parent_of_state": root,          # contains .state
        "root": root,
        "inside_root": root / "scratch",
    }[which]
    monkeypatch.setenv("CSV_WORK_DIR", str(bad))
    with pytest.raises(ValueError, match="overlaps"):
        Config()


def test_separate_work_dir_is_accepted(dirs):
    _, _, work = dirs
    assert Config().work_dir == str(work)
