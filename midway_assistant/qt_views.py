"""The Midway assistant pages and their lightweight card layouts."""

from collections import defaultdict
from functools import partial

from PySide6.QtCore import QRect, QSize, QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLayout, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTabWidget, QVBoxLayout,
    QWidget,
)

from .augment_model import SKILL_POOLS, TIERS
from .shop_model import CORE_PREORDER_COUNT, MAX_PREORDER_ITEMS


TEXT = "#fff4ed"
MUTED = "#c8b8ce"
PEACH = "#ffbd80"
GOLD = "#ffe06a"
CYAN = "#52ffcd"
LAVENDER = "#d2b9fd"
TIER_LABELS = ("普通", "罕见", "稀有", "传说")
TIER_COLORS = ("#d6cadd", "#a5e6bd", "#98d4ff", "#ffbe85")
POOL_LABELS = {
    "standard": "英雄技能", "shard": "魔晶", "scepter": "神杖",
    "scepter_only": "神杖专属", "souvenir": "纪念品", "item": "通用物品",
    "eldritch": "邪异", "event": "奇遇",
}
LOCK_LABELS = {
    "not_in_item_pool": "不在通用物品池", "requires_active_item": "需要主动装备",
    "requires_souvenir": "需要对应纪念品", "requires_shard": "需要魔晶",
    "requires_scepter": "需要神杖", "separate_source": "独立获取途径",
    "drop_disabled": "禁用掉落", "tier_unavailable": "当前阶级未开放",
    "no_eligible_affix": "暂无可出现词条",
}

VIEW_STYLE = """
QScrollArea#dcScroll, QWidget#dcScrollBody, QWidget#dcScrollViewport {
    background: #100d19;
}
QPlainTextEdit#dcDetails {
    background: #1a1425;
    border: 1px solid #3c2d4a;
    border-radius: 6px;
    color: #fff4ed;
}
QScrollBar:vertical { width: 9px; background: #1a1425; }
QScrollBar::handle:vertical {
    min-height: 24px;
    background: #5d486c;
    border-radius: 4px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QFrame#dcCard, QPushButton#dcCard {
    background-color: #231a30;
    border: 1px solid #3c2d4a;
    border-radius: 9px;
}
QPushButton#dcCard {
    padding: 0px;
}
QPushButton#dcCard:hover, QPushButton#dcCard:focus {
    background-color: #2e213e;
    border-color: #5d486c;
}
QFrame#dcCard[dcState="watched"], QPushButton#dcCard[dcState="watched"] {
    background-color: #30253a;
    border-color: #c6a75c;
}
QPushButton#dcCard[dcState="owned"] {
    background-color: #332547;
    border-color: #a98ad0;
}
QPushButton#dcCard[dcState="detected"] {
    background-color: #2a2540;
    border-color: #58baaa;
}
QPushButton#dcCard[dcState="watched"]:hover,
QPushButton#dcCard[dcState="owned"]:hover,
QPushButton#dcCard[dcState="detected"]:hover {
    background-color: #3b2c4c;
}
QLabel#dcBadge {
    background-color: #312645;
    border-radius: 6px;
    padding: 3px 6px;
    font-weight: 600;
}
QLabel#dcBadge[dcState="detected"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #234742, stop:1 #453060);
}
QPushButton#dcCompact { padding: 1px 5px; min-width: 20px; min-height: 22px; }
QPushButton#dcStar[dcState="watched"] {
    color: #ffe06a;
    border-color: #9f8050;
    background-color: #362a36;
}
QPushButton#dcStar { padding: 1px 6px; min-width: 22px; min-height: 23px; }
QPushButton#dcRelicTab {
    background-color: #1c1529;
    border: 1px solid #3c2d4a;
    border-radius: 8px;
    padding: 0px;
}
QPushButton#dcRelicTab:hover {
    background-color: #291e3a;
    border-color: #6b5280;
}
QPushButton#dcRelicTab[dcState="active"] {
    background-color: #342549;
    border: 1.5px solid #52ffcd;
}
QPushButton#dcRelicTab[dcState="active_manual"] {
    background-color: #36264d;
    border: 1.5px solid #d2b9fd;
}
QPushButton#dcSkillTab {
    background-color: #1c1529;
    border: 1px solid #3c2d4a;
    border-radius: 8px;
    padding: 0px;
    min-height: 56px;
    max-height: 56px;
}
QPushButton#dcSkillTab:hover {
    background-color: #291e3a;
    border-color: #6b5280;
}
QPushButton#dcSkillTab[dcState="active"] {
    background-color: #342549;
    border: 1.5px solid #52ffcd;
}
QPushButton#dcHeroCard {
    background-color: #231a30;
    border: 1px solid #3c2d4a;
    border-radius: 9px;
    padding: 0px;
    min-height: 56px;
    max-height: 56px;
}
QPushButton#dcHeroCard:hover, QPushButton#dcHeroCard:focus {
    background-color: #2e213e;
    border-color: #5d486c;
}
QPushButton#dcHeroCard[dcState="owned"] {
    background-color: #332547;
    border: 1.5px solid #a98ad0;
}
QPushButton#dcHeroCard[dcState="owned"]:hover {
    background-color: #3b2c4c;
}
QTabWidget#dcHeroTabs::pane {
    border: 1px solid #3c2d4a;
    background: #100d19;
}
QTabWidget#dcHeroTabs QTabBar::tab {
    color: #c8b8ce;
    background: #1c1529;
    padding: 6px 16px;
    border: 1px solid #3c2d4a;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    margin-right: 3px;
}
QTabWidget#dcHeroTabs QTabBar::tab:selected,
QTabWidget#dcHeroTabs QTabBar::tab:hover {
    color: #ffbd80;
    background: #30253a;
}
"""


def _percent(value):
    return f"{value:.2%}"


def _money(value):
    return f"{value:,.0f} 金" if value is not None else "—"


def _layout(widget, horizontal=False, margin=0, spacing=6):
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


def _label(text="", color=TEXT, *, bold=False, wrap=False):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setStyleSheet(f"color: {color}; background: transparent;{' font-weight: 600;' if bold else ''}")
    label.setWordWrap(wrap)
    return label


class _Title(QLabel):
    def __init__(self, title, color=TEXT, *, bold=True):
        super().__init__()
        self.title = title
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(20)
        self.setStyleSheet(f"color: {color}; background: transparent;{' font-weight: 600;' if bold else ''}")
        self.setText(title)

    def sizeHint(self):
        return QSize(max(60, self.fontMetrics().horizontalAdvance(self.title)), max(20, self.fontMetrics().height() + 2))

    def minimumSizeHint(self):
        return QSize(32, max(20, self.fontMetrics().height() + 2))

    def resizeEvent(self, event):
        self.setText(self.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, max(16, self.width())))
        super().resizeEvent(event)


def _badge(text, color=MUTED, state=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName("dcBadge")
    label.setProperty("dcState", state)
    label.setStyleSheet(f"color: {color};")
    return label


def _skill_icon_path(key):
    if key == "mars_dauntless_dc":
        return "assets/heroes/mars.png"
    return f"assets/skills/{key}.png"


def _affix_icon_path(data, record):
    targets = record.get("targetKeys", ())
    if record["pool"] in SKILL_POOLS:
        return _skill_icon_path(targets[0]) if targets else None
    if record["pool"] == "item":
        return f"assets/affixes/{record['id']}.png"
    for key in targets:
        target = data["relics"].get(key) or data["items"].get(key)
        if target and target.get("icon"):
            return target["icon"]
    return None


def _icon(icon, path, width, height):
    image = QLabel()
    image.setFixedSize(width, height)
    image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    pixmap = icon(path, width, height) if path else None
    if pixmap is not None and not pixmap.isNull():
        image.setPixmap(pixmap)
    else:
        image.setText("◇")
        image.setStyleSheet("color: #d2b9fd; background-color: #312645; border-radius: 4px;")
    return image


class _LayoutButton(QPushButton):
    def sizeHint(self):
        layout = self.layout()
        return layout.sizeHint() + QSize(2, 2) if layout is not None else super().sizeHint()

    def minimumSizeHint(self):
        layout = self.layout()
        return layout.minimumSize() + QSize(2, 2) if layout is not None else super().minimumSizeHint()


def _button(text, action, *, compact=False):
    button = _LayoutButton(text)
    if compact:
        button.setObjectName("dcCompact")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda _checked=False: action())
    return button


def _card(state="", action=None):
    card = QFrame() if action is None else _button("", action)
    card.setObjectName("dcCard")
    card.setProperty("dcState", state)
    card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    return card


def _tile_content(card):
    content = QWidget()
    content.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    _layout(card).addWidget(content)
    return content


def _right_click(widget, action):
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    widget.customContextMenuRequested.connect(lambda _position: action())


def _matches(query, key, *values):
    return query in " ".join((key, *(str(value) for value in values if value))).casefold()


def _clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


class _Tiles(QLayout):
    """Lay out equal cards with columns determined by the current viewport."""

    def __init__(self, parent, card_width, card_height):
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(8)
        self.cards = []
        self.card_width = card_width
        self.card_height = card_height

    def addItem(self, item):
        self.cards.append(item)
        self.invalidate()

    def count(self):
        return len(self.cards)

    def itemAt(self, index):
        return self.cards[index] if 0 <= index < self.count() else None

    def takeAt(self, index):
        if 0 <= index < self.count():
            item = self.cards.pop(index)
            self.invalidate()
            return item
        return None

    def minimumSize(self):
        return QSize(self.card_width, self.card_height if self.cards else 0)

    def sizeHint(self):
        width = 3 * self.card_width + 2 * self.spacing()
        return QSize(width, self.heightForWidth(width))

    def hasHeightForWidth(self):
        return True

    def _columns(self, width):
        return max(1, (width + self.spacing()) // (self.card_width + self.spacing()))

    def heightForWidth(self, width):
        columns = self._columns(width)
        rows = (self.count() + columns - 1) // columns
        return rows * self.card_height + max(0, rows - 1) * self.spacing()

    def setGeometry(self, rect):
        super().setGeometry(rect)
        columns, gap = self._columns(rect.width()), self.spacing()
        usable = rect.width() - gap * (columns - 1)
        for index, item in enumerate(self.cards):
            row, column = divmod(index, columns)
            left = column * usable // columns
            right = (column + 1) * usable // columns
            item.setGeometry(QRect(
                rect.x() + left + column * gap,
                rect.y() + row * (self.card_height + gap),
                right - left, self.card_height,
            ))


class _Grid(QWidget):
    def __init__(self, card_width, card_height):
        super().__init__()
        self.tiles = _Tiles(self, card_width, card_height)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumWidth(card_width)

    def heightForWidth(self, width):
        return self.tiles.heightForWidth(width)

    def sizeHint(self):
        width = self.width() if self.width() >= self.tiles.card_width else self.tiles.sizeHint().width()
        return QSize(width, self.tiles.heightForWidth(width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.updateGeometry()

    def replace(self, cards):
        _clear(self.tiles)
        for card in cards:
            self.tiles.addWidget(card)
        self.updateGeometry()


class _Section(QWidget):
    def __init__(self, title, card_width=None, card_height=None, *, heading_action=None):
        super().__init__()
        self.title = title
        body = _layout(self, spacing=8)
        self.heading = _label(title, PEACH, bold=True)
        if heading_action is None:
            body.addWidget(self.heading)
        else:
            header = QWidget()
            line = _layout(header, horizontal=True)
            line.addWidget(self.heading, 1)
            line.addWidget(heading_action)
            body.addWidget(header)
        self.intro = QWidget()
        self.extra = _layout(self.intro, horizontal=True)
        body.addWidget(self.intro)
        self.intro.hide()
        if card_width is None:
            rows = QWidget()
            self.rows = _layout(rows)
        else:
            self.grid = rows = _Grid(card_width, card_height)
        body.addWidget(rows)
        self.empty = _label("没有符合条件的结果", MUTED)
        body.addWidget(self.empty)

    def replace(self, cards, empty="没有符合条件的结果", *, show_count=True):
        self.heading.setText(f"{self.title}  ·  {len(cards)}" if show_count else self.title)
        self.empty.setText(empty)
        self.empty.setVisible(not cards)
        if hasattr(self, "grid"):
            self.grid.setVisible(bool(cards))
            self.grid.replace(cards)
        else:
            _clear(self.rows)
            for card in cards:
                self.rows.addWidget(card)


class _Scroll(QScrollArea):
    def __init__(self, *, list_mode=False):
        super().__init__()
        self.setObjectName("dcScroll")
        self.viewport().setObjectName("dcScrollViewport")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("dcScrollBody")
        outer = _layout(content, spacing=0)
        outer.setContentsMargins(1, 3, 7, 8)
        if list_mode:
            outer.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.body_widget = QWidget()
        self.body_widget.setObjectName("dcScrollBody")
        self.body = _layout(self.body_widget, spacing=10 if list_mode else 12)
        if list_mode:
            self.body.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        outer.addWidget(self.body_widget)
        outer.addStretch(1)
        self.setWidget(content)
        self.restore_timer = QTimer(self, interval=0, singleShot=True)
        self.restore_timer.timeout.connect(self._restore_position)
        self.position = 0

    def save_position(self):
        if not self.restore_timer.isActive():
            self.position = self.verticalScrollBar().value()

    def restore_position(self):
        self.restore_timer.start()

    def _restore_position(self):
        self.verticalScrollBar().setValue(self.position)


class _Details(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setMinimumSize(460, 320)
        self.resize(550, 400)
        body = _layout(self, margin=12)
        self.text = QPlainTextEdit()
        self.text.setObjectName("dcDetails")
        self.text.setReadOnly(True)
        body.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        buttons.rejected.connect(self.close)
        body.addWidget(buttons)

    def update_text(self, title, body):
        self.setWindowTitle(title)
        if self.text.toPlainText() != body:
            position = self.text.verticalScrollBar().value()
            self.text.setPlainText(body)
            self.text.verticalScrollBar().setValue(position)


class _Equipment(QWidget):
    def __init__(self, actions, icon):
        super().__init__()
        self.actions, self.icon = actions, icon
        self.signature = None
        self.detail_key = None
        self.details = None
        self.preorder_by_item = {}
        body = _layout(self)
        toolbar = QWidget()
        controls = _layout(toolbar, horizontal=True)
        self.filter = QComboBox()
        self.filter.addItems(("全部装备", "已预购"))
        self.filter.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.filter)
        self.search = QLineEdit(placeholderText="搜索装备、古董或限时特惠")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        controls.addWidget(self.search, 1)
        self.manual = QCheckBox("手动刷新权重")
        self.manual.clicked.connect(partial(actions.set_input, "manual_refresh"))
        controls.addWidget(self.manual)
        body.addWidget(toolbar)
        self.summary = _label(color=MUTED)
        body.addWidget(self.summary)
        self.scroll = _Scroll()
        body.addWidget(self.scroll, 1)
        self.preorder_clear = _button("清空预购", actions.clear_preorder_items, compact=True)
        self.preorder = _Section("预购队列", 300, 102, heading_action=self.preorder_clear)
        self.antique = _Section("古董池", 204, 72)
        self.regular = _Section("常规装备池", 204, 72)
        self.limited = _Section("限时特惠", 220, 72)
        self.limited.intro.show()
        self.classes = {}
        for key, name in (
            ("equipment", "装备"), ("souvenir", "纪念品"),
            ("shard", "魔晶"), ("augment_tool", "强化工具"),
        ):
            chip = _badge(name, LAVENDER)
            self.limited.extra.addWidget(chip)
            self.classes[key] = (name, chip)
        self.limited.extra.addStretch()
        for section in (self.preorder, self.antique, self.regular, self.limited):
            self.scroll.body.addWidget(section)

    def refresh(self, *_):
        state = self.actions
        self.manual.setChecked(state.manual_refresh)
        query = self.search.text().strip().casefold()
        watched_only = self.filter.currentIndex() == 1
        preorder = tuple(state.preorder_items)
        entries = tuple(state.preorder_entries)
        visible = frozenset(state.visible_items)
        buyable = state.preorder_buyable_items
        stage = state.current_stage or min(state.next_stage, len(state.stage_names))
        signature = (
            state.hero_key, stage, state.gold, state.manual_refresh, state.shop_slots,
            state.chances, state.limited, frozenset(state.inventory.items()),
            preorder, entries, visible, buyable, query, watched_only,
        )
        self.summary.setText(
            f"商店 {state.stage_names.get(stage, '—')}  ·  金币 {state.gold:,}  ·  槽位 {state.shop_slots}"
        )
        if self.signature == signature:
            return
        self.signature = signature
        self.scroll.save_position()
        items = state.data["items"]
        hero = state.data["heroes"][state.hero_key]
        self.preorder_by_item = {entry.item: entry for entry in entries}

        def matches(key):
            item = items.get(key)
            return item is not None and _matches(query, key, item["name"], item.get("english"))

        core_ranks = {entry.rank for entry in [e for e in entries if not e.completed][:CORE_PREORDER_COUNT]}
        self.preorder.replace(
            [self._preorder_card(entry, entry.rank in core_ranks, len(preorder), buyable) for entry in entries],
            "点击装备卡加入预购队列",
            show_count=False,
        )
        self.preorder.heading.setText(f"预购队列 · {len(preorder)}/{MAX_PREORDER_ITEMS}")
        self.preorder_clear.setEnabled(bool(preorder))
        limited = state.limited
        for key, (name, chip) in self.classes.items():
            odds = limited.class_probabilities.get(key, 0) if limited else 0
            chip.setText(f"{name} {odds:.0%}")
        regular = hero["normal"]
        if "item_mage_slayer" in items and "item_mage_slayer" not in regular:
            regular = (*regular, "item_mage_slayer")
        pools = (
            (self.antique, hero["antique"]),
            (self.regular, regular),
            (self.limited, state.data["limited"]),
        )
        full = len(preorder) >= MAX_PREORDER_ITEMS
        for section, keys in pools:
            section.replace([
                self._item(key, items[key], state.preorder_rank(key), full, section is self.limited)
                for key in dict.fromkeys(keys)
                if matches(key) and (not watched_only or key in self.preorder_by_item)
            ])
        self.scroll.restore_position()
        if self.details is not None and self.details.isVisible():
            self.details.update_text(state.item_name(self.detail_key), self._detail_text(self.detail_key))

    def _item(self, key, item, rank, full, limited_pool):
        state = self.actions
        watched = rank is not None
        card = _card("watched" if watched else "", partial(state.toggle_item, key))
        if watched:
            action = "点击移出预购"
        elif full:
            action = "预购队列已满"
        else:
            action = "点击加入预购"
        card.setAccessibleName(f"{item['name']} · {action}")
        body = _layout(_tile_content(card), horizontal=True, margin=7)
        body.addWidget(_icon(self.icon, item.get("icon"), 56, 42))
        summary = QWidget()
        values = _layout(summary, spacing=2)
        heading = QWidget()
        title = _layout(heading, horizontal=True, spacing=3)
        title.addWidget(_Title(item["name"], GOLD if watched else TEXT), 1)
        if watched:
            title.addWidget(_badge(f"#{rank}", GOLD))
        values.addWidget(heading)
        if limited_pool:
            limited = state.limited
            price = limited.discounted_prices.get(key) if limited else None
            odds = limited.equipment_slot_probabilities.get(key, 0) if limited else 0
            fee = _money(price)
            meta = f"折扣价 {fee}  ·  单槽总体概率 {_percent(odds)}"
        else:
            odds = state.chances.get(key, 0)
            price = self._item_plan(key).total_cost
            fee = _money(price) if price is not None else "待报价"
            meta = f"剩余费用 {fee}  ·  刷出概率 {_percent(odds)}"
        metrics = QWidget()
        line = _layout(metrics, horizontal=True, spacing=3)
        line.addWidget(_Title(f"折扣 {fee}" if limited_pool else fee, MUTED, bold=False), 1)
        line.addWidget(_badge(_percent(odds), GOLD if watched else LAVENDER))
        values.addWidget(metrics)
        body.addWidget(summary, 1)

        card.setToolTip(f"{meta}\n\n{self._detail_text(key)}\n\n{action}")
        _right_click(card, partial(self._show_details, key))
        return card

    def _preorder_card(self, entry, primary, queue_size, buyable):
        state = self.actions
        key, rank, plan = entry.item, entry.rank, entry.plan
        item = state.data["items"][key]
        missing = dict(plan.purchases)
        for counts in (plan.required_offers, plan.scrolls, plan.missing):
            for part, count in counts.items():
                missing[part] = max(missing.get(part, 0), count)
        card = _card("watched")
        body = _layout(card, margin=7, spacing=3)
        summary = QWidget()
        header = _layout(summary, horizontal=True)
        header.addWidget(_badge(f"#{rank}", GOLD))
        header.addWidget(_icon(self.icon, item.get("icon"), 38, 28))
        header.addWidget(_Title(item["name"], GOLD), 1)
        for text, label, action, enabled in (
            ("↑", "上移", partial(state.move_preorder_item, key, -1), rank > 1),
            ("↓", "下移", partial(state.move_preorder_item, key, 1), rank < queue_size),
            ("×", "移出预购", partial(state.toggle_item, key), True),
        ):
            button = _button(text, action, compact=True)
            button.setEnabled(enabled)
            button.setToolTip(label)
            button.setAccessibleName(f"{label} {item['name']}")
            header.addWidget(button)
        body.addWidget(summary)
        status = QWidget()
        metrics = _layout(status, horizontal=True)
        if entry.completed:
            metrics.addWidget(_badge("✓ 已合成", CYAN))
        elif primary:
            metrics.addWidget(_badge("★ 核心", GOLD))
        else:
            metrics.addWidget(_badge("低优"))
        limited_odds = state.limited.equipment_slot_probabilities if state.limited else {}
        odds = state.chances.get(key, limited_odds.get(key, 0))
        fee = _money(plan.total_cost) if plan.total_cost is not None else "待报价"
        metrics.addWidget(_Title(f"剩余 {fee}  ·  刷出 {_percent(odds)}", MUTED, bold=False), 1)
        body.addWidget(status)
        parts_row = QWidget()
        parts_line = _layout(parts_row, horizontal=True, spacing=3)
        missing_text = "、".join(
            f"{state.item_name(part)} ×{count}" + (" ●" if part in buyable else "")
            for part, count in missing.items()
        )
        tooltip = f"净缺 {missing_text or '0'}"
        if buyable.intersection(missing):
            tooltip += "\n● 当前可购"
        parts_row.setToolTip(tooltip)
        if not missing:
            parts_line.addWidget(_label("净缺 0", CYAN))
        else:
            parts_line.addWidget(_label("净缺", MUTED))
            icon_entries = []
            scroll_count = 0
            scroll_names = []
            scroll_buyable = False
            for part, count in missing.items():
                if part.startswith(("recipe_scroll", "item_recipe_")):
                    scroll_count += count
                    scroll_names.append(f"{state.item_name(part)} ×{count}")
                    scroll_buyable |= part in buyable or "recipe_scroll" in buyable
                else:
                    icon_entries.append((
                        part,
                        state.data["items"].get(part, {}).get("icon"),
                        count,
                        f"{state.item_name(part)} ×{count}",
                        part in buyable,
                    ))
            if scroll_count:
                icon_entries.append((
                    "recipe_scroll",
                    "assets/items/recipe.png",
                    scroll_count,
                    f"图纸 ×{scroll_count}（{'、'.join(scroll_names)}）",
                    scroll_buyable,
                ))
            max_icons = 8
            visible_entries = icon_entries if len(icon_entries) <= max_icons else icon_entries[: max_icons - 1]
            for part_id, icon_path, count, tip_label, can_buy in visible_entries:
                parts_line.addWidget(self._missing_part_chip(part_id, icon_path, count, tip_label, can_buy))
            if len(icon_entries) > max_icons:
                extra = icon_entries[max_icons - 1 :]
                more = _badge(f"+{len(extra)}", MUTED)
                more.setToolTip("\n".join(entry[3] for entry in extra))
                parts_line.addWidget(more)
        parts_line.addStretch(1)
        body.addWidget(parts_row)
        card.setToolTip(self._detail_text(key))
        _right_click(card, partial(self._show_details, key))
        return card

    def _missing_part_chip(self, part_id, icon_path, count, tip_label, can_buy):
        chip = QWidget()
        chip.setFixedSize(28, 21)
        chip.setObjectName("dcMissingPart")
        chip.setAccessibleName(tip_label)
        border = GOLD if can_buy else "#483868"
        chip.setStyleSheet(f"QWidget#dcMissingPart {{ border: 1px solid {border}; border-radius: 3px; background: #1e172c; }}")
        grid = QGridLayout(chip)
        grid.setContentsMargins(1, 1, 1, 1)
        grid.setSpacing(0)
        grid.addWidget(_icon(self.icon, icon_path, 26, 19), 0, 0)
        if count > 1:
            qty = QLabel(f"×{count}")
            qty.setTextFormat(Qt.TextFormat.PlainText)
            qty.setStyleSheet(
                "color: #ffd56b; background: rgba(15, 11, 20, 215);"
                " font-size: 9px; font-weight: 700; padding: 0 2px; border-radius: 2px;"
            )
            grid.addWidget(qty, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        chip.setToolTip(f"{tip_label}\n● 当前可购" if can_buy else tip_label)
        return chip

    def _item_plan(self, key):
        entry = self.preorder_by_item.get(key)
        return entry.plan if entry is not None else self.actions.plan(key)

    def _detail_text(self, key):
        state = self.actions
        item, plan = state.data["items"][key], self._item_plan(key)

        def names(quantities):
            return "、".join(f"{state.item_name(part)} ×{count}" for part, count in quantities.items()) or "—"

        step_names = {"use": "使用", "scroll": "购卷轴", "offer": "商店购买", "buy": "购买", "craft": "合成"}
        route = " → ".join(f"{step_names[action]} {state.item_name(part)}" for part, action in plan.steps)
        fee = _money(plan.total_cost) if plan.total_cost is not None else "待报价"
        lines = [
            item["name"], f"全价 {_money(item.get('cost'))}  ·  采购方案 {fee}",
            f"待购装备  {names(plan.purchases)}", f"需商店报价  {names(plan.required_offers)}",
            f"缺少卷轴  {names(plan.scrolls)}", f"已分配库存  {names(plan.used_inventory)}",
            f"当前不可购  {names(plan.missing)}", f"合成路线  {route or '—'}",
        ]
        for index, recipe in enumerate(item.get("recipes", ()), 1):
            parts = " + ".join(
                f"{state.item_name(part['id'])} ×{part['quantity']}" for part in recipe["components"]
            )
            lines.append(f"配方 {index}  {parts}  ·  卷轴 {_money(recipe.get('scrollCost'))}")
        return "\n".join(lines)

    def _show_details(self, key):
        if self.details is None:
            self.details = _Details(self)
        self.detail_key = key
        self.details.update_text(self.actions.item_name(key), self._detail_text(key))
        self.details.show()
        self.details.raise_()
        self.details.activateWindow()


def _tier_range(record):
    tiers = [tier for tier, enabled in zip(TIERS, record["tiers"]) if enabled]
    if not tiers:
        return "无可用阶级"
    if len(tiers) > 1 and tiers == list(range(tiers[0], tiers[-1] + 1)):
        return f"{tiers[0]}–{tiers[-1]} 阶"
    return f"{'、'.join(map(str, tiers))} 阶"


def _stat_grid(record):
    widget = QWidget()
    grid = QGridLayout(widget)
    grid.setContentsMargins(0, 2, 0, 2)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(4)
    grid.setColumnStretch(0, 2)
    grid.setRowMinimumHeight(0, 20)
    for tier, color in zip(TIERS, TIER_COLORS):
        grid.addWidget(_label(f"{tier} 阶", color, bold=True), 0, tier)
        grid.setColumnStretch(tier, 1)
    stats = record.get("stats", ())
    for row, stat in enumerate(stats, 1):
        grid.setRowMinimumHeight(row, 20)
        grid.addWidget(_label(stat.get("label", stat.get("key", "")), MUTED), row, 0)
        values = stat.get("values", ())
        for tier, color, enabled in zip(TIERS, TIER_COLORS, record["tiers"]):
            value = f"{values[tier - 1]}{stat.get('unit', '')}" if enabled and tier <= len(values) else "—"
            grid.addWidget(_label(value, color), row, tier)
    widget.setMinimumHeight((len(stats) + 1) * 24 + 6)
    return widget


def _star(actions, key, watched):
    button = _button("★" if watched else "☆", partial(actions.toggle_affix, key))
    button.setObjectName("dcStar")
    button.setProperty("dcState", "watched" if watched else "")
    button.setToolTip("取消关注" if watched else "关注词条")
    button.setAccessibleName(button.toolTip())
    return button


class _Relics(QWidget):
    def __init__(self, actions, icon):
        super().__init__()
        self.actions, self.icon = actions, icon
        self.records = defaultdict(list)
        self.signature = None
        self.pool_signature = None
        self.selected_owned_key = None
        self._had_owned = None
        self.details = None
        for record in actions.data["affixes"]:
            if record["pool"] == "souvenir":
                for key in record["targetKeys"]:
                    self.records[key].append(record)
        body = _layout(self)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setChildrenCollapsible(False)

        # Top pane: auto-detected / owned souvenirs with clickable tabs + active affix detail card
        self.owned_scroll = _Scroll(list_mode=True)
        self.owned_scroll.body.setSpacing(6)
        owned_header = QWidget()
        oh_row = _layout(owned_header, horizontal=True, spacing=8)
        self.owned_heading = _label("已识别 / 已拥有纪念品", PEACH, bold=True)
        oh_row.addWidget(self.owned_heading)
        self.owned_hint = _label("点击标签切换 · 点击下方词条关注商店高亮", MUTED)
        oh_row.addWidget(self.owned_hint, 1)
        self.owned_scroll.body.addWidget(owned_header)
        self.owned_tabs = _Grid(168, 38)
        self.owned_scroll.body.addWidget(self.owned_tabs)
        self.owned_detail = QWidget()
        self.owned_detail_layout = _layout(self.owned_detail, spacing=4)
        self.owned_scroll.body.addWidget(self.owned_detail)
        self.owned_empty = _label(
            "游戏右下角自动识别或点下方卡片右上角 + 标记已拥有后，这里会置顶以标签展示并列出专属强化词条",
            MUTED,
            wrap=True,
        )
        self.owned_scroll.body.addWidget(self.owned_empty)

        # Bottom pane: pool filter toolbar + hero/all souvenir pools for watching limited-time discounts
        pool_pane = QWidget()
        pool_body = _layout(pool_pane, spacing=6)
        toolbar = QWidget()
        controls = _layout(toolbar, horizontal=True)
        self.filter = QComboBox()
        self.filter.addItems(("全部纪念品", "★ 特惠关注", "✓ 已拥有"))
        self.filter.currentIndexChanged.connect(self.refresh)
        controls.addWidget(self.filter)
        self.count = _badge("", LAVENDER)
        controls.addWidget(self.count)
        self.search = QLineEdit(placeholderText="搜索纪念品（单击卡片关注特惠高亮，点 + 标记拥有）")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        controls.addWidget(self.search, 1)
        pool_body.addWidget(toolbar)
        self.scroll = _Scroll()
        self.main = _Section("英雄主池", 206, 74)
        self.flex = _Section("英雄补充池", 206, 74)
        self.all = _Section("全部纪念品", 206, 74)
        for section in (self.main, self.flex, self.all):
            self.scroll.body.addWidget(section)
        pool_body.addWidget(self.scroll, 1)

        self.split.addWidget(self.owned_scroll)
        self.split.addWidget(pool_pane)
        self.split.setSizes([285, 295])
        body.addWidget(self.split, 1)

    def _select_owned(self, key):
        if key != self.selected_owned_key:
            self.selected_owned_key = key
            self.refresh()

    def refresh(self, *_):
        state = self.actions
        relics = state.data["relics"]
        owned, detected = frozenset(state.relics), frozenset(state.auto_relics)
        watched_relics = frozenset(state.relics_watched)
        watched_affixes = frozenset(state.affixes_watched)
        query = self.search.text().strip().casefold()
        filter_idx = self.filter.currentIndex()
        forecast = state.forecast
        owned_keys = sorted(
            (key for key in owned if key in relics),
            key=lambda key: (0 if key in detected else 1, state.item_name(key)),
        )
        if self.selected_owned_key not in owned_keys:
            self.selected_owned_key = owned_keys[0] if owned_keys else None

        signature = (
            state.hero_key, owned, detected, watched_relics, watched_affixes,
            query, filter_idx, forecast, self.selected_owned_key,
        )
        if signature == self.signature:
            return
        self.signature = signature
        self.scroll.save_position()
        self.owned_scroll.save_position()
        self.count.setText(f"★ 特惠关注 {len(watched_relics)}  ·  ✓ 已拥有 {len(owned)}（自动 {len(owned & detected)}）")
        hero = state.data["heroes"][state.hero_key]

        def matches(key):
            relic = relics.get(key)
            if relic is None or not _matches(query, key, relic["name"], relic.get("english")):
                return False
            if filter_idx == 1 and key not in watched_relics:
                return False
            if filter_idx == 2 and key not in owned:
                return False
            return True

        pool_signature = (state.hero_key, owned, detected, watched_relics, query, filter_idx)
        if pool_signature != self.pool_signature:
            self.pool_signature = pool_signature
            for section, keys in ((self.main, hero["relic"]), (self.flex, hero["flex"]), (self.all, relics)):
                section.replace([
                    self._tile(key, relics[key], owned, detected, watched_relics)
                    for key in keys if matches(key)
                ])

        has_owned = bool(owned_keys)
        self.owned_heading.setText(f"已识别 / 已拥有纪念品  ·  {len(owned_keys)}")
        self.owned_hint.setVisible(has_owned)
        self.owned_tabs.setVisible(has_owned)
        self.owned_detail.setVisible(has_owned)
        self.owned_empty.setVisible(not has_owned)
        if self._had_owned is not has_owned:
            self._had_owned = has_owned
            self.split.setSizes([285, 295] if has_owned else [68, 512])

        odds = {row.id: row for row in forecast.affix_odds} if forecast else {}
        if has_owned:
            self.owned_tabs.replace([
                self._owned_tab(
                    key, relics[key], key == self.selected_owned_key, key in detected, watched_affixes,
                )
                for key in owned_keys
            ])
            _clear(self.owned_detail_layout)
            active_key = self.selected_owned_key
            if active_key and active_key in relics:
                self.owned_detail_layout.addWidget(
                    self._owned(active_key, relics[active_key], active_key in detected, odds, watched_affixes)
                )
        else:
            self.owned_tabs.replace([])
            _clear(self.owned_detail_layout)

        self.scroll.restore_position()
        self.owned_scroll.restore_position()

    def _owned_tab(self, key, relic, active, detected, watched_affixes):
        btn = _button("", partial(self._select_owned, key))
        btn.setObjectName("dcRelicTab")
        btn.setProperty("dcState", ("active" if detected else "active_manual") if active else "")
        btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        btn.setAccessibleName(f"切换到纪念品 {relic['name']}")
        row = _layout(_tile_content(btn), horizontal=True, margin=5, spacing=6)
        row.addWidget(_icon(self.icon, relic.get("icon"), 26, 26))
        title_color = (CYAN if detected else LAVENDER) if active else TEXT
        row.addWidget(_Title(relic["name"], title_color, bold=active), 1)
        watched_count = sum(1 for rec in self.records.get(key, ()) if rec["id"] in watched_affixes)
        if watched_count:
            row.addWidget(_badge(f"★{watched_count}", GOLD))
        elif detected:
            row.addWidget(_badge("自动", CYAN, "detected"))
        tip = f"{relic['name']}（{'自动识别' if detected else '手动拥有'}）\n点击查看并关注该纪念品的专属强化词条"
        btn.setToolTip(tip)
        _right_click(btn, partial(self._show_details, key))
        return btn

    def _tile(self, key, relic, owned, detected, watched_relics):
        available = key in owned
        is_detected = available and key in detected
        is_watched = key in watched_relics
        state = "watched" if is_watched else ("detected" if is_detected else "owned" if available else "")
        card = _card(state)
        body = _layout(card, horizontal=True, margin=6, spacing=6)
        click_area = _button("", partial(self.actions.toggle_watch_relic, key))
        click_area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        click_area.setStyleSheet("QPushButton { background: transparent; border: none; padding: 0px; min-height: 0px; }")
        click_area.setAccessibleName(("取消关注特惠 " if is_watched else "关注特惠 ") + relic["name"])
        inner = _layout(_tile_content(click_area), horizontal=True, margin=0, spacing=6)
        inner.addWidget(_icon(self.icon, relic.get("icon"), 44, 44))
        summary = QWidget()
        caption = _layout(summary, spacing=2)
        title_color = GOLD if is_watched else (CYAN if is_detected else LAVENDER if available else TEXT)
        caption.addWidget(_Title(relic["name"], title_color))
        badges = QWidget()
        brow = _layout(badges, horizontal=True, spacing=3)
        if is_watched:
            brow.addWidget(_badge("★ 特惠关注", GOLD))
        if is_detected:
            brow.addWidget(_badge("✓ 自动", CYAN, "detected"))
        elif available:
            brow.addWidget(_badge("✓ 已拥有", LAVENDER))
        brow.addStretch()
        caption.addWidget(badges)
        inner.addWidget(summary, 1)
        body.addWidget(click_area, 1)

        own_btn = _button("✓" if available else "+", partial(self.actions.toggle_relic, key), compact=True)
        own_btn.setToolTip("取消已拥有（不再计入强化词条池）" if available else "手动标记已拥有（展开词条并计入下轮概率）")
        if available:
            own_btn.setStyleSheet("QPushButton { color: #52ffcd; border-color: #58baaa; background: #1e3336; padding: 1px 5px; }")
        body.addWidget(own_btn, alignment=Qt.AlignmentFlag.AlignTop)

        tip = f"{relic['name']}\n{relic.get('description', '')}\n\n左键卡片：关注/取消（限时特惠打折时金框高亮）\n右上角按钮：标记/取消已拥有"
        card.setToolTip(tip)
        click_area.setToolTip(tip)
        _right_click(card, partial(self._show_details, key))
        _right_click(click_area, partial(self._show_details, key))
        return card

    def _affix_chip(self, relic, record, row, is_watched):
        card = _card("watched" if is_watched else "", partial(self.actions.toggle_affix, record["id"]))
        card.setMinimumHeight(74)
        body = _layout(_tile_content(card), horizontal=True, margin=7, spacing=8)
        body.addWidget(_icon(self.icon, relic.get("icon"), 38, 38))
        info = QWidget()
        col = _layout(info, spacing=2)
        top = QWidget()
        trow = _layout(top, horizontal=True, spacing=5)
        trow.addWidget(_Title(record["name"], GOLD if is_watched else TEXT), 1)
        trow.addWidget(_badge("★ 商店高亮" if is_watched else _tier_range(record), GOLD if is_watched else LAVENDER))
        col.addWidget(top)
        stat_parts = []
        for stat in record.get("stats", ()):
            vals = [f"{v}{stat.get('unit', '')}" for v, en in zip(stat.get("values", ()), record["tiers"]) if en]
            if vals:
                stat_parts.append(f"{stat.get('label', '')} {'/'.join(vals)}".strip())
        sub_text = " · ".join(stat_parts) or record.get("description", "")
        bot = QWidget()
        brow = _layout(bot, horizontal=True, spacing=6)
        brow.addWidget(_Title(sub_text, MUTED, bold=False), 1)
        brow.addWidget(_label(f"下轮 {_percent(row.next_probability) if row else '—'}", GOLD if is_watched else CYAN, bold=True))
        col.addWidget(bot)
        body.addWidget(info, 1)
        card.setToolTip(
            f"{relic['name']} · {record['name']}（{_tier_range(record)}）\n"
            f"{sub_text}\n下轮出现概率：{_percent(row.next_probability) if row else '—'}\n\n"
            f"点击{'取消关注' if is_watched else '关注（商店刷出该词条时品红框高亮）'}"
        )
        return card

    def _owned(self, key, relic, detected, odds, watched):
        card = _card("detected" if detected else "")
        body = _layout(card, margin=7, spacing=5)
        summary = QWidget()
        header = _layout(summary, horizontal=True)
        header.addWidget(_icon(self.icon, relic.get("icon"), 34, 34))
        header.addWidget(_Title(relic["name"], CYAN if detected else LAVENDER), 1)
        header.addWidget(_badge(
            "✓ 自动识别" if detected else "✓ 手动拥有",
            CYAN if detected else LAVENDER,
            "detected" if detected else "",
        ))
        remove = _button("×", partial(self.actions.toggle_relic, key), compact=True)
        remove.setToolTip("取消拥有")
        remove.setAccessibleName(f"取消拥有 {relic['name']}")
        header.addWidget(remove)
        body.addWidget(summary)
        description = relic.get("description")
        if description:
            body.addWidget(_label(description, MUTED, wrap=True))
        records = self.records.get(key, ())
        if not records:
            body.addWidget(_label("该纪念品暂无可刷出的强化词条", MUTED))
        else:
            grid = _Grid(250, 72)
            grid.replace([
                self._affix_chip(relic, record, odds.get(record["id"]), record["id"] in watched)
                for record in records
            ])
            body.addWidget(grid)
        return card

    def _show_details(self, key):
        if self.details is None:
            self.details = _Details(self)
        relic = self.actions.data["relics"][key]
        lines = [relic["name"], relic.get("description", "")]
        lines.extend(f"{record['name']}  ·  {_tier_range(record)}" for record in self.records[key])
        self.details.update_text(relic["name"], "\n".join(lines))
        self.details.show()
        self.details.raise_()
        self.details.activateWindow()


# Alternate forms and invoked abilities share the corresponding main skill tab.
_SKILL_TABS = {
    "invoker": (
        ("invoker_quas",), ("invoker_wex",), ("invoker_exort",), ("invoker_invoke",),
    ),
    "kez": (
        ("kez_echo_slash", "kez_falcon_rush"), ("kez_grappling_claw", "kez_talon_toss"),
        ("kez_kazurai_katana", "kez_shodo_sai"), ("kez_raptor_dance", "kez_ravens_veil"),
    ),
    "largo": (
        ("largo_dc_catchy_lick",), ("largo_frogstomp",), ("largo_croak_of_genius",),
        ("largo_amphibian_rhapsody", "largo_song_fight_song", "largo_song_good_vibrations", "largo_song_double_time"),
    ),
    "muerta": (
        ("muerta_dead_shot",), ("muerta_the_calling",), ("muerta_gunslinger",), ("muerta_pierce_the_veil",),
    ),
    "troll_warlord": (
        ("troll_warlord_switch_stance",), ("troll_warlord_whirling_axes_ranged", "troll_warlord_whirling_axes_melee"),
        ("troll_warlord_fervor",), ("troll_warlord_battle_trance",),
    ),
    "venomancer": (
        ("venomancer_venomous_gale",), ("venomancer_snakekiss",), ("venomancer_plague_ward",),
        ("venomancer_noxious_plague",),
    ),
    "void_spirit": (
        ("void_spirit_aether_remnant_dc",), ("void_spirit_dissimilate",), ("void_spirit_resonant_pulse_dc",),
        ("void_spirit_astral_step",),
    ),
}


def _hero_skill_tabs(hero, records):
    names = {"invoker_invoke": "元素祈唤"}
    standard = {}
    for record in records:
        keys = record["targetKeys"]
        if len(keys) == 1:
            names[keys[0]] = record["target"]
        for target in record.get("targets", ()):
            names.setdefault(target["key"], target["label"])
        if record["pool"] == "standard" and not record["isInnate"]:
            standard.update(dict.fromkeys(keys))

    slots = _SKILL_TABS.get(hero)
    if slots is None:
        slots = tuple((key,) for key in list(standard)[:4])
    tabs = []
    for index, keys in enumerate(slots):
        labels = [names.get(key, key) for key in keys]
        if hero == "invoker" and index == 3:
            keys += tuple(key for key in standard if key not in {"invoker_quas", "invoker_wex", "invoker_exort"})
        caption = " / ".join(labels[:2]) if hero == "kez" else labels[0]
        tabs.append((caption, keys))
    return tuple(tabs)


class _Augments(QWidget):
    def __init__(self, actions, icon, open_relics):
        super().__init__()
        self.actions, self.icon = actions, icon
        self.signature = None
        self.selected_slot = 0
        self.displayed_hero = None
        self.expanded = set()
        self.records = {record["id"]: record for record in actions.data["affixes"]}
        by_hero = defaultdict(list)
        for record in self.records.values():
            if record["pool"] in SKILL_POOLS:
                by_hero[record["hero"]].append(record)
        self.skills = {}
        self.extra_skills = {}
        for hero, records in by_hero.items():
            tabs = _hero_skill_tabs(hero, records)
            self.skills[hero] = tabs
            main_keys = {key for _, keys in tabs for key in keys}
            self.extra_skills[hero] = [rec for rec in records
                                       if rec.get("isInnate") or main_keys.isdisjoint(rec["targetKeys"])]
        body = _layout(self, spacing=6)
        tiers = QWidget()
        tier_cards = _layout(tiers, horizontal=True)
        self.tiers = []
        for tier, name, color in zip(TIERS, TIER_LABELS, TIER_COLORS):
            card = _card()
            layout = _layout(card, margin=6, spacing=2)
            layout.addWidget(_label(f"{tier} 阶  {name}", color, bold=True))
            shop, scroll = _label(color=MUTED), _label(color=MUTED)
            layout.addWidget(shop)
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            bar.setFixedHeight(4)
            bar.setStyleSheet(
                "QProgressBar { border: none; border-radius: 2px; background: #3c2d4a; }"
                f" QProgressBar::chunk {{ border-radius: 2px; background: {color}; }}"
            )
            layout.addWidget(bar)
            layout.addWidget(scroll)
            self.tiers.append((shop, scroll, bar))
            tier_cards.addWidget(card, 1)
        body.addWidget(tiers)

        summary = QWidget()
        info = _layout(summary, horizontal=True, spacing=6)
        info.addWidget(_label("下轮至少出现 1 条关注技能词条", GOLD, bold=True))
        self.hit = _label(color=GOLD, bold=True)
        self.hit.setStyleSheet(f"color: {GOLD}; background: transparent; font-size: 18px; font-weight: 700;")
        info.addWidget(self.hit)
        self.hit_count = _label(color=MUTED)
        info.addWidget(self.hit_count)
        info.addStretch(1)
        self.meta = _label(color=MUTED)
        info.addWidget(self.meta)
        self.params_toggle = _button("▸ 概率参数", self._toggle_params)
        self.params_toggle.setToolTip("展开或收起魔晶、神杖、附魔槽、传说递增与卷轴概率参数")
        info.addWidget(self.params_toggle)
        info.addWidget(_button("已拥有纪念品", open_relics))
        body.addWidget(summary)

        self.params_panel = _card()
        params_body = _layout(self.params_panel, margin=8, spacing=6)
        settings = QWidget()
        controls = _layout(settings, horizontal=True, spacing=8)
        self.checks = {}
        for key, name, tip in (
            ("shard", "魔晶", "拥有阿哈利姆魔晶时解锁对应魔晶词条（GSI 自动同步）"),
            ("scepter", "神杖", "拥有阿哈利姆神杖时解锁对应神杖词条（GSI 自动同步）"),
            ("active_item", "有主动装备", "持有带主动技能的装备时，主动类通用物品词条才会进入商店池"),
            ("scroll_luck", "卷轴受运气影响", "将当前运气%倍率同步套用到卷轴商人的 2-4 阶权重"),
        ):
            check = QCheckBox(name)
            check.setToolTip(tip)
            check.clicked.connect(partial(actions.set_input, key))
            self.checks[key] = check
            controls.addWidget(check)
        controls.addStretch()
        params_body.addWidget(settings)

        knobs = QWidget()
        controls = _layout(knobs, horizontal=True, spacing=6)
        self.spins = {}
        for key, label, tip in (
            ("rolls", "附魔槽", "预计下一轮商店刷出的附魔词条槽位数（默认 3）"),
            ("pity", "传说递增", "传说（4 阶）保底递增次数，每 +1 使基础传说率 +0.2%"),
        ):
            lbl = _label(label, MUTED)
            lbl.setToolTip(tip)
            controls.addWidget(lbl)
            spin = QSpinBox()
            spin.setRange(0, 999)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(label)
            spin.setToolTip(tip)
            spin.valueChanged.connect(partial(actions.set_input, key))
            controls.addWidget(spin)
            self.spins[key] = spin
        self.vendor = QComboBox()
        self.vendor.setToolTip("控制下轮命中率是否计入卷轴商人的 1 次抽取")
        self.vendor.addItem("卷轴跟随关卡", None)
        self.vendor.addItem("启用卷轴", True)
        self.vendor.addItem("关闭卷轴", False)
        self.vendor.currentIndexChanged.connect(lambda _: actions.set_input("vendor", self.vendor.currentData()))
        controls.addWidget(self.vendor)
        controls.addStretch()
        params_body.addWidget(knobs)
        self.params_panel.setVisible(False)
        body.addWidget(self.params_panel)

        tabs = QWidget()
        self.skill_tabs = _layout(tabs, horizontal=True, spacing=5)
        body.addWidget(tabs)

        filters = QWidget()
        toolbar = _layout(filters, horizontal=True)
        self.show_locked = QCheckBox("显示暂不可出现")
        self.show_locked.toggled.connect(self.refresh)
        toolbar.addWidget(self.show_locked)
        self.search = QLineEdit(placeholderText="搜索词条")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        toolbar.addWidget(self.search, 1)
        self.row_count = _label(color=MUTED)
        toolbar.addWidget(self.row_count)
        body.addWidget(filters)
        self.affix_scroll = _Scroll(list_mode=True)
        self.affix_scroll.body.setSpacing(5)
        body.addWidget(self.affix_scroll, 1)

    def _toggle_params(self):
        opened = not self.params_panel.isVisible()
        self.params_panel.setVisible(opened)
        self.params_toggle.setText("▾ 概率参数" if opened else "▸ 概率参数")

    def _select_skill(self, index):
        self.selected_slot = index
        self.affix_scroll.verticalScrollBar().setValue(0)
        self.refresh()

    def refresh(self, *_):
        state = self.actions
        for key, check in self.checks.items():
            check.setChecked(getattr(state, key))
        for key, spin in self.spins.items():
            with QSignalBlocker(spin):
                spin.setValue(getattr(state, key))
        with QSignalBlocker(self.vendor):
            self.vendor.setCurrentIndex({None: 0, True: 1, False: 2}[state.vendor])
        hero, forecast = state.hero_key, state.forecast
        if hero != self.displayed_hero:
            self.displayed_hero = hero
            self.selected_slot = 0
            self.affix_scroll.verticalScrollBar().setValue(0)
        watched = frozenset(state.affixes_watched)
        query = self.search.text().strip().casefold()
        show_locked = self.show_locked.isChecked()
        signature = (hero, forecast, state.next_stage, watched, query, show_locked, self.selected_slot)
        if signature == self.signature:
            return
        self.signature = signature
        rows = tuple(row for row in forecast.affix_odds if row.pool in SKILL_POOLS) if forecast else ()
        watched_skills = {row.id for row in rows if row.id in watched}
        hit = forecast.watched_hit_probability(watched_skills) if forecast else 0
        self.hit.setText(_percent(hit))
        self.hit_count.setText(f"{len(watched_skills)} 条")
        if forecast:
            vendor = "有卷轴商人" if forecast.has_scroll_vendor else "无卷轴商人"
            eldritch = "邪异已开放" if forecast.eldritch_active else "邪异未开放"
            self.meta.setText(
                f"{state.stage_names.get(state.next_stage, '—')}  ·  {vendor}  ·  "
                f"协同上限 {forecast.synergy_cap:g}  ·  {eldritch}"
            )
        else:
            self.meta.setText("下一轮超出已收录关卡")
        for tier, (shop, scroll, bar) in zip(TIERS, self.tiers):
            shop_odds = forecast.shop_tier_probs[tier] if forecast else 0
            scroll_odds = forecast.scroll_tier_probs[tier] if forecast else 0
            shop.setText(f"商店 {_percent(shop_odds)}")
            scroll.setText(f"卷轴 {_percent(scroll_odds)}")
            bar.setValue(round(shop_odds * 1000))

        skills = self.skills.get(hero, ())
        extras = self.extra_skills.get(hero, ())
        extra_ids = {record["id"] for record in extras}
        rows_by_tab = [tuple(row for row in rows if row.id not in extra_ids and set(keys).intersection(row.target_keys))
                       for _, keys in skills]
        if extras:
            representative = next((rec for rec in extras if rec.get("isInnate")), extras[0])
            skills = (*skills, (representative.get("target") or "额外技能", representative["targetKeys"]))
            rows_by_tab.append(tuple(row for row in rows if row.id in extra_ids))
        _clear(self.skill_tabs)
        for index, ((name, keys), skill_rows) in enumerate(zip(skills, rows_by_tab)):
            hits = forecast.watched_hit_probability(row.id for row in skill_rows) if forecast else None
            self.skill_tabs.addWidget(self._skill_tab(index, name, keys, hits, index == self.selected_slot), 1)
        matching_skill = rows_by_tab[self.selected_slot] if rows_by_tab else ()
        extra_selected = bool(extras) and self.selected_slot == len(skills) - 1

        def matches(row):
            record = self.records[row.id]
            return (show_locked or (not row.locked and row.next_probability > 0)) and _matches(
                query, row.id, row.name, record.get("target"), record.get("targetEnglish"), row.description,
            )

        self.affix_scroll.save_position()
        _clear(self.affix_scroll.body)
        by_group = defaultdict(list)
        for row in matching_skill:
            by_group[row.group_key].append(self.records[row.id])
        selected = sorted((row for row in matching_skill if matches(row)), key=lambda row: -row.next_probability)
        self.row_count.setText(f"{len(selected)} 条")
        if forecast:
            for group in forecast.group_odds:
                if group.key not in by_group:
                    continue
                visible = [row for row in selected if row.group_key == group.key] if extra_selected else ()
                if extra_selected and not visible:
                    continue
                self.affix_scroll.body.addWidget(self._group(group, by_group[group.key]))
                for row in visible:
                    self.affix_scroll.body.addWidget(self._affix(row, self.records[row.id], row.id in watched))
        if not extra_selected:
            for row in selected:
                self.affix_scroll.body.addWidget(self._affix(row, self.records[row.id], row.id in watched))
        if not selected:
            self.affix_scroll.body.addWidget(_label("当前条件下没有符合筛选的词条", MUTED))
        self.affix_scroll.restore_position()

    def _skill_tab(self, index, name, keys, probability, active):
        button = _button("", partial(self._select_skill, index))
        button.setObjectName("dcSkillTab")
        button.setProperty("dcState", "active" if active else "")
        button.setFixedHeight(58)
        button.setAccessibleName(f"切换到技能 {name}")
        row = _layout(_tile_content(button), horizontal=True, margin=6, spacing=6)
        if keys:
            row.addWidget(_icon(self.icon, _skill_icon_path(keys[0]), 34, 34))
        text = QWidget()
        labels = _layout(text, spacing=2)
        labels.addWidget(_Title(name, CYAN if active else TEXT))
        odds = _percent(probability) if probability is not None else "—"
        labels.addWidget(_Title(f"下轮 {odds}", MUTED, bold=False))
        row.addWidget(text, 1)
        button.setToolTip(f"{name}\n下轮至少出现一条：{odds}")
        return button

    def _group(self, group, records):
        card = _card()
        body = _layout(card, margin=8, spacing=4)
        line = QWidget()
        header = _layout(line, horizontal=True)
        label = _Title(group.label, MUTED if group.locked else TEXT)
        label.setToolTip(group.label)
        header.addWidget(label, 1)
        header.addWidget(_label(_percent(group.next_probability), GOLD if group.next_probability else MUTED))
        body.addWidget(line)
        statuses = []
        pools = {record["pool"] for record in records}
        if any(record.get("isInnate") for record in records):
            statuses.append("先天")
        if "shard" in pools:
            statuses.append("魔晶已启用" if self.actions.shard else "魔晶未启用")
        if pools & {"scepter", "scepter_only"}:
            statuses.append("神杖已启用" if self.actions.scepter else "神杖未启用")
        if group.category == "souvenir":
            statuses.append("纪念品")
        if group.locked:
            statuses.append(LOCK_LABELS.get(group.lock_reason, "锁定"))
        if statuses:
            body.addWidget(_label("  ·  ".join(dict.fromkeys(statuses)), LAVENDER, wrap=True))
        line = QWidget()
        metrics = _layout(line, horizontal=True, spacing=3)
        metrics.addWidget(_label(f"权重 {group.weight:g}", MUTED))
        metrics.addStretch()
        if group.category == "hero":
            decrease = _button("−", partial(self.actions.change_stacks, group.key, -1), compact=True)
            decrease.setEnabled(group.stacks > 0)
            decrease.setAccessibleName(f"减少 {group.label} 词条层数")
            metrics.addWidget(decrease)
            metrics.addWidget(_label(f"{group.stacks} 层", LAVENDER))
            increase = _button("+", partial(self.actions.change_stacks, group.key, 1), compact=True)
            increase.setAccessibleName(f"增加 {group.label} 词条层数")
            metrics.addWidget(increase)
        body.addWidget(line)
        return card

    def _affix(self, odds, record, watched):
        card = _card("watched" if watched else "")
        body = _layout(card, margin=7, spacing=4)
        line = QWidget()
        header = _layout(line, horizontal=True, spacing=5)
        opened = odds.id in self.expanded
        detail = None
        expander = _button("▾" if opened else "▸", lambda: toggle(), compact=True)
        expander.setToolTip("展开或收起阶级费用和数值")
        expander.setAccessibleName(f"展开或收起 {odds.name}")

        def toggle():
            nonlocal detail
            self.expanded.symmetric_difference_update({odds.id})
            expanded = odds.id in self.expanded
            if detail is None:
                detail = self._affix_detail(odds, record)
                body.addWidget(detail)
            detail.setVisible(expanded)
            expander.setText("▾" if expanded else "▸")

        header.addWidget(expander)
        icon_path = _affix_icon_path(self.actions.data, record)
        if icon_path:
            header.addWidget(_icon(self.icon, icon_path, 34, 34))
        summary = QWidget()
        labels = _layout(summary, spacing=2)
        title = _Title(odds.name, GOLD if watched else MUTED if odds.locked else TEXT)
        labels.addWidget(title)
        category = POOL_LABELS.get(odds.pool, odds.category)
        target = record.get("target")
        status = LOCK_LABELS.get(odds.lock_reason)
        meta = "  ·  ".join(filter(None, (target, category, status)))
        labels.addWidget(_Title(meta, MUTED, bold=False))
        header.addWidget(summary, 1)
        chances = QWidget()
        values = _layout(chances, spacing=2)
        values.addWidget(_label(f"下轮 {_percent(odds.next_probability)}", GOLD, bold=True))
        values.addWidget(_label(
            f"商店 {_percent(odds.shop_probability)}  /  卷轴 {_percent(odds.scroll_probability)}", MUTED,
        ))
        header.addWidget(chances)
        header.addWidget(_star(self.actions, odds.id, watched))
        body.addWidget(line)
        if opened:
            detail = self._affix_detail(odds, record)
            body.addWidget(detail)
        card.setToolTip(f"{odds.name}\n{meta}")
        return card

    @staticmethod
    def _affix_detail(odds, record):
        pane = QWidget()
        body = _layout(pane, spacing=3)
        body.setContentsMargins(6, 4, 3, 3)
        if odds.description:
            body.addWidget(_label(odds.description, MUTED, wrap=True))
        if odds.availability:
            body.addWidget(_label(odds.availability, LAVENDER, wrap=True))
        for tier, detail in odds.per_tier.items():
            color = TIER_COLORS[tier - 1]
            body.addWidget(_label(
                f"{tier} 阶 {TIER_LABELS[tier - 1]}   "
                f"商店 {_percent(detail.shop_probability)} / {_money(detail.shop_fee)}    "
                f"卷轴 {_percent(detail.scroll_probability)} / {_money(detail.scroll_fee)}    "
                f"下轮 {_percent(detail.next_probability)}",
                color, wrap=True,
            ))
        if odds.stats:
            body.addWidget(_stat_grid(record))
        return pane


class _HeroSettings(QWidget):
    RELIC_FILTERS = ("全部", "★ 已关注", "英雄主池", "英雄补充池")
    AFFIX_FILTERS = (
        "全部适用词条", "★ 已关注", "英雄技能", "已关注纪念品词条",
        "全部纪念品词条", "通用物品、邪异与奇遇",
    )

    def __init__(self, actions, icon):
        super().__init__()
        self.actions, self.icon = actions, icon
        self.common_key = actions.COMMON_HERO_KEY
        self.heroes = {self.common_key: {"name": "通用（全英雄）", "relic": (), "flex": ()}, **actions.data["heroes"]}
        self.relics = actions.data["relics"]
        self.selected_key = None
        self.signatures = {}
        self.hero_cards = {}

        self.skills = defaultdict(list)
        self.souvenir_affixes = []
        self.shared_affixes = []
        for record in actions.data["affixes"]:
            pool = record["pool"]
            if pool in SKILL_POOLS:
                self.skills[record.get("hero")].append(record)
            elif pool == "souvenir":
                self.souvenir_affixes.append(record)
            elif pool in {"item", "eldritch", "event"}:
                self.shared_affixes.append(record)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(9)
        _layout(self).addWidget(split)

        left = QWidget()
        left.setMinimumWidth(240)
        heroes = _layout(left)
        heading = QWidget()
        tools = _layout(heading, horizontal=True)
        tools.addWidget(_label("英雄", PEACH, bold=True), 1)
        tools.addWidget(_button("定位当前英雄", self._locate_current))
        heroes.addWidget(heading)
        self.hero_search = self._search("搜索英雄名称")
        heroes.addWidget(self.hero_search)
        self.hero_scroll = _Scroll(list_mode=True)
        self.hero_scroll.body.setSpacing(5)
        self.hero_scroll.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        heroes.addWidget(self.hero_scroll, 1)
        split.addWidget(left)

        right = QWidget()
        detail = _layout(right, spacing=8)
        header = _card()
        self.header = _layout(header, margin=9)
        detail.addWidget(header)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("dcHeroTabs")
        detail.addWidget(self.tabs, 1)

        self.relic_filter, self.relic_search, self.relic_scroll = self._catalog_tab(
            "关注纪念品", self.RELIC_FILTERS, "搜索纪念品",
        )
        self.relic_sections = (
            _Section("英雄主池", 205, 69),
            _Section("英雄补充池", 205, 69),
            _Section("全部纪念品", 205, 69),
        )
        for section in self.relic_sections:
            self.relic_scroll.body.addWidget(section, alignment=Qt.AlignmentFlag.AlignTop)

        self.affix_filter, self.affix_search, self.affix_scroll = self._catalog_tab(
            "关注强化词条", self.AFFIX_FILTERS, "搜索词条、技能或纪念品",
        )
        self.affix_sections = (
            _Section("英雄技能", 230, 88),
            _Section("纪念品词条", 230, 88),
            _Section("通用物品、邪异与奇遇", 230, 88),
        )
        for section in self.affix_sections:
            self.affix_scroll.body.addWidget(section, alignment=Qt.AlignmentFlag.AlignTop)
        self.tabs.currentChanged.connect(self.refresh)
        split.addWidget(right)
        split.setSizes([250, 650])
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)

    def _search(self, placeholder):
        search = QLineEdit(placeholderText=placeholder)
        search.setAccessibleName(placeholder)
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self.refresh)
        return search

    def _catalog_tab(self, title, filters, placeholder):
        pane = QWidget()
        body = _layout(pane, margin=7)
        toolbar = QWidget()
        tools = _layout(toolbar, horizontal=True)
        choice = QComboBox()
        choice.addItems(filters)
        choice.setAccessibleName(f"{title}筛选")
        choice.currentIndexChanged.connect(self.refresh)
        tools.addWidget(choice)
        search = self._search(placeholder)
        tools.addWidget(search, 1)
        body.addWidget(toolbar)
        scroll = _Scroll()
        body.addWidget(scroll, 1)
        self.tabs.addTab(pane, title)
        return choice, search, scroll

    def _changed(self, part, signature):
        if self.signatures.get(part) == signature:
            return False
        self.signatures[part] = signature
        return True

    def refresh(self, *_):
        state = self.actions
        current = state.hero_key
        first_display = self.selected_key is None
        if first_display:
            self.selected_key = current
        key = self.selected_key
        common = key == self.common_key
        for combo, hero_only in ((self.relic_filter, (2, 3)), (self.affix_filter, (2,))):
            with QSignalBlocker(combo):
                for index in hero_only:
                    combo.view().setRowHidden(index, common)
                if common and combo.currentIndex() in hero_only:
                    combo.setCurrentIndex(0)
        watched_relics = frozenset(state.watched_relics_for(key))
        watched_affixes = frozenset(state.watched_affixes_for(key))
        counts = {
            hero_key: (
                len(state.watched_relics_for(hero_key)),
                len(state.watched_affixes_for(hero_key)),
            )
            for hero_key in self.heroes
        }
        self._render_heroes(current, counts)
        self._render_header(key, key == current, *counts[key])
        if self.tabs.currentIndex() == 0:
            self._render_relics(key, watched_relics)
        else:
            self._render_affixes(key, watched_relics, watched_affixes)
        if first_display:
            QTimer.singleShot(0, self._scroll_to_selection)

    def _hero_matches(self, key, query):
        hero = self.heroes[key]
        return _matches(query, key, hero["name"], hero.get("english"), key.replace("_", " "))

    def _select_hero(self, key):
        if key != self.selected_key:
            self.selected_key = key
            self.refresh()

    def _locate_current(self):
        self.selected_key = key = self.actions.hero_key
        if not self._hero_matches(key, self.hero_search.text().strip().casefold()):
            with QSignalBlocker(self.hero_search):
                self.hero_search.clear()
        self.refresh()
        QTimer.singleShot(0, self._scroll_to_selection)

    def _scroll_to_selection(self):
        card = self.hero_cards.get(self.selected_key)
        if card is not None:
            self.hero_scroll.restore_timer.stop()
            self.hero_scroll.ensureWidgetVisible(card, 0, 8)

    def _render_heroes(self, current, counts):
        query = self.hero_search.text().strip().casefold()
        if not self._changed("heroes", (current, self.selected_key, query, counts)):
            return
        scroll = self.hero_scroll
        scroll.save_position()
        _clear(scroll.body)
        self.hero_cards.clear()
        for key, hero in self.heroes.items():
            if key != self.common_key and not self._hero_matches(key, query):
                continue
            selected = key == self.selected_key
            card = _button("", partial(self._select_hero, key))
            card.setObjectName("dcHeroCard")
            card.setProperty("dcState", "owned" if selected else "")
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            card.setFixedHeight(58)
            card.setAccessibleName(f"编辑 {hero['name']} 的关注配置")
            card.setToolTip(hero["name"])
            row = _layout(_tile_content(card), horizontal=True, margin=6, spacing=8)
            if key == self.common_key:
                row.addWidget(_badge("全", CYAN))
            else:
                row.addWidget(_icon(self.icon, hero.get("icon"), 42, 28))
            summary = QWidget()
            labels = _layout(summary, spacing=2)
            labels.addWidget(_Title(hero["name"], LAVENDER if selected else TEXT))
            relic_count, affix_count = counts[key]
            count_color = GOLD if (relic_count or affix_count) else MUTED
            count_label = _Title(f"纪念品 {relic_count} · 词条 {affix_count}", count_color, bold=bool(relic_count or affix_count))
            labels.addWidget(count_label)
            row.addWidget(summary, 1)
            if key == current:
                row.addWidget(_badge("当前", CYAN))
            self.hero_cards[key] = card
            scroll.body.addWidget(card)
        if len(self.hero_cards) == 1 and not self._hero_matches(self.common_key, query):
            scroll.body.addWidget(_label("没有符合条件的英雄", MUTED))
        scroll.restore_position()

    def _render_header(self, key, is_current, relic_count, affix_count):
        if not self._changed("header", (key, is_current, relic_count, affix_count)):
            return
        _clear(self.header)
        hero = self.heroes[key]
        identity = QWidget()
        row = _layout(identity, horizontal=True, spacing=8)
        if key == self.common_key:
            row.addWidget(_badge("全", CYAN))
        else:
            row.addWidget(_icon(self.icon, hero.get("icon"), 60, 40))
        summary = QWidget()
        labels = _layout(summary, spacing=2)
        labels.addWidget(_Title("通用（全英雄生效）" if key == self.common_key else hero["name"], PEACH))
        labels.addWidget(_badge(
            f"已关注纪念品 {relic_count} · 词条 {affix_count}",
        ), alignment=Qt.AlignmentFlag.AlignLeft)
        row.addWidget(summary, 1)
        if is_current:
            row.addWidget(_badge("当前英雄", CYAN))
        self.header.addWidget(identity)

        controls = QWidget()
        buttons = _layout(controls, horizontal=True)
        buttons.addStretch()
        if key != self.common_key:
            make_current = _button("设为当前英雄", partial(self.actions.set_hero, key))
            make_current.setEnabled(not is_current)
            buttons.addWidget(make_current)
        clear_label = "清空通用关注" if key == self.common_key else "清空该英雄关注"
        clear = _button(clear_label, partial(self.actions.clear_hero_watches, key))
        clear.setToolTip(f"清空 {hero['name']} 的纪念品和词条关注")
        clear.setEnabled(bool(relic_count or affix_count))
        buttons.addWidget(clear)
        self.header.addWidget(controls)

    def _render_relics(self, hero_key, watched):
        query = self.relic_search.text().strip().casefold()
        choice = self.relic_filter.currentIndex()
        common = frozenset(self.actions.common_watched_relics())
        if not self._changed("relics", (hero_key, watched, common, query, choice)):
            return
        self.relic_scroll.save_position()
        hero = self.heroes[hero_key]
        pools = (hero["relic"], hero["flex"], self.relics)
        shown = (2,) if hero_key == self.common_key else ((0, 1, 2), (2,), (0,), (1,))[choice]
        for index, (section, keys) in enumerate(zip(self.relic_sections, pools)):
            section.setVisible(index in shown)
            if index not in shown:
                continue
            cards = []
            for key in dict.fromkeys(keys):
                relic = self.relics.get(key)
                if relic is None or (choice == 1 and key not in watched and key not in common):
                    continue
                if _matches(query, key, relic["name"], relic.get("english"), relic.get("description")):
                    cards.append(self._relic_card(hero_key, key, relic, key in watched, hero_key != self.common_key and key in common))
            section.replace(cards)
        self.relic_scroll.restore_position()

    def _relic_card(self, hero_key, key, relic, watched, inherited):
        name = relic["name"]
        action = partial(self.actions.toggle_watch_relic, key, hero_key=hero_key)
        card = _card("watched" if watched else "", action)
        card.setAccessibleName(f"{'取消关注' if watched else '关注'}纪念品 {name}")
        row = _layout(_tile_content(card), horizontal=True, margin=7)
        row.addWidget(_icon(self.icon, relic.get("icon"), 40, 36))
        row.addWidget(_Title(name, GOLD if watched else TEXT), 1)
        if inherited:
            row.addWidget(_badge("通用", CYAN))
        row.addWidget(_label("★" if watched else "☆", GOLD if watched else MUTED))
        card.setToolTip("\n".join(filter(None, (name, relic.get("description")))))
        return card

    def _render_affixes(self, hero_key, relics_watched, affixes_watched):
        query = self.affix_search.text().strip().casefold()
        choice = self.affix_filter.currentIndex()
        common_relics = frozenset(self.actions.common_watched_relics())
        common_affixes = frozenset(self.actions.common_watched_affixes())
        effective_relics = relics_watched | common_relics
        if not self._changed("affixes", (hero_key, effective_relics, affixes_watched, common_affixes, query, choice)):
            return
        self.affix_scroll.save_position()

        def watched_souvenir(record):
            return not effective_relics.isdisjoint(record.get("targetKeys", ()))

        souvenir = sorted(self.souvenir_affixes, key=lambda record: not watched_souvenir(record))
        pools = (self.skills.get(hero_key, ()), souvenir, self.shared_affixes)
        shown = ((0, 1, 2), (0, 1, 2), (0,), (1,), (1,), (2,))[choice]
        if hero_key == self.common_key:
            shown = tuple(index for index in shown if index != 0)
        for index, (section, records) in enumerate(zip(self.affix_sections, pools)):
            section.setVisible(index in shown)
            if index not in shown:
                continue
            cards = []
            for record in records:
                watched = record["id"] in affixes_watched
                if (choice == 1 and not watched and record["id"] not in common_affixes) or (choice == 3 and not watched_souvenir(record)):
                    continue
                if _matches(
                    query, record["id"], record["name"], record.get("target"),
                    record.get("targetEnglish"), record.get("eventNpc"), record.get("description"),
                    *record.get("targetKeys", ()),
                ):
                    cards.append(self._affix_card(hero_key, record, watched, hero_key != self.common_key and record["id"] in common_affixes))
            section.replace(cards)
        self.affix_scroll.restore_position()

    def _affix_card(self, hero_key, record, watched, inherited):
        name = record["name"]
        action = partial(self.actions.toggle_affix, record["id"], hero_key=hero_key)
        card = _card("watched" if watched else "", action)
        card.setAccessibleName(f"{'取消关注' if watched else '关注'}词条 {name}")
        inner = _layout(_tile_content(card), horizontal=True, margin=7, spacing=8)
        icon_path = _affix_icon_path(self.actions.data, record)
        if icon_path:
            inner.addWidget(_icon(self.icon, icon_path, 38, 38))
        summary = QWidget()
        body = _layout(summary, spacing=2)
        inner.addWidget(summary, 1)
        heading = QWidget()
        header = _layout(heading, horizontal=True)
        header.addWidget(_Title(name, GOLD if watched else TEXT), 1)
        if inherited:
            header.addWidget(_badge("通用", CYAN))
        header.addWidget(_label("★" if watched else "☆", GOLD if watched else MUTED))
        body.addWidget(heading)

        pool = POOL_LABELS[record["pool"]]
        target = record.get("target") or record.get("eventNpc") or pool
        meta = " · ".join(dict.fromkeys((target, pool, _tier_range(record))))
        body.addWidget(_Title(meta, LAVENDER, bold=False))
        stats = self._stat_summary(record)
        if stats:
            body.addWidget(_Title(stats, MUTED, bold=False))
        card.setToolTip("\n".join(filter(None, (name, meta, stats, record.get("description")))))
        return card

    @staticmethod
    def _stat_summary(record):
        parts = []
        for stat in record.get("stats", ()):
            values = stat.get("values", ())
            if len(values) == len(TIERS) and any(record["tiers"]):
                values = [value for value, enabled in zip(values, record["tiers"]) if enabled]
            if values:
                unit = stat.get("unit", "")
                numbers = " / ".join(f"{value}{unit}" for value in values)
                qualifier = "每阶 " if "perRarity" in stat else ""
                label = stat.get("label") or stat.get("key", "")
                parts.append(f"{label} {qualifier}{numbers}")
        return " · ".join(dict.fromkeys(parts)) or record.get("description", "")


class _History(QWidget):
    def __init__(self, actions, icon):
        super().__init__()
        self.actions, self.icon = actions, icon
        self.signature = None
        body = _layout(self)
        toolbar = QWidget()
        controls = _layout(toolbar, horizontal=True)
        self.count = _label(color=MUTED)
        controls.addWidget(self.count, 1)
        controls.addWidget(_button("读取当前商店", actions.read_screen))
        controls.addWidget(_button("设置", actions.open_settings))
        body.addWidget(toolbar)
        self.scroll = _Scroll(list_mode=True)
        self.scroll.body.setSpacing(6)
        body.addWidget(self.scroll, 1)

    def refresh(self):
        state = self.actions
        history = tuple(state.history)
        fixed, skipped = frozenset(state.fixed), frozenset(state.skipped)
        signature = (history, fixed, skipped)
        if signature == self.signature:
            return
        self.signature = signature
        self.count.setText(f"{len(history)} 条记录  ·  固定 {len(fixed)}  ·  跳过 {len(skipped)}")
        self.scroll.save_position()
        _clear(self.scroll.body)
        if not history:
            self.scroll.body.addWidget(_label("暂无商店识别记录", MUTED))
        for when, stage, slot, key, score in reversed(history):
            self.scroll.body.addWidget(self._row(when, stage, slot, key, score, key in fixed, key in skipped))
        self.scroll.restore_position()

    def _row(self, when, stage, slot, key, score, fixed, skipped):
        state = self.actions
        item = state.data["items"].get(key) or state.data["relics"].get(key) or {}
        card = _card("watched" if fixed else "")
        body = _layout(card, horizontal=True, margin=8, spacing=8)
        body.addWidget(_icon(self.icon, item.get("icon"), 44, 34))
        summary = QWidget()
        info = _layout(summary, spacing=2)
        info.addWidget(_Title(state.item_name(key)))
        info.addWidget(_label(f"{when}  ·  {stage}  ·  {slot}", MUTED, wrap=True))
        body.addWidget(summary, 1)
        body.addWidget(_badge(f"匹配度 {_percent(score)}", CYAN))
        if key in state.data["items"]:
            fix_button = _button("取消固定" if fixed else "固定", partial(state.mark_history, key, True))
            skip_button = _button("取消跳过" if skipped else "跳过", partial(state.mark_history, key, False))
            body.addWidget(fix_button)
            body.addWidget(skip_button)
        return card


class AssistantViews(QWidget):
    """Page stack indexed by the main window's navigation."""

    def __init__(self, actions, icon):
        super().__init__()
        self.setStyleSheet(VIEW_STYLE)
        self.stack = QStackedWidget()
        _layout(self).addWidget(self.stack)
        self.pages = (
            _Equipment(actions, icon), _Relics(actions, icon),
            _Augments(actions, icon, partial(self.set_page, 1)), _History(actions, icon),
        )
        for page in self.pages:
            self.stack.addWidget(page)

    def set_page(self, index):
        self.stack.setCurrentIndex(index)
        self.refresh()

    def refresh(self):
        self.stack.currentWidget().refresh()
