import importlib.util
import json
import sys
from pathlib import Path

import pytest

from app.sequence import check_sequence, compare_with_protocol, parse_protocol, split_rounds

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = ROOT.parent / "Study" / "ethics" / "Conduction_Protocol.tex"
GENERATOR = ROOT.parent / "Study" / "ethics" / "gen_study_tables.py"


def load():
    seq = json.loads((ROOT / "config" / "sequence.json").read_text())
    alloc = json.loads((ROOT / "config" / "allocation.json").read_text())
    return seq, alloc


def test_config_sequence_satisfies_all_constraints():
    seq, _ = load()
    hearts, sugg = split_rounds(seq["rounds"])
    assert check_sequence(hearts, sugg) == []
    correct = [h == s for h, s in zip(hearts, sugg)]
    assert sum(correct) == 7
    assert correct.index(False) + 1 >= 4          # first error at round 4 or later
    assert correct[-1]                             # no error in round 10


@pytest.mark.parametrize("mutate,expected", [
    (lambda h, s: (h, [s[0], s[1], 3 if h[2] != 3 else 2] + s[3:]), "first error before round 4"),
    (lambda h, s: (h, s[:4] + [1 if h[4] != 1 else 2] + s[5:]), "two consecutive errors"),
    (lambda h, s: (h, s[:9] + [1 if h[9] != 1 else 2]), "error in round 10"),
    (lambda h, s: (h, list(h)), "not exactly 7/10 correct"),
])
def test_violations_are_detected(mutate, expected):
    seq, _ = load()
    hearts, sugg = split_rounds(seq["rounds"])
    h2, s2 = mutate(list(hearts), list(sugg))
    assert any(expected in v for v in check_sequence(h2, s2))


def test_allocation_balanced_in_blocks_of_four():
    _, alloc = load()
    ids = sorted(alloc["allocation"])
    assert ids == [f"P{i:02d}" for i in range(1, 21)]
    for k in range(0, 20, 4):
        block = [alloc["allocation"][i] for i in ids[k:k + 4]]
        assert sorted(block) == [1, 1, 2, 2]


@pytest.mark.skipif(not PROTOCOL.exists(), reason="protocol .tex not available")
def test_protocol_tables_match_config():
    seq, alloc = load()
    assert compare_with_protocol(seq["rounds"], alloc["allocation"], PROTOCOL) == []
    parsed = parse_protocol(PROTOCOL.read_text(encoding="utf-8"))
    assert len(parsed["appendix_b"]) == 10 and len(parsed["phase4"]) == 10 and len(parsed["allocation"]) == 20


@pytest.mark.skipif(not PROTOCOL.exists(), reason="protocol .tex not available")
def test_protocol_mismatch_is_detected(tmp_path):
    seq, alloc = load()
    tex = PROTOCOL.read_text(encoding="utf-8")
    bad = tex.replace("  4  & 3 & 2 & \\textbf{no} & wrong \\\\", "  4  & 3 & 1 & \\textbf{no} & wrong \\\\")
    assert bad != tex
    p = tmp_path / "p.tex"
    p.write_text(bad, encoding="utf-8")
    problems = compare_with_protocol(seq["rounds"], alloc["allocation"], p)
    assert any("appendix_b round 4" in x for x in problems)


@pytest.mark.skipif(not GENERATOR.exists(), reason="generator script not available")
def test_config_equals_generator_output():
    spec = importlib.util.spec_from_file_location("gen_study_tables", GENERATOR)
    mod = importlib.util.module_from_spec(spec)
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # no __pycache__ in Study/ethics
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = old
    _, hearts, sugg = mod.generate_sequence()
    seq, alloc = load()
    h, s = split_rounds(seq["rounds"])
    assert (h, s) == (hearts, sugg)
    assert seq["seed"] == mod.SEQ_SEED
    gen_alloc = {pid: (1 if c == "Assertive" else 2) for pid, c in mod.allocation()}
    assert gen_alloc == alloc["allocation"]
