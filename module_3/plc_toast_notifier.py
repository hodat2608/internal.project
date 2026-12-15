"""
plc_toast_notifier.py — Thanh thông báo nổi (Toast Bar) ngoài tiến trình cho sự kiện chuyển Mode PLC.

Đặc tính thiết kế:
- Giao diện nền trắng sáng, chữ đậm rõ nét, có đổ bóng nhẹ để phân tách lớp khi xếp chồng.
- Chỉ hiển thị thông tin (không có nút nhấn), mỗi thẻ tự động đóng sau 1 giây (1000 ms) tính từ lúc xuất hiện.
- Hiển thị ngay chính giữa tâm giao diện với hiệu ứng xếp chồng đè lên nhau (card-deck stack) và nhịp giãn cách
  nhẹ (~300 ms giữa các thẻ liên tiếp) để người dùng nhìn rõ từng thông báo thay vì vụt qua quá nhanh.
- Hoàn toàn ngoài tiến trình xử lý chính (chỉ chạy bất đồng bộ qua QueuedConnection trên Main GUI Thread).
- Không chiếm focus, không chặn thao tác chuột/bàn phím (WA_ShowWithoutActivating + WA_TransparentForMouseEvents).
"""

from collections import deque
from PyQt5 import QtCore, QtGui, QtWidgets


class _PLCToastBar(QtWidgets.QFrame):
    """Một thẻ thông báo nền trắng nhỏ gọn, không nút nhấn, có hiệu ứng trượt/mờ và tự đóng sau duration_ms."""

    closed = QtCore.pyqtSignal(object)

    def __init__(self, level: str, message: str, duration_ms: int = 2000):
        super().__init__(None)
        self._closed_emitted = False
        self._closing = False
        self._pos_anim = None
        self._fade_anim = None

        flags = (
            QtCore.Qt.ToolTip
            | QtCore.Qt.FramelessWindowHint
            | QtCore.Qt.WindowStaysOnTopHint
        )
        if hasattr(QtCore.Qt, 'WindowDoesNotAcceptFocus'):
            flags |= QtCore.Qt.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)

        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)

        lvl = str(level).lower()
        if lvl == 'error':
            accent = '#EF4444'
            bg_color = 'rgba(255, 246, 246, 252)'
            border_color = '#FCA5A5'
            badge_text = 'ERROR'
            badge_fg = '#B91C1C'
            badge_bg = '#FEE2E2'
            badge_border = '#EF4444'
            text_color = '#7F1D1D'
        elif lvl == 'warning':
            accent = '#F59E0B'
            bg_color = 'rgba(255, 253, 245, 250)'
            border_color = '#FCD34D'
            badge_text = 'WARNING'
            badge_fg = '#B45309'
            badge_bg = '#FEF3C7'
            badge_border = '#F59E0B'
            text_color = '#1E293B'
        else:
            accent = '#10B981'
            bg_color = 'rgba(255, 255, 255, 250)'
            border_color = '#CBD5E1'
            badge_text = 'PLC INFO'
            badge_fg = '#047857'
            badge_bg = '#ECFDF5'
            badge_border = '#34D399'
            text_color = '#0F172A'

        # Chừa viền cho bóng đổ (drop shadow) không bị cắt
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 16)

        card = QtWidgets.QFrame(self)
        card.setObjectName('plcToastCard')
        card.setStyleSheet(
            f"""
            QFrame#plcToastCard {{
                background-color: {bg_color};
                border: 1px solid {border_color};
                border-left: 5px solid {accent};
                border-radius: 8px;
            }}
            """
        )

        shadow = QtWidgets.QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(18)
        shadow.setXOffset(0)
        shadow.setYOffset(4)
        shadow.setColor(QtGui.QColor(15, 23, 42, 55))
        card.setGraphicsEffect(shadow)

        row = QtWidgets.QHBoxLayout(card)
        row.setContentsMargins(12, 10, 14, 10)
        row.setSpacing(10)

        badge = QtWidgets.QLabel(badge_text, card)
        badge.setAlignment(QtCore.Qt.AlignCenter)
        badge.setStyleSheet(
            f"""
            QLabel {{
                color: {badge_fg};
                background-color: {badge_bg};
                border: 1px solid {badge_border};
                border-radius: 4px;
                padding: 2px 7px;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 9pt;
                font-weight: 700;
            }}
            """
        )
        badge.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)

        lbl = QtWidgets.QLabel(str(message), card)
        lbl.setWordWrap(True)
        lbl.setMinimumWidth(420)
        lbl.setMaximumWidth(480)
        lbl.setStyleSheet(
            f"""
            QLabel {{
                color: {text_color};
                background: transparent;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 10pt;
                font-weight: 600;
            }}
            """
        )

        row.addWidget(badge, 0, QtCore.Qt.AlignTop)
        row.addWidget(lbl, 1)
        outer.addWidget(card)

        self.setMinimumWidth(540)
        self.setMaximumWidth(600)
        self.adjustSize()

        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start_fade_out)
        self._timer.start(max(150, int(duration_ms)))

    def animate_to(self, target_pos: QtCore.QPoint, target_opacity: float = 1.0,
                   start_pos: QtCore.QPoint | None = None, start_opacity: float | None = None,
                   duration_ms: int = 180):
        """Tạo hiệu ứng trượt mượt vào vị trí xếp chồng và chuyển độ mờ."""
        if self._closing:
            return
        try:
            if start_pos is not None:
                self.move(start_pos)
            if self._pos_anim is not None:
                self._pos_anim.stop()
            pos_anim = QtCore.QPropertyAnimation(self, b"pos", self)
            pos_anim.setDuration(duration_ms)
            pos_anim.setStartValue(self.pos())
            pos_anim.setEndValue(target_pos)
            pos_anim.setEasingCurve(QtCore.QEasingCurve.OutCubic)
            pos_anim.start()
            self._pos_anim = pos_anim

            if start_opacity is not None:
                self.setWindowOpacity(start_opacity)
            if self._fade_anim is not None:
                self._fade_anim.stop()
            fade_anim = QtCore.QPropertyAnimation(self, b"windowOpacity", self)
            fade_anim.setDuration(duration_ms)
            fade_anim.setStartValue(self.windowOpacity())
            fade_anim.setEndValue(target_opacity)
            fade_anim.setEasingCurve(QtCore.QEasingCurve.OutCubic)
            fade_anim.start()
            self._fade_anim = fade_anim
        except Exception:
            self.move(target_pos)
            self.setWindowOpacity(target_opacity)

    def _start_fade_out(self):
        if self._closing:
            return
        self._closing = True
        try:
            if self._fade_anim is not None:
                self._fade_anim.stop()
            fade_out = QtCore.QPropertyAnimation(self, b"windowOpacity", self)
            fade_out.setDuration(140)
            fade_out.setStartValue(self.windowOpacity())
            fade_out.setEndValue(0.0)
            fade_out.setEasingCurve(QtCore.QEasingCurve.InCubic)
            fade_out.finished.connect(self._auto_close)
            fade_out.start()
            self._fade_anim = fade_out
        except Exception:
            self._auto_close()

    def _auto_close(self):
        self._closing = True
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closed.emit(self)
        self.close()

    def closeEvent(self, event):
        self._closing = True
        if not self._closed_emitted:
            self._closed_emitted = True
            self.closed.emit(self)
        super().closeEvent(event)


class PLCToastManager:
    """
    Quản lý hiệu ứng xếp chồng đè lên nhau (card-deck) ngay giữa tâm giao diện trên Main GUI Thread.
    - Hàng đợi nhịp giãn cách (STAGGER_MS = 300ms) giúp người dùng nhìn rõ từng thông báo khi PLC kích liên tiếp.
    - Tối đa MAX_DECK thẻ chồng đè lên nhau ở giữa tâm: thẻ mới nhất nằm trên cùng, các thẻ cũ lùi nhẹ lên trên
      và mờ dần tạo hiệu ứng xếp chồng trực quan, mỗi thẻ tự biến mất sau 1 giây từ lúc xuất hiện.
    """

    MAX_DECK = 5
    MAX_QUEUE = 20
    STAGGER_MS = 300
    DECK_PEEK_Y = 10
    ENTRY_SLIDE_Y = 20
    LAYER_OPACITIES = (1.0, 0.86, 0.72, 0.58, 0.45)

    def __init__(self):
        self._active: list[_PLCToastBar] = []
        self._queue: deque[tuple[str, str, int]] = deque()
        self._pace_timer: QtCore.QTimer | None = None

    def show_toast(self, level: str, message: str, duration_ms: int = 1000):
        try:
            app = QtWidgets.QApplication.instance()
            if app is None:
                return
            if QtCore.QThread.currentThread() != app.thread():
                return

            if len(self._queue) >= self.MAX_QUEUE:
                self._queue.popleft()
            self._queue.append((level, message, duration_ms))

            if self._pace_timer is None:
                self._pace_timer = QtCore.QTimer(app)
                self._pace_timer.setSingleShot(True)
                self._pace_timer.timeout.connect(self._flush_next)

            if not self._pace_timer.isActive():
                self._flush_next()
        except Exception:
            # Tuyệt đối không để lỗi UI thông báo ảnh hưởng tiến trình chính
            pass

    def _flush_next(self):
        try:
            if not self._queue:
                return
            level, message, duration_ms = self._queue.popleft()
            self._present_card(level, message, duration_ms)

            # Luôn bật nhịp giãn cách STAGGER_MS để kể cả thông báo đến trễ vài chục ms
            # từ luồng nền (UserSet / Params) vẫn xếp chồng mượt mà từng thẻ một.
            if self._pace_timer is not None:
                self._pace_timer.start(self.STAGGER_MS)
        except Exception:
            pass

    def _present_card(self, level: str, message: str, duration_ms: int):
        # Giữ độ sâu chồng thẻ gọn trong MAX_DECK
        while len(self._active) >= self.MAX_DECK:
            oldest = self._active.pop(0)
            try:
                oldest._auto_close()
            except Exception:
                pass

        bar = _PLCToastBar(level=level, message=message, duration_ms=duration_ms)
        bar.closed.connect(self._on_toast_closed)
        self._active.append(bar)

        rect = self._get_anchor_rect()
        bar.adjustSize()
        cx = rect.x() + (rect.width() - bar.width()) // 2
        cy = rect.y() + (rect.height() - bar.height()) // 2

        # Đẩy nhẹ các thẻ cũ lên trên & giảm độ đậm để lộ hiệu ứng xếp chồng đè lên nhau
        self._layout_deck(animate_newest=False)

        # Hiển thị thẻ mới trượt nhẹ từ dưới lên đè vào đúng giữa tâm
        start_pt = QtCore.QPoint(cx, cy + self.ENTRY_SLIDE_Y)
        end_pt = QtCore.QPoint(cx, cy)
        bar.setWindowOpacity(0.0)
        bar.move(start_pt)
        bar.show()
        bar.raise_()
        bar.animate_to(end_pt, target_opacity=1.0, start_pos=start_pt, start_opacity=0.0, duration_ms=180)

    def _on_toast_closed(self, bar):
        try:
            if bar in self._active:
                self._active.remove(bar)
                self._layout_deck(animate_newest=True)
        except Exception:
            pass

    def _get_anchor_rect(self) -> QtCore.QRect:
        app = QtWidgets.QApplication.instance()
        if app is not None:
            win = app.activeWindow()
            if win is not None and win.isVisible() and not isinstance(win, _PLCToastBar):
                return win.frameGeometry()
            best_win = None
            best_area = 0
            for w in app.topLevelWidgets():
                if isinstance(w, _PLCToastBar) or not w.isVisible():
                    continue
                if isinstance(w, QtWidgets.QMainWindow):
                    g = w.frameGeometry()
                    area = g.width() * g.height()
                    if area > best_area:
                        best_area = area
                        best_win = w
            if best_win is not None:
                return best_win.frameGeometry()
            screen = app.primaryScreen()
            if screen is not None:
                return screen.availableGeometry()
        return QtCore.QRect(0, 0, 1920, 1080)

    def _layout_deck(self, animate_newest: bool = True):
        """Sắp xếp các thẻ theo lớp xếp chồng đè lên nhau ngay tâm giao diện (thẻ mới nhất nằm trên cùng)."""
        try:
            rect = self._get_anchor_rect()
            total = len(self._active)
            for idx, bar in enumerate(list(self._active)):
                depth = (total - 1) - idx  # 0 = thẻ mới nhất ở trên cùng; 1, 2, ... = các thẻ cũ phía dưới
                if depth == 0 and not animate_newest:
                    continue
                try:
                    bar.adjustSize()
                    x = rect.x() + (rect.width() - bar.width()) // 2
                    y = rect.y() + (rect.height() - bar.height()) // 2 - depth * self.DECK_PEEK_Y
                    opacity = self.LAYER_OPACITIES[min(depth, len(self.LAYER_OPACITIES) - 1)]
                    bar.animate_to(QtCore.QPoint(x, y), target_opacity=opacity, duration_ms=160)
                    bar.raise_()
                except Exception:
                    pass
        except Exception:
            pass


_global_toast_manager: PLCToastManager | None = None


def show_plc_mode_toast(level: str, message: str, duration_ms: int = 1000):
    """Entry-point an toàn để hiển thị thanh thông báo chuyển mode PLC (chỉ gọi trên Main GUI Thread)."""
    global _global_toast_manager
    try:
        if _global_toast_manager is None:
            _global_toast_manager = PLCToastManager()
        _global_toast_manager.show_toast(level=level, message=message, duration_ms=duration_ms)
    except Exception:
        pass
