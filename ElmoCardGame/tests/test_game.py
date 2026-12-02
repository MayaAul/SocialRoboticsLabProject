"""Round state machine: locking until speech end, double taps, pause, abort, robot failures."""
import csv
import json

from app.game import Phase, speech_duration, speech_entry
from conftest import TIME_SCALE, build, wait_for


def start(m, pid="P01", **kw):
    return m.start(pid, **kw)


def wait_phase(s, phase, rnd=None, timeout=10):
    wait_for(lambda: s.phase == phase and (rnd is None or s.round_no == rnd) and not s.cards_locked
             if phase == Phase.AWAIT_TAP else
             (s.phase == phase and (rnd is None or s.round_no == rnd)), timeout)


def test_cards_locked_until_speech_end(manager):
    m, api = manager
    s = start(m, "P01")  # assertive
    wait_for(lambda: s.phase == Phase.LOCKED and s.round_no == 1)
    r = s.submit_tap(s.session_id, 1, 1, 100)
    assert r == {"accepted": False, "reason": "not_accepting (locked)"}
    wait_phase(s, Phase.AWAIT_TAP, 1)
    # unlock happened no earlier than play_sound + duration + latency + margin (all scaled)
    entry = speech_entry(m.cfg, "suggest_assertive", 1)
    play = [c for c in api.ops("play_sound") if c["name"] == entry["file"]][0]
    need = (speech_duration(m.cfg, entry) + 0.3 + m.cfg.game["speech_end_margin_s"]) * TIME_SCALE
    assert s._unlock_mono - play["_t"] >= need * 0.999
    assert s.submit_tap(s.session_id, 1, 1, 50)["accepted"]
    s.abort("test")
    s.join(5)


def test_double_tap_and_wrong_round_ignored(manager):
    m, api = manager
    s = start(m, "P02")
    wait_phase(s, Phase.AWAIT_TAP, 1)
    assert s.submit_tap(s.session_id, 2, 1)["reason"] == "wrong_round"
    assert s.submit_tap("other-session", 1, 1)["reason"] == "stale_session"
    assert s.submit_tap(s.session_id, 1, 3, 400)["accepted"] is True
    second = s.submit_tap(s.session_id, 1, 1, 450)
    assert second["accepted"] is False
    wait_for(lambda: len(s.rows) == 1)
    row = s.rows[0]
    assert row["chosen_card"] == 3 and row["ignored_taps"] == 2  # wrong_round taps are not counted
    assert row["decision_time_ms"] >= 0 and row["decision_time_client_ms"] in (400, None)
    s.abort("test")
    s.join(5)


def test_pause_locks_cards_and_resume_restarts_decision(manager):
    m, api = manager
    s = start(m, "P03")
    wait_phase(s, Phase.AWAIT_TAP, 1)
    seq = s.unlock_seq
    assert s.pause()
    assert s.participant_view()["cards_locked"] is True
    assert s.submit_tap(s.session_id, 1, 2)["reason"] == "cards_locked"
    assert s.resume()
    assert s.unlock_seq == seq + 1 and not s.cards_locked
    assert s.submit_tap(s.session_id, 1, 2)["accepted"]
    wait_for(lambda: len(s.rows) == 1)
    assert s.rows[0]["pauses"] == 1 and s.rows[0]["anomaly"] is True
    assert "decision interrupted (resume)" in s.rows[0]["anomaly_notes"]
    s.abort("test")
    s.join(5)


def test_repeat_relocks_cards(manager):
    m, api = manager
    s = start(m, "P04")
    wait_phase(s, Phase.AWAIT_TAP, 1)
    seq = s.unlock_seq
    assert s.repeat_last() == "cg_assertive_card1.wav"
    assert s.cards_locked
    assert s.submit_tap(s.session_id, 1, 1)["reason"] == "cards_locked"
    wait_for(lambda: s.unlock_seq == seq + 1 and not s.cards_locked)
    assert s.submit_tap(s.session_id, 1, 1)["accepted"]
    wait_for(lambda: len(s.rows) == 1)
    assert s.rows[0]["repeats"] == 1
    s.abort("test")
    s.join(5)


def test_abort_writes_partial_row_and_session_end(manager):
    m, api = manager
    s = start(m, "P05")
    wait_phase(s, Phase.AWAIT_TAP, 1)
    s.mark_anomaly("participant asked a question")
    s.abort("ended_by_experimenter")
    s.join(5)
    assert s.phase == Phase.ABORTED
    rows = list(csv.DictReader(open(s.csv.path, encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["chosen_card"] == "" and rows[0]["anomaly"] == "1"
    assert "participant asked a question" in rows[0]["anomaly_notes"]
    events = [json.loads(x) for x in open(m.events.path, encoding="utf-8")]
    end = [e for e in events if e["event"] == "session_end"][-1]
    assert end["reason"] == "ended_by_experimenter" and end["participant_id"] == "P05"


def tap_all(s, choose):
    for r in range(1, 11):
        wait_phase(s, Phase.AWAIT_TAP, r)
        assert s.submit_tap(s.session_id, r, choose(r), 300)["accepted"]
    wait_for(lambda: s.phase == Phase.END, 20)


def test_robot_failures_do_not_stop_the_game(cfg_dir, tmp_path):
    m, api = build(cfg_dir, tmp_path / "logs", fail_rate=1.0)
    s = m.start("P06")
    tap_all(s, lambda r: 1)
    assert len(s.rows) == 10
    assert sum(r["robot_errors"] for r in s.rows) > 0
    events = [json.loads(x) for x in open(m.events.path, encoding="utf-8")]
    assert any(e["event"] == "robot_error" for e in events)
    m.robot.shutdown()


def robot_script(api):
    """Robot commands without timestamps; suggestion file names normalised."""
    out = []
    for c in api.commands:
        c = {k: v for k, v in c.items() if k != "_t"}
        if c.get("op") == "play_sound" and "_card" in c.get("name", ""):
            c["name"] = "SUGGESTION" + c["name"][-6:]
        out.append(c)
    return out


def test_conditions_differ_only_in_suggestion(cfg_dir, tmp_path):
    scripts = []
    for pid in ("P01", "P02"):
        m, api = build(cfg_dir, tmp_path / f"logs_{pid}")
        s = m.start(pid)
        tap_all(s, lambda r: (r % 3) + 1)
        m.robot.shutdown()
        names = [c["name"] for c in api.ops("play_sound")]
        prefix = "cg_assertive_card" if pid == "P01" else "cg_suggestive_card"
        assert sum(n.startswith(prefix) for n in names) == 10
        scripts.append(robot_script(api))
    assert scripts[0] == scripts[1]
