"""Qt desktop panel, settings and screenshot calibration."""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QMainWindow, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from .qt_views import AssistantViews, VIEW_STYLE, _HeroSettings
from .screen import NormalizedRect


ATTRIBUTES = {
    "strength": ("力量", "#ffa69d"),
    "agility": ("敏捷", "#a2e5b4"),
    "intelligence": ("智力", "#a5d4ff"),
    "universal": ("全才", "#d2b9fd"),
}

THEME = """
QMainWindow, QDialog, QWidget#assistantRoot { background: #100d19; }
QWidget {
    color: #fff4ed;
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    font-size: 13px;
}
QLabel[muted="true"] { color: #c8b8ce; }
QFrame#banner {
    background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 #201529, stop: 0.7 #24182e, stop: 1 #1a1425);
    border: 1px solid #3c2d4a;
    border-radius: 12px;
}
QFrame#inputs, QFrame#settingsCard {
    background: #1a1425;
    border: 1px solid #3c2d4a;
    border-radius: 9px;
}
QLabel#heroName { font-size: 18px; font-weight: 700; }
QLabel#dialogTitle { font-size: 20px; font-weight: 700; }
QLabel#sectionTitle { color: #ffbd80; font-size: 14px; font-weight: 700; }
QLabel#heroPortrait {
    background: #100d19;
    border: 1px solid #5d486c;
    border-radius: 5px;
}
QPushButton, QToolButton, QComboBox, QAbstractSpinBox, QLineEdit {
    background: #231a30;
    border: 1px solid #5d486c;
    border-radius: 6px;
    padding: 4px 8px;
}
QPushButton, QToolButton { min-height: 24px; }
QPushButton:hover, QToolButton:hover, QComboBox:hover {
    border-color: #b38362;
    color: #ffbd80;
}
QPushButton:focus, QToolButton:focus, QComboBox:focus, QAbstractSpinBox:focus,
QLineEdit:focus { border-color: #ffbd80; }
QPushButton:disabled, QToolButton:disabled { color: #8a788e; }
QPushButton#primaryAction {
    color: #ffbd80;
    background: #382738;
    border-color: #926449;
    font-weight: 700;
}
QPushButton#primaryAction:hover { background: #503449; border-color: #ffbd80; }
QComboBox { min-height: 22px; padding-right: 24px; }
QComboBox::drop-down { width: 22px; border-left: 1px solid #3c2d4a; }
QComboBox QAbstractItemView {
    background: #231a30;
    border: 1px solid #5d486c;
    selection-color: #fff4ed;
    selection-background-color: #593e50;
    outline: 0;
}
QCheckBox { spacing: 6px; }
QCheckBox::indicator {
    width: 13px;
    height: 13px;
    background: #100d19;
    border: 1px solid #826c92;
    border-radius: 3px;
}
QCheckBox::indicator:checked { background: #ffbd80; border-color: #ffbd80; }
QCheckBox::indicator:hover { border-color: #ffbd80; }
QFrame#segments { background: #1a1425; border: 1px solid #3c2d4a; border-radius: 8px; }
QPushButton#segment {
    background: transparent;
    color: #c8b8ce;
    border-color: transparent;
    font-weight: 600;
}
QPushButton#segment:hover, QPushButton#segment:focus { color: #ffbd80; }
QPushButton#segment:focus { border-color: #926449; }
QPushButton#segment:checked { background: #382738; color: #ffbd80; border-color: #73513c; }
QToolButton#heroTile { background: #1a1425; border-color: #3c2d4a; }
QToolButton#heroTile:hover, QToolButton#heroTile:focus, QToolButton#heroTile:checked {
    background: #2c2037;
    border-color: #ffbd80;
}
QToolTip { color: #fff4ed; background: #231a30; border: 1px solid #73513c; padding: 4px; }
"""


def _subtle(text):
    label = QLabel(text)
    label.setProperty("muted", True)
    return label


def _button(text, callback, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        button.setObjectName("primaryAction")
    button.clicked.connect(callback)
    return button


def _card(name, margins=(10, 9, 10, 9)):
    frame = QFrame()
    frame.setObjectName(name)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(*margins)
    return frame, layout


class AssistantUI(QMainWindow):
    status_changed = Signal(str)

    def __init__(self, actions, assets_root):
        super().__init__()
        self.actions = actions
        self.assets_root = Path(assets_root)
        self._icons = {}
        self._closing = False
        self._displayed_hero = None
        self._hero_settings_dialog = None
        self.setWindowTitle("Dota 2 迷乱奇境助手")
        self.resize(940, 680)
        self.setMinimumSize(760, 560)
        self.setStyleSheet(THEME)

        root = QWidget()
        root.setObjectName("assistantRoot")
        self.setCentralWidget(root)
        body = QVBoxLayout(root)
        body.setContentsMargins(14, 12, 14, 9)
        body.setSpacing(8)
        body.addWidget(self._banner())
        body.addWidget(self._inputs())

        self.views = AssistantViews(actions, self.icon)
        body.addWidget(self._navigation())
        body.addWidget(self.views, 1)

        footer = QHBoxLayout()
        self.status = _subtle("")
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        body.addLayout(footer)

    def _banner(self):
        frame = QFrame()
        frame.setObjectName("banner")
        row = QHBoxLayout(frame)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(8)

        self.hero_face = QLabel()
        self.hero_face.setObjectName("heroPortrait")
        self.hero_face.setFixedSize(50, 38)
        self.hero_face.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.hero_face)

        identity = QVBoxLayout()
        identity.setSpacing(1)
        self.hero_name = QLabel("英雄")
        self.hero_name.setObjectName("heroName")
        identity.addWidget(self.hero_name)
        self.hero_attribute = QLabel()
        identity.addWidget(self.hero_attribute)
        row.addLayout(identity)
        row.addWidget(_button("选英雄", self._pick_hero))
        self.collection_button = _button("收集", self._open_collection)
        row.addWidget(self.collection_button)
        row.addStretch()

        self.connection_dot = QFrame()
        self.connection_dot.setFixedSize(8, 8)
        row.addWidget(self.connection_dot)
        self.connection_label = _subtle("等待 GSI")
        row.addWidget(self.connection_label)
        row.addSpacing(9)
        self.hud_button = _button("开启 HUD", self._toggle_hud)
        self.hud_button.setToolTip(
            "在游戏右上角显示下一轮、已拥有纪念品、预购缺件与关注强化概率。\n"
            "鼠标可穿透，关闭不影响自动读屏和商店高亮。"
        )
        row.addWidget(self.hud_button)
        row.addWidget(_button("读屏", self.actions.read_screen, primary=True))
        row.addWidget(_button("设置", self.actions.open_settings))
        return frame

    def _toggle_hud(self):
        self.actions.toggle_hud()
        self.hud_button.setText("关闭 HUD" if self.actions.hud_mode else "开启 HUD")

    def _open_hero_settings(self):
        if self._hero_settings_dialog is None:
            self._hero_settings_dialog = HeroSettingsDialog(self.actions, self.icon, self)
        dialog = self._hero_settings_dialog
        dialog.page.tabs.setCurrentIndex(0)
        dialog.page._locate_current()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _inputs(self):
        frame = QFrame()
        frame.setObjectName("inputs")
        row = QHBoxLayout(frame)
        row.setContentsMargins(9, 6, 9, 6)
        row.setSpacing(7)
        self.current = QComboBox()
        self.current.addItem("未开始", 0)
        self.following = QComboBox()
        self.following.addItem("自动", None)
        for stage in self.actions.data["stages"]:
            index, label = stage["index"], stage["name"]
            self.current.addItem(label, index)
            self.following.addItem(label, index)
        for box in (self.current, self.following):
            box.setMinimumWidth(110)
        self.following.setMinimumWidth(157)
        self.current.activated.connect(lambda index: self.actions.set_input("current_stage", self.current.itemData(index)))
        self.following.activated.connect(lambda index: self.actions.set_input("next_override", self.following.itemData(index)))

        self.gold = QSpinBox()
        self.gold.setRange(0, 999_999_999)
        self.gold.setMinimumWidth(83)
        self.luck = QDoubleSpinBox()
        self.luck.setDecimals(2)
        self.luck.setRange(0, 99_999)
        self.luck.setMinimumWidth(82)
        self.ascension = QSpinBox()
        self.ascension.setRange(0, 999)
        self.ascension.setMinimumWidth(56)
        numbers = (("gold", self.gold), ("luck", self.luck), ("ascension", self.ascension))
        for name, field in numbers:
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda value, name=name: self.actions.set_input(name, value))

        row.addStretch(1)
        for label, field in (("当前", self.current), ("下一轮", self.following), ("金币", self.gold),
                             ("运气 %", self.luck), ("升格", self.ascension)):
            caption = _subtle(label)
            caption.setBuddy(field)
            row.addWidget(caption)
            row.addWidget(field)
        row.addStretch(1)
        return frame

    def _navigation(self):
        frame = QFrame()
        frame.setObjectName("segments")
        row = QHBoxLayout(frame)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(3)
        self.navigation = QButtonGroup(self)
        titles = ("装备预购", "纪念品与技能", "未收集")
        for index, title in enumerate(titles):
            button = _button(title, lambda checked, index=index: self.views.set_page(index) if checked else None)
            button.setObjectName("segment")
            button.setCheckable(True)
            button.setChecked(index == 0)
            self.navigation.addButton(button, index)
            row.addWidget(button, 1)
        self.views.stack.currentChanged.connect(
            lambda index: self.navigation.button(index).setChecked(True)
        )
        return frame

    def _open_collection(self):
        dialog = CollectionDialog(self)
        dialog.exec()

    def _pick_hero(self):
        picker = QDialog(self)
        picker.setWindowTitle("选择英雄")
        layout = QVBoxLayout(picker)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)
        heroes = self.actions.data["heroes"]
        selected = self.actions.hero_key
        for attribute, (label, color) in ATTRIBUTES.items():
            heading = QLabel(label)
            heading.setStyleSheet(f"color: {color}; font-weight: 700;")
            layout.addWidget(heading)
            tiles = QGridLayout()
            tiles.setSpacing(6)
            group = ((key, hero) for key, hero in heroes.items() if hero["attribute"] == attribute)
            for index, (key, hero) in enumerate(group):
                tile = QToolButton()
                tile.setObjectName("heroTile")
                targets = self.actions.missing_for(key)
                tile.setText(hero["name"] + (f" · {len(targets)}" if targets else ""))
                tile.setToolTip("、".join(map(self.actions.item_name, sorted(targets))) or hero["name"])
                if targets:
                    tile.setStyleSheet("QToolButton#heroTile { color:#ffda77; border:1px solid #b48138; }"
                                       "QToolButton#heroTile:checked { background:#604124; }")
                tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                tile.setFixedSize(96, 60)
                tile.setIcon(QIcon(self.icon(hero.get("icon"), 60, 33)))
                tile.setIconSize(QSize(60, 33))
                tile.setCheckable(True)
                tile.setChecked(key == selected)
                tile.setCursor(Qt.CursorShape.PointingHandCursor)
                tile.clicked.connect(lambda _checked, key=key: self._select_hero(picker, key))
                tiles.addWidget(tile, index // 8, index % 8)
            tiles.setColumnStretch(8, 1)
            layout.addLayout(tiles)
        picker.exec()

    def _select_hero(self, picker, key):
        picker.accept()
        self.actions.set_hero(key)

    def refresh_header(self):
        actions = self.actions
        if self._hero_settings_dialog is not None and self._hero_settings_dialog.isVisible():
            self._hero_settings_dialog.page.refresh()
        self.navigation.button(2).setText(f"未收集 · {len(actions.collection_missing)}")
        missing = actions.missing_for(actions.hero_key)
        self.collection_button.setText(f"收集 · 缺{len(missing)}" if missing else "收集")
        self.collection_button.setStyleSheet("color:#ffda77; border:1px solid #b48138;" if missing else "")
        self.collection_button.setToolTip("、".join(map(actions.item_name, sorted(missing))) or "管理纪念品收集清单")
        if self._displayed_hero != actions.hero_key:
            self._displayed_hero = actions.hero_key
            hero = actions.data["heroes"][actions.hero_key]
            attribute, color = ATTRIBUTES[hero["attribute"]]
            self.hero_face.setPixmap(self.icon(hero.get("icon"), 48, 36))
            self.hero_name.setText(hero["name"])
            self.hero_name.setStyleSheet(f"color: {color};")
            self.hero_attribute.setText(attribute)
            self.hero_attribute.setStyleSheet(f"color: {color};")

        if actions.gsi_connected:
            dot_color = "#a2e5b4"
        elif actions.connection == "GSI 令牌不匹配":
            dot_color = "#ff7a7a"
        else:
            dot_color = "#827889"
        self.connection_dot.setStyleSheet(f"background: {dot_color}; border-radius: 4px;")
        self.connection_label.setText(actions.connection)
        next_name = actions.stage_names.get(actions.next_stage, "已结束")
        self.following.setItemText(0, f"自动 · {next_name}")
        selections = ((self.current, actions.current_stage), (self.following, actions.next_override))
        for combo, value in selections:
            index = combo.findData(value)
            if combo.currentIndex() != index:
                with QSignalBlocker(combo):
                    combo.setCurrentIndex(max(index, 0))
        for field, value in ((self.gold, actions.gold), (self.luck, actions.luck),
                             (self.ascension, actions.ascension)):
            if field.value() != value:
                with QSignalBlocker(field):
                    field.setValue(value)

    def set_status(self, text):
        self.status.setText(text)
        self.status_changed.emit(text)

    def set_topmost(self, topmost):
        flag = Qt.WindowType.WindowStaysOnTopHint
        if bool(self.windowFlags() & flag) != topmost:
            visible = self.isVisible()
            self.setWindowFlag(flag, topmost)
            if visible:
                self.show()

    def icon(self, path, width=36, height=24):
        if not path:
            return QPixmap()
        dpr = self.devicePixelRatioF()
        key = path, width, height, dpr
        if key not in self._icons:
            pixmap = QPixmap(str(self.assets_root / path))
            if not pixmap.isNull():
                size = QSize(round(width * dpr), round(height * dpr))
                pixmap = pixmap.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                pixmap.setDevicePixelRatio(dpr)
            self._icons[key] = pixmap
        return self._icons[key]

    def closeEvent(self, event):
        if not self._closing:
            self._closing = True
            self.actions.close()
        super().closeEvent(event)


class CollectionDialog(QDialog):
    """Edit only the independent checklist, never the user's watch stars."""

    def __init__(self, parent):
        super().__init__(parent)
        self.initial_missing = set(parent.actions.collection_missing)
        self.setWindowTitle("纪念品收集")
        self.resize(630, 600)
        self.actions = a = parent.actions
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setObjectName("dialogTitle")
        layout.addWidget(self.summary)
        layout.addWidget(_subtle("勾选未收集的纪念品，识别到持有后自动划掉。误记可在「未收集」页撤销。"))
        self.enabled = QCheckBox("仅在商店中高亮未收集的纪念品")
        self.enabled.setChecked(a.collection_enabled)
        layout.addWidget(self.enabled)
        filters = QHBoxLayout()
        self.hero = QComboBox()
        self.hero.addItem("全部英雄", "")
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索纪念品或英雄")
        self.only = QCheckBox("仅未收集")
        self.only.setChecked(bool(a.collection_missing))
        for control in (self.hero, self.search, self.only):
            filters.addWidget(control)
        layout.addLayout(filters)
        self.listing = QListWidget()
        self.listing.setIconSize(QSize(36, 36))
        self.listing.setStyleSheet("QListWidget {background:#191423; border:1px solid #453553;}"
                                   "QListWidget::item {padding:5px;} QListWidget::item:selected {background:#493651;}")
        layout.addWidget(self.listing)
        self.rows = {}
        owners = {k: [] for k in a.data["relics"]}
        heroes = a.data["heroes"]
        for key, hero in sorted(heroes.items(), key=lambda pair: -len(a.missing_for(pair[0]))):
            self.hero.addItem(hero["name"] + ("（当前）" if key == a.hero_key else ""), key)
            for field in ("relic", "flex"):
                for k in hero[field]:
                    if k in owners:
                        owners[k].append((key, hero["name"] + ("（补充）" if field == "flex" else "")))
        for key in sorted(owners, key=lambda k: (k not in a.collection_missing,
                                                 a.hero_key not in dict(owners[k]), a.item_name(k))):
            record = a.data["relics"][key]
            names = "、".join(name for _, name in owners[key])
            label = names if len(owners[key]) <= 2 else f"共享 · {len(owners[key])} 位英雄"
            row = QListWidgetItem(QIcon(parent.icon(record["icon"], 36, 36)),
                                  f'{record["name"]}    {label}', self.listing)
            row.setToolTip(names + "\n" + record.get("description", ""))
            row.setCheckState(Qt.Checked if key in a.collection_missing else Qt.Unchecked)
            self.rows[key] = (row, dict(owners[key]), (row.text() + names + record.get("english", "")).casefold())
        self.hero.currentIndexChanged.connect(self.filter_rows)
        self.only.toggled.connect(self.filter_rows)
        self.search.textChanged.connect(self.filter_rows)
        self.listing.itemChanged.connect(self.filter_rows)
        footer = QHBoxLayout()
        footer.addWidget(_subtle("共享纪念品可悬停查看全部英雄。"))
        footer.addStretch()
        footer.addWidget(_button("取消", self.reject))
        footer.addWidget(_button("保存清单", self.save, primary=True))
        layout.addLayout(footer)
        self.filter_rows()

    def filter_rows(self):
        hero = self.hero.currentData()
        query = self.search.text().strip().casefold()
        count = visible = 0
        for row, owners, text in self.rows.values():
            checked = row.checkState() == Qt.Checked
            count += checked
            show = (not hero or hero in owners) and query in text and (checked or not self.only.isChecked())
            row.setHidden(not show)
            visible += bool(show)
        self.summary.setText(f"未收集 {count} / {len(self.rows)}    ·    当前显示 {visible} 件")

    def save(self):
        try:
            # Merge only edits so a live pickup during this dialog is not undone.
            checked = {k for k, (row, _, _) in self.rows.items() if row.checkState() == Qt.Checked}
            added = checked - self.initial_missing
            removed = self.initial_missing - checked
            self.actions.save_collection((self.actions.collection_missing - removed) | added,
                                         self.enabled.isChecked())
        except OSError as exc:
            QMessageBox.warning(self, "清单未保存", str(exc))
            return
        self.accept()


class HeroSettingsDialog(QDialog):
    def __init__(self, actions, icon, parent):
        super().__init__(parent)
        self.setWindowTitle("英雄设置 · 关注纪念品与强化词条")
        self.setStyleSheet(THEME + VIEW_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        self.page = _HeroSettings(actions, icon)
        layout.addWidget(self.page, 1)
        layout.addWidget(_button("关闭", self.reject), alignment=Qt.AlignmentFlag.AlignRight)
        available = parent.screen().availableGeometry()
        self.resize(min(1000, available.width() - 40), min(720, available.height() - 60))


class SettingsDialog(QDialog):
    def __init__(self, actions, parent):
        super().__init__(parent)
        self.setWindowTitle("迷乱奇境助手设置")
        self.setMinimumWidth(450)
        body = QVBoxLayout(self)
        body.setContentsMargins(14, 12, 14, 12)
        body.setSpacing(10)
        title = QLabel("设置")
        title.setObjectName("dialogTitle")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(_button("安装引导", actions.open_guide))
        header.addWidget(_button("关注纪念品与词条", parent._open_hero_settings, primary=True))
        body.addLayout(header)

        connection, controls = self._section("游戏连接")
        controls.addWidget(_button("安装 GSI 配置", lambda: actions.install_gsi(self)), 0, 0)
        controls.addWidget(_button("复制 Steam 启动选项", actions.copy_launch_arg), 0, 1)
        controls.addWidget(_button("载入离线演示", actions.load_demo), 1, 0)
        controls.addWidget(_button("恢复 GSI 输入", actions.resume_gsi), 1, 1)
        body.addWidget(connection)

        capture, controls = self._section("读屏与显示")
        for i, (key, label) in enumerate((
            ("auto_scan", "游戏前台自动读屏"),
            ("highlight_enabled", "游戏内高亮"),
            ("topmost", "面板置顶"),
        )):
            checkbox = QCheckBox(label)
            checkbox.setChecked(bool(getattr(actions, key)))
            checkbox.toggled.connect(lambda value, key=key: actions.set_setting(key, value))
            controls.addWidget(checkbox, i, 0)
        slots = QComboBox()
        for label, value in (("自动识别", 0), ("固定 3 个成品槽", 3), ("固定 4 个成品槽", 4)):
            slots.addItem(label, value)
        slots.setCurrentIndex(max(0, slots.findData(actions.slot_override)))
        slots.activated.connect(lambda index: actions.set_setting("slot_override", slots.itemData(index)))
        controls.addWidget(_subtle("商店布局"), 1, 1)
        controls.addWidget(slots, 2, 1)
        controls.addWidget(_button("开始校准", actions.begin_calibration, primary=True), 3, 0)
        controls.addWidget(_button("清除校准", actions.clear_calibration), 3, 1)
        controls.addWidget(_subtle("校准开始后请在 3 秒内切回 Dota 2 并打开商店。"), 4, 0, 1, 2)
        body.addWidget(capture)

        status = _subtle(parent.status.text())
        status.setWordWrap(True)
        parent.status_changed.connect(status.setText)
        body.addWidget(status)
        body.addWidget(_button("关闭", self.accept), alignment=Qt.AlignmentFlag.AlignRight)

    @staticmethod
    def _section(title):
        frame, body = _card("settingsCard")
        label = QLabel(title)
        label.setObjectName("sectionTitle")
        body.addWidget(label)
        controls = QGridLayout()
        controls.setSpacing(6)
        controls.setColumnStretch(0, 1)
        controls.setColumnStretch(1, 1)
        body.addLayout(controls)
        return frame, controls


class _CalibrationCanvas(QWidget):
    region_changed = Signal(object)

    def __init__(self, image, rectangles, labels):
        super().__init__()
        image = image.convert("RGB")
        width, height = image.size
        self.preview = QPixmap.fromImage(QImage(image.tobytes(), width, height, width * 3,
                                               QImage.Format.Format_RGB888).copy())
        self.rectangles = rectangles
        self.labels = labels
        self.selected = "product_1"
        self.start = None
        self.end = None
        self.setMinimumSize(420, 245)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _image_bounds(self):
        size = self.preview.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                      size.width(), size.height())

    @staticmethod
    def _clamp(position, bounds):
        return QPointF(min(bounds.right(), max(bounds.left(), position.x())),
                       min(bounds.bottom(), max(bounds.top(), position.y())))

    def mousePressEvent(self, event):
        bounds = self._image_bounds()
        if event.button() == Qt.MouseButton.LeftButton and bounds.contains(event.position()):
            self.start = self.end = event.position()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.end = self._clamp(event.position(), self._image_bounds())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        bounds = self._image_bounds()
        box = QRectF(self.start, self._clamp(event.position(), bounds)).normalized()
        self.start = self.end = None
        if box.width() >= 4 and box.height() >= 4:
            self.region_changed.emit(NormalizedRect(
                (box.left() - bounds.left()) / bounds.width(), (box.top() - bounds.top()) / bounds.height(),
                box.width() / bounds.width(), box.height() / bounds.height(),
            ))
        self.update()

    def paintEvent(self, event):
        bounds = self._image_bounds()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#100d19"))
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(bounds, self.preview, QRectF(self.preview.rect()))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for key, rect in self.rectangles.items():
            color = QColor("#ffbd80" if key.startswith(("product_", "limited_")) else "#a2e5b4")
            x, y, w, h = rect.as_list()
            region = QRectF(bounds.x() + x * bounds.width(), bounds.y() + y * bounds.height(),
                            w * bounds.width(), h * bounds.height())
            painter.setPen(QPen(QColor("#100d19"), 4))
            painter.drawRect(region)
            painter.setPen(QPen(color, 2 if key == self.selected else 1))
            painter.drawRect(region)
            caption = self.labels.get(key, key)
            font = painter.fontMetrics()
            tag = QRectF(region.left(), region.top(), font.horizontalAdvance(caption) + 10, font.height() + 3)
            painter.fillRect(tag, QColor("#100d19"))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, caption)
        if self.start is not None:
            painter.setPen(QPen(QColor("#fff4ed"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(self.start, self.end).normalized())


class CalibrationDialog(QDialog):
    REGIONS = {
        "product_1": "成品 1", "product_2": "成品 2", "product_3": "成品 3", "product_4": "成品 4",
        "limited_1": "特惠 1", "limited_2": "特惠 2",
        "round_foreground": "战斗关卡文字", "round_background": "后台关卡文字",
    }

    def __init__(self, parent, image, rectangles, on_save):
        super().__init__(parent)
        self.setWindowTitle("商店与关卡截图校准")
        self.setModal(True)
        self.rectangles = {key: NormalizedRect.from_value(value) for key, value in rectangles.items()}
        self.labels = dict(self.REGIONS)
        self.labels.update((key, f"小图标 {key[6:]}") for key in sorted(rectangles) if key.startswith("small_"))
        self.on_save = on_save

        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.selector = QComboBox()
        for key, label in self.labels.items():
            self.selector.addItem(label, key)
        row.addWidget(self.selector)
        row.addWidget(_button("添加小图标", self._add_small))
        row.addWidget(_button("清除选区", self._remove))
        row.addStretch()
        row.addWidget(_button("取消", self.reject))
        row.addWidget(_button("保存", self._save, primary=True))
        layout.addLayout(row)
        layout.addWidget(_subtle("选择一个区域，然后在截图上拖动框选单个图标或关卡文字。"))
        self.canvas = _CalibrationCanvas(image, self.rectangles, self.labels)
        layout.addWidget(self.canvas, 1)
        self.selector.currentIndexChanged.connect(self._selection_changed)
        self.canvas.region_changed.connect(self._set_region)

        available = parent.screen().availableGeometry()
        self.resize(min(1040, available.width() - 70), min(700, available.height() - 95))

    def _selection_changed(self):
        self.canvas.selected = self.selector.currentData()
        self.canvas.update()

    def _add_small(self):
        index = 1
        while f"small_{index}" in self.labels:
            index += 1
        key = f"small_{index}"
        self.labels[key] = f"小图标 {index}"
        self.selector.addItem(self.labels[key], key)
        self.selector.setCurrentIndex(self.selector.count() - 1)

    def _remove(self):
        self.rectangles.pop(self.selector.currentData(), None)
        self.canvas.update()

    def _set_region(self, rect):
        self.rectangles[self.selector.currentData()] = rect

    def _save(self):
        self.on_save(dict(self.rectangles))
        self.accept()
