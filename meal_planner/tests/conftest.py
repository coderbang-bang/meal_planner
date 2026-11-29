import pathlib, sys
import pytest
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mp.config import Config
from mp.data_store import DataStore
from mp.hitl import AutoHuman
from mp.orchestrator import Session


@pytest.fixture
def cfg(tmp_path):
    c = Config()
    c.memory_dir, c.trace_dir, c.llm_backend = tmp_path / "mem", tmp_path / "tr", "offline"
    return c


@pytest.fixture(scope="session")
def store():
    return DataStore(Config().data_dir)


@pytest.fixture
def session(cfg):
    return Session(cfg, AutoHuman())
