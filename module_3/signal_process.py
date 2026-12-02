
from app_logger.app_logger import get_logger as _get_logger
_log = _get_logger('module_3.signal_process')

from PyQt5 import QtWidgets
from PyQt5.QtWidgets import (QMessageBox)
from PyQt5 import QtCore, QtGui, QtWidgets
from mysql.connector import Error
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSpinBox, QTableWidget,
    QTableWidgetItem, QComboBox
)

import mysql.connector
from mysql.connector import Error
from module_3.animation import PLCSignalScene
from module_1.root_path import resource_path
import re
from module_3.config_status_logger import PLCConfigStatusLogger
from module_3.program_signal_ready import ProgramSignalReadyManager, _ensure_program_signal_ready_table
from module_2.StyleSheet import *

def create_table_item(text=""):
    """Tạo QTableWidgetItem với cỡ chữ 11, font Segoe UI, in đậm và căn giữa."""
    item = QtWidgets.QTableWidgetItem(str(text) if text is not None else "")
    font = QtGui.QFont("Segoe UI", 11)
    font.setBold(True)
    item.setFont(font)
    item.setTextAlignment(QtCore.Qt.AlignCenter)
    return item


def _ensure_value_bit_off_columns(cursor, connect_db=None):
    """Đảm bảo cột value_bit_off trong ITEMS_CODE và MODE_AUTO là VARCHAR(255) để lưu 'No Value'."""
    try:
        cursor.execute("ALTER TABLE ITEMS_CODE MODIFY COLUMN value_bit_off VARCHAR(255) NOT NULL DEFAULT '0'")
        if connect_db and hasattr(connect_db, 'connection') and connect_db.connection:
            connect_db.connection.commit()
    except Exception:
        pass
    try:
        cursor.execute("ALTER TABLE MODE_AUTO MODIFY COLUMN value_bit_off VARCHAR(255) NOT NULL DEFAULT '0'")
        if connect_db and hasattr(connect_db, 'connection') and connect_db.connection:
            connect_db.connection.commit()
    except Exception:
        pass


def _ensure_shotxmodel_column(cursor, connect_db=None):
    """Đảm bảo bảng SHOTXMODEL có cột Discription VARCHAR(255)."""
    try:
        cursor.execute("SHOW COLUMNS FROM SHOTXMODEL LIKE 'Discription'")
        if not cursor.fetchone():
            cursor.execute("ALTER TABLE SHOTXMODEL ADD COLUMN Discription VARCHAR(255) DEFAULT '' AFTER no_of_model")
            if connect_db and hasattr(connect_db, 'connection') and connect_db.connection:
                connect_db.connection.commit()
    except Exception:
        pass


def _ensure_counter_shot_setup_schema(cursor, connect_db=None):
    """
    Đảm bảo bảng counter_shot_setup lưu theo mode_id (liên kết MODE_AUTO.id).
    Tự động di chuyển dữ liệu từ cấu trúc cũ (camera_id) sang mode_id nếu cần.
    """
    conn = getattr(connect_db, 'connection', connect_db) if connect_db else None
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS counter_shot_setup (
                id                  INT AUTO_INCREMENT PRIMARY KEY,
                mode_id             INT NOT NULL,
                setup_counter_shot  VARCHAR(255) NOT NULL DEFAULT 'PC',
                reset_counter       VARCHAR(255) NOT NULL DEFAULT 'NONE',
                method_use          VARCHAR(255) NOT NULL DEFAULT 'Cycle',
                increment_counter_signal_selected VARCHAR(255) NOT NULL DEFAULT 'NONE',
                reset_counter_signal_selected   VARCHAR(255) NOT NULL DEFAULT 'NONE',
                method_use_signal_selected      VARCHAR(255) NOT NULL DEFAULT 'NONE',
                UNIQUE KEY uq_mode_counter_setup (mode_id),
                FOREIGN KEY (mode_id) REFERENCES MODE_AUTO(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
        """)
        if conn:
            conn.commit()
    except Exception as e:
        _log.debug("[_ensure_counter_shot_setup_schema] CREATE TABLE check: %s", e)

    try:
        cursor.execute("SHOW COLUMNS FROM counter_shot_setup")
        cols = [row[0] for row in cursor.fetchall()]
        has_mode_id = 'mode_id' in cols
        has_camera_id = 'camera_id' in cols

        if has_mode_id and not has_camera_id:
            return

        if not has_mode_id:
            cursor.execute("ALTER TABLE counter_shot_setup ADD COLUMN mode_id INT NULL AFTER id")
            if conn:
                conn.commit()

        if has_camera_id:
            # 1. Xóa các khóa ngoại gắn với camera_id
            try:
                cursor.execute("""
                    SELECT CONSTRAINT_NAME
                    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'counter_shot_setup'
                      AND COLUMN_NAME = 'camera_id'
                      AND REFERENCED_TABLE_NAME IS NOT NULL
                """)
                fks = [r[0] for r in cursor.fetchall()]
                for fk_name in fks:
                    try:
                        cursor.execute(f"ALTER TABLE counter_shot_setup DROP FOREIGN KEY `{fk_name}`")
                    except Exception as e_fk:
                        _log.debug("Drop FK %s on counter_shot_setup: %s", fk_name, e_fk)
            except Exception as e_qfk:
                _log.debug("Query FK camera_id on counter_shot_setup: %s", e_qfk)

            # 2. Xóa các index gắn với camera_id (bao gồm uq_camera_counter_setup)
            try:
                cursor.execute("SHOW INDEX FROM counter_shot_setup WHERE Column_name = 'camera_id'")
                idx_names = []
                for idx_row in cursor.fetchall():
                    k_name = idx_row[2]
                    if k_name and k_name != 'PRIMARY' and k_name not in idx_names:
                        idx_names.append(k_name)
                for k_name in idx_names:
                    try:
                        cursor.execute(f"ALTER TABLE counter_shot_setup DROP INDEX `{k_name}`")
                    except Exception as e_idx:
                        _log.debug("Drop INDEX %s on counter_shot_setup: %s", k_name, e_idx)
            except Exception as e_qidx:
                _log.debug("Query INDEX camera_id on counter_shot_setup: %s", e_qidx)

            # 3. Cho phép camera_id tạm thời NULL để chèn bản sao theo từng mode
            try:
                cursor.execute("ALTER TABLE counter_shot_setup MODIFY COLUMN camera_id INT NULL DEFAULT NULL")
            except Exception:
                pass

            # 4. Chuyển dữ liệu cũ theo camera_id sang từng mode_id thuộc camera đó
            try:
                cursor.execute("""
                    SELECT id, camera_id, setup_counter_shot, reset_counter, method_use,
                           increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected
                    FROM counter_shot_setup
                    WHERE camera_id IS NOT NULL AND mode_id IS NULL
                """)
                legacy_rows = cursor.fetchall()
                for row in legacy_rows:
                    row_id, cam_id, scs, rc, mu, inc_sig, rst_sig, meth_sig = row
                    cursor.execute("SELECT id FROM MODE_AUTO WHERE camera_id = %s ORDER BY id ASC", (cam_id,))
                    mode_rows = [r[0] for r in cursor.fetchall()]
                    if mode_rows:
                        cursor.execute(
                            "UPDATE counter_shot_setup SET mode_id = %s WHERE id = %s",
                            (mode_rows[0], row_id)
                        )
                        for extra_mid in mode_rows[1:]:
                            cursor.execute(
                                "SELECT id FROM counter_shot_setup WHERE mode_id = %s",
                                (extra_mid,)
                            )
                            if not cursor.fetchone():
                                cursor.execute("""
                                    INSERT INTO counter_shot_setup
                                        (mode_id, setup_counter_shot, reset_counter, method_use,
                                         increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected)
                                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                                """, (extra_mid, scs, rc, mu, inc_sig, rst_sig, meth_sig))
            except Exception as e_mig:
                _log.warning("Lỗi migrate dữ liệu counter_shot_setup sang mode_id: %s", e_mig)

            # Xóa các dòng mồ côi không ánh xạ được sang mode_id
            try:
                cursor.execute("DELETE FROM counter_shot_setup WHERE mode_id IS NULL")
            except Exception:
                pass

            # 5. Xóa cột camera_id cũ
            try:
                cursor.execute("ALTER TABLE counter_shot_setup DROP COLUMN camera_id")
            except Exception as e_drop:
                _log.warning("Không thể xóa cột camera_id khỏi counter_shot_setup: %s", e_drop)

        # 6. Chuẩn hóa cột mode_id, UNIQUE KEY và FOREIGN KEY
        try:
            cursor.execute("ALTER TABLE counter_shot_setup MODIFY COLUMN mode_id INT NOT NULL")
        except Exception:
            pass

        try:
            cursor.execute("SHOW INDEX FROM counter_shot_setup WHERE Key_name = 'uq_mode_counter_setup'")
            if not cursor.fetchone():
                cursor.execute("ALTER TABLE counter_shot_setup ADD UNIQUE KEY uq_mode_counter_setup (mode_id)")
        except Exception:
            pass

        try:
            cursor.execute("""
                SELECT CONSTRAINT_NAME
                FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = 'counter_shot_setup'
                  AND COLUMN_NAME = 'mode_id'
                  AND REFERENCED_TABLE_NAME = 'MODE_AUTO'
            """)
            if not cursor.fetchone():
                cursor.execute(
                    "ALTER TABLE counter_shot_setup ADD CONSTRAINT fk_counter_shot_mode_id "
                    "FOREIGN KEY (mode_id) REFERENCES MODE_AUTO(id) ON DELETE CASCADE"
                )
        except Exception:
            pass

        if conn:
            conn.commit()
        _log.info("Đã đồng bộ schema bảng counter_shot_setup sang mode_id thành công.")
    except Exception as e:
        _log.warning("[_ensure_counter_shot_setup_schema] Lỗi kiểm tra/migration schema: %s", e)


class SignalTableDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if isinstance(editor, QtWidgets.QLineEdit):
            editor.setAlignment(QtCore.Qt.AlignCenter)
            font = QtGui.QFont("Segoe UI", 11)
            font.setBold(True)
            editor.setFont(font)
        return editor

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        # Nếu là cột 3 (read_value_off), vẽ thêm đường viền dọc dày 3px ở cạnh phải của ô
        if index.column() == 3:
            painter.save()
            pen = QtGui.QPen(QtGui.QColor("#1A5276"), 3, QtCore.Qt.SolidLine)
            pen.setCapStyle(QtCore.Qt.SquareCap)
            painter.setPen(pen)
            x = option.rect.right()
            painter.drawLine(x, option.rect.top(), x, option.rect.bottom())
            painter.restore()


class SignalTableSeparatorFilter(QtCore.QObject):
    def __init__(self, table_widget):
        super().__init__(table_widget)
        self.table = table_widget

    def eventFilter(self, obj, event):
        res = super().eventFilter(obj, event)
        if event.type() == QtCore.QEvent.Paint:
            # Cột 3 là cột cuối cùng của nhóm READ ('read_value_off')
            col = 3
            if col < self.table.columnCount():
                if obj == self.table.viewport():
                    x = self.table.columnViewportPosition(col) + self.table.columnWidth(col) - 1
                    if 0 <= x <= self.table.viewport().width():
                        painter = QtGui.QPainter(self.table.viewport())
                        pen = QtGui.QPen(QtGui.QColor("#1A5276"), 3, QtCore.Qt.SolidLine)
                        painter.setPen(pen)
                        painter.drawLine(x, 0, x, self.table.viewport().height())
                        painter.end()
                elif obj == self.table.horizontalHeader().viewport():
                    header = self.table.horizontalHeader()
                    x = header.sectionViewportPosition(col) + header.sectionSize(col) - 1
                    if 0 <= x <= header.viewport().width():
                        painter = QtGui.QPainter(header.viewport())
                        pen = QtGui.QPen(QtGui.QColor("#1A5276"), 3, QtCore.Qt.SolidLine)
                        painter.setPen(pen)
                        painter.drawLine(x, 0, x, header.viewport().height())
                        painter.end()
        return res


class SignalTableHelper:
    def __init__(self, table_widget):
        self.table = table_widget
        self.rows = {}
        self.columns = {
            'address': 0,
            'read_register': 1,
            'read_value_on': 2,
            'read_value_off': 3,
            'write_register': 4,
            'write_value_on': 5,
            'write_value_off': 6
        }
        self.update_rows_mapping()
        self._init_table_style_and_formatting()

    def _init_table_style_and_formatting(self):
        self.delegate = SignalTableDelegate(self.table)
        self.table.setItemDelegate(self.delegate)
        self.separator_filter = SignalTableSeparatorFilter(self.table)
        self.table.viewport().installEventFilter(self.separator_filter)
        self.table.horizontalHeader().viewport().installEventFilter(self.separator_filter)
        self.table.itemChanged.connect(self._on_table_item_changed)
        self.format_all_table_items()

    def format_all_table_items(self):
        """Định dạng tất cả ô dữ liệu và header thành cỡ 11, in đậm, căn giữa."""
        self.table.blockSignals(True)
        try:
            # Định dạng Horizontal Header
            font_header = QtGui.QFont("Segoe UI", 11)
            font_header.setBold(True)
            for col in range(self.table.columnCount()):
                h_item = self.table.horizontalHeaderItem(col)
                if h_item:
                    h_item.setFont(font_header)
                    h_item.setTextAlignment(QtCore.Qt.AlignCenter)
                    # Gợi ý phân biệt nhóm trực quan bằng ToolTip và màu chữ
                    if col in [1, 2, 3]:
                        h_item.setToolTip("Khối ĐỌC tín hiệu từ PLC (READ)")
                        h_item.setForeground(QtGui.QBrush(QtGui.QColor("#0C4A6E"))) # Xanh dương đậm
                    elif col in [4, 5, 6]:
                        h_item.setToolTip("Khối GHI tín hiệu xuống PLC (WRITE)")
                        h_item.setForeground(QtGui.QBrush(QtGui.QColor("#7C2D12"))) # Cam đất/Đỏ gạch đậm

            # Định dạng Vertical Header (Tên tín hiệu)
            for row in range(self.table.rowCount()):
                v_item = self.table.verticalHeaderItem(row)
                if v_item:
                    v_item.setFont(font_header)

            # Định dạng tất cả các ô trong bảng
            font_cell = QtGui.QFont("Segoe UI", 11)
            font_cell.setBold(True)
            for row in range(self.table.rowCount()):
                for col in range(1, self.table.columnCount()):
                    item = self.table.item(row, col)
                    if not item:
                        item = QtWidgets.QTableWidgetItem("")
                        self.table.setItem(row, col, item)
                    item.setFont(font_cell)
                    item.setTextAlignment(QtCore.Qt.AlignCenter)
        finally:
            self.table.blockSignals(False)

    def _on_table_item_changed(self, item):
        """Tự động định dạng font 11 và căn giữa ngay khi có dữ liệu được nhập/thay đổi."""
        if item is None or item.column() == 0:
            return
        self.table.blockSignals(True)
        try:
            font = QtGui.QFont("Segoe UI", 11)
            font.setBold(True)
            item.setFont(font)
            item.setTextAlignment(QtCore.Qt.AlignCenter)
        finally:
            self.table.blockSignals(False)

    def update_rows_mapping(self):
        self.rows = {}
        for row in range(self.table.rowCount()):
            item = self.table.verticalHeaderItem(row)
            if item:
                self.rows[item.text().lower()] = row

    def get_value(self, signal_name, column_name):
        row = self.rows.get(signal_name.lower())
        col = self.columns.get(column_name.lower())
        if row is not None and col is not None:
            if col == 0:
                widget = self.table.cellWidget(row, col)
                return widget.currentText() if widget else ''
            item = self.table.item(row, col)
            return item.text() if item else ''
        return None

    def set_value(self, signal_name, column_name, value):
        row = self.rows.get(signal_name.lower())
        col = self.columns.get(column_name.lower())
        if row is not None and col is not None:
            if col == 0:
                widget = self.table.cellWidget(row, col)
                if widget:
                    widget.setCurrentText(str(value) if value is not None else "")
            else:
                item = self.table.item(row, col)
                if not item:
                    item = QtWidgets.QTableWidgetItem()
                    self.table.setItem(row, col, item)
                item.setText(str(value) if value is not None else "")
                font = QtGui.QFont("Segoe UI", 11)
                font.setBold(True)
                item.setFont(font)
                item.setTextAlignment(QtCore.Qt.AlignCenter)


class DataProcessSignal:

    def __init__(self,uic):
        self.uic = uic
        self.signal_table = SignalTableHelper(self.uic.tableWidget)
        self.mode_auto_id = None
        self.dict_mode_params = {}
        self.check_connect_plc = False
        self.is_connected_plc = None
        # self._setup_shotxmodel_table_style()
        self.uic.tableWidget.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.uic.tableWidget.customContextMenuRequested.connect(self.setup_context_menu)

        for row in range(self.uic.tableWidget.rowCount()):
            self._add_dma_combobox_to_row(row)

        self.generate_table()
        self.table_signal_up_to_selected_trigger_signals()
        self.program_signal_ready_mgr = ProgramSignalReadyManager(self.uic, self.signal_table, self)
        self.is_unlocked = False

        if hasattr(self.uic, 'gridLayout_32') and hasattr(self.uic, 'pushButton_admin'):
            if not hasattr(self.uic, 'pushButton_config_history'):
                self.uic.pushButton_config_history = QtWidgets.QPushButton(self.uic.scrollAreaWidgetContents)
                self.uic.pushButton_config_history.setMinimumSize(QtCore.QSize(0, 40))
                self.uic.pushButton_config_history.setMaximumSize(QtCore.QSize(180, 16777215))
                font = QtGui.QFont()
                font.setFamily("Segoe UI")
                font.setPointSize(10)
                font.setBold(True)
                self.uic.pushButton_config_history.setFont(font)
                self.uic.pushButton_config_history.setStyleSheet(pushButton_config_history_style)
                self.uic.pushButton_config_history.setToolTip("🕒 Xem Lịch Sử Cấu Hình, So Sánh Diff & Rollback PLC/Mode")
                icon_h = QtGui.QIcon()
                icon_h.addPixmap(QtGui.QPixmap(resource_path("module_3/assert/icon/history.png")), QtGui.QIcon.Normal, QtGui.QIcon.Off)
                self.uic.pushButton_config_history.setIcon(icon_h)
                self.uic.pushButton_config_history.setIconSize(QtCore.QSize(40, 40))
                admin_row_layout = QtWidgets.QHBoxLayout()
                admin_row_layout.setContentsMargins(0, 0, 0, 0)
                admin_row_layout.setSpacing(10)
                self.uic.gridLayout_32.removeWidget(self.uic.pushButton_admin)
                admin_row_layout.addWidget(self.uic.pushButton_admin)
                admin_row_layout.addWidget(self.uic.pushButton_config_history)
                admin_row_layout.addStretch()
                self.uic.gridLayout_32.addLayout(admin_row_layout, 2, 0, 1, 2)

        self.set_ui_enabled(False)
        self._setup_config_status_log_ui()

    def _setup_shotxmodel_table_style(self):
        if not hasattr(self.uic, 'tableWidget_shotxmodel') or self.uic.tableWidget_shotxmodel is None:
            return
        table = self.uic.tableWidget_shotxmodel
        table.setStyleSheet(setup_shotxmodel_table_style)

        # 2. Định dạng Font và Căn giữa cho Horizontal Header
        font_header = QtGui.QFont("Segoe UI", 11)
        font_header.setBold(True)
        for col in range(table.columnCount()):
            h_item = table.horizontalHeaderItem(col)
            if h_item:
                h_item.setFont(font_header)
                h_item.setTextAlignment(QtCore.Qt.AlignCenter)
                h_item.setForeground(QtGui.QBrush(QtGui.QColor("#1F4E78")))

        table.horizontalHeader().setDefaultSectionSize(140)
        if table.columnCount() >= 2:
            table.setColumnWidth(0, 130)
            table.setColumnWidth(1, 160)
        table.horizontalHeader().setStretchLastSection(True)
        table.verticalHeader().setDefaultSectionSize(38)

    def _create_model_combobox(self, current_val=None, num_models=None):
        """Tạo ComboBox Model chọn cho shotxmodel với font 11pt, căn giữa và style đẹp mắt."""
        combo = QtWidgets.QComboBox()
        if num_models is None:
            try:
                num_models = int(self.uic.comboBox_n_model.currentText())
            except Exception:
                num_models = 1
        combo.addItems([str(i + 1) for i in range(int(num_models))])
        if current_val is not None:
            combo.setCurrentText(str(current_val))
            
        combo.setStyleSheet(create_model_combobox)
        combo.setEditable(True)
        combo.lineEdit().setAlignment(QtCore.Qt.AlignCenter)
        combo.lineEdit().setReadOnly(True)
        font = QtGui.QFont("Segoe UI", 11)
        font.setBold(True)
        combo.lineEdit().setFont(font)
        return combo

    def _format_shotxmodel_table_items(self):
        """Định dạng toàn bộ item trong tableWidget_shotxmodel thành cỡ 11, in đậm, căn giữa."""
        if not hasattr(self.uic, 'tableWidget_shotxmodel') or self.uic.tableWidget_shotxmodel is None:
            return
        table = self.uic.tableWidget_shotxmodel
        font_header = QtGui.QFont("Segoe UI", 11)
        font_header.setBold(True)
        for col in range(table.columnCount()):
            h_item = table.horizontalHeaderItem(col)
            if h_item:
                h_item.setFont(font_header)
                h_item.setTextAlignment(QtCore.Qt.AlignCenter)
                h_item.setForeground(QtGui.QBrush(QtGui.QColor("#1F4E78")))

        font_cell = QtGui.QFont("Segoe UI", 11)
        font_cell.setBold(True)
        for row in range(table.rowCount()):
            v_item = table.verticalHeaderItem(row)
            if v_item:
                v_item.setFont(font_header)

            shot_item = table.item(row, 0)
            if shot_item:
                shot_item.setFont(font_cell)
                shot_item.setTextAlignment(QtCore.Qt.AlignCenter)

            widget = table.cellWidget(row, 1)
            if isinstance(widget, QtWidgets.QComboBox):
                widget.setFont(font_cell)
                if widget.lineEdit():
                    widget.lineEdit().setFont(font_cell)
                    widget.lineEdit().setAlignment(QtCore.Qt.AlignCenter)

            desc_item = table.item(row, 2)
            if desc_item:
                desc_item.setFont(font_cell)
                desc_item.setTextAlignment(QtCore.Qt.AlignCenter)

    def _setup_config_status_log_ui(self):
        if not hasattr(self.uic, 'groupBox_5'):
            return

        self.uic.groupBox_5.setTitle("PLC Configuration Status")

        # Xóa các item / spacer cũ trong gridLayout_4 nếu có
        if hasattr(self.uic, 'gridLayout_4') and self.uic.gridLayout_4:
            while self.uic.gridLayout_4.count():
                item = self.uic.gridLayout_4.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        # Tạo textBrowser_status_log động
        self.uic.textBrowser_status_log = QtWidgets.QTextBrowser(self.uic.groupBox_5)
        font = QtGui.QFont()
        font.setFamily("Segoe UI")
        font.setPointSize(10)
        self.uic.textBrowser_status_log.setFont(font)
        self.uic.textBrowser_status_log.setStyleSheet(setup_config_status_log_ui)
        self.uic.textBrowser_status_log.setObjectName("textBrowser_status_log")
        self.uic.gridLayout_4.addWidget(self.uic.textBrowser_status_log, 0, 0, 1, 1)

        # Gắn logger vào self.uic
        self.uic.config_logger = PLCConfigStatusLogger(self.uic.textBrowser_status_log)

    def _add_dma_combobox_to_row(self, row_index):
        combo = QtWidgets.QComboBox()
        combo.addItems(["DM", "MR", "R", "T", "C"])
        combo.setStyleSheet(add_dma_combobox_to_row)
        combo.setEditable(True)
        combo.lineEdit().setAlignment(QtCore.Qt.AlignCenter)
        combo.lineEdit().setReadOnly(True)
        font = QtGui.QFont("Segoe UI", 11)
        font.setBold(True)
        combo.lineEdit().setFont(font)
        
        self.uic.tableWidget.setCellWidget(row_index, 0, combo)

    def setup_context_menu(self, pos):
        menu = QtWidgets.QMenu()
        add_action = menu.addAction("Add Row")
        add_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/add_row.png"))))
        delete_action = menu.addAction("Delete Row")
        delete_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/x-button.png"))))
        refresh_action = menu.addAction("Refresh Table")
        refresh_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/arrow_tble.png"))))
        
        action = menu.exec_(self.uic.tableWidget.mapToGlobal(pos))
        
        if action == add_action:
            self.add_row()
        elif action == delete_action:
            self.delete_row()
        elif action == refresh_action:
            self.refresh_table()

    def refresh_table(self):
        self.generate_table()
        self.table_signal_up_to_selected_trigger_signals()

    def add_row(self):
        signal_name, ok = QtWidgets.QInputDialog.getText(None, "Add Row", "Enter new row name:")
        if ok and signal_name:
            if signal_name.lower() in self.signal_table.rows:
                QMessageBox.warning(None, "Warning", "Signal already exists!")
                return
            #nếu trong signal_name có khoảng cách giữa các chữ, báo lỗi
            if " " in signal_name:
                QMessageBox.warning(None, "Warning", "Signal name cannot contain spaces!")
                return
            # trong signal_name chỉ có số hoặc chữ và ký tự '_', ngoài ra sẽ báo lỗi:
            if not re.match(r"^[a-zA-Z0-9_]*$", signal_name):
                QMessageBox.warning(None, "Warning", "Signal name can only contain letters, numbers, and underscores!")
                return
                
            row_count = self.uic.tableWidget.rowCount()
            self.uic.tableWidget.insertRow(row_count)
            item = QtWidgets.QTableWidgetItem(signal_name)
            font = QtGui.QFont("Segoe UI", 11)
            font.setBold(True)
            item.setFont(font)
            self.uic.tableWidget.setVerticalHeaderItem(row_count, item)
            
            self._add_dma_combobox_to_row(row_count)
            for col in range(1, self.uic.tableWidget.columnCount()):
                empty_item = create_table_item("")
                self.uic.tableWidget.setItem(row_count, col, empty_item)
                
            self.signal_table.update_rows_mapping()
            self.signal_table.format_all_table_items()
            self.table_signal_up_to_selected_trigger_signals()

    def delete_row(self):
        current_row = self.uic.tableWidget.currentRow()
        if current_row >= 0:
            reply = QMessageBox.question(None, "Xóa Hàng", "Bạn có chắc chắn muốn xóa hàng này không?",
                                         QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply == QMessageBox.Yes:
                self.uic.tableWidget.removeRow(current_row)
                self.signal_table.update_rows_mapping()
                self.table_signal_up_to_selected_trigger_signals()
        else:
            QMessageBox.warning(None, "Cảnh báo", "Vui lòng chọn một hàng để xóa!")

    def load_register_name_line_code(self,cursor):
        Itemcode = self.uic.comboBox_Itemcode.currentText()
        try:
            cursor.execute("""
                    SELECT assign_register, value_bit_on, value_bit_off FROM ITEMS_CODE 
                    WHERE name_line_code = %s 
                """, (Itemcode,))
            if result := cursor.fetchone():
                register = result[0]
                value_bit_on = result[1]
                value_bit_off = result[2]
                self.uic.lineEdit_assign_itemcode_plc.setText(register)
                self.uic.comboBox_value_register_bit_on.setCurrentText(str(value_bit_on))
                self.uic.comboBox_value_register_bit_off.setCurrentText(str(value_bit_off))
            
        except mysql.connector.Error as error:
            QMessageBox.critical(None, "Error", f"Lỗi Load: {str(error)}")
            raise   

    def save_register_name_line_code(self,cursor,connect_db):
        if not self.check_permission_full_control():
            return
        Itemcode = self.uic.comboBox_Itemcode.currentText()
        assign_register = self.uic.lineEdit_assign_itemcode_plc.text()
        value_bit_on = self.uic.comboBox_value_register_bit_on.currentText()
        value_bit_off = self.uic.comboBox_value_register_bit_off.currentText()
        if not assign_register or assign_register == '':
            QMessageBox.warning(None, "Cảnh báo", f"Vui lòng nhập thanh ghi cho Mã hàng {Itemcode}")
            return

        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'

        reason_dlg = ChangeReasonDialog(
            current_user=curr_user,
            current_role=curr_role,
            context_info=f"Gán thanh ghi PLC cho Mã Hàng: {Itemcode}",
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return

        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        _ensure_value_bit_off_columns(cursor, connect_db)
        try:
            cursor.execute("""
                    SELECT id FROM ITEMS_CODE 
                    WHERE name_line_code = %s 
                """, (Itemcode,))
            if result := cursor.fetchone():
                cursor.execute("""
                            UPDATE ITEMS_CODE 
                            SET assign_register = %s, value_bit_on = %s, value_bit_off = %s 
                            WHERE name_line_code = %s 
                """, (assign_register, value_bit_on, value_bit_off, Itemcode))
                connect_db.connection.commit()

                try:
                    conn_raw = getattr(connect_db, 'connection', connect_db)
                    save_snapshot(
                        cursor=cursor,
                        connection=conn_raw,
                        scope_category='PLC_SETTINGS',
                        change_reason=f"Mã hàng '{Itemcode}': {change_reason}",
                        changed_by=curr_user,
                        user_role=curr_role,
                        is_golden=is_golden
                    )
                except Exception as e_snap:
                    pass

                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('item_code', 'success', f"Đã lưu thành công mã hàng '{Itemcode}' (Reg: {assign_register})")
                QMessageBox.information(None, "Thành công", f"Lưu thành công Ma hang {Itemcode} và ghi nhận lịch sử!")
            else:
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('item_code', 'error', f"Không tìm thấy mã hàng '{Itemcode}'")
                QMessageBox.critical(None, "Error", f"Khong tim thay Ma hang {Itemcode}")
        except mysql.connector.Error as error:
            connect_db.connection.rollback()
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('item_code', 'error', f"Lỗi lưu mã hàng: {str(error)}")
            QMessageBox.critical(None, "Error", f"Lỗi Update: {str(error)}")
            raise    

    def save_default_mode(self, cursor, connect_db, result_camera_id):
        if (camera_id := result_camera_id[0] if result_camera_id else None):
            mode_name = self.uic.comboBox_default_mode.currentText()
            cursor.execute("""
                SELECT id FROM DEFAULT_MODE_AUTO 
                WHERE camera_id = %s 
            """, (camera_id,))
            result = cursor.fetchone()
            if not result:
                cursor.execute("""
                    INSERT INTO DEFAULT_MODE_AUTO (mode_name, camera_id)
                    VALUES (%s, %s)
                """, (mode_name, camera_id))
                connect_db.connection.commit()
            else:
                cursor.execute("""
                    UPDATE DEFAULT_MODE_AUTO 
                    SET mode_name = %s 
                    WHERE camera_id = %s 
                """, (mode_name,camera_id))
                connect_db.connection.commit()

    def save_mode_auto(self, cursor, connect_db, item_code_id):
        if not self.check_permission_full_control():
            return
        camera_name = self.uic.comboBox_camera.currentText()
        register_mode = self.uic.lineEdit_register_mode.text()
        value_bit_on = self.uic.comboBox_value_mode_selector_bit_on.currentText()
        value_bit_off = self.uic.comboBox_value_mode_selector_bit_off.currentText()
        mode_name = self.uic.comboBox_mode_auto.currentText()

        if not register_mode or register_mode == '':
            QMessageBox.warning(None, "Cảnh báo", f"Vui lòng nhập thanh ghi cho chế độ {mode_name}")
            return

        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'
        context_str = f"Camera: {camera_name} | Mode: {mode_name} (Thiết định Mode Auto)"

        reason_dlg = ChangeReasonDialog(
            current_user=curr_user,
            current_role=curr_role,
            context_info=context_str,
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return

        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        try:
            _ensure_value_bit_off_columns(cursor, connect_db)
            cursor.execute("""
                        SELECT id FROM NUMS_CAMERA 
                        WHERE item_code_id = %s AND nums_camera = %s
                    """, (item_code_id, camera_name))
                
            result_camera_id = cursor.fetchone() 
            self.save_default_mode( cursor, connect_db,result_camera_id)
            if (camera_id := result_camera_id[0] if result_camera_id else None):
                cursor.execute("""
                    SELECT id FROM MODE_AUTO 
                    WHERE mode_name = %s AND camera_id = %s 
                """, (mode_name,camera_id))
                result = cursor.fetchone()
                if not result:
                    cursor.execute("""
                        INSERT INTO MODE_AUTO (mode_name, camera_id,assign_register,value_bit_on,value_bit_off)
                        VALUES (%s, %s, %s, %s, %s)
                    """, (mode_name, camera_id,register_mode,value_bit_on,value_bit_off))
                    cursor.execute("""
                        SELECT id FROM MODE_AUTO 
                        WHERE mode_name = %s AND camera_id = %s 
                        """, (mode_name,camera_id))
                    result = cursor.fetchone()
                else: 
                    cursor.execute("""
                    UPDATE MODE_AUTO 
                    SET assign_register = %s,value_bit_on = %s,value_bit_off = %s
                    WHERE  mode_name = %s AND camera_id = %s 
                """, (register_mode,value_bit_on,value_bit_off,mode_name,camera_id))

            self.mode_auto_id = result[0] if result else None
            connect_db.connection.commit()

            try:
                conn_raw = getattr(connect_db, 'connection', connect_db)
                save_snapshot(
                    cursor=cursor,
                    connection=conn_raw,
                    scope_category='MODE_AUTO',
                    change_reason=change_reason,
                    changed_by=curr_user,
                    camera_id=str(camera_name),
                    mode_id=self.mode_auto_id,
                    user_role=curr_role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                _log.error("Lỗi khi ghi snapshot MODE_AUTO: %s", e_snap)

            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('mode_auto', 'success', f"Đã lưu thành công Mode '{mode_name}'")
            QMessageBox.information(None, "Thành công", "Lưu thành công mode auto và ghi nhận lịch sử!")

        except mysql.connector.Error as error:
                connect_db.connection.rollback()
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('mode_auto', 'error', f"Lỗi lưu mode: {str(error)}")
                QMessageBox.critical(None, "Error", f"Lỗi Insert: {str(error)}")
                raise    
        
    def produce_mode_auto_id(self, cursor, connect_db, item_code_id, show_message=True):
        camera_name = self.uic.comboBox_camera.currentText()
        mode_name = self.uic.comboBox_mode_auto.currentText()
        cursor.execute("""
                    SELECT id FROM NUMS_CAMERA 
                    WHERE item_code_id = %s AND nums_camera = %s
                """, (item_code_id, camera_name))
            
        result_camera_id = cursor.fetchone()
        result = None
        camera_id = result_camera_id[0] if result_camera_id else None
        if camera_id:
            cursor.execute("""
                SELECT id FROM MODE_AUTO 
                WHERE mode_name = %s AND camera_id = %s
            """, (mode_name, camera_id))
            result = cursor.fetchone()
            if not result:
                if show_message:
                    QMessageBox.information(None, "Information", f"Mode {mode_name} is not exists ")
                return None
            
        return result[0] if result else None

    def save_values_signal_to_db_from_gui(self, cursor,connect_db,item_code_id):
        if not self.check_permission_full_control():
            return
        mode_auto_id = self.produce_mode_auto_id(cursor,connect_db,item_code_id)
        if mode_auto_id:
            from module_3.change_reason_dialog import ChangeReasonDialog
            from module_3.config_version_manager import save_snapshot

            curr_user = getattr(self, 'current_user', None) or 'Admin'
            curr_role = getattr(self, 'current_role', None) or 'full_control'
            camera_name = self.uic.comboBox_camera.currentText()
            mode_name = self.uic.comboBox_mode_auto.currentText()
            context_str = f"Camera: {camera_name} | Mode: {mode_name} (Bảng Tín Hiệu PLC)"

            reason_dlg = ChangeReasonDialog(
                current_user=curr_user,
                current_role=curr_role,
                context_info=context_str,
                parent=getattr(self.uic, 'centralwidget', None)
            )
            if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
                return

            change_reason, is_golden = reason_dlg.get_reason_and_golden()

            try:
                cursor.execute("""
                    DELETE FROM MODE_AUTO_SIGNAL WHERE mode_id = %s
                """, (mode_auto_id,))
                for signal_name in self.signal_table.rows.keys():
                    address = self.signal_table.get_value(signal_name, 'address')
                    read_register = self.signal_table.get_value(signal_name, 'read_register')
                    read_value_on = self.signal_table.get_value(signal_name, 'read_value_on')
                    read_value_off = self.signal_table.get_value(signal_name, 'read_value_off')
                    write_register = self.signal_table.get_value(signal_name, 'write_register')
                    write_value_on = self.signal_table.get_value(signal_name, 'write_value_on')
                    write_value_off = self.signal_table.get_value(signal_name, 'write_value_off')

                    cursor.execute("""
                        INSERT INTO MODE_AUTO_SIGNAL (
                            signal_name, address, read_register, 
                            read_value_on, read_value_off, write_register, write_value_on, write_value_off, mode_id
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, (
                        signal_name,
                        address if address else None,
                        read_register if read_register else None,
                        read_value_on if read_value_on else None,
                        read_value_off if read_value_off else None,
                        write_register if write_register else None,
                        write_value_on if write_value_on else None,
                        write_value_off if write_value_off else None,
                        mode_auto_id
                    ))
                connect_db.connection.commit()

                try:
                    conn_raw = getattr(connect_db, 'connection', connect_db)
                    save_snapshot(
                        cursor=cursor,
                        connection=conn_raw,
                        scope_category='MODE_AUTO',
                        change_reason=change_reason,
                        changed_by=curr_user,
                        camera_id=str(camera_name),
                        mode_id=mode_auto_id,
                        user_role=curr_role,
                        is_golden=is_golden
                    )
                except Exception as e_snap:
                    _log.error("Lỗi khi ghi snapshot MODE_AUTO_SIGNAL: %s", e_snap)

                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('signal_table', 'success', "Đã lưu thành công bảng tín hiệu PLC và ghi nhận lịch sử")
                QMessageBox.information(None, "Thành công", "Lưu thành công bảng tín hiệu PLC và ghi nhận lịch sử!")

            except Error as e:
                connect_db.connection.rollback()
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('signal_table', 'error', f"Lỗi MySQL: {e}")
                QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")

            except Exception as e:
                connect_db.connection.rollback()
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('signal_table', 'error', f"Lỗi: {e}")
                QMessageBox.critical(None, "Lỗi không xác định", str(e))

        else:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('signal_table', 'error', "Chưa lưu Mode Auto trước khi lưu tín hiệu")
            QMessageBox.critical(None, "Lỗi", f"Please Save Mode Auto Before Save Sinals Parameters")

    def load_values_signal_default_mode_from_db_up_to_gui(self,cursor,camera_id):
        
        cursor.execute("""
            SELECT mode_name FROM DEFAULT_MODE_AUTO
            WHERE camera_id = %s
        """, (camera_id,))
        result = cursor.fetchone()
        if result:
            mode_name = result[0]
            self.uic.comboBox_default_mode.setCurrentText(str(mode_name))
            self.uic.comboBox_mode_auto.setCurrentText(str(mode_name))

            cursor.execute("""
                SELECT id, assign_register FROM MODE_AUTO
                WHERE mode_name = %s AND camera_id = %s
            """, (mode_name, camera_id))

            result = cursor.fetchone()
            if result:
                self.uic.lineEdit_register_mode.setText(str(result[1]))
                mode_auto_id = result[0]
                cursor.execute("""
                    SELECT signal_name, address, read_register, 
                    read_value_on, read_value_off, write_register, write_value_on, write_value_off
                    FROM MODE_AUTO_SIGNAL
                    WHERE mode_id = %s
                """, (mode_auto_id,))
                rows = cursor.fetchall()
                for row in rows:
                    signal_name = row[0].lower()
                    if signal_name not in self.signal_table.rows:
                        row_count = self.uic.tableWidget.rowCount()
                        self.uic.tableWidget.insertRow(row_count)
                        item = QtWidgets.QTableWidgetItem(signal_name)
                        font = QtGui.QFont("Segoe UI", 11)
                        font.setBold(True)
                        item.setFont(font)
                        self.uic.tableWidget.setVerticalHeaderItem(row_count, item)
                        
                        self._add_dma_combobox_to_row(row_count)
                        for col in range(1, self.uic.tableWidget.columnCount()):
                            empty_item = create_table_item("")
                            self.uic.tableWidget.setItem(row_count, col, empty_item)
                        self.signal_table.update_rows_mapping()
                        self.table_signal_up_to_selected_trigger_signals()
                        
                for row in rows:
                    signal_name = row[0].lower()
                    for i, column_name in enumerate(self.signal_table.columns.keys()):
                        value = row[i + 1]
                        if value is not None:
                            self.signal_table.set_value(signal_name, column_name, value)
                
                self.signal_table.format_all_table_items()
                return mode_auto_id
            
    def load_params_signals_from_gui_mapping_db(self, cursor, camera_id, mode_name=None, show_message=True):
        if mode_name is None:
            mode_name = self.uic.comboBox_mode_auto.currentText()
        else:
            index = self.uic.comboBox_mode_auto.findText(str(mode_name))
            if index >= 0:
                self.uic.comboBox_mode_auto.blockSignals(True)
                self.uic.comboBox_mode_auto.setCurrentIndex(index)
                self.uic.comboBox_mode_auto.blockSignals(False)
            else:
                self.uic.comboBox_mode_auto.setCurrentText(str(mode_name))

        cursor.execute("""
                SELECT id, assign_register,value_bit_on,value_bit_off FROM MODE_AUTO
                WHERE mode_name = %s AND camera_id = %s
            """, (mode_name, camera_id))

        if result := cursor.fetchone():
            self.uic.lineEdit_register_mode.setText(str(result[1]))
            self.uic.comboBox_value_mode_selector_bit_on.setCurrentText(str(result[2]))
            self.uic.comboBox_value_mode_selector_bit_off.setCurrentText(str(result[3]))
            mode_auto_id = result[0]
            cursor.execute("""
                SELECT signal_name, address, read_register, 
                read_value_on, read_value_off, write_register, write_value_on, write_value_off
                FROM MODE_AUTO_SIGNAL
                WHERE mode_id = %s
            """, (mode_auto_id,))
            rows = cursor.fetchall()
            for row in range(self.uic.tableWidget.rowCount()):
                combo = self.uic.tableWidget.cellWidget(row, 0)
                if combo:
                    combo.setCurrentIndex(0)
                else:
                    self._add_dma_combobox_to_row(row)
                for col in range(1, self.uic.tableWidget.columnCount()):
                    self.uic.tableWidget.setItem(row, col, create_table_item(""))
                    
            for row in rows:
                signal_name = row[0].lower()
                if signal_name not in self.signal_table.rows:
                    row_count = self.uic.tableWidget.rowCount()
                    self.uic.tableWidget.insertRow(row_count)
                    item = QtWidgets.QTableWidgetItem(signal_name)
                    font = QtGui.QFont("Segoe UI", 11)
                    font.setBold(True)
                    item.setFont(font)
                    self.uic.tableWidget.setVerticalHeaderItem(row_count, item)
                    
                    self._add_dma_combobox_to_row(row_count)
                    for col in range(1, self.uic.tableWidget.columnCount()):
                        empty_item = create_table_item("")
                        self.uic.tableWidget.setItem(row_count, col, empty_item)
                    self.signal_table.update_rows_mapping()
                    self.table_signal_up_to_selected_trigger_signals()

            for row in rows:
                signal_name = row[0].lower()
                for i, column_name in enumerate(self.signal_table.columns.keys()):
                    value = row[i + 1]
                    if value is not None:
                        self.signal_table.set_value(signal_name, column_name, value)

            self.signal_table.format_all_table_items()
            return mode_auto_id if result else None
        else: 
            if show_message:
                QMessageBox.information(None, "Information", f"Mode {mode_name} is not exists ")
            else:
                _log.warning("Mode %s does not exist in MODE_AUTO for camera %s", mode_name, camera_id)
            return
        

    def get_dict_mode_params(self,cursor,camera_id):
        cursor.execute("""
                SELECT mode_name FROM MODE_AUTO
                WHERE camera_id = %s
            """, (camera_id,))

        if results := cursor.fetchall():
            for result in results:
                mode_name = result[0]
                cursor.execute("""
                    SELECT id, assign_register,value_bit_on,value_bit_off FROM MODE_AUTO
                    WHERE mode_name = %s AND camera_id = %s
                """, (mode_name, camera_id))

                if result := cursor.fetchone():
                    self.uic.lineEdit_register_mode.setText(str(result[1]))
                    self.uic.comboBox_value_mode_selector_bit_on.setCurrentText(str(result[2]))
                    self.uic.comboBox_value_mode_selector_bit_off.setCurrentText(str(result[3]))
                    mode_auto_id = result[0]
                    cursor.execute("""
                        SELECT signal_name, address, read_register, 
                        read_value_on, read_value_off, write_register, write_value_on, write_value_off
                        FROM MODE_AUTO_SIGNAL
                        WHERE mode_id = %s
                    """, (mode_auto_id,))
                    rows = cursor.fetchall()
                    for row in range(self.uic.tableWidget.rowCount()):
                        combo = self.uic.tableWidget.cellWidget(row, 0)
                        if combo:
                            combo.setCurrentIndex(0)
                        else:
                            self._add_dma_combobox_to_row(row)
                        for col in range(1, self.uic.tableWidget.columnCount()):
                            self.uic.tableWidget.setItem(row, col, create_table_item(""))
                            
                    for row in rows:
                        signal_name = row[0].lower()
                        if signal_name not in self.signal_table.rows:
                            row_count = self.uic.tableWidget.rowCount()
                            self.uic.tableWidget.insertRow(row_count)
                            item = QtWidgets.QTableWidgetItem(signal_name)
                            font = QtGui.QFont("Segoe UI", 11)
                            font.setBold(True)
                            item.setFont(font)
                            self.uic.tableWidget.setVerticalHeaderItem(row_count, item)
                            
                            self._add_dma_combobox_to_row(row_count)
                            for col in range(1, self.uic.tableWidget.columnCount()):
                                empty_item = create_table_item("")
                                self.uic.tableWidget.setItem(row_count, col, empty_item)
                            self.signal_table.update_rows_mapping()
                            self.table_signal_up_to_selected_trigger_signals()
                            
                    for row in rows:
                        signal_name = row[0].lower()
                        for i, column_name in enumerate(self.signal_table.columns.keys()):
                            value = row[i + 1]
                            if value is not None:
                                self.signal_table.set_value(signal_name, column_name, value)
                dict_params = self.get_db_params()
                self.dict_mode_params[mode_name] = {}
                self.dict_mode_params[mode_name]['values_signals'] = dict_params
                self.dict_mode_params[mode_name]['register_on'] = result[1]
            self.signal_table.format_all_table_items()
            return self.dict_mode_params
        else: 
            # QMessageBox.warning(None, "Warning", f"No mode found for camera {camera_id}\n Please setup mode in camera setting!")
            _log.warning(f"No mode found for camera {camera_id}")
            return
    
        
    def get_table_params(self):
        dict_params = {}
        for signal_name in self.signal_table.rows.keys():
            dict_params[signal_name] = {}
            for column_name in self.signal_table.columns.keys():
                dict_params[signal_name][column_name] = self.signal_table.get_value(signal_name, column_name)
        return dict_params
    

    def get_db_params(self):
        dict_params = {}
        for signal_name in self.signal_table.rows.keys():
            dict_params[signal_name] = {}
            for column_name in self.signal_table.columns.keys():
                dict_params[signal_name][column_name] = self.signal_table.get_value(signal_name, column_name)
        return dict_params
    
    
    def save_shotxmodel_to_db(self,cursor,connect_db,item_code_id):
        if not self.check_permission_full_control():
            return
        mode_auto_id = self.produce_mode_auto_id(cursor,connect_db,item_code_id)
        if mode_auto_id:
            from module_3.change_reason_dialog import ChangeReasonDialog
            from module_3.config_version_manager import save_snapshot

            curr_user = getattr(self, 'current_user', None) or 'Admin'
            curr_role = getattr(self, 'current_role', None) or 'full_control'
            camera_name = self.uic.comboBox_camera.currentText()
            mode_name = self.uic.comboBox_mode_auto.currentText()
            context_str = f"Camera: {camera_name} | Mode: {mode_name} (Bảng Shot x Model)"

            reason_dlg = ChangeReasonDialog(
                current_user=curr_user,
                current_role=curr_role,
                context_info=context_str,
                parent=getattr(self.uic, 'centralwidget', None)
            )
            if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
                return

            change_reason, is_golden = reason_dlg.get_reason_and_golden()

            try: 
                _ensure_shotxmodel_column(cursor, connect_db)
                cursor.execute("""
                    DELETE FROM SHOTXMODEL WHERE mode_id = %s
                """, (mode_auto_id,))

                row_count = self.uic.tableWidget_shotxmodel.rowCount()
                col_count = self.uic.tableWidget_shotxmodel.columnCount()
                list_insert = []

                for row in range(row_count):
                    row_data = {}
                    for col in range(col_count):
                        item = self.uic.tableWidget_shotxmodel.item(row, col)
                        if item is not None:
                            row_data[col] = item.text()
                        else:
                            widget = self.uic.tableWidget_shotxmodel.cellWidget(row, col)
                            if isinstance(widget, QComboBox):
                                row_data[col] = widget.currentText()
                    if row_data:
                        list_insert.append(row_data)
                _log.debug('list_insert: %s', list_insert)
                if list_insert:
                    insert_query = """
                        INSERT INTO SHOTXMODEL (shot, no_of_model, Discription, mode_id)
                        VALUES (%s, %s, %s, %s)
                    """
                    for row in list_insert:
                        shot = int(row.get(0, 0)) 
                        no_of_model = int(row.get(1, 0))  
                        discription = str(row.get(2, "") or "")
                        cursor.execute(insert_query, (shot, no_of_model, discription, mode_auto_id))
                    connect_db.connection.commit()

                    try:
                        conn_raw = getattr(connect_db, 'connection', connect_db)
                        save_snapshot(
                            cursor=cursor,
                            connection=conn_raw,
                            scope_category='MODE_AUTO',
                            change_reason=change_reason,
                            changed_by=curr_user,
                            camera_id=str(camera_name),
                            mode_id=mode_auto_id,
                            user_role=curr_role,
                            is_golden=is_golden
                        )
                    except Exception as e_snap:
                        _log.error("Lỗi khi ghi snapshot SHOTXMODEL: %s", e_snap)

                    if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                        self.uic.config_logger.set_status('shot_model', 'success', f"Đã lưu thành công bảng Shot x Model ({len(list_insert)} dòng)")
                    QMessageBox.information(None, "Thành công", "Lưu thành công shot link model và ghi nhận lịch sử!")

            except Error as e:
                connect_db.connection.rollback()
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('shot_model', 'error', f"Lỗi lưu Shot x Model: {e}")
                QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")

            except Exception as e:
                connect_db.connection.rollback()
                if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                    self.uic.config_logger.set_status('shot_model', 'error', f"Lỗi lưu Shot x Model: {e}")
                QMessageBox.critical(None, "Lỗi không xác định", str(e))

        else:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('shot_model', 'error', "Chưa lưu Mode Auto trước khi lưu Shot x Model")
            QMessageBox.critical(None, "Lỗi", f"Please Save Mode Auto Before Save Sinals Parameters")

    def load_shotxmodel_from_db(self,cursor,connect_db,mode_auto_id,num_models):
        try: 
            _ensure_shotxmodel_column(cursor, connect_db)
            query = """
                SELECT shot, no_of_model, Discription
                FROM SHOTXMODEL
                WHERE mode_id = %s
                ORDER BY shot ASC
            """
            cursor.execute(query, (mode_auto_id,))
            if results:=cursor.fetchall():
                self.uic.tableWidget_shotxmodel.setRowCount(len(results))
                self.uic.spinBox_num_shot.setValue(len(results))
                for row_index, row_vals in enumerate(results):
                    shot = row_vals[0]
                    no_of_model = row_vals[1]
                    discription = row_vals[2] if len(row_vals) > 2 and row_vals[2] is not None else ""
                    shot_item = create_table_item(str(shot))
                    self.uic.tableWidget_shotxmodel.setItem(row_index, 0, shot_item)
                    combo = self._create_model_combobox(current_val=no_of_model, num_models=num_models)
                    self.uic.tableWidget_shotxmodel.setCellWidget(row_index, 1, combo)
                    desc_item = create_table_item(str(discription))
                    self.uic.tableWidget_shotxmodel.setItem(row_index, 2, desc_item)
                self._format_shotxmodel_table_items()
        except Error as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"MySQL Error: {e}")

        except Exception as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi không xác định", str(e))

    def dict_shotxmodel(self):
        row_count = self.uic.tableWidget_shotxmodel.rowCount()
        row_data = {}
        for row in range(row_count):
            item = self.uic.tableWidget_shotxmodel.item(row,0)
            shot = item.text()
            widget_model = self.uic.tableWidget_shotxmodel.cellWidget(row, 1)
            if isinstance(widget_model, QComboBox):
                model = widget_model.currentText()
            row_data[shot] = model

        return row_count,row_data
    

    def collect_dict_from_mode_auto(self,cursor,camera_id):
        dict_mode = {}
        cursor.execute("""
                SELECT id,mode_name,assign_register,value_bit_on,value_bit_off FROM MODE_AUTO
                WHERE camera_id = %s
            """, (camera_id,))
    
        results = cursor.fetchall()
        if results:
            for result in results:
                data_mode={}
                mode_id = result[0]
                mode_name = result[1]
                dict_mode[mode_name] = {}
                assign = result[2]
                value_bit_on = result[3]
                value_bit_off = result[4]
                cursor.execute("""
                    SELECT index_user_selector,user_set_selector FROM USER_SET_CAMERA
                    WHERE mode_id = %s
                """, (mode_id,))
                results = cursor.fetchone()
                if results:
                    index_userset = results[0]
                    usersetselector = results[1]
                    data_mode['register']=assign
                    data_mode['value_bit_on']=value_bit_on
                    data_mode['value_bit_off']=value_bit_off
                    data_mode['usersetcamera']=usersetselector
                    data_mode['index']=index_userset
                    dict_mode[mode_name] = data_mode
                else:
                    index_userset = None
                    usersetselector = None
                    data_mode['register']=assign
                    data_mode['value_bit_on']=value_bit_on
                    data_mode['value_bit_off']=value_bit_off
                    data_mode['usersetcamera']=usersetselector
                    data_mode['index']=index_userset
                    dict_mode[mode_name] = data_mode
                    _log.warning(f'Non Initialized index_userset and usersetselector for {mode_name}!')
        else:
            _log.warning(f'Non Initialize mode auto!')
        return dict_mode
            
    def connect_plc(self, dict, connect_db=None):
        p1 = self.uic.lineEditIP1.text().strip()
        p2 = self.uic.lineEditIP2.text().strip()
        p3 = self.uic.lineEditIP3.text().strip()
        p4 = self.uic.lineEditIP4.text().strip()
        ipv4 = f"{p1}.{p2}.{p3}.{p4}"
        port = self.uic.lineEdit.text().strip() if hasattr(self.uic, 'lineEdit') else "8051"
        self.is_connected_plc = dict[self.uic.comboBox_type_dev.currentText()](ipv4, port)
        result_conn =  self.is_connected_plc.connect()
        if result_conn:
            self.uic.label_green_red.setStyleSheet("""
                background-color: green;
                border-radius: 15px;
            """)
            self.check_connect_plc = True
            if connect_db is not None:
                connect_db.driver_loader = self.is_connected_plc
        else:
            self.uic.label_green_red.setStyleSheet("""
                background-color: red;
                border-radius: 15px;
            """)

    def save_data_ipV4(self,cursor,connect_db):
        if self.check_connect_plc:
            p1 = self.uic.lineEditIP1.text().strip()
            p2 = self.uic.lineEditIP2.text().strip()
            p3 = self.uic.lineEditIP3.text().strip()
            p4 = self.uic.lineEditIP4.text().strip()
            ipv4 = f"{p1}.{p2}.{p3}.{p4}"
            port = self.uic.lineEdit.text().strip() if hasattr(self.uic, 'lineEdit') else "8051"
            cursor.execute("""DELETE FROM PLC_DATA """)
            cursor.execute("""
                    INSERT IGNORE INTO PLC_DATA (
                        ip_v4, port, type_dev, protocol
                    ) VALUES (%s, %s, %s, %s)
                """, (
                    ipv4,
                    port,
                    self.uic.comboBox_type_dev.currentText(),
                    self.uic.comboBox_protocol.currentText(),
                ))
            connect_db.connection.commit()
            QMessageBox.information(None, "Thành công", "Lưu thành công data PLC!")
        else:
            QMessageBox.critical(None, "Infor", f"Vui lòng test kết nối đến thiết bị PLC")
            return 
        
    def load_data_plc(self, cursor):
        try:
            cursor.execute("SELECT plc_module, ip_address_plc, port_plc, manual, automatic FROM DATA_IP_ADDRESS.INFOR_ADDRESS")
            result = cursor.fetchall()
            if not result:
                _log.warning("No PLC info found in DATA_IP_ADDRESS.INFOR_ADDRESS")
                return

            entry            = result[0]
            plc_module       = entry[0]
            ip_address_plc   = entry[1]
            port_plc         = entry[2]
            manual           = entry[3]
            automatic        = entry[4]
            self.uic.IPV4_PLC.setText(str(ip_address_plc))
            self.uic.comboBox_type_dev.setCurrentText(str(plc_module))
            self.uic.comboBox_protocol.setCurrentText(str(manual))
        except Exception as e:
            _log.error("Error in load_data_plc: %s", e)


    def save_all_data(self,cursor,connect_db,camera_id):
        if not self.check_permission_full_control():
            return

        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        user = getattr(self, 'current_user', None) or 'Admin'
        role = getattr(self, 'current_role', None) or 'full_control'
        reason_dlg = ChangeReasonDialog(
            current_user=user,
            current_role=role,
            context_info=f"PLC Transmission & Timing (Camera: {camera_id})",
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return
        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        try:
            self.save_signal_transmission_and_reception(cursor,connect_db,camera_id)
            self.save_signal_timing_config(cursor,connect_db,camera_id)
            self.save_program_signal_ready(cursor,connect_db,camera_id)

            try:
                conn_raw = getattr(connect_db, 'connection', connect_db)
                save_snapshot(
                    cursor=cursor,
                    connection=conn_raw,
                    scope_category='PLC_SETTINGS',
                    change_reason=change_reason,
                    changed_by=user,
                    camera_id=str(camera_id),
                    user_role=role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                pass

            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('transmission_timing', 'success', "Đã lưu thành công dữ liệu truyền nhận & timing và ghi nhận lịch sử")
        except Exception as e:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('transmission_timing', 'error', f"Lỗi lưu truyền nhận & timing: {str(e)}")

    def open_config_history(self, cursor=None, connect_db=None):
        """Mở cửa sổ Lịch Sử Cấu Hình, So Sánh Diff & Rollback cho PLC Settings & Mode Auto."""
        cur = cursor or getattr(self, 'cursor', None)
        conn = connect_db or getattr(self, 'connect_db', None)
        raw_conn = getattr(conn, 'connection', conn)
        
        if not cur or not raw_conn:
            QMessageBox.warning(None, "Cảnh báo", "Chưa kết nối cơ sở dữ liệu để xem lịch sử cấu hình!")
            return

        from module_3.config_history_dialog import ConfigHistoryDialog

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'
        cam_text = self.uic.comboBox_camera.currentText() if hasattr(self.uic, 'comboBox_camera') else ""

        dlg = ConfigHistoryDialog(
            cursor=cur,
            connection=raw_conn,
            current_user=curr_user,
            current_role=curr_role,
            initial_category='ALL',
            initial_camera_id=cam_text,
            initial_mode_id=getattr(self, 'mode_auto_id', None),
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            # Nếu vừa rollback thành công, reload lại dữ liệu PLC
            if cam_text:
                self.load_all_data(cur, cam_text)

    def load_all_data(self,cursor,camera_id):
        self.load_data_signal_transmission_and_reception(cursor,camera_id)
        self.load_signal_timing_config(cursor,camera_id)
        self.load_program_signal_ready(cursor,camera_id)

    def save_program_signal_ready(self, cursor, connect_db, camera_id):
        if hasattr(self, 'program_signal_ready_mgr') and self.program_signal_ready_mgr:
            return self.program_signal_ready_mgr.save_to_db(cursor, connect_db, camera_id)
        return False

    def load_program_signal_ready(self, cursor, camera_id):
        if hasattr(self, 'program_signal_ready_mgr') and self.program_signal_ready_mgr:
            return self.program_signal_ready_mgr.load_from_db(cursor, camera_id)
        return False


    def save_signal_transmission_and_reception(self, cursor, connect_db, camera_id):
        # Cấu hình map (phase, signal) với các UI Widget tương ứng
        configs = [
            ("before", "gate", self.uic.checkBox_join_gate_2, self.uic.spinBox_Ordinal_gate_2, self.uic.comboBox_value_gate_2),
            ("before", "busy", self.uic.checkBox_join_busy_2, self.uic.spinBox_Ordinal_busy_2, self.uic.comboBox_value_busy_2),
            ("before", "ready", self.uic.checkBox_join_ready_2, self.uic.spinBox_Ordinal_ready_2, self.uic.comboBox_value_ready_2),
            ("after", "gate", self.uic.checkBox_join_gate_3, self.uic.spinBox_Ordinal_gate_3, self.uic.comboBox_value_gate_3),
            ("after", "busy", self.uic.checkBox_join_busy_3, self.uic.spinBox_Ordinal_busy_3, self.uic.comboBox_value_busy_3),
            ("after", "ready", self.uic.checkBox_join_ready_3, self.uic.spinBox_Ordinal_ready_3, self.uic.comboBox_value_ready_3),
        ]

        try:
            cursor.execute("DELETE FROM signal_transmission_and_reception WHERE camera_id = %s", (camera_id,))
            
            sql_command = """
                INSERT INTO signal_transmission_and_reception
                    (camera_id, phase, signal_name, is_join, ordinal_number, value_reg)
                VALUES (%s, %s, %s, %s, %s, %s)
            """
            for phase, signal, chk_join, sp_ord, cb_val in configs:
                is_join = int(chk_join.isChecked())
                ordinal = sp_ord.value()
                val_text = cb_val.currentText().strip()
                value_reg = val_text if val_text else "0"
                
                cursor.execute(sql_command, (camera_id, phase, signal, is_join, ordinal, value_reg))

            connect_db.connection.commit()
            QMessageBox.information(None, "Thành công", "Lưu thành công data signal transmission and reception!")
        except Exception as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"Lỗi khi lưu data signal transmission: {e}")


    def load_data_signal_transmission_and_reception(self, cursor, camera_id):
        cursor.execute("""
            SELECT phase, signal_name, is_join, ordinal_number, value_reg
            FROM signal_transmission_and_reception
            WHERE camera_id = %s
        """, (camera_id,))
        rows = cursor.fetchall()
        if not rows:
            # QMessageBox.critical(None, "Notification", "Chưa thiết lập kết nối đến PLC load_data_signal_transmission_and_reception")
            _log.warning("Chưa thiết lập kết nối đến PLC load_data_signal_transmission_and_reception")
            return 

        ui_map = {
            ("before", "gate"): (self.uic.checkBox_join_gate_2, self.uic.spinBox_Ordinal_gate_2, self.uic.comboBox_value_gate_2),
            ("before", "busy"): (self.uic.checkBox_join_busy_2, self.uic.spinBox_Ordinal_busy_2, self.uic.comboBox_value_busy_2),
            ("before", "ready"): (self.uic.checkBox_join_ready_2, self.uic.spinBox_Ordinal_ready_2, self.uic.comboBox_value_ready_2),
            ("after", "gate"): (self.uic.checkBox_join_gate_3, self.uic.spinBox_Ordinal_gate_3, self.uic.comboBox_value_gate_3),
            ("after", "busy"): (self.uic.checkBox_join_busy_3, self.uic.spinBox_Ordinal_busy_3, self.uic.comboBox_value_busy_3),
            ("after", "ready"): (self.uic.checkBox_join_ready_3, self.uic.spinBox_Ordinal_ready_3, self.uic.comboBox_value_ready_3),
        }

        for phase, signal_name, is_join, ordinal_number, value_reg in rows:
            key = (phase, signal_name)
            if key in ui_map:
                chk_join, sp_ord, cb_val = ui_map[key]
                chk_join.setChecked(bool(is_join))
                sp_ord.setValue(int(ordinal_number))
            
                try:
                    val_int = int(value_reg)
                    if 0 <= val_int < cb_val.count():
                        cb_val.setCurrentIndex(val_int)
                except (ValueError, TypeError):
                    pass


    def save_signal_timing_config(self, cursor, connect_db, camera_id):
        configs = [
            ("before", "gate", self.uic.checkBox_before_gate_2, self.uic.checkBox_after_gate_2, self.uic.lineEdit_timer_gate_2),
            ("before", "busy", self.uic.checkBox_before_busy_2, self.uic.checkBox_after_busy_2, self.uic.lineEdit_timer_busy_2),
            ("before", "ready", self.uic.checkBox_before_ready_2, self.uic.checkBox_after_ready_2, self.uic.lineEdit_timer_ready_2),
            ("after", "gate", self.uic.checkBox_before_gate_3, self.uic.checkBox_after_gate_3, self.uic.lineEdit_timer_gate_3),
            ("after", "busy", self.uic.checkBox_before_busy_3, self.uic.checkBox_after_busy_3, self.uic.lineEdit_timer_busy_3),
            ("after", "ready", self.uic.checkBox_before_ready_3, self.uic.checkBox_after_ready_3, self.uic.lineEdit_timer_ready_3),
        ]
        
        def safe_float(text):
            try: return float(text) if text else 0.0
            except ValueError: return 0.0

        try:
            cursor.execute("DELETE FROM signal_timing_config WHERE camera_id = %s", (camera_id,))
            
            sql_command = """
                INSERT INTO signal_timing_config
                    (camera_id, phase, signal_name, delay_before, delay_after, timer_ms)
                VALUES (%s, %s, %s, %s, %s, %s)
            """
            for phase, signal, chk_bef, chk_aft, le_timer in configs:
                cursor.execute(sql_command, (
                    camera_id, phase, signal,
                    int(chk_bef.isChecked()),
                    int(chk_aft.isChecked()),
                    safe_float(le_timer.text())
                ))

            connect_db.connection.commit()
            QMessageBox.information(None, "Thành công", "Lưu thành công data signal timing config!")
        except Exception as e:
            connect_db.connection.rollback()
            QMessageBox.critical(None, "Lỗi", f"Lỗi khi lưu data signal timing config: {e}")


    def load_signal_timing_config(self, cursor, camera_id):
        cursor.execute("""
            SELECT phase, signal_name, delay_before, delay_after, timer_ms
            FROM signal_timing_config
            WHERE camera_id = %s
        """, (camera_id,))
        rows = cursor.fetchall()
        
        if not rows:
            # QMessageBox.critical(None, "Notification", "Chưa thiết lập kết nối đến PLC load_data_signal_timing_config")
            _log.warning("Chưa thiết lập kết nối đến PLC load_data_signal_timing_config")
            return 

        ui_map = {
            ("before", "gate"): (self.uic.checkBox_before_gate_2, self.uic.checkBox_after_gate_2, self.uic.lineEdit_timer_gate_2),
            ("before", "busy"): (self.uic.checkBox_before_busy_2, self.uic.checkBox_after_busy_2, self.uic.lineEdit_timer_busy_2),
            ("before", "ready"): (self.uic.checkBox_before_ready_2, self.uic.checkBox_after_ready_2, self.uic.lineEdit_timer_ready_2),
            ("after", "gate"): (self.uic.checkBox_before_gate_3, self.uic.checkBox_after_gate_3, self.uic.lineEdit_timer_gate_3),
            ("after", "busy"): (self.uic.checkBox_before_busy_3, self.uic.checkBox_after_busy_3, self.uic.lineEdit_timer_busy_3),
            ("after", "ready"): (self.uic.checkBox_before_ready_3, self.uic.checkBox_after_ready_3, self.uic.lineEdit_timer_ready_3),
        }

        for phase, signal_name, delay_before, delay_after, time_delay in rows:
            key = (phase, signal_name)
            if key in ui_map:
                chk_bef, chk_aft, le_timer = ui_map[key]
                chk_bef.setChecked(bool(delay_before))
                chk_aft.setChecked(bool(delay_after))
                le_timer.setText(str(time_delay))
        
        

    
    def check_permission_full_control(self) -> bool:
        """Kiểm tra quyền bắt buộc full_control hoặc Administrator để chỉnh sửa signal_transmission."""
        if not getattr(self, 'is_unlocked', False) or getattr(self, 'current_role', None) not in ('full_control', '__ADMIN__'):
            QtWidgets.QMessageBox.warning(
                getattr(self.uic, 'centralwidget', None),
                "Từ chối quyền hạn",
                "Giao diện Cài đặt Tín hiệu PLC (Signal Transmission) yêu cầu quyền [full_control] hoặc Quản trị viên (Administrator) mới được phép chỉnh sửa!\n\n"
                "Vui lòng nhấn nút ADMIN để đăng nhập với tài khoản có đủ quyền hạn."
            )
            return False
        return True

    def toggle_lock(self, cursor, connect_db):
        if getattr(self, 'is_unlocked', False):
            self.lock_gui(cursor, connect_db, method=False, boolen=False)
            self.is_unlocked = False
            self.current_role = None
            self.current_user = None
            self.uic.pushButton_admin.setText("")
        else:
            self.lock_gui(cursor, connect_db, method=True, boolen=True)

    def set_ui_enabled(self, enabled=False):
        widget_types = (
            QtWidgets.QPushButton, QtWidgets.QLineEdit, QtWidgets.QComboBox,
            QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox, QtWidgets.QCheckBox,
            QtWidgets.QRadioButton, QtWidgets.QSlider, QtWidgets.QListView,
            QtWidgets.QTreeView, QtWidgets.QTableView, QtWidgets.QTableWidget,
            QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit
        )
        for widget in self.uic.centralwidget.findChildren(widget_types):
            if widget != self.uic.pushButton_admin:
                widget.setEnabled(enabled)
        self.uic.pushButton_admin.setEnabled(True)
        if hasattr(self.uic, 'pushButton_config_history') and self.uic.pushButton_config_history:
            self.uic.pushButton_config_history.setEnabled(enabled)

        # Khóa/mở khóa scrollArea_ProgramSignalReady và toàn bộ phần tử con bên trong
        if hasattr(self.uic, 'scrollArea_ProgramSignalReady') and self.uic.scrollArea_ProgramSignalReady:
            self.uic.scrollArea_ProgramSignalReady.setEnabled(enabled)
            for child in self.uic.scrollArea_ProgramSignalReady.findChildren(QtWidgets.QWidget):
                child.setEnabled(enabled)

        if hasattr(self.uic, 'scrollAreaWidgetContents_2') and self.uic.scrollAreaWidgetContents_2:
            self.uic.scrollAreaWidgetContents_2.setEnabled(enabled)
            for child in self.uic.scrollAreaWidgetContents_2.findChildren(QtWidgets.QWidget):
                child.setEnabled(enabled)

        if hasattr(self.uic, 'pushButton_apply_setting_ProgramSignalReady') and self.uic.pushButton_apply_setting_ProgramSignalReady:
            self.uic.pushButton_apply_setting_ProgramSignalReady.setEnabled(enabled)
        if hasattr(self.uic, 'pushButton_load_setting_ProgramSignalReady') and self.uic.pushButton_load_setting_ProgramSignalReady:
            self.uic.pushButton_load_setting_ProgramSignalReady.setEnabled(enabled)

    def lock_gui(self, cursor, connect_db, method=False, boolen=False):
        try:
            if not method:
                self.set_ui_enabled(enabled=False)
                self.is_unlocked = False
                self.current_role = None
                self.current_user = None
                self.uic.pushButton_admin.setText("")
                if hasattr(self, 'tab_manager') and self.tab_manager:
                    self.tab_manager.set_all_tabs_enabled(False, role='read_only')
                return True

            from module_3.auth_dialog import EnterpriseAuthDialog
            dlg = EnterpriseAuthDialog(
                cursor=cursor,
                parent=getattr(self.uic, 'centralwidget', None),
                system_context="Cài Đặt Tín Hiệu PLC (Signal Transmission)"
            )
            if dlg.exec_() == QtWidgets.QDialog.Accepted:
                is_auth, username, role = dlg.get_auth_result()
                if not is_auth:
                    return False

                # ─────────────────────────────────────────────────────────────
                # QUY ĐỊNH BẮT BUỘC:
                # Đối với signal_transmission, bắt buộc user (ngoại trừ Administrator)
                # phải có quyền full_control mới được chỉnh sửa.
                # ─────────────────────────────────────────────────────────────
                if username == "__ADMIN__" or role == "full_control":
                    self.set_ui_enabled(enabled=True)
                    self.is_unlocked = True
                    self.current_user = username
                    self.current_role = "full_control"
                    self.uic.pushButton_admin.setText("")
                    if hasattr(self, 'tab_manager') and self.tab_manager:
                        self.tab_manager.set_all_tabs_enabled(True, role='full_control', username=username)

                    QtWidgets.QMessageBox.information(
                        self.uic.centralwidget,
                        "Mở khóa thành công (Full Control)",
                        f"Xác thực thành công cho tài khoản '{username}' [Toàn quyền].\n\n"
                        "Toàn bộ hệ thống (PLC Settings, Model, Camera Device, Mirror, Auto Logging) đã được MỞ KHÓA."
                    )
                    return True
                else:
                    # Trường hợp 'modify' hoặc 'read_only': Mặc dù đúng pass nhưng vẫn bị KHÓA
                    self.set_ui_enabled(enabled=False)
                    self.is_unlocked = False
                    self.current_user = username
                    self.current_role = role
                    self.uic.pushButton_admin.setText("")
                    if hasattr(self, 'tab_manager') and self.tab_manager:
                        self.tab_manager.set_all_tabs_enabled(False, role='read_only')
                    QtWidgets.QMessageBox.warning(
                        self.uic.centralwidget,
                        "Không đủ thẩm quyền chỉnh sửa",
                        f"Tài khoản '{username}' có quyền hạn [{role}].\n\n"
                        "LƯU Ý QUAN TRỌNG: Giao diện Cài đặt Tín hiệu PLC (Signal Transmission) bắt buộc phải có quyền [full_control] hoặc Quản trị viên (Administrator) mới được phép chỉnh sửa!\n\n"
                        "Giao diện tiếp tục được giữ ở trạng thái KHÓA an toàn."
                    )
                    return False
            else:
                return False
        except Exception as e:
            print("Error in lock_gui (signal_process):", e)
            import traceback
            traceback.print_exc()
            QtWidgets.QMessageBox.critical(None, "Lỗi khi mở form", str(e))
            return False

    def generate_table(self):
        num_shots = self.uic.spinBox_num_shot.value()
        self.uic.tableWidget_shotxmodel.setRowCount(num_shots)
        for row in range(num_shots):
            shot_item = create_table_item(str(row + 1))
            self.uic.tableWidget_shotxmodel.setItem(row, 0, shot_item)
            list_model = self._create_model_combobox()
            self.uic.tableWidget_shotxmodel.setCellWidget(row, 1, list_model)
            desc_item = create_table_item("")
            self.uic.tableWidget_shotxmodel.setItem(row, 2, desc_item)
        self._format_shotxmodel_table_items()




    def setup_counter_shot(self, cursor, connect_db, item_code_id):
        if not self.check_permission_full_control():
            return
        mode_auto_id = self.produce_mode_auto_id(cursor, connect_db, item_code_id)
        if not mode_auto_id:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('counter_shot', 'error', "Chưa lưu Mode Auto trước khi lưu Counter Shot")
            QMessageBox.critical(None, "Lỗi", "Vui lòng lưu Mode Auto trước khi thiết lập Counter Shot!")
            return

        is_check_pc = self.uic.radioButton_counter_pc.isChecked()
        is_check_plc = self.uic.radioButton_counter_plc.isChecked()
        is_check_plc_to_pc = self.uic.radioButton_condition_plc_pc.isChecked()

        is_check = 'PC'
        is_reset = 'RESET'
        method_use = 'Cycle'
        if is_check_pc:
            is_check = 'PC'
        elif is_check_plc:
            is_check = 'PLC'
        elif is_check_plc_to_pc:
            is_check = 'PLC_TO_PC'

        is_reset_counter = self.uic.radioButton_reset.isChecked()
        is_none_reset = self.uic.radioButton_none_reset.isChecked()

        is_cycle_shot = self.uic.radioButton_cycle_frame.isChecked()
        is_single_frame = self.uic.radioButton_single_frame.isChecked()

        if is_cycle_shot:
            method_use = 'Cycle'
        elif is_single_frame:
            method_use = 'Single'

        if is_reset_counter:
            is_reset = 'RESET'
        elif is_none_reset:
            is_reset = 'NONE_RESET'

        increment_counter_signal_selected = self.uic.comboBox_increment_counter_signal_selected.currentText()
        reset_counter_signal_selected = self.uic.comboBox_reset_counter_signal_selected.currentText()
        method_use_signal_selected = self.uic.comboBox_method_use_signal_selected.currentText()

        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'
        camera_name = self.uic.comboBox_camera.currentText()
        mode_name = self.uic.comboBox_mode_auto.currentText()

        reason_dlg = ChangeReasonDialog(
            current_user=curr_user,
            current_role=curr_role,
            context_info=f"Camera: {camera_name} | Mode: {mode_name} (Cấu hình Counter Shot)",
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return

        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        try:
            _ensure_counter_shot_setup_schema(cursor, connect_db)
            cursor.execute("DELETE FROM counter_shot_setup WHERE mode_id = %s", (mode_auto_id,))

            sql_command = """
                INSERT INTO counter_shot_setup
                    (mode_id, setup_counter_shot, reset_counter, method_use, increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """

            cursor.execute(sql_command, (mode_auto_id, is_check, is_reset, method_use, increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected))
            connect_db.connection.commit()

            try:
                conn_raw = getattr(connect_db, 'connection', connect_db)
                save_snapshot(
                    cursor=cursor,
                    connection=conn_raw,
                    scope_category='MODE_AUTO',
                    change_reason=f"Counter Shot ({mode_name}): {change_reason}",
                    changed_by=curr_user,
                    camera_id=str(camera_name),
                    mode_id=mode_auto_id,
                    user_role=curr_role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                _log.error("Lỗi khi ghi snapshot counter_shot_setup: %s", e_snap)

            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('counter_shot', 'success', f"Đã lưu thành công thiết lập Counter Shot ({mode_name} - {method_use})")
            QtWidgets.QMessageBox.information(None, "Thành công", f"Thiết lập counter shot cho mode '{mode_name}' thành công và ghi nhận lịch sử!")
        except Exception as e:
            if hasattr(connect_db, 'connection') and connect_db.connection:
                try:
                    connect_db.connection.rollback()
                except Exception:
                    pass
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('counter_shot', 'error', f"Lỗi thiết lập counter shot: {str(e)}")
            QtWidgets.QMessageBox.critical(None, "Lỗi khi thiết lập counter shot", str(e))

    def load_counter_shot(self, cursor, mode_auto_id=None, connect_db=None, item_code_id=None, show_message=False):
        try:
            _ensure_counter_shot_setup_schema(cursor, connect_db)
            if mode_auto_id is None and item_code_id is not None:
                mode_auto_id = self.produce_mode_auto_id(cursor, connect_db, item_code_id, show_message=show_message)
            if not mode_auto_id:
                return False

            cursor.execute("""
                SELECT setup_counter_shot, reset_counter, method_use,
                       increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected
                FROM counter_shot_setup
                WHERE mode_id = %s
            """, (mode_auto_id,))
            result = cursor.fetchone()
            if result:
                is_check, is_reset, method_use, increment_counter_signal_selected, reset_counter_signal_selected, method_use_signal_selected = result
                if is_check == 'PC':
                    self.uic.radioButton_counter_pc.setChecked(True)
                elif is_check == 'PLC':
                    self.uic.radioButton_counter_plc.setChecked(True)
                elif is_check == 'PLC_TO_PC':
                    self.uic.radioButton_condition_plc_pc.setChecked(True)

                if is_reset == 'RESET':
                    self.uic.radioButton_reset.setChecked(True)
                elif is_reset == 'NONE_RESET':
                    self.uic.radioButton_none_reset.setChecked(True)

                if method_use == 'Cycle':
                    self.uic.radioButton_cycle_frame.setChecked(True)
                elif method_use == 'Single':
                    self.uic.radioButton_single_frame.setChecked(True)

                if increment_counter_signal_selected is not None:
                    self.uic.comboBox_increment_counter_signal_selected.setCurrentText(str(increment_counter_signal_selected))
                if reset_counter_signal_selected is not None:
                    self.uic.comboBox_reset_counter_signal_selected.setCurrentText(str(reset_counter_signal_selected))
                if method_use_signal_selected is not None:
                    self.uic.comboBox_method_use_signal_selected.setCurrentText(str(method_use_signal_selected))
                return True
            else:
                if show_message:
                    mode_name = self.uic.comboBox_mode_auto.currentText()
                    QMessageBox.information(None, "Thông báo", f"Mode '{mode_name}' chưa có dữ liệu thiết lập Counter Shot trong CSDL.")
                return False
        except Exception as e:
            _log.error("[load_counter_shot] Lỗi khi tải counter_shot_setup (mode_auto_id=%s): %s", mode_auto_id, e)
            if show_message:
                QMessageBox.critical(None, "Lỗi khi tải Counter Shot", str(e))
            return False

    def table_signal_up_to_selected_trigger_signals(self):
        current_text = self.uic.comboBox_set_trigger_automatic.currentText()
        self.uic.comboBox_set_trigger_automatic.clear()
        
        for row in range(self.uic.tableWidget.rowCount()):
            item = self.uic.tableWidget.verticalHeaderItem(row)
            if item:
                self.uic.comboBox_set_trigger_automatic.addItem(item.text())
                self.uic.comboBox_set_trigger_mirror.addItem(item.text())
                self.uic.comboBox_set_trigger_logging.addItem(item.text())
                self.uic.comboBox_set_component_automatic.addItem(item.text())
                self.uic.comboBox_set_component_mirror.addItem(item.text())
                self.uic.comboBox_set_component_logging.addItem(item.text())
                self.uic.comboBox_set_completed_automatic.addItem(item.text())
                self.uic.comboBox_set_completed_mirror.addItem(item.text())
                self.uic.comboBox_set_completed_logging.addItem(item.text())
                self.uic.comboBox_increment_counter_signal_selected.addItem(item.text())
                self.uic.comboBox_reset_counter_signal_selected.addItem(item.text())
                self.uic.comboBox_method_use_signal_selected.addItem(item.text())
                
        index = self.uic.comboBox_set_trigger_automatic.findText(current_text)
        if index >= 0:
            self.uic.comboBox_set_trigger_automatic.setCurrentIndex(index)
        if hasattr(self, 'program_signal_ready_mgr') and self.program_signal_ready_mgr:
            self.program_signal_ready_mgr.refresh_available_signals()           

    MAPPING_MODE_NAMES = ('automatic', 'mirror', 'logging')

    def _mapping_mode_widgets(self, mode_name):
        return {
            'mapping_mode':     getattr(self.uic, f'comboBox_{mode_name}_mode'),
            'trigger_selected': getattr(self.uic, f'comboBox_set_trigger_{mode_name}'),
            'component':        getattr(self.uic, f'comboBox_set_component_{mode_name}'),
            'completed':        getattr(self.uic, f'comboBox_set_completed_{mode_name}'),
        }

    def save_mapping_mode(self, cursor, connect_db, camera_id):
        if not self.check_permission_full_control():
            return

        from module_3.change_reason_dialog import ChangeReasonDialog
        from module_3.config_version_manager import save_snapshot

        curr_user = getattr(self, 'current_user', None) or 'Admin'
        curr_role = getattr(self, 'current_role', None) or 'full_control'

        reason_dlg = ChangeReasonDialog(
            current_user=curr_user,
            current_role=curr_role,
            context_info=f"Cấu hình Mapping Mode (Camera: {camera_id})",
            parent=getattr(self.uic, 'centralwidget', None)
        )
        if reason_dlg.exec_() != QtWidgets.QDialog.Accepted:
            return

        change_reason, is_golden = reason_dlg.get_reason_and_golden()

        try:
            cursor.execute("DELETE FROM setup_mapping_mode WHERE camera_id = %s", (camera_id,))
            sql_command = """
                INSERT INTO setup_mapping_mode
                    (camera_id, mode_name, mapping_mode, trigger_selected, component, completed)
                VALUES (%s, %s, %s, %s, %s, %s)
            """
            for mode_name in self.MAPPING_MODE_NAMES:
                w = self._mapping_mode_widgets(mode_name)
                cursor.execute(sql_command, (
                    camera_id,
                    mode_name,
                    w['mapping_mode'].currentText(),
                    w['trigger_selected'].currentText(),
                    w['component'].currentText(),
                    w['completed'].currentText(),
                ))
            connect_db.connection.commit()

            try:
                conn_raw = getattr(connect_db, 'connection', connect_db)
                save_snapshot(
                    cursor=cursor,
                    connection=conn_raw,
                    scope_category='PLC_SETTINGS',
                    change_reason=f"Mapping Mode: {change_reason}",
                    changed_by=curr_user,
                    camera_id=str(camera_id),
                    user_role=curr_role,
                    is_golden=is_golden
                )
            except Exception as e_snap:
                pass

            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('mapping_mode', 'success', "Đã lưu thành công thiết lập Mapping Mode")
            QtWidgets.QMessageBox.information(None, "Thành công", "Thiết lập Mapping Mode thành công và ghi nhận lịch sử!")
        except Exception as e:
            if hasattr(self.uic, 'config_logger') and self.uic.config_logger:
                self.uic.config_logger.set_status('mapping_mode', 'error', f"Lỗi Mapping Mode: {str(e)}")
            QtWidgets.QMessageBox.critical(None, "Lỗi khi thiết lập Mapping Mode", str(e))

    def load_mapping_mode(self, cursor, camera_id):
        cursor.execute(
            "SELECT mode_name, mapping_mode, trigger_selected, component, completed "
            "FROM setup_mapping_mode WHERE camera_id = %s", (camera_id,))
        rows = cursor.fetchall()
        list_mode = {
            name: {'mapping_mode': None, 'trigger_selected': None, 'component': None, 'completed': None}
            for name in self.MAPPING_MODE_NAMES
        }

        for mode_name, mapping_mode, trigger_selected, component, completed in rows:
            if mode_name not in list_mode:
                continue
            values = {
                'mapping_mode': mapping_mode,
                'trigger_selected': trigger_selected,
                'component': component,
                'completed': completed,
            }
            widgets = self._mapping_mode_widgets(mode_name)
            for field, value in values.items():
                if value:
                    widgets[field].setCurrentText(value)
            list_mode[mode_name] = values

        return list_mode


        
