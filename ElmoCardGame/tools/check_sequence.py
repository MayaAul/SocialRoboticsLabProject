#!/usr/bin/env python3
"""Verify config/sequence.json (constraints) and that it matches the Conduction Protocol
(Appendix B sequence table, Phase 4 round table) and that config/allocation.json matches
Appendix A. Exit code 0 = all good.

  python tools/check_sequence.py [--protocol ../Study/ethics/Conduction_Protocol.tex]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.sequence import check_sequence, compare_with_protocol, split_rounds  # noqa: E402

DEFAULT_PROTOCOL = ROOT.parent / "Study" / "ethics" / "Conduction_Protocol.tex"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protocol", default=str(DEFAULT_PROTOCOL))
    ap.add_argument("--config-dir", default=str(ROOT / "config"))
    a = ap.parse_args()
    seq = json.loads((Path(a.config_dir) / "sequence.json").read_text(encoding="utf-8"))
    alloc = json.loads((Path(a.config_dir) / "allocation.json").read_text(encoding="utf-8"))
    hearts, sugg = split_rounds(seq["rounds"])
    print(f"sequence {seq.get('version')} (seed {seq.get('seed')}, candidate #{seq.get('candidate')})")
    print("  round : " + " ".join(f"{r:>2}" for r in range(1, 11)))
    print("  heart : " + " ".join(f"{h:>2}" for h in hearts))
    print("  sugg. : " + " ".join(f"{s:>2}" for s in sugg))
    print("  ELMO  : " + " ".join("ok" if h == s else " X" for h, s in zip(hearts, sugg)))
    print(f"  hearts {dict(sorted(Counter(hearts).items()))}, suggestions {dict(sorted(Counter(sugg).items()))}")
    ok = True
    v = check_sequence(hearts, sugg)
    if v:
        ok = False
        print("CONSTRAINT VIOLATIONS:\n  - " + "\n  - ".join(v))
    else:
        print("constraints: all satisfied")
    cond = Counter(int(c) for c in alloc["allocation"].values())
    if cond[1] != 10 or cond[2] != 10:
        ok = False
        print(f"ALLOCATION not balanced: {dict(cond)}")
    proto = Path(a.protocol)
    if proto.exists():
        problems = compare_with_protocol(seq["rounds"], alloc["allocation"], proto)
        if problems:
            ok = False
            print("PROTOCOL MISMATCH:\n  - " + "\n  - ".join(problems))
        else:
            print(f"protocol: Appendix A, Appendix B and Phase 4 table match ({proto.name})")
    else:
        print(f"protocol not found at {proto} (skipped; pass --protocol)")
    print("RESULT:", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
