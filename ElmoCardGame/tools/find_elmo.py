#!/usr/bin/env python3
"""Find ELMO's IP on the local network (UDP broadcast, like find_elmo_ip.py from the course repo,
but without netifaces and with a timeout).   python tools/find_elmo.py [--timeout 6]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from robot.discovery import discover, local_ipv4_addresses  # noqa: E402

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--timeout", type=float, default=6.0)
    a = ap.parse_args()
    print("Laptop IPv4 addresses:", ", ".join(local_ipv4_addresses()) or "none")
    found = discover(a.timeout)
    if not found:
        print("No robot answered. Is the laptop on the ELMO router's network? Firewall blocking UDP 5000?")
        sys.exit(1)
    for name, ip, port in found:
        print(f"Found {name} at {ip} (API port {port}) -> python run.py --robot-ip {ip}")
