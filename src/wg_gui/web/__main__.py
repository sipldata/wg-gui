"""Entry point: `wg-gui-web`."""
import argparse
import os
import sys

from .app import create_app


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="wg-gui-web",
        description="WireGuard web UI (local-only by default).",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("WG_GUI_HOST", "127.0.0.1"),
        help="Bind address (default: 127.0.0.1). Use 0.0.0.0 to expose; pair with WG_GUI_TOKEN.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("WG_GUI_PORT", "51821")),
        help="Bind port (default: 51821).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable Flask debug mode (NEVER in production).",
    )
    args = parser.parse_args()

    if args.host != "127.0.0.1" and not os.environ.get("WG_GUI_TOKEN"):
        print(
            "WARNING: binding to non-localhost without WG_GUI_TOKEN set.\n"
            "         Anyone with network access can manage your WireGuard tunnels.\n"
            "         Set WG_GUI_TOKEN=<a long random string> before binding to 0.0.0.0.",
            file=sys.stderr,
        )

    app = create_app()
    app.run(host=args.host, port=args.port, debug=args.debug)
    return 0


if __name__ == "__main__":
    sys.exit(main())
