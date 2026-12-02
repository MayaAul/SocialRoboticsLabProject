"""Constraint checks for the fixed robot-accuracy sequence.

Mirrors ``check_sequence()`` in Study/ethics/gen_study_tables.py (generator v2) so the
game code can verify ``config/sequence.json`` on its own.
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

FIRST_ERROR_MIN_ROUND = 4


def _max_run(seq: Sequence[int]) -> int:
    best = run = 1
    for a, b in zip(seq, seq[1:]):
        run = run + 1 if a == b else 1
        best = max(best, run)
    return best


def check_sequence(hearts: Sequence[int], sugg: Sequence[int]) -> List[str]:
    """Return a list of violated constraints (empty list = valid)."""
    v: List[str] = []
    if len(hearts) != 10 or len(sugg) != 10:
        return [f"need 10 rounds, got {len(hearts)} hearts / {len(sugg)} suggestions"]
    if any(x not in (1, 2, 3) for x in list(hearts) + list(sugg)):
        return ["card positions must be 1, 2 or 3"]
    correct = [h == s for h, s in zip(hearts, sugg)]
    err = [i for i, c in enumerate(correct) if not c]  # 0-based
    if sum(correct) != 7:
        v.append("not exactly 7/10 correct")
    if not (correct[0] and correct[1]):
        v.append("rounds 1-2 not both correct")
    if err and err[0] + 1 < FIRST_ERROR_MIN_ROUND:
        v.append(f"first error before round {FIRST_ERROR_MIN_ROUND} (round {err[0] + 1})")
    if any(not a and not b for a, b in zip(correct, correct[1:])):
        v.append("two consecutive errors")
    if sorted(Counter(hearts).values()) != [3, 3, 4]:
        v.append(f"heart positions not balanced 4/3/3: {dict(Counter(hearts))}")
    if len({sugg[i] for i in err}) != len(err):
        v.append("wrong suggested cards not all different")
    if 9 in err:
        v.append("error in round 10")
    if len({hearts[i] for i in err}) != len(err):
        v.append("heart positions in error rounds not all different")
    if sorted(Counter(sugg).values()) != [3, 3, 4]:
        v.append(f"suggested positions not balanced 4/3/3: {dict(Counter(sugg))}")
    if _max_run(hearts) > 2:
        v.append("same heart position >2 rounds in a row")
    if _max_run(sugg) > 2:
        v.append("same suggested card >2 rounds in a row")
    if hearts[0] == hearts[1]:
        v.append("rounds 1 and 2 have the same heart position")
    if len(err) == 3 and err[1] - err[0] == err[2] - err[1]:
        v.append("errors equally spaced")
    return v


def split_rounds(rounds: List[Dict]) -> Tuple[List[int], List[int]]:
    rs = sorted(rounds, key=lambda r: r["round"])
    if [r["round"] for r in rs] != list(range(1, len(rs) + 1)):
        raise ValueError("rounds must be numbered 1..N without gaps")
    return [int(r["heart"]) for r in rs], [int(r["suggestion"]) for r in rs]


# ---------------------------------------------------------------- protocol parsing
_ROW_B = re.compile(r"^\s*(\d{1,2})\s*&\s*([123])\s*&\s*([123])\s*&\s*(yes|\\textbf\{no\})\s*&\s*(right|wrong)\s*\\\\")
_ROW_P4 = re.compile(r"^\s*(\d{1,2})\s*&\s*([123])\s*&\s*([123])\s*&\s*(yes|\\textbf\{no\})\s*&\s*\\cb")
_ROW_A = re.compile(r"^\s*(P\d{2})\s*&\s*\d\s*&\s*([12])\s*--\s*(Assertive|Suggestive)")


def parse_protocol(tex: str) -> Dict[str, object]:
    """Extract the sequence tables (Appendix B, Phase 4) and the allocation list
    (Appendix A) from Conduction_Protocol.tex."""
    app_b: Dict[int, Tuple[int, int, bool, str]] = {}
    phase4: Dict[int, Tuple[int, int, bool]] = {}
    alloc: Dict[str, int] = {}
    for line in tex.splitlines():
        m = _ROW_B.match(line)
        if m:  # Round & Heart & Suggests & correct & reaction
            r, h, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
            app_b[r] = (h, s, m.group(4) == "yes", m.group(5))
            continue
        m = _ROW_P4.match(line)
        if m:  # Round & Suggests & Heart & right? & OK
            r, s, h = int(m.group(1)), int(m.group(2)), int(m.group(3))
            phase4[r] = (h, s, m.group(4) == "yes")
            continue
        m = _ROW_A.match(line)
        if m:
            alloc[m.group(1)] = int(m.group(2))
    return {"appendix_b": app_b, "phase4": phase4, "allocation": alloc}


def compare_with_protocol(rounds: List[Dict], allocation: Dict[str, int],
                          protocol_path: Path) -> List[str]:
    """Return a list of mismatches between config and protocol (empty = match)."""
    problems: List[str] = []
    parsed = parse_protocol(Path(protocol_path).read_text(encoding="utf-8"))
    hearts, sugg = split_rounds(rounds)
    for name in ("appendix_b", "phase4"):
        table = parsed[name]
        if sorted(table) != list(range(1, len(hearts) + 1)):
            problems.append(f"{name}: found rounds {sorted(table)} in protocol")
            continue
        for r in range(1, len(hearts) + 1):
            h, s = table[r][0], table[r][1]
            ok = table[r][2]
            if (h, s) != (hearts[r - 1], sugg[r - 1]):
                problems.append(f"{name} round {r}: protocol heart={h} suggestion={s}, "
                                f"config heart={hearts[r-1]} suggestion={sugg[r-1]}")
            if ok != (h == s):
                problems.append(f"{name} round {r}: 'correct' column inconsistent")
            if name == "appendix_b" and table[r][3] != ("right" if h == s else "wrong"):
                problems.append(f"{name} round {r}: reaction column inconsistent")
    pa = parsed["allocation"]
    if pa != {k: int(v) for k, v in allocation.items()}:
        diff = sorted(k for k in set(pa) | set(allocation) if pa.get(k) != allocation.get(k))
        problems.append(f"allocation differs from Appendix A for: {diff}")
    return problems
