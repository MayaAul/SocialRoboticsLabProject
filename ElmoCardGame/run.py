#!/usr/bin/env python3
"""Start the ELMO card-game server.

  python run.py --mock                 # no robot: commands are printed (add --mock-audio to hear sounds)
  python run.py --robot-ip 192.168.1.50
  python run.py --discover             # find ELMO on the network (UDP broadcast, port 5000)

Then open  http://<laptop-ip>:8080/  on the iPad (Safari)  and
           http://localhost:8080/experimenter  on the laptop.
"""
from __future__ import annotations

import argparse
import logging
import socket
import sys

from app.config import AppConfig
from app.server import GameManager, create_app
from robot.discovery import discover, local_ipv4_addresses
from robot.mock_robot import MockElmoAPI
from robot.safe_robot import RobotController, TimeoutElmoAPI


def build_robot(args, cfg: AppConfig, on_event):
    rcfg = cfg.robot
    if args.mock:
        api = MockElmoAPI(sounds_dir=cfg.sounds_dir, play_audio=args.mock_audio,
                          verbose=not args.quiet, fail_rate=args.mock_fail_rate)
        ctl = RobotController(api, rcfg, on_event=on_event, mode="mock")
        return ctl, 0.0
    ip = args.robot_ip or rcfg.get("robot_ip")
    port = int(rcfg.get("api_port", 8001))
    if args.discover or not ip:
        print("Searching for ELMO on the local network ...", flush=True)
        found = discover(timeout_s=args.discover_timeout)
        if not found:
            sys.exit("No robot found. Check that the laptop is connected to the ELMO router, or pass "
                     "--robot-ip, or use --mock.")
        for name, fip, fport in found:
            print(f"  found {name} at {fip}:{fport}")
        _, ip, port = found[0]
    timeout = float(rcfg.get("request_timeout_s", 2.0))
    api = TimeoutElmoAPI(ip, port=port, timeout_s=timeout)
    status_api = TimeoutElmoAPI(ip, port=port, timeout_s=timeout)
    ctl = RobotController(api, rcfg, on_event=on_event, status_api=status_api, mode=f"real {ip}:{port}")
    return ctl, None


def main() -> None:
    ap = argparse.ArgumentParser(description="ELMO card game server (HRI study)")
    ap.add_argument("--mock", action="store_true", help="run without robot")
    ap.add_argument("--mock-audio", action="store_true", help="(mock) play sounds on the laptop")
    ap.add_argument("--mock-fail-rate", type=float, default=0.0, help="(mock) simulate robot errors, 0..1")
    ap.add_argument("--robot-ip", help="ELMO IP address (overrides config/robot.json)")
    ap.add_argument("--discover", action="store_true", help="find ELMO via UDP broadcast")
    ap.add_argument("--discover-timeout", type=float, default=6.0)
    ap.add_argument("--host", help="bind address (default from config/game.json: 0.0.0.0)")
    ap.add_argument("--port", type=int, help="port (default from config/game.json: 8080)")
    ap.add_argument("--log-dir", help="directory for logs (default: ./logs)")
    ap.add_argument("--quiet", action="store_true", help="(mock) do not print robot commands")
    args = ap.parse_args()

    cfg = AppConfig.load(log_dir=args.log_dir)
    holder = {}
    robot, latency = build_robot(args, cfg, on_event=lambda e, **k: holder["m"].on_robot_event(e, **k))
    manager = GameManager(cfg, robot, audio_latency_s=latency)
    holder["m"] = manager
    robot.start_polling(float(cfg.robot.get("status_poll_interval_s", 3.0)))
    app = create_app(manager)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # no line per iPad poll

    host = args.host or cfg.game.get("host", "0.0.0.0")
    port = args.port or int(cfg.game.get("port", 8080))
    print("\n" + "=" * 70)
    print(f" ELMO card game  --  robot: {robot.mode}")
    for ip in local_ipv4_addresses() or [socket.gethostname()]:
        print(f"   iPad (participant):  http://{ip}:{port}/")
    print(f"   Experimenter panel:  http://localhost:{port}/experimenter")
    print(f"   Calibration:         http://localhost:{port}/calibration")
    print(f"   Logs:                {cfg.log_dir}")
    for w in manager.warnings:
        print(f"   WARNING: {w}")
    print("=" * 70 + "\n", flush=True)
    try:
        app.run(host=host, port=port, threaded=True, debug=False, use_reloader=False)
    finally:
        robot.shutdown()


if __name__ == "__main__":
    main()
