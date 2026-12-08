"""Tk views for the desktop panel, shop calibration, and in-game HUD."""

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk
from .screen import NormalizedRect
from .shop_highlight import make_click_through

BG = "#10151d"
PANEL = "#181f2a"
FIELD = "#222c39"
TEXT = "#e7eef6"
MUTED = "#a6b5c5"
TEAL = "#62dfc9"
GOLD = "#f3c476"
TIERS = ("普通", "罕见", "稀有", "传说")
TIER_COLORS = ("#8297ac", "#68cbad", "#87a4fa", GOLD)
TAB_NAMES = ("下一轮强化概率", "常规装备", "古董", "限时特惠", "纪念品", "商店记录")
POOLS = {
    "standard": "英雄技能", "shard": "魔晶", "scepter": "神杖",
    "scepter_only": "神杖专属", "souvenir": "纪念品",
    "item": "通用物品", "eldritch": "邪异", "event": "奇遇",
}


def percent(value):
    return f"{value:.2%}"


def table(parent, headings, widths, height=10, icons=False):
    frame = ttk.Frame(parent)
    columns = tuple(str(i) for i in range(len(headings)))
    tree = ttk.Treeview(frame, columns=columns, show="tree headings" if icons else "headings",
                        height=height, selectmode="browse")
    for column, label, width in zip(columns, headings, widths):
        tree.heading(column, text=label)
        tree.column(column, width=width, minwidth=min(width, 60), stretch=column == "0",
                    anchor="w" if column == "0" else "center")
    if icons:
        tree.heading("#0", text="")
        tree.column("#0", width=50, stretch=False)
    bar = ttk.Scrollbar(frame, command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    return frame, tree


def replace_rows(tree, rows):
    selection = tree.selection()
    old = set(tree.get_children())
    for position, (key, values, icon, tags) in enumerate(rows):
        if key in old:
            tree.item(key, values=values, image=icon, tags=tags)
            tree.move(key, "", position)
            old.remove(key)
        else:
            tree.insert("", position, iid=key, values=values, image=icon, tags=tags)
    if old:
        tree.delete(*old)
    if selection and tree.exists(selection[0]) and tree.selection() != selection:
        tree.selection_set(selection)


def selected(tree):
    selection = tree.selection()
    return selection[0] if selection else ""


class AssistantUI:
    def __init__(self, root, data, assets_root: Path, actions):
        self.root, self.data, self.assets_root, self.actions = root, data, assets_root, actions
        self._images = {}
        self.root.title("Dota 2 迷乱奇境助手")
        self.root.geometry("1110x750")
        self.root.minsize(840, 600)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)
        self._style()

        self.hero_labels = {f"{h['name']} · {key}": key for key, h in data["heroes"].items()}
        self.stage_labels = {f"{s['index']:02d}  {s['name']}": s["index"] for s in data["stages"]}
        self.hero = tk.StringVar(value=next(iter(self.hero_labels)))
        self.current = tk.StringVar(value="未开始")
        self.next_stage = tk.StringVar(value="自动")
        self.gold = tk.StringVar(value="0")
        self.luck = tk.StringVar(value="0")
        self.ascension = tk.StringVar(value="0")
        self.pity = tk.StringVar(value="0")
        self.rolls = tk.StringVar(value="3")
        self.vendor = tk.StringVar(value="跟随关卡")
        self.shard = tk.BooleanVar()
        self.scepter = tk.BooleanVar()
        self.active_item = tk.BooleanVar(value=True)
        self.scroll_luck = tk.BooleanVar()
        self.manual_refresh = tk.BooleanVar()
        self.search = tk.StringVar()
        self.pool = tk.StringVar(value="全部分类")
        self.forecast_note = tk.StringVar()
        self.watch_rate = tk.StringVar()
        self.connection = tk.StringVar(value="等待 GSI")
        self.stage_summary = tk.StringVar()
        self.footer = tk.StringVar(value="Ctrl+Alt+F8 读屏   ·   F9 面板 / HUD   ·   F10 显隐")
        self.relic_count = tk.StringVar()
        self._header()

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=14)
        self.predict = self._tab(TAB_NAMES[0])
        self._build_predict()
        self.equipment = {}
        for title in TAB_NAMES[1:4]:
            self._build_equipment(title)
        self._build_relics()
        self._build_history()
        ttk.Label(root, textvariable=self.footer, style="Muted.TLabel").pack(anchor="w", padx=16, pady=7)
        for v in (self.hero, self.current, self.next_stage, self.gold, self.luck, self.pity,
                  self.ascension, self.rolls, self.vendor, self.shard, self.scepter,
                  self.active_item, self.scroll_luck, self.search, self.pool, self.manual_refresh):
            v.trace_add("write", lambda *_: self.actions.schedule_refresh())
        self.hero_box.bind("<<ComboboxSelected>>", lambda _: self.actions.hero_changed())
        self.current_box.bind("<<ComboboxSelected>>", lambda _: self.actions.stage_changed())
        self.root.protocol("WM_DELETE_WINDOW", self.actions.close)

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, font=("Microsoft YaHei UI", 10))
        style.configure("TButton", background=FIELD, padding=(9, 5))
        style.configure("TCombobox", fieldbackground=FIELD, arrowcolor=TEXT)
        style.configure("TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT)
        style.configure("TSpinbox", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)])
        style.map("TButton", background=[("active", "#33465b")])
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 17, "bold"))
        style.configure("Metric.TLabel", foreground=TEAL, font=("Microsoft YaHei UI", 13, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT, rowheight=29)
        style.map("Treeview", background=[("selected", "#2e4e62")], foreground=[("selected", TEXT)])
        style.configure("Treeview.Heading", background=FIELD, foreground=TEXT, padding=(5, 5))
        style.configure("TNotebook.Tab", padding=(14, 8))
        style.map("TNotebook.Tab", background=[("selected", FIELD)])
        for i, color in enumerate(TIER_COLORS):
            style.configure(f"Tier{i}.Horizontal.TProgressbar", background=color, troughcolor=PANEL,
                            lightcolor=color, darkcolor=color)

    def _header(self):
        top = ttk.Frame(self.root)
        top.pack(fill="x", padx=16, pady=(12, 7))
        ttk.Label(top, text="迷乱奇境助手", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="MIDWAY  /  7014", style="Muted.TLabel").pack(side="left", padx=12)
        ttk.Button(top, text="设置", command=self.actions.open_settings).pack(side="right")
        ttk.Button(top, text="极简 HUD", command=self.actions.toggle_hud).pack(side="right", padx=6)
        ttk.Label(top, textvariable=self.connection, style="Metric.TLabel").pack(side="right", padx=12)
        row = ttk.Frame(self.root)
        row.pack(fill="x", padx=16, pady=(0, 10))
        ttk.Label(row, text="英雄").pack(side="left")
        self.hero_box = ttk.Combobox(row, textvariable=self.hero, values=tuple(self.hero_labels),
                                     state="readonly", width=22)
        self.hero_box.pack(side="left", padx=(4, 8))
        ttk.Label(row, text="当前").pack(side="left")
        self.current_box = ttk.Combobox(row, textvariable=self.current,
                                        values=("未开始", *self.stage_labels), state="readonly", width=13)
        self.current_box.pack(side="left", padx=(4, 8))
        ttk.Label(row, text="下一轮").pack(side="left")
        ttk.Combobox(row, textvariable=self.next_stage, values=("自动", *self.stage_labels),
                     state="readonly", width=13).pack(side="left", padx=(4, 8))
        for label, var, width in (("金币", self.gold, 7), ("运气 %", self.luck, 6),
                                  ("升格", self.ascension, 4)):
            self._entry(row, label, var, width)

    @staticmethod
    def _entry(parent, label, var, width):
        ttk.Label(parent, text=label).pack(side="left")
        ttk.Entry(parent, textvariable=var, width=width).pack(side="left", padx=(4, 8))

    def _tab(self, title):
        frame = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(frame, text=title)
        return frame

    def _build_predict(self):
        page = self.predict
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=(0, 7))
        for label, var in (("魔晶", self.shard), ("神杖", self.scepter), ("有主动装备", self.active_item),
                           ("卷轴受运气影响", self.scroll_luck)):
            ttk.Checkbutton(controls, text=label, variable=var).pack(side="left", padx=(0, 8))
        self._entry(controls, "附魔槽", self.rolls, 4)
        self._entry(controls, "传说递增", self.pity, 4)
        ttk.Combobox(controls, textvariable=self.vendor, values=("跟随关卡", "启用卷轴", "关闭卷轴"),
                     state="readonly", width=12).pack(side="left")

        ttk.Button(controls, text="已拥有纪念品", command=lambda: self.tabs.select(self.relic_page)).pack(side="left", padx=5)

        metrics = ttk.Frame(page)
        metrics.pack(fill="x", pady=(0, 7))
        self.tier_vars, self.tier_bars = [], []
        for i, tier in enumerate(TIERS):
            block = ttk.Frame(metrics)
            block.pack(side="left", fill="x", expand=True, padx=(0, 10))
            ttk.Label(block, text=f"{i + 1} 阶  {tier}").pack(anchor="w")
            bar = ttk.Progressbar(block, maximum=100, style=f"Tier{i}.Horizontal.TProgressbar")
            bar.pack(fill="x")
            value = tk.StringVar()
            ttk.Label(block, textvariable=value, style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
            self.tier_vars.append(value)
            self.tier_bars.append(bar)
        note = ttk.Frame(page)
        note.pack(fill="x", pady=(0, 7))
        ttk.Label(note, textvariable=self.watch_rate, style="Metric.TLabel").pack(side="left")
        ttk.Label(note, textvariable=self.forecast_note, style="Muted.TLabel").pack(side="right")

        split = ttk.Panedwindow(page, orient="horizontal")
        split.pack(fill="both", expand=True)
        groups, affixes = ttk.Frame(split, padding=(0, 0, 8, 0)), ttk.Frame(split)
        split.add(groups, weight=1)
        split.add(affixes, weight=2)
        ttk.Label(groups, text="目标与已有词条").pack(anchor="w")
        group_actions = ttk.Frame(groups)
        group_actions.pack(fill="x", pady=3)
        ttk.Button(group_actions, text="+ 层数", command=lambda: self.actions.change_stacks(selected(self.groups), 1)).pack(side="left")
        ttk.Button(group_actions, text="− 层数", command=lambda: self.actions.change_stacks(selected(self.groups), -1)).pack(side="left", padx=4)
        group_frame, self.groups = table(groups, ("技能 / 分组", "层", "权重", "下轮"),
                                        (108, 35, 57, 62), height=8)
        group_frame.pack(fill="both", expand=True)
        self.groups.tag_configure("locked", foreground=MUTED)

        filters = ttk.Frame(affixes)
        filters.pack(fill="x", pady=(0, 4))
        ttk.Entry(filters, textvariable=self.search, width=15).pack(side="left")
        ttk.Combobox(filters, textvariable=self.pool, values=("全部分类", *POOLS.values(), "已关注"),
                     state="readonly", width=12).pack(side="left", padx=5)
        ttk.Button(filters, text="关注 / 取消", command=lambda: self.actions.toggle_affix(selected(self.affixes))).pack(side="left")
        affix_frame, self.affixes = table(affixes, ("强化", "分类", "商店", "卷轴", "下轮"),
                                         (155, 70, 62, 62, 62), height=8)
        affix_frame.pack(fill="both", expand=True)
        self.affixes.tag_configure("watched", foreground=GOLD)
        self.affixes.bind("<<TreeviewSelect>>", lambda _: self.actions.show_affix_detail(selected(self.affixes)))
        self.affix_detail = self._details(page, 6)

    @staticmethod
    def _details(parent, height):
        frame = ttk.Frame(parent)
        frame.pack(fill="x", pady=(6, 0))
        widget = tk.Text(frame, height=height, wrap="word", background=PANEL, foreground=TEXT,
                         relief="flat", borderwidth=0, padx=8, pady=6, font=("Microsoft YaHei UI", 10))
        bar = ttk.Scrollbar(frame, command=widget.yview)
        widget.configure(state="disabled", yscrollcommand=bar.set)
        widget.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        return widget

    @staticmethod
    def write_details(widget, value):
        if widget.get("1.0", "end-1c") == value:
            return
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def _build_equipment(self, title):
        page = self._tab(title)
        controls = ttk.Frame(page)
        controls.pack(fill="x", pady=(0, 5))
        ttk.Label(controls, textvariable=self.stage_summary, style="Muted.TLabel").pack(side="left")
        ttk.Checkbutton(controls, text="手动刷新权重", variable=self.manual_refresh).pack(side="right")
        headings = ("装备", "价格", "装备分支", "单槽边际", "关注") if title == "限时特惠" else (
            "装备", "全价", "缺件费用", "刷新边际", "关注")
        frame, tree = table(page, headings, (200, 80, 105, 110, 75), icons=True)
        tree.tag_configure("watched", foreground=GOLD)
        ttk.Button(controls, text="关注 / 取消", command=lambda: self.actions.toggle_item(selected(tree))).pack(side="right", padx=5)
        if title == "限时特惠":
            self.limited_note = tk.StringVar()
            ttk.Label(page, textvariable=self.limited_note, style="Metric.TLabel").pack(anchor="w", pady=(0, 5))
        frame.pack(fill="both", expand=True)
        detail = self._details(page, 6)
        tree.bind("<<TreeviewSelect>>", lambda _: self.actions.show_item_detail(title, selected(tree)))
        tree.bind("<Double-1>", lambda _: self.actions.toggle_item(selected(tree)))
        self.equipment[title] = (tree, detail)

    def _build_relics(self):
        page = self.relic_page = self._tab("纪念品")
        row = ttk.Frame(page)
        row.pack(fill="x", pady=(0, 6))
        ttk.Label(row, textvariable=self.relic_count, style="Metric.TLabel").pack(side="left")
        ttk.Button(row, text="切换已拥有", command=lambda: self.actions.toggle_relic(selected(self.relics))).pack(side="right")
        self.relic_search = tk.StringVar()
        self.relic_search.trace_add("write", lambda *_: self.actions.schedule_refresh())
        self._entry(row, "搜索", self.relic_search, 20)
        frame, self.relics = table(page, ("纪念品", "英雄池", "已拥有"), (210, 100, 85), icons=True)
        frame.pack(fill="both", expand=True)
        self.relics.tag_configure("owned", foreground=TEAL)
        self.relics.bind("<<TreeviewSelect>>", lambda _: self.actions.show_relic_detail(selected(self.relics)))
        self.relics.bind("<Double-1>", lambda _: self.actions.toggle_relic(selected(self.relics)))
        self.relic_detail = self._details(page, 6)

    def _build_history(self):
        page = self._tab("商店记录")
        row = ttk.Frame(page)
        row.pack(fill="x", pady=(0, 7))
        ttk.Button(row, text="读取当前商店", command=self.actions.read_screen).pack(side="left")
        ttk.Button(row, text="标记 / 取消跳过", command=lambda: self.actions.mark_history(selected(self.history), False)).pack(side="left", padx=5)
        ttk.Button(row, text="标记 / 取消固定", command=lambda: self.actions.mark_history(selected(self.history), True)).pack(side="left")
        frame, self.history = table(page, ("识别物品", "时间", "关卡", "位置", "匹配度", "标签"),
                                    (195, 85, 105, 95, 90, 90), icons=True)
        frame.pack(fill="both", expand=True)

    def icon(self, path):
        if not path:
            return ""
        if path not in self._images:
            try:
                with Image.open(self.assets_root / path) as image:
                    self._images[path] = ImageTk.PhotoImage(image.convert("RGBA").resize((36, 24), Image.Resampling.LANCZOS))
            except OSError:
                self._images[path] = ""
        return self._images[path]


class CalibrationDialog:
    REGIONS = {
        "product_1": "成品 1", "product_2": "成品 2", "product_3": "成品 3",
        "round_foreground": "战斗关卡文字", "round_background": "后台关卡文字",
    }

    def __init__(self, root, image, rectangles, on_save):
        self.win = tk.Toplevel(root, bg=BG)
        self.win.title("商店与关卡截图校准")
        self.win.attributes("-topmost", True)
        self.rectangles = dict(rectangles)
        self.on_save = on_save
        preview = image.copy()
        preview.thumbnail((min(1000, root.winfo_screenwidth() - 100),
                           min(660, root.winfo_screenheight() - 220)))
        self.width, self.height = preview.size
        self.preview = ImageTk.PhotoImage(preview)
        row = ttk.Frame(self.win, padding=7)
        row.pack(fill="x")
        self.key = tk.StringVar(value=self.REGIONS["product_1"])
        self.selector = ttk.Combobox(row, textvariable=self.key, state="readonly", width=17)
        self.selector.pack(side="left")
        self._update_choices()
        ttk.Button(row, text="添加小图标", command=self._add_small).pack(side="left", padx=5)
        ttk.Button(row, text="清除选区", command=self._remove).pack(side="left")
        ttk.Button(row, text="保存", command=self._save).pack(side="right")
        ttk.Label(row, text="拖动框选单个图标或关卡文字", style="Muted.TLabel").pack(side="right", padx=10)
        self.canvas = tk.Canvas(self.win, width=self.width, height=self.height, highlightthickness=0)
        self.canvas.pack()
        self.canvas.create_image(0, 0, image=self.preview, anchor="nw")
        self.start = None
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self._draw()

    def _update_choices(self):
        small = sorted(key for key in self.rectangles if key.startswith("small_"))
        self.names = {**self.REGIONS, **{key: f"小图标 {key[6:]}" for key in small}}
        self.selector.configure(values=tuple(self.names.values()))

    def _id(self):
        return next(key for key, value in self.names.items() if value == self.key.get())

    def _add_small(self):
        index = next(i for i in range(1, 1000) if f"small_{i}" not in self.names)
        key = f"small_{index}"
        self.names[key] = f"小图标 {index}"
        self.selector.configure(values=tuple(self.names.values()))
        self.key.set(self.names[key])

    def _remove(self):
        self.rectangles.pop(self._id(), None)
        self._draw()

    def _press(self, event):
        self.start = (event.x, event.y)

    def _drag(self, event):
        if self.start is None:
            return
        self.canvas.delete("draft")
        self.canvas.create_rectangle(*self.start, event.x, event.y, outline=GOLD, width=2, tags="draft")

    def _release(self, event):
        if self.start is None:
            return
        x0, x1 = sorted((self.start[0], max(0, min(self.width, event.x))))
        y0, y1 = sorted((self.start[1], max(0, min(self.height, event.y))))
        if x1 - x0 >= 4 and y1 - y0 >= 4:
            self.rectangles[self._id()] = NormalizedRect(x0 / self.width, y0 / self.height,
                                                         (x1 - x0) / self.width, (y1 - y0) / self.height)
        self.start = None
        self._draw()

    def _draw(self):
        self.canvas.delete("region", "draft")
        for key, rect in self.rectangles.items():
            x, y, w, h = rect.as_list()
            color = GOLD if key.startswith("product") else TEAL
            self.canvas.create_rectangle(x * self.width, y * self.height, (x + w) * self.width,
                                         (y + h) * self.height, outline=color, width=2, tags="region")
            self.canvas.create_text(x * self.width + 4, y * self.height + 2, text=self.names[key],
                                    fill=color, anchor="nw", tags="region")

    def _save(self):
        self.on_save(self.rectangles)
        self.win.destroy()


class Hud:
    def __init__(self, root):
        self.window = tk.Toplevel(root, bg=PANEL)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.94)
        self.title = tk.Label(self.window, background=PANEL, foreground=TEAL, anchor="w",
                              font=("Microsoft YaHei UI", 11, "bold"))
        self.title.pack(fill="x", padx=10, pady=(6, 0))
        self.text = tk.Label(self.window, background=PANEL, foreground=TEXT, justify="left", anchor="w",
                             font=("Microsoft YaHei UI", 10), wraplength=335)
        self.text.pack(fill="x", padx=10, pady=(2, 7))
        self.visible = False

    def show(self, area, title, value):
        self.title.configure(text=title)
        self.text.configure(text=value)
        x = area.left + max(0, area.width - 365)
        y = area.top + min(80, max(0, area.height - 140))
        self.window.geometry(f"{min(350, area.width)}x{self.window.winfo_reqheight()}{x:+d}{y:+d}")
        if not self.visible:
            self.window.update_idletasks()
            make_click_through(self.window)
            self.window.state("normal")
            make_click_through(self.window)
            self.visible = True

    def hide(self):
        if self.visible:
            self.window.withdraw()
            self.visible = False
