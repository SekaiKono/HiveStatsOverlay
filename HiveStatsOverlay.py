import requests
from concurrent.futures import ThreadPoolExecutor
import re
import os
import sys
import json
import tkinter as tk
from tkinter import ttk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

# ================= 設定區 =================
DEFAULT_LOG_FILE_DISPLAY = r"%LOCALAPPDATA%\OderSoClient\msglog.txt"   # 顯示給使用者看的通用寫法（不含使用者名稱）
DEFAULT_LOG_FILE = os.path.expandvars(DEFAULT_LOG_FILE_DISPLAY)          # 實際使用的完整路徑（自動換成目前使用者的）
DEFAULT_GAME = "bed" 
API_URL = "https://api.hivebackpack.com/lookup/players/{}"
MAX_WORKERS = 10  # 同時查詢的最大人數

# 可切換的遊戲模式（不含 wars / parkour / sky-classic / sky-kits）
GAME_MODES = [
    "bed", "hide", "dr", "murder", "sg", "sky", "ctf",
    "drop", "ground", "build", "party", "bridge", "grav",
]
WATCH_INTERVAL_MS = 500  # 監聽模式下，每隔多久檢查一次 msglog.txt 有沒有新訊息

# 加入訊息（已去除 § 顏色碼後）長這樣：
#   » yashirin3826已加入。[5/12]      » Tsumugi Suzu joined. [16/16]
JOIN_PATTERNS = [
    re.compile(r"»\s*(.+?)已加入[。.]?\s*\[\d+/\d+\]"),
    re.compile(r"»\s*(.+?)\s+joined\.?\s*\[\d+/\d+\]"),
]
# 匿名模式不會顯示名字（「一位玩家加入。」/「A player joined.」），這類訊息要忽略
ANONYMOUS_NAMES = {"一位玩家", "一名玩家", "a player"}
# ==========================================

def resource_path(name):
    # 打包成 exe 後，附帶的檔案會被解壓縮到暫存資料夾（sys._MEIPASS），要從那裡找
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)

APP_NAME = "HiveStatsOverlay"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
DEFAULT_CONFIG = {"language": "", "log_file": ""}   # log_file 留空 = 自動偵測

LANGUAGES = {"zh": "中文", "en": "English"}

# 所有會顯示在畫面上的文字都集中在這裡；要新增語言只要再加一組
STRINGS = {
    "zh": {
        "refresh": "🔄 刷新",
        "watch": "👁 監聽",
        "mode": "模式:",
        "collapse": "➖ 摺疊",
        "expand": "➕ 展開",
        "ready": "等待刷新...",
        "reading": "讀取中...",
        "no_file": "找不到檔案",
        "no_players": "找不到玩家",
        "read_failed": "讀取失敗",
        "querying": "查詢中 [{game}]... ({done}/{total})",
        "query_done": "✅ 查詢完成 [{game}]",
        "watching": "👁 監聽中",
        "watch_off": "監聽已關閉",
        "cleared": "✅ 已清除 msglog.txt",
        "file_busy": "❌ 檔案被佔用，請先關閉客戶端",
        "clear_failed": "❌ 清除失敗: {err}",
        "no_data": "無數據",
        "net_error": "網路錯誤",
        "title_count": "{base} - {n} 人",
        "settings_title": "設定",
        "language": "語言 / Language",
        "log_path": "紀錄檔路徑 (msglog.txt)",
        "browse": "瀏覽...",
        "browse_title": "選擇 msglog.txt",
        "path_hint": "留空 = 自動偵測\n自動偵測位置：{path}",
        "clear_desc": "清空 msglog.txt 並重新整理表格",
        "clear_btn": "🗑 清除紀錄檔",
        "save": "儲存",
        "cancel": "取消",
        "config_failed": "無法儲存設定檔，設定只會在這次執行中生效。",
    },
    "en": {
        "refresh": "🔄 Refresh",
        "watch": "👁 Watch",
        "mode": "Mode:",
        "collapse": "➖ Hide",
        "expand": "➕ Show",
        "ready": "Ready",
        "reading": "Reading...",
        "no_file": "File not found",
        "no_players": "No players found",
        "read_failed": "Read failed",
        "querying": "Querying [{game}]... ({done}/{total})",
        "query_done": "✅ Done [{game}]",
        "watching": "👁 Watching",
        "watch_off": "Watch off",
        "cleared": "✅ msglog.txt cleared",
        "file_busy": "❌ File in use - close the client first",
        "clear_failed": "❌ Clear failed: {err}",
        "no_data": "No data",
        "net_error": "Net error",
        "title_count": "{base} - {n} players",
        "settings_title": "Settings",
        "language": "Language",
        "log_path": "Log file path (msglog.txt)",
        "browse": "Browse...",
        "browse_title": "Select msglog.txt",
        "path_hint": "Leave empty = auto-detect\nAuto-detected location: {path}",
        "clear_desc": "Empty msglog.txt and refresh the table",
        "clear_btn": "🗑 Clear log file",
        "save": "Save",
        "cancel": "Cancel",
        "config_failed": "Could not save the settings file. Changes only apply to this session.",
    },
}


def detect_language():
    """第一次開啟（還沒有設定檔）時，依系統語言決定：中文系統用中文，其他一律英文。"""
    try:
        import ctypes
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "zh" if (langid & 0x3FF) == 0x04 else "en"   # 0x04 = 中文（繁/簡）
    except Exception:
        try:
            import locale
            loc = (locale.getlocale()[0] or "").lower()
            return "zh" if loc.startswith("zh") or "chinese" in loc else "en"
        except Exception:
            return "en"


def load_config():
    """讀取 config.json；檔案不存在或內容壞掉就直接用預設值，不影響程式啟動。"""
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for key in cfg:
                if isinstance(data.get(key), str):
                    cfg[key] = data[key]
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)   # 先寫暫存檔再取代，避免寫到一半當機造成設定檔損壞
        return True
    except Exception:
        return False


class HiveHelperApp:
    def __init__(self, root):
        self.root = root
        # 讀取設定檔（語言、紀錄檔路徑）
        self.cfg = load_config()
        self.lang = self.cfg["language"] if self.cfg["language"] in LANGUAGES else detect_language()
        self.settings_win = None

        self.base_title = "HIVE Stats"
        self.root.title(self.base_title)
        try:
            self.root.iconbitmap(resource_path("HiveStatsOverlay.ico"))
        except Exception:
            pass  # 找不到圖示檔時就用預設圖示，不要讓程式因此打不開

        # 視窗大小與位置
        self.expanded_geometry = "500x230+50+20" 
        self.collapsed_geometry = "180x35+320+20" 
        
        self.root.geometry(self.expanded_geometry) 
        self.root.resizable(False, True)  # 寬度固定，只能調整高度
        self.root.attributes("-topmost", True) 
        self.is_collapsed = False 

        # 目前選擇的遊戲模式
        self.game_var = tk.StringVar(value=DEFAULT_GAME)
        # 用來判斷查詢結果是否過期（查詢途中切換模式/刷新時，舊結果會被丟棄）
        self.query_id = 0

        # 即時監聽相關狀態
        self.watch_var = tk.BooleanVar(value=False)
        self.watch_pos = 0            # 已讀到 msglog.txt 的哪個位置（bytes）
        self.watch_job = None         # root.after 的排程編號，關閉時用來取消
        self.watch_players = []       # 監聽期間偵測到加入的玩家（刷新/切換模式時會保留）
        self.current_names = set()    # 目前表格裡的玩家（小寫），用來避免重複加入
        
        # --- 頂部控制區 ---
        self.top_frame = tk.Frame(root)
        self.top_frame.pack(fill=tk.X, padx=5, pady=5)
        
        self.toggle_btn = tk.Button(self.top_frame, text=self.t("collapse"), font=("微軟正黑體", 9, "bold"), bg="#ffaa00", fg="white", command=self.toggle_collapse, width=8)
        self.toggle_btn.pack(side=tk.RIGHT, padx=2)

        # 🆕 設定按鈕（語言、紀錄檔路徑、清除紀錄檔都在裡面）
        self.settings_btn = tk.Button(self.top_frame, text="⚙", font=("微軟正黑體", 9, "bold"), bg="#607d8b", fg="white", command=self.open_settings, width=3)
        self.settings_btn.pack(side=tk.RIGHT, padx=2)

        self.refresh_btn = tk.Button(self.top_frame, text=self.t("refresh"), font=("微軟正黑體", 9, "bold"), bg="#4CAF50", fg="white", command=self.process_file, width=8)
        self.refresh_btn.pack(side=tk.LEFT, padx=2)

        # 🆕 即時監聽開關（開啟時按鈕會變藍色）
        self.watch_btn = tk.Checkbutton(
            self.top_frame, text=self.t("watch"), variable=self.watch_var, command=self.toggle_watch,
            indicatoron=False, font=("微軟正黑體", 9, "bold"), width=7,
            bg="#757575", fg="white", activebackground="#8e8e8e", activeforeground="white",
            selectcolor="#2196f3"
        )
        self.watch_btn.pack(side=tk.LEFT, padx=2)

        # 🆕 遊戲模式下拉選單
        self.mode_label = tk.Label(self.top_frame, text=self.t("mode"), font=("微軟正黑體", 9))
        self.mode_label.pack(side=tk.LEFT, padx=(8, 0))
        self.game_combo = ttk.Combobox(
            self.top_frame, textvariable=self.game_var, values=GAME_MODES,
            state="readonly", width=7, font=("Consolas", 10)
        )
        self.game_combo.pack(side=tk.LEFT, padx=2)
        self.game_combo.bind("<<ComboboxSelected>>", self.on_game_change)
        
        self.status_label = tk.Label(self.top_frame, text=self.t("ready"), font=("微軟正黑體", 9))
        self.status_label.pack(side=tk.LEFT, padx=8)

        # --- 表格區 ---
        self.table_frame = tk.Frame(root)
        self.table_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0, 5))

        style = ttk.Style()
        style.theme_use("clam") 
        style.configure("Treeview", font=("Consolas", 10), rowheight=22, background="#2b2b2b", foreground="white", fieldbackground="#2b2b2b")
        style.configure("Treeview.Heading", font=("Arial", 10, "bold"), background="#ff8fb3", foreground="black")

        self.all_columns = ("name", "fklr", "kdr", "winrate", "level", "wins", "losses", "kills", "deaths")
        self.tree = ttk.Treeview(self.table_frame, columns=self.all_columns, show="headings", height=10)
        
        # 欄位設定：(欄位key, 表頭文字, 對齊, 是否為數字排序, 寬度參考文字)
        self.column_specs = [
            ("name",    "Player Name", "w",      False, "PlayerName12 [U]"),
            ("fklr",    "FKLR",        "center", True,  "00.00"),
            ("kdr",     "KDR",         "center", True,  "00.00"),
            ("winrate", "WR",          "center", True,  "100.0%"),
            ("level",   "LvL",         "center", True,  "1234"),
            ("wins",    "Wins",        "center", True,  "99999"),
            ("losses",  "Loss",        "center", True,  "99999"),
            ("kills",   "Kills",       "center", True,  "999999"),
            ("deaths",  "Deaths",      "center", True,  "999999"),
        ]

        for key, title, anchor, is_num, sample in self.column_specs:
            self.tree.heading(key, text=title, command=lambda k=key, n=is_num: self.sort_column(k, n))
            self.tree.column(key, anchor=anchor)

        self.tree.pack(fill=tk.BOTH, expand=True)
        self.layout_columns()
        self.update_columns()
        self.update_count()

    # 🆕 視窗寬度固定（以 expanded_geometry 的寬度為準），改成讓表格配合視窗：
    # 從 10 號字開始，字體太大塞不下就一路縮小，直到所有欄位都放得進去
    def layout_columns(self):
        m = re.match(r"(\d+)x", self.expanded_geometry.strip())
        window_w = int(m.group(1)) if m else 500
        avail = window_w - 10 - 8 - 6   # 扣掉左右留白、表格邊框、安全餘量

        for size in range(10, 6, -1):
            heading_font = tkfont.Font(root=self.root, family="Arial", size=size, weight="bold")
            body_font = tkfont.Font(root=self.root, family="Consolas", size=size)
            widths = {
                key: max(heading_font.measure(title) + 14, body_font.measure(sample) + 10)
                for key, title, anchor, is_num, sample in self.column_specs
            }
            if sum(widths.values()) <= avail:
                break
        else:
            # 縮到最小字體還是塞不下：按比例壓縮欄寬（最後的保險）
            ratio = avail / sum(widths.values())
            widths = {k: int(w * ratio) for k, w in widths.items()}

        style = ttk.Style()
        style.configure("Treeview", font=("Consolas", size), rowheight=body_font.metrics("linespace") + 6)
        style.configure("Treeview.Heading", font=("Arial", size, "bold"))
        for key, w in widths.items():
            self.tree.column(key, width=w)   # 多出來的空間會由欄位自動平均撐開

    # 🆕 把「目前表格裡的人數」顯示在視窗標題（不佔用版面），方便對照伺服器人數
    def update_count(self):
        n = len(self.tree.get_children())
        self.root.title(self.t("title_count", base=self.base_title, n=n))

    # 🆕 FKLR 只有 bed 模式有意義，其他模式把該欄隱藏
    def update_columns(self):
        if self.game_var.get() == "bed":
            self.tree["displaycolumns"] = self.all_columns
        else:
            self.tree["displaycolumns"] = [c for c in self.all_columns if c != "fklr"]

    # 🆕 切換模式後自動重新查詢
    def on_game_change(self, event=None):
        self.game_combo.selection_clear()
        self.update_columns()
        self.process_file()

    def sort_column(self, col, is_number):
        items = [(self.tree.set(child, col), child) for child in self.tree.get_children('')]
        
        if is_number:
            def parse_num(val):
                try:
                    return float(str(val).replace("%", ""))
                except:
                    return -1.0
            items.sort(key=lambda t: parse_num(t[0]), reverse=True) 
        else:
            items.sort(key=lambda t: t[0].lower(), reverse=False) 

        for index, (val, child) in enumerate(items):
            self.tree.move(child, '', index)

    def toggle_collapse(self):
        if self.is_collapsed:
            self.root.geometry(self.expanded_geometry)
            self.table_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0, 5))
            self.toggle_btn.config(text=self.t("collapse"))
            self.is_collapsed = False
        else:
            self.table_frame.pack_forget()
            self.root.geometry(self.collapsed_geometry)
            self.toggle_btn.config(text=self.t("expand"))
            self.is_collapsed = True

    def clean_mc_string(self, text):
        return re.sub(r'§.', '', text)

    def clear_log(self):
        path = self.log_path()
        if not os.path.exists(path):
            self.status_label.config(text=self.t("no_file"))
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("")
            self.watch_players = []   # 監聽期間累積的玩家也一併清掉
            self.watch_pos = 0
            self.status_label.config(text=self.t("cleared"))
            self.process_file()
        except PermissionError:
            self.status_label.config(text=self.t("file_busy"))
        except Exception as e:
            self.status_label.config(text=self.t("clear_failed", err=e))

    def get_color_tag(self, value, stat_type):
        color = "#aaaaaa" 
        if stat_type == "level":
            lvl_int = int(value)
            lvl_mod = lvl_int % 100 if lvl_int >= 100 else lvl_int
            if 1 <= lvl_mod <= 9: color = "#aaaaaa"
            elif 10 <= lvl_mod <= 19: color = "#ffaa00"
            elif 20 <= lvl_mod <= 24: color = "#ffff55"
            elif 25 <= lvl_mod <= 29: color = "#55ffff"
            elif 30 <= lvl_mod <= 49: color = "#ff55ff"
            elif 50 <= lvl_mod <= 79: color = "#55ff55"
            elif 80 <= lvl_mod <= 99: color = "#ff5555"
            elif lvl_mod == 0: color = "#447fff"
        elif stat_type in ["kdr", "fklr"]:
            if value >= 10.0: color = "#447fff"
            elif value >= 5.0: color = "#ff5555"
            elif value >= 3.0: color = "#55ff55"
            elif value >= 1.5: color = "#ffaa00"
            else: color = "#aaaaaa"
        elif stat_type == "winrate":
            val = float(value.replace("%", ""))
            if val >= 100: color = "#447fff"
            elif val >= 80: color = "#ff5555"
            elif val >= 50: color = "#55ff55"
            elif val >= 20: color = "#ffaa00"
            else: color = "#aaaaaa"
        return color

    # 🆕 取欄位值：欄位不存在（某些模式沒有該統計）就顯示 "-"
    @staticmethod
    def fmt_int(stats, key):
        val = stats.get(key)
        return "-" if val is None else val

    @staticmethod
    def fmt_ratio(stats, key):
        val = stats.get(key)
        return "-" if val is None else f"{round(val, 2):.2f}"

    def process_file(self):
        self.query_id += 1
        self.status_label.config(text=self.t("reading"))
        self.root.update()
        
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.current_names = set()
        self.update_count()

        if not os.path.exists(self.log_path()):
            self.status_label.config(text=self.t("no_file"))
            return

        try:
            with open(self.log_path(), "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()[-30:] 
            
            players = set() 
            for line in lines:
                line = self.clean_mc_string(line)
                match = re.search(r'Name:\s*([^,]+)', line)
                if match:
                    players.add(match.group(1).strip())
            
            # 🆕 監聽期間偵測到加入的玩家也一併帶入，刷新/切換模式時才不會消失
            known = {p.lower() for p in players}
            for n in self.watch_players:
                if n.lower() not in known:
                    players.add(n)
                    known.add(n.lower())

            if players:
                self.query_all(list(players))
            else:
                self.status_label.config(text=self.t("no_players"))
        except Exception as e:
            self.status_label.config(text=self.t("read_failed"))

    # 🆕 在背景執行緒中執行：只做網路請求與資料整理，絕對不碰 tkinter 元件
    def fetch_player(self, name, game):
        """回傳 (values, color)；回傳 None 代表這個玩家不顯示。color 為 None 代表用預設顏色。"""
        try:
            r = requests.get(API_URL.format(name), timeout=5)
            if r.status_code != 200:
                return None
            data = r.json()
            if not data.get("success"):
                return None

            player_info = data["data"]["player"]["info"]
            rank = player_info.get("rank", "")

            display_name = name
            if name in ["Sekai Kono", "Sg4ru4"]:
                display_name = f"{name} [Dev]"
            elif rank == "PLUS":
                display_name = f"{name} [+]"
            elif rank == "ULTIMATE":
                display_name = f"{name} [U]"

            stats = data["data"]["statistics"].get(game)
            if not stats:
                return ((display_name, self.t("no_data"), "-", "-", "-", "-", "-", "-", "-"), None)

            raw_lvl = stats.get("level")
            prestige = stats.get("prestige", 0) or 0
            if raw_lvl is None:
                real_lvl = "-"
                c_lvl = "#aaaaaa"
            else:
                real_lvl = int(raw_lvl) + (prestige * 100)
                c_lvl = self.get_color_tag(raw_lvl, "level")

            wins = self.fmt_int(stats, "victories")
            losses = self.fmt_int(stats, "losses")
            kills = self.fmt_int(stats, "kills")
            deaths = self.fmt_int(stats, "deaths")

            win_pct = stats.get("win_percentage")
            winrate_str = "-" if win_pct is None else f"{round(win_pct * 100, 1)}%"

            kdr_str = self.fmt_ratio(stats, "kdr")
            fklr_str = self.fmt_ratio(stats, "fklr") if game == "bed" else "-"

            values = (display_name, fklr_str, kdr_str, winrate_str, real_lvl, wins, losses, kills, deaths)
            return (values, c_lvl)
        except Exception:
            return ((name, self.t("net_error"), "-", "-", "-", "-", "-", "-", "-"), None)

    def query_all(self, players):
        game = self.game_var.get()  # 本次查詢使用的模式
        qid = self.query_id
        total = len(players)
        self.current_names = {p.lower() for p in players}
        self.status_label.config(text=self.t("querying", game=game, done=0, total=total))

        # 所有玩家同時送出請求；shutdown(wait=False) 只是不等待，已送出的工作仍會執行完
        executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
        futures = [executor.submit(self.fetch_player, name, game) for name in players]
        executor.shutdown(wait=False)

        self.poll_futures(futures, qid, game, total)

    # 🆕 在主執行緒定時檢查哪些查詢完成了，完成一個就立刻顯示一列（視窗不會卡住）
    def poll_futures(self, futures, qid, game, total, quiet=False):
        if qid != self.query_id:
            return  # 使用者已重新刷新或切換模式，這批結果作廢

        pending = []
        for f in futures:
            if not f.done():
                pending.append(f)
                continue
            try:
                result = f.result()
            except Exception:
                result = None
            if result:
                values, color = result
                if color:
                    row_tag = f"row_{values[0]}"
                    self.tree.tag_configure(row_tag, foreground=color)
                    self.tree.insert("", tk.END, values=values, tags=(row_tag,))
                else:
                    self.tree.insert("", tk.END, values=values)

        self.update_count()

        if pending:
            if not quiet:
                self.status_label.config(text=self.t("querying", game=game, done=total - len(pending), total=total))
            self.root.after(50, lambda: self.poll_futures(pending, qid, game, total, quiet))
        else:
            if not quiet:
                self.status_label.config(text=self.t("query_done", game=game))
            elif self.watch_var.get():
                self.status_label.config(text=self.t("watching"))

    # ================= 🆕 設定 / 多語言 =================
    def t(self, key, **kw):
        """依目前語言取得介面文字；缺少的字串會退回英文。"""
        text = STRINGS.get(self.lang, {}).get(key) or STRINGS["en"][key]
        return text.format(**kw) if kw else text

    def log_path(self):
        """目前使用的紀錄檔路徑：設定檔有指定就用指定的，留空就用自動偵測的預設位置。"""
        custom = (self.cfg.get("log_file") or "").strip()
        return os.path.expandvars(custom) if custom else DEFAULT_LOG_FILE

    def apply_language(self):
        self.refresh_btn.config(text=self.t("refresh"))
        self.watch_btn.config(text=self.t("watch"))
        self.mode_label.config(text=self.t("mode"))
        self.toggle_btn.config(text=self.t("expand") if self.is_collapsed else self.t("collapse"))
        self.status_label.config(text=self.t("watching") if self.watch_var.get() else self.t("ready"))
        self.update_count()

    def apply_settings(self, lang, log_file):
        lang_changed = lang != self.lang
        path_changed = log_file != (self.cfg.get("log_file") or "")

        self.lang = lang
        self.cfg["language"] = lang
        self.cfg["log_file"] = log_file
        saved = save_config(self.cfg)

        if lang_changed:
            self.apply_language()
        if path_changed:
            # 換了紀錄檔：舊檔案裡偵測到的玩家作廢，監聽改從新檔案的結尾開始，並重新整理表格
            self.watch_players = []
            path = self.log_path()
            self.watch_pos = os.path.getsize(path) if os.path.exists(path) else 0
            self.process_file()
        if not saved:
            messagebox.showwarning(self.t("settings_title"), self.t("config_failed"), parent=self.root)

    def open_settings(self):
        try:
            if self.settings_win is not None and self.settings_win.winfo_exists():
                self.settings_win.lift()
                self.settings_win.focus_force()
                return
        except Exception:
            pass

        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title(self.t("settings_title"))
        win.transient(self.root)
        win.attributes("-topmost", True)
        win.resizable(False, False)
        try:
            win.iconbitmap(resource_path("HiveStatsOverlay.ico"))
        except Exception:
            pass
        win.geometry(f"+{self.root.winfo_x() + 20}+{self.root.winfo_y() + 40}")
        win.bind("<Escape>", lambda e: win.destroy())

        font = ("微軟正黑體", 9)
        bold = ("微軟正黑體", 9, "bold")
        body = tk.Frame(win, padx=14, pady=12)
        body.pack(fill=tk.BOTH, expand=True)

        # --- 語言 ---
        lang_row = tk.Frame(body)
        lang_row.pack(fill=tk.X)
        tk.Label(lang_row, text=self.t("language"), font=font).pack(side=tk.LEFT)
        lang_var = tk.StringVar(value=LANGUAGES[self.lang])
        ttk.Combobox(lang_row, textvariable=lang_var, values=list(LANGUAGES.values()),
                     state="readonly", width=12).pack(side=tk.LEFT, padx=8)

        # --- 紀錄檔路徑（留空 = 自動偵測） ---
        tk.Label(body, text=self.t("log_path"), font=font, anchor="w").pack(fill=tk.X, pady=(14, 2))
        path_row = tk.Frame(body)
        path_row.pack(fill=tk.X)
        path_var = tk.StringVar(value=self.cfg.get("log_file", ""))
        tk.Entry(path_row, textvariable=path_var, width=52).pack(side=tk.LEFT, fill=tk.X, expand=True)

        def browse():
            current = os.path.dirname(path_var.get().strip().strip('"') or self.log_path())
            options = {"parent": win, "title": self.t("browse_title"),
                       "filetypes": [("Text", "*.txt"), ("All", "*.*")]}
            if os.path.isdir(current):
                options["initialdir"] = current
            chosen = filedialog.askopenfilename(**options)
            if chosen:
                path_var.set(os.path.normpath(chosen))

        tk.Button(path_row, text=self.t("browse"), font=font, command=browse).pack(side=tk.LEFT, padx=(6, 0))
        tk.Label(body, text=self.t("path_hint", path=DEFAULT_LOG_FILE_DISPLAY), font=("微軟正黑體", 8),
                 fg="#777777", anchor="w", justify="left", wraplength=440).pack(fill=tk.X, pady=(2, 0))

        # --- 清除紀錄檔 ---
        ttk.Separator(body).pack(fill=tk.X, pady=12)
        clear_row = tk.Frame(body)
        clear_row.pack(fill=tk.X)
        tk.Label(clear_row, text=self.t("clear_desc"), font=font).pack(side=tk.LEFT)

        def do_clear():
            win.destroy()
            self.clear_log()

        tk.Button(clear_row, text=self.t("clear_btn"), font=bold, bg="#e53935", fg="white",
                  command=do_clear).pack(side=tk.RIGHT)

        # --- 儲存 / 取消 ---
        btn_row = tk.Frame(body)
        btn_row.pack(fill=tk.X, pady=(16, 0))

        def save():
            lang = {v: k for k, v in LANGUAGES.items()}.get(lang_var.get(), self.lang)
            new_path = path_var.get().strip().strip('"')   # 順便去掉「複製為路徑」帶的引號
            win.destroy()
            self.apply_settings(lang, new_path)

        tk.Button(btn_row, text=self.t("save"), font=bold, bg="#4CAF50", fg="white", width=8,
                  command=save).pack(side=tk.RIGHT)
        tk.Button(btn_row, text=self.t("cancel"), font=font, width=8,
                  command=win.destroy).pack(side=tk.RIGHT, padx=6)

    # ================= 🆕 即時監聽 =================
    def toggle_watch(self):
        if self.watch_job is not None:
            self.root.after_cancel(self.watch_job)
            self.watch_job = None
        if self.watch_var.get():
            # 從檔案「目前的結尾」開始看，只處理開啟之後才出現的新訊息
            self.watch_pos = os.path.getsize(self.log_path()) if os.path.exists(self.log_path()) else 0
            self.status_label.config(text=self.t("watching"))
            self.watch_loop()
        else:
            self.status_label.config(text=self.t("watch_off"))   # 關閉後完全不會再讀取檔案

    def watch_loop(self):
        if not self.watch_var.get():
            return
        try:
            self.check_new_lines()
        except Exception:
            pass  # 檔案暫時被佔用等狀況，下一輪再試
        self.watch_job = self.root.after(WATCH_INTERVAL_MS, self.watch_loop)

    def check_new_lines(self):
        if not os.path.exists(self.log_path()):
            self.watch_pos = 0
            return
        size = os.path.getsize(self.log_path())
        if size < self.watch_pos:      # 檔案被清空（例如按了 🗑 清除）：從頭開始讀
            self.watch_pos = 0
        if size == self.watch_pos:     # 沒有新內容
            return

        with open(self.log_path(), "rb") as f:
            f.seek(self.watch_pos)
            chunk = f.read(size - self.watch_pos)

        # 只處理「完整的一行」，最後還沒寫完的半行留到下一輪
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1:
            return
        self.watch_pos += last_nl + 1
        text = chunk[:last_nl + 1].decode("utf-8", errors="ignore")

        for line in text.splitlines():
            name = self.parse_join(line)
            if name:
                self.handle_join(name)

    def parse_join(self, line):
        """從一行訊息中取出加入的玩家名稱；不是加入訊息、或是匿名模式的訊息則回傳 None。"""
        line = self.clean_mc_string(line)
        for pattern in JOIN_PATTERNS:
            m = pattern.search(line)
            if m:
                name = m.group(1).strip()
                if not name or name.lower() in ANONYMOUS_NAMES:
                    return None
                return name
        return None

    def handle_join(self, name):
        key = name.lower()
        if key in self.current_names:   # 已經在表格裡了
            return
        self.current_names.add(key)
        self.watch_players.append(name)
        self.query_join(name)

    def query_join(self, name):
        game = self.game_var.get()
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(self.fetch_player, name, game)
        executor.shutdown(wait=False)
        self.poll_futures([future], self.query_id, game, 1, quiet=True)

if __name__ == "__main__":
    root = tk.Tk()
    app = HiveHelperApp(root)
    root.mainloop()
