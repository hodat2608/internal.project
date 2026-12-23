# -*- coding: utf-8 -*-
r"""
module_2/disk_alert_manager.py
==============================
Module giám sát và cảnh báo đầy dung lượng ổ cứng HOÀN TOÀN ĐỘC LẬP ngoài tiến trình chính:
  1. Lưu/nạp cấu hình JSON riêng (System_Logs/disk_alert_config.json hoặc AppData khi đóng gói .exe),
     không đụng chạm MySQL hay bất kỳ cấu trúc logic hiện tại nào của ứng dụng Vision.
  2. Giao diện cấu hình nâng cao (DiskAlertConfigDialog) mở từ chuột phải trong System Summary
     (Disk Drives / Volumes):
       - Thiết định độc lập cho từng ổ đĩa (C:\, D:\, E:\...):
           * Còn trống <= (GB)     (Mặc định — VD: ổ 1 TB, còn trống <= 200 GB thì cảnh báo)
           * Đã dùng >= (GB)       (VD: ổ 1 TB, đạt >= 800 GB thì cảnh báo)
           * Tỷ lệ sử dụng >= (%)  (VD: đạt >= 85% thì cảnh báo)
       - Tùy chỉnh chu kỳ quét (giây) & thời gian nhắc lại sau khi bấm "Tắt cảnh báo" (phút).
       - Nút Test hiển thị cảnh báo ngay lập tức.
  3. Cửa sổ cảnh báo nổi độc lập (DiskSpaceAlertWindow):
       - Non-modal, chỉ có chức năng hiển thị cảnh báo và nút "Tắt cảnh báo", hoàn toàn nằm ngoài
         mọi tiến trình xử lý ảnh / Camera / PLC.
  4. Dịch vụ kiểm tra nền siêu nhẹ (DiskSpaceMonitorService):
       - Đọc dung lượng trên luồng nền (không bao giờ chặn UI), phát tín hiệu QueuedConnection
         lên Main GUI Thread khi phát hiện ổ đĩa vượt ngưỡng.
"""

import os
import sys
import json
import time
import shutil
import struct
import ctypes
import threading

try:
    import psutil
except ImportError:
    psutil = None

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt5.QtWidgets import (
    QDialog, QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QComboBox, QDoubleSpinBox,
    QSpinBox, QCheckBox, QLineEdit, QProgressBar, QGraphicsDropShadowEffect,
    QMessageBox, QApplication, QAbstractItemView
)

try:
    from app_logger.app_logger import get_logger as _get_logger
    _log = _get_logger('module_2.disk_alert_manager')
except Exception:
    import logging
    _log = logging.getLogger('module_2.disk_alert_manager')


MODE_FREE_GB = "free_gb"
MODE_USED_GB = "used_gb"
MODE_PERCENT = "percent"

MODE_LABELS = {
    MODE_FREE_GB: "Còn trống <= (GB)",
    MODE_USED_GB: "Đã dùng >= (GB)",
    MODE_PERCENT: "Tỷ lệ sử dụng >= (%)",
}


def get_disk_alert_config_path() -> str:
    """Đường dẫn file JSON lưu cấu hình cảnh báo ổ cứng (an toàn cả chạy .py lẫn .exe frozen)."""
    if getattr(sys, "frozen", False):
        app_data = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        base_dir = os.path.join(app_data, "MBC_Vision_Inspector")
    else:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "System_Logs"))
    try:
        os.makedirs(base_dir, exist_ok=True)
    except Exception:
        pass
    return os.path.join(base_dir, "disk_alert_config.json")


_DRIVE_MODEL_CACHE: dict[str, str] = {}


def _get_windows_drive_model(mountpoint: str, refresh: bool = False) -> str:
    """
    Đọc trực tiếp tên Model ổ cứng vật lý cho phân vùng (C:\\, D:\\, ...) qua Win32 IOCTL_STORAGE_QUERY_PROPERTY.
    Siêu nhanh (~10ms), không mở cửa sổ console, không cần quyền Admin.
    """
    if sys.platform != "win32" or not mountpoint:
        return ""
    key = str(mountpoint).strip().rstrip("\\").upper()
    if not key:
        return ""
    if not refresh and key in _DRIVE_MODEL_CACHE:
        return _DRIVE_MODEL_CACHE[key]

    model = ""
    try:
        import ctypes.wintypes as wt
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateFileW.restype = wt.HANDLE
        kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID, wt.DWORD, wt.DWORD, wt.HANDLE]
        kernel32.DeviceIoControl.restype = wt.BOOL
        kernel32.DeviceIoControl.argtypes = [
            wt.HANDLE, wt.DWORD, wt.LPVOID, wt.DWORD,
            wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.LPVOID,
        ]
        kernel32.CloseHandle.argtypes = [wt.HANDLE]

        invalid_handle = ctypes.c_void_p(-1).value
        dev_path = f"\\\\.\\{key}"
        h = kernel32.CreateFileW(dev_path, 0, 1 | 2, None, 3, 0, None)
        if h != invalid_handle:
            try:
                # IOCTL_STORAGE_QUERY_PROPERTY (StorageDeviceProperty = 0, PropertyStandardQuery = 0)
                in_buf = struct.pack("<II4B", 0, 0, 0, 0, 0, 0)
                out_buf = ctypes.create_string_buffer(1024)
                br = wt.DWORD(0)
                ok = kernel32.DeviceIoControl(
                    h, 0x002D1400, in_buf, len(in_buf),
                    out_buf, len(out_buf), ctypes.byref(br), None,
                )
                if ok and br.value >= 36:
                    raw = out_buf.raw[:br.value]
                    vendor_off, product_off = struct.unpack_from("<II", raw, 12)

                    def _cstr(off: int) -> str:
                        if off <= 0 or off >= len(raw):
                            return ""
                        end = raw.find(b"\x00", off)
                        return raw[off:end if end != -1 else len(raw)].decode("ascii", errors="ignore").strip()

                    vendor = _cstr(vendor_off)
                    product = _cstr(product_off)
                    if vendor and product:
                        model = product if product.lower().startswith(vendor.lower()) else f"{vendor} {product}"
                    else:
                        model = product or vendor
            finally:
                kernel32.CloseHandle(h)
    except Exception:
        model = ""

    _DRIVE_MODEL_CACHE[key] = model
    return model


def list_system_volumes(refresh_models: bool = False) -> list:
    """Trả về danh sách các phân vùng ổ đĩa đang gắn kèm Model và thông số dung lượng thực tế (GB / %)."""
    volumes = []
    seen = set()
    if psutil is not None:
        try:
            for part in psutil.disk_partitions(all=False):
                mp = part.mountpoint or part.device
                if not mp or mp in seen:
                    continue
                if "cdrom" in (part.opts or "").lower():
                    continue
                try:
                    u = psutil.disk_usage(mp)
                except Exception:
                    continue
                if u.total <= 0:
                    continue
                seen.add(mp)
                volumes.append({
                    "drive": mp,
                    "device": part.device or mp,
                    "model": _get_windows_drive_model(mp, refresh=refresh_models),
                    "fstype": part.fstype or "",
                    "total_gb": round(u.total / (1024 ** 3), 2),
                    "used_gb": round(u.used / (1024 ** 3), 2),
                    "free_gb": round(u.free / (1024 ** 3), 2),
                    "percent": round(float(u.percent), 1),
                })
        except Exception:
            pass

    # Fallback nhẹ nếu psutil không khả dụng
    if not volumes:
        candidates = [f"{ch}:\\" for ch in "CDEFGHIJKLMNOPQRSTUVWXYZ"] if sys.platform == "win32" else ["/"]
        for mp in candidates:
            if not os.path.exists(mp):
                continue
            try:
                u = shutil.disk_usage(mp)
                if u.total <= 0:
                    continue
                pct = (u.used / u.total) * 100.0
                volumes.append({
                    "drive": mp,
                    "device": mp,
                    "model": _get_windows_drive_model(mp, refresh=refresh_models),
                    "fstype": "",
                    "total_gb": round(u.total / (1024 ** 3), 2),
                    "used_gb": round(u.used / (1024 ** 3), 2),
                    "free_gb": round(u.free / (1024 ** 3), 2),
                    "percent": round(pct, 1),
                })
            except Exception:
                continue
    return volumes


def default_disk_alert_config() -> dict:
    return {
        "enabled": True,
        "check_interval_sec": 30,
        "snooze_minutes": 15,
        "drives": {},
    }


def load_disk_alert_config() -> dict:
    """Đọc file JSON cấu hình cảnh báo ổ cứng (tự trả về mặc định an toàn nếu chưa có)."""
    cfg = default_disk_alert_config()
    path = get_disk_alert_config_path()
    if not os.path.exists(path):
        return cfg
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            cfg["enabled"] = bool(raw.get("enabled", True))
            cfg["check_interval_sec"] = max(5, min(3600, int(raw.get("check_interval_sec", 30))))
            cfg["snooze_minutes"] = max(0, min(1440, int(raw.get("snooze_minutes", 15))))
            drives = raw.get("drives", {})
            if isinstance(drives, dict):
                cfg["drives"] = drives
    except Exception as e:
        _log.debug("[DiskAlert] Không thể đọc cấu hình %s: %s", path, e)
    return cfg


def save_disk_alert_config(cfg: dict) -> bool:
    """Lưu cấu hình cảnh báo ổ cứng ra file JSON."""
    path = get_disk_alert_config_path()
    try:
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
        return True
    except Exception as e:
        _log.warning("[DiskAlert] Không thể lưu cấu hình %s: %s", path, e)
        return False


def evaluate_disk_alerts(cfg: dict, volumes: list = None) -> list:
    """
    Kiểm tra tất cả ổ đĩa đang được bật giám sát theo cấu hình `cfg`.
    Trả về danh sách các mục cảnh báo (list[dict]) đối với các ổ vượt ngưỡng.
    """
    if not isinstance(cfg, dict) or not cfg.get("enabled", True):
        return []
    drives_cfg = cfg.get("drives") or {}
    if not drives_cfg:
        return []

    vols = volumes if volumes is not None else list_system_volumes()
    vol_map = {str(v["drive"]).upper(): v for v in vols}
    alerts = []

    for drive_key, rule in drives_cfg.items():
        if not isinstance(rule, dict) or not rule.get("enabled", False):
            continue
        v = vol_map.get(str(drive_key).upper())
        if v is None:
            continue

        mode = str(rule.get("mode", MODE_PERCENT)).strip().lower()
        try:
            threshold = float(rule.get("threshold", 85.0))
        except (ValueError, TypeError):
            continue

        triggered = False
        reason = ""
        if mode == MODE_USED_GB:
            if v["used_gb"] >= threshold:
                triggered = True
                reason = f"Đã dùng {v['used_gb']:.1f} GB >= Ngưỡng {threshold:.1f} GB"
        elif mode == MODE_FREE_GB:
            if v["free_gb"] <= threshold:
                triggered = True
                reason = f"Còn trống {v['free_gb']:.1f} GB <= Ngưỡng tối thiểu {threshold:.1f} GB"
        else:  # MODE_PERCENT
            if v["percent"] >= threshold:
                triggered = True
                reason = f"Đã sử dụng {v['percent']:.1f}% >= Ngưỡng {threshold:.1f}%"

        if triggered:
            alerts.append({
                "drive": v["drive"],
                "model": str(v.get("model", "") or "").strip(),
                "label": str(rule.get("label", "") or "").strip(),
                "total_gb": v["total_gb"],
                "used_gb": v["used_gb"],
                "free_gb": v["free_gb"],
                "percent": v["percent"],
                "mode": mode,
                "threshold": threshold,
                "reason": reason,
            })

    return alerts


# ─────────────────────────────────────────────────────────────────────────────
# CỬA SỔ CẢNH BÁO NỔI ĐỘC LẬP (CHỈ HIỂN THỊ + NÚT "TẮT CẢNH BÁO")
# ─────────────────────────────────────────────────────────────────────────────

class DiskSpaceAlertWindow(QWidget):
    """
    Cửa sổ cảnh báo đầy ổ cứng hoàn toàn độc lập ngoài mọi tiến trình chính:
    - Non-modal, luôn nổi trên cùng, kéo thả di chuyển tự do.
    - Chỉ hiển thị thông tin ổ đĩa vượt ngưỡng và 1 nút duy nhất "Tắt cảnh báo".
    """

    dismissed = pyqtSignal()

    def __init__(self):
        super().__init__(None)
        self._drag_pos = None

        self.setWindowFlags(
            Qt.Window
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setWindowModality(Qt.NonModal)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(560)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        card = QFrame(self)
        card.setObjectName("diskAlertCard")
        card.setStyleSheet("""
            QFrame#diskAlertCard {
                background-color: #FFFFFF;
                border: 2px solid #EF4444;
                border-radius: 12px;
            }
            QLabel {
                background: transparent;
                font-family: 'Segoe UI', Arial, sans-serif;
            }
        """)

        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 8)
        shadow.setColor(QtGui.QColor(185, 28, 28, 85))
        card.setGraphicsEffect(shadow)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Thanh tiêu đề đỏ nổi bật
        header = QFrame(card)
        header.setStyleSheet("""
            QFrame {
                background-color: #DC2626;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
                border: none;
            }
        """)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 12, 18, 12)
        title_lbl = QLabel("⚠️  CẢNH BÁO DUNG LƯỢNG Ổ CỨNG SẮP ĐẦY", header)
        title_lbl.setStyleSheet("color: #FFFFFF; font-size: 11.5pt; font-weight: 700;")
        hl.addWidget(title_lbl)
        hl.addStretch()
        lay.addWidget(header)

        # Nội dung chính
        body = QWidget(card)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(18, 14, 18, 16)
        bl.setSpacing(10)

        desc = QLabel(
            "Một hoặc nhiều ổ đĩa đã vượt ngưỡng dung lượng cảnh báo. "
            "Vui lòng dọn dẹp dữ liệu ảnh cũ hoặc sao lưu để tránh đầy ổ cứng làm treo hệ thống.",
            body,
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #334155; font-size: 9.5pt;")
        bl.addWidget(desc)

        self._rows_container = QVBoxLayout()
        self._rows_container.setSpacing(8)
        bl.addLayout(self._rows_container)

        # Hàng nút duy nhất: "Tắt cảnh báo"
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 6, 0, 0)
        self._time_lbl = QLabel("", body)
        self._time_lbl.setStyleSheet("color: #64748B; font-size: 8.5pt;")
        foot.addWidget(self._time_lbl)
        foot.addStretch()

        self.btn_dismiss = QPushButton("Tắt cảnh báo", body)
        self.btn_dismiss.setCursor(Qt.PointingHandCursor)
        self.btn_dismiss.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                padding: 8px 20px;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
                font-weight: 700;
            }
            QPushButton:hover { background-color: #B91C1C; }
            QPushButton:pressed { background-color: #991B1B; }
        """)
        self.btn_dismiss.clicked.connect(self._on_dismiss_clicked)
        foot.addWidget(self.btn_dismiss)
        bl.addLayout(foot)

        lay.addWidget(body)
        outer.addWidget(card)

    def _clear_rows(self):
        while self._rows_container.count():
            item = self._rows_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def set_alerts(self, alerts: list, is_test: bool = False):
        self._clear_rows()
        for a in alerts:
            box = QFrame(self)
            box.setStyleSheet("""
                QFrame {
                    background-color: #FEF2F2;
                    border: 1px solid #FECACA;
                    border-left: 4px solid #EF4444;
                    border-radius: 6px;
                }
            """)
            vl = QVBoxLayout(box)
            vl.setContentsMargins(12, 8, 12, 8)
            vl.setSpacing(4)

            drive_title = f"Ổ đĩa {a['drive']}"
            if a.get("model"):
                drive_title += f" — {a['model']}"
            if a.get("label"):
                drive_title += f"  ({a['label']})"
            top_row = QHBoxLayout()
            l_name = QLabel(drive_title, box)
            l_name.setStyleSheet("color: #991B1B; font-size: 10pt; font-weight: 700;")
            l_stat = QLabel(
                f"Đã dùng: {a['used_gb']:.1f} / {a['total_gb']:.1f} GB  |  Còn trống: {a['free_gb']:.1f} GB ({a['percent']:.1f}%)",
                box,
            )
            l_stat.setStyleSheet("color: #475569; font-size: 9pt; font-weight: 600;")
            top_row.addWidget(l_name)
            top_row.addStretch()
            top_row.addWidget(l_stat)
            vl.addLayout(top_row)

            pbar = QProgressBar(box)
            pbar.setRange(0, 100)
            pbar.setValue(int(min(100, max(0, round(a["percent"])))))
            pbar.setTextVisible(False)
            pbar.setFixedHeight(8)
            pbar.setStyleSheet("""
                QProgressBar { background-color: #FEE2E2; border: none; border-radius: 4px; }
                QProgressBar::chunk { background-color: #DC2626; border-radius: 4px; }
            """)
            vl.addWidget(pbar)

            l_reason = QLabel(f"• {a['reason']}", box)
            l_reason.setStyleSheet("color: #B91C1C; font-size: 9pt; font-weight: 600;")
            vl.addWidget(l_reason)

            self._rows_container.addWidget(box)

        ts = time.strftime("%H:%M:%S %d/%m/%Y")
        self._time_lbl.setText(f"{'[Chế độ Test] ' if is_test else ''}Cập nhật lúc {ts}")
        self.adjustSize()
        self._center_on_screen()

    def _center_on_screen(self):
        app = QApplication.instance()
        if app is not None and app.primaryScreen() is not None:
            geo = app.primaryScreen().availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(max(geo.x() + 10, x), max(geo.y() + 10, y))

    def _on_dismiss_clicked(self):
        self.hide()
        self.dismissed.emit()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)


# ─────────────────────────────────────────────────────────────────────────────
# HỘP THOẠI CẤU HÌNH NÂNG CAO DUNG LƯỢNG Ổ CỨNG
# ─────────────────────────────────────────────────────────────────────────────

class DiskAlertConfigDialog(QDialog):
    """Giao diện cấu hình cảnh báo dung lượng cho từng ổ đĩa trên máy tính."""

    def __init__(self, parent=None, highlight_drive: str = None):
        super().__init__(parent)
        self.setWindowTitle("Cấu hình cảnh báo dung lượng ổ cứng")
        self.setMinimumSize(1020, 500)
        self.resize(1100, 540)
        self._volumes = list_system_volumes()
        self._cfg = load_disk_alert_config()
        self._row_controls = []  # [(drive, chk, combo_mode, spin_thr, edit_lbl, vol_dict)]

        self._apply_local_style()
        self._build_ui(highlight_drive=highlight_drive)

    def _apply_local_style(self):
        self.setStyleSheet("""
            QDialog {
                background-color: #F8FAFC;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 9.5pt;
                color: #0F172A;
            }
            QFrame#panelCard {
                background-color: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
            }
            QTableWidget {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                gridline-color: #E2E8F0;
            }
            QHeaderView::section {
                background-color: #F1F5F9;
                color: #334155;
                font-weight: 700;
                padding: 7px 8px;
                border: none;
                border-bottom: 1px solid #CBD5E1;
            }
            QPushButton {
                background-color: #FFFFFF;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 7px 14px;
                font-weight: 600;
                color: #1E293B;
            }
            QPushButton:hover { background-color: #F1F5F9; }
            QPushButton#primaryBtn {
                background-color: #0284C7;
                border: none;
                color: #FFFFFF;
            }
            QPushButton#primaryBtn:hover { background-color: #0369A1; }
            QPushButton#warnBtn {
                background-color: #FFF7ED;
                border: 1px solid #FDBA74;
                color: #C2410C;
            }
            QPushButton#warnBtn:hover { background-color: #FFEDD5; }
        """)

    def _build_ui(self, highlight_drive: str = None):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Header
        hdr = QLabel("⚙️ Cấu hình giám sát & cảnh báo đầy dung lượng ổ cứng")
        hdr.setStyleSheet("font-size: 13pt; font-weight: 700; color: #0F172A;")
        sub = QLabel(
            "Thiết định ngưỡng cảnh báo riêng cho từng ổ đĩa (VD: còn trống <= 200 GB ⇒ bật cảnh báo). "
            "Chức năng cảnh báo chạy hoàn toàn độc lập ngoài tiến trình xử lý chính của phần mềm Vision."
        )
        sub.setWordWrap(True)
        sub.setStyleSheet("color: #475569; font-size: 9pt;")
        root.addWidget(hdr)
        root.addWidget(sub)

        # Panel cấu hình chung
        opt_card = QFrame(self)
        opt_card.setObjectName("panelCard")
        ol = QHBoxLayout(opt_card)
        ol.setContentsMargins(14, 10, 14, 10)
        ol.setSpacing(18)

        self.chk_global = QCheckBox("Bật giám sát cảnh báo tự động")
        self.chk_global.setChecked(bool(self._cfg.get("enabled", True)))
        self.chk_global.setStyleSheet("font-weight: 700; color: #0F172A;")
        ol.addWidget(self.chk_global)

        ol.addWidget(QLabel("Chu kỳ kiểm tra:"))
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(5, 3600)
        self.spin_interval.setSuffix(" giây")
        self.spin_interval.setValue(int(self._cfg.get("check_interval_sec", 30)))
        ol.addWidget(self.spin_interval)

        ol.addWidget(QLabel("Nhắc lại sau khi Tắt cảnh báo:"))
        self.spin_snooze = QSpinBox()
        self.spin_snooze.setRange(0, 1440)
        self.spin_snooze.setSuffix(" phút")
        self.spin_snooze.setSpecialValueText("Không nhắc lại (0)")
        self.spin_snooze.setValue(int(self._cfg.get("snooze_minutes", 15)))
        ol.addWidget(self.spin_snooze)
        ol.addStretch()
        root.addWidget(opt_card)

        # Bảng cấu hình từng ổ đĩa
        self.table = QTableWidget(0, 7, self)
        self.table.setHorizontalHeaderLabels([
            "Giám sát",
            "Ổ đĩa / Tổng dung lượng",
            "Model",
            "Hiện trạng sử dụng",
            "Quy tắc cảnh báo",
            "Ngưỡng kích hoạt",
            "Ghi chú (VD: Ổ lưu ảnh)",
        ])
        self.table.verticalHeader().hide()
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(44)

        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)

        self._populate_table(highlight_drive=highlight_drive)
        root.addWidget(self.table, 1)

        # Thanh nút hành động dưới cùng
        btn_row = QHBoxLayout()
        # btn_test = QPushButton("🔔 Test hiển thị cảnh báo")
        # btn_test.setObjectName("warnBtn")
        # btn_test.clicked.connect(self._on_test_alert)
        # btn_row.addWidget(btn_test)

        btn_refresh = QPushButton("↻ Làm mới dung lượng")
        btn_refresh.clicked.connect(self._on_refresh_volumes)
        btn_row.addWidget(btn_refresh)

        btn_row.addStretch()

        btn_cancel = QPushButton("Đóng")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_save = QPushButton("💾 Lưu cấu hình")
        btn_save.setObjectName("primaryBtn")
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _populate_table(self, highlight_drive: str = None):
        self.table.setRowCount(0)
        self._row_controls.clear()
        saved_drives = self._cfg.get("drives", {})
        saved_map = {str(k).upper(): v for k, v in saved_drives.items() if isinstance(v, dict)}

        for v in self._volumes:
            r = self.table.rowCount()
            self.table.insertRow(r)
            drive = v["drive"]
            rule = saved_map.get(drive.upper(), {})

            # Cột 0: Checkbox bật/tắt giám sát ổ đĩa
            chk_wrap = QWidget()
            cl = QHBoxLayout(chk_wrap)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setAlignment(Qt.AlignCenter)
            chk = QCheckBox()
            chk.setChecked(bool(rule.get("enabled", False)))
            cl.addWidget(chk)
            self.table.setCellWidget(r, 0, chk_wrap)

            # Cột 1: Tên ổ + Tổng dung lượng
            it_drv = QTableWidgetItem(f"{drive}  ({v['total_gb']:.1f} GB)")
            f_bold = it_drv.font()
            f_bold.setBold(True)
            it_drv.setFont(f_bold)
            is_hi = bool(highlight_drive and str(highlight_drive).upper().startswith(drive[0].upper()))
            if is_hi:
                it_drv.setBackground(QtGui.QColor("#E0F2FE"))
            self.table.setItem(r, 1, it_drv)

            # Cột 2: Model (tên ổ cứng vật lý)
            model_txt = str(v.get("model") or "").strip() or "—"
            it_model = QTableWidgetItem(model_txt)
            it_model.setToolTip(model_txt)
            if is_hi:
                it_model.setBackground(QtGui.QColor("#E0F2FE"))
            self.table.setItem(r, 2, it_model)

            # Cột 3: Hiện trạng (đã dùng / còn trống / %)
            status_w = QWidget()
            sl = QVBoxLayout(status_w)
            sl.setContentsMargins(6, 4, 6, 4)
            sl.setSpacing(2)
            lbl_u = QLabel(f"Dùng: {v['used_gb']:.1f} GB | Trống: {v['free_gb']:.1f} GB ({v['percent']:.1f}%)")
            lbl_u.setStyleSheet("font-size: 8.5pt; color: #334155;")
            pb = QProgressBar()
            pb.setRange(0, 100)
            pb.setValue(int(min(100, round(v["percent"]))))
            pb.setTextVisible(False)
            pb.setFixedHeight(6)
            bar_col = "#DC2626" if v["percent"] >= 85 else ("#F59E0B" if v["percent"] >= 70 else "#0EA5E9")
            pb.setStyleSheet(
                f"QProgressBar {{ background:#E2E8F0; border:none; border-radius:3px; }}"
                f"QProgressBar::chunk {{ background:{bar_col}; border-radius:3px; }}"
            )
            sl.addWidget(lbl_u)
            sl.addWidget(pb)
            self.table.setCellWidget(r, 3, status_w)

            # Cột 4: Quy tắc cảnh báo (mặc định: Còn trống <= GB)
            cmb = QComboBox()
            for m_key, m_txt in MODE_LABELS.items():
                cmb.addItem(m_txt, m_key)
            saved_mode = str(rule.get("mode", MODE_FREE_GB)).lower()
            idx_m = cmb.findData(saved_mode)
            cmb.setCurrentIndex(idx_m if idx_m >= 0 else 0)
            self.table.setCellWidget(r, 4, cmb)

            # Cột 5: Giá trị ngưỡng
            spin = QDoubleSpinBox()
            spin.setDecimals(1)
            spin.setSingleStep(10.0)
            spin.setMinimumWidth(115)
            default_thr = rule.get("threshold")
            if default_thr is None:
                # Mặc định: Còn trống <= 200 GB (nếu phân vùng nhỏ <= 220 GB thì lấy 20% dung lượng ổ)
                if saved_mode == MODE_FREE_GB:
                    default_thr = 200.0 if v["total_gb"] > 220.0 else round(max(10.0, v["total_gb"] * 0.2), 1)
                elif saved_mode == MODE_USED_GB:
                    default_thr = round(v["total_gb"] * 0.8, 1)
                else:
                    default_thr = 85.0
            self._configure_spin_for_mode(spin, cmb.currentData(), v["total_gb"], float(default_thr))
            cmb.currentIndexChanged.connect(
                lambda _i, sp=spin, cb=cmb, tot=v["total_gb"]: self._on_mode_changed(sp, cb, tot)
            )
            self.table.setCellWidget(r, 5, spin)

            # Cột 6: Ghi chú
            edit = QLineEdit(str(rule.get("label", "") or ""))
            edit.setPlaceholderText("VD: Ổ lưu ảnh NG...")
            self.table.setCellWidget(r, 6, edit)

            self._row_controls.append((drive, chk, cmb, spin, edit, v))

    @staticmethod
    def _configure_spin_for_mode(spin: QDoubleSpinBox, mode: str, total_gb: float, val: float):
        if mode == MODE_PERCENT:
            spin.setRange(1.0, 99.9)
            spin.setSuffix(" %")
            spin.setSingleStep(1.0)
            spin.setValue(min(99.9, max(1.0, val)))
        else:
            max_gb = max(1.0, round(total_gb, 1))
            spin.setRange(0.5, max_gb)
            spin.setSuffix(" GB")
            spin.setSingleStep(10.0)
            spin.setValue(min(max_gb, max(0.5, val)))

    def _on_mode_changed(self, spin: QDoubleSpinBox, cmb: QComboBox, total_gb: float):
        mode = cmb.currentData()
        if mode == MODE_PERCENT:
            new_val = 85.0
        elif mode == MODE_FREE_GB:
            new_val = 200.0 if total_gb > 220.0 else round(max(10.0, total_gb * 0.2), 1)
        else:
            new_val = round(total_gb * 0.8, 1)
        self._configure_spin_for_mode(spin, mode, total_gb, new_val)

    def _collect_config(self) -> dict:
        drives = {}
        for drive, chk, cmb, spin, edit, _v in self._row_controls:
            drives[drive] = {
                "enabled": bool(chk.isChecked()),
                "mode": str(cmb.currentData()),
                "threshold": round(float(spin.value()), 2),
                "label": edit.text().strip(),
            }
        return {
            "enabled": bool(self.chk_global.isChecked()),
            "check_interval_sec": int(self.spin_interval.value()),
            "snooze_minutes": int(self.spin_snooze.value()),
            "drives": drives,
        }

    def _on_refresh_volumes(self):
        self._cfg = self._collect_config()
        self._volumes = list_system_volumes(refresh_models=True)
        self._populate_table()

    def _on_test_alert(self):
        cfg = self._collect_config()
        real_alerts = evaluate_disk_alerts(cfg, volumes=self._volumes)
        if real_alerts:
            get_disk_alert_monitor().show_alert_popup(real_alerts, is_test=True)
            return

        # Nếu chưa ổ nào vượt ngưỡng thật -> tạo mẫu xem trước từ ổ đầu tiên đang bật (hoặc ổ đầu tiên)
        sample_v = None
        sample_rule = None
        for drive, chk, cmb, spin, edit, v in self._row_controls:
            if chk.isChecked() or sample_v is None:
                sample_v = v
                sample_rule = (cmb.currentData(), float(spin.value()), edit.text().strip())
                if chk.isChecked():
                    break
        if sample_v is None:
            QMessageBox.information(self, "Thông báo", "Không tìm thấy ổ đĩa nào trên hệ thống để test.")
            return

        mode, thr, lbl = sample_rule
        if mode == MODE_USED_GB:
            reason = f"[Xem trước] Ví dụ khi đã dùng >= Ngưỡng {thr:.1f} GB (hiện dùng {sample_v['used_gb']:.1f} GB)"
        elif mode == MODE_FREE_GB:
            reason = f"[Xem trước] Ví dụ khi còn trống <= Ngưỡng {thr:.1f} GB (hiện trống {sample_v['free_gb']:.1f} GB)"
        else:
            reason = f"[Xem trước] Ví dụ khi đạt >= Ngưỡng {thr:.1f}% (hiện đạt {sample_v['percent']:.1f}%)"

        preview = [{
            "drive": sample_v["drive"],
            "model": str(sample_v.get("model", "") or "").strip(),
            "label": lbl,
            "total_gb": sample_v["total_gb"],
            "used_gb": sample_v["used_gb"],
            "free_gb": sample_v["free_gb"],
            "percent": sample_v["percent"],
            "mode": mode,
            "threshold": thr,
            "reason": reason,
        }]
        get_disk_alert_monitor().show_alert_popup(preview, is_test=True)

    def _on_save(self):
        cfg = self._collect_config()
        if not save_disk_alert_config(cfg):
            QMessageBox.warning(self, "Lỗi", "Không thể lưu file cấu hình cảnh báo ổ cứng!")
            return
        # Đồng bộ ngay vào dịch vụ giám sát đang chạy (reset snooze để kiểm tra ngay theo ngưỡng mới)
        mon = get_disk_alert_monitor()
        mon.reload_config(check_now=True)
        QMessageBox.information(
            self,
            "Đã lưu cấu hình",
            "Đã lưu cấu hình cảnh báo dung lượng ổ cứng thành công!\n"
            "Hệ thống sẽ tự động giám sát ngoài tiến trình chính theo chu kỳ đã chọn."
        )
        self.accept()


# ─────────────────────────────────────────────────────────────────────────────
# DỊCH VỤ GIÁM SÁT NỀN ĐỘC LẬP (SINGLETON — ZERO TÁC ĐỘNG ĐẾN TIẾN TRÌNH CHÍNH)
# ─────────────────────────────────────────────────────────────────────────────

class DiskSpaceMonitorService(QObject):
    """
    Dịch vụ giám sát dung lượng ổ cứng ngoài tiến trình chính:
    - Chạy kiểm tra bằng thread nền cực nhẹ theo chu kỳ cấu hình (mặc định 30s).
    - Phát tín hiệu QueuedConnection lên Main GUI Thread để hiện DiskSpaceAlertWindow.
    - Hỗ trợ nút "Tắt cảnh báo" (snooze theo phút hoặc tắt hẳn tới khi giải phóng ổ đĩa).
    """

    alerts_ready = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cfg = load_disk_alert_config()
        self._timer = None
        self._checking = False
        self._running = False
        self._alert_win = None
        self._snooze_until = 0.0
        self._dismissed_drives = set()
        self.alerts_ready.connect(self._on_alerts_ready, Qt.QueuedConnection)

    def start(self, check_immediately: bool = True):
        """Khởi động dịch vụ giám sát (chỉ chạy khi QApplication đã sẵn sàng)."""
        try:
            app = QApplication.instance()
            if app is None:
                return
            self._cfg = load_disk_alert_config()
            if self._timer is None:
                self._timer = QTimer(self)
                self._timer.timeout.connect(self.check_async)
            interval_ms = max(5000, int(self._cfg.get("check_interval_sec", 30)) * 1000)
            self._timer.stop()
            self._running = True
            if self._cfg.get("enabled", True):
                self._timer.start(interval_ms)
                if check_immediately:
                    self.check_async()
        except Exception as e:
            _log.debug("[DiskAlert] Không thể khởi động DiskSpaceMonitorService: %s", e)

    def stop(self):
        """Dừng giám sát và đóng cửa sổ cảnh báo (khi thoát ứng dụng chính)."""
        self._running = False
        try:
            if self._timer is not None:
                self._timer.stop()
        except Exception:
            pass
        try:
            if self._alert_win is not None:
                self._alert_win.close()
                self._alert_win = None
        except Exception:
            pass

    def reload_config(self, check_now: bool = True):
        """Nạp lại cấu hình sau khi người dùng vừa chỉnh sửa và lưu."""
        self._snooze_until = 0.0
        self._dismissed_drives.clear()
        self.start(check_immediately=check_now)

    def check_async(self):
        """Chạy đánh giá dung lượng trên luồng nền (tuyệt đối không chặn GUI hay PLC/Camera)."""
        if self._checking or not self._running:
            return
        cfg_snapshot = dict(self._cfg)
        if not cfg_snapshot.get("enabled", True):
            return
        self._checking = True

        def _worker():
            try:
                alerts = evaluate_disk_alerts(cfg_snapshot)
                self.alerts_ready.emit(alerts)
            except Exception:
                pass
            finally:
                self._checking = False

        threading.Thread(target=_worker, daemon=True).start()

    def _on_alerts_ready(self, alerts: list):
        """Chạy trên Main GUI Thread qua QueuedConnection."""
        try:
            if not alerts:
                # Tất cả ổ đã về dưới ngưỡng -> xóa trạng thái dismiss để lần đầy sau cảnh báo lại bình thường
                self._dismissed_drives.clear()
                self._snooze_until = 0.0
                if (
                    self._alert_win is not None
                    and self._alert_win.isVisible()
                    and not getattr(self, "_last_shown_is_test", False)
                ):
                    self._alert_win.hide()
                return

            curr_drives = {a["drive"].upper() for a in alerts}
            now = time.monotonic()
            snooze_min = int(self._cfg.get("snooze_minutes", 15))

            # Nếu người dùng đã bấm "Tắt cảnh báo":
            # - snooze_min == 0: không hiện lại cho các ổ đã tắt trừ khi có thêm ổ MỚI bị đầy
            # - snooze_min > 0 : tạm ẩn trong khoảng snooze_min phút (trừ khi phát sinh thêm ổ mới bị đầy)
            if self._dismissed_drives and curr_drives.issubset(self._dismissed_drives):
                if snooze_min == 0 or now < self._snooze_until:
                    return

            self.show_alert_popup(alerts, is_test=False)
        except Exception as e:
            _log.debug("[DiskAlert] _on_alerts_ready error: %s", e)

    def show_alert_popup(self, alerts: list, is_test: bool = False):
        """Hiển thị (hoặc cập nhật) cửa sổ cảnh báo nổi độc lập."""
        try:
            if not alerts:
                return
            if self._alert_win is None:
                self._alert_win = DiskSpaceAlertWindow()
                self._alert_win.dismissed.connect(self._on_alert_dismissed)
            self._last_shown_drives = {a["drive"].upper() for a in alerts}
            self._last_shown_is_test = bool(is_test)
            self._alert_win.set_alerts(alerts, is_test=is_test)
            self._alert_win.show()
            self._alert_win.raise_()
        except Exception as e:
            _log.debug("[DiskAlert] show_alert_popup error: %s", e)

    def _on_alert_dismissed(self):
        if getattr(self, "_last_shown_is_test", False):
            return
        self._dismissed_drives = set(getattr(self, "_last_shown_drives", set()))
        snooze_min = int(self._cfg.get("snooze_minutes", 15))
        self._snooze_until = time.monotonic() + (snooze_min * 60.0) if snooze_min > 0 else float("inf")


_global_disk_monitor: DiskSpaceMonitorService | None = None


def get_disk_alert_monitor() -> DiskSpaceMonitorService:
    global _global_disk_monitor
    if _global_disk_monitor is None:
        _global_disk_monitor = DiskSpaceMonitorService()
    return _global_disk_monitor


def open_disk_alert_config_dialog(parent=None, highlight_drive: str = None):
    """Mở hộp thoại cấu hình cảnh báo dung lượng ổ cứng."""
    dlg = DiskAlertConfigDialog(parent=parent, highlight_drive=highlight_drive)
    return dlg.exec_()
