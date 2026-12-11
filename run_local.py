"""Run the Food Cat gateway in this process with `python run_local.py`."""

import argparse

from foodcat import gateway


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Run the Food Cat gateway.")
    parser.add_argument("--host", default=gateway.DEFAULT_HOST, help="address the gateway listens on")
    parser.add_argument("--port", type=int, default=gateway.DEFAULT_PORT, help="port the gateway listens on")
    parser.add_argument("--data-dir", help="legacy option accepted for the existing systemd unit")
    return parser.parse_args(argv)


def main():
    args = parse_args()
    gateway.main(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
