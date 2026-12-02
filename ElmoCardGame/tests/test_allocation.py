import json
from pathlib import Path

import pytest

from app.allocation import (AllocationError, is_test_id, lookup_condition, normalize_pid,
                            register_replacement)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def alloc():
    return json.loads((ROOT / "config" / "allocation.json").read_text())


def test_lookup_regular_ids(alloc):
    assert lookup_condition("P01", alloc)[0] == 1
    assert lookup_condition("P02", alloc)[0] == 2
    assert lookup_condition(" p3 ", alloc)[0] == 2      # normalised to P03
    assert lookup_condition("P20", alloc)[0] == 1
    expected = [1, 2, 2, 1, 1, 2, 2, 1, 2, 1, 2, 1, 2, 2, 1, 1, 2, 2, 1, 1]
    assert [lookup_condition(f"P{i:02d}", alloc)[0] for i in range(1, 21)] == expected


def test_unknown_and_invalid(alloc):
    with pytest.raises(AllocationError):
        lookup_condition("P21", alloc)          # replacement not registered yet
    with pytest.raises(AllocationError):
        lookup_condition("Maria", alloc)        # never names


def test_replacements(alloc):
    assert register_replacement("P21", "P07", alloc) == 2
    assert lookup_condition("P21", alloc)[0] == 2
    with pytest.raises(AllocationError):
        register_replacement("P22", "P07", alloc)   # P07 already replaced
    with pytest.raises(AllocationError):
        register_replacement("P05", "P07", alloc)   # regular ID
    assert register_replacement("P22", "P21", alloc) == 2   # replacement of a replacement
    assert register_replacement("P23", "P01", alloc) == 1


def test_config_mapping_is_used(alloc):
    alloc["replacements"] = {"P21": "P10"}
    assert lookup_condition("P21", alloc) == (1, "replaces P10")


def test_test_ids():
    assert is_test_id("TEST") and is_test_id("test-1") and not is_test_id("P01")
    assert normalize_pid("p7") == "P07"
