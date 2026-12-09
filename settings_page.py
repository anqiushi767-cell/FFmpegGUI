"""设置页：输出目录、编码、画质、格式、开机自启、完成后关机、外观主题、主题色、FFmpeg 更新。"""
import os
import sys
import time
import threading
from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QApplication,
                               QFileDialog, QToolButton, QFrame)
from PySide6.QtGui import QColor, QDesktopServices
from qfluentwidgets import (CardWidget, SubtitleLabel, BodyLabel, CaptionLabel,
                            ComboBox, LineEdit, PushButton, PrimaryPushButton,
                            ToolButton, FluentIcon, HyperlinkButton,
                            InfoBar, InfoBarPosition,
                            setTheme, setThemeColor, Theme, SwitchButton,
                            ScrollArea, SmoothMode)

import logging_setup
from config import config
from converter import (ffmpeg_version, latest_ffmpeg_version, version_tuple,
                       latest_app_version, latest_app_info)
from app_info import VERSION, DOWNLOAD_URL


PRESET_COLORS = ["#0078D4", "#39C5BB", "#6CCB5F", "#8862E0", "#E91E63", "#FF8C00"]

APP_DIR = os.path.dirname(os.path.abspath(__file__))
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "FFmpegGUI"


def get_autostart():
    """读注册表判断是否已设置开机自启。"""
    try:
        import winreg
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY)
        except FileNotFoundError:
            return False
        try:
            winreg.QueryValueEx(key, APP_NAME)
            return True
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False


def autostart_command():
    """自启命令行：源码运行用 pythonw + main.py，打包版直接用 exe。"""
    frozen = getattr(sys, "frozen", False) or "__compiled__" in globals()
    if frozen:
        # 打包版：exe 自身就是 GUI 程序，只带 --tray 静默启动到托盘
        return f'"{os.path.abspath(sys.executable)}" --tray'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        # 强制 pythonw（无控制台），避免自启时弹黑窗
        exe = exe[: -len("python.exe")] + "pythonw.exe"
    if not os.path.isfile(exe):
        exe = sys.executable
    return f'"{exe}" "{os.path.join(APP_DIR, "main.py")}" --tray'


def set_autostart(enabled):
    """写/删 HKCU Run 键（当前用户自启，无需管理员权限）。

    成功返回 True，失败返回 False——调用方据此回滚开关并提示用户，
    不再让异常在信号回调里被静默吞掉（开关看起来打开了其实没写进去）。
    """
    try:
        import winreg
        key = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                 winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE)
        try:
            if enabled:
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ,
                                  autostart_command())
                # 回读确认真的写进去了（安全软件/组策略可能静默拦截）
                winreg.QueryValueEx(key, APP_NAME)
            else:
                try:
                    winreg.DeleteValue(key, APP_NAME)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
        return True
    except OSError:
        return False


def read_system_accent():
    """读 Windows 强调色（注册表 DWM ColorizationColor，格式 AABBGGRR）。"""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\DWM")
        v, _ = winreg.QueryValueEx(key, "ColorizationColor")
        winreg.CloseKey(key)
        return QColor(v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)
    except Exception:
        return None


class SettingsPage(QWidget):
    ff_update_ready = Signal(str)       # ffmpeg 版本检查结果
    app_update_ready = Signal(str)      # 程序版本检查结果
    app_download_progress = Signal(float)  # 更新下载进度 0~1
    app_download_done = Signal(str)     # 下载完成（zip 路径）
    app_download_failed = Signal(str)   # 下载失败（错误信息）
    ffmpeg_version_ready = Signal(str)  # ffmpeg 版本异步获取结果
    hw_accel_ready = Signal(bool)       # NVENC 可用性异步检测结果

    def __init__(self, parent=None):
        super().__init__(parent)
        self._build()
        self.ff_update_ready.connect(self._show_update_result)
        self.app_update_ready.connect(self._show_app_result)
        self.app_download_progress.connect(self._on_download_progress)
        self.app_download_done.connect(self._on_download_done)
        self.app_download_failed.connect(self._on_download_failed)
        self.ffmpeg_version_ready.connect(self._on_ffmpeg_version)
        self.hw_accel_ready.connect(self._on_hw_accel_ready)
        # 异步获取 ffmpeg 版本（不阻塞 UI + 失败重试）
        threading.Thread(target=self._fetch_ffmpeg_version, daemon=True).start()
        # 异步检测 NVENC（要真跑一次极短编码，别卡住启动）
        threading.Thread(target=self._probe_hw_accel, daemon=True).start()

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # 内容多，套滚动区避免卡片被布局压扁（"折叠"假象）
        scroll = ScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setSmoothMode(SmoothMode.COSINE, Qt.Vertical)
        outer.addWidget(scroll)

        host = QWidget()
        scroll.setWidget(host)
        scroll.enableTransparentBackground()

        root = QVBoxLayout(host)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(16)
        root.setAlignment(Qt.AlignTop)

        root.addWidget(SubtitleLabel("设置", host))

        # 输出目录
        card1 = CardWidget(self)
        l1 = QVBoxLayout(card1)
        l1.setContentsMargins(16, 14, 16, 14)
        l1.setSpacing(8)
        l1.addWidget(BodyLabel("输出目录", card1))
        row = QHBoxLayout()
        self.outEdit = LineEdit(card1)
        self.outEdit.setText(config.out_dir or "（与源文件相同）")
        self.outEdit.setReadOnly(True)
        row.addWidget(self.outEdit, 1)
        browse = ToolButton(FluentIcon.FOLDER, card1)
        browse.clicked.connect(self._pick_dir)
        row.addWidget(browse)
        reset = PushButton("默认", card1)
        reset.clicked.connect(self._reset_dir)
        row.addWidget(reset)
        l1.addLayout(row)
        root.addWidget(card1)

        # 编码设置
        card2 = CardWidget(self)
        l2 = QVBoxLayout(card2)
        l2.setContentsMargins(16, 14, 16, 14)
        l2.setSpacing(8)

        l2.addWidget(BodyLabel("编码方式", card2))
        self.encodeCombo = ComboBox(card2)
        self.encodeCombo.addItems([
            "重编码 H.264（兼容性最好，文件小）",
            "无损封装（仅换容器，速度快，需源已是 H.264）",
        ])
        self.encodeCombo.setCurrentIndex(0 if config.encode_mode == "h264" else 1)
        self.encodeCombo.currentIndexChanged.connect(self._on_encode)
        l2.addWidget(self.encodeCombo)

        l2.addWidget(BodyLabel("画质档位", card2))
        self.qualityCombo = ComboBox(card2)
        self.qualityCombo.addItems([
            "极速（转码最快，文件大）",
            "平衡（推荐）",
            "高质量（更小更清晰，转码慢）",
        ])
        self.qualityCombo.setCurrentIndex(
            {"fast": 0, "balanced": 1, "high": 2}[config.quality])
        self.qualityCombo.currentIndexChanged.connect(self._on_quality)
        l2.addWidget(self.qualityCombo)

        l2.addWidget(BodyLabel("输出格式", card2))
        self.formatCombo = ComboBox(card2)
        self.formatCombo.addItems([
            "MP4（H.264 + AAC，最通用）",
            "MKV（H.264 + AAC）",
            "WebM（VP9 + Opus，速度慢）",
            "MP3（仅提取音频）",
        ])
        self.formatCombo.setCurrentIndex(
            {"mp4": 0, "mkv": 1, "webm": 2, "mp3": 3}[config.out_format])
        self.formatCombo.currentIndexChanged.connect(self._on_format)
        l2.addWidget(self.formatCombo)
        root.addWidget(card2)

        # 开机自启
        card_auto = CardWidget(self)
        la = QHBoxLayout(card_auto)
        la.setContentsMargins(16, 14, 16, 14)
        la_col = QVBoxLayout()
        la_col.addWidget(BodyLabel("开机自启", card_auto))
        la_col.addWidget(BodyLabel("开机后静默启动到托盘，随时可拖文件转码",
                                   card_auto))
        la_col.addStretch(1)
        la.addLayout(la_col, 1)
        self.autoSwitch = SwitchButton(card_auto)
        self.autoSwitch.setChecked(get_autostart())
        self.autoSwitch.checkedChanged.connect(self._on_autostart)
        la.addWidget(self.autoSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_auto)

        # 硬件加速（NVENC）
        card_hw = CardWidget(self)
        lh = QHBoxLayout(card_hw)
        lh.setContentsMargins(16, 14, 16, 14)
        hw_col = QVBoxLayout()
        hw_col.addWidget(BodyLabel("硬件加速（NVIDIA NVENC）", card_hw))
        self.hwHintLabel = BodyLabel("正在检测显卡编码器…", card_hw)
        hw_col.addWidget(self.hwHintLabel)
        hw_col.addStretch(1)
        lh.addLayout(hw_col, 1)
        self.hwSwitch = SwitchButton(card_hw)
        self.hwSwitch.setChecked(False)
        self.hwSwitch.setEnabled(False)  # 检测出结果才允许点
        self.hwSwitch.checkedChanged.connect(self._on_hw)
        lh.addWidget(self.hwSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_hw)

        # 录屏鼠标光标
        card_mouse = CardWidget(self)
        lm = QHBoxLayout(card_mouse)
        lm.setContentsMargins(16, 14, 16, 14)
        mouse_col = QVBoxLayout()
        mouse_col.addWidget(BodyLabel("录屏显示鼠标光标", card_mouse))
        mouse_col.addWidget(BodyLabel("关闭后录屏画面不含光标，但抓屏不再抽搐",
                                      card_mouse))
        mouse_col.addStretch(1)
        lm.addLayout(mouse_col, 1)
        self.mouseSwitch = SwitchButton(card_mouse)
        self.mouseSwitch.setChecked(config.record_draw_mouse)
        self.mouseSwitch.checkedChanged.connect(self._on_mouse)
        lm.addWidget(self.mouseSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_mouse)

        # 完成后关机
        card_shutdown = CardWidget(self)
        ls = QHBoxLayout(card_shutdown)
        ls.setContentsMargins(16, 14, 16, 14)
        label_col = QVBoxLayout()
        label_col.addWidget(BodyLabel("全部任务完成后关机", card_shutdown))
        label_col.addWidget(BodyLabel("批量转码挂机时有用（60 秒倒计时，可取消）",
                                      card_shutdown))
        label_col.addStretch(1)
        ls.addLayout(label_col, 1)
        self.shutdownSwitch = SwitchButton(card_shutdown)
        self.shutdownSwitch.setChecked(config.shutdown_after_done)
        self.shutdownSwitch.checkedChanged.connect(self._on_shutdown)
        ls.addWidget(self.shutdownSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_shutdown)

        # 并发转码数
        card_conc = CardWidget(self)
        lc = QHBoxLayout(card_conc)
        lc.setContentsMargins(16, 14, 16, 14)
        conc_col = QVBoxLayout()
        conc_col.addWidget(BodyLabel("并发转码数", card_conc))
        conc_col.addWidget(BodyLabel("同时处理几个任务（1~8，建议 2~4）", card_conc))
        conc_col.addStretch(1)
        lc.addLayout(conc_col, 1)
        self.concCombo = ComboBox(card_conc)
        for i in range(1, 9):
            self.concCombo.addItem(str(i), userData=i)
        self.concCombo.setCurrentText(str(config.max_concurrent))
        self.concCombo.currentIndexChanged.connect(self._on_concurrent)
        lc.addWidget(self.concCombo, 0, Qt.AlignVCenter)
        root.addWidget(card_conc)

        # 完成后通知
        card_notify = CardWidget(self)
        ln = QHBoxLayout(card_notify)
        ln.setContentsMargins(16, 14, 16, 14)
        notify_col = QVBoxLayout()
        notify_col.addWidget(BodyLabel("全部完成后托盘通知", card_notify))
        notify_col.addWidget(BodyLabel("最小化到托盘时弹出完成气泡", card_notify))
        notify_col.addStretch(1)
        ln.addLayout(notify_col, 1)
        self.notifySwitch = SwitchButton(card_notify)
        self.notifySwitch.setChecked(config.notify_on_done)
        self.notifySwitch.checkedChanged.connect(self._on_notify)
        ln.addWidget(self.notifySwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_notify)

        # 启动检查更新
        card_cu = CardWidget(self)
        lcu = QHBoxLayout(card_cu)
        lcu.setContentsMargins(16, 14, 16, 14)
        cu_col = QVBoxLayout()
        cu_col.addWidget(BodyLabel("启动时检查更新", card_cu))
        cu_col.addWidget(BodyLabel("检查 FFmpeg 与程序新版本，有更新时托盘提示",
                                   card_cu))
        cu_col.addStretch(1)
        lcu.addLayout(cu_col, 1)
        self.checkUpdateSwitch = SwitchButton(card_cu)
        self.checkUpdateSwitch.setChecked(config.check_update_on_start)
        self.checkUpdateSwitch.checkedChanged.connect(self._on_check_update)
        lcu.addWidget(self.checkUpdateSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_cu)

        # 日志文件（单文件，反馈问题时附上）
        card_log = CardWidget(self)
        llog = QHBoxLayout(card_log)
        llog.setContentsMargins(16, 14, 16, 14)
        log_col = QVBoxLayout()
        log_col.addWidget(BodyLabel("日志文件", card_log))
        log_hint = BodyLabel("运行日志 ffmpegGUI.log（反馈问题时附上）", card_log)
        log_hint.setToolTip(logging_setup.log_path())
        log_col.addWidget(log_hint)
        log_col.addStretch(1)
        llog.addLayout(log_col, 1)
        self.logSwitch = SwitchButton(card_log)
        self.logSwitch.setToolTip("拨到右边打开日志文件")
        self.logSwitch.checkedChanged.connect(self._on_open_log)
        llog.addWidget(self.logSwitch, 0, Qt.AlignVCenter)
        root.addWidget(card_log)

        # 外观主题
        card3 = CardWidget(self)
        l3 = QVBoxLayout(card3)
        l3.setContentsMargins(16, 14, 16, 14)
        l3.setSpacing(8)
        l3.addWidget(BodyLabel("外观主题", card3))
        self.themeCombo = ComboBox(card3)
        self.themeCombo.addItems(["跟随系统", "浅色", "深色"])
        self.themeCombo.setCurrentIndex(config.theme)
        self.themeCombo.currentIndexChanged.connect(self._on_theme)
        l3.addWidget(self.themeCombo)
        root.addWidget(card3)

        # 主题色
        card4 = CardWidget(self)
        l4 = QVBoxLayout(card4)
        l4.setContentsMargins(16, 14, 16, 14)
        l4.setSpacing(10)
        l4.addWidget(BodyLabel("主题色", card4))
        row4 = QHBoxLayout()
        row4.setSpacing(10)
        for c in PRESET_COLORS:
            btn = QToolButton(card4)
            btn.setFixedSize(30, 30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QToolButton{{background:{c};border-radius:15px;border:none;}}"
                f"QToolButton:hover{{border:2px solid rgba(128,128,128,150);}}")
            btn.setToolTip(c)
            btn.clicked.connect(lambda _=False, col=c: self._set_color(col))
            row4.addWidget(btn)
        sysBtn = PushButton("跟随系统", card4)
        sysBtn.clicked.connect(self._set_system_color)
        row4.addWidget(sysBtn)
        row4.addStretch(1)
        l4.addLayout(row4)
        root.addWidget(card4)

        # FFmpeg 引擎版本
        card_ff = CardWidget(self)
        lff = QHBoxLayout(card_ff)
        lff.setContentsMargins(16, 14, 16, 14)
        lff.setSpacing(12)
        ff_col = QVBoxLayout()
        ff_col.addWidget(BodyLabel("FFmpeg 引擎"))
        self.ffVerLabel = BodyLabel("当前版本：检测中…")
        ff_col.addWidget(self.ffVerLabel)
        self.ffUpdateLabel = CaptionLabel("")
        ff_col.addWidget(self.ffUpdateLabel)
        ff_col.addStretch(1)
        lff.addLayout(ff_col, 1)
        ff_btns = QVBoxLayout()
        ff_btns.setSpacing(8)
        self.ffCheckBtn = PrimaryPushButton("检查更新", card_ff)
        self.ffCheckBtn.clicked.connect(self._check_ffmpeg_update)
        ff_btns.addWidget(self.ffCheckBtn)
        self.ffDownloadBtn = PrimaryPushButton("下载 FFmpeg", card_ff)
        self.ffDownloadBtn.setToolTip("打开 gyan.dev 下载 Windows 全功能构建")
        self.ffDownloadBtn.clicked.connect(self._download_ffmpeg)
        ff_btns.addWidget(self.ffDownloadBtn)
        lff.addLayout(ff_btns, 0)
        root.addWidget(card_ff)

        # 程序更新
        card_app = CardWidget(self)
        lapp = QHBoxLayout(card_app)
        lapp.setContentsMargins(16, 14, 16, 14)
        lapp.setSpacing(12)
        app_col = QVBoxLayout()
        app_col.addWidget(BodyLabel("程序更新"))
        self.appVerLabel = BodyLabel(f"当前版本：v{VERSION}")
        app_col.addWidget(self.appVerLabel)
        self.appUpdateLabel = CaptionLabel("")
        app_col.addWidget(self.appUpdateLabel)
        self.appDownloadBtn = HyperlinkButton(DOWNLOAD_URL, "前往下载最新版",
                                              card_app)
        self.appDownloadBtn.setVisible(False)
        app_col.addWidget(self.appDownloadBtn)
        app_col.addStretch(1)
        lapp.addLayout(app_col, 1)
        app_btns = QVBoxLayout()
        app_btns.setSpacing(8)
        self.appCheckBtn = PrimaryPushButton("检查更新", card_app)
        self.appCheckBtn.clicked.connect(self._check_app_update)
        app_btns.addWidget(self.appCheckBtn)
        self.appUpdateBtn = PrimaryPushButton("立即更新", card_app)
        self.appUpdateBtn.setVisible(False)
        self.appUpdateBtn.clicked.connect(self._apply_update)
        app_btns.addWidget(self.appUpdateBtn)
        lapp.addLayout(app_btns, 0)
        root.addWidget(card_app)

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(
            self, "选择输出目录",
            config.out_dir or os.path.expanduser("~"))
        if d:
            config.out_dir = d
            self.outEdit.setText(d)
            config.save()

    def _reset_dir(self):
        config.out_dir = ""
        self.outEdit.setText("（与源文件相同）")
        config.save()

    def _on_encode(self, idx):
        config.encode_mode = "h264" if idx == 0 else "copy"
        config.save()

    def _on_quality(self, idx):
        config.quality = ["fast", "balanced", "high"][idx]
        config.save()

    def _on_format(self, idx):
        config.out_format = ["mp4", "mkv", "webm", "mp3"][idx]
        config.save()

    def _on_shutdown(self, checked):
        config.shutdown_after_done = checked
        config.save()

    def _on_hw(self, checked):
        config.hw_accel = checked
        config.save()

    def _on_mouse(self, checked):
        config.record_draw_mouse = checked
        config.save()

    def _on_concurrent(self, idx):
        config.max_concurrent = self.concCombo.itemData(idx) or 2
        config.save()

    def _on_notify(self, checked):
        config.notify_on_done = checked
        config.save()

    def _on_check_update(self, checked):
        config.check_update_on_start = checked
        config.save()

    def _on_open_log(self, checked):
        """日志开关是一次性动作：拨开 → 打开日志文件 → 自动复位。"""
        if not checked:
            return
        path = logging_setup.log_path()
        opened = False
        try:
            opened = QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception:
            opened = False
        if not opened:
            InfoBar.error("打开失败", f"没能打开日志文件：{path}",
                          duration=4000,
                          position=InfoBarPosition.BOTTOM_RIGHT,
                          parent=self.window())
        QTimer.singleShot(200, self._reset_log_switch)

    def _reset_log_switch(self):
        self.logSwitch.blockSignals(True)
        self.logSwitch.setChecked(False)
        self.logSwitch.blockSignals(False)

    def _on_theme(self, idx):
        theme = [Theme.AUTO, Theme.LIGHT, Theme.DARK][idx]
        setTheme(theme)
        config.theme = idx
        config.save()

    def _on_autostart(self, checked):
        """开机自启开关：写失败就回滚开关，避免"看着是开的其实没写进去"。"""
        if set_autostart(checked):
            return
        InfoBar.error("设置失败", "无法写入开机启动项（可能被安全软件或组策略拦截）",
                      duration=3000, position=InfoBarPosition.BOTTOM_RIGHT,
                      parent=self.window())
        self.autoSwitch.blockSignals(True)
        self.autoSwitch.setChecked(not checked)
        self.autoSwitch.blockSignals(False)

    def _set_color(self, c):
        config.theme_color = c
        setThemeColor(QColor(c), save=False)
        config.save()

    def _set_system_color(self):
        c = read_system_accent()
        if c:
            config.theme_color = "system"
            setThemeColor(c, save=False)
            config.save()

    def _check_ffmpeg_update(self):
        """后台请求 gyan.dev 最新版本，避免阻塞 UI。"""
        self.ffCheckBtn.setEnabled(False)
        self.ffUpdateLabel.setText("正在检查 gyan.dev…")
        InfoBar.info("正在检查 FFmpeg 更新", "正在查询 gyan.dev 最新版本…",
                     duration=2000, position=InfoBarPosition.BOTTOM_RIGHT,
                     parent=self.window())

        def worker():
            self.ff_update_ready.emit(latest_ffmpeg_version() or "")

        threading.Thread(target=worker, daemon=True).start()

    def _download_ffmpeg(self):
        """打开 gyan.dev 下载页（Windows 全功能构建）。"""
        QDesktopServices.openUrl(QUrl("https://www.gyan.dev/ffmpeg/builds/"))

    def _fetch_ffmpeg_version(self):
        """后台获取 ffmpeg 版本，失败延时重试一次。"""
        v = ffmpeg_version()
        if not v:
            time.sleep(1.5)
            v = ffmpeg_version()
        self.ffmpeg_version_ready.emit(v or "")

    def _on_ffmpeg_version(self, v):
        self.ffVerLabel.setText(f"当前版本：{v or '未检测到'}")

    def _probe_hw_accel(self):
        """后台检测 NVENC（真编一帧确认真能用，不能在 UI 线程跑）。"""
        try:
            from converter import nvenc_available
            ok = nvenc_available()
        except Exception:
            ok = False
        self.hw_accel_ready.emit(ok)

    def _on_hw_accel_ready(self, ok):
        self.hwSwitch.blockSignals(True)   # 程序设置开关，别写进 config
        self.hwSwitch.setChecked(bool(config.hw_accel and ok))
        self.hwSwitch.blockSignals(False)
        self.hwSwitch.setEnabled(ok)
        self.hwHintLabel.setText(
            "显卡转码，速度翻倍（需 NVIDIA 显卡 + 驱动支持）" if ok
            else "未检测到 NVIDIA 编码器（无 N 卡或驱动不支持）")

    def _check_app_update(self):
        """后台请求 GitHub 最新版本，避免阻塞 UI。"""
        self.appCheckBtn.setEnabled(False)
        self.appUpdateLabel.setText("正在检查 GitHub…")
        self.appDownloadBtn.setVisible(False)
        self.appUpdateBtn.setVisible(False)
        InfoBar.info("正在检查更新", "正在查询最新版本…",
                     duration=2000, position=InfoBarPosition.BOTTOM_RIGHT,
                     parent=self.window())

        def worker():
            self.app_update_ready.emit(latest_app_version() or "")

        threading.Thread(target=worker, daemon=True).start()

    def _show_app_result(self, latest):
        self.appCheckBtn.setEnabled(True)
        if not latest:
            self.appUpdateLabel.setText("检查失败（网络不可达）")
            InfoBar.error("检查失败", "网络不可达，请稍后重试",
                          duration=3000, position=InfoBarPosition.BOTTOM_RIGHT,
                          parent=self.window())
            return
        if version_tuple(latest) <= version_tuple(VERSION):
            self.appUpdateLabel.setText(f"已是最新版本（v{VERSION}）")
            InfoBar.success("已是最新版本", f"当前 v{VERSION} 已是最新",
                            duration=3000, position=InfoBarPosition.BOTTOM_RIGHT,
                            parent=self.window())
        else:
            self.appUpdateLabel.setText(f"发现新版本 v{latest}")
            self.appDownloadBtn.setVisible(True)
            self.appUpdateBtn.setVisible(True)
            w = InfoBar.info("发现新版本", f"新版本 v{latest} 可用",
                             duration=8000, position=InfoBarPosition.BOTTOM_RIGHT,
                             parent=self.window())
            dl = PrimaryPushButton("下载", w)
            dl.clicked.connect(self._apply_update)
            w.addWidget(dl)
            detail = PushButton("查看详情", w)
            detail.clicked.connect(lambda: QDesktopServices.openUrl(
                QUrl(DOWNLOAD_URL)))
            w.addWidget(detail)

    def _apply_update(self):
        """热更新：下载新版本 zip → 解压 → updater 覆盖重启。"""
        import updater
        self.appUpdateBtn.setEnabled(False)
        self.appUpdateLabel.setText("正在下载更新…")

        def worker():
            try:
                info = latest_app_info()
                if not info:
                    self.app_download_failed.emit("无法获取版本")
                    return
                zip_path = updater.download_update(
                    info["version"], self.app_download_progress.emit,
                    mirrors=info.get("mirrors"), sha256=info.get("sha256", ""))
                self.app_download_done.emit(zip_path)
            except Exception as e:
                self.app_download_failed.emit(str(e))

        threading.Thread(target=worker, daemon=True).start()

    def _on_download_progress(self, p):
        self.appUpdateLabel.setText(f"正在下载更新… {int(p * 100)}%")

    def _on_download_done(self, zip_path):
        import updater
        self.appUpdateLabel.setText("下载完成，正在准备更新…")
        try:
            updater.apply_update(zip_path)   # 校验不过会抛 UpdateError
        except Exception as e:
            self.appUpdateLabel.setText(f"更新失败：{e}")
            self.appUpdateBtn.setEnabled(True)
            return
        QApplication.instance().quit()

    def _on_download_failed(self, err):
        self.appUpdateLabel.setText(f"下载失败：{err}")
        self.appUpdateBtn.setEnabled(True)

    def _show_update_result(self, latest):
        self.ffCheckBtn.setEnabled(True)
        current = ffmpeg_version()
        if not latest:
            self.ffUpdateLabel.setText("检查失败（网络不可达）")
            InfoBar.error("检查失败", "网络不可达，请稍后重试",
                          duration=3000, position=InfoBarPosition.BOTTOM_RIGHT,
                          parent=self.window())
            return
        if version_tuple(current) >= version_tuple(latest):
            self.ffUpdateLabel.setText(f"已是最新版本（{latest}）")
            InfoBar.success("FFmpeg 已是最新", f"当前版本 {current}",
                            duration=3000, position=InfoBarPosition.BOTTOM_RIGHT,
                            parent=self.window())
        else:
            self.ffUpdateLabel.setText(f"有新版本 {latest}")
            w = InfoBar.info("FFmpeg 有更新", f"新版本 {latest} 可用",
                             duration=8000, position=InfoBarPosition.BOTTOM_RIGHT,
                             parent=self.window())
            dl = PrimaryPushButton("下载", w)
            dl.clicked.connect(self._download_ffmpeg)
            w.addWidget(dl)
