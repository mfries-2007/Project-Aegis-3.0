"""AEGIS desktop entry point."""

from app.application import run
from core.launcher import Launcher


def main() -> None:
    Launcher().initialize()
    run()


if __name__ == "__main__":
    main()
