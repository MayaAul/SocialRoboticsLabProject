"""End-to-end (mock robot, Flask test client): full 10-round sessions for one assertive and one
suggestive participant, as the iPad and the experimenter panel would drive them."""
import csv
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEQ = json.loads((ROOT / "config" / "sequence.json").read_text())["rounds"]


def poll_until(c, pred, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        st = c.get("/api/state").get_json()
        if pred(st):
            return st
        time.sleep(0.003)
    raise AssertionError(f"timeout, last state {st}")


def strategy(rnd, suggestion):
    """Follow the robot in rounds 1-5 and 8, otherwise pick the next card."""
    return suggestion if rnd <= 5 or rnd == 8 else suggestion % 3 + 1


def run_session(c, pid, expected_condition):
    r = c.post("/api/exp/lookup", json={"participant_id": pid}).get_json()
    assert r["ok"] and r["condition"] == expected_condition
    r = c.post("/api/exp/start", json={"participant_id": pid}).get_json()
    assert r["ok"], r
    sid = r["session_id"]
    for rd in SEQ:
        rnd = rd["round"]
        st = poll_until(c, lambda s: s.get("round") == rnd and s["phase"] in ("suggest", "locked"))
        assert st["heart"] is None and "suggestion" not in json.dumps(st)   # nothing leaks to the iPad
        # tap during the suggestion -> ignored
        assert c.post("/api/tap", json={"session_id": sid, "round": rnd, "card": 1}).get_json()["accepted"] is False
        st = poll_until(c, lambda s: s["phase"] == "await_tap" and s["round"] == rnd and not s["cards_locked"])
        card = strategy(rnd, rd["suggestion"])
        assert c.post("/api/tap", json={"session_id": sid, "round": rnd, "card": card,
                                        "client_decision_ms": 250}).get_json()["accepted"] is True
        assert c.post("/api/tap", json={"session_id": sid, "round": rnd, "card": card}).get_json()["accepted"] is False
        st = poll_until(c, lambda s: s["phase"] == "reveal" and s["round"] == rnd)
        assert st["heart"] == rd["heart"]
        assert st["reveal_text"] == f"The right card was card number {rd['heart']}!"
    st = poll_until(c, lambda s: s["phase"] == "end")
    return sid, st


def check_csv(path, pid, condition):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    assert len(rows) == 10
    score = 0
    for row, rd in zip(rows, SEQ):
        card = strategy(rd["round"], rd["suggestion"])
        score += card == rd["heart"]
        assert row["participant_id"] == pid and int(row["condition"]) == condition
        assert int(row["round"]) == rd["round"]
        assert int(row["heart_pos"]) == rd["heart"] and int(row["suggested_card"]) == rd["suggestion"]
        assert row["robot_correct"] == str(int(rd["heart"] == rd["suggestion"]))
        assert int(row["chosen_card"]) == card
        assert row["followed_robot"] == str(int(card == rd["suggestion"]))
        assert row["participant_correct"] == str(int(card == rd["heart"]))
        assert int(row["score_after"]) == score
        assert int(row["decision_time_ms"]) >= 0 and row["unlock_ts"] and row["tap_ts"]
        assert row["decision_time_client_ms"] in ("250", "")
        assert int(row["ignored_taps"]) >= 2      # early tap + double tap
        assert row["anomaly"] == "0"
    after_err = [r["after_robot_error"] for r in rows]
    assert after_err == ["", "0", "0", "0", "1", "0", "0", "1", "0", "1"]
    return rows, score


def test_full_sessions_assertive_and_suggestive(client):
    c, m, api = client
    sid1, st1 = run_session(c, "P01", 1)
    rows1, score1 = check_csv(m.session.csv.path, "P01", 1)
    assert st1["score_text"] == f"Hearts found: {score1}/10"
    assert st1["message"] == "The game is over. Thank you for playing!"
    assert c.post("/api/exp/reset").get_json()["ok"]

    sid2, st2 = run_session(c, "P02", 2)
    rows2, score2 = check_csv(m.session.csv.path, "P02", 2)
    assert score1 == score2  # same choices, same sequence

    sounds = [x["name"] for x in api.ops("play_sound")]
    assert sounds.count("cg_intro.wav") == 2 and sounds.count("cg_closing.wav") == 2
    assert sum(s.startswith("cg_assertive") for s in sounds) == 10
    assert sum(s.startswith("cg_suggestive") for s in sounds) == 10
    assert sounds.count("cg_reaction_wrong.wav") == 6 and sounds.count("cg_reaction_right.wav") == 14
    # behaviours that would differ between participants are switched off
    disabled = {x["name"] for x in api.ops("enable_behaviour") if x["control"] is False}
    assert {"look_around", "blush"} <= disabled
    # all head angles within limits
    for x in api.ops("set_pan"):
        assert -35 <= x["angle"] <= 35
    for x in api.ops("set_tilt"):
        assert -12 <= x["angle"] <= 12

    # events log has start/end for both sessions
    events = [json.loads(x) for x in open(m.events.path, encoding="utf-8")]
    starts = [e for e in events if e["event"] == "session_start"]
    ends = [e for e in events if e["event"] == "session_end"]
    assert [e["participant_id"] for e in starts] == ["P01", "P02"]
    assert [e["reason"] for e in ends] == ["completed", "completed"]

    # re-using an ID is refused; re-run creates a suffixed file, never overwrites
    c.post("/api/exp/reset")
    r = c.post("/api/exp/start", json={"participant_id": "P01"})
    assert r.status_code == 409 and "already has a log file" in r.get_json()["error"]
    r = c.post("/api/exp/start", json={"participant_id": "P01", "rerun": True}).get_json()
    assert r["ok"] and r["csv"].endswith("P01_run2.csv")
    assert c.post("/api/exp/end").get_json()["ok"]
    assert len(list(csv.DictReader(open(Path(m.cfg.log_dir) / "participants" / "P01.csv")))) == 10


def test_panel_and_calibration_endpoints(client):
    c, m, api = client
    assert c.get("/").status_code == 200 and b"Card Game" in c.get("/").data
    assert c.get("/experimenter").status_code == 200
    assert c.get("/calibration").status_code == 200
    st = c.get("/api/exp/state").get_json()
    assert st["robot"]["mode"] == "mock" and st["sequence_version"].startswith("v2")
    r = c.post("/api/exp/lookup", json={"participant_id": "P21"}).get_json()
    assert not r["ok"]
    r = c.post("/api/exp/register_replacement", json={"participant_id": "P21", "replaces": "P07"}).get_json()
    assert r["ok"] and r["condition"] == 2
    assert json.loads((m.cfg.config_dir / "allocation.json").read_text())["replacements"] == {"P21": "P07"}
    # calibration: clamped, saved to robot.json
    r = c.post("/api/cal/move", json={"pan": 99, "tilt": -99}).get_json()
    assert (r["pan"], r["tilt"]) == (35, -12)
    r = c.post("/api/cal/save_pose", json={"target": "card1", "pan": 18, "tilt": -9}).get_json()
    assert r["ok"]
    saved = json.loads((m.cfg.config_dir / "robot.json").read_text())
    assert saved["poses"]["card1"] == {"pan": 18.0, "tilt": -9.0}
    assert (m.cfg.config_dir / "robot.json.bak").exists()
    # TEST session needs a condition and goes to logs/test
    r = c.post("/api/exp/start", json={"participant_id": "TEST"}).get_json()
    assert not r["ok"]
    r = c.post("/api/exp/start", json={"participant_id": "TEST", "test_condition": 2}).get_json()
    assert r["ok"] and "test" in r["csv"]
    # calibration refused while running
    assert c.post("/api/cal/nod").status_code == 409
    c.post("/api/exp/pause")
    assert c.post("/api/cal/nod").status_code == 200
    assert c.post("/api/exp/end").get_json()["ok"]
