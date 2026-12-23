"""
Performance Monitor  -  trình theo dõi hiệu năng
"""
import sys, time, json, ctypes, subprocess, threading, collections
import psutil
from PyQt5.QtCore import (Qt, QTimer, QPointF, QRectF, QSize, QPoint, QSettings,
                          QVariantAnimation, QThread, pyqtSignal)
from PyQt5.QtGui import (QPainter, QColor, QPen, QPolygonF, QFont, QPainterPath, QPixmap, QIcon,
                         QLinearGradient, QCursor, QBrush)
from PyQt5.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout,
                             QGridLayout, QStackedWidget, QAbstractButton, QPushButton, QMenu,
                             QActionGroup, QTableWidget, QTableWidgetItem, QHeaderView,
                             QInputDialog, QAbstractItemView, QSizePolicy, QMessageBox,
                             QButtonGroup, QScrollArea, QLineEdit)

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0

# ============================================================================ THEME
LIGHT = dict(dark=False, bg="#f3f3f3", surface="#ffffff", text="#1a1a1a", dim="#5f5f5f",
             border="#e0e0e0", hover="#e9e9e9", sel="#e0e0e0", btn="#fbfbfb", graph_bg="#ffffff",
             accent="#0067c0", accent_text="#ffffff", sel_row="#d8e8f7", scroll="#b5b5b5")
DARK = dict(dark=True, bg="#202020", surface="#2a2a2a", text="#f3f3f3", dim="#a6a6a6",
            border="#3a3a3a", hover="#2d2d2d", sel="#383838", btn="#333333", graph_bg="#1c1c1c",
            accent="#60cdff", accent_text="#003a52", sel_row="#34495a", scroll="#6b6b6b")
T = dict(LIGHT)


def system_dark():
    if IS_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
        except Exception:
            pass
    return False


def build_qss():
    t = T
    return f"""
    QWidget{{color:{t['text']};font-family:'Segoe UI Variable Text','Segoe UI','Helvetica Neue',Arial;font-size:13px;}}
    #root{{background:{t['bg']};}}
    #card{{background:{t['surface']};border:1px solid {t['border']};border-radius:8px;}}
    QLabel{{background:transparent;}}
    QLabel#dim{{color:{t['dim']};font-size:12px;}}
    QLabel#stat{{font-family:'Segoe UI Light','Segoe UI Variable Display','Segoe UI';font-size:26px;}}
    QLabel#pageTitle{{font-family:'Segoe UI Light','Segoe UI Variable Display','Segoe UI';font-size:28px;}}
    QLabel#pageSub{{font-size:14px;}}
    QLabel#head{{font-size:17px;font-weight:600;}}
    QLabel#sideTitle{{font-size:14px;}}
    QLabel#empty{{color:{t['dim']};font-size:15px;}}
    QPushButton{{background:{t['btn']};border:1px solid {t['border']};border-radius:5px;padding:6px 14px;}}
    QPushButton:hover{{background:{t['hover']};}}
    QPushButton:pressed{{background:{t['sel']};}}
    QPushButton:disabled{{color:{t['dim']};}}
    QPushButton#flat{{background:transparent;border:none;padding:6px 9px;}}
    QPushButton#flat:hover{{background:{t['hover']};}}
    QPushButton#accent{{background:{t['accent']};color:{t['accent_text']};border:none;}}
    QLineEdit{{background:{t['btn']};border:1px solid {t['border']};border-bottom:2px solid {t['dim']};
              border-radius:5px;padding:5px 9px;selection-background-color:{t['accent']};
              selection-color:{t['accent_text']};}}
    QLineEdit:focus{{border-bottom:2px solid {t['accent']};}}
    QTableWidget{{background:transparent;border:none;outline:0;selection-color:{t['text']};}}
    QTableWidget::item{{padding:0 8px;border-bottom:1px solid {t['border']};}}
    QTableWidget::item:selected{{background:{t['sel_row']};}}
    QHeaderView::section{{background:transparent;border:none;border-bottom:1px solid {t['border']};
                          padding:8px;color:{t['dim']};font-size:12px;}}
    QScrollArea{{background:transparent;border:none;}}
    QScrollBar:vertical{{background:transparent;width:10px;margin:2px;}}
    QScrollBar::handle:vertical{{background:{t['scroll']};border-radius:3px;min-height:30px;}}
    QScrollBar:horizontal{{background:transparent;height:10px;margin:2px;}}
    QScrollBar::handle:horizontal{{background:{t['scroll']};border-radius:3px;min-width:30px;}}
    QScrollBar::add-line,QScrollBar::sub-line{{width:0;height:0;}}
    QScrollBar::add-page,QScrollBar::sub-page{{background:transparent;}}
    QMenu{{background:{t['surface']};border:1px solid {t['border']};padding:4px;}}
    QMenu::item{{padding:7px 30px 7px 14px;border-radius:4px;margin:1px 3px;}}
    QMenu::item:selected{{background:{t['hover']};}}
    QMenu::separator{{height:1px;background:{t['border']};margin:4px 8px;}}
    QToolTip{{background:{t['surface']};color:{t['text']};border:1px solid {t['border']};padding:4px;}}
    QDialog,QMessageBox,QInputDialog{{background:{t['surface']};}}
    """


def rgb_ref(hexcol):
    c = QColor(hexcol)
    return c.red() | (c.green() << 8) | (c.blue() << 16)


def style_titlebar(win):
    """Đồng bộ thanh tiêu đề Windows 11 với theme (dark mode + màu caption)."""
    if not IS_WIN:
        return
    try:
        hwnd = ctypes.c_void_p(int(win.winId()))
        dwm = ctypes.windll.dwmapi
        for attr, val in ((20, 1 if T["dark"] else 0), (35, rgb_ref(T["bg"])), (36, rgb_ref(T["text"]))):
            v = ctypes.c_int(val)
            dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)
    except Exception:
        pass


# ============================================================================ ICONS
def draw_icon(p, kind, rect, color):
    """Vẽ icon vector trong hệ toạ độ 20x20."""
    p.save()
    p.translate(rect.x(), rect.y()); p.scale(rect.width() / 20, rect.height() / 20)
    pen = QPen(QColor(color), 1.4); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    L = lambda a, b, c, d: p.drawLine(QPointF(a, b), QPointF(c, d))
    if kind == "menu":
        for y in (5, 10, 15): L(3, y, 17, y)
    elif kind == "proc":
        p.drawRoundedRect(QRectF(3, 3, 14, 14), 2.5, 2.5); L(3, 8, 17, 8); L(8, 8, 8, 17)
    elif kind == "perf":
        p.drawRoundedRect(QRectF(2.5, 3, 15, 14), 2.5, 2.5)
        p.drawPolyline(QPolygonF([QPointF(5.5, 13), QPointF(8.5, 9), QPointF(11.5, 12), QPointF(14.5, 6.5)]))
    elif kind == "hist":
        p.drawEllipse(QPointF(10, 10), 7, 7); p.drawPolyline(QPolygonF([QPointF(10, 6), QPointF(10, 10), QPointF(13, 12)]))
    elif kind == "startup":
        p.drawArc(QRectF(3, 4, 14, 14), -20 * 16, 220 * 16); L(10, 11, 14, 7); L(3.5, 15, 5, 15); L(15, 15, 16.5, 15)
    elif kind == "users":
        p.drawEllipse(QPointF(7.5, 7), 2.8, 2.8); p.drawArc(QRectF(2, 11, 11, 9), 0, 180 * 16)
        p.drawEllipse(QPointF(14, 8), 2.2, 2.2); p.drawArc(QRectF(12, 12, 7, 7), 0, 180 * 16)
    elif kind == "details":
        for y in (5, 10, 15):
            p.drawEllipse(QPointF(4, y), 0.7, 0.7); L(7, y, 17, y)
    elif kind == "services":
        p.drawPolygon(QPolygonF([QPointF(10, 2), QPointF(17, 6), QPointF(17, 14), QPointF(10, 18),
                                 QPointF(3, 14), QPointF(3, 6)]))
        L(10, 10, 3, 6); L(10, 10, 17, 6); L(10, 10, 10, 18)
    elif kind == "settings":
        import math
        p.drawEllipse(QPointF(10, 10), 5, 5); p.drawEllipse(QPointF(10, 10), 2, 2)
        for i in range(8):
            a = math.radians(i * 45)
            L(10 + 5 * math.cos(a), 10 + 5 * math.sin(a), 10 + 7.5 * math.cos(a), 10 + 7.5 * math.sin(a))
    elif kind == "run":
        p.drawRoundedRect(QRectF(2.5, 3.5, 15, 13), 2.5, 2.5); L(2.5, 7.5, 17.5, 7.5)
        L(10, 10, 10, 14); L(8, 12, 12, 12)
    elif kind == "more":
        p.setBrush(QColor(color)); p.setPen(Qt.NoPen)
        for x in (4, 10, 16): p.drawEllipse(QPointF(x, 10), 1.5, 1.5)
    p.restore()


def make_icon(kind, color, size=18):
    pm = QPixmap(size * 2, size * 2); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    draw_icon(p, kind, QRectF(0, 0, size * 2, size * 2), color); p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def app_icon():
    pm = QPixmap(128, 128); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 128, 128); g.setColorAt(0, QColor("#2aa8ff")); g.setColorAt(1, QColor("#0a5fc7"))
    p.setPen(Qt.NoPen); p.setBrush(g); p.drawRoundedRect(QRectF(6, 6, 116, 116), 26, 26)
    pen = QPen(Qt.white, 9); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    p.drawPolyline(QPolygonF([QPointF(24, 72), QPointF(46, 72), QPointF(58, 40), QPointF(74, 92),
                              QPointF(86, 64), QPointF(104, 64)]))
    p.end()
    return QIcon(pm)


# ============================================================================ HELPERS
def run_ps(cmd, timeout=15):
    if not IS_WIN:
        return None
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd],
                                      creationflags=NO_WINDOW, timeout=timeout,
                                      stderr=subprocess.DEVNULL).decode("utf-8", "ignore").strip()
        if not out:
            return None
        j = json.loads(out)
        return j if isinstance(j, list) else [j]
    except Exception:
        return None


class PERF(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in (
        "CommitTotal", "CommitLimit", "CommitPeak", "PhysicalTotal", "PhysicalAvailable",
        "SystemCache", "KernelTotal", "KernelPaged", "KernelNonpaged", "PageSize")] + \
        [("HandleCount", ctypes.c_ulong), ("ProcessCount", ctypes.c_ulong), ("ThreadCount", ctypes.c_ulong)]


def perf_info():
    d = dict(handles=0, procs=len(psutil.pids()), threads=0, commit=0, commit_limit=0,
             cache=0, paged=0, nonpaged=0)
    if IS_WIN:
        try:
            pi = PERF(); pi.cb = ctypes.sizeof(pi)
            if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
                ps = pi.PageSize
                d.update(handles=pi.HandleCount, procs=pi.ProcessCount, threads=pi.ThreadCount,
                         commit=pi.CommitTotal * ps, commit_limit=pi.CommitLimit * ps,
                         cache=pi.SystemCache * ps, paged=pi.KernelPaged * ps, nonpaged=pi.KernelNonpaged * ps)
        except Exception:
            pass
    return d


def gb(n):  return f"{n / 1024 ** 3:.1f} GB"
def mb(n):  return f"{n / 1024 ** 2:.0f} MB"


def fmt_bits(bps):
    if bps >= 1e9: return f"{bps / 1e9:.1f} Gbps"
    if bps >= 1e6: return f"{bps / 1e6:.1f} Mbps"
    return f"{bps / 1e3:.0f} Kbps"


def fmt_rate(bps):
    if bps >= 1024 ** 2: return f"{bps / 1024 ** 2:.1f} MB/s"
    return f"{bps / 1024:.0f} KB/s"


def fmt_cache(kb):
    if kb is None: return "—"
    return f"{kb / 1024:g} MB" if kb >= 1024 else f"{kb} KB"


def uptime_str():
    s = int(time.time() - psutil.boot_time())
    d, s = divmod(s, 86400); h, s = divmod(s, 3600); m, s = divmod(s, 60)
    return f"{d}:{h:02}:{m:02}:{s:02}"


def cpu_name():
    if IS_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
        except Exception:
            pass
    import platform
    return platform.processor() or "CPU"


def card(widget):
    f = QFrame(); f.setObjectName("card")
    l = QVBoxLayout(f); l.setContentsMargins(0, 0, 0, 0); l.addWidget(widget)
    return f


# ============================================================================ WIDGETS
class Graph(QWidget):
    """Biểu đồ 60 giây: nền theo theme, lưới cuộn, bo góc, viền màu."""
    N = 60

    def __init__(self, color="#17a0d7", vmax=100.0, grid=True, nseries=1, auto=False, floor=1.0, radius=5):
        super().__init__()
        self.color, self.vmax, self.grid, self.auto = QColor(color), vmax, grid, auto
        self.floor, self.radius = floor, radius
        self.data = [collections.deque([0.0] * (self.N + 1), maxlen=self.N + 1) for _ in range(nseries)]
        self.tick, self.cur_max = 0, vmax
        self.setMinimumSize(40, 30)

    def push(self, *vals):
        for d, v in zip(self.data, vals):
            d.append(v)
        self.tick += 1
        if self.auto:
            self.cur_max = max(self.floor, max(max(d) for d in self.data)) * 1.1
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 1, self.height() - 1
        path = QPainterPath(); path.addRoundedRect(QRectF(0.5, 0.5, w, h), self.radius, self.radius)
        p.fillPath(path, QColor(T["graph_bg"]))
        p.setClipPath(path)
        dark = T["dark"]
        if self.grid:
            gc = QColor(self.color); gc.setAlpha(70 if dark else 55)
            p.setPen(QPen(gc, 1))
            for i in range(1, 10):
                y = int(h * i / 10); p.drawLine(0, y, w, y)
            step = w / 10
            x = w - (self.tick % 6) / 6 * step
            while x > 0:
                p.drawLine(int(x), 0, int(x), h); x -= step
        vmax = self.cur_max or 1
        dx = w / self.N
        for si, d in enumerate(self.data):
            pts = [QPointF(w - (len(d) - 1 - i) * dx, h - min(v, vmax) / vmax * (h - 2) - 1)
                   for i, v in enumerate(d)]
            if si == 0:
                grad = QLinearGradient(0, 0, 0, h)
                top = QColor(self.color); top.setAlpha(120 if dark else 95)
                bot = QColor(self.color); bot.setAlpha(35 if dark else 25)
                grad.setColorAt(0, top); grad.setColorAt(1, bot)
                poly = QPolygonF([QPointF(pts[0].x(), h)] + pts + [QPointF(w, h)])
                p.setPen(Qt.NoPen); p.setBrush(QBrush(grad)); p.drawPolygon(poly)
            pen = QPen(self.color, 1.6 if self.grid else 1.2)
            pen.setJoinStyle(Qt.RoundJoin)
            if si == 1:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawPolyline(QPolygonF(pts))
        p.setClipping(False)
        p.setPen(QPen(self.color, 1)); p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, w, h), self.radius, self.radius)


class CompBar(QWidget):
    def __init__(self, color):
        super().__init__()
        self.color, self.frac = QColor(color), 0.0
        self.setFixedHeight(38)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 1, self.height() - 1
        path = QPainterPath(); path.addRoundedRect(QRectF(0.5, 0.5, w, h), 5, 5)
        p.fillPath(path, QColor(T["graph_bg"])); p.setClipPath(path)
        c = QColor(self.color); c.setAlpha(110 if T["dark"] else 85)
        p.fillRect(0, 0, int(w * self.frac), h, c)
        p.setClipping(False); p.setPen(QPen(self.color, 1)); p.drawRoundedRect(QRectF(0.5, 0.5, w, h), 5, 5)


class ElideLabel(QLabel):
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        f = self.font(); f.setPixelSize(11); self.setFont(f)

    def setText(self, t):
        super().setText(t); self.updateGeometry()

    def sizeHint(self):
        return QSize(40, self.fontMetrics().height() * max(1, self.text().count("\n") + 1))

    def paintEvent(self, _):
        p = QPainter(self); fm = self.fontMetrics(); p.setPen(QColor(T["dim"])); y = 0
        for line in self.text().split("\n"):
            p.drawText(0, y, self.width(), fm.height(), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(line, Qt.ElideRight, self.width()))
            y += fm.height()


def small(text):
    l = QLabel(text); l.setObjectName("dim"); return l


class Stat(QWidget):
    def __init__(self, title):
        super().__init__()
        l = QVBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(0)
        l.addWidget(small(title))
        self.v = QLabel("—"); self.v.setObjectName("stat"); l.addWidget(self.v)
        self.setMinimumWidth(104)

    def set(self, t): self.v.setText(t)


def stat_grid(rows):
    g = QGridLayout(); g.setHorizontalSpacing(24); g.setVerticalSpacing(10)
    for r, row in enumerate(rows):
        for c, s in enumerate(row):
            g.addWidget(s, r, c, 1, 1 if len(row) > 1 else 3, Qt.AlignLeft)
    return g


def kv_grid(keys):
    g = QGridLayout(); g.setHorizontalSpacing(16); g.setVerticalSpacing(3)
    vals = {}
    for i, k in enumerate(keys):
        g.addWidget(small(k + ":"), i, 0)
        v = QLabel("—"); g.addWidget(v, i, 1); vals[k] = v
    g.setRowStretch(len(keys), 1)
    return g, vals


class Page(QWidget):
    def __init__(self, title, subtitle, ylabel, center, yright="100%"):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(26, 16, 26, 20); v.setSpacing(3)
        h = QHBoxLayout()
        self.title = QLabel(title); self.title.setObjectName("pageTitle")
        self.sub = QLabel(subtitle); self.sub.setObjectName("pageSub")
        h.addWidget(self.title); h.addStretch(); h.addWidget(self.sub); v.addLayout(h)
        r = QHBoxLayout(); r.addWidget(small(ylabel)); r.addStretch()
        self.yr = small(yright); r.addWidget(self.yr); v.addLayout(r)
        v.addWidget(center, 1)
        r = QHBoxLayout(); r.addWidget(small("60 seconds")); r.addStretch(); r.addWidget(small("0")); v.addLayout(r)
        v.addSpacing(12)
        self.bottom = QHBoxLayout(); self.bottom.setSpacing(40); v.addLayout(self.bottom)


# ============================================================================ PAGES
class CpuPage(Page):
    color = "#17a0d7"
    thumb_kw = dict(color=color)

    def __init__(self):
        self.graph = Graph(self.color)
        self.ncpu = psutil.cpu_count()
        self.core_wrap = QWidget()
        g = QGridLayout(self.core_wrap); g.setSpacing(5); g.setContentsMargins(0, 0, 0, 0)
        cols = 5 if self.ncpu > 8 else 4
        self.cores = [Graph(self.color, radius=3) for _ in range(self.ncpu)]
        for i, cg in enumerate(self.cores):
            g.addWidget(cg, i // cols, i % cols)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.graph); self.stack.addWidget(self.core_wrap)
        super().__init__("CPU", cpu_name(), "% Utilization", self.stack)

        self.s_util, self.s_speed = Stat("Utilization"), Stat("Speed")
        self.s_proc, self.s_thr, self.s_hdl = Stat("Processes"), Stat("Threads"), Stat("Handles")
        self.s_up = Stat("Up time")
        self.bottom.addLayout(stat_grid([[self.s_util, self.s_speed],
                                         [self.s_proc, self.s_thr, self.s_hdl], [self.s_up]]))
        keys = ["Base speed", "Sockets", "Cores", "Logical processors", "Virtualization",
                "Hyper-V support", "L1 cache", "L2 cache", "L3 cache"]
        g2, self.kv = kv_grid(keys)
        self.bottom.addLayout(g2); self.bottom.addStretch()
        f = psutil.cpu_freq()
        self.kv["Base speed"].setText(f"{f.max / 1000:.2f} GHz" if f and f.max else "—")
        self.kv["Sockets"].setText("1")
        self.kv["Cores"].setText(str(psutil.cpu_count(logical=False) or "—"))
        self.kv["Logical processors"].setText(str(self.ncpu))
        self.extra, self.extra_applied = {}, False
        threading.Thread(target=self._load_extra, daemon=True).start()
        psutil.cpu_percent(percpu=True)

    def _load_extra(self):
        d = {}
        r = run_ps("Get-CimInstance Win32_Processor | Select L2CacheSize,L3CacheSize,"
                   "VirtualizationFirmwareEnabled,SecondLevelAddressTranslationExtensions,"
                   "VMMonitorModeExtensions | ConvertTo-Json")
        if r:
            x = r[0]
            d["sockets"] = str(len(r))
            d["l2"], d["l3"] = fmt_cache(x.get("L2CacheSize")), fmt_cache(x.get("L3CacheSize"))
            d["virt"] = "Enabled" if x.get("VirtualizationFirmwareEnabled") else "Disabled"
            d["hv"] = "Yes" if x.get("SecondLevelAddressTranslationExtensions") and x.get("VMMonitorModeExtensions") else "No"
        c = run_ps("Get-CimInstance Win32_CacheMemory | Select Level,InstalledSize | ConvertTo-Json")
        if c:
            tot = sum(int(i.get("InstalledSize") or 0) for i in c if i.get("Level") == 3)
            d["l1"] = fmt_cache(tot) if tot else "—"
        d["done"] = True
        self.extra = d

    def contextMenuEvent(self, e):
        m = QMenu(self); sub = m.addMenu("Change graph to")
        a1 = sub.addAction("Overall utilization"); a2 = sub.addAction("Logical processors")
        for a in (a1, a2): a.setCheckable(True)
        a1.setChecked(self.stack.currentIndex() == 0); a2.setChecked(self.stack.currentIndex() == 1)
        act = m.exec_(e.globalPos())
        if act == a1: self.stack.setCurrentIndex(0)
        elif act == a2: self.stack.setCurrentIndex(1)

    def tick(self):
        per = psutil.cpu_percent(percpu=True)
        pct = sum(per) / len(per)
        self.graph.push(pct)
        for g, v in zip(self.cores, per): g.push(v)
        f = psutil.cpu_freq(); ghz = f.current / 1000 if f else 0
        pi = perf_info()
        self.s_util.set(f"{pct:.0f}%"); self.s_speed.set(f"{ghz:.2f} GHz")
        self.s_proc.set(str(pi["procs"])); self.s_thr.set(str(pi["threads"] or "—"))
        self.s_hdl.set(str(pi["handles"] or "—")); self.s_up.set(uptime_str())
        if self.extra.get("done") and not self.extra_applied:
            e = self.extra; self.extra_applied = True
            for k, key in (("Sockets", "sockets"), ("Virtualization", "virt"), ("Hyper-V support", "hv"),
                           ("L1 cache", "l1"), ("L2 cache", "l2"), ("L3 cache", "l3")):
                if key in e: self.kv[k].setText(e[key])
        return (pct,), f"{pct:.0f}% {ghz:.2f} GHz"


class MemPage(Page):
    color = "#8b12ae"
    thumb_kw = dict(color=color)

    def __init__(self):
        self.total = psutil.virtual_memory().total
        self.graph = Graph(self.color, vmax=self.total / 1024 ** 3)
        self.bar = CompBar(self.color)
        center = QWidget(); l = QVBoxLayout(center); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(3)
        l.addWidget(self.graph, 1); l.addSpacing(8); l.addWidget(small("Memory composition")); l.addWidget(self.bar)
        super().__init__("Memory", gb(self.total), "Memory usage", center, gb(self.total))
        self.s_use, self.s_av = Stat("In use"), Stat("Available")
        self.s_com, self.s_cache = Stat("Committed"), Stat("Cached")
        self.s_pp, self.s_np = Stat("Paged pool"), Stat("Non-paged pool")
        self.bottom.addLayout(stat_grid([[self.s_use, self.s_av], [self.s_com, self.s_cache],
                                         [self.s_pp, self.s_np]]))
        g2, self.kv = kv_grid(["Total", "Swap used", "Swap total"])
        self.bottom.addLayout(g2); self.bottom.addStretch()

    def tick(self):
        vm, sw, pi = psutil.virtual_memory(), psutil.swap_memory(), perf_info()
        used = vm.total - vm.available
        self.graph.push(used / 1024 ** 3); self.bar.frac = used / vm.total; self.bar.update()
        self.s_use.set(gb(used)); self.s_av.set(gb(vm.available))
        self.s_com.set(f"{pi['commit'] / 1024 ** 3:.1f}/{pi['commit_limit'] / 1024 ** 3:.1f} GB" if pi["commit"] else "—")
        self.s_cache.set(gb(pi["cache"]) if pi["cache"] else "—")
        self.s_pp.set(mb(pi["paged"]) if pi["paged"] else "—")
        self.s_np.set(mb(pi["nonpaged"]) if pi["nonpaged"] else "—")
        self.kv["Total"].setText(gb(vm.total)); self.kv["Swap used"].setText(gb(sw.used))
        self.kv["Swap total"].setText(gb(sw.total))
        return (vm.percent,), f"{used / 1024 ** 3:.1f}/{vm.total / 1024 ** 3:.1f} GB ({vm.percent:.0f}%)"


def discover_disks():
    io = psutil.disk_io_counters(perdisk=True) or {}
    parts = run_ps("Get-Partition | Where-Object DriveLetter | Select DiskNumber,"
                   "@{n='L';e={[string]$_.DriveLetter}} | ConvertTo-Json") or []
    phys = run_ps("Get-PhysicalDisk | Select DeviceId,FriendlyName,MediaType,BusType,Size | ConvertTo-Json") or []
    out = []
    for i, key in enumerate(sorted(io)):
        num = int(key[13:]) if key.startswith("PhysicalDrive") and key[13:].isdigit() else i
        letters = [p["L"] + ":" for p in parts if str(p.get("DiskNumber")) == str(num)]
        info = next((d for d in phys if str(d.get("DeviceId")) == str(num)), {})
        media, bus = info.get("MediaType") or "", info.get("BusType") or ""
        typ = f"{media} ({bus})" if media and media != "Unspecified" else (bus or "Disk")
        out.append(dict(key=key, num=num, letters=letters, type=typ, model=info.get("FriendlyName", key),
                        size=info.get("Size") or 0))
    return out


class DiskPage(Page):
    color = "#4daa3d"
    thumb_kw = dict(color=color)

    def __init__(self, info):
        self.info = info
        self.g_act = Graph(self.color)
        self.g_rate = Graph(self.color, nseries=2, auto=True, floor=1024 * 100)
        self.rate_lbl = small("")
        center = QWidget(); l = QVBoxLayout(center); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(3)
        l.addWidget(self.g_act, 3); l.addSpacing(6)
        r = QHBoxLayout(); r.addWidget(small("Disk transfer rate")); r.addStretch(); r.addWidget(self.rate_lbl)
        l.addLayout(r); l.addWidget(self.g_rate, 1)
        letters = " ".join(info["letters"])
        super().__init__(f"Disk {info['num']}" + (f" ({letters})" if letters else ""), info["model"],
                         "Active time", center)
        self.s_act, self.s_resp = Stat("Active time"), Stat("Average response time")
        self.s_r, self.s_w = Stat("Read speed"), Stat("Write speed")
        self.bottom.addLayout(stat_grid([[self.s_act, self.s_resp], [self.s_r, self.s_w]]))
        g2, self.kv = kv_grid(["Capacity", "Formatted", "Type"])
        self.bottom.addLayout(g2); self.bottom.addStretch()
        fmt = 0
        for L in info["letters"]:
            try: fmt += psutil.disk_usage(L + "\\").total
            except Exception: pass
        self.kv["Capacity"].setText(gb(info["size"]) if info["size"] else "—")
        self.kv["Formatted"].setText(gb(fmt) if fmt else "—")
        self.kv["Type"].setText(info["type"])
        self.last, self.t0 = None, time.time()

    def tick(self):
        io = psutil.disk_io_counters(perdisk=True) or {}
        c = io.get(self.info["key"]); now = time.time(); dt = max(now - self.t0, 0.001)
        act = resp = rb = wb = 0.0
        if c and self.last:
            rb = (c.read_bytes - self.last.read_bytes) / dt
            wb = (c.write_bytes - self.last.write_bytes) / dt
            busy = (c.read_time + c.write_time) - (self.last.read_time + self.last.write_time)
            cnt = (c.read_count + c.write_count) - (self.last.read_count + self.last.write_count)
            act = min(100.0, busy / (dt * 1000) * 100)
            resp = busy / cnt if cnt else 0
        self.last, self.t0 = c, now
        self.g_act.push(act); self.g_rate.push(rb, wb)
        self.rate_lbl.setText(fmt_rate(self.g_rate.cur_max))
        self.s_act.set(f"{act:.0f}%"); self.s_resp.set(f"{resp:.1f} ms")
        self.s_r.set(fmt_rate(rb)); self.s_w.set(fmt_rate(wb))
        return (act,), f"{self.info['type']}\n{act:.0f}%"


class NetPage(Page):
    color = "#a75a12"
    thumb_kw = dict(color=color, nseries=2, auto=True, floor=1e5)

    def __init__(self, nic):
        self.nic = nic
        self.graph = Graph(self.color, nseries=2, auto=True, floor=1e5)
        super().__init__(nic, nic, "Throughput", self.graph, "")
        self.s_send, self.s_recv = Stat("Send"), Stat("Receive")
        self.bottom.addLayout(stat_grid([[self.s_send, self.s_recv]]))
        g2, self.kv = kv_grid(["Adapter name", "IPv4 address", "Link speed"])
        self.bottom.addLayout(g2); self.bottom.addStretch()
        self.kv["Adapter name"].setText(nic)
        for a in psutil.net_if_addrs().get(nic, []):
            if a.family.name == "AF_INET": self.kv["IPv4 address"].setText(a.address)
        st = psutil.net_if_stats().get(nic)
        if st and st.speed: self.kv["Link speed"].setText(f"{st.speed} Mbps")
        self.last, self.t0 = None, time.time()

    def tick(self):
        c = psutil.net_io_counters(pernic=True).get(self.nic); now = time.time(); dt = max(now - self.t0, 0.001)
        s = r = 0.0
        if c and self.last:
            s = (c.bytes_sent - self.last.bytes_sent) * 8 / dt
            r = (c.bytes_recv - self.last.bytes_recv) * 8 / dt
        self.last, self.t0 = c, now
        self.graph.push(r, s); self.yr.setText(fmt_bits(self.graph.cur_max))
        self.s_send.set(fmt_bits(s)); self.s_recv.set(fmt_bits(r))
        return (r, s), f"S: {fmt_bits(s)} R: {fmt_bits(r)}"


class GpuMon:
    """Đọc GPU NVIDIA qua nvidia-smi ở luồng nền."""
    Q = "name,utilization.gpu,memory.used,memory.total,temperature.gpu"

    def __init__(self):
        self.paused = False
        self.gpus = self._read()
        if self.gpus:
            threading.Thread(target=self._loop, daemon=True).start()

    def _read(self):
        try:
            out = subprocess.check_output(["nvidia-smi", f"--query-gpu={self.Q}", "--format=csv,noheader,nounits"],
                                          creationflags=NO_WINDOW, timeout=5,
                                          stderr=subprocess.DEVNULL).decode().strip().splitlines()
            res = []
            for line in out:
                n, u, mu, mt, t = [x.strip() for x in line.split(",")]
                res.append(dict(name=n, util=float(u), mem_used=float(mu), mem_total=float(mt), temp=float(t)))
            return res
        except Exception:
            return []

    def _loop(self):
        while True:
            time.sleep(1)
            if self.paused:
                continue
            r = self._read()
            if r: self.gpus = r


class GpuPage(Page):
    color = "#17a0d7"
    thumb_kw = dict(color=color)

    def __init__(self, mon, idx):
        self.mon, self.idx = mon, idx
        self.graph = Graph(self.color)
        super().__init__(f"GPU {idx}", mon.gpus[idx]["name"], "3D / Utilization", self.graph)
        self.s_util, self.s_mem, self.s_temp = Stat("Utilization"), Stat("Dedicated GPU memory"), Stat("GPU Temperature")
        self.bottom.addLayout(stat_grid([[self.s_util, self.s_temp], [self.s_mem]])); self.bottom.addStretch()

    def tick(self):
        g = self.mon.gpus[self.idx]
        self.graph.push(g["util"])
        self.s_util.set(f"{g['util']:.0f}%"); self.s_temp.set(f"{g['temp']:.0f} °C")
        self.s_mem.set(f"{g['mem_used'] / 1024:.1f}/{g['mem_total'] / 1024:.1f} GB")
        return (g["util"],), f"{g['name']}\n{g['util']:.0f}% ({g['temp']:.0f} °C)"


# ============================================================================ SIDEBAR / RAIL
class SideItem(QFrame):
    clicked = pyqtSignal()

    def __init__(self, title, thumb_kw):
        super().__init__()
        self.accent = QColor(thumb_kw["color"]); self.sel = self.hover = False
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self); lay.setContentsMargins(12, 7, 8, 7); lay.setSpacing(11)
        self.thumb = Graph(grid=False, radius=4, **thumb_kw); self.thumb.setFixedSize(62, 46)
        lay.addWidget(self.thumb)
        col = QVBoxLayout(); col.setSpacing(1); col.setContentsMargins(0, 0, 0, 0)
        self.t = QLabel(title); self.t.setObjectName("sideTitle")
        self.s = ElideLabel()
        col.addWidget(self.t); col.addWidget(self.s); col.addStretch()
        lay.addLayout(col, 1)

    def set_selected(self, sel):
        self.sel = sel; self.update()

    def enterEvent(self, e): self.hover = True; self.update()
    def leaveEvent(self, e): self.hover = False; self.update()
    def mousePressEvent(self, e): self.clicked.emit()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        if self.sel or self.hover:
            p.setPen(Qt.NoPen); p.setBrush(QColor(T["sel"] if self.sel else T["hover"]))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 0, -1, 0), 6, 6)
        if self.sel:
            p.setBrush(self.accent)
            p.drawRoundedRect(QRectF(1, self.height() / 2 - 11, 3, 22), 1.5, 1.5)


class RailButton(QAbstractButton):
    def __init__(self, kind, label, checkable=True):
        super().__init__()
        self.kind, self.label, self.hover = kind, label, False
        self.setCheckable(checkable); self.setToolTip(label)
        self.setFixedHeight(40); self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)

    def enterEvent(self, e): self.hover = True; self.update()
    def leaveEvent(self, e): self.hover = False; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 2, -1, -2)
        if self.isChecked() or self.hover or self.isDown():
            p.setPen(Qt.NoPen); p.setBrush(QColor(T["sel"] if self.isChecked() else T["hover"]))
            p.drawRoundedRect(r, 6, 6)
        if self.isChecked():
            p.setBrush(QColor(T["accent"])); p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(0, self.height() / 2 - 8, 3, 16), 1.5, 1.5)
        draw_icon(p, self.kind, QRectF(10, 10, 20, 20), T["text"])
        if self.width() > 120:
            p.setPen(QColor(T["text"])); f = self.font(); f.setPixelSize(13); p.setFont(f)
            p.drawText(QRectF(44, 0, self.width() - 48, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.label)


class PerfTab(QWidget):
    def __init__(self, preloaded=None):
        super().__init__()
        pre = preloaded if isinstance(preloaded, dict) else {}
        root = QHBoxLayout(self); root.setContentsMargins(0, 0, 0, 0); root.setSpacing(4)
        side_w = QWidget()
        self.side = QVBoxLayout(side_w); self.side.setContentsMargins(4, 0, 6, 0); self.side.setSpacing(2)
        scroll = QScrollArea(); scroll.setWidget(side_w); scroll.setWidgetResizable(True)
        side_w.setAutoFillBackground(False); scroll.viewport().setAutoFillBackground(False)
        scroll.setFixedWidth(236); scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pages = QStackedWidget()
        root.addWidget(scroll); root.addWidget(card(self.pages), 1)
        self.entries = []
        self._add("CPU", CpuPage()); self._add("Memory", MemPage())
        disks = pre["disks"] if "disks" in pre else discover_disks()
        for d in disks:
            p = DiskPage(d); self._add(p.title.text(), p)
        net_stats = pre["net_stats"] if "net_stats" in pre else psutil.net_if_stats()
        for nic, st in net_stats.items():
            if st.isup and not nic.lower().startswith(("lo", "loopback")) and "pseudo" not in nic.lower():
                self._add(nic, NetPage(nic))
        self.gpu = pre["gpu"] if "gpu" in pre else GpuMon()
        for i in range(len(self.gpu.gpus)):
            self._add(f"GPU {i}", GpuPage(self.gpu, i))
        self.side.addStretch()
        self.select(0)

    def _add(self, title, page):
        item = SideItem(title, page.thumb_kw)
        idx = len(self.entries)
        item.clicked.connect(lambda i=idx: self.select(i))
        self.side.addWidget(item); self.pages.addWidget(page)
        self.entries.append((item, page))

    def select(self, i):
        for k, (it, _) in enumerate(self.entries): it.set_selected(k == i)
        self.pages.setCurrentIndex(i)

    def tick(self):
        for item, page in self.entries:
            vals, sub = page.tick()
            item.thumb.push(*vals); item.s.setText(sub); item.s.update()


# ============================================================================ PROCESSES TAB
class ProcTab(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(16, 14, 16, 8); v.setSpacing(8)
        top = QHBoxLayout(); top.setSpacing(8)
        self.count = QLabel("Processes"); self.count.setObjectName("head")
        self.search = QLineEdit(); self.search.setPlaceholderText("Type a name to search"); self.search.setFixedWidth(260)
        self.search.textChanged.connect(lambda _: self.tick())
        self.btn = QPushButton("End task"); self.btn.setObjectName("accent"); self.btn.clicked.connect(self.end_task)
        top.addWidget(self.count); top.addStretch(); top.addWidget(self.search); top.addWidget(self.btn)
        v.addLayout(top)
        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["Name", "PID", "CPU", "Memory", "Status"])
        self.tbl.verticalHeader().hide(); self.tbl.setShowGrid(False)
        self.tbl.verticalHeader().setDefaultSectionSize(34)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setFocusPolicy(Qt.NoFocus)
        hh = self.tbl.horizontalHeader(); hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4):
            hh.setSectionResizeMode(c, QHeaderView.Fixed); self.tbl.setColumnWidth(c, 100)
        hh.setHighlightSections(False)
        self.tbl.setSortingEnabled(True); self.tbl.sortByColumn(3, Qt.DescendingOrder)
        v.addWidget(self.tbl)
        self.ncpu = psutil.cpu_count() or 1

    @staticmethod
    def heat(v, scale):
        a = min(1.0, v / scale)
        return QColor(255, 185, 0, int(18 + 110 * a)) if v > 0.05 else None

    def tick(self):
        sel = None
        r = self.tbl.currentRow()
        if r >= 0 and self.tbl.item(r, 1): sel = self.tbl.item(r, 1).data(Qt.DisplayRole)
        q = self.search.text().strip().lower()
        rows = []
        for p in psutil.process_iter(["pid", "name", "memory_info", "status"]):
            try:
                name = p.info["name"] or "?"
                if q and q not in name.lower(): continue
                rows.append((name, p.info["pid"], p.cpu_percent(None) / self.ncpu,
                             (p.info["memory_info"].rss if p.info["memory_info"] else 0) / 1024 ** 2,
                             p.info["status"]))
            except Exception:
                pass
        self.count.setText(f"Processes ({len(rows)})")
        self.tbl.setSortingEnabled(False); self.tbl.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, val in enumerate(row):
                it = QTableWidgetItem()
                if j == 2:   it.setData(Qt.DisplayRole, round(val, 1)); heat = self.heat(val, 40)
                elif j == 3: it.setData(Qt.DisplayRole, round(val, 1)); heat = self.heat(val, 1500)
                else:        it.setData(Qt.DisplayRole, val); heat = None
                if heat: it.setBackground(heat)
                if j in (1, 2, 3): it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.tbl.setItem(i, j, it)
        self.tbl.setSortingEnabled(True)
        if sel is not None:
            for i in range(self.tbl.rowCount()):
                if self.tbl.item(i, 1).data(Qt.DisplayRole) == sel:
                    self.tbl.selectRow(i); break

    def end_task(self):
        r = self.tbl.currentRow()
        if r < 0: return
        pid, name = self.tbl.item(r, 1).data(Qt.DisplayRole), self.tbl.item(r, 0).text()
        if QMessageBox.question(self, "End task", f"Kết thúc '{name}' (PID {pid})?") == QMessageBox.Yes:
            try: psutil.Process(pid).terminate()
            except Exception as e: QMessageBox.warning(self, "Lỗi", str(e))


class EmptyTab(QWidget):
    def __init__(self, kind, name):
        super().__init__()
        l = QVBoxLayout(self); l.setAlignment(Qt.AlignCenter)
        self.kind = kind
        self.ico = QLabel(); self.ico.setAlignment(Qt.AlignCenter)
        t = QLabel(f"{name}"); t.setObjectName("head"); t.setAlignment(Qt.AlignCenter)
        s = QLabel("Tính năng này chưa được triển khai."); s.setObjectName("empty"); s.setAlignment(Qt.AlignCenter)
        l.addWidget(self.ico); l.addWidget(t); l.addWidget(s)

    def paintEvent(self, _):
        pm = QPixmap(112, 112); pm.fill(Qt.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing)
        draw_icon(p, self.kind, QRectF(0, 0, 112, 112), T["dim"]); p.end()
        self.ico.setPixmap(pm)


class PerfPreloader(QThread):
    """Thu thập trước thông tin phần cứng (ổ đĩa PowerShell, mạng, GPU nvidia-smi) trên luồng nền để không làm đứng UI."""
    progress = pyqtSignal(int, str, str)  # pct, message, detail
    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def run(self):
        try:
            payload = {}
            self.progress.emit(15, "Đang đọc thông tin CPU & Bộ nhớ...", "Khởi tạo cảm biến tài nguyên hệ thống...")
            _ = cpu_name()
            _ = psutil.virtual_memory()

            self.progress.emit(35, "Đang quét danh sách ổ đĩa vật lý...", "Truy vấn thông tin ổ cứng qua PowerShell...")
            payload["disks"] = discover_disks()

            self.progress.emit(68, "Đang kiểm tra giao diện mạng...", "Đọc danh sách card mạng đang hoạt động...")
            payload["net_stats"] = psutil.net_if_stats()

            self.progress.emit(80, "Đang kiểm tra GPU NVIDIA...", "Truy vấn thông số GPU qua nvidia-smi...")
            payload["gpu"] = GpuMon()

            self.progress.emit(92, "Đang dựng giao diện Performance Monitor...", "Hoàn tất dữ liệu, chuẩn bị hiển thị...")
            self.done.emit(payload)
        except Exception as e:
            self.failed.emit(str(e))


# ============================================================================ MAIN WINDOW
class Main(QWidget):
    TABS = [("Processes", "proc"), ("Performance", "perf"), ("App history", "hist"),
            ("Startup apps", "startup"), ("Users", "users"), ("Details", "details"), ("Services", "services")]
    SPEEDS = {"High (0.5 s)": 500, "Normal (1 s)": 1000, "Low (2 s)": 2000, "Paused": 0}

    def __init__(self, preloaded=None):
        super().__init__()
        self.setObjectName("root"); self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("Performance Monitor"); self.setWindowIcon(app_icon())
        self.resize(1180, 700); self.setMinimumSize(860, 520)
        self.cfg = QSettings("PerfMonitor", "PerformanceMonitor")
        self.theme_pref = self.cfg.value("theme", "System")
        self.speed_pref = self.cfg.value("speed", "Normal (1 s)")
        self.on_top = self.cfg.value("top", "false") in (True, "true")

        outer = QHBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0); outer.setSpacing(0)
        # ---- rail
        self.rail = QFrame(); self.rail.setFixedWidth(52)
        rl = QVBoxLayout(self.rail); rl.setContentsMargins(4, 8, 4, 8); rl.setSpacing(2)
        self.menu_btn = RailButton("menu", "Navigation", checkable=False)
        self.menu_btn.clicked.connect(self.toggle_rail); rl.addWidget(self.menu_btn)
        self.group = QButtonGroup(self); self.group.setExclusive(True)
        self.content = QStackedWidget()
        self.proc, self.perf = ProcTab(), PerfTab(preloaded=preloaded)
        for i, (name, kind) in enumerate(self.TABS):
            b = RailButton(kind, name); self.group.addButton(b, i); rl.addWidget(b)
            if name == "Processes": self.content.addWidget(card(self.proc))
            elif name == "Performance": self.content.addWidget(self.perf)
            else: self.content.addWidget(card(EmptyTab(kind, name)))
        rl.addStretch()
        st = RailButton("settings", "Settings", checkable=False)
        st.clicked.connect(lambda: self.settings_menu().exec_(QCursor.pos())); rl.addWidget(st)
        self.group.buttonClicked[int].connect(self.switch)
        self.rail_anim = QVariantAnimation(self); self.rail_anim.setDuration(160)
        self.rail_anim.valueChanged.connect(lambda v: self.rail.setFixedWidth(int(v)))
        # ---- right column
        right = QVBoxLayout(); right.setContentsMargins(0, 0, 10, 10); right.setSpacing(0)
        head = QHBoxLayout(); head.setContentsMargins(8, 8, 0, 8); head.setSpacing(4)
        self.title = QLabel("Performance"); self.title.setObjectName("head")
        self.run_btn = QPushButton("  Run new task"); self.run_btn.clicked.connect(self.run_task)
        self.more_btn = QPushButton(); self.more_btn.setObjectName("flat")
        self.more_btn.clicked.connect(lambda: self.settings_menu().exec_(
            self.more_btn.mapToGlobal(QPoint(0, self.more_btn.height()))))
        head.addWidget(self.title); head.addStretch(); head.addWidget(self.run_btn); head.addWidget(self.more_btn)
        hw = QWidget(); hw.setFixedHeight(52); hw.setLayout(head)
        right.addWidget(hw); right.addWidget(self.content, 1)
        outer.addWidget(self.rail); outer.addLayout(right, 1)

        self.group.button(1).setChecked(True); self.switch(1)
        self.apply_theme()
        self.set_top(self.on_top, save=False)
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick)
        self.apply_speed(); self.tick()
        self.n = 0

    # ---- theme / settings
    def apply_theme(self):
        dark = system_dark() if self.theme_pref == "System" else self.theme_pref == "Dark"
        T.clear(); T.update(DARK if dark else LIGHT)
        # Chỉ áp stylesheet cục bộ lên cửa sổ Performance Monitor để không ghi đè giao diện ứng dụng chính
        self.setStyleSheet(build_qss())
        self.rail.setStyleSheet("background:transparent;")
        self.run_btn.setIcon(make_icon("run", T["text"], 16)); self.more_btn.setIcon(make_icon("more", T["text"], 18))
        style_titlebar(self)
        for w in self.findChildren(QWidget): w.update()

    def set_theme(self, name):
        self.theme_pref = name; self.cfg.setValue("theme", name); self.apply_theme()

    def apply_speed(self):
        ms = self.SPEEDS.get(self.speed_pref, 1000)
        self.timer.stop()
        if ms: self.timer.start(ms)

    def set_speed(self, name):
        self.speed_pref = name; self.cfg.setValue("speed", name); self.apply_speed()

    def set_top(self, v, save=True):
        self.on_top = bool(v)
        if save: self.cfg.setValue("top", self.on_top)
        vis = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, self.on_top)
        if vis: self.show(); style_titlebar(self)

    def settings_menu(self):
        m = QMenu(self)
        th = m.addMenu("Theme"); g = QActionGroup(m)
        for n in ("System", "Light", "Dark"):
            a = th.addAction(n); a.setCheckable(True); a.setChecked(self.theme_pref == n); g.addAction(a)
            a.triggered.connect(lambda _, n=n: self.set_theme(n))
        sp = m.addMenu("Update speed"); g2 = QActionGroup(m)
        for n in self.SPEEDS:
            a = sp.addAction(n); a.setCheckable(True); a.setChecked(self.speed_pref == n); g2.addAction(a)
            a.triggered.connect(lambda _, n=n: self.set_speed(n))
        top = m.addAction("Always on top"); top.setCheckable(True); top.setChecked(self.on_top)
        top.toggled.connect(self.set_top)
        m.addSeparator()
        m.addAction("About").triggered.connect(lambda: QMessageBox.information(
            self, "About", "Performance Monitor\nPyQt5 + psutil"))
        return m

    def toggle_rail(self):
        a = self.rail.width(); b = 216 if a < 100 else 52
        self.rail_anim.stop(); self.rail_anim.setStartValue(a); self.rail_anim.setEndValue(b); self.rail_anim.start()

    def switch(self, i):
        self.content.setCurrentIndex(i); self.title.setText(self.TABS[i][0])
        if self.TABS[i][0] == "Processes": self.proc.tick()

    def run_task(self):
        cmd, ok = QInputDialog.getText(self, "Create new task", "Nhập tên chương trình, thư mục hoặc lệnh để mở:")
        if ok and cmd.strip():
            try: subprocess.Popen(cmd.strip(), shell=True)
            except Exception as e: QMessageBox.warning(self, "Lỗi", str(e))

    def showEvent(self, e):
        super().showEvent(e); style_titlebar(self)
        if hasattr(self, "perf") and hasattr(self.perf, "gpu") and self.perf.gpu is not None:
            self.perf.gpu.paused = False
        if hasattr(self, "timer"):
            self.apply_speed()

    def closeEvent(self, e):
        if hasattr(self, "timer"):
            self.timer.stop()
        if hasattr(self, "perf") and hasattr(self.perf, "gpu") and self.perf.gpu is not None:
            self.perf.gpu.paused = True
        super().closeEvent(e)

    def tick(self):
        self.perf.tick()
        self.n = getattr(self, "n", 0) + 1
        if self.content.currentIndex() == 0 and self.n % 3 == 0:
            self.proc.tick()


if __name__ == "__main__":
    try:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 9))
    w = Main(); w.show()
    sys.exit(app.exec_())