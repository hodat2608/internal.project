"""
System Summary  -  công cụ xem thông tin hệ thống (PyQt5), nâng cấp từ bản gốc.

Cài đặt:  pip install PyQt5 psutil
Chạy:     python system_summary.py        (đầy đủ thông tin nhất trên Windows 10/11)
"""
import sys, os, platform, socket, time, json, csv, ctypes, subprocess, locale, getpass, threading
from datetime import datetime

try:
    import psutil
except ImportError:
    psutil = None

from PyQt5.QtCore import (Qt, QTimer, QRectF, QPointF, QThread, QSettings, QPropertyAnimation,
                          QEasingCurve, pyqtSignal)
from PyQt5.QtGui import (QPainter, QColor, QPen, QPixmap, QIcon, QFont, QPainterPath,
                         QLinearGradient, QKeySequence)
from PyQt5.QtWidgets import (
    QApplication, QWidget, QFrame, QLabel, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton,
    QLineEdit, QCheckBox, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QTreeWidget, QTreeWidgetItem, QStackedWidget, QStyledItemDelegate, QStyle,
    QStyleOptionViewItem, QFileDialog, QMenu, QShortcut, QSizePolicy, QProgressBar, QMessageBox)

IS_WIN = sys.platform == "win32"
NO_WINDOW = 0x08000000 if IS_WIN else 0

# ============================================================================ THEME
LIGHT = dict(dark=False, bg="#f3f3f3", surface="#ffffff", alt="#f7f8fa", text="#1a1a1a", dim="#5f5f5f",
             border="#e2e2e2", hover="#e9e9e9", sel="#dcdcdc", btn="#fbfbfb", accent="#0067c0",
             accent_text="#ffffff", sel_row="#d8e8f7", scroll="#b5b5b5", good="#2e9d4f", bad="#d9480f")
DARK = dict(dark=True, bg="#202020", surface="#2a2a2a", alt="#303030", text="#f3f3f3", dim="#a6a6a6",
            border="#3d3d3d", hover="#2f2f2f", sel="#3c3c3c", btn="#343434", accent="#60cdff",
            accent_text="#003a52", sel_row="#34495a", scroll="#6b6b6b", good="#5bd37f", bad="#ff8a5c")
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
    #statCard{{background:{t['alt']};border:1px solid {t['border']};border-radius:8px;}}
    QLabel{{background:transparent;}}
    QLabel#appTitle{{font-size:18px;font-weight:600;}}
    QLabel#dim{{color:{t['dim']};font-size:12px;}}
    QLabel#hostName{{font-family:'Segoe UI Light','Segoe UI Variable Display','Segoe UI';font-size:28px;}}
    QLabel#pageTitle{{font-size:16px;font-weight:600;}}
    QLabel#cardTitle{{color:{t['dim']};font-size:11px;}}
    QLabel#cardValue{{font-size:13px;font-weight:600;}}
    QLabel#caption{{color:{t['dim']};font-size:12px;}}
    QLabel#empty{{color:{t['dim']};font-size:14px;}}
    QPushButton{{background:{t['btn']};border:1px solid {t['border']};border-radius:5px;padding:6px 14px;}}
    QPushButton:hover{{background:{t['hover']};}}
    QPushButton:pressed{{background:{t['sel']};}}
    QPushButton:disabled{{color:{t['dim']};}}
    QPushButton#accent{{background:{t['accent']};color:{t['accent_text']};border:none;}}
    QPushButton#accent:hover{{background:{t['accent']};}}
    QPushButton#flat{{background:transparent;border:none;padding:6px 9px;}}
    QPushButton#flat:hover{{background:{t['hover']};}}
    QLineEdit{{background:{t['btn']};border:1px solid {t['border']};border-bottom:2px solid {t['dim']};
              border-radius:5px;padding:5px 9px;selection-background-color:{t['accent']};
              selection-color:{t['accent_text']};}}
    QLineEdit:focus{{border-bottom:2px solid {t['accent']};}}
    QProgressBar{{background:{t['border']};border:none;border-radius:4px;}}
    QProgressBar::chunk{{background:{t['accent']};border-radius:4px;}}
    QLabel#loadTitle{{font-family:'Segoe UI Light','Segoe UI Variable Display','Segoe UI';font-size:24px;}}
    QLabel#loadPct{{font-size:13px;font-weight:600;}}
    QCheckBox{{spacing:6px;color:{t['dim']};font-size:12px;}}
    QTreeWidget{{background:transparent;border:none;outline:0;}}
    QTreeWidget::item{{height:34px;border-radius:6px;margin:1px 6px 1px 4px;padding-left:2px;}}
    QTreeWidget::item:hover{{background:{t['hover']};}}
    QTreeWidget::item:selected{{background:{t['sel']};color:{t['text']};}}
    QTableWidget{{background:transparent;alternate-background-color:{t['alt']};border:none;outline:0;
                 selection-color:{t['text']};}}
    QTableWidget::item{{padding:0 8px;}}
    QTableWidget::item:selected{{background:{t['sel_row']};}}
    QHeaderView::section{{background:{t['surface']};border:none;border-bottom:1px solid {t['border']};
                          padding:8px;color:{t['dim']};font-size:12px;font-weight:600;}}
    QScrollBar:vertical{{background:transparent;width:10px;margin:2px;}}
    QScrollBar::handle:vertical{{background:{t['scroll']};border-radius:3px;min-height:30px;}}
    QScrollBar:horizontal{{background:transparent;height:10px;margin:2px;}}
    QScrollBar::handle:horizontal{{background:{t['scroll']};border-radius:3px;min-width:30px;}}
    QScrollBar::add-line,QScrollBar::sub-line{{width:0;height:0;}}
    QScrollBar::add-page,QScrollBar::sub-page{{background:transparent;}}
    QMenu{{background:{t['surface']};border:1px solid {t['border']};padding:4px;}}
    QMenu::item{{padding:7px 28px 7px 14px;border-radius:4px;margin:1px 3px;}}
    QMenu::item:selected{{background:{t['hover']};}}
    QMenu::separator{{height:1px;background:{t['border']};margin:4px 8px;}}
    QToolTip{{background:{t['surface']};color:{t['text']};border:1px solid {t['border']};padding:4px;}}
    QMessageBox,QFileDialog{{background:{t['surface']};}}
    """


def style_titlebar(win):
    if not IS_WIN:
        return
    try:
        def ref(h):
            c = QColor(h); return c.red() | (c.green() << 8) | (c.blue() << 16)
        hwnd = ctypes.c_void_p(int(win.winId())); dwm = ctypes.windll.dwmapi
        for attr, val in ((20, 1 if T["dark"] else 0), (35, ref(T["bg"])), (36, ref(T["text"]))):
            v = ctypes.c_int(val); dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)
    except Exception:
        pass


# ============================================================================ ICONS
def draw_icon(p, kind, rect, color):
    import math
    p.save(); p.translate(rect.x(), rect.y()); p.scale(rect.width() / 20, rect.height() / 20)
    pen = QPen(QColor(color), 1.4); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen); p.setBrush(Qt.NoBrush)
    L = lambda a, b, c, d: p.drawLine(QPointF(a, b), QPointF(c, d))
    R = lambda x, y, w, h, r=2: p.drawRoundedRect(QRectF(x, y, w, h), r, r)
    PL = lambda *pts: p.drawPolyline(*[QPointF(x, y) for x, y in pts]) if False else \
        p.drawPolyline(__import__("PyQt5.QtGui", fromlist=["QPolygonF"]).QPolygonF([QPointF(x, y) for x, y in pts]))
    if kind == "pc":
        R(5, 2.5, 10, 15); L(8, 6, 12, 6); p.drawEllipse(QPointF(10, 13.5), 1.2, 1.2)
    elif kind == "display":
        R(2.5, 3, 15, 11); L(6, 17, 14, 17); L(10, 14, 10, 17)
    elif kind == "cpu":
        R(5, 5, 10, 10); R(8, 8, 4, 4, 1)
        for v in (7.5, 12.5):
            L(v, 2.5, v, 5); L(v, 15, v, 17.5); L(2.5, v, 5, v); L(15, v, 17.5, v)
    elif kind == "ram":
        R(2, 5, 16, 8); L(5, 8, 5, 10); L(8.5, 8, 8.5, 10); L(12, 8, 12, 10)
        for x in (4, 7, 10, 13, 16): L(x, 13, x, 15.5)
    elif kind == "disk":
        R(2.5, 5, 15, 10); L(2.5, 11, 17.5, 11); p.drawEllipse(QPointF(14.5, 13), 0.5, 0.5)
    elif kind == "net":
        p.drawArc(QRectF(2, 6, 16, 16), 40 * 16, 100 * 16); p.drawArc(QRectF(5, 9, 10, 10), 40 * 16, 100 * 16)
        p.setBrush(QColor(color)); p.drawEllipse(QPointF(10, 16), 1, 1)
    elif kind == "env":
        PL((7, 5), (3, 10), (7, 15)); PL((13, 5), (17, 10), (13, 15)); L(11.5, 4.5, 8.5, 15.5)
    elif kind == "svc":
        p.drawEllipse(QPointF(10, 10), 4.5, 4.5); p.drawEllipse(QPointF(10, 10), 1.8, 1.8)
        for i in range(8):
            a = math.radians(i * 45)
            L(10 + 4.5 * math.cos(a), 10 + 4.5 * math.sin(a), 10 + 7 * math.cos(a), 10 + 7 * math.sin(a))
    elif kind == "startup":
        p.drawArc(QRectF(4, 4.5, 12, 12), 120 * 16, 300 * 16); L(10, 2.5, 10, 9)
    elif kind == "task":
        R(2.5, 3, 15, 14); L(6, 7.5, 14, 7.5); L(6, 10.5, 14, 10.5); L(6, 13.5, 11, 13.5)
    elif kind == "refresh":
        p.drawArc(QRectF(3.5, 3.5, 13, 13), 30 * 16, 290 * 16); PL((16.5, 3), (15.6, 6.8), (12, 6))
    elif kind == "export":
        PL((3, 11), (3, 16), (17, 16), (17, 11)); L(10, 3, 10, 12); PL((6.5, 8.5), (10, 12), (13.5, 8.5))
    elif kind == "copy":
        R(7, 7, 10, 10); PL((13, 7), (13, 4), (4, 4), (4, 13), (7, 13))
    elif kind == "search":
        p.drawEllipse(QPointF(8.5, 8.5), 5, 5); L(12.2, 12.2, 16.5, 16.5)
    elif kind == "moon":
        p.setBrush(QColor(color)); p.setPen(Qt.NoPen)
        a = QPainterPath(); a.addEllipse(QPointF(10, 10), 6.5, 6.5)
        b = QPainterPath(); b.addEllipse(QPointF(13.5, 7.5), 5.5, 5.5)
        p.drawPath(a.subtracted(b))
    elif kind == "sun":
        p.drawEllipse(QPointF(10, 10), 3.5, 3.5)
        for i in range(8):
            a = math.radians(i * 45)
            L(10 + 5.5 * math.cos(a), 10 + 5.5 * math.sin(a), 10 + 7.5 * math.cos(a), 10 + 7.5 * math.sin(a))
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
    draw_icon(p, "display", QRectF(24, 24, 80, 80), "#ffffff"); p.end()
    return QIcon(pm)


# ============================================================================ DATA MODEL
class Num(str):
    """Chuỗi hiển thị kèm giá trị số để sắp xếp."""
    def __new__(cls, text, num):
        o = str.__new__(cls, text); o.num = num; return o


class Bar(str):
    """Ô hiển thị thanh phần trăm."""
    def __new__(cls, pct):
        o = str.__new__(cls, f"{pct:.0f}%"); o.pct = pct; return o


def gb(n):
    n = float(n or 0)
    if n >= 1024 ** 4: return f"{n / 1024 ** 4:.2f} TB"
    if n >= 1024 ** 3: return f"{n / 1024 ** 3:.1f} GB"
    return f"{n / 1024 ** 2:.0f} MB"


def aslist(x): return x if isinstance(x, list) else ([] if x is None else [x])
def first(x):
    l = aslist(x); return l[0] if l else {}
def nz(v, d="—"): return d if v in (None, "", []) else v


def uptime_text():
    if not psutil: return "—"
    s = int(time.time() - psutil.boot_time())
    d, s = divmod(s, 86400); h, s = divmod(s, 3600); m, _ = divmod(s, 60)
    return f"{d} ngày {h} giờ {m} phút" if d else f"{h} giờ {m} phút"


PS_SECTIONS = [
    ("os", "Đang đọc thông tin hệ điều hành…",
     "Get-CimInstance Win32_OperatingSystem|Select Caption,Version,BuildNumber,Manufacturer,OSArchitecture,WindowsDirectory,SystemDirectory,TotalVisibleMemorySize,FreePhysicalMemory,TotalVirtualMemorySize,FreeVirtualMemory,SizeStoredInPagingFiles"),
    ("cs", "Đang đọc thông tin máy tính…",
     "Get-CimInstance Win32_ComputerSystem|Select Name,Manufacturer,Model,SystemType,UserName,TotalPhysicalMemory,HypervisorPresent"),
    ("bios", "Đang đọc thông tin BIOS…",
     "Get-CimInstance Win32_BIOS|Select Manufacturer,SMBIOSBIOSVersion,@{n='Date';e={if($_.ReleaseDate){$_.ReleaseDate.ToString('dd/MM/yyyy')}}}"),
    ("bb", "Đang đọc thông tin bo mạch chủ…",
     "Get-CimInstance Win32_BaseBoard|Select Manufacturer,Product,Version"),
    ("cpu", "Đang đọc thông tin vi xử lý…",
     "Get-CimInstance Win32_Processor|Select Name,Manufacturer,NumberOfCores,NumberOfLogicalProcessors,MaxClockSpeed,L2CacheSize,L3CacheSize,VirtualizationFirmwareEnabled"),
    ("mem", "Đang đọc thông tin bộ nhớ RAM…",
     "Get-CimInstance Win32_PhysicalMemory|Select DeviceLocator,Capacity,Speed,Manufacturer,PartNumber"),
    ("gpu", "Đang đọc thông tin card đồ họa…",
     "Get-CimInstance Win32_VideoController|Select Name,AdapterRAM,DriverVersion,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate"),
    ("disk", "Đang đọc danh sách ổ đĩa…",
     "Get-CimInstance Win32_DiskDrive|Select Model,Size,InterfaceType,MediaType,Partitions,SerialNumber"),
    ("net", "Đang đọc thông tin mạng…",
     "Get-CimInstance Win32_NetworkAdapterConfiguration|Where-Object IPEnabled|Select Description,MACAddress,@{n='IP';e={$_.IPAddress -join ', '}},@{n='GW';e={$_.DefaultIPGateway -join ', '}},@{n='DNS';e={$_.DNSServerSearchOrder -join ', '}},DHCPEnabled"),
    ("svc", "Đang đọc danh sách dịch vụ…",
     "Get-CimInstance Win32_Service|Select Name,DisplayName,State,StartMode"),
    ("startup", "Đang đọc chương trình khởi động…",
     "Get-CimInstance Win32_StartupCommand|Select Name,Command,Location,User"),
    ("tz", "Đang đọc múi giờ…", "(Get-TimeZone).DisplayName"),
]


def build_ps_script():
    """Mỗi phần được in ra một dòng 'khoá|JSON' ngay khi đọc xong, để giao diện cập nhật tiến trình thật."""
    head = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8\n$ErrorActionPreference='SilentlyContinue'\n"
            "function E($k,$v){[Console]::Out.WriteLine($k+'|'+(ConvertTo-Json -InputObject $v -Depth 4 -Compress));"
            "[Console]::Out.Flush()}\n")
    return head + "".join("E '%s' @(%s)\n" % (k, cmd) for k, _, cmd in PS_SECTIONS)


def run_ps_stream(script, on_item, timeout=90):
    """Chạy PowerShell và gọi on_item(khoá) mỗi khi một phần dữ liệu về tới."""
    out = {}
    if not IS_WIN:
        return out
    try:
        proc = subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                creationflags=NO_WINDOW, encoding="utf-8", errors="ignore")
        timer = threading.Timer(timeout, proc.kill); timer.start()
        for line in proc.stdout:
            if "|" not in line:
                continue
            k, v = line.strip().split("|", 1)
            try: out[k] = json.loads(v)
            except Exception: continue
            on_item(k)
        proc.wait(); timer.cancel()
    except Exception:
        pass
    return out


def run_ps(cmd, timeout=60):
    if not IS_WIN: return None
    try:
        out = subprocess.check_output(["powershell", "-NoProfile", "-Command", cmd], creationflags=NO_WINDOW,
                                      timeout=timeout, stderr=subprocess.DEVNULL).decode("utf-8", "ignore").strip()
        return json.loads(out) if out else None
    except Exception:
        return None


def collect(progress=lambda pct, msg: None):
    t0 = time.time()
    n_ps = len(PS_SECTIONS) if IS_WIN else 0
    total = n_ps + 3
    state = {"done": 0}

    def on_item(_key):
        state["done"] += 1
        d = state["done"]
        msg = PS_SECTIONS[d][1] if d < n_ps else "Đang tổng hợp dữ liệu…"
        progress(int(d / total * 100), msg)

    def step(msg):
        progress(int(state["done"] / total * 100), msg); state["done"] += 1

    if IS_WIN:
        progress(0, PS_SECTIONS[0][1])
    else:
        progress(0, "Đang khởi tạo…")
    W = run_ps_stream(build_ps_script(), on_item) if IS_WIN else {}
    os_, cs, bios, bb = first(W.get("os")), first(W.get("cs")), first(W.get("bios")), first(W.get("bb"))
    cpus, gpus = aslist(W.get("cpu")), aslist(W.get("gpu"))
    vm = psutil.virtual_memory() if psutil else None
    host = nz(cs.get("Name"), socket.gethostname())
    os_name = nz(os_.get("Caption"), f"{platform.system()} {platform.release()}")
    os_ver = f"{os_['Version']} Build {os_['BuildNumber']}" if os_.get("Version") else platform.version()
    machine = platform.machine()
    ncore = (psutil.cpu_count(logical=False) if psutil else None) or os.cpu_count()
    nlog = os.cpu_count() or 1
    cpu0 = cpus[0] if cpus else {}
    cpu_name = nz(cpu0.get("Name"), platform.processor() or machine).strip()
    mhz = cpu0.get("MaxClockSpeed") or (psutil.cpu_freq().max if psutil and psutil.cpu_freq() else 0)
    cpu_line = f"{cpu_name}, {int(mhz)} Mhz, {cpu0.get('NumberOfCores', ncore)} Core(s), " \
               f"{cpu0.get('NumberOfLogicalProcessors', nlog)} Logical Processor(s)" if mhz else \
        f"{cpu_name}, {ncore} Core(s), {nlog} Logical Processor(s)"
    total_ram = float(cs.get("TotalPhysicalMemory") or (vm.total if vm else 0))
    try: loc = locale.getdefaultlocale()[0] or "—"
    except Exception: loc = "—"

    pages = []
    def page(key, title, group, cols, rows, kv=False, empty=None, kind="task"):
        pages.append(dict(key=key, title=title, group=group, cols=cols, rows=rows, kv=kv, kind=kind,
                          empty=empty or "Không có dữ liệu cho mục này."))

    step("Đang tổng hợp thông tin hệ thống…")
    # ---- System Summary
    S = [("OS Name (Tên hệ điều hành)", os_name), ("Version (Phiên bản)", os_ver),
         ("OS Manufacturer", nz(os_.get("Manufacturer"), platform.system())),
         ("System Name (Tên thiết bị)", host),
         ("System Manufacturer", nz(cs.get("Manufacturer"))), ("System Model", nz(cs.get("Model"))),
         ("System Type (Loại hệ thống)", nz(cs.get("SystemType"), f"{machine}-based PC")),
         ("Processor (Vi xử lý)", cpu_line),
         ("BIOS Version/Date", f"{bios.get('Manufacturer', '')} {bios.get('SMBIOSBIOSVersion', '')}, {bios.get('Date', '')}".strip(" ,") or "—"),
         ("BaseBoard Manufacturer", nz(bb.get("Manufacturer"))), ("BaseBoard Product", nz(bb.get("Product"))),
         ("Windows Directory", nz(os_.get("WindowsDirectory"), "—")), ("System Directory", nz(os_.get("SystemDirectory"), "—")),
         ("Locale", loc), ("Time Zone", nz(W.get("tz"), time.tzname[0])),
         ("User Name", nz(cs.get("UserName"), getpass.getuser())),
         ("Installed Physical Memory (RAM)", gb(total_ram)),
         ("Total Physical Memory", gb(float(os_.get("TotalVisibleMemorySize", 0)) * 1024) if os_ else (gb(vm.total) if vm else "—")),
         ("Available Physical Memory", gb(float(os_.get("FreePhysicalMemory", 0)) * 1024) if os_ else (gb(vm.available) if vm else "—")),
         ("Total Virtual Memory", gb(float(os_.get("TotalVirtualMemorySize", 0)) * 1024) if os_ else (gb(psutil.swap_memory().total) if psutil else "—")),
         ("Available Virtual Memory", gb(float(os_.get("FreeVirtualMemory", 0)) * 1024) if os_ else "—"),
         ("Page File Space", gb(float(os_.get("SizeStoredInPagingFiles", 0)) * 1024) if os_ else "—"),
         ("Hypervisor", ("Có" if cs.get("HypervisorPresent") else "Không") if cs else "—"),
         ("Boot Time (Khởi động lúc)", datetime.fromtimestamp(psutil.boot_time()).strftime("%d/%m/%Y %H:%M:%S") if psutil else "—"),
         ("Up Time (Thời gian hoạt động)", uptime_text()),
         ("Python Runtime", f"Python {platform.python_version()} ({platform.architecture()[0]})")]
    page("summary", "System Summary", None, ["Item (Thông số)", "Value (Giá trị)"], S, kv=True, kind="pc")

    # ---- Hardware
    freq = psutil.cpu_freq() if psutil else None
    P = [("Name", cpu_name), ("Manufacturer", nz(cpu0.get("Manufacturer"))), ("Sockets", str(len(cpus) or 1)),
         ("Cores", str(cpu0.get("NumberOfCores", ncore))), ("Logical Processors", str(cpu0.get("NumberOfLogicalProcessors", nlog))),
         ("Max Clock Speed", f"{int(mhz)} MHz" if mhz else "—"),
         ("Current Clock Speed", f"{freq.current:.0f} MHz" if freq else "—"),
         ("L2 Cache", f"{cpu0['L2CacheSize']} KB" if cpu0.get("L2CacheSize") else "—"),
         ("L3 Cache", f"{cpu0['L3CacheSize']} KB" if cpu0.get("L3CacheSize") else "—"),
         ("Virtualization", ("Enabled" if cpu0.get("VirtualizationFirmwareEnabled") else "Disabled") if cpus else "—"),
         ("Architecture", machine)]
    page("cpu", "Processor", "HARDWARE", ["Item", "Value"], P, kv=True, kind="cpu")

    mods = [(nz(m.get("DeviceLocator")), Num(gb(m.get("Capacity")), float(m.get("Capacity") or 0)),
             f"{m['Speed']} MHz" if m.get("Speed") else "—", nz(str(m.get("Manufacturer", "")).strip()),
             nz(str(m.get("PartNumber", "")).strip())) for m in aslist(W.get("mem"))]
    if not mods and vm:
        mods = [("System RAM", Num(gb(vm.total), float(vm.total)), "—", "—", "—")]
    page("mem", "Memory", "HARDWARE", ["Slot", "Capacity", "Speed", "Manufacturer", "Part Number"], mods, kind="ram")

    disp = [(nz(g.get("Name")), Num(gb(g.get("AdapterRAM")) if g.get("AdapterRAM") else "—", float(g.get("AdapterRAM") or 0)),
             nz(g.get("DriverVersion")),
             f"{g['CurrentHorizontalResolution']} x {g['CurrentVerticalResolution']}" if g.get("CurrentHorizontalResolution") else "—",
             f"{g['CurrentRefreshRate']} Hz" if g.get("CurrentRefreshRate") else "—") for g in gpus]
    page("gpu", "Display", "HARDWARE", ["Adapter", "VRAM", "Driver Version", "Resolution", "Refresh Rate"], disp,
         empty="Không đọc được thông tin card đồ họa (cần Windows).", kind="display")

    disks = [(nz(d.get("Model")), Num(gb(d.get("Size")), float(d.get("Size") or 0)), nz(d.get("InterfaceType")),
              nz(d.get("MediaType")), str(nz(d.get("Partitions"))), nz(str(d.get("SerialNumber", "")).strip()))
             for d in aslist(W.get("disk"))]
    page("disk", "Disk Drives", "HARDWARE", ["Model", "Size", "Interface", "Media Type", "Partitions", "Serial Number"],
         disks, empty="Không đọc được danh sách ổ đĩa vật lý (cần Windows).", kind="disk")

    step("Đang đọc ổ đĩa và kết nối mạng…")
    vols = []
    if psutil:
        for part in psutil.disk_partitions(all=False):
            try: u = psutil.disk_usage(part.mountpoint)
            except Exception: continue
            vols.append((part.device or part.mountpoint, nz(part.fstype), Num(gb(u.total), u.total),
                         Num(gb(u.used), u.used), Num(gb(u.free), u.free), Bar(u.percent)))
    page("vol", "Volumes", "HARDWARE", ["Drive", "File System", "Size", "Used", "Free", "Usage"], vols, kind="disk")

    nets = []
    for n in aslist(W.get("net")):
        nets.append((nz(n.get("Description")), nz(n.get("MACAddress")), nz(n.get("IP")), nz(n.get("GW")),
                     nz(n.get("DNS")), "Yes" if n.get("DHCPEnabled") else "No"))
    if not nets and psutil:
        stats = psutil.net_if_stats()
        for name, addrs in psutil.net_if_addrs().items():
            mac = next((a.address for a in addrs if a.family.name in ("AF_LINK", "AF_PACKET")), "—")
            ip = ", ".join(a.address for a in addrs if a.family.name == "AF_INET") or "—"
            st = stats.get(name)
            nets.append((name, mac, ip, "—", "—", "Up" if st and st.isup else "Down"))
    page("net", "Network", "HARDWARE", ["Adapter", "MAC Address", "IP Address", "Gateway", "DNS Servers", "DHCP / Status"],
         nets, kind="net")

    # ---- Software environment
    env = sorted(os.environ.items(), key=lambda kv: kv[0].lower())
    page("env", "Environment Variables", "SOFTWARE ENVIRONMENT", ["Variable", "Value"], env, kind="env")
    svc = [(nz(s.get("DisplayName")), nz(s.get("Name")), nz(s.get("State")), nz(s.get("StartMode")))
           for s in aslist(W.get("svc"))]
    page("svc", "Services", "SOFTWARE ENVIRONMENT", ["Display Name", "Name", "State", "Start Mode"], svc,
         empty="Không đọc được danh sách dịch vụ (cần Windows).", kind="svc")
    st = [(nz(s.get("Name")), nz(s.get("Command")), nz(s.get("Location")), nz(s.get("User")))
          for s in aslist(W.get("startup"))]
    page("startup", "Startup Programs", "SOFTWARE ENVIRONMENT", ["Name", "Command", "Location", "User"], st,
         empty="Không đọc được chương trình khởi động (cần Windows).", kind="startup")
    step("Đang liệt kê tiến trình đang chạy…")
    procs = []
    if psutil:
        for p in psutil.process_iter(["pid", "name", "memory_info", "status", "num_threads"]):
            try:
                rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
                procs.append((nz(p.info["name"]), Num(str(p.info["pid"]), p.info["pid"]), nz(p.info["status"]),
                              Num(gb(rss), rss), Num(str(p.info["num_threads"] or 0), p.info["num_threads"] or 0)))
            except Exception:
                pass
        procs.sort(key=lambda r: r[3].num, reverse=True); procs = procs[:200]
    page("proc", "Running Processes (Top 200)", "SOFTWARE ENVIRONMENT", ["Name", "PID", "Status", "Memory", "Threads"],
         procs, kind="task")

    # ---- dashboard cards
    total_disk = sum(float(d.get("Size") or 0) for d in aslist(W.get("disk")))
    cards = [("Hệ điều hành", f"{os_name}\n{os_ver}"), ("Vi xử lý (CPU)", cpu_name),
             ("Bộ nhớ (RAM)", f"{gb(total_ram)}" + (f" · {len(aslist(W.get('mem')))} thanh" if W.get("mem") else "")),
             ("Card đồ họa", nz(gpus[0].get("Name") if gpus else None)),
             ("Lưu trữ", f"{len(aslist(W.get('disk')))} ổ · {gb(total_disk)}" if total_disk else
              (f"{len(vols)} phân vùng" if vols else "—")),
             ("Bo mạch chủ", f"{bb.get('Manufacturer', '')} {bb.get('Product', '')}".strip() or machine)]
    return dict(pages=pages, cards=cards, host=host, os_line=f"{os_name} · {os_ver}", took=time.time() - t0,
                when=datetime.now())


class Collector(QThread):
    done = pyqtSignal(object)
    progress = pyqtSignal(int, str)

    def run(self):
        try: self.done.emit(collect(lambda p, m: self.progress.emit(p, m)))
        except Exception as e: self.done.emit({"error": str(e)})


# ============================================================================ WIDGETS
class Ring(QWidget):
    def __init__(self, caption, color):
        super().__init__()
        self.value, self.color, self.caption = 0.0, QColor(color), caption
        self.setFixedSize(92, 92)

    def set_value(self, v):
        self.value = max(0.0, min(100.0, v)); self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        pen = QPen(QColor(T["border"]), 8); pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen); p.drawArc(r, 0, 360 * 16)
        if self.value > 0.5:
            pen.setColor(self.color); p.setPen(pen); p.drawArc(r, 90 * 16, int(-self.value * 3.6 * 16))
        p.setPen(QColor(T["text"])); f = QFont(self.font()); f.setPixelSize(17); f.setWeight(QFont.DemiBold); p.setFont(f)
        p.drawText(QRectF(self.rect()).adjusted(0, -6, 0, 0), Qt.AlignCenter, f"{self.value:.0f}%")
        p.setPen(QColor(T["dim"])); f.setPixelSize(10); f.setWeight(QFont.Normal); p.setFont(f)
        p.drawText(QRectF(self.rect()).adjusted(0, 22, 0, 0), Qt.AlignCenter, self.caption)


class IconBadge(QWidget):
    def __init__(self, kind, size=64):
        super().__init__()
        self.kind = kind; self.setFixedSize(size, size)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        c = QColor(T["accent"]); bg = QColor(c); bg.setAlpha(36)
        p.setPen(Qt.NoPen); p.setBrush(bg); p.drawRoundedRect(QRectF(self.rect()), 16, 16)
        draw_icon(p, self.kind, QRectF(self.rect()).adjusted(15, 15, -15, -15), T["accent"])


class StatCard(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("statCard")
        l = QVBoxLayout(self); l.setContentsMargins(14, 11, 14, 12); l.setSpacing(3)
        t = QLabel(title); t.setObjectName("cardTitle")
        self.v = QLabel("—"); self.v.setObjectName("cardValue"); self.v.setWordWrap(True)
        l.addWidget(t); l.addWidget(self.v); l.addStretch()

    def set(self, text): self.v.setText(text)


class Dashboard(QWidget):
    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(24, 20, 24, 6); v.setSpacing(16)
        hero = QHBoxLayout(); hero.setSpacing(16)
        hero.addWidget(IconBadge("pc"))
        col = QVBoxLayout(); col.setSpacing(0)
        self.host = QLabel("—"); self.host.setObjectName("hostName")
        self.os = QLabel("—"); self.os.setObjectName("dim")
        self.up = QLabel("—"); self.up.setObjectName("dim")
        col.addWidget(self.host); col.addWidget(self.os); col.addWidget(self.up)
        hero.addLayout(col); hero.addStretch()
        self.r_cpu, self.r_ram, self.r_disk = Ring("CPU", "#17a0d7"), Ring("RAM", "#8b12ae"), Ring("Ổ đĩa", "#4daa3d")
        for r in (self.r_cpu, self.r_ram, self.r_disk): hero.addWidget(r)
        v.addLayout(hero)
        self.grid = QGridLayout(); self.grid.setSpacing(10)
        self.cards = []
        titles = ["Hệ điều hành", "Vi xử lý (CPU)", "Bộ nhớ (RAM)", "Card đồ họa", "Lưu trữ", "Bo mạch chủ"]
        for i, t in enumerate(titles):
            c = StatCard(t); self.cards.append(c); self.grid.addWidget(c, i // 3, i % 3)
        for c in range(3): self.grid.setColumnStretch(c, 1)
        v.addLayout(self.grid)
        self.disk_path = os.path.abspath(os.sep)
        if psutil: psutil.cpu_percent()

    def set_info(self, info):
        self.host.setText(info["host"]); self.os.setText(info["os_line"])
        for c, (t, val) in zip(self.cards, info["cards"]): c.set(val)

    def tick(self):
        self.up.setText(f"Thời gian hoạt động: {uptime_text()}")
        if not psutil: return
        self.r_cpu.set_value(psutil.cpu_percent())
        self.r_ram.set_value(psutil.virtual_memory().percent)
        try: self.r_disk.set_value(psutil.disk_usage(self.disk_path).percent)
        except Exception: pass


class NumItem(QTableWidgetItem):
    def __lt__(self, other):
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        if a is not None and b is not None: return a < b
        return self.text().lower() < other.text().lower()


class BarDelegate(QStyledItemDelegate):
    def paint(self, p, opt, idx):
        if idx.data(Qt.UserRole + 1) is not True:
            return super().paint(p, opt, idx)
        o = QStyleOptionViewItem(opt); self.initStyleOption(o, idx); o.text = ""
        (opt.widget.style() if opt.widget else QApplication.style()).drawControl(QStyle.CE_ItemViewItem, o, p, opt.widget)
        pct = float(idx.data(Qt.UserRole) or 0)
        r = QRectF(opt.rect).adjusted(10, 0, -10, 0)
        bar = QRectF(r.x(), r.center().y() - 4, max(10, r.width() - 52), 8)
        p.save(); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
        p.setBrush(QColor(T["border"])); p.drawRoundedRect(bar, 4, 4)
        col = QColor(T["bad"] if pct >= 85 else T["accent"]); p.setBrush(col)
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * pct / 100, 8), 4, 4)
        p.setPen(QColor(T["text"]))
        p.drawText(QRectF(bar.right() + 8, r.y(), 44, r.height()), Qt.AlignVCenter | Qt.AlignLeft, f"{pct:.0f}%")
        p.restore()


# ============================================================================ MAIN WINDOW
class SystemSummaryWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("root"); self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("System Summary"); self.setWindowIcon(app_icon())
        self.resize(1240, 800); self.setMinimumSize(980, 560)
        self.cfg = QSettings("SystemSummary", "SystemSummaryApp")
        self.theme_pref = self.cfg.value("theme", "System")
        self.pages, self.order, self.cur, self.info = {}, [], "summary", None
        self.worker = None
        self.setup_ui()
        self.apply_theme()
        self.timer = QTimer(self); self.timer.timeout.connect(self.dash.tick); self.timer.start(1000)
        self.dash.tick()
        self.load_system_info()

    # ------------------------------------------------------------------ UI
    def setup_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(20, 14, 20, 10); root.setSpacing(10)
        # header
        h = QHBoxLayout(); h.setSpacing(8)
        self.logo = QLabel(); self.logo.setFixedSize(36, 36)
        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel("System Summary"); t.setObjectName("appTitle")
        s = QLabel("Phần cứng, hệ điều hành và môi trường phần mềm"); s.setObjectName("dim")
        col.addWidget(t); col.addWidget(s)
        h.addWidget(self.logo); h.addSpacing(4); h.addLayout(col); h.addStretch()
        self.search = QLineEdit(); self.search.setPlaceholderText("Tìm kiếm thông tin…  (Ctrl+F)")
        self.search.setFixedWidth(300); self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.on_search)
        self.only_cat = QCheckBox("Chỉ mục hiện tại"); self.only_cat.setChecked(True)
        self.only_cat.toggled.connect(self.on_search)
        self.btn_refresh = QPushButton("  Làm mới"); self.btn_refresh.clicked.connect(self.load_system_info)
        self.btn_copy = QPushButton("  Sao chép"); self.btn_copy.clicked.connect(self.copy_summary)
        self.btn_export = QPushButton("  Xuất báo cáo"); self.btn_export.setObjectName("accent")
        self.btn_export.clicked.connect(self.export_all)
        self.btn_theme = QPushButton(); self.btn_theme.setObjectName("flat"); self.btn_theme.clicked.connect(self.toggle_theme)
        for w in (self.search, self.only_cat, self.btn_refresh, self.btn_copy, self.btn_export, self.btn_theme):
            h.addWidget(w)
        root.addLayout(h)
        # body
        body = QHBoxLayout(); body.setSpacing(6)
        self.tree = QTreeWidget(); self.tree.setHeaderHidden(True); self.tree.setFixedWidth(236)
        self.tree.setRootIsDecorated(False); self.tree.setItemsExpandable(False); self.tree.setIndentation(8)
        self.tree.setFocusPolicy(Qt.NoFocus)
        self.tree.currentItemChanged.connect(self.on_tree)
        body.addWidget(self.tree)
        card = QFrame(); card.setObjectName("card")
        cv = QVBoxLayout(card); cv.setContentsMargins(0, 0, 0, 0); cv.setSpacing(0)
        self.dash = Dashboard(); cv.addWidget(self.dash)
        th = QHBoxLayout(); th.setContentsMargins(24, 12, 24, 8)
        self.page_title = QLabel("System Summary"); self.page_title.setObjectName("pageTitle")
        self.page_count = QLabel(""); self.page_count.setObjectName("dim")
        th.addWidget(self.page_title); th.addStretch(); th.addWidget(self.page_count)
        cv.addLayout(th)
        self.stack = QStackedWidget()
        self.table = QTableWidget(); self.table.setShowGrid(False); self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False); self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setFocusPolicy(Qt.NoFocus); self.table.setItemDelegate(BarDelegate(self.table))
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.table_menu)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.empty = QLabel(""); self.empty.setObjectName("empty"); self.empty.setAlignment(Qt.AlignCenter)
        self.stack.addWidget(self.table); self.stack.addWidget(self.empty)
        cv.addWidget(self.stack, 1)
        self.right = QStackedWidget()
        self.right.addWidget(card); self.right.addWidget(self.build_loading_page())
        self.right.setCurrentIndex(1)          # lần đầu: hiện màn hình tải
        body.addWidget(self.right, 1)
        root.addLayout(body, 1)
        # footer
        f = QHBoxLayout()
        self.status = QLabel("Đang khởi tạo…"); self.status.setObjectName("dim")
        self.took = QLabel(""); self.took.setObjectName("dim")
        self.foot_bar = QProgressBar(); self.foot_bar.setRange(0, 100); self.foot_bar.setTextVisible(False)
        self.foot_bar.setFixedSize(170, 6); self.foot_bar.hide()
        f.addWidget(self.status); f.addSpacing(10); f.addWidget(self.foot_bar); f.addStretch(); f.addWidget(self.took)
        root.addLayout(f)
        QShortcut(QKeySequence.Find, self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        QShortcut(QKeySequence("F5"), self, activated=self.load_system_info)
        QShortcut(QKeySequence.Copy, self.table, activated=self.copy_selection, context=Qt.WidgetShortcut)

    def build_loading_page(self):
        page = QFrame(); page.setObjectName("card")
        v = QVBoxLayout(page); v.setAlignment(Qt.AlignCenter); v.setSpacing(10)
        badge = IconBadge("pc", 76)
        v.addWidget(badge, 0, Qt.AlignHCenter); v.addSpacing(8)
        t = QLabel("Đang thu thập thông tin hệ thống"); t.setObjectName("loadTitle"); t.setAlignment(Qt.AlignCenter)
        self.load_msg = QLabel("Đang khởi tạo…"); self.load_msg.setObjectName("dim"); self.load_msg.setAlignment(Qt.AlignCenter)
        self.load_bar = QProgressBar(); self.load_bar.setRange(0, 100); self.load_bar.setTextVisible(False)
        self.load_bar.setFixedSize(380, 8)
        self.load_pct = QLabel("0%"); self.load_pct.setObjectName("loadPct"); self.load_pct.setAlignment(Qt.AlignCenter)
        v.addWidget(t); v.addWidget(self.load_msg); v.addSpacing(10)
        v.addWidget(self.load_bar, 0, Qt.AlignHCenter); v.addWidget(self.load_pct)
        return page

    def set_progress(self, pct, msg, animate=True):
        self.load_msg.setText(msg); self.load_pct.setText(f"{pct}%"); self.status.setText(msg)
        for bar in (self.load_bar, self.foot_bar):
            anim = getattr(bar, "_anim", None)
            if anim is None:
                anim = QPropertyAnimation(bar, b"value", bar); anim.setDuration(260)
                anim.setEasingCurve(QEasingCurve.OutCubic); bar._anim = anim
            anim.stop()
            if animate:
                anim.setStartValue(bar.value()); anim.setEndValue(pct); anim.start()
            else:
                bar.setValue(pct)

    def finish_load(self):
        self.right.setCurrentIndex(0); self.foot_bar.hide(); self.status.setText("Sẵn sàng")

    # ------------------------------------------------------------------ theme
    def apply_theme(self):
        dark = system_dark() if self.theme_pref == "System" else self.theme_pref == "Dark"
        T.clear(); T.update(DARK if dark else LIGHT)
        # Chỉ áp stylesheet cục bộ lên cửa sổ System Summary để không ghi đè giao diện ứng dụng chính
        self.setStyleSheet(build_qss())
        self.logo.setPixmap(app_icon().pixmap(36, 36))
        self.btn_refresh.setIcon(make_icon("refresh", T["text"], 16)); self.btn_copy.setIcon(make_icon("copy", T["text"], 16))
        self.btn_export.setIcon(make_icon("export", T["accent_text"], 16))
        self.btn_theme.setIcon(make_icon("sun" if dark else "moon", T["text"], 18))
        self.btn_theme.setToolTip("Đổi giao diện sáng/tối")
        self.refresh_tree_icons(); style_titlebar(self)
        for w in self.findChildren(QWidget): w.update()

    def toggle_theme(self):
        self.theme_pref = "Light" if T["dark"] else "Dark"
        self.cfg.setValue("theme", self.theme_pref); self.apply_theme()

    def refresh_tree_icons(self):
        def walk(it):
            k = it.data(0, Qt.UserRole + 1)
            if k: it.setIcon(0, make_icon(k, T["text"], 16))
            for i in range(it.childCount()): walk(it.child(i))
        for i in range(self.tree.topLevelItemCount()): walk(self.tree.topLevelItem(i))

    # ------------------------------------------------------------------ data
    def load_system_info(self):
        if self.worker and self.worker.isRunning(): return
        self.btn_refresh.setEnabled(False)
        self.set_progress(0, "Đang khởi tạo…", animate=False)
        self.foot_bar.show()
        self.worker = Collector()
        self.worker.progress.connect(self.set_progress)
        self.worker.done.connect(self.on_data)
        self.worker.start()

    def on_data(self, res):
        self.btn_refresh.setEnabled(True)
        if "error" in res:
            self.load_msg.setText(f"Lỗi: {res['error']}"); self.status.setText("Không thể thu thập dữ liệu")
            self.foot_bar.hide(); return
        self.info = res
        self.pages = {p["key"]: p for p in res["pages"]}; self.order = [p["key"] for p in res["pages"]]
        self.dash.set_info(res)
        self.took.setText(f"Cập nhật lúc {res['when']:%H:%M:%S} · {res['took']:.1f} giây")
        self.build_tree(); self.show_page(self.cur if self.cur in self.pages else "summary")
        self.set_progress(100, "Hoàn tất")
        QTimer.singleShot(450, self.finish_load)

    def build_tree(self):
        self.tree.blockSignals(True); self.tree.clear()
        groups, sel_item = {}, None
        for k in self.order:
            p = self.pages[k]
            it = QTreeWidgetItem([p["title"].split(" (")[0] if k == "proc" else p["title"]])
            it.setData(0, Qt.UserRole, k); it.setData(0, Qt.UserRole + 1, p["kind"])
            if p["group"] is None:
                self.tree.addTopLevelItem(it)
            else:
                if p["group"] not in groups:
                    g = QTreeWidgetItem([p["group"]]); g.setFlags(Qt.ItemIsEnabled)
                    f = g.font(0); f.setPixelSize(11); f.setWeight(QFont.DemiBold); g.setFont(0, f)
                    g.setForeground(0, QColor(T["dim"])); g.setSizeHint(0, g.sizeHint(0).expandedTo(g.sizeHint(0)))
                    self.tree.addTopLevelItem(g); groups[p["group"]] = g
                groups[p["group"]].addChild(it)
            if k == self.cur: sel_item = it
        self.tree.expandAll(); self.refresh_tree_icons()
        self.tree.setCurrentItem(sel_item or self.tree.topLevelItem(0))
        self.tree.blockSignals(False)

    def on_tree(self, item, _):
        k = item.data(0, Qt.UserRole) if item else None
        if k:
            self.cur = k
            if self.search.text().strip() and not self.only_cat.isChecked():
                self.search.blockSignals(True); self.search.clear(); self.search.blockSignals(False)
            self.show_page(k)

    # ------------------------------------------------------------------ rendering
    def show_page(self, key, page=None):
        page = page or self.pages.get(key)
        if not page: return
        self.dash.setVisible(key == "summary")
        self.page_title.setText(page["title"])
        rows, cols = page["rows"], page["cols"]
        t = self.table
        t.setSortingEnabled(False); t.clear(); t.setColumnCount(len(cols)); t.setRowCount(len(rows))
        t.setHorizontalHeaderLabels(cols)
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                it = NumItem(str(val))
                if isinstance(val, Bar):
                    it.setData(Qt.UserRole, val.pct); it.setData(Qt.UserRole + 1, True)
                elif isinstance(val, Num):
                    it.setData(Qt.UserRole, val.num); it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if len(str(val)) > 40: it.setToolTip(str(val))
                t.setItem(r, c, it)
        hh = t.horizontalHeader()
        for c in range(len(cols) - 1):
            hh.setSectionResizeMode(c, QHeaderView.Interactive); t.resizeColumnToContents(c)
            t.setColumnWidth(c, min(max(t.columnWidth(c) + 16, 90), 330 if not page["kv"] else 300))
        hh.setSectionResizeMode(len(cols) - 1, QHeaderView.Stretch)
        if not page["kv"] and key != "__search__":
            hh.setSortIndicator(-1, Qt.AscendingOrder); t.setSortingEnabled(True)
        self.empty.setText(page["empty"]); self.stack.setCurrentIndex(0 if rows else 1)
        self.apply_filter()

    def apply_filter(self):
        q = self.search.text().strip().lower(); t = self.table; shown = 0
        for r in range(t.rowCount()):
            hide = bool(q) and self.cur != "__search__" and not any(
                q in (t.item(r, c).text().lower() if t.item(r, c) else "") for c in range(t.columnCount()))
            t.setRowHidden(r, hide); shown += 0 if hide else 1
        total = t.rowCount()
        self.page_count.setText(f"{shown} / {total} mục" if q else f"{total} mục")
        self.status.setText("Sẵn sàng")

    def on_search(self, *_):
        q = self.search.text().strip().lower()
        if q and not self.only_cat.isChecked() and self.pages:
            res = []
            for k in self.order:
                p = self.pages[k]
                for row in p["rows"]:
                    if q in " ".join(str(x) for x in row).lower():
                        res.append((p["title"], str(row[0]), " · ".join(str(x) for x in row[1:])))
                        if len(res) >= 3000: break
            self.cur_backup = self.cur
            self.show_page("__search__", dict(key="__search__", title=f"Kết quả tìm kiếm cho “{self.search.text().strip()}”",
                                              cols=["Category", "Item", "Value"], rows=res, kv=False,
                                              empty="Không tìm thấy kết quả phù hợp."))
            self.page_count.setText(f"{len(res)} kết quả")
        else:
            if getattr(self, "cur_backup", None) and self.cur == "__search__": self.cur = self.cur_backup
            self.show_page(self.cur)

    # ------------------------------------------------------------------ actions
    def table_rows_text(self, rows=None):
        t = self.table
        rows = rows if rows is not None else [r for r in range(t.rowCount()) if not t.isRowHidden(r)]
        return "\n".join("\t".join(t.item(r, c).text() for c in range(t.columnCount())) for r in rows)

    def copy_summary(self):
        header = "\t".join(self.table.horizontalHeaderItem(c).text() for c in range(self.table.columnCount()))
        QApplication.clipboard().setText(header + "\n" + self.table_rows_text())
        self.flash(self.btn_copy, "  Đã sao chép!")

    def copy_selection(self):
        rows = sorted({i.row() for i in self.table.selectedItems()})
        if rows: QApplication.clipboard().setText(self.table_rows_text(rows))

    def table_menu(self, pos):
        it = self.table.itemAt(pos)
        if not it: return
        m = QMenu(self)
        a1 = m.addAction("Sao chép dòng"); a2 = m.addAction("Sao chép giá trị ô")
        a_disk_cfg = None
        a_net_cfg = None
        if self.cur in ("disk", "vol"):
            m.addSeparator()
            a_disk_cfg = m.addAction("⚙️ Cấu hình dung lượng ổ cứng")
        elif self.cur == "net":
            m.addSeparator()
            a_net_cfg = m.addAction("🌐 Cấu hình địa chỉ mạng")
        act = m.exec_(self.table.viewport().mapToGlobal(pos))
        if act == a1: QApplication.clipboard().setText(self.table_rows_text([it.row()]))
        elif act == a2: QApplication.clipboard().setText(it.text())
        elif a_disk_cfg is not None and act == a_disk_cfg:
            highlight_drive = None
            if self.cur == "vol":
                c0 = self.table.item(it.row(), 0)
                if c0:
                    highlight_drive = c0.text().strip()
            self._open_disk_alert_config(highlight_drive=highlight_drive)
        elif a_net_cfg is not None and act == a_net_cfg:
            self._open_modify_ip_address()

    def _open_disk_alert_config(self, highlight_drive=None):
        """Mở UI cấu hình cảnh báo đầy dung lượng ổ cứng (chạy hoàn toàn độc lập ngoài tiến trình chính)."""
        try:
            try:
                from module_2.disk_alert_manager import open_disk_alert_config_dialog
            except ImportError:
                from disk_alert_manager import open_disk_alert_config_dialog
            open_disk_alert_config_dialog(parent=self, highlight_drive=highlight_drive)
        except Exception as e:
            QMessageBox.warning(self, "Lỗi", f"Không thể mở cấu hình dung lượng ổ cứng:\n{e}")

    def _open_modify_ip_address(self):
        """Mở UI cấu hình địa chỉ mạng (gọi tương tự open_modify_ip_address trong main_thread)."""
        progress = None
        try:
            root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
            if root_dir not in sys.path:
                sys.path.insert(0, root_dir)
            from app_utils.progress_bar import AppProgressBar
            from Administrator.modify_ip_address_by_admin import MainWindow as ModifyIpMainWindow, QSS as MODIFY_IP_QSS

            progress = AppProgressBar(message="Đang lấy danh sách card mạng...", parent=self)
            self._modify_ip_address_window = ModifyIpMainWindow(progress_callback=progress.update_progress)
            self._modify_ip_address_window.setStyleSheet(MODIFY_IP_QSS)
            progress.close()
            progress = None
            self._modify_ip_address_window.show()
        except Exception as e:
            if progress is not None:
                try:
                    progress.close()
                except Exception:
                    pass
            QMessageBox.warning(self, "Lỗi", f"Không thể mở cấu hình địa chỉ mạng:\n{e}")

    def flash(self, btn, text):
        old = btn.text(); btn.setText(text); QTimer.singleShot(1400, lambda: btn.setText(old))

    def export_all(self):
        if not self.info: return
        host = self.info["host"]
        path, flt = QFileDialog.getSaveFileName(self, "Xuất báo cáo", f"system_summary_{host}.txt",
                                                "Text (*.txt);;CSV (*.csv);;JSON (*.json)")
        if not path: return
        pages = [self.pages[k] for k in self.order]
        try:
            if path.lower().endswith(".json"):
                data = {p["title"]: [dict(zip(p["cols"], map(str, r))) for r in p["rows"]] for p in pages}
                with open(path, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False, indent=2)
            elif path.lower().endswith(".csv"):
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    for p in pages:
                        for r in p["rows"]: w.writerow([p["title"]] + [str(x) for x in r])
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(f"System Summary report - {host} - {self.info['when']:%d/%m/%Y %H:%M:%S}\n")
                    for p in pages:
                        f.write(f"\n[{p['title']}]\n" + "\t".join(p["cols"]) + "\n")
                        for r in p["rows"]: f.write("\t".join(str(x) for x in r) + "\n")
            self.flash(self.btn_export, "  Đã xuất!")
        except Exception as e:
            self.status.setText(f"Không thể ghi file: {e}")

    def showEvent(self, e):
        super().showEvent(e); style_titlebar(self)
        if hasattr(self, "timer") and not self.timer.isActive():
            self.timer.start(1000)

    def closeEvent(self, e):
        if hasattr(self, "timer"):
            self.timer.stop()
        super().closeEvent(e)


if __name__ == "__main__":
    try:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 9))
    window = SystemSummaryWidget()
    window.show()
    sys.exit(app.exec_())