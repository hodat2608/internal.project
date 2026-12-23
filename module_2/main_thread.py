from Administrator.user_db import ensure_admin_tables
import sys,os
import sys,os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import mysql.connector
from mysql.connector import Error
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QLineEdit, 
                             QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, 
                             QFrame, QComboBox, QScrollArea, QMessageBox, QSpinBox,
                             QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
                             QGroupBox)
from PyQt5 import QtCore, QtGui, QtWidgets
from module_1.main_thread import Pyuic5
from module_5.auto_init_ import Ui_MainWindow as Auto_Config
from module_5.mysql import MySQL_Core as MySQL_Core
from module_5.controler import PLC_Controler as PLC_Controler
from module_2.main_core import core
from PyQt5 import QtCore, QtWidgets
import os
from module_2.StyleSheet import *
from app_logger.app_logger import get_logger as _get_logger, open_log_window
_log = _get_logger('module_2.main_thread')
from Administrator.admin_config import open_admin_config
from Administrator.create_user import open_create_user
from Administrator.remove_user import open_remove_user
from Administrator.hardware_key import open_hardware_key
from Administrator.database.DataExport import Ui_DataExportDialog as DataExportDialog
from Administrator.database.DataImport import Ui_DataImportDialog as DataImportDialog
from Administrator.database.main_core import DataExport,DataImport
from Administrator.admin_config import AdminPasswordDialog
from Administrator.modify_ip_address_by_admin import MainWindow, QSS

import math
import random

from PyQt5.QtCore import QElapsedTimer, QRectF, Qt, QTimer
from PyQt5.QtGui import (QBrush, QColor, QConicalGradient, QFont,
                         QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient)
from PyQt5.QtWidgets import (QGraphicsDropShadowEffect, QGraphicsEllipseItem,
                             QGraphicsLineItem, QGraphicsPathItem,
                             QGraphicsRectItem, QGraphicsScene,
                             QGraphicsSimpleTextItem, QGraphicsView)

# # ----------------------------------------------------------------- bảng màu
# ACCENT = "#38BDF8"       # xanh sky - màu nhấn chính
# ACCENT_DARK = "#0284C7"
# MUTED = "#94A3B8"
# OK_COLOR = "#34D399"     # xanh lá - sản phẩm đạt
# WARN_COLOR = "#FBBF24"   # vàng - cảnh báo / NG
# BG_DEEP = "#020617"

# RADAR_R = 350            # bán kính vòng ngoài của radar
# SWEEP_SPEED = 72.0       # độ/giây (1 vòng = 5 giây)


# # ------------------------------------------------------------------ helpers
# def _c(hex_color, alpha=255):
#     col = QColor(hex_color)
#     col.setAlpha(alpha)
#     return col


# def _mix(h1, h2, k):
#     a, b = QColor(h1), QColor(h2)
#     return QColor(int(a.red() + (b.red() - a.red()) * k),
#                   int(a.green() + (b.green() - a.green()) * k),
#                   int(a.blue() + (b.blue() - a.blue()) * k))


# def _clamp01(v):
#     return max(0.0, min(1.0, v))


# def _ease_out(p):
#     return 1 - (1 - p) ** 3


# def _glow(color, blur):
#     fx = QGraphicsDropShadowEffect()
#     fx.setBlurRadius(blur)
#     fx.setColor(QColor(color))
#     fx.setOffset(0, 0)
#     return fx


# class HomeScreenMixin:
#     _default_instance = None

#     # ------------------------------------------------------------------ setup
#     def setup_home_screen(self, graphicsView=None):
#         if graphicsView is None:
#             if HomeScreenMixin._default_instance is None:
#                 HomeScreenMixin._default_instance = HomeScreenMixin()
#             return HomeScreenMixin._default_instance.setup_home_screen(self)

#         self.stop_home_animation()          # an toàn nếu gọi lại nhiều lần

#         scene = QGraphicsScene()
#         scene.setSceneRect(-1600, -1000, 3200, 2000)

#         graphicsView.setStyleSheet("""
#             QGraphicsView {
#                 background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
#                                             stop:0 #0F172A, stop:1 #020617);
#                 border: none;
#             }
#         """)
#         graphicsView.setRenderHints(QPainter.Antialiasing
#                                     | QPainter.TextAntialiasing
#                                     | QPainter.SmoothPixmapTransform)
#         graphicsView.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
#         graphicsView.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
#         graphicsView.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
#         graphicsView.setResizeAnchor(QGraphicsView.AnchorViewCenter)
#         graphicsView.setScene(scene)
#         graphicsView.centerOn(0, 0)
#         QTimer.singleShot(0, lambda: graphicsView.centerOn(0, 0))

#         self._build_background(scene)
#         self._build_radar(scene)
#         self._build_overlay(scene)
#         self._build_text_block(scene)

#         # ---- trạng thái animation
#         self.anim_angle = 0.0
#         self.glow_increasing = True          # giữ lại cho tương thích code cũ
#         self._clock = QElapsedTimer()
#         self._clock.start()
#         self._last_t = 0.0

#         self.anim_timer = QTimer(graphicsView)
#         self.anim_timer.timeout.connect(self.update_animation)
#         self.anim_timer.start(16)            # ~60 FPS (đổi 33 nếu máy yếu)

#     # ------------------------------------------------------------ nền + lưới
#     def _build_background(self, scene):
#         # Lưới kỹ thuật (blueprint) rất mờ
#         grid = QPainterPath()
#         step = 60
#         for x in range(-1500, 1501, step):
#             grid.moveTo(x, -1000)
#             grid.lineTo(x, 1000)
#         for y in range(-960, 961, step):
#             grid.moveTo(-1600, y)
#             grid.lineTo(1600, y)
#         grid_item = QGraphicsPathItem(grid)
#         pen = QPen(_c(ACCENT, 14))
#         pen.setWidth(1)
#         pen.setCosmetic(True)
#         grid_item.setPen(pen)
#         grid_item.setZValue(0)
#         scene.addItem(grid_item)

#         # Quầng sáng tâm
#         g = QRadialGradient(0, 0, 430)
#         g.setColorAt(0, _c(ACCENT_DARK, 75))
#         g.setColorAt(1, _c(ACCENT_DARK, 0))
#         halo = scene.addEllipse(-430, -430, 860, 860, QPen(Qt.NoPen), QBrush(g))
#         halo.setZValue(1)

#     # ------------------------------------------------------------------ radar
#     def _build_radar(self, scene):
#         R = RADAR_R

#         # Vòng trong (nét liền)
#         ring1 = QGraphicsEllipseItem(-200, -200, 400, 400)
#         pen1 = QPen(_c(ACCENT, 60))
#         pen1.setWidth(2)
#         ring1.setPen(pen1)
#         ring1.setZValue(2)
#         scene.addItem(ring1)

#         # Vòng ngoài (nét đứt, xoay ngược)
#         pen_dash = QPen(_c(ACCENT, 70))
#         pen_dash.setWidth(2)
#         pen_dash.setStyle(Qt.DashLine)
#         self.radar_circle = QGraphicsEllipseItem(-R, -R, 2 * R, 2 * R)
#         self.radar_circle.setPen(pen_dash)
#         self.radar_circle.setZValue(2)
#         scene.addItem(self.radar_circle)

#         # Vòng vạch chia (như thước đo), xoay chậm
#         ticks = QPainterPath()
#         for deg in range(0, 360, 3):
#             long_tick = deg % 15 == 0
#             r_out = 300
#             r_in = r_out - (14 if long_tick else 7)
#             a = math.radians(deg)
#             ticks.moveTo(r_in * math.cos(a), r_in * math.sin(a))
#             ticks.lineTo(r_out * math.cos(a), r_out * math.sin(a))
#         self.radar_ticks = QGraphicsPathItem(ticks)
#         pen_t = QPen(_c(ACCENT, 95))
#         pen_t.setWidth(2)
#         self.radar_ticks.setPen(pen_t)
#         self.radar_ticks.setZValue(2)
#         scene.addItem(self.radar_ticks)

#         # Vòng "ping" lan toả định kỳ
#         self.radar_ping = QGraphicsEllipseItem(-100, -100, 200, 200)
#         pen_p = QPen(_c(ACCENT, 255))
#         pen_p.setWidth(2)
#         pen_p.setCosmetic(True)
#         self.radar_ping.setPen(pen_p)
#         self.radar_ping.setZValue(2)
#         scene.addItem(self.radar_ping)

#         # Vệt quét mờ dần phía sau tia radar
#         wedge = QPainterPath()
#         wedge.moveTo(0, 0)
#         wedge.arcTo(QRectF(-R, -R, 2 * R, 2 * R), 90, 70)
#         wedge.closeSubpath()
#         cg = QConicalGradient(0, 0, 90)
#         cg.setColorAt(0.0, _c(ACCENT, 120))
#         cg.setColorAt(0.19, _c(ACCENT, 0))
#         cg.setColorAt(1.0, _c(ACCENT, 0))
#         self.radar_sweep = QGraphicsPathItem(wedge)
#         self.radar_sweep.setPen(QPen(Qt.NoPen))
#         self.radar_sweep.setBrush(QBrush(cg))
#         self.radar_sweep.setZValue(3)
#         scene.addItem(self.radar_sweep)

#         # Tia radar
#         self.radar_line = QGraphicsLineItem(0, 0, 0, -R)
#         pen_sweep = QPen(_c(ACCENT, 235))
#         pen_sweep.setWidth(2)
#         self.radar_line.setPen(pen_sweep)
#         self.radar_line.setGraphicsEffect(_glow(ACCENT, 14))
#         self.radar_line.setZValue(3)
#         scene.addItem(self.radar_line)

#         # Các điểm phát hiện (blip) - sáng lên khi tia quét đi qua
#         rnd = random.Random(7)
#         self.blips = []
#         for _ in range(14):
#             ang = rnd.uniform(0, 360)
#             rad = rnd.uniform(90, 330)
#             x = rad * math.sin(math.radians(ang))
#             y = -rad * math.cos(math.radians(ang))
#             col = rnd.choice([ACCENT, ACCENT, OK_COLOR, OK_COLOR, WARN_COLOR])
#             dot = scene.addEllipse(-4, -4, 8, 8, QPen(Qt.NoPen), QBrush(QColor(col)))
#             dot.setPos(x, y)
#             dot.setZValue(4)
#             dot.setOpacity(0.0)
#             halo = QGraphicsEllipseItem(-11, -11, 22, 22, dot)
#             halo.setPen(QPen(_c(col, 160), 1.5))
#             halo.setBrush(QBrush(Qt.NoBrush))
#             self.blips.append((ang, dot))

#     # ------------------------------------------------------- vignette + brackets
#     def _build_overlay(self, scene):
#         # Vignette: tối dần ra mép để tập trung vào trung tâm
#         vg = QRadialGradient(0, 0, 1100)
#         vg.setColorAt(0.0, _c(BG_DEEP, 0))
#         vg.setColorAt(0.45, _c(BG_DEEP, 0))
#         vg.setColorAt(1.0, _c(BG_DEEP, 235))
#         vignette = QGraphicsRectItem(-1600, -1000, 3200, 2000)
#         vignette.setPen(QPen(Qt.NoPen))
#         vignette.setBrush(QBrush(vg))
#         vignette.setZValue(5)
#         scene.addItem(vignette)

#     # ----------------------------------------------------------------- chữ
#     def _build_text_block(self, scene):
#         # --- tiêu đề chính
#         title = QGraphicsSimpleTextItem("MBC VISION INSPECTOR")
#         f1 = QFont("Segoe UI", 44, QFont.Bold)
#         f1.setLetterSpacing(QFont.AbsoluteSpacing, 6)
#         title.setFont(f1)
#         title.setBrush(QBrush(QColor(ACCENT)))
#         self.title_glow = _glow(ACCENT_DARK, 30)
#         title.setGraphicsEffect(self.title_glow)
#         tw = title.boundingRect().width()
#         th = title.boundingRect().height()
#         self._title_w = tw
#         self.title_item = title

#         # --- tagline
#         tag = QGraphicsSimpleTextItem("AI VISION FOR MANUFACTURING")
#         f2 = QFont("Segoe UI", 18, QFont.DemiBold)
#         f2.setLetterSpacing(QFont.AbsoluteSpacing, 8)
#         tag.setFont(f2)
#         tag.setBrush(QBrush(QColor(ACCENT)))
#         self.title_glow_2 = _glow(ACCENT_DARK, 18)
#         tag.setGraphicsEffect(self.title_glow_2)
#         tagw, tagh = tag.boundingRect().width(), tag.boundingRect().height()

#         # --- phụ đề
#         sub = QGraphicsSimpleTextItem("ADVANCED MACHINE VISION SYSTEM")
#         f3 = QFont("Segoe UI", 12)
#         f3.setLetterSpacing(QFont.AbsoluteSpacing, 10)
#         sub.setFont(f3)
#         sub.setBrush(QBrush(QColor(MUTED)))
#         subw, subh = sub.boundingRect().width(), sub.boundingRect().height()

#         # --- trạng thái hệ thống
#         status = QGraphicsSimpleTextItem("SYSTEM READY")
#         f4 = QFont("Segoe UI", 10, QFont.DemiBold)
#         f4.setLetterSpacing(QFont.AbsoluteSpacing, 4)
#         status.setFont(f4)
#         status.setBrush(QBrush(QColor(OK_COLOR)))
#         stw, sth = status.boundingRect().width(), status.boundingRect().height()

#         # --- xếp dọc theo chiều cao thật của từng dòng, rồi căn giữa cả khối
#         y = 0
#         title_y = y;  y += th + 8
#         div_y = y;    y += 2 + 18
#         tag_y = y;    y += tagh + 6
#         sub_y = y;    y += subh + 34
#         st_y = y;     y += sth
#         off = -y / 2

#         title.setPos(-tw / 2, title_y + off)
#         tag.setPos(-tagw / 2, tag_y + off)
#         sub.setPos(-subw / 2, sub_y + off)

#         # đường kẻ phân cách có gradient mờ hai đầu
#         lg = QLinearGradient(0, 0, tw, 0)
#         lg.setColorAt(0.0, _c(ACCENT, 0))
#         lg.setColorAt(0.5, _c(ACCENT, 255))
#         lg.setColorAt(1.0, _c(ACCENT, 0))
#         divider = QGraphicsRectItem(0, 0, tw, 2)
#         divider.setPen(QPen(Qt.NoPen))
#         divider.setBrush(QBrush(lg))
#         divider.setPos(-tw / 2, div_y + off)

#         # chấm sáng chạy dọc đường kẻ
#         self.div_dot = QGraphicsEllipseItem(-4, -4, 8, 8)
#         self.div_dot.setPen(QPen(Qt.NoPen))
#         self.div_dot.setBrush(QBrush(QColor("#E0F2FE")))
#         self.div_dot.setGraphicsEffect(_glow(ACCENT, 18))
#         self.div_dot.setPos(0, div_y + off + 1)

#         # trạng thái: chấm xanh nhấp nháy + chữ
#         total = 18 + stw
#         status.setPos(-total / 2 + 18, st_y + off)
#         self.status_dot = QGraphicsEllipseItem(-4, -4, 8, 8)
#         self.status_dot.setPen(QPen(Qt.NoPen))
#         self.status_dot.setBrush(QBrush(QColor(OK_COLOR)))
#         self.status_dot.setGraphicsEffect(_glow(OK_COLOR, 14))
#         self.status_dot.setPos(-total / 2 + 4, st_y + off + sth / 2)

#         for it in (title, divider, tag, sub, status,
#                    self.div_dot, self.status_dot):
#             it.setZValue(10)
#             scene.addItem(it)

#         # (item, y gốc, độ trễ xuất hiện) -> hiệu ứng fade-in + trượt lên lần lượt
#         self._intro_items = [
#             (title, title.y(), 0.0),
#             (divider, divider.y(), 0.45),
#             (tag, tag.y(), 0.7),
#             (sub, sub.y(), 1.0),
#             (status, status.y(), 1.35),
#         ]
#         self._status_delay = 1.35
#         self._div_delay = 0.45

#         # --- khung ngắm 4 góc (viewfinder)
#         left, right = -tw / 2 - 50, tw / 2 + 50
#         top, bottom = off - 34, off + y + 34
#         size = 30
#         pen_b = QPen(QColor(ACCENT))
#         pen_b.setWidth(3)
#         pen_b.setCapStyle(Qt.SquareCap)
#         pen_b.setJoinStyle(Qt.MiterJoin)
#         self._brackets = []
#         for (cx, cy, dx, dy) in ((left, top, 1, 1), (right, top, -1, 1),
#                                  (left, bottom, 1, -1), (right, bottom, -1, -1)):
#             p = QPainterPath()
#             p.moveTo(cx + dx * size, cy)
#             p.lineTo(cx, cy)
#             p.lineTo(cx, cy + dy * size)
#             br = QGraphicsPathItem(p)
#             br.setPen(pen_b)
#             br.setZValue(10)
#             br.setOpacity(0.0)
#             scene.addItem(br)
#             self._brackets.append(br)

#     # -------------------------------------------------------------- animation
#     def update_animation(self):
#         t = self._clock.elapsed() / 1000.0
#         dt = min(t - self._last_t, 0.1)
#         self._last_t = t

#         # ---- radar
#         self.anim_angle = (self.anim_angle + SWEEP_SPEED * dt) % 360
#         a = self.anim_angle
#         self.radar_line.setRotation(a)
#         self.radar_sweep.setRotation(a)
#         self.radar_circle.setRotation(-a * 0.5)
#         self.radar_ticks.setRotation(t * 4.0)

#         # vòng ping lan toả mỗi 3.2 giây
#         p = (t % 3.2) / 3.2
#         self.radar_ping.setScale(0.02 + p * 3.5)
#         self.radar_ping.setOpacity((1 - p) ** 1.5 * 0.55)

#         # blip: bật sáng khi tia quét đi qua rồi mờ dần
#         window = SWEEP_SPEED * dt * 1.5 + 1.0
#         for ang, dot in self.blips:
#             op = max(0.0, dot.opacity() - dt * 0.45)
#             if (a - ang) % 360 < window:
#                 op = 1.0
#             dot.setOpacity(op)

#         # ---- fade-in lần lượt khi mở màn hình
#         for item, base_y, delay in self._intro_items:
#             e = _ease_out(_clamp01((t - delay) / 0.9))
#             item.setOpacity(e)
#             item.setY(base_y + (1 - e) * 14)

#         # chấm chạy trên đường kẻ (mờ dần ở hai đầu)
#         e_div = _ease_out(_clamp01((t - self._div_delay) / 0.9))
#         s = math.sin(t * 0.9)
#         self.div_dot.setX(s * self._title_w * 0.5)
#         self.div_dot.setOpacity(e_div * (1 - abs(s) ** 3))

#         # chấm trạng thái nhấp nháy nhẹ
#         e_st = _ease_out(_clamp01((t - self._status_delay) / 0.9))
#         self.status_dot.setOpacity(e_st * (0.45 + 0.55 * (0.5 + 0.5 * math.sin(t * 3.0))))

#         # khung ngắm: hiện ra rồi "thở" nhẹ
#         e_br = _ease_out(_clamp01((t - 0.2) / 0.9))
#         pulse = 0.75 + 0.25 * math.sin(t * 2.0)
#         for br in self._brackets:
#             br.setOpacity(e_br * pulse)

#         # ---- ánh sáng "thở" quanh chữ
#         breathe = 0.5 + 0.5 * math.sin(t * 1.6)
#         self.title_glow.setBlurRadius(22 + 20 * breathe)
#         self.title_glow_2.setBlurRadius(12 + 10 * breathe)

#         # ---- hiệu ứng ánh sáng lướt qua tiêu đề (mỗi 6 giây)
#         self._update_title_shimmer(t)

#     def _update_title_shimmer(self, t):
#         left_c, right_c = "#E0F2FE", ACCENT
#         grad = QLinearGradient(0, 0, self._title_w, 0)
#         grad.setColorAt(0.0, _mix(left_c, right_c, 0.0))
#         grad.setColorAt(1.0, _mix(left_c, right_c, 1.0))

#         cycle = t % 6.0
#         if cycle < 3.0 and t > 1.0:
#             center = -0.2 + 1.4 * (cycle / 3.0)
#             width = 0.12
#             for pos, col in ((center - width, _mix(left_c, right_c, center - width)),
#                              (center, QColor("#FFFFFF")),
#                              (center + width, _mix(left_c, right_c, center + width))):
#                 if 0.0 < pos < 1.0:
#                     grad.setColorAt(pos, col)
#         self.title_item.setBrush(QBrush(grad))

#     # ------------------------------------------------------------ điều khiển
#     def stop_home_animation(self=None):
#         if self is None or not isinstance(self, HomeScreenMixin):
#             if HomeScreenMixin._default_instance is not None:
#                 return HomeScreenMixin._default_instance.stop_home_animation()
#             return
#         timer = getattr(self, "anim_timer", None)
#         if timer is not None:
#             timer.stop()

#     def start_home_animation(self=None):
#         if self is None or not isinstance(self, HomeScreenMixin):
#             if HomeScreenMixin._default_instance is not None:
#                 return HomeScreenMixin._default_instance.start_home_animation()
#             return
#         timer = getattr(self, "anim_timer", None)
#         if timer is not None and not timer.isActive():
#             self._last_t = self._clock.elapsed() / 1000.0
#             timer.start(16)


"""
Màn hình Home - MBC AI VISION INSPECTOR (phiên bản nhẹ).

- Toàn bộ nền, lưới, vòng ngắm, khung nhận diện, chữ tĩnh... được vẽ MỘT LẦN
  vào một QPixmap, sau đó chỉ hiển thị lại (gần như không tốn CPU).
- Chỉ có đồng hồ + ngày là cập nhật, mỗi giây đúng 1 lần (không dùng timer 60 FPS,
  không dùng QGraphicsEffect/blur).
- Giữ nguyên API cũ: setup_home_screen(), start_home_animation(),
  stop_home_animation(), update_animation().
"""
import math
from datetime import datetime

from PyQt5.QtCore import Qt, QTimer, QRectF, QPointF, QObject, QEvent
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage,
                         QLinearGradient, QPainter, QPen, QPixmap,
                         QRadialGradient)
from PyQt5.QtWidgets import (QGraphicsItem, QGraphicsPixmapItem,
                             QGraphicsScene, QGraphicsSimpleTextItem,
                             QGraphicsView)

# ----------------------------------------------------------------- bảng màu
BG_DEEP = "#050A16"      # nền sâu
BG_MID = "#0B1530"       # nền sáng hơn một chút (phía trên)
ACCENT = "#38BDF8"       # xanh cyan - màu nhấn chính
ACCENT_DARK = "#0369A1"
OK_COLOR = "#34D399"     # đạt
WARN_COLOR = "#FBBF24"   # lỗi / cảnh báo
TEXT = "#E8F1FB"
MUTED = "#7F93B2"

FONT = "Segoe UI"
SCENE_W, SCENE_H = 3200, 2000

_WEEKDAYS = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm",
             "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]


def _c(hex_color, alpha=255):
    col = QColor(hex_color)
    col.setAlpha(int(alpha))
    return col


class _VisibilityFilter(QObject):
    """Tự dừng đồng hồ khi graphicsView bị ẩn, chạy lại khi hiện."""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t == QEvent.Hide:
            self.owner.stop_home_animation()
        elif t == QEvent.Show:
            self.owner.start_home_animation()
        return False


class HomeScreenMixin:
    _default_instance = None

    # ------------------------------------------------------------------ setup
    def setup_home_screen(self, graphicsView=None):
        if graphicsView is None:
            if HomeScreenMixin._default_instance is None:
                HomeScreenMixin._default_instance = HomeScreenMixin()
            return HomeScreenMixin._default_instance.setup_home_screen(self)

        self.stop_home_animation()          # an toàn nếu gọi lại nhiều lần

        scene = QGraphicsScene()
        scene.setSceneRect(-SCENE_W / 2, -SCENE_H / 2, SCENE_W, SCENE_H)
        scene.setItemIndexMethod(QGraphicsScene.NoIndex)   # ít item, khỏi index

        graphicsView.setStyleSheet(
            "QGraphicsView { background: %s; border: none; }" % BG_DEEP)
        graphicsView.setRenderHints(QPainter.Antialiasing
                                    | QPainter.TextAntialiasing
                                    | QPainter.SmoothPixmapTransform)
        graphicsView.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        graphicsView.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # chỉ vẽ lại vùng thay đổi (ô đồng hồ) thay vì cả màn hình
        graphicsView.setViewportUpdateMode(QGraphicsView.MinimalViewportUpdate)
        graphicsView.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        graphicsView.setScene(scene)
        graphicsView.centerOn(0, 0)
        QTimer.singleShot(0, lambda: graphicsView.centerOn(0, 0))

        self._build_scene(scene)

        # ---- đồng hồ: 1 lần / giây
        self._last_hm = None
        self._last_date = None
        self.anim_timer = QTimer(graphicsView)
        self.anim_timer.setSingleShot(True)
        self.anim_timer.timeout.connect(self.update_clock)

        # chỉ chạy khi màn hình Home đang hiển thị (ẩn -> dừng, hiện -> chạy lại)
        self._vis_filter = _VisibilityFilter(self, graphicsView)
        graphicsView.installEventFilter(self._vis_filter)

        self.update_clock()
        if not graphicsView.isVisible():
            self.anim_timer.stop()      # chưa hiển thị thì chưa cần chạy

    # ------------------------------------------------------------ dựng scene
    def _build_scene(self, scene):
        # ---------- 1. tạo các item chữ trước để biết kích thước thật
        title = QGraphicsSimpleTextItem("MBC AI VISION INSPECTOR")
        f = QFont(FONT, 44, QFont.Bold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 6)
        title.setFont(f)
        tg = QLinearGradient(0, 0, 0, title.boundingRect().height())
        tg.setColorAt(0.0, QColor("#FFFFFF"))
        tg.setColorAt(1.0, QColor("#BFE6FB"))
        title.setBrush(QBrush(tg))
        tw, th = title.boundingRect().width(), title.boundingRect().height()

        tag = QGraphicsSimpleTextItem("AI vision for manufacturing")
        f = QFont(FONT, 17, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 5)
        tag.setFont(f)
        tag.setBrush(QBrush(QColor(ACCENT)))
        tagw, tagh = tag.boundingRect().width(), tag.boundingRect().height()

        status = QGraphicsSimpleTextItem("System ready")
        f = QFont(FONT, 10, QFont.DemiBold)
        f.setLetterSpacing(QFont.AbsoluteSpacing, 2)
        status.setFont(f)
        status.setBrush(QBrush(QColor(OK_COLOR)))
        stw, sth = status.boundingRect().width(), status.boundingRect().height()

        # đồng hồ: HH:MM lớn + SS nhỏ cùng đường cơ sở
        f_hm = QFont(FONT, 76, QFont.Light)
        f_ss = QFont(FONT, 28, QFont.Light)
        fm_hm, fm_ss = QFontMetricsF(f_hm), QFontMetricsF(f_ss)
        hm_w = fm_hm.horizontalAdvance("00:00")
        ss_w = fm_ss.horizontalAdvance("00")
        gap = 12
        clock_w = hm_w + gap + ss_w
        clock_h = fm_hm.height()

        self.clock_hm = QGraphicsSimpleTextItem("00:00")
        self.clock_hm.setFont(f_hm)
        self.clock_hm.setBrush(QBrush(QColor(TEXT)))
        self.clock_ss = QGraphicsSimpleTextItem("00")
        self.clock_ss.setFont(f_ss)
        self.clock_ss.setBrush(QBrush(QColor(ACCENT)))

        self.clock_date = QGraphicsSimpleTextItem("")
        f_d = QFont(FONT, 16)
        f_d.setLetterSpacing(QFont.AbsoluteSpacing, 1.5)
        self.clock_date.setFont(f_d)
        self.clock_date.setBrush(QBrush(QColor(MUTED)))
        dateh = QFontMetricsF(f_d).height()

        # ---------- 2. xếp dọc, căn giữa cả khối quanh (0, 0)
        y = 0.0
        title_y = y;  y += th + 10
        div_y = y;    y += 2 + 18
        tag_y = y;    y += tagh + 54
        clock_y = y;  y += clock_h
        date_y = y;   y += dateh + 46
        st_y = y;     y += sth
        off = -y / 2

        title.setPos(-tw / 2, title_y + off)
        tag.setPos(-tagw / 2, tag_y + off)
        self._clock_left = -clock_w / 2
        self.clock_hm.setPos(self._clock_left, clock_y + off)
        # SS nằm trên cùng đường cơ sở với HH:MM
        self.clock_ss.setPos(self._clock_left + hm_w + gap,
                             clock_y + off + fm_hm.ascent() - fm_ss.ascent())
        self._date_y = date_y + off
        self.clock_date.setPos(0, self._date_y)
        total = 18 + stw
        status.setPos(-total / 2 + 18, st_y + off)

        geo = {
            "tw": tw, "div_y": div_y + off,
            "status_dot": QPointF(-total / 2 + 4, st_y + off + sth / 2),
            "box": QRectF(-tw / 2 - 64, off - 44, tw + 128, y + 88),
        }

        # ---------- 3. vẽ toàn bộ phần tĩnh vào 1 pixmap
        bg = QGraphicsPixmapItem(self._render_static(geo))
        bg.setPos(-SCENE_W / 2, -SCENE_H / 2)
        bg.setZValue(0)
        scene.addItem(bg)

        for it in (title, tag, status):
            it.setZValue(10)
            it.setCacheMode(QGraphicsItem.DeviceCoordinateCache)
            scene.addItem(it)
        for it in (self.clock_hm, self.clock_ss, self.clock_date):
            it.setZValue(10)
            scene.addItem(it)

    # --------------------------------------------------- vẽ nền tĩnh (1 lần)
    def _render_static(self, geo):
        img = QImage(SCENE_W, SCENE_H, QImage.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)

        # nền chuyển sắc dọc
        g = QLinearGradient(0, 0, 0, SCENE_H)
        g.setColorAt(0.0, QColor(BG_MID))
        g.setColorAt(1.0, QColor(BG_DEEP))
        p.fillRect(0, 0, SCENE_W, SCENE_H, QBrush(g))

        p.translate(SCENE_W / 2, SCENE_H / 2)       # gốc toạ độ = tâm scene

        self._paint_dot_grid(p)
        self._paint_glow(p)
        self._paint_reticle(p)
        self._paint_detections(p)

        # vignette: tối dần ra mép
        vg = QRadialGradient(0, 0, 1250)
        vg.setColorAt(0.0, _c(BG_DEEP, 0))
        vg.setColorAt(0.5, _c(BG_DEEP, 0))
        vg.setColorAt(1.0, _c(BG_DEEP, 240))
        p.fillRect(-SCENE_W // 2, -SCENE_H // 2, SCENE_W, SCENE_H, QBrush(vg))

        self._paint_frame(p, geo)
        p.end()
        return QPixmap.fromImage(img)

    @staticmethod
    def _paint_dot_grid(p):
        pen = QPen(_c(ACCENT, 34))
        pen.setWidth(2)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        step = 40
        for x in range(-1600, 1601, step):
            for y in range(-1000, 1001, step):
                p.drawPoint(x, y)

    @staticmethod
    def _paint_glow(p):
        # quầng sáng lớn phía trên tâm, tạo chiều sâu
        g = QRadialGradient(0, -140, 900)
        g.setColorAt(0.0, _c(ACCENT_DARK, 105))
        g.setColorAt(0.55, _c(ACCENT_DARK, 32))
        g.setColorAt(1.0, _c(ACCENT_DARK, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(0, -140), 900, 900)

    @staticmethod
    def _paint_reticle(p):
        """Vòng ngắm đo lường: vòng mảnh + thước chia vạch + vài cung nhấn."""
        p.setBrush(Qt.NoBrush)

        pen = QPen(_c(ACCENT, 38))
        pen.setWidth(1)
        p.setPen(pen)
        p.drawEllipse(QPointF(0, 0), 430, 430)

        pen = QPen(_c(ACCENT, 26))
        pen.setWidth(1)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.drawEllipse(QPointF(0, 0), 610, 610)

        # thước chia vạch
        pen = QPen(_c(ACCENT, 70))
        pen.setWidth(1)
        p.setPen(pen)
        r0 = 470
        for deg in range(0, 360, 2):
            major = deg % 10 == 0
            r1 = r0 + (16 if major else 7)
            a = math.radians(deg)
            p.drawLine(QPointF(r0 * math.cos(a), r0 * math.sin(a)),
                       QPointF(r1 * math.cos(a), r1 * math.sin(a)))

        # các cung nhấn sáng hơn
        pen = QPen(_c(ACCENT, 150))
        pen.setWidth(3)
        pen.setCapStyle(Qt.FlatCap)
        p.setPen(pen)
        rect = QRectF(-430, -430, 860, 860)
        for start, span in ((18, 46), (132, 24), (224, 58), (318, 22)):
            p.drawArc(rect, int(start * 16), int(span * 16))

    @staticmethod
    def _paint_detections(p):
        """Khung nhận diện kiểu YOLO rải ở hai bên, rất mờ - gợi đúng sản phẩm."""
        boxes = [
            (-800, -330, 150, 110, "scratch", 0.96, WARN_COLOR),
            (-820, 230, 120, 96, "ok", 0.99, OK_COLOR),
            (-930, -30, 92, 92, "ok", 0.98, OK_COLOR),
            (690, -300, 140, 104, "crack", 0.94, WARN_COLOR),
            (770, 230, 112, 112, "ok", 0.99, OK_COLOR),
            (930, 10, 96, 80, "ok", 0.97, OK_COLOR),
        ]
        font = QFont(FONT, 9, QFont.DemiBold)
        fm = QFontMetricsF(font)
        p.setFont(font)
        for x, y, w, h, label, score, col in boxes:
            r = QRectF(x, y, w, h)
            pen = QPen(_c(col, 55))
            pen.setWidth(1)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)

            # 4 góc đậm
            pen = QPen(_c(col, 190))
            pen.setWidth(2)
            pen.setCapStyle(Qt.SquareCap)
            p.setPen(pen)
            s = min(w, h) * 0.26
            for cx, cy, dx, dy in ((r.left(), r.top(), 1, 1),
                                   (r.right(), r.top(), -1, 1),
                                   (r.left(), r.bottom(), 1, -1),
                                   (r.right(), r.bottom(), -1, -1)):
                p.drawLine(QPointF(cx, cy), QPointF(cx + dx * s, cy))
                p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * s))

            # nhãn
            text = "%s %.2f" % (label, score)
            tw = fm.horizontalAdvance(text) + 14
            chip = QRectF(r.left(), r.top() - 20, tw, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(_c(col, 50)))
            p.drawRect(chip)
            p.setPen(QPen(_c(col, 230)))
            p.drawText(chip, Qt.AlignCenter, text)

    @staticmethod
    def _paint_frame(p, geo):
        """Đường kẻ dưới tiêu đề, khung ngắm 4 góc quanh khối chữ, chấm trạng thái."""
        tw = geo["tw"]

        # đường kẻ mờ hai đầu
        lg = QLinearGradient(-tw / 2, 0, tw / 2, 0)
        lg.setColorAt(0.0, _c(ACCENT, 0))
        lg.setColorAt(0.5, _c(ACCENT, 255))
        lg.setColorAt(1.0, _c(ACCENT, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(lg))
        p.drawRect(QRectF(-tw / 2, geo["div_y"], tw, 2))

        # khung ngắm 4 góc
        box = geo["box"]
        pen = QPen(_c(ACCENT, 215))
        pen.setWidth(3)
        pen.setCapStyle(Qt.SquareCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        s = 30
        for cx, cy, dx, dy in ((box.left(), box.top(), 1, 1),
                               (box.right(), box.top(), -1, 1),
                               (box.left(), box.bottom(), 1, -1),
                               (box.right(), box.bottom(), -1, -1)):
            p.drawLine(QPointF(cx, cy), QPointF(cx + dx * s, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * s))

        # chấm trạng thái + quầng sáng vẽ sẵn (không dùng blur động)
        c = geo["status_dot"]
        hg = QRadialGradient(c, 14)
        hg.setColorAt(0.0, _c(OK_COLOR, 150))
        hg.setColorAt(1.0, _c(OK_COLOR, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(hg))
        p.drawEllipse(c, 14, 14)
        p.setBrush(QBrush(QColor(OK_COLOR)))
        p.drawEllipse(c, 4, 4)

    # --------------------------------------------------------------- đồng hồ
    def update_clock(self):
        now = datetime.now()
        hm = now.strftime("%H:%M")
        if hm != self._last_hm:
            self.clock_hm.setText(hm)
            self._last_hm = hm
        self.clock_ss.setText(now.strftime("%S"))

        date_str = "%s, %d tháng %d, %d" % (_WEEKDAYS[now.weekday()],
                                           now.day, now.month, now.year)
        if date_str != self._last_date:
            self.clock_date.setText(date_str)
            self.clock_date.setPos(-self.clock_date.boundingRect().width() / 2,
                                   self._date_y)
            self._last_date = date_str

        # hẹn lần cập nhật kế tiếp đúng vào đầu giây sau (không bị trôi)
        delay = 1000 - now.microsecond // 1000 + 15
        self.anim_timer.start(delay)

    # giữ tên cũ để code gọi cũ vẫn chạy
    update_animation = update_clock

    # ------------------------------------------------------------ điều khiển
    def stop_home_animation(self=None):
        if self is None or not isinstance(self, HomeScreenMixin):
            if HomeScreenMixin._default_instance is not None:
                return HomeScreenMixin._default_instance.stop_home_animation()
            return
        timer = getattr(self, "anim_timer", None)
        if timer is not None:
            timer.stop()

    def start_home_animation(self=None):
        if self is None or not isinstance(self, HomeScreenMixin):
            if HomeScreenMixin._default_instance is not None:
                return HomeScreenMixin._default_instance.start_home_animation()
            return
        timer = getattr(self, "anim_timer", None)
        if timer is not None and not timer.isActive():
            self.update_clock()


class main_thread(HomeScreenMixin):
    def __init__(self,ui,main_core_connection,main_core):
        self.ui = ui
        self.main_core_connection = main_core_connection
        self.main_core = main_core
        self.ui.pyuic5_window = Pyuic5(self.ui,self.main_core_connection,self.main_core)

    def open_pyuic5(self):
        if not self.main_core.mode_init:
            try:
                self.ui.pyuic5_window.core.update_menu()
            except Exception as e:
                _log.warning("[open_pyuic5] Could not refresh Device Manager menu: %s", e)
        self.ui.pyuic5_window.MainWindow.show()

    def init_Pyuic5(self):
        if not self.main_core.mode_init:
            self.ui.pyuic5_window.core.update_menu()


    def _open_data_export(self):
        from Administrator.user_db import ensure_admin_tables
        ensure_admin_tables(self.main_core_connection)
        auth = AdminPasswordDialog(None)
        if auth.exec_() == QDialog.Accepted and auth.authenticated:
            self.sub_DataExportDialog = QtWidgets.QDialog()
            self.ui_sub_1 = DataExportDialog()
            self.ui_sub_1.setupUi(self.sub_DataExportDialog)
            self.sub_DataExportDialog.show()

            self.data_export_core = DataExport(self.main_core.connection, self.ui_sub_1)
            self.data_export_core.query_all_table()

            self.ui_sub_1.treeSchemas.itemClicked.connect(self.data_export_core.on_schema_clicked)
            self.ui_sub_1.btnSelectViews.clicked.connect(self.data_export_core.select_view)
            self.ui_sub_1.btnRefresh.clicked.connect(self.data_export_core.query_all_table)
            self.ui_sub_1.btnSelectTables.clicked.connect(self.data_export_core.select_tables)
            self.ui_sub_1.btnUnselectAll.clicked.connect(self.data_export_core.unselect_all)
            self.ui_sub_1.btnBrowseProjectFolder.clicked.connect(self.data_export_core.browser_folder_export_data)
            self.ui_sub_1.btnStartExport.clicked.connect(self.data_export_core.export_data)
            self.ui_sub_1.btnCloseProgress.clicked.connect(self.data_export_core.close_window)
    
    def _open_data_import(self):
        from Administrator.user_db import ensure_admin_tables
        ensure_admin_tables(self.main_core_connection)
        auth = AdminPasswordDialog(None)
        if auth.exec_() == QDialog.Accepted and auth.authenticated:
            self.sub_DataImportDialog = QtWidgets.QDialog()
            self.ui_sub_2 = DataImportDialog()
            self.ui_sub_2.setupUi(self.sub_DataImportDialog)
            self.sub_DataImportDialog.show()
            self.data_import_core = DataImport(
                self.main_core.connection,
                self.ui_sub_2,
                on_import_success=self._on_data_import_success,
            )
            query_all_table = self.data_import_core.query_all_table()
            self.ui_sub_2.btnBrowseProjectFolder.clicked.connect(self.data_import_core.browser_folder_import_data)
            self.ui_sub_2.treeSchemas.itemClicked.connect(self.data_import_core.on_schema_clicked)
            self.ui_sub_2.btnLoadFolderContents.clicked.connect(self.data_import_core.load_folder_contents) 
            self.ui_sub_2.btnSelectViews.clicked.connect(self.data_import_core.select_view)
            self.ui_sub_2.btnSelectTables.clicked.connect(self.data_import_core.select_tables)
            self.ui_sub_2.btnUnselectAll.clicked.connect(self.data_import_core.unselect_all)
            self.ui_sub_2.btnStartImport.clicked.connect(self.data_import_core.import_data)
            self.ui_sub_2.btnCloseProgress.clicked.connect(self.data_import_core.close_window)

    def _detect_imported_login_mode(self) -> int:
        """
        Đọc chế độ đăng nhập (0 = Manual, 1 = Auto) từ bảng `DATA_AUTO_LOGIN`.`INFOR` sau khi Import ZIP.
        Luôn bọc khóa an toàn `_db_lock` để tránh xung đột với các luồng nền MySQL.
        """
        conn = getattr(self.main_core, 'connection', None)
        if not conn:
            return int(getattr(self.main_core, 'mode_init', 0))
        try:
            from module_3.task_calculator_db import _db_lock, ensure_connection_alive
            with _db_lock:
                ensure_connection_alive(conn)
                try:
                    conn.commit()
                except Exception:
                    pass
                cur = conn.cursor()
                try:
                    cur.execute("SELECT manual, automatic FROM `DATA_AUTO_LOGIN`.`INFOR` LIMIT 1")
                    row = cur.fetchone()
                finally:
                    try:
                        cur.close()
                    except Exception:
                        pass
                if row is not None:
                    manual = bool(row[0])
                    automatic = bool(row[1])
                    return 0 if (manual and not automatic) else 1
        except Exception as e:
            _log.warning("[_detect_imported_login_mode] Không đọc được DATA_AUTO_LOGIN.INFOR: %s", e)
        return int(getattr(self.main_core, 'mode_init', 0))

    def _auto_restart_after_import(self):
        """Khởi động lại sạch sẽ tiến trình ứng dụng sau khi Import CSDL chế độ Auto."""
        import subprocess
        try:
            app_inst = QtWidgets.QApplication.instance()
            if app_inst:
                app_inst.setProperty("is_restarting", True)
                app_inst.setProperty("is_exiting", True)
            if hasattr(self, 'main_core') and self.main_core:
                try:
                    if self.main_core.connection:
                        self.main_core.connection.commit()
                except Exception:
                    pass
                try:
                    self.main_core.stop_monitoring()
                except Exception as e:
                    _log.warning("[_auto_restart_after_import] stop_monitoring warning: %s", e)
            try:
                for widget in QtWidgets.QApplication.topLevelWidgets():
                    widget.hide()
            except Exception:
                pass

            cmd = [sys.executable] + (sys.argv[1:] if getattr(sys, 'frozen', False) else sys.argv)
            _log.info("[_auto_restart_after_import] Restarting application: %s", cmd)
            subprocess.Popen(cmd)
            os._exit(0)
        except Exception as e:
            _log.error("[_auto_restart_after_import] Lỗi khởi động lại ứng dụng: %s", e)
            QMessageBox.critical(
                None, "Lỗi khởi động lại",
                f"Import đã thành công nhưng không thể tự khởi động lại ứng dụng:\n{e}\n\nVui lòng tắt và mở lại phần mềm."
            )

    def _on_data_import_success(self, imported_dbs=None):
        """
        Xử lý hậu kỳ sau khi Import file .zip vào MySQL thành công:
        - Nếu CSDL vừa import ở chế độ Manual (mode_init == 0):
            Hot-Reload trực tiếp (đồng bộ mode_init=0, làm mới menu Operator -> Device Manager ngay lập tức,
            KHÔNG cần khởi động lại phần mềm).
        - Nếu CSDL vừa import ở chế độ Auto (mode_init == 1):
            Tự động khởi động lại ứng dụng sạch sẽ (Auto-Restart) để nạp PLC/Watchdog/Weights và tự động mở
            thẳng vào các tab Line Code đã cấu hình trong CSDL vừa import.
        """
        new_mode = self._detect_imported_login_mode()

        if new_mode == 0:
            # --- CHẾ ĐỘ MANUAL: HOT-RELOAD NGAY LẬP TỨC, KHÔNG TẮT APP ---
            try:
                prev_mode = int(getattr(self.main_core, 'mode_init', 0))
                self.main_core.mode_init = 0
                # Nếu trước đó app đang chạy phiên Auto -> đóng gọn cửa sổ Auto cũ để tránh chiếm camera/PLC ngầm
                if prev_mode == 1 and hasattr(self.main_core, 'pyuic6_instance') and self.main_core.pyuic6_instance:
                    try:
                        self.main_core.pyuic6_instance.Close_window()
                        self.main_core.pyuic6_instance = None
                    except Exception as e_cls:
                        _log.warning("[_on_data_import_success] Không thể đóng phiên Auto cũ: %s", e_cls)
                if hasattr(self.main_core, 'dict_list_line') and isinstance(self.main_core.dict_list_line, dict):
                    self.main_core.dict_list_line.clear()

                # Làm mới ngay menu Operator -> Device Manager (module_1.main_core.core.update_menu)
                if hasattr(self.ui, 'pyuic5_window') and hasattr(self.ui.pyuic5_window, 'core'):
                    self.ui.pyuic5_window.core.update_menu()
            except Exception as e:
                _log.error("[_on_data_import_success] Lỗi Hot-Reload chế độ Manual: %s", e)

            QMessageBox.information(
                None,
                "Thành công (Manual Mode)",
                "Quá trình Import CSDL và Model Weights đã hoàn tất!\n\n"
                "CSDL vừa import đang ở chế độ Manual — danh sách trong\n"
                "Operator -> Device Manager đã được cập nhật ngay lập tức,\n"
                "bạn có thể sử dụng luôn mà không cần khởi động lại phần mềm."
            )
            try:
                if hasattr(self, 'sub_DataImportDialog') and self.sub_DataImportDialog:
                    self.sub_DataImportDialog.close()
            except Exception:
                pass
        else:
            # --- CHẾ ĐỘ AUTO: TỰ ĐỘNG KHỞI ĐỘNG LẠI SẠCH SẼ ĐỂ VÀO THẲNG LINE CODE ---
            QMessageBox.information(
                None,
                "Thành công (Auto Mode)",
                "Quá trình Import CSDL và Model Weights đã hoàn tất!\n\n"
                "CSDL vừa import đang ở chế độ Auto — phần mềm sẽ tự động\n"
                "khởi động lại ngay để nạp cấu hình và tự mở các tab Line Code."
            )
            try:
                if hasattr(self, 'sub_DataImportDialog') and self.sub_DataImportDialog:
                    self.sub_DataImportDialog.close()
            except Exception:
                pass
            self._auto_restart_after_import()
            
    def auto_mysql(self):
        self.sub = QtWidgets.QMainWindow()
        self.ui_sub = Auto_Config()
        self.ui_sub.setupUi(self.sub)
        self.core = MySQL_Core(self.ui_sub,self.main_core)
        self.controller = PLC_Controler(self.ui_sub,self.main_core)
        self.core.load_mode_login()
        self.controller.load_mode_plc()
        self.controller.load_ip_address_status()
        self.ui_sub.pushButton_test_connection.clicked.connect(lambda _ , u=self.core: u.connect_to_mysql())
        self.ui_sub.pushButton_apply_login_setting.clicked.connect(lambda _ , u=self.core: u.save_data_login())
        self.ui_sub.pushButton_test_connection_3.clicked.connect(lambda _ , u=self.controller: u.TestConnection())
        self.ui_sub.pushButton_apply_ip_add_setting_2.clicked.connect(lambda _ , u=self.controller: u.save_ip_address())
        self.ui_sub.pushButton_get_local_ip_2.clicked.connect(lambda _ , u=self.controller: u.ip_config())
        self.ui_sub.network_setting_advanced.clicked.connect(lambda _ , u=self: u.open_modify_ip_address())
        self.ui_sub.pushButton_plc_receive.clicked.connect(lambda _ , u=self.controller: u.read_plc_data())
        self.ui_sub.pushButton_plc_send.clicked.connect(lambda _ , u=self.controller: u.write_plc_data())
        self.sub.show()

    def open_modify_ip_address(self):
        from app_utils.progress_bar import AppProgressBar
        
        progress = AppProgressBar(message="Đang lấy danh sách card mạng...", parent=self.sub)
        
        self._modify_ip_address_window = MainWindow(progress_callback=progress.update_progress)
        self._modify_ip_address_window.setStyleSheet(QSS)
        
        progress.close()
        self._modify_ip_address_window.show()

    def _get_db_cursor(self):
        """Lấy cursor và connect_db từ main_core connection"""
        if self.main_core.connection and self.main_core.connection.is_connected():
            cursor = self.main_core.connection.cursor()
            return cursor, self.main_core.connection
        else:
            QMessageBox.warning(None, "Lỗi", "Chưa kết nối đến MySQL!\nVui lòng cấu hình Auto Configuration trước.")
            return None, None

    def _open_manage_restart(self):
        from module_2.manage_system_actions import open_manage_restart_dialog
        cursor, db = self._get_db_cursor()
        open_manage_restart_dialog(cursor, self.main_core.connection, self.main_core)

    def _open_manage_close(self):
        from module_2.manage_system_actions import open_manage_close_dialog
        cursor, db = self._get_db_cursor()
        open_manage_close_dialog(cursor, self.main_core.connection, self.main_core)

    def handle_system_action(self, action_type, config):
        _log.info("[main_thread] Handling PLC system action: %s with config: %s", action_type, config)
        delay = int(config.get("delay_seconds", 3))
        show_countdown = bool(config.get("show_countdown", 1))

        if show_countdown and delay > 0:
            from module_2.manage_system_actions import ActionCountdownDialog
            dialog = ActionCountdownDialog(action_type, delay, parent=None)
            result = dialog.exec_()
            if result != QtWidgets.QDialog.Accepted:
                _log.info("[main_thread] Operator cancelled %s action countdown", action_type)
                return

        if action_type == "RESTART":
            self.execute_plc_restart(config)
        elif action_type == "CLOSE":
            self.execute_plc_close(config)

    def execute_plc_restart(self, config):
        _log.info("[main_thread] Executing PLC RESTART...")
        app_inst = QtWidgets.QApplication.instance()
        if app_inst:
            app_inst.setProperty("is_restarting", True)
            app_inst.setProperty("is_exiting", True)

        # 1. Lưu cấu hình CSDL và chốt log trước khi restart
        if config.get("save_before_action", 1):
            try:
                date_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                if hasattr(self.main_core, 'item_code') and self.main_core.item_code:
                    self.main_core.write_data_save_default(date_time, self.main_core.item_code, self.main_core.line_code or "")
                if self.main_core.connection:
                    self.main_core.connection.commit()
            except Exception as e:
                _log.warning("Could not save state before restart: %s", e)

        # 2. Dừng an toàn camera & worker giám sát
        if config.get("cleanup_hardware", 1):
            try:
                self.main_core.stop_monitoring()
            except Exception as e:
                _log.warning("Could not stop monitoring before restart: %s", e)

        # 3. Ẩn toàn bộ các cửa sổ ngay lập tức để không kích hoạt closeEvent
        try:
            for widget in QtWidgets.QApplication.topLevelWidgets():
                widget.hide()
        except Exception:
            pass

        # 4. Khởi chạy tiến trình mới độc lập và thoát tiến trình cũ
        import subprocess
        python_exe = sys.executable
        subprocess.Popen([python_exe] + sys.argv)
        os._exit(0)

    def execute_plc_close(self, config):
        _log.info("[main_thread] Executing PLC CLOSE...")
        app_inst = QtWidgets.QApplication.instance()
        if app_inst:
            app_inst.setProperty("is_exiting", True)

        if config.get("cleanup_hardware", 1):
            try:
                self.main_core.stop_monitoring()
            except Exception as e:
                _log.warning("Could not stop monitoring before close: %s", e)

        try:
            for widget in QtWidgets.QApplication.topLevelWidgets():
                widget.hide()
        except Exception:
            pass

        post_mode = str(config.get("post_action_mode", "App Only"))
        if "Shutdown" in post_mode:
            _log.info("Executing Windows PC Shutdown...")
            os.system("shutdown /s /t 1")
        elif "Reboot" in post_mode:
            _log.info("Executing Windows PC Reboot...")
            os.system("shutdown /r /t 1")

        os._exit(0)

    def _open_admin_config(self):
        cursor, db = self._get_db_cursor()
        if cursor:
            open_admin_config(cursor, db, self.main_core.connection)

    def _open_create_user(self):
        cursor, db = self._get_db_cursor()
        if cursor:
            open_create_user(cursor, db, self.main_core.connection)

    def _open_remove_user(self):
        cursor, db = self._get_db_cursor()
        if cursor:
            open_remove_user(cursor, db, self.main_core.connection)

    def _open_hardware_key(self):
        cursor, db = self._get_db_cursor()
        if cursor:
            open_hardware_key(cursor, db, self.main_core.connection)

    def _open_scripts(self):
        cursor, db = self._get_db_cursor()
        if cursor:
            from Administrator.scripts_editor import open_scripts_editor
            self._scripts_window = open_scripts_editor(cursor, db, self.main_core.connection)



    def closeEvent(self, event, main_core_ref=None):
        app_inst = QtWidgets.QApplication.instance()
        if app_inst and (app_inst.property("is_exiting") or app_inst.property("is_restarting")):
            event.accept()
            return

        reply = QMessageBox.question(
            None,
            "Xác nhận thoát",
            "Bạn có chắc chắn muốn thoát?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            print("Đang thoát chương trình...")
            QtWidgets.QApplication.instance().setProperty("is_exiting", True)
            if main_core_ref is not None:
                try:
                    main_core_ref.stop_monitoring()
                except Exception as e:
                    print(f"Lỗi khi dừng CoreWorker: {e}")
            event.accept()
            try:
                QtWidgets.QApplication.closeAllWindows()
            except:
                pass
            os._exit(0)
        else:
            event.ignore()

    def close_application(self, event=None, main_core_ref=None):
        app_inst = QtWidgets.QApplication.instance()
        if app_inst and (app_inst.property("is_exiting") or app_inst.property("is_restarting")):
            if event is not None:
                try:
                    event.accept()
                except:
                    pass
            os._exit(0)
            return

        reply = QMessageBox.question(
            None,
            "Xác nhận thoát",
            "Bạn có chắc chắn muốn đóng toàn bộ ứng dụng và kết thúc terminal?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            print("Đang đóng toàn bộ các cửa sổ và terminal...")
            QtWidgets.QApplication.instance().setProperty("is_exiting", True)
            if main_core_ref is not None:
                try:
                    main_core_ref.stop_monitoring()
                except Exception as e:
                    print(f"Lỗi khi dừng CoreWorker: {e}")
            if event is not None:
                try:
                    event.accept()
                except:
                    pass
            try:
                QtWidgets.QApplication.closeAllWindows()
            except:
                pass
            os._exit(0)

    def restart_application(self):
        reply = QMessageBox.question(
            None,
            "Xác nhận Reset",
            "Bạn có chắc chắn muốn khởi động lại ứng dụng?\n"
            "Hãy lưu thông số cài đặt trước khi khởi động lại ứng dụng.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return
        try:
            app_inst = QtWidgets.QApplication.instance()
            if app_inst:
                app_inst.setProperty("is_restarting", True)
                app_inst.setProperty("is_exiting", True)
            if hasattr(self, 'main_core') and self.main_core:
                try:
                    self.main_core.stop_monitoring()
                except Exception:
                    pass
            try:
                QtWidgets.QApplication.closeAllWindows()
            except Exception:
                pass
            import subprocess
            python_exe = sys.executable
            subprocess.Popen([python_exe] + sys.argv)
            os._exit(0)
        except Exception as e:
            QMessageBox.critical(
                None, "Lỗi Reset",
                "Không thể khởi động lại ứng dụng:\n{}".format(str(e))
            )
