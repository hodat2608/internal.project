# -*- coding: utf-8 -*-
"""
Module: progress_bar.py
Mục đích: Hộp thoại tiến trình hợp nhất (AppProgressBar) thiết kế hiện đại, tối giản,
tone màu sáng dịu nhẹ (Soft Slate / Ice Blue) dùng chung cho cả khởi động ứng dụng
lẫn các tác vụ nạp cấu hình / chuyển mã hàng — đảm bảo luôn chỉ hiển thị DUY NHẤT 1 thanh tiến trình.
"""

from contextlib import contextmanager
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt, QTimer, QRectF
from PyQt5.QtWidgets import (
    QDialog, QApplication, QVBoxLayout, QHBoxLayout,
    QLabel, QProgressBar, QFrame, QWidget, QGraphicsDropShadowEffect
)


class _SoftSpinner(QWidget):
    """Vòng xoay tiến trình tối giản, khử răng cưa mượt mà với tone xanh dịu."""

    def __init__(self, size: int = 34, parent=None):
        super().__init__(parent)
        self._angle = 0
        self._size = size
        self.setFixedSize(size, size)

        self._timer = QTimer(self)
        self._timer.setInterval(24)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self):
        self._angle = (self._angle + 8) % 360
        self.update()

    def stop(self):
        if self._timer.isActive():
            self._timer.stop()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

        pen_w = 3.2
        margin = pen_w + 2.0
        rect = QRectF(margin, margin, self._size - 2 * margin, self._size - 2 * margin)

        # Vòng nền xám xanh rất dịu
        bg_pen = QtGui.QPen(QtGui.QColor("#e2e8f0"), pen_w, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(bg_pen)
        painter.drawEllipse(rect)

        # Cung tròn xoay xanh dịu mắt
        fg_pen = QtGui.QPen(QtGui.QColor("#0ea5e9"), pen_w, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(fg_pen)
        start_angle = int(-self._angle * 16)
        span_angle = int(105 * 16)
        painter.drawArc(rect, start_angle, span_angle)
        painter.end()


class _ProgressDialogUI(QDialog):
    """Cửa sổ thẻ nổi (floating card) không viền, đổ bóng mềm và tone màu dịu nhẹ."""

    def __init__(
        self,
        title="Vui lòng chờ",
        message="Đang xử lý...",
        maximum=100,
        parent=None,
        subtitle="Hệ thống đang xử lý, vui lòng đợi trong giây lát...",
        is_startup=False,
        modal=True
    ):
        super().__init__(parent)
        self._maximum = max(0, int(maximum))
        self._current_value = 0
        self._is_startup = bool(is_startup)

        self.setWindowTitle(title)
        self.setWindowModality(Qt.ApplicationModal if modal else Qt.NonModal)
        self.setWindowFlags(
            Qt.Dialog
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(500 if self._is_startup else 480)
        self.setFont(QtGui.QFont("Segoe UI", 10))

        self._init_ui(title, message, subtitle)
        self._center_window(parent)

    def _init_ui(self, title: str, message: str, subtitle: str):
        # Layout ngoài chứa khoảng đệm để hiển thị bóng đổ mềm
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(20, 20, 20, 20)

        # Card chính với nền trắng dịu mắt
        self.card = QFrame(self)
        self.card.setObjectName("progressCard")
        self.card.setStyleSheet("""
            QFrame#progressCard {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:0, y2:1,
                    stop:0 #ffffff,
                    stop:1 #f8fafc
                );
                border: 1px solid #dbe4ee;
                border-radius: 14px;
            }
        """)

        # Hiệu ứng đổ bóng mềm mại
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(28)
        shadow.setColor(QtGui.QColor(15, 23, 42, 42))
        shadow.setOffset(0, 8)
        self.card.setGraphicsEffect(shadow)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        # Dải điểm nhấn mảnh phía trên (tone xanh da trời dịu nhẹ)
        accent_bar = QFrame(self.card)
        accent_bar.setFixedHeight(4)
        accent_bar.setStyleSheet("""
            QFrame {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #7dd3fc,
                    stop:0.5 #38bdf8,
                    stop:1 #0ea5e9
                );
                border-top-left-radius: 13px;
                border-top-right-radius: 13px;
                border: none;
            }
        """)
        card_layout.addWidget(accent_bar)

        # Nội dung chính của thẻ
        body = QWidget(self.card)
        body.setStyleSheet("background: transparent;")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 20, 24, 20)
        body_layout.setSpacing(13)

        # Hàng 1: Spinner + Tiêu đề + Badge phần trăm
        header_layout = QHBoxLayout()
        header_layout.setSpacing(14)

        self.spinner = _SoftSpinner(size=34, parent=body)
        header_layout.addWidget(self.spinner, 0, Qt.AlignVCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        self.lbl_title = QLabel(title, body)
        self.lbl_title.setStyleSheet("""
            QLabel {
                color: #1e293b;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 11.5pt;
                font-weight: 700;
                background: transparent;
            }
        """)
        title_col.addWidget(self.lbl_title)

        self.lbl_subtitle = QLabel(
            subtitle or "Hệ thống đang xử lý, vui lòng đợi trong giây lát...",
            body
        )
        self.lbl_subtitle.setWordWrap(True)
        self.lbl_subtitle.setStyleSheet("""
            QLabel {
                color: #64748b;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 8.8pt;
                font-weight: 400;
                background: transparent;
            }
        """)
        title_col.addWidget(self.lbl_subtitle)
        header_layout.addLayout(title_col, 1)

        self.lbl_percent = QLabel("0%", body)
        self.lbl_percent.setAlignment(Qt.AlignCenter)
        self.lbl_percent.setMinimumWidth(52)
        self.lbl_percent.setStyleSheet("""
            QLabel {
                background-color: #e0f2fe;
                color: #0369a1;
                border: 1px solid #bae6fd;
                border-radius: 11px;
                padding: 3px 10px;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 9.5pt;
                font-weight: 700;
            }
        """)
        if self._maximum == 0:
            self.lbl_percent.setVisible(False)
        header_layout.addWidget(self.lbl_percent, 0, Qt.AlignVCenter)

        body_layout.addLayout(header_layout)

        # Hàng 2: Khung hiển thị nội dung trạng thái hiện tại
        status_box = QFrame(body)
        status_box.setObjectName("statusBox")
        status_box.setStyleSheet("""
            QFrame#statusBox {
                background-color: #f1f5f9;
                border: 1px solid #e2e8f0;
                border-radius: 8px;
            }
        """)
        status_layout = QHBoxLayout(status_box)
        status_layout.setContentsMargins(12, 9, 12, 9)
        status_layout.setSpacing(8)

        dot_lbl = QLabel("●", status_box)
        dot_lbl.setStyleSheet("color: #38bdf8; font-size: 8pt; background: transparent;")
        status_layout.addWidget(dot_lbl, 0, Qt.AlignTop)

        self.lbl_message = QLabel(message, status_box)
        self.lbl_message.setWordWrap(True)
        self.lbl_message.setStyleSheet("""
            QLabel {
                color: #334155;
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 9.5pt;
                font-weight: 500;
                background: transparent;
            }
        """)
        status_layout.addWidget(self.lbl_message, 1)
        body_layout.addWidget(status_box)

        # Hàng 3: Thanh tiến trình (Slim Soft Gradient ProgressBar)
        self.progress_bar = QProgressBar(body)
        self.progress_bar.setRange(0, self._maximum)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(10)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #e2e8f0;
                border: none;
                border-radius: 5px;
            }
            QProgressBar::chunk {
                background-color: qlineargradient(
                    x1:0, y1:0, x2:1, y2:0,
                    stop:0 #7dd3fc,
                    stop:0.55 #38bdf8,
                    stop:1 #0284c7
                );
                border-radius: 5px;
            }
        """)
        body_layout.addWidget(self.progress_bar)

        # Hàng 4 (chỉ hiển thị khi khởi động): Lưu ý nhẹ nhàng cho người vận hành
        if self._is_startup:
            notice_box = QFrame(body)
            notice_box.setObjectName("noticeBox")
            notice_box.setStyleSheet("""
                QFrame#noticeBox {
                    background-color: #f8fafc;
                    border: 1px solid #e2e8f0;
                    border-radius: 7px;
                }
            """)
            notice_layout = QHBoxLayout(notice_box)
            notice_layout.setContentsMargins(10, 6, 10, 6)
            notice_lbl = QLabel(
                "Hệ thống đang tự động kết nối dữ liệu, PLC & Camera — vui lòng chờ, không mở thêm biểu tượng.",
                notice_box
            )
            notice_lbl.setWordWrap(True)
            notice_lbl.setStyleSheet("""
                QLabel {
                    color: #64748b;
                    font-family: 'Segoe UI', Arial, sans-serif;
                    font-size: 8.5pt;
                    background: transparent;
                }
            """)
            notice_layout.addWidget(notice_lbl)
            body_layout.addWidget(notice_box)

        card_layout.addWidget(body)
        outer_layout.addWidget(self.card)

    def _center_window(self, parent=None):
        self.adjustSize()
        if parent is not None and isinstance(parent, QWidget) and parent.isVisible():
            parent_geo = parent.frameGeometry()
            x = parent_geo.x() + (parent_geo.width() - self.width()) // 2
            y = parent_geo.y() + (parent_geo.height() - self.height()) // 2
            self.move(x, y)
            return

        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2
            y = geo.y() + (geo.height() - self.height()) // 2
            self.move(x, y)

    def setValue(self, val: int):
        if self._maximum > 0:
            clamped = max(0, min(self._maximum, int(val)))
            self._current_value = clamped
            self.progress_bar.setValue(clamped)
            pct = int(round((clamped / float(self._maximum)) * 100))
            self.lbl_percent.setText(f"{pct}%")
            # Khi đạt 100%, chuyển badge sang xanh ngọc dịu nhẹ báo hoàn tất
            if pct >= 100:
                self.lbl_percent.setStyleSheet("""
                    QLabel {
                        background-color: #dcfce7;
                        color: #15803d;
                        border: 1px solid #bbf7d0;
                        border-radius: 11px;
                        padding: 3px 10px;
                        font-family: 'Segoe UI', Arial, sans-serif;
                        font-size: 9.5pt;
                        font-weight: 700;
                    }
                """)
            else:
                self.lbl_percent.setStyleSheet("""
                    QLabel {
                        background-color: #e0f2fe;
                        color: #0369a1;
                        border: 1px solid #bae6fd;
                        border-radius: 11px;
                        padding: 3px 10px;
                        font-family: 'Segoe UI', Arial, sans-serif;
                        font-size: 9.5pt;
                        font-weight: 700;
                    }
                """)
        else:
            self.progress_bar.setValue(int(val))

    def value(self) -> int:
        return self._current_value

    def setLabelText(self, text: str):
        if text is not None:
            self.lbl_message.setText(str(text))

    def setSubtitleText(self, text: str):
        if text is not None and str(text).strip():
            self.lbl_subtitle.setText(str(text))

    def keyPressEvent(self, event):
        # Ngăn người dùng vô tình bấm Esc đóng hộp thoại khi hệ thống đang khởi tạo
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if hasattr(self, 'spinner') and self.spinner:
            self.spinner.stop()
        super().closeEvent(event)


class AppProgressBar:
    """
    Bộ quản lý tiến trình hợp nhất (Single Active Progress UI).
    - Nếu đã có 1 thanh tiến trình đang mở (ví dụ lúc khởi động ứng dụng), mọi lời gọi
      AppProgressBar(...) lồng bên trong sẽ tự động dùng chung cửa sổ đó và ánh xạ mượt
      tiến trình con vào phần còn lại của thanh tiến trình -> tuyệt đối không bao giờ mở 2 popup song song.
    """

    _active_instance = None
    _suspend_depth = 0
    _suspended_instance = None

    @classmethod
    @contextmanager
    def suspend_active(cls):
        """
        Tạm ẩn thanh tiến trình đang mở (WindowStaysOnTopHint) để các hộp thoại tương tác
        như cảnh báo bản quyền, chọn USB Hardware Key, đăng nhập Admin... hiển thị rõ ràng
        lên trên cùng và không bị đè. Hỗ trợ lồng nhau (re-entrant).
        """
        cls._suspend_depth += 1
        if cls._suspend_depth == 1:
            inst = cls._active_instance
            if inst is not None and inst._is_alive():
                cls._suspended_instance = inst
                inst.hide()
            else:
                cls._suspended_instance = None
        try:
            yield
        finally:
            cls._suspend_depth = max(0, cls._suspend_depth - 1)
            if cls._suspend_depth == 0:
                inst = cls._suspended_instance
                cls._suspended_instance = None
                if inst is not None and inst.progress is not None and cls._active_instance is inst:
                    try:
                        inst.show()
                    except RuntimeError:
                        pass

    def __init__(
        self,
        title="Vui lòng chờ",
        message="Đang xử lý...",
        maximum=100,
        parent=None,
        subtitle="Hệ thống đang xử lý, vui lòng đợi trong giây lát...",
        is_startup=False,
        modal=True
    ):
        existing = AppProgressBar._active_instance
        if existing is not None and existing._is_alive():
            self._borrowed = True
            self._delegate = existing
            self._is_startup = existing._is_startup
            self._maximum = max(1, int(maximum)) if maximum else 100
            self.progress = existing.progress
            self._range_start = existing.current_value()
            self._range_end = 98 if existing._is_startup else max(self._range_start, existing._maximum)
            if message:
                self._delegate.progress.setLabelText(message)
                QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            return

        self._borrowed = False
        self._delegate = None
        self._is_startup = bool(is_startup)
        self._maximum = max(0, int(maximum))
        self._range_start = 0
        self._range_end = self._maximum
        self.progress = _ProgressDialogUI(
            title=title,
            message=message,
            maximum=self._maximum,
            parent=parent,
            subtitle=subtitle,
            is_startup=self._is_startup,
            modal=(False if self._is_startup else modal)
        )
        AppProgressBar._active_instance = self
        self.progress.setValue(0)
        self.progress.show()
        self.progress.raise_()
        self.progress.activateWindow()
        QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)

    def _is_alive(self) -> bool:
        try:
            return self.progress is not None and self.progress.isVisible()
        except RuntimeError:
            return False

    def current_value(self) -> int:
        try:
            return self.progress.value() if self.progress is not None else 0
        except RuntimeError:
            return 0

    def isVisible(self) -> bool:
        return self._is_alive()

    def show(self):
        if self.progress:
            self.progress.show()
            self.progress.raise_()
            self.progress.activateWindow()
            QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)

    def hide(self):
        """Tạm ẩn cửa sổ tiến trình mà không hủy instance (dùng khi cần hiện hộp thoại khác)."""
        target = self._delegate if (self._borrowed and self._delegate is not None) else self
        if target.progress:
            try:
                target.progress.hide()
                QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            except RuntimeError:
                pass

    def update_progress(self, val=None, text=None):
        if self._borrowed and self._delegate is not None:
            if not self._delegate._is_alive():
                return
            if text:
                self._delegate.progress.setLabelText(text)
            if val is not None and self._maximum > 0:
                ratio = max(0.0, min(1.0, float(val) / float(self._maximum)))
                mapped = int(round(self._range_start + ratio * max(0, self._range_end - self._range_start)))
                # Không kéo lùi phần trăm trên thanh tiến trình hợp nhất
                if mapped >= self._delegate.current_value():
                    self._delegate.progress.setValue(mapped)
            self._delegate.progress.raise_()
            QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            return

        if not self.progress:
            return
        try:
            if text:
                self.progress.setLabelText(text)
            if val is not None:
                self.progress.setValue(val)
            self.progress.raise_()
            if not self._is_startup:
                self.progress.activateWindow()
            QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
        except RuntimeError:
            pass

    def update_status(self, message: str, detail: str = "", progress: int = -1):
        """Cập nhật đồng thời tiêu đề trạng thái, mô tả chi tiết và phần trăm tiến trình."""
        target = self._delegate if (self._borrowed and self._delegate is not None) else self
        if not target.progress:
            return
        try:
            if message:
                target.progress.setLabelText(message)
            if detail is not None and str(detail).strip():
                target.progress.setSubtitleText(str(detail))
            if progress is not None and progress >= 0:
                target.progress.setValue(int(progress))
            target.progress.raise_()
            QApplication.processEvents(QtCore.QEventLoop.AllEvents, 40)
        except RuntimeError:
            pass

    def activate_splash(self):
        """Đưa cửa sổ tiến trình lên trên cùng."""
        target = self._delegate if (self._borrowed and self._delegate is not None) else self
        if target.progress:
            try:
                target.progress.show()
                target.progress.raise_()
                target.progress.activateWindow()
                QApplication.processEvents(QtCore.QEventLoop.AllEvents, 30)
            except RuntimeError:
                pass

    def finish(self, target_window=None):
        """Hoàn tất tiến trình 100%, hiển thị cửa sổ chính rồi đóng thẻ tiến trình."""
        if self._borrowed:
            return
        try:
            self.update_status("Khởi tạo hệ thống thành công!", "Đang mở giao diện điều khiển chính...", 100)
            QApplication.processEvents()
            QtCore.QThread.msleep(250)
            if target_window:
                target_window.showMaximized()
                target_window.raise_()
                target_window.activateWindow()
        finally:
            self.close()

    def close(self):
        if self._borrowed:
            # Không đóng cửa sổ chính khi chỉ mượn tạm từ tiến trình cha (VD: startup)
            return
        if AppProgressBar._active_instance is self:
            AppProgressBar._active_instance = None
        if AppProgressBar._suspended_instance is self:
            AppProgressBar._suspended_instance = None
        if hasattr(self, 'progress') and self.progress:
            try:
                if hasattr(self.progress, 'spinner') and self.progress.spinner:
                    self.progress.spinner.stop()
                self.progress.close()
                self.progress.deleteLater()
            except Exception:
                pass
            self.progress = None
