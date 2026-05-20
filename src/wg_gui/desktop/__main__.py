"""Entry point: `wg-gui` desktop application."""
import sys


def main() -> int:
    # Import lazily so `wg-gui --help` (or import for packaging) doesn't pull in GTK
    from .app import WgGuiApp

    app = WgGuiApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
