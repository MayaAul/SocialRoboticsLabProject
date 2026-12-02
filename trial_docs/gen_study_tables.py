#!/usr/bin/env python3
"""Generate (1) block-randomised allocation list P01-P20 and
(2) fixed robot-accuracy sequence for the ELMO card game, and check constraints.

Seeds are fixed so the output is reproducible.

Change log
  2026-12-02  v2: team decision -- the FIRST robot error must not happen before
              round 4 (FIRST_ERROR_MIN_ROUND), so that trust can build up over three
              correct rounds. Error rounds are now sampled from rounds 4..9 and the
              check below enforces the new constraint. All other constraints unchanged.
              The resulting sequence is the source of truth in the game code
              (ElmoCardGame/config/sequence.json) and in Appendix B of the protocol.
"""
import random
from collections import Counter

ALLOC_SEED = 20261202
SEQ_SEED = 2026
FIRST_ERROR_MIN_ROUND = 4      # 1-based: rounds 1..3 are always correct

# ---------------------------------------------------------------- allocation
def allocation(seed=ALLOC_SEED, n=20, block=4):
    rng = random.Random(seed)
    out = []
    for _ in range(n // block):
        b = ["Assertive"] * (block // 2) + ["Suggestive"] * (block // 2)
        rng.shuffle(b)
        out.extend(b)
    return [(f"P{i+1:02d}", c) for i, c in enumerate(out)]


def check_allocation(alloc, block=4):
    c = Counter(cond for _, cond in alloc)
    assert c["Assertive"] == 10 and c["Suggestive"] == 10, c
    for k in range(0, len(alloc), block):
        cb = Counter(cond for _, cond in alloc[k:k + block])
        assert cb["Assertive"] == cb["Suggestive"] == block // 2, (k, cb)
    return True


# ---------------------------------------------------------------- sequence
def max_run(seq):
    best = run = 1
    for a, b in zip(seq, seq[1:]):
        run = run + 1 if a == b else 1
        best = max(best, run)
    return best


def check_sequence(hearts, sugg):
    """Return list of violated constraints (empty = valid)."""
    v = []
    correct = [h == s for h, s in zip(hearts, sugg)]
    err = [i for i, c in enumerate(correct) if not c]           # 0-based
    # HARD constraints from the study spec
    if sum(correct) != 7:
        v.append("not exactly 7/10 correct")
    if not (correct[0] and correct[1]):
        v.append("rounds 1-2 not both correct")
    if err and err[0] + 1 < FIRST_ERROR_MIN_ROUND:
        v.append(f"first error before round {FIRST_ERROR_MIN_ROUND} (round {err[0] + 1})")
    if any(not a and not b for a, b in zip(correct, correct[1:])):
        v.append("two consecutive errors")
    hc = Counter(hearts)
    if sorted(hc.values()) != [3, 3, 4]:
        v.append(f"heart positions not balanced 4/3/3: {dict(hc)}")
    wrong_sugg = [sugg[i] for i in err]
    if len(set(wrong_sugg)) != 3:
        v.append(f"wrong suggested cards not all different: {wrong_sugg}")
    # ADDITIONAL (proposed) constraints
    if 9 in err:
        v.append("error in round 10 (no post-error round to measure)")
    if len(set(hearts[i] for i in err)) != 3:
        v.append("heart position in error rounds not all different")
    sc = Counter(sugg)
    if sorted(sc.values()) != [3, 3, 4]:
        v.append(f"suggested positions not balanced 4/3/3: {dict(sc)}")
    if max_run(hearts) > 2:
        v.append("same heart position >2 rounds in a row")
    if max_run(sugg) > 2:
        v.append("same suggested card >2 rounds in a row")
    if hearts[0] == hearts[1]:
        v.append("rounds 1 and 2 have the same heart position")
    if len(err) == 3 and err[1] - err[0] == err[2] - err[1]:
        v.append("errors equally spaced (detectable pattern, e.g. every 2nd round)")
    return v


def generate_sequence(seed=SEQ_SEED, max_tries=1_000_000):
    rng = random.Random(seed)
    for t in range(1, max_tries + 1):
        hearts = [1] * 4 + [2] * 3 + [3] * 3
        rng.shuffle(hearts)
        # error rounds: 3 of rounds FIRST_ERROR_MIN_ROUND..9 (0-based 3..8);
        # adjacency / spacing are rejected by check_sequence()
        err = sorted(rng.sample(range(FIRST_ERROR_MIN_ROUND - 1, 9), 3))
        sugg = list(hearts)
        for i in err:
            sugg[i] = rng.choice([p for p in (1, 2, 3) if p != hearts[i]])
        if not check_sequence(hearts, sugg):
            return t, hearts, sugg
    raise RuntimeError("no valid sequence found")


if __name__ == "__main__":
    alloc = allocation()
    check_allocation(alloc)
    print(f"Allocation list (seed {ALLOC_SEED}, block size 4):")
    for k in range(0, 20, 4):
        print("  " + "  ".join(f"{pid}={c[0]}" for pid, c in alloc[k:k + 4]))
    print("  LaTeX rows:")
    for pid, c in alloc:
        print(f"    {pid} & {(int(pid[1:]) - 1) // 4 + 1} & {c} \\\\")

    tries, hearts, sugg = generate_sequence()
    print(f"\nAccuracy sequence (seed {SEQ_SEED}, valid candidate #{tries}):")
    print("  Round | Heart | ELMO suggests | Correct")
    for r, (h, s) in enumerate(zip(hearts, sugg), 1):
        print(f"  {r:5d} | {h:5d} | {s:13d} | {'yes' if h == s else 'NO'}")
    print("  Violations:", check_sequence(hearts, sugg) or "none")
    print("  Heart counts:", dict(sorted(Counter(hearts).items())),
          " Suggestion counts:", dict(sorted(Counter(sugg).items())))
    print("  LaTeX rows (Appendix B):")
    for r, (h, s) in enumerate(zip(hearts, sugg), 1):
        ok = "yes         & right" if h == s else "\\textbf{no} & wrong"
        print(f"    {r:<2} & {h} & {s} & {ok} \\\\")
    print("  LaTeX rows (Phase 4 round notes):")
    for r, (h, s) in enumerate(zip(hearts, sugg), 1):
        ok = "yes" if h == s else "\\textbf{no} "
        print(f"    {r:<2} & {s} & {h} & {ok} & \\cb & \\\\")
    print("  JSON (ElmoCardGame/config/sequence.json, 'rounds'):")
    for r, (h, s) in enumerate(zip(hearts, sugg), 1):
        print(f'    {{"round": {r}, "heart": {h}, "suggestion": {s}}},')
