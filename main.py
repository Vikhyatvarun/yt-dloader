"""YT DLoader entry point.  Run:  python main.py"""
import logging
import sys

from core.logging_setup import setup_logging


def main() -> None:
    log_path = setup_logging()

    def log_uncaught(exc_type, exc, tb):
        logging.getLogger("uncaught").error("Uncaught exception", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = log_uncaught
    logging.getLogger(__name__).info("Starting (log file: %s)", log_path)

    from ui.app import App  # imported late so logging is ready first
    App().mainloop()


if __name__ == "__main__":
    main()
