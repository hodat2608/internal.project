
from module_1.layout_cameratab import Ui_MainWindow as Ui_CameraTab
from module_1.layout_modeltab import Ui_MainWindow as Ui_ModelTab
from PyQt5.QtWidgets import QMessageBox
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QLineEdit, 
                             QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, 
                             QFrame, QComboBox, QScrollArea, QMessageBox, QSpinBox,
                             QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
                             QGroupBox)
from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QFont, QIcon, QPixmap
from module_1.mysql_connector import Ui_MainWindow as Ui_MySQLConnector
import mysql.connector
from mysql.connector import Error
from module_1.database import Connect2Mysql
from module_1.confirm_dataset import Ui_MainWindow as FormConfirmTable
from module_1.config_editor import ItemCodeConfigEditor
from module_1.add_itemcode_dialog import AddItemCodeDialog
from module_3.main_thread import intermediate_layer
import sys,datetime
import queue
from PyQt5.QtCore import QTimer
from PyQt5 import QtCore, QtGui, QtWidgets
from app_logger.app_logger import get_logger as _get_logger, open_log_window
from module_1.root_path import resource_path

_log = _get_logger('module_1.main_core')
class core: 
    def __init__(self, connect, ui_db, ui, main_core):
        self.dict_list_line = {}
        self.connect = connect
        self.ui_db = ui_db
        self.main_core = main_core
        self.ui = ui
        self._mode_init = 0

    @property
    def connection(self):
        """Lấy kết nối MySQL chuẩn trực tiếp từ main_core (lõi database của chương trình), fallback sang connect nếu có."""
        if self.main_core and getattr(self.main_core, 'connection', None) is not None:
            return self.main_core.connection
        if self.connect and getattr(self.connect, 'connection', None) is not None:
            return self.connect.connection
        return None

    @property
    def mode_init(self):
        if self.main_core and hasattr(self.main_core, 'mode_init'):
            return self.main_core.mode_init
        return self._mode_init

    @mode_init.setter
    def mode_init(self, value):
        self._mode_init = value

    def update_menu(self):
        if self.connection is None:
            _log.warning('[core.update_menu] Database connection is not connected')
            return
        db_submenu = QtWidgets.QMenu()
        cursor = None
        try:
            cursor = self.connection.cursor()
            self.cursor = cursor
            cursor.execute("SHOW DATABASES") 
            databases = cursor.fetchall()
            system_dbs = {'information_schema', 'mysql', 'performance_schema', 'sys'}

            for db_name in databases:
                db_name_str = db_name[0]
                if db_name_str.lower() in system_dbs:
                    continue

                QtWidgets.QAction(db_name_str, db_submenu)
                # Trỏ thẳng vào database kiểm tra bảng mà không cần lệnh USE
                cursor.execute(f"SHOW TABLES IN `{db_name_str}`")
                tables = cursor.fetchall()
                for table in tables:
                    if table[0].lower() == 'items_code':
                        # Trỏ thẳng vào bảng db_name_str.ITEMS_CODE
                        cursor.execute(f"SELECT name_line_code FROM `{db_name_str}`.ITEMS_CODE")
                        item_codes = cursor.fetchall()
                        item_code_submenu = QtWidgets.QMenu(f"{db_name_str.upper()}", db_submenu)
                        item_code_submenu.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/server.png"))))
                        delete_db_action = QtWidgets.QAction("Delete", item_code_submenu)
                        delete_db_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/garbage.png"))))
                        delete_db_action.triggered.connect(lambda checked=False, db=db_name_str: self.delete_database(db))
                        add_itemcode_db_action = QtWidgets.QAction("Add Item", item_code_submenu)
                        add_itemcode_db_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/add_database.png"))))
                        add_itemcode_db_action.triggered.connect(lambda checked=False, db=db_name_str: self.add_itemcode(db))
                        item_code_submenu.addAction(delete_db_action)
                        item_code_submenu.addAction(add_itemcode_db_action)
                        item_code_submenu.addSeparator()
                        for item_code in item_codes:
                            item_menu = QtWidgets.QMenu(f"{item_code[0]}", item_code_submenu)
                            item_menu.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/label.png"))))
                            open_action = QtWidgets.QAction("Open", item_menu)
                            open_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/check.png"))))
                            open_action.triggered.connect(lambda checked=False, code=item_code[0], db=db_name_str: self.open_pyuic6(code, db))
                            item_menu.addAction(open_action)
                            edit_action = QtWidgets.QAction("Edit Configuration", item_menu)
                            edit_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/edit.png"))))
                            edit_action.triggered.connect(lambda checked=False, code=item_code[0], db=db_name_str: self.open_config_editor(code, db))
                            item_menu.addAction(edit_action)
                            delete_action = QtWidgets.QAction("Delete", item_menu)
                            delete_action.setIcon(QtGui.QIcon(QtGui.QPixmap(resource_path("module_3/assert/icon/garbage.png"))))
                            delete_action.triggered.connect(lambda checked=False, code=item_code[0], db=db_name_str: self.delete_item_code(code, db))
                            item_menu.addAction(delete_action)
                            item_code_submenu.addMenu(item_menu)
                        db_submenu.addMenu(item_code_submenu)
            self.ui_db.actionDevice_Name.setMenu(db_submenu)
        except Exception as e:
            _log.error("Error in update_menu: %s", e)
        finally:
            if cursor:
                try:
                    cursor.close()
                except Exception:
                    pass

    def query_device(self, event=None):
        self.update_menu()
        if event is not None:
            if hasattr(event, 'close'):
                event.close()
            elif hasattr(event, 'accept'):
                event.accept()

    def _cleanup_saved_defaults(self, cursor, db_name: str, item_codes=None, delete_all_for_db: bool = False):
        """
        Dọn sạch các bản ghi tham chiếu cũ trong `ITEM_CODE_SAVE`.`DATA_SAVE_DEFAULT`,
        `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` và file cache local khi xóa Database hoặc Item Code.
        """
        db_str = str(db_name or '').strip()
        codes = {str(c).strip() for c in (item_codes or []) if c is not None and str(c).strip()}
        had_default_for_db = False

        # 1. Dọn ITEM_CODE_SAVE.DATA_SAVE_DEFAULT
        try:
            cursor.execute("SHOW TABLES FROM `ITEM_CODE_SAVE` LIKE 'DATA_SAVE_DEFAULT'")
            if cursor.fetchone():
                if delete_all_for_db:
                    cursor.execute(
                        "SELECT name_item_code FROM `ITEM_CODE_SAVE`.`DATA_SAVE_DEFAULT` WHERE LOWER(name_line) = LOWER(%s)",
                        (db_str,)
                    )
                    for row in cursor.fetchall():
                        had_default_for_db = True
                        if row and row[0]:
                            codes.add(str(row[0]).strip())
                    cursor.execute(
                        "DELETE FROM `ITEM_CODE_SAVE`.`DATA_SAVE_DEFAULT` WHERE LOWER(name_line) = LOWER(%s)",
                        (db_str,)
                    )
                elif codes:
                    placeholders = ', '.join(['%s'] * len(codes))
                    cursor.execute(
                        f"DELETE FROM `ITEM_CODE_SAVE`.`DATA_SAVE_DEFAULT` "
                        f"WHERE LOWER(name_line) = LOWER(%s) AND name_item_code IN ({placeholders})",
                        (db_str, *tuple(codes))
                    )
        except Exception as e:
            _log.warning("[_cleanup_saved_defaults] Lỗi dọn DATA_SAVE_DEFAULT cho '%s': %s", db_str, e)

        # 2. Dọn ITEM_CODE_SAVE.CAMERA_MODE_SAVE_DEFAULT
        try:
            cursor.execute("SHOW TABLES FROM `ITEM_CODE_SAVE` LIKE 'CAMERA_MODE_SAVE_DEFAULT'")
            if cursor.fetchone():
                if codes:
                    placeholders = ', '.join(['%s'] * len(codes))
                    cursor.execute(
                        f"DELETE FROM `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` WHERE item_code IN ({placeholders})",
                        tuple(codes)
                    )
                if delete_all_for_db and had_default_for_db:
                    # Nếu bản ghi default trước đó trỏ đúng vào DB bị xóa nhưng item_code rỗng
                    cursor.execute("DELETE FROM `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` WHERE item_code = '' OR item_code IS NULL")
        except Exception as e:
            _log.warning("[_cleanup_saved_defaults] Lỗi dọn CAMERA_MODE_SAVE_DEFAULT cho '%s': %s", db_str, e)

        # 3. Dọn file cache local camera_mode_save_default.json nếu có
        try:
            import json, os
            cache_file = os.path.join(os.getcwd(), 'System_Logs', 'camera_mode_save_default.json')
            if os.path.exists(cache_file) and (codes or (delete_all_for_db and had_default_for_db)):
                with open(cache_file, 'r', encoding='utf-8') as f:
                    cache_data = json.load(f)
                if isinstance(cache_data, dict):
                    changed = False
                    for k in list(cache_data.keys()):
                        v = cache_data.get(k)
                        v_code = str(v.get('item_code', '')).strip() if isinstance(v, dict) else ''
                        if (v_code in codes) or (delete_all_for_db and had_default_for_db and v_code == ''):
                            del cache_data[k]
                            changed = True
                    if changed:
                        with open(cache_file, 'w', encoding='utf-8') as f:
                            json.dump(cache_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            _log.debug("[_cleanup_saved_defaults] Lỗi dọn cache local: %s", e)

    def delete_database(self, db):
        confirm = QtWidgets.QMessageBox.warning(None, "CẢNH BÁO NGUY HIỂM", 
            f"Bạn đang yêu cầu XÓA TOÀN BỘ Database '{db}'.\nTất cả dữ liệu, các bảng và mã hàng trong Database này sẽ bị XÓA VĨNH VIỄN!\n\nBạn có CHẮC CHẮN muốn xóa không?", 
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        
        if confirm == QtWidgets.QMessageBox.Yes:
            cursor = None
            try:
                if self.connection is None:
                    QtWidgets.QMessageBox.critical(None, "Lỗi", "Chưa kết nối Database!")
                    return
                from module_3.task_calculator_db import _db_lock, ensure_connection_alive
                with _db_lock:
                    ensure_connection_alive(self.connection)
                    cursor = self.connection.cursor()
                    # Thu thập toàn bộ mã hàng thuộc DB trước khi DROP để dọn sạch bảng lưu mặc định
                    db_item_codes = []
                    try:
                        cursor.execute(f"SHOW TABLES FROM `{db}` LIKE 'ITEMS_CODE'")
                        if cursor.fetchone():
                            cursor.execute(f"SELECT name_line_code FROM `{db}`.`ITEMS_CODE`")
                            db_item_codes = [r[0] for r in cursor.fetchall() if r and r[0]]
                    except Exception:
                        pass

                    cursor.execute(f"DROP DATABASE `{db}`")
                    self._cleanup_saved_defaults(cursor, db, item_codes=db_item_codes, delete_all_for_db=True)
                    self.connection.commit()

                # Cập nhật lại cache dict_list_line nếu đang có trong main_core
                if self.main_core and isinstance(getattr(self.main_core, 'dict_list_line', None), dict):
                    for k in list(self.main_core.dict_list_line.keys()):
                        if str(k).lower() == str(db).lower():
                            del self.main_core.dict_list_line[k]

                QtWidgets.QMessageBox.information(None, "Thành công", f"Đã xóa hoàn toàn Database '{db}' và dọn dữ liệu mặc định liên quan.")
                self.update_menu()
            except Exception as e:
                QtWidgets.QMessageBox.critical(None, "Lỗi", f"Không thể xóa Database: {e}")
            finally:
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass

    def delete_item_code(self, code, db):
        confirm = QtWidgets.QMessageBox.question(None, "Xác nhận xóa", 
            f"Bạn có chắc chắn muốn xóa mã hàng '{code}' khỏi Database '{db}' không?\nLưu ý: Thao tác này sẽ xóa vĩnh viễn trong CSDL!", 
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        
        if confirm == QtWidgets.QMessageBox.Yes:
            cursor = None
            try:
                if self.connection is None:
                    QtWidgets.QMessageBox.critical(None, "Lỗi", "Chưa kết nối Database!")
                    return
                from module_3.task_calculator_db import _db_lock, ensure_connection_alive
                with _db_lock:
                    ensure_connection_alive(self.connection)
                    cursor = self.connection.cursor()
                    # Trỏ thẳng vào bảng db.ITEMS_CODE không dùng USE
                    cursor.execute(f"DELETE FROM `{db}`.ITEMS_CODE WHERE name_line_code = %s", (code,))
                    self._cleanup_saved_defaults(cursor, db, item_codes=[code], delete_all_for_db=False)
                    self.connection.commit()
                QtWidgets.QMessageBox.information(None, "Thành công", f"Đã xóa thành công mã hàng '{code}'.")
                self.update_menu()
            except Exception as e:
                QtWidgets.QMessageBox.critical(None, "Lỗi", f"Không thể xóa mã hàng: {e}")
            finally:
                if cursor:
                    try:
                        cursor.close()
                    except Exception:
                        pass

    def open_pyuic6(self, i_code, db):
        from app_utils.progress_bar import AppProgressBar
        
        progress = AppProgressBar(message="Đang khởi tạo giao diện...")
            
        date_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.main_core and hasattr(self.main_core, 'write_data_save_default'):
            self.main_core.write_data_save_default(date_time, i_code, db)
            
        if hasattr(self, 'pyuic6_instance') and self.pyuic6_instance:
            try:
                self.pyuic6_instance.Close_window()
            except Exception:
                pass
            
        self.pyuic6_instance = intermediate_layer(i_code, db, self.main_core, self.mode_init, progress_callback=progress.update_progress)
        
        progress.close()

    def open_config_editor(self, item_code: str, db_name: str):
        """Mở cửa sổ chỉnh sửa cấu hình cho item_code đã chọn."""
        try:
            # Giữ reference để tránh garbage collect
            if not hasattr(self, '_config_editor_windows'):
                self._config_editor_windows = []

            editor = ItemCodeConfigEditor(
                connection=self.connection,
                db_name=db_name,
                item_code=item_code,
            )
            editor.show()
            self._config_editor_windows.append(editor)

            # Xóa instance khỏi list khi cửa sổ đóng để tránh memory leak
            editor.destroyed.connect(
                lambda: self._config_editor_windows.remove(editor)
                if editor in self._config_editor_windows else None
            )
        except Exception as e:
            _log.error("Error opening config editor: %s", e)
            QtWidgets.QMessageBox.critical(None, "Lỗi", f"Không thể mở cửa sổ chỉnh sửa:\n{e}")

    def add_itemcode(self, db_name: str):
        """Mở dialog thêm mã hàng mới (Custom hoặc Copy)."""
        try:
            dlg = AddItemCodeDialog(
                connection=self.connection,
                db_name=db_name,
                parent=None,
            )

            # Sau khi thêm thành công → refresh menu và (nếu Custom) mở config editor
            def _on_added(name: str, item_id: int, mode: str):
                self.update_menu()
                if mode == 'custom':
                    self.open_config_editor(name, db_name)

            dlg.item_added.connect(_on_added)
            dlg.exec_()

        except Exception as e:
            _log.error("Error opening add-itemcode dialog: %s", e)
            QtWidgets.QMessageBox.critical(None, "Lỗi", f"Không thể mở dialog thêm mã hàng:\n{e}")