"""First-run setup for the local Dota 2 connection."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout

from .ui import _button, _card, _subtle


def _paragraph(text, *, muted=False):
    label = _subtle(text) if muted else QLabel(text)
    label.setWordWrap(True)
    return label


class SetupGuide(QDialog):
    """Only explicit completion or skipping accepts the dialog."""

    def __init__(self, actions, parent):
        super().__init__(parent)
        self.actions = actions
        self.install_failed = False
        self.setWindowTitle("迷乱奇境助手 · 首次设置")
        self.resize(640, 380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(16)

        steps = QHBoxLayout()
        self.steps = []
        for number, name in enumerate(("欢迎", "安装 GSI", "Steam 启动项", "使用提示"), 1):
            label = QLabel(f"{number:02d}   {name}")
            self.steps.append(label)
            steps.addWidget(label)
            if number < 4:
                steps.addStretch()
        layout.addLayout(steps)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)

        welcome = self._page("欢迎使用迷乱奇境助手")
        welcome.addWidget(_paragraph(
            "连接 Dota 2 后，助手会自动同步局内英雄、金币和物品，帮你查看预购装备还缺哪些配件。"
        ))
        welcome.addWidget(_paragraph(
            "先安装游戏状态接口（GSI）配置，再到 Steam 添加启动选项。游戏数据只发送到本机。"
        ))
        welcome.addStretch()
        welcome.addWidget(_paragraph("想先看看？跳过后仍可手动选择英雄，稍后在「设置」中配置连接。", muted=True))

        gsi = self._page("安装 GSI 配置")
        gsi.addWidget(_paragraph(
            "点击安装后，助手会在 Steam 游戏库中查找 Dota 2，并在游戏的配置目录中写入或更新助手专用的配置文件。"
        ))
        self.install_button = _button("安装 GSI 配置", self._install, primary=True)
        gsi.addWidget(self.install_button, 0, Qt.AlignmentFlag.AlignLeft)
        gsi.addStretch()
        self.install_status = _paragraph("如果已经为这个助手安装过配置，可以直接继续。", muted=True)
        gsi.addWidget(self.install_status)

        steam = self._page("在 Steam 添加启动选项")
        steam.addWidget(_paragraph("在 Steam 库中右键点击 Dota 2，打开「属性」→「通用」→「启动选项」。"))
        command = QHBoxLayout()
        argument = QLabel("-gamestateintegration")
        argument.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        argument.setObjectName("sectionTitle")
        command.addWidget(argument)
        command.addStretch()
        self.copy_button = _button("复制启动选项", self._copy)
        command.addWidget(self.copy_button)
        steam.addLayout(command)
        steam.addWidget(_paragraph(
            "将上面的参数粘贴到末尾，与已有参数用空格隔开。已添加过就不用重复粘贴。"
        ))
        steam.addStretch()
        steam.addWidget(_paragraph("助手不会修改 Steam。若 Dota 2 正在运行，请退出游戏后重新启动。", muted=True))

        tips = self._page("进入对局后怎么用")
        tips.addWidget(_paragraph("装备预购　确认顶部英雄，或点击「选英雄」。点装备卡加入预购队列，查看缺件和刷新概率。"))
        tips.addWidget(_paragraph("纪念品与技能　点自动识别的纪念品或英雄技能查看强化词条。在「设置」中选择要关注的特惠纪念品。"))
        tips.addWidget(_paragraph("自动读屏　建议使用无边框窗口，让游戏保持在前台。开启 HUD 可在游戏右上角查看预购和强化信息。"))
        tips.addStretch()

        controls = QHBoxLayout()
        self.skip_button = _button("跳过向导", self.accept)
        self.back_button = _button("上一步", lambda: self._show_step(self.pages.currentIndex() - 1))
        self.next_button = _button("下一步", self._advance, primary=True)
        controls.addWidget(self.skip_button)
        controls.addStretch()
        controls.addWidget(self.back_button)
        controls.addWidget(self.next_button)
        layout.addLayout(controls)
        self._show_step(0)

    def _page(self, heading):
        frame, body = _card("settingsCard", margins=(20, 18, 20, 18))
        body.setSpacing(14)
        title = QLabel(heading)
        title.setObjectName("dialogTitle")
        body.addWidget(title)
        self.pages.addWidget(frame)
        return body

    def _show_step(self, index):
        self.pages.setCurrentIndex(index)
        for i, label in enumerate(self.steps):
            label.setObjectName("sectionTitle" if i == index else "")
            label.setProperty("muted", i != index)
            label.style().unpolish(label)
            label.style().polish(label)
        last = index == self.pages.count() - 1
        self.skip_button.setVisible(not last)
        self.back_button.setVisible(index > 0)
        already_installed = index == 1 and self.install_button.isEnabled() and not self.install_failed
        self.next_button.setText("已配置，继续" if already_installed else "完成" if last else "下一步")
        self.next_button.setEnabled(index != 1 or not self.install_failed)
        if index == 1 and self.install_button.isEnabled():
            self.install_button.setFocus()
        elif index == 2:
            self.copy_button.setFocus()
        else:
            self.next_button.setFocus()

    def _advance(self):
        index = self.pages.currentIndex()
        if index == self.pages.count() - 1:
            self.accept()
        else:
            self._show_step(index + 1)

    def _install(self):
        self.install_failed = not self.actions.install_gsi(self)
        if self.install_failed:
            self.install_button.setText("重试安装")
            self.install_status.setText("安装未完成。请根据错误提示处理后重试，也可以跳过向导，稍后在「设置」中安装。")
        else:
            self.install_button.setText("已安装")
            self.install_button.setEnabled(False)
            self.install_status.setText("配置已写入。下一步请在 Steam 中添加启动选项。")
        self.next_button.setText("下一步")
        self.next_button.setEnabled(not self.install_failed)

    def _copy(self):
        self.actions.copy_launch_arg()
        self.copy_button.setText("已复制 · 再次复制")
