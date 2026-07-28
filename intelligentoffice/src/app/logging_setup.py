import inspect
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from loguru import logger

from src.app.config import settings

_CST = timezone(timedelta(hours=8))


def _make_rotator(max_bytes: int):
    def should_rotate(message, file):
        try:
            size = os.path.getsize(file.name)
        except OSError:
            size = 0
        if size + len(str(message).encode("utf-8", errors="ignore")) > max_bytes:
            return True
        try:
            mtime_date = datetime.fromtimestamp(
                os.stat(file.name).st_mtime, tz=_CST
            ).date()
            return mtime_date != datetime.now(_CST).date()
        except FileNotFoundError:
            return False

    return should_rotate


class InterceptHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        frame, depth = inspect.currentframe(), 0
        while frame and (depth == 0 or frame.f_code.co_filename == logging.__file__):
            frame = frame.f_back
            depth += 1
        logger.opt(depth=depth, exception=record.exc_info).log(
            level, record.getMessage()
        )


def _purge_old_logs(log_dir: Path, retention_days: int) -> None:
    cutoff = datetime.now(_CST) - timedelta(days=retention_days)
    for f in log_dir.glob("app_*.log*"):
        try:
            mtime = datetime.fromtimestamp(f.stat().st_mtime, tz=_CST)
            if mtime < cutoff:
                f.unlink()
        except OSError:
            pass


_STDLIB_LOGGERS = (
    "uvicorn",
    "uvicorn.access",
    "uvicorn.error",
    "fastapi",
    "sqlalchemy.engine",
)


def _install_intercept_handlers() -> None:
    # 幂等地接管 stdlib logging。uvicorn.run() 内部会调用 dictConfig 覆盖
    # uvicorn.* logger 的 handlers，所以这一步需要在 uvicorn 之前 + 之后都执行。
    logging.basicConfig(handlers=[InterceptHandler()], level=0, force=True)
    for name in _STDLIB_LOGGERS:
        std_logger = logging.getLogger(name)
        std_logger.handlers = [InterceptHandler()]
        std_logger.propagate = False
        std_logger.setLevel(settings.LOG_LEVEL)


_loguru_configured = False


def init_logging() -> None:
    global _loguru_configured

    log_dir = Path(settings.LOG_DIR)
    log_dir.mkdir(parents=True, exist_ok=True)

    if not _loguru_configured:
        _purge_old_logs(log_dir, settings.LOG_RETENTION_DAYS)
        logger.remove()
        logger.add(sys.stderr, level=settings.LOG_LEVEL, enqueue=False)
        logger.add(
            log_dir / "app_{time:YYYY-MM-DD}.log",
            level=settings.LOG_LEVEL,
            rotation=_make_rotator(settings.LOG_MAX_SIZE_MB * 1024 * 1024),
            retention=f"{settings.LOG_RETENTION_DAYS} days",
            encoding="utf-8",
            enqueue=False,
            backtrace=False,
            diagnose=False,
        )
        _loguru_configured = True

    _install_intercept_handlers()
