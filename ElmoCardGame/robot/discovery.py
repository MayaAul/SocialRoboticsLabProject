"""Find ELMO on the local network (port of find_elmo_ip.py from the course repo,
without the netifaces dependency and with a timeout).

Protocol (elmo-v2 robot_api.py ``quick_connect``): send the UDP broadcast ``ruarobot`` to
port 5000; the robot answers ``iamarobot;<model>;<name>;<api_port>``.
"""
from __future__ import annotations

import socket
import time
from typing import List, Set, Tuple

DISCOVERY_PORT = 5000


def local_ipv4_addresses() -> List[str]:
    ips: Set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    # the "connect a UDP socket" trick yields the IP of the default route interface
    for probe in ("10.255.255.255", "192.168.255.255", "172.31.255.255"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((probe, 1))
            ips.add(s.getsockname()[0])
            s.close()
        except OSError:
            pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def discover(timeout_s: float = 5.0, port: int = DISCOVERY_PORT) -> List[Tuple[str, str, int]]:
    """Return a list of (robot_name, ip, api_port). Empty list if nothing answered."""
    found = {}
    sources = local_ipv4_addresses() or ["0.0.0.0"]
    if "0.0.0.0" not in sources:
        sources.append("0.0.0.0")
    deadline = time.time() + timeout_s
    while time.time() < deadline and not found:
        for src in sources:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.settimeout(0.5)
                sock.bind((src, 0))
                sock.sendto(b"ruarobot", ("255.255.255.255", port))
                end = time.time() + 0.7
                while time.time() < end:
                    try:
                        data, addr = sock.recvfrom(1024)
                    except socket.timeout:
                        break
                    if b"iamarobot" in data:
                        parts = data.decode("utf-8", "replace").split(";")
                        name = parts[2] if len(parts) > 2 else "?"
                        try:
                            api_port = int(parts[3]) if len(parts) > 3 else 8001
                        except ValueError:
                            api_port = 8001
                        found[addr[0]] = (name, addr[0], api_port)
                sock.close()
            except OSError:
                continue
    return list(found.values())


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Find ELMO robots on the local network")
    ap.add_argument("--timeout", type=float, default=6.0)
    a = ap.parse_args()
    print("Local IPv4 addresses:", ", ".join(local_ipv4_addresses()) or "none")
    res = discover(a.timeout)
    if not res:
        print("No robot answered. Is the laptop on the ELMO router's network? Firewall?")
    for name, ip, p in res:
        print(f"Found robot {name} at {ip} (API port {p})")
