"""全局日志 + 崩溃捕获（loguru，单文件，UTF-8）。

除了写文件，还接管了原来会"消失"的三类信息：
  - stdlib logging：第三方库 / 旧代码的日志转发进同一个文件
  - sys.excepthook / threading.excepthook：工作线程崩溃不再无声无息
  - Qt 消息：qfluentwidgets 的 warning 等（pythonw 下没有控制台看不到）

日志级别可用环境变量 FFMPEGGUI_LOG_LEVEL 调整（默认 INFO，排障时设 DEBUG）。
"""
import logging
import os
import platform
import sys
import threading

from loguru import logger

_configured = False
_LOG_FORMAT = ("{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | "
               "{thread.name: <14} | {name}:{function}:{line} - {message}")
_LEVELS = ("TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL")


def log_path():
    """日志文件路径：程序目录；不可写时退到 %LOCALAPPDATA%\\FFmpegGUI。"""
    base = os.path.dirname(os.path.abspath(
        sys.executable if getattr(sys, "frozen", False) else __file__))
    try:
        p = os.path.join(base, "ffmpegGUI.log")
        with open(p, "a", encoding="utf-8"):
            pass
        return p
    except OSError:
        d = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                         "FFmpegGUI")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "ffmpegGUI.log")


class _InterceptHandler(logging.Handler):
    """把 stdlib logging 的消息转给 loguru（保留真实调用位置）。"""

    def emit(self, record):
        try:
            level = logger.level(record.levelname).name
        except ValueError:
            level = record.levelno
        # 用 stdlib 记录里的调用点覆盖 loguru 的 name/function/line，
        # 这样格式里显示的是真正的调用位置（而不是 logging 内部帧）
        logger.opt(exception=record.exc_info).patch(
            lambda r: r.update(name=record.name,
                               function=record.funcName,
                               line=record.lineno)
        ).log(level, record.getMessage())


def _install_excepthooks():
    """主线程 + 工作线程的未捕获异常都写进日志。"""

    def excepthook(tp, val, tb):
        logger.opt(exception=(tp, val, tb)).critical(
            "未捕获异常：{}: {}", tp.__name__, val)
        if sys.stderr is not None:   # pythonw 下 stderr 是 None
            sys.__excepthook__(tp, val, tb)

    def thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        logger.opt(exception=(args.exc_type, args.exc_value,
                              args.exc_traceback)).error(
            "线程 {} 未捕获异常：{}: {}",
            getattr(args.thread, "name", "?"),
            args.exc_type.__name__, args.exc_value)

    sys.excepthook = excepthook
    if hasattr(threading, "excepthook"):      # Python 3.8+
        threading.excepthook = thread_excepthook


_QT_LEVELS = {}
try:
    from PySide6.QtCore import QtMsgType as _QtMsgType
    _QT_LEVELS = {
        _QtMsgType.QtDebugMsg: "DEBUG",
        _QtMsgType.QtInfoMsg: "INFO",
        _QtMsgType.QtWarningMsg: "WARNING",
        _QtMsgType.QtCriticalMsg: "ERROR",
        _QtMsgType.QtFatalMsg: "CRITICAL",
    }
except Exception:
    pass


def _qt_message_handler(mode, context, message):
    """Qt 消息转 loguru（pythonw 下没有控制台，这些信息原本直接丢失）。"""
    logger.log(_QT_LEVELS.get(mode, "INFO"), "Qt | {}", message)


def _install_qt_handler():
    """把 Qt 消息接到 loguru（PySide6 不可用时静默跳过）。"""
    try:
        from PySide6.QtCore import qInstallMessageHandler
        qInstallMessageHandler(_qt_message_handler)
    except Exception:
        pass


def setup():
    """配置日志 + 全局异常钩子。在 main() 最开始调用，重复调用无副作用。"""
    global _configured
    path = log_path()
    if _configured:
        return path
    _configured = True

    level = (os.environ.get("FFMPEGGUI_LOG_LEVEL") or "INFO").upper()
    if level not in _LEVELS:
        level = "INFO"

    logger.remove()  # 去掉默认 stderr sink（pythonw 下 stderr 为 None）
    # 单文件、不滚动（用户要求）；同步写入保证崩溃前的最后一条一定落盘
    logger.add(path, level=level, format=_LOG_FORMAT, encoding="utf-8",
               backtrace=True, diagnose=False, colorize=False)
    if sys.stderr is not None:       # 从命令行运行时保留控制台输出
        logger.add(sys.stderr, level=level, colorize=sys.stderr.isatty(),
                   format="<green>{time:HH:mm:ss}</green> | "
                          "<level>{level: <8}</level> | {message}")

    # stdlib logging（第三方库/旧代码）统一转发
    logging.basicConfig(handlers=[_InterceptHandler()], level=0, force=True)

    _install_excepthooks()
    _install_qt_handler()

    try:
        from app_info import VERSION
        logger.info("=" * 60)
        logger.info("程序启动 v{} | Python {} | {} | 日志：{}",
                    VERSION, platform.python_version(),
                    platform.platform(), path)
    except Exception:
        logger.info("程序启动 | 日志：{}", path)
    return path
