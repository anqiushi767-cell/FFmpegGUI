"""ffmpeg 命令预览：只读展示 + 一键复制（右键任务卡片打开）。"""
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QTextEdit
from qfluentwidgets import (Dialog, CaptionLabel, PushButton, TextEdit,
                            FluentIcon, InfoBar, InfoBarPosition)


class CommandDialog(Dialog):
    """只读命令窗口：内容可选中，复制按钮不关闭窗口。"""

    def __init__(self, task_name, command, parent=None):
        super().__init__("ffmpeg 命令", f"{task_name} · 下面的命令可直接在命令行运行",
                         parent)
        self.command = command
        self._build()
        self.resize(860, 360)

    def _build(self):
        self.textEdit = TextEdit(self)
        self.textEdit.setPlainText(self.command)
        self.textEdit.setReadOnly(True)
        self.textEdit.setLineWrapMode(QTextEdit.NoWrap)  # 长命令保持一行，横向滚动
        font = QFont("Consolas")
        font.setStyleHint(QFont.Monospace)
        font.setPointSize(10)
        self.textEdit.setFont(font)
        self.textLayout.addWidget(self.textEdit)

        row = QHBoxLayout()
        self.copyButton = PushButton("复制命令", self)
        self.copyButton.setIcon(FluentIcon.COPY)
        self.copyButton.clicked.connect(self.copy_to_clipboard)
        row.addWidget(self.copyButton)
        row.addStretch(1)
        row.addWidget(CaptionLabel("同名输出在实际运行时会自动加 _2/_3", self))
        self.textLayout.addLayout(row)

        self.yesButton.setText("关闭")
        self.cancelButton.hide()

    def copy_to_clipboard(self):
        QGuiApplication.clipboard().setText(self.command)
        InfoBar.success("已复制", "ffmpeg 命令已复制到剪贴板", duration=2000,
                        position=InfoBarPosition.BOTTOM_RIGHT,
                        parent=self.window())
