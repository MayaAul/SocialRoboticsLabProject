import json
import shutil
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import AppConfig  # noqa: E402
from app.server import GameManager, create_app  # noqa: E402
from robot.mock_robot import MockElmoAPI  # noqa: E402
from robot.safe_robot import RobotController  # noqa: E402

TIME_SCALE = 0.01  # all waits 100x faster in tests


@pytest.fixture
def cfg_dir(tmp_path):
    d = tmp_path / "config"
    shutil.copytree(ROOT / "config", d)
    g = json.loads((d / "game.json").read_text())
    g["time_scale"] = TIME_SCALE
    (d / "game.json").write_text(json.dumps(g))
    return d


def build(cfg_dir, log_dir, fail_rate=0.0, latency=0.3):
    cfg = AppConfig.load(config_dir=cfg_dir, log_dir=log_dir)
    api = MockElmoAPI(sounds_dir=cfg.sounds_dir, verbose=False, fail_rate=fail_rate, seed=1)
    holder = {}
    robot = RobotController(api, cfg.robot, time_scale=TIME_SCALE * 0.1, mode="mock",
                            on_event=lambda e, **k: holder["m"].on_robot_event(e, **k))
    m = GameManager(cfg, robot, audio_latency_s=latency)
    holder["m"] = m
    return m, api


@pytest.fixture
def manager(cfg_dir, tmp_path):
    m, api = build(cfg_dir, tmp_path / "logs")
    yield m, api
    if m.session and not m.session.finished:
        m.session.abort("test teardown")
        m.session.join(5)
    m.robot.shutdown()


@pytest.fixture
def client(manager):
    m, api = manager
    app = create_app(m)
    app.config["TESTING"] = True
    return app.test_client(), m, api


def wait_for(pred, timeout=10.0, step=0.002):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(step)
    raise AssertionError("condition not reached in time")
