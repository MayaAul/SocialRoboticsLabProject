import csv

import pytest

from app.datalog import CSV_COLUMNS, LogExistsError, ParticipantCSV
from app.metrics import decision_time_ms, round_outcome, sanitize_client_ms


def test_round_outcome():
    o = round_outcome(heart=2, suggestion=2, chosen=2)
    assert o.robot_correct and o.followed_robot and o.participant_correct
    o = round_outcome(heart=3, suggestion=2, chosen=2)      # followed a wrong suggestion
    assert not o.robot_correct and o.followed_robot and not o.participant_correct
    o = round_outcome(heart=3, suggestion=2, chosen=3)      # ignored a wrong suggestion
    assert not o.followed_robot and o.participant_correct
    o = round_outcome(heart=1, suggestion=1, chosen=3)      # ignored a right suggestion
    assert o.robot_correct and not o.followed_robot and not o.participant_correct


def test_decision_time():
    assert decision_time_ms(10.0, 11.2344) == 1234
    assert decision_time_ms(10.0, 9.0) == 0
    assert sanitize_client_ms(1100, 1234) == 1100
    assert sanitize_client_ms("1100.4", 1234) == 1100
    assert sanitize_client_ms(None, 1234) is None
    assert sanitize_client_ms(-5, 1234) is None
    assert sanitize_client_ms(99999, 1234) is None


def test_csv_never_overwrites(tmp_path):
    p = tmp_path / "participants" / "P01.csv"
    log = ParticipantCSV(p)
    log.write_row({"participant_id": "P01", "round": 1, "followed_robot": True, "robot_correct": False})
    with pytest.raises(LogExistsError):
        ParticipantCSV(p)
    second = ParticipantCSV(p, allow_suffix=True)
    third = ParticipantCSV(p, allow_suffix=True)
    assert second.path.name == "P01_run2.csv" and third.path.name == "P01_run3.csv"
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["followed_robot"] == "1" and rows[0]["robot_correct"] == "0"
    assert list(rows[0].keys()) == CSV_COLUMNS
