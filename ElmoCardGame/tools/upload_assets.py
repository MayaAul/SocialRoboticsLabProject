#!/usr/bin/env python3
"""Copy the game's sounds and eye animations to ELMO via scp (OpenSSH client; built into
Windows 10/11, macOS and Linux).

  python tools/upload_assets.py --robot-ip 192.168.1.50          # asks for the password (course README: asdf)
  python tools/upload_assets.py --robot-ip 192.168.1.50 --dry-run

Targets (course README):  sounds -> /home/idmind/elmo-v2/src/static/sounds
                          images -> /home/idmind/elmo-v2/src/static/images   (GIFs work as images)
                          videos -> /home/idmind/elmo-v2/src/static/videos   (--videos, optional MP4s)
All files are prefixed "cg_" so they do not collide with other groups' files on the shared robot.
The robots are shared and may be reset -> re-upload before each lab day (the experimenter panel
shows files missing on the robot).
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE = "/home/idmind/elmo-v2/src/static"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--robot-ip", required=True)
    ap.add_argument("--user", default="idmind")
    ap.add_argument("--videos", action="store_true", help="also upload cg_eyes_*.mp4 to static/videos")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    scp = shutil.which("scp")
    if not scp and not a.dry_run:
        sys.exit("scp not found. Windows: Settings > Apps > Optional features > OpenSSH Client.")
    jobs = [
        (sorted((ROOT / "assets" / "sounds").glob("cg_*.wav")), "sounds"),
        (sorted((ROOT / "assets" / "eyes").glob("cg_eyes_*.gif")), "images"),
    ]
    if a.videos:
        jobs.append((sorted((ROOT / "assets" / "eyes").glob("cg_eyes_*.mp4")), "videos"))
    for files, sub in jobs:
        if not files:
            print(f"(no files for {sub}; generate them first)")
            continue
        cmd = [scp or "scp", "-o", "StrictHostKeyChecking=accept-new"] + [str(f) for f in files] + \
              [f"{a.user}@{a.robot_ip}:{REMOTE}/{sub}/"]
        print(f"-> {len(files)} file(s) to {REMOTE}/{sub}/")
        print("   " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        if not a.dry_run:
            r = subprocess.run(cmd)
            if r.returncode != 0:
                sys.exit(f"scp failed (exit {r.returncode}). Check IP, network and password.")
    print("done. Tip: start the server and check 'missing on robot' in the experimenter panel.")


if __name__ == "__main__":
    main()
