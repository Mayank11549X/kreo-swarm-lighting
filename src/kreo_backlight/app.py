"""Start-up: one instance, logging, the window and the tray."""

from __future__ import annotations

import argparse
import hashlib
import logging
import logging.handlers
import os
import sys
import threading

from . import __version__, winutil
from .settings import Settings, data_dir

log = logging.getLogger("kreo_backlight")


def setup_logging(debug: bool = False) -> None:
    folder = data_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(folder / "app.log", maxBytes=512_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    if debug and sys.stderr is not None:
        root.addHandler(logging.StreamHandler())
    root.setLevel(logging.DEBUG if debug else logging.INFO)

    def excepthook(kind, value, traceback):
        log.critical("Unhandled error", exc_info=(kind, value, traceback))

    def thread_hook(args):
        log.critical("Unhandled error in %s", args.thread.name if args.thread else "a thread",
                     exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def instance_name() -> str:
    user = os.environ.get("USERNAME", "user")
    return "KreoSwarmLighting-" + hashlib.sha1(user.encode("utf-8")).hexdigest()[:10]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kreo-swarm-lighting", description="Lighting for the Kreo Swarm keyboard")
    parser.add_argument("--minimized", action="store_true", help="start in the tray without opening the window")
    parser.add_argument("--debug", action="store_true", help="log more detail")
    args = parser.parse_args(argv)

    setup_logging(args.debug)
    log.info("Starting Kreo Swarm Lighting %s", __version__)
    winutil.set_app_user_model_id()

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Kreo Swarm Lighting")
    app.setApplicationDisplayName("Kreo Swarm Lighting")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)

    # One copy at a time: a second launch just brings the first window forward.
    name = instance_name()
    probe = QLocalSocket()
    probe.connectToServer(name)
    if probe.waitForConnected(400):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(400)
        probe.disconnectFromServer()
        log.info("Already running; asked the other copy to show itself")
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)

    from .controller import Controller
    from .ui import icons, theme
    from .ui.main_window import MainWindow
    from .ui.tray import Tray

    from .ui.widgets import FocusTracker

    app.setStyleSheet(theme.stylesheet())
    app.setFont(theme.font(13))
    app.setWindowIcon(icons.app_icon())
    focus_tracker = FocusTracker(app)
    app.installEventFilter(focus_tracker)

    settings = Settings()
    controller = Controller(settings)
    window = MainWindow(controller)

    quitting = {"done": False}

    def quit_app() -> None:
        if quitting["done"]:
            return
        quitting["done"] = True
        tray.hide()
        window.hide()
        app.quit()

    tray = Tray(controller, window, quit_app)
    window.quitRequested.connect(quit_app)

    def incoming() -> None:
        connection = server.nextPendingConnection()
        if connection is not None:
            connection.readyRead.connect(lambda: (connection.readAll(), window.bring_to_front()))
            connection.disconnected.connect(connection.deleteLater)

    server.newConnection.connect(incoming)
    app.aboutToQuit.connect(lambda: None)

    controller.start()
    if not args.minimized or not tray.available:
        window.show()

    code = app.exec()
    log.info("Shutting down")
    controller.shutdown()
    server.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
