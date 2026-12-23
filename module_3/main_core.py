
"""
plc_handler_fixed.py  —  v3  (stability + max speed)
=====================================================
Fix list (so với bản gốc):

  FIX-1   Thread-safe counter per-key          (_increment_counter / _reset_counter)
  FIX-2   Per-key processing guard             (_try_acquire_key / _release_key)
  FIX-3   TOCTOU: write-OFF trước khi submit
  FIX-4   Data race _active_triggers/default_mode (_mode_lock + snapshot)
  FIX-5   QMessageBox từ worker thread         (show_warning signal)
  FIX-6   return → continue trong _set_mode_reg_process
  FIX-7   list_size dùng chung → dict per key  (_label_sizes)
  FIX-8   Executor không shutdown khi stop
  FIX-9   set_index_user: device có thể None
  FIX-10  QMessageBox trong set_index_user

Speed optimisation list:

  OPT-1   Adaptive sleep thay polling cố định 10ms
            → giảm CPU idle, phản hồi trigger nhanh hơn
  OPT-2   image.copy() chỉ khi thực sự cần thiết
            → tránh copy thừa khi process_image_func không ghi đè
  OPT-3   as_completed thay map() để nhận kết quả ngay khi từng model xong
            → không phải chờ model chậm nhất
  OPT-4   RWLock (ReadWriteLock) cho dict_signal_complete
            → nhiều reader song song, không block nhau trong hot path
  OPT-5   Pre-allocate QImage buffer, tránh tạo lại mỗi frame
            → giảm GC pressure trên main thread
  OPT-6   np.ascontiguousarray thay copy() khi ảnh đã contiguous
            → tránh copy toàn bộ bộ nhớ ảnh không cần thiết
"""

from Administrator import hardware_key
try:
    from absl.flags import _flagvalues
except ImportError:
    _flagvalues = None
from Administrator import scripts_editor
from app_logger.app_logger import get_logger as _get_logger, open_log_window
_log = _get_logger('module_3.main_core')

from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QSpinBox, QTableWidget,
    QTableWidgetItem, QComboBox
)
from PyQt5.QtWidgets import QMessageBox
import glob, random
from PyQt5 import QtCore, QtGui, QtWidgets, QtMultimedia
from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import QCheckBox
from module_3.layout_option_model import Ui_MainWindow  as uicmain
from module_3.program_signal_ready import _parse_bool
from module_3.handle_option_models import Process_Model 
from module_3.signal_transmission import Ui_MainWindow as AutomationInterface
from module_3.signal_process import DataProcessSignal as signals 
from module_3.config_status_logger import PLCConfigStatusLogger 
from module_3.plc_toast_notifier import show_plc_mode_toast
from module_4.hik_vision.pyuic5.hik_mvs_setting_device_list import Ui_MainWindow as Camera_Device
from module_4.hik_vision.core.core_plus_manual import Initial_Device as Initial_Device_MVS_Manual
from module_4.hik_vision.core.core_plus_auto import Initial_Device_Auto as Initial_Device_MVS_Auto
from module_4.hik_vision.public_layer_class_auto import Layer_Initial_Device_Auto as hik_vision_auto
from module_4.hik_vision.public_layer_class_manual import Layer_Initial_Device_Manual as hik_vision_manual
from module_4.basler_pylon.public_layer_class_auto import Layer_Initial_Device_Auto as basler_vision_auto
from module_4.basler_pylon.public_layer_class_manual import Layer_Initial_Device_Manual as basler_vision_manual
from module_3.handle_option_models import Process_Camera_Device
from module_3.tab_detect_single import Ui_MainWindow as Single_Tab_Detect
from module_6.mitsubishi.initial import SocketClient as Mitsubishi_Socket_Client
from module_6.keyence.initial import KeyenceClient as Keyence_Socket_Client
from module_6.omron.initial import OmronClient as Omron_Socket_Client
import cv2,time,numpy as np
from functools import partial
# from module_3.layout_display_image import *
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from module_3.mirror_test import KiemGuong
from module_3.mirror_process import Process_Mirror_Device
from module_3.mirror_tab import Ui_MainWindow as Mirror_Tab_Detect
from module_3.auto_logging import Ui_MainWindow as Auto_Logging
from module_3.auto_logging_process import AutoLoggingProcess
from module_3.parent_interface import Ui_MainWindow as Ui_MainWindow_mother
from module_3.child_interface import Ui_MainWindow as Ui_MainWindow_child
from module_2.StyleSheet import *
DICT_DEVICE_MANUAL = {
   'HIK - MVS' : hik_vision_manual,
   'Basler - Pypylon' : basler_vision_manual
}

DICT_DEVICE_AUTO = {
   'HIK - MVS' : hik_vision_auto,
   'Basler - Pypylon' : basler_vision_auto
}

PLC_COLLECT = {
   'KEYENCE' : Keyence_Socket_Client,
   'OMRON' : Omron_Socket_Client,
   'MITSUBISHI': Mitsubishi_Socket_Client
}

import os
from module_1.root_path import get_trigger_file_path


from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import queue
import time,threading
import traceback
from PyQt5 import QtCore, QtWidgets, QtGui
from PyQt5.QtCore import QTimer
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot, QThread, QMetaObject, Qt, Q_ARG

#$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$
# ---------------------------------------------------------------------------
# ReadWriteLock
# ---------------------------------------------------------------------------

class ReadWriteLock:
    """Cho phép nhiều reader đồng thời, writer độc quyền."""

    def __init__(self):
        self._read_ready = threading.Condition(threading.Lock())
        self._readers = 0

    def acquire_read(self):
        with self._read_ready:
            self._readers += 1

    def release_read(self):
        with self._read_ready:
            self._readers -= 1
            if self._readers == 0:
                self._read_ready.notify_all()

    def acquire_write(self):
        self._read_ready.acquire()
        while self._readers > 0:
            self._read_ready.wait()

    def release_write(self):
        self._read_ready.release()

    class _ReadCtx:
        def __init__(self, rw): self._rw = rw
        def __enter__(self):    self._rw.acquire_read();  return self
        def __exit__(self, *_): self._rw.release_read()

    class _WriteCtx:
        def __init__(self, rw): self._rw = rw
        def __enter__(self):    self._rw.acquire_write(); return self
        def __exit__(self, *_): self._rw.release_write()

    def read(self):  return self._ReadCtx(self)
    def write(self): return self._WriteCtx(self)


# ---------------------------------------------------------------------------
# UISignals
# ---------------------------------------------------------------------------

class UISignals(QObject):
    update_display   = pyqtSignal(list, str)
    show_warning     = pyqtSignal(str, str)
    set_user_index   = pyqtSignal(object, object, str, str)
    load_mode_params = pyqtSignal(str, str)
    update_mirror_ui = pyqtSignal(object, dict)
    show_mode_toast  = pyqtSignal(str, str)


# ---------------------------------------------------------------------------
# PLCWorkerModeAuto1
# ---------------------------------------------------------------------------

class PLCWorkerModeAuto1(QThread):
    MIN_SLEEP_MS = 1
    MAX_SLEEP_MS = 5
    STEP_MS      = 1

    def __init__(self, plc_handler):
        super().__init__()
        self.plc_handler = plc_handler
        self.running     = True

    def stop(self):
        self.running = False
        self.quit()
        if not self.wait(1500):
            self.terminate()
            self.wait(500)

    def __del__(self):
        try:
            self.stop()
        except Exception:
            pass

    def run(self):
        _log.info("[PLCWorkerModeAuto1] Running in thread: %s", threading.current_thread().name)
        sleep_ms = self.MAX_SLEEP_MS

        while self.running:
            triggered = 0
            try:
                # Quét chuyển mode TRƯỚC khi quét Trigger để nếu PLC kích chuyển mode cùng nhịp
                # thì lập tức khóa nhận Trigger trước khi xử lý bất kỳ lệnh chụp nào.
                self.plc_handler._activate_mode()
                triggered = self.plc_handler._run_trigger_from_activated_mode()
                self.plc_handler.reset_counter_from_plc()
            except Exception:
                # Worker loop KHÔNG được chết — log rồi tiếp tục
                _log.exception("[PLCWorkerModeAuto1] Unhandled exception in main loop")

            if triggered:
                sleep_ms = self.MIN_SLEEP_MS
            else:
                sleep_ms = min(sleep_ms + self.STEP_MS, self.MAX_SLEEP_MS)

            self.msleep(sleep_ms)


# ---------------------------------------------------------------------------
# PLCWorkerAutoLogging
# ---------------------------------------------------------------------------

class PLCWorkerAutoLogging(QThread):
    MIN_SLEEP_MS = 10
    MAX_SLEEP_MS = 50

    def __init__(self, plc_handler):
        super().__init__()
        self.plc_handler = plc_handler
        self.running     = True

    def stop(self):
        self.running = False
        self.quit()
        if not self.wait(1500):
            self.terminate()
            self.wait(500)

    def __del__(self):
        try:
            self.stop()
        except Exception:
            pass

    def run(self):
        _log.info("[PLCWorkerAutoLogging] Running in thread: %s", threading.current_thread().name)
        while self.running:
            try:
                self.plc_handler.handle_auto_logging_process_image()
            except Exception:
                _log.exception("[PLCWorkerAutoLogging] Unhandled exception in main loop")
            self.msleep(self.MAX_SLEEP_MS)


# ---------------------------------------------------------------------------
# PLCHandler
# ---------------------------------------------------------------------------

class PLCHandler:
    """Xử lý tất cả các hoạt động liên quan đến PLC"""

    def __init__(self, max_workers=6, processor=None, layer_core=None):
        self.layer_core     = layer_core
        self.executor       = ThreadPoolExecutor(max_workers=max_workers)
        self.model_executor = ThreadPoolExecutor(max_workers=4)
        self.processor      = processor
        if self.processor is not None:
            self.processor.plc_handler = self

        self._counters: defaultdict[str, int]                 = defaultdict(int)
        self._counter_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._counters_meta_lock                              = threading.Lock()

        self._processing_keys: set = set()
        self._processing_lock      = threading.Lock()

        self._mode_lock = threading.RLock()

        self._signal_rwlock       = ReadWriteLock()
        self.dict_signal_complete: dict = {}

        self._pixmap_cache: dict = {}
        self._pixmap_cache_lock  = threading.Lock()

        self.signals = UISignals()
        self.signals.update_display.connect(self.update_ui_slot)
        self.signals.show_warning.connect(self._show_warning_slot)
        self.signals.set_user_index.connect(self._on_set_user_index)
        self.signals.load_mode_params.connect(self._on_load_mode_params)
        self.signals.update_mirror_ui.connect(self._on_update_mirror_ui)
        self.signals.show_mode_toast.connect(self._on_show_mode_toast, QtCore.Qt.QueuedConnection)

        self.worker_thread    = PLCWorkerModeAuto1(self)
        self.built_in_objects = {}
        self.built_in_mapping_mode = {}
        self.default_mode        = None  # fallback mặc định
        self.camera_modes: dict[str, str] = {}  # {camera_key: current_active_mode} lưu mode riêng biệt cho từng camera

        self._label_sizes: dict = {}
        self._last_results_map: dict = {}
        self._active_triggers   = []
        self._active_reg        = []
        
        self.font        = QtGui.QFont()
        self.font.setPointSize(12)
        self.font.setBold(True)

        self._register_store: defaultdict[str, dict]                 = defaultdict(dict)
        self._cfg_registers_store: defaultdict[str, set]             = defaultdict(set)
        self._cfg_registers_values: defaultdict[str, dict]            = defaultdict(dict)
        self._cycle_flags: defaultdict[str, bool]                    = defaultdict(lambda: True)
        self._pending_trigger_off: dict[str, dict]                   = {}
        self._register_store_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._register_store_meta_lock = threading.Lock()

        self._flag_logging: defaultdict[str, bool] = defaultdict(bool)
        self.register_table_logging: dict = {}
        self._last_logging_plc_val: dict[str, Any] = {}
        self._last_mode_plc_val: dict[tuple, Any] = {}

        # Khống chế an toàn Trigger <-> Chuyển Mode PLC (Interlock theo từng camera):
        # - Chỉ cho phép nhận Trigger khi camera ĐÃ nhận sự kiện PLC kích chuyển mode VÀ chuyển mode hoàn tất.
        # - Khi chưa kích chuyển mode hoặc đang trong quá trình chuyển mode -> chặn tuyệt đối mọi hoạt động phía sau Trigger.
        self._mode_ready_for_trigger: dict[str, bool] = {}
        self._mode_switching_keys: set[str] = set()
        self._mode_switch_tokens: defaultdict[str, int] = defaultdict(int)
        self._mode_switch_pending: dict[str, dict] = {}
        self._mode_step_token_queues: defaultdict[tuple, deque] = defaultdict(deque)
        self._last_trigger_block_log: dict[str, float] = {}

        self._cfg_registers_ok_values: defaultdict[str, dict]        = defaultdict(dict)
        self._cfg_registers_ng_values: defaultdict[str, dict]        = defaultdict(dict)
        self._ng_registers_store: defaultdict[str, set]              = defaultdict(set)

    # -----------------------------------------------------------------------
    # FIX CHÍNH: _submit — wrapper cho ThreadPoolExecutor.submit()
    # Tự động log exception từ future thay vì nuốt lặng lẽ
    # -----------------------------------------------------------------------

    def _submit(self, executor: ThreadPoolExecutor, fn, *args, **kwargs):
        """
        Gửi task vào executor VÀ attach done-callback để log exception.
        Exception trong thread pool sẽ xuất hiện trên terminal.
        """
        future = executor.submit(fn, *args, **kwargs)

        def _on_done(f):
            exc = f.exception()
            if exc:
                _log.error(
                    "[ThreadPool] Unhandled exception in %s: %s\n%s",
                    fn.__name__,
                    exc,
                    "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
                )

        future.add_done_callback(_on_done)
        return future

    # -----------------------------------------------------------------------
    # -----------------------------------------------------------------------
    # Safe PLC I/O helpers (Direct to PLC vs Indirect from Log Mode)
    # -----------------------------------------------------------------------

    def is_indirect_log_mode(self) -> bool:
        """
        Kiểm tra chế độ giao tiếp PLC được cấu hình:
        - True: Chế độ mô phỏng qua LOG (indirect_from_log = True hoặc direct_to_plc = False)
        - False: Chế độ kết nối trực tiếp thiết bị PLC (direct_to_plc = True)
        Tối ưu: Cache giá trị trên RAM để tránh liên tục truy vấn MySQL SELECT mỗi frame.
        """
        cached = getattr(self, '_cached_indirect_log_mode', None)
        if cached is not None:
            return cached

        # 1. Kiểm tra cấu hình lưu trên layer_core (module_2.main_core)
        if self.layer_core is not None:
            if hasattr(self.layer_core, 'direct_to_plc') or hasattr(self.layer_core, 'indirect_from_log'):
                direct_to_plc = getattr(self.layer_core, 'direct_to_plc', None)
                indirect_from_log = getattr(self.layer_core, 'indirect_from_log', None)
                if bool(direct_to_plc) is True and not bool(indirect_from_log):
                    self._cached_indirect_log_mode = False
                    return False
                if bool(indirect_from_log) is True or (direct_to_plc is not None and bool(direct_to_plc) is False):
                    self._cached_indirect_log_mode = True
                    return True

        # 2. Kiểm tra từ CSDL DATA_IP_ADDRESS.INFOR_ADDRESS nếu có db_manager hoặc connection
        try:
            from module_3.task_calculator_db import _db_lock
            with _db_lock:
                conn = getattr(self.layer_core, 'connection', None)
                if conn and hasattr(conn, 'cursor') and callable(conn.cursor):
                    cursor = conn.cursor()
                    cursor.execute("SELECT direct_to_plc, indirect_from_log FROM DATA_IP_ADDRESS.INFOR_ADDRESS LIMIT 1")
                    row = cursor.fetchone()
                    cursor.close()
                    if row:
                        direct_to_plc, indirect_from_log = bool(row[0]), bool(row[1])
                        mode = indirect_from_log or (not direct_to_plc)
                        self._cached_indirect_log_mode = mode
                        return mode
        except Exception:
            pass

        return False

    def invalidate_plc_mode_cache(self):
        """Xoá cache chế độ PLC để cập nhật cấu hình mới khi user thay đổi cài đặt."""
        self._cached_indirect_log_mode = None

    def _dispatch_plc_writes(self, write_tasks: list) -> None:
        """
        Thực hiện tuần tự danh sách các lệnh ghi PLC theo đúng thứ tự:
        Gửi các thanh ghi NG hoặc Reset OK trước, sau đó gửi tín hiệu Complete.
        Đảm bảo không phá vỡ logic giao thức điều khiển dây chuyền PLC.
        """
        for reg, val in write_tasks:
            if reg and str(reg).strip():
                if val is None or str(val).strip() == "" or str(val).strip().lower() in ('none', 'no value', 'null'):
                    continue
                try:
                    write_val = int(val)
                except (ValueError, TypeError):
                    write_val = val
                self._safe_write_plc(str(reg).strip(), write_val)

    def _safe_read_plc(self, register: str):
        """
        Đọc PLC an toàn:
        - Nếu user chọn indirect_from_log: Sử dụng _safe_read_plc_log để đọc từ log mô phỏng.
        - Nếu user chọn direct_to_plc: Sử dụng đọc trực tiếp từ thiết bị PLC.
        """
        if self.is_indirect_log_mode():
            return self._safe_read_plc_log(register)

        if self.layer_core is None or self.layer_core.driver_loader is None:
            # _log.error("[PLCHandler] _safe_read_plc failed for register: %s", register)
            return None

        if hasattr(self.layer_core, 'is_plc_connected') and not self.layer_core.is_plc_connected:
            return None

        try:
            val = self.layer_core.driver_loader.read_plc(register)
            if val is None and hasattr(self.layer_core, 'notify_plc_communication_error'):
                self.layer_core.notify_plc_communication_error()
            return val
        except Exception:
            if hasattr(self.layer_core, 'notify_plc_communication_error'):
                self.layer_core.notify_plc_communication_error()
            # _log.exception("[PLCHandler] _safe_read_plc failed for register: %s", register)
            return None

    def _safe_write_plc(self, register: str, value):
        """
        Ghi PLC an toàn:
        - Nếu value là None hoặc để trống (""): bỏ qua không ghi (thanh ghi chỉ đọc không cần ghi).
        - Nếu user chọn indirect_from_log: Sử dụng _safe_write_plc_log để ghi vào log mô phỏng.
        - Nếu user chọn direct_to_plc: Sử dụng ghi trực tiếp xuống thiết bị PLC.
        """
        if value is None:
            return None
        val_str = str(value).strip()
        if val_str == "" or val_str.lower() in ("none", "no value"):
            return None

        if self.is_indirect_log_mode():
            return self._safe_write_plc_log(register, value)

        if self.layer_core is None or self.layer_core.driver_loader is None:
            # _log.error("[PLCHandler] _safe_write_plc failed for register: %s", register)
            return None

        if hasattr(self.layer_core, 'is_plc_connected') and not self.layer_core.is_plc_connected:
            return None

        try:
            return self.layer_core.driver_loader.write_plc(register, value)
        except Exception:
            if hasattr(self.layer_core, 'notify_plc_communication_error'):
                self.layer_core.notify_plc_communication_error()
            # _log.exception("[PLCHandler] _safe_write_plc failed: register=%s value=%s", register, value)
            return None

    def _write_plc_guaranteed(
        self,
        register: str,
        value,
        max_retries: int = 3,
        verify_readback: bool = True,
        retry_delay: float = 0.015
    ) -> bool:
        """
        Ghi thanh ghi PLC bắt buộc có bảo đảm (dành cho các tín hiệu thiết yếu như gate, busy, ready):
        1. Kiểm tra phản hồi ACK ('OK') từ driver PLC.
        2. Đọc lại thanh ghi (Read-Back Verification) để khẳng định giá trị thực tế trên PLC == target_val.
        3. Tự động thử lại tối đa max_retries lần nếu ghi lỗi hoặc giá trị đọc lại chưa khớp.
        """
        reg = str(register or '').strip()
        if not reg:
            return False
        if value is None:
            return False
        val_str = str(value).strip()
        if val_str == "" or val_str.lower() in ("none", "no value", "null"):
            return False
        try:
            target_val = int(value)
        except (ValueError, TypeError):
            return False

        # Chế độ mô phỏng qua LOG file
        if self.is_indirect_log_mode():
            for attempt in range(1, max_retries + 1):
                res = self._safe_write_plc_log(reg, target_val)
                if res is not None:
                    if not verify_readback:
                        return True
                    rb = self._safe_read_plc_log(reg)
                    try:
                        if rb is not None and int(rb) == target_val:
                            return True
                    except (ValueError, TypeError):
                        pass
                if attempt < max_retries:
                    time.sleep(retry_delay)
            self._log_and_toast('error', "[_write_plc_guaranteed][LOG] ❌ THẤT BẠI sau %d lần thử ghi %s=%s", max_retries, reg, target_val)
            return False

        for attempt in range(1, max_retries + 1):
            write_res = self._safe_write_plc(reg, target_val)
            ack_ok = False
            if write_res is not None and write_res is not False:
                if isinstance(write_res, (bytes, bytearray)):
                    resp_str = write_res.decode('utf-8', errors='ignore').strip().upper()
                    ack_ok = resp_str.startswith('OK')
                elif isinstance(write_res, str):
                    resp_str = write_res.strip().upper()
                    ack_ok = resp_str.startswith('OK')
                else:
                    ack_ok = True

            if ack_ok:
                if not verify_readback:
                    return True
                read_val = self._safe_read_plc(reg)
                try:
                    if read_val is not None and int(read_val) == target_val:
                        if attempt > 1:
                            self._log_and_toast(
                                'info',
                                "[_write_plc_guaranteed] Khôi phục ghi %s=%s thành công ở lần thử %d/%d (Read-back OK)",
                                reg, target_val, attempt, max_retries
                            )
                        return True
                    self._log_and_toast(
                        'warning',
                        "[_write_plc_guaranteed] Read-back không khớp cho %s (kỳ vọng=%s, đọc lại=%s) - lần thử %d/%d",
                        reg, target_val, read_val, attempt, max_retries
                    )
                except (ValueError, TypeError):
                    self._log_and_toast(
                        'warning',
                        "[_write_plc_guaranteed] Read-back giá trị lỗi cho %s (đọc lại=%r) - lần thử %d/%d",
                        reg, read_val, attempt, max_retries
                    )
            else:
                self._log_and_toast(
                    'warning',
                    "[_write_plc_guaranteed] Ghi %s=%s không nhận được ACK OK (resp=%r) - lần thử %d/%d",
                    reg, target_val, write_res, attempt, max_retries
                )

            if attempt < max_retries:
                time.sleep(retry_delay)

        self._log_and_toast(
            'error',
            "[_write_plc_guaranteed] ❌ THẤT BẠI hoàn toàn sau %d lần thử ghi %s=%s!",
            max_retries, reg, target_val
        )
        return False

    def _safe_read_plc_log(self, register: str):
        """Đọc PLC từ file log mô phỏng (trigger_{register}.txt), log lỗi thay vì để exception âm thầm."""
        # 1. Nếu driver_loader có hàm read_plc_log thì ưu tiên gọi
        if self.layer_core is not None and self.layer_core.driver_loader is not None:
            if hasattr(self.layer_core.driver_loader, 'read_plc_log'):
                try:
                    return self.layer_core.driver_loader.read_plc_log(register)
                except Exception:
                    pass

        # 2. Fallback đọc trực tiếp file trigger_{register}.txt trong AppData / bundle
        try:
            file_path = get_trigger_file_path(register, for_writing=False)
            if os.path.exists(file_path):
                with open(file_path, 'r', encoding='utf-8') as f:
                    line = f.readline().strip()
                    if '=' in line:
                        reg, val = line.split('=')
                        if reg.strip().upper() == register.strip().upper():
                            return int(val.strip())
            return 0
        except Exception:
            return 0

    def _safe_write_plc_log(self, register: str, value):
        """Ghi PLC vào file log mô phỏng (trigger_{register}.txt), log lỗi thay vì để exception âm thầm."""
        if value is None:
            return False
        val_str = str(value).strip()
        if val_str == "" or val_str.lower() in ("none", "no value"):
            return False

        # 1. Nếu driver_loader có hàm write_plc_log thì ưu tiên gọi
        if self.layer_core is not None and self.layer_core.driver_loader is not None:
            if hasattr(self.layer_core.driver_loader, 'write_plc_log'):
                try:
                    return self.layer_core.driver_loader.write_plc_log(register, value)
                except Exception:
                    pass

        # 2. Fallback ghi trực tiếp file trigger_{register}.txt trong thư mục AppData
        try:
            file_path = get_trigger_file_path(register, for_writing=True)
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(f"{register} = {value}\n")
            return True
        except Exception as e:
            _log.exception("[PLCHandler] _safe_write_plc_log fallback failed: register=%s value=%s: %s", register, value, e)
            return False


    # -----------------------------------------------------------------------
    # Lifecycle
    # -----------------------------------------------------------------------

    def time_to_name_file_image(self):
        return str(datetime.now()).replace(':', '-').replace(' ', '_').replace('.', '-')

    def start_monitoring(self):
        self.worker_thread.start()

    def stop_monitoring(self):
        self.worker_thread.running = False
        self.worker_thread.quit()
        self.worker_thread.wait()
        self.executor.shutdown(wait=True)
        self.model_executor.shutdown(wait=True)
        _log.info("[PLCHandler] Executors shut down.")


    def start_monitoring_auto_logging(self):
        if not hasattr(self, 'worker_auto_logging'):
            self.worker_auto_logging = PLCWorkerAutoLogging(self)
        if not self.worker_auto_logging.isRunning():
            self.worker_auto_logging.running = True
            self.worker_auto_logging.start()

    def stop_monitoring_auto_logging(self):
        if hasattr(self, 'worker_auto_logging') and self.worker_auto_logging.isRunning():
            self.worker_auto_logging.running = False
            self.worker_auto_logging.quit()
            self.worker_auto_logging.wait()
        if hasattr(self, '_last_logging_plc_val') and isinstance(self._last_logging_plc_val, dict):
            self._last_logging_plc_val.clear()

    # -----------------------------------------------------------------------
    # Warning
    # -----------------------------------------------------------------------

    def _show_warning_slot(self, title: str, message: str):
        QMessageBox.warning(None, title, message, QMessageBox.Ok)

    def _warn(self, title: str, message: str):
        _log.warning("[PLCHandler] WARN — %s: %s", title, message)
        self.signals.show_warning.emit(title, message)

    # -----------------------------------------------------------------------
    # Counter helpers
    # -----------------------------------------------------------------------

    def _get_counter_lock(self, key) -> threading.Lock:
        with self._counters_meta_lock:
            return self._counter_locks[key]

    def _increment_counter(self, key) -> int:
        with self._get_counter_lock(key):
            self._counters[key] += 1
            return self._counters[key]

    def _reset_counter(self, key):
        with self._get_counter_lock(key):
            self._counters[key] = 0
        with self._get_register_lock(key):
            if hasattr(self, '_cfg_registers_store'):
                self._cfg_registers_store[key].clear()
            if hasattr(self, '_cfg_registers_values'):
                self._cfg_registers_values[key].clear()
            if hasattr(self, '_cfg_registers_ok_values'):
                self._cfg_registers_ok_values[key].clear()
            if hasattr(self, '_cfg_registers_ng_values'):
                self._cfg_registers_ng_values[key].clear()
            if hasattr(self, '_cfg_registers_ng_sets'):
                self._cfg_registers_ng_sets[key].clear()
            if hasattr(self, '_cfg_registers_ok_sets'):
                self._cfg_registers_ok_sets[key].clear()
            if hasattr(self, '_cfg_registers_ok_values'):
                self._cfg_registers_ok_values[key].clear()
            if hasattr(self, '_cfg_registers_ng_sets'):
                self._cfg_registers_ng_sets[key].clear()
            if hasattr(self, '_cfg_registers_ok_sets'):
                self._cfg_registers_ok_sets[key].clear()
            if hasattr(self, '_ng_registers_store'):
                self._ng_registers_store[key].clear()
            if hasattr(self, '_cycle_flags'):
                self._cycle_flags[key] = True
            if hasattr(self, '_pending_trigger_off'):
                self._pending_trigger_off.pop(key, None)
            self._register_store[key].clear()

    def _get_counter(self, key) -> int:
        with self._get_counter_lock(key):
            return self._counters[key]

    # -----------------------------------------------------------------------
    # Per-key processing guard
    # -----------------------------------------------------------------------

    def _try_acquire_key(self, key) -> bool:
        with self._processing_lock:
            if key in self._processing_keys:
                return False
            self._processing_keys.add(key)
            return True

    def _release_key(self, key):
        with self._processing_lock:
            self._processing_keys.discard(key)

    # -----------------------------------------------------------------------
    # Register accumulator
    # -----------------------------------------------------------------------

    def _get_register_lock(self, key) -> threading.Lock:
        with self._register_store_meta_lock:
            return self._register_store_locks[key]

    def _accumulate_registers(self, key: str, registers: dict | list, is_shot_ok: bool = True):
        with self._get_register_lock(key):
            if not is_shot_ok:
                if hasattr(self, '_cycle_flags'):
                    self._cycle_flags[key] = False

            if not registers:
                return

            if not hasattr(self, '_ng_registers_store'):
                self._ng_registers_store = defaultdict(set)

            if isinstance(registers, dict):
                for reg, val in registers.items():
                    reg_str = str(reg).strip()
                    if not reg_str:
                        continue

                    val_is_empty = (val is None or str(val).strip() == "" or str(val).strip().lower() in ('none', 'no value', 'null'))

                    try:
                        val_num = int(val) if not val_is_empty else None
                    except (ValueError, TypeError):
                        val_num = val

                    # Xác định xem giá trị này là NG hay OK theo cấu hình đã tích lũy
                    cfg_ng = self._cfg_registers_ng_values[key].get(reg_str)
                    cfg_ok = self._cfg_registers_ok_values[key].get(reg_str)
                    ng_set = self._cfg_registers_ng_sets[key].get(reg_str, set()) if hasattr(self, '_cfg_registers_ng_sets') else set()
                    ok_set = self._cfg_registers_ok_sets[key].get(reg_str, set()) if hasattr(self, '_cfg_registers_ok_sets') else set()

                    is_this_ng = False
                    if val_is_empty:
                        if not is_shot_ok:
                            is_this_ng = True
                    else:
                        if (cfg_ng is not None and val_num == cfg_ng) or (val_num in ng_set):
                            is_this_ng = True
                        elif (cfg_ok is not None and val_num != cfg_ok) or (ok_set and val_num not in ok_set):
                            is_this_ng = True
                        elif not is_shot_ok and (cfg_ok is None and cfg_ng is None and not ok_set and not ng_set):
                            is_this_ng = True

                    # NẾU THANH GHI NÀY ĐÃ TỪNG BỊ NG TRONG CHU KỲ NÀY:
                    if reg_str in self._ng_registers_store[key]:
                        if is_this_ng:
                            # Cả 2 shot đều NG: cập nhật giá trị NG mới nhất nếu có giá trị
                            if not val_is_empty:
                                self._register_store[key][reg_str] = val
                            else:
                                self._register_store[key].pop(reg_str, None)
                        else:
                            # ĐÃ BỊ NG Ở SHOT TRƯỚC, SHOT SAU TRẢ VỀ OK -> BẢO VỆ NG, TUYỆT ĐỐI KHÔNG GHI ĐÈ!
                            _log.warning(
                                "[%s] BẢO VỆ NG: Thanh ghi %s đã ghi nhận NG (giá trị hiện tại: %s), "
                                "từ chối bị ghi đè bởi giá trị OK (%s) từ shot sau!",
                                key, reg_str, self._register_store[key].get(reg_str), val
                            )
                    else:
                        # Chưa từng bị NG
                        if is_this_ng:
                            self._ng_registers_store[key].add(reg_str)
                            _log.info("[%s] Ghi nhận NG cho thanh ghi %s = %s", key, reg_str, val)
                            if not val_is_empty:
                                self._register_store[key][reg_str] = val
                            else:
                                self._register_store[key].pop(reg_str, None)
                        else:
                            if not val_is_empty:
                                self._register_store[key][reg_str] = val

            elif isinstance(registers, (list, tuple, set)):
                for r in registers:
                    if r and str(r).strip():
                        self._register_store[key][str(r).strip()] = 1
        _log.debug('[%s] Accumulated %s registers (total: %s)',
                   key, len(registers), len(self._register_store[key]))

    def _pop_cycle_flag(self, key: str) -> bool:
        """Lấy cờ trạng thái toàn bộ chu kỳ của camera (True nếu tất cả các shot đều OK)."""
        with self._get_register_lock(key):
            if hasattr(self, '_cycle_flags'):
                flag = self._cycle_flags.get(key, True)
                self._cycle_flags[key] = True
                return flag
            return True

    def _pop_registers(self, key: str) -> dict:
        with self._get_register_lock(key):
            registers = dict(self._register_store[key])
            self._register_store[key].clear()
            if hasattr(self, '_ng_registers_store'):
                self._ng_registers_store[key].clear()
            if hasattr(self, '_cfg_registers_ok_values'):
                self._cfg_registers_ok_values[key].clear()
            if hasattr(self, '_cfg_registers_ng_values'):
                self._cfg_registers_ng_values[key].clear()
            if hasattr(self, '_cfg_registers_ng_sets'):
                self._cfg_registers_ng_sets[key].clear()
            if hasattr(self, '_cfg_registers_ok_sets'):
                self._cfg_registers_ok_sets[key].clear()
        return registers

    def _extract_shot_cfg_rows(self, pyuic, key_model=None) -> list:
        """
        Trích xuất danh sách cấu hình thanh ghi và Value State của model (bao gồm bảng nhãn Parameters và Task Calculator)
        ngay trước khi chụp ảnh và chạy AI để sẵn sàng gửi Value State ở lần tổng hợp.
        """
        if not pyuic:
            return []

        cfg_rows = []
        try:
            cached = getattr(pyuic, '_cached_model_config', None)
            if cached and isinstance(cached, list):
                cfg_rows = [dict(r) for r in cached if isinstance(r, dict)]
            else:
                from _source.v5.v5 import get_model_config
                from module_3.handle_option_models import COLUMN_MAPPING
                cfg_rows = get_model_config(pyuic, list(COLUMN_MAPPING.keys()))
        except Exception:
            _log.debug("Lỗi đọc get_model_config cho pyuic", exc_info=True)

        final_cfg = [dict(c) for c in cfg_rows if isinstance(c, dict) and 'quantity' in c]

        # -------------------------------------------------------------------
        # BỔ SUNG CÁC THANH GHI ĐĂNG KÝ TRONG TASK CALCULATOR CHO KEY_MODEL
        # -------------------------------------------------------------------
        try:
            from _source.v5.v5 import _normalize_key_model
            norm_target = _normalize_key_model(key_model) if key_model else None
            tasks_for_model = []

            # NGUỒN 1: Từ pyuic.processor (instance Process_Model được gán trực tiếp cho widget tab model này)
            model_proc = getattr(pyuic, 'processor', None)

            # NGUỒN 2: Nếu pyuic chưa gắn processor, lấy từ self.processor.dict_processors (CameraTabManager)
            if not model_proc and hasattr(self, 'processor') and self.processor:
                dict_procs = getattr(self.processor, 'dict_processors', {})
                if isinstance(dict_procs, dict):
                    if key_model in dict_procs:
                        model_proc = dict_procs[key_model]
                    elif norm_target:
                        for km, proc in dict_procs.items():
                            if _normalize_key_model(km) == norm_target:
                                model_proc = proc
                                break

            # NGUỒN 2: Nếu có model_proc: kiểm tra active_tasks trong RAM
            tasks_loaded = False
            if model_proc:
                active_tasks = getattr(model_proc, 'active_tasks', None)
                if isinstance(active_tasks, dict):
                    if key_model in active_tasks:
                        tasks_for_model = active_tasks[key_model]
                        tasks_loaded = True
                    elif norm_target:
                        for km, tlist in active_tasks.items():
                            if _normalize_key_model(km) == norm_target:
                                tasks_for_model = tlist
                                tasks_loaded = True
                                break

                # Chỉ gọi load_task_calculator_config() nếu key_model CHƯA TỪNG ĐƯỢC LOAD
                if not tasks_loaded and hasattr(model_proc, 'load_task_calculator_config'):
                    try:
                        model_proc.load_task_calculator_config()
                        active_tasks = getattr(model_proc, 'active_tasks', None)
                        if isinstance(active_tasks, dict):
                            if key_model in active_tasks:
                                tasks_for_model = active_tasks[key_model]
                                tasks_loaded = True
                            elif norm_target:
                                for km, tlist in active_tasks.items():
                                    if _normalize_key_model(km) == norm_target:
                                        tasks_for_model = tlist
                                        tasks_loaded = True
                                        break
                    except Exception:
                        pass

            # NGUỒN 3: Từ class Process_Model.dict_active_tasks (bộ nhớ dùng chung toàn bộ các model)
            if not tasks_loaded:
                try:
                    from module_3.handle_option_models import Process_Model
                    class_tasks = getattr(Process_Model, 'dict_active_tasks', None)
                    if isinstance(class_tasks, dict):
                        if key_model in class_tasks:
                            tasks_for_model = class_tasks[key_model]
                            tasks_loaded = True
                        elif norm_target:
                            for km, tlist in class_tasks.items():
                                if _normalize_key_model(km) == norm_target:
                                    tasks_for_model = tlist
                                    tasks_loaded = True
                                    break
                except Exception:
                    pass

            # NGUỒN 4: Truy vấn trực tiếp từ cơ sở dữ liệu nếu cả RAM lẫn cache chưa từng load
            if not tasks_loaded:
                cursor = getattr(model_proc, 'cursor', None)
                cam_id = None
                mod_id = None
                if model_proc:
                    cam_id = model_proc.get_current_camera_id() if hasattr(model_proc, 'get_current_camera_id') else getattr(model_proc, 'camera_id', None)
                    mod_id = model_proc.get_current_model_id() if hasattr(model_proc, 'get_current_model_id') else getattr(model_proc, 'model_id', None)
                if not cursor and hasattr(self, 'processor') and self.processor:
                    db_manager = getattr(self.processor, 'db_manager', None)
                    if db_manager and hasattr(db_manager, 'cursor'):
                        cursor = db_manager.cursor
                if cursor and cam_id:
                    try:
                        from module_3.task_calculator_db import (
                            get_tasks_by_camera,
                            get_task_rules,
                            get_multishot_rule,
                            get_roi_rule
                        )
                        all_db_tasks = get_tasks_by_camera(cursor, cam_id, mod_id)
                        for t in all_db_tasks:
                            if t.get('task_type') == 'MULTI_SHOT_AGGREGATION':
                                t['multishot_rule'] = t.get('multishot_rule') or get_multishot_rule(cursor, t['id'])
                            elif t.get('task_type') == 'ROI_ZONE_INSPECTION':
                                t['roi_rule'] = t.get('roi_rule') or get_roi_rule(cursor, t['id'])
                            else:
                                t['rules'] = t.get('rules') or get_task_rules(cursor, t['id'])
                            tasks_for_model.append(t)
                        # Đánh dấu đã load và lưu vào RAM để lần sau không query lại CSDL
                        tasks_loaded = True
                        if model_proc and isinstance(getattr(model_proc, 'active_tasks', None), dict):
                            model_proc.active_tasks[key_model] = tasks_for_model
                    except Exception:
                        pass

            # Đưa tất cả các task có assign_register hợp lệ vào danh sách cấu hình (kể cả bỏ tích kích hoạt)
            if tasks_for_model:
                for t in tasks_for_model:
                    t_reg = str(t.get('assign_register') or '').strip()
                    if t_reg and t_reg.lower() not in ('none', 'no value') and any(c.isdigit() for c in t_reg):
                        val_state = t.get('value_state', t.get('Value_State'))
                        val_ok = t.get('value_ok', t.get('Value_OK', t.get('value_bit_on')))
                        val_ng = t.get('value_ng', t.get('Value_NG', t.get('value_bit_off')))
                        final_cfg.append({
                            'label': f"Task:{t.get('task_name', '')}",
                            'register': t_reg,
                            'value_state': val_state,
                            'value_ok': val_ok,
                            'value_ng': val_ng,
                            'value': val_state,
                            'join': bool(t.get('enabled', True)),
                            'enabled': bool(t.get('enabled', True)),
                        })

                _log.info("[%s] _extract_shot_cfg_rows for key_model=%s: đã tập hợp %d nhãn + %d tasks (tổng %d thanh ghi)",
                          getattr(self, 'key', 'PLCHandler'), key_model, len(cfg_rows), len(tasks_for_model), len(final_cfg))
        except Exception:
            _log.debug("Lỗi lấy tasks cho key_model=%s", key_model, exc_info=True)

        return final_cfg

    def _accumulate_cfg_registers(self, key: str, cfg_rows: list):
        """
        Tích lũy các thanh ghi cấu hình cfg_rows theo key camera cho từng shot của chu kỳ.
        Có khử trùng lặp, lọc thanh ghi hợp lệ và an toàn luồng qua _get_register_lock(key).
        Đồng thời ghi nhận giá trị value_state, value_ok, value_ng của từng thanh ghi.
        Nếu value_state để trống/None/không nhập gì, không gán giá trị mặc định để tránh gửi nhầm lên PLC.
        """
        if not cfg_rows:
            return
        with self._get_register_lock(key):
            for cfg in cfg_rows:
                if isinstance(cfg, dict):
                    reg = str(cfg.get('register') or '').strip()
                    if reg and reg.lower() not in ('none', 'no value') and any(c.isdigit() for c in reg):
                        self._cfg_registers_store[key].add(reg)

                        val_state = cfg.get('value_state')
                        if val_state is None:
                            val_state = cfg.get('Value_State')
                        if val_state is None:
                            val_state = cfg.get('value')

                        # Kiểm tra xem có giá trị hợp lệ hay để trống
                        has_val_state = False
                        if val_state is not None:
                            val_str = str(val_state).strip()
                            if val_str != "" and val_str.lower() not in ('none', 'no value', 'null'):
                                try:
                                    self._cfg_registers_values[key][reg] = int(val_str)
                                except (ValueError, TypeError):
                                    self._cfg_registers_values[key][reg] = val_state
                                has_val_state = True

                        if not has_val_state:
                            # Để trống, không nhập gì -> đánh dấu None
                            self._cfg_registers_values[key][reg] = None

                        val_ok = cfg.get('value_ok', cfg.get('Value_OK'))
                        val_ng = cfg.get('value_ng', cfg.get('Value_NG'))
                        if val_ok is not None and str(val_ok).strip() != "" and str(val_ok).strip().lower() not in ('none', 'no value', 'null'):
                            try:
                                v_ok_num = int(val_ok)
                            except (ValueError, TypeError):
                                v_ok_num = val_ok
                            self._cfg_registers_ok_values[key][reg] = v_ok_num
                            if not hasattr(self, '_cfg_registers_ok_sets'):
                                self._cfg_registers_ok_sets = defaultdict(lambda: defaultdict(set))
                            self._cfg_registers_ok_sets[key][reg].add(v_ok_num)
                        elif reg not in self._cfg_registers_ok_values[key]:
                            self._cfg_registers_ok_values[key][reg] = None

                        if val_ng is not None and str(val_ng).strip() != "" and str(val_ng).strip().lower() not in ('none', 'no value', 'null'):
                            try:
                                v_ng_num = int(val_ng)
                            except (ValueError, TypeError):
                                v_ng_num = val_ng
                            self._cfg_registers_ng_values[key][reg] = v_ng_num
                            if not hasattr(self, '_cfg_registers_ng_sets'):
                                self._cfg_registers_ng_sets = defaultdict(lambda: defaultdict(set))
                            self._cfg_registers_ng_sets[key][reg].add(v_ng_num)
                        elif reg not in self._cfg_registers_ng_values[key]:
                            self._cfg_registers_ng_values[key][reg] = None
        _log.debug('[%s] Accumulated cfg registers (total: %s)',
                   key, len(self._cfg_registers_store[key]))

    def _pop_cfg_registers(self, key: str) -> set:
        """Lấy toàn bộ các thanh ghi cfg_rows đã tích lũy theo key camera và xóa sạch store."""
        with self._get_register_lock(key):
            regs = set(self._cfg_registers_store[key])
            self._cfg_registers_store[key].clear()
        return regs

    def _init_cfg_registers(self, key: str, cfg_rows: list = None, value: int = None) -> set:
        """
        Ghi tất cả các thanh ghi cfg_rows đã tích lũy của camera 'key' lên giá trị trạng thái Value State.
        Nếu có truyền cfg_rows trực tiếp (như ở single frame) thì tích lũy thêm trước khi pop và ghi.
        Đảm bảo định danh theo key camera, khử trùng lặp và an toàn luồng tuyệt đối.
        QUY TẮC: Nếu cột value_state có giá trị -> gửi qua _safe_write_plc.
                 Nếu cột value_state để trống (không nhập gì) -> TUYỆT ĐỐI KHÔNG GỬI (_safe_write_plc).
        """
        if cfg_rows:
            self._accumulate_cfg_registers(key, cfg_rows)

        with self._get_register_lock(key):
            regs_to_write = set(self._cfg_registers_store[key])
            reg_vals = dict(self._cfg_registers_values[key])
            self._cfg_registers_store[key].clear()
            self._cfg_registers_values[key].clear()

        written_pairs = []
        for reg in sorted(regs_to_write):
            target_val = reg_vals.get(reg)

            # Nếu trong reg_vals là None (người dùng để trống trong cấu hình): TUYỆT ĐỐI KHÔNG GỬI
            if reg in reg_vals and reg_vals[reg] is None:
                _log.debug('[%s] Bỏ qua _safe_write_plc cho thanh ghi %s do value_state để trống trong cấu hình', key, reg)
                continue

            # Nếu reg chưa có trong reg_vals, kiểm tra tham số fallback 'value' (nếu có truyền)
            if target_val is None:
                if value is not None and str(value).strip() != "" and str(value).strip().lower() not in ('none', 'no value', 'null'):
                    target_val = value
                else:
                    _log.debug('[%s] Bỏ qua _safe_write_plc cho thanh ghi %s do không có value_state hợp lệ', key, reg)
                    continue

            # Kiểm tra an toàn trước khi gửi PLC
            val_str = str(target_val).strip()
            if val_str == "" or val_str.lower() in ('none', 'no value', 'null'):
                _log.debug('[%s] Bỏ qua _safe_write_plc cho thanh ghi %s do target_val rỗng', key, reg)
                continue

            try:
                write_val = int(target_val)
            except (ValueError, TypeError):
                write_val = target_val

            self._safe_write_plc(reg, write_val)
            written_pairs.append(f"{reg}={write_val}")

        if written_pairs:
            _log.info('[%s] Đã ghi tất cả thanh ghi thành phần của %s theo Value State: %s',
                      key, key.removeprefix('built-in-'), written_pairs)
        return set(p.split('=')[0] for p in written_pairs)

    # -----------------------------------------------------------------------
    # Built-in objects / config & Mode Persistence
    # -----------------------------------------------------------------------

    def _get_db_connection(self):
        """Lấy connection tới CSDL MySQL từ layer_core hoặc processor."""
        if self.layer_core and getattr(self.layer_core, 'connection', None):
            return self.layer_core.connection
        if self.processor:
            conn = getattr(self.processor, 'connect_plc', None)
            if conn and getattr(conn, 'connection', None):
                return conn.connection
            db_m = getattr(self.processor, 'db_manager', None)
            if db_m and getattr(db_m, 'connect_db', None):
                c = getattr(db_m.connect_db, 'connection', None)
                if c:
                    return c
        return None

    def _normalize_camera_key(self, camera_key: str) -> str:
        s = str(camera_key).strip()
        clean = s.replace('built-in-camera-', '').replace('built-in-', '').replace('camera-', '')
        return f'built-in-camera-{clean}'

    def _get_mode_cache_path(self) -> str:
        import os
        log_dir = os.path.join(os.getcwd(), 'System_Logs')
        os.makedirs(log_dir, exist_ok=True)
        return os.path.join(log_dir, 'camera_mode_save_default.json')

    def _save_camera_mode_local_cache(self, camera_key: str, mode_key: str, item_code: str, date_time: str):
        try:
            import json, os
            cache_file = self._get_mode_cache_path()
            data = {}
            if os.path.exists(cache_file):
                try:
                    with open(cache_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                except Exception:
                    data = {}
            data[camera_key] = {
                'mode_key': mode_key,
                'item_code': item_code,
                'date_time': date_time
            }
            with open(cache_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            _log.debug("Error saving camera mode local cache: %s", e)

    def write_camera_mode_save_default(self, camera_key: str, mode_key: str):
        if not camera_key or not mode_key:
            return
        norm_cam = self._normalize_camera_key(camera_key)
        date_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        item_code = getattr(self.processor, 'i_code', '') or ''

        try:
            from module_3.task_calculator_db import _db_lock, ensure_connection_alive
            with _db_lock:
                conn = self._get_db_connection()
                if conn:
                    try:
                        ensure_connection_alive(conn)
                        cursor = conn.cursor()
                        global _camera_mode_table_ensured
                        if '_camera_mode_table_ensured' not in globals() or not _camera_mode_table_ensured:
                            cursor.execute("CREATE DATABASE IF NOT EXISTS `ITEM_CODE_SAVE`")
                            cursor.execute("""
                                CREATE TABLE IF NOT EXISTS `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` (
                                    id               INT AUTO_INCREMENT PRIMARY KEY,
                                    camera_key       VARCHAR(255) NOT NULL,
                                    mode_key         VARCHAR(255) NOT NULL,
                                    item_code        VARCHAR(255) DEFAULT '',
                                    date_time        DATETIME NOT NULL,
                                    UNIQUE KEY uq_camera_key (camera_key)
                                )
                            """)
                            _camera_mode_table_ensured = True
                        cursor.execute("""
                            INSERT INTO `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` 
                                (camera_key, mode_key, item_code, date_time)
                            VALUES (%s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE 
                                mode_key = VALUES(mode_key),
                                item_code = VALUES(item_code),
                                date_time = VALUES(date_time)
                        """, (norm_cam, str(mode_key), str(item_code), date_time))
                        conn.commit()
                        cursor.close()
                        self._log_and_toast('info', "[%s] Đã lưu mode_key kích lần cuối '%s' vào CSDL (Item: %s)", norm_cam, mode_key, item_code)
                    except Exception as e:
                        _log.error("Error writing camera mode save default to MySQL for %s: %s", norm_cam, e)
                else:
                    self._log_and_toast('warning', "No database connection to save camera mode default for %s", norm_cam)
        except Exception as e:
            _log.error("write_camera_mode_save_default lock error for %s: %s", norm_cam, e)

        self._save_camera_mode_local_cache(norm_cam, str(mode_key), str(item_code), date_time)

    def read_camera_mode_save_default(self, camera_key: str = None):
        """
        Đọc mode_key của lần kick cuối cùng của từng camera từ CSDL MySQL (hoặc từ local cache).
        Trả về: dict {camera_key: {'mode_key': str, 'item_code': str, 'date_time': str}}
        hoặc nếu truyền camera_key cụ thể thì trả về dict info của camera đó (hoặc None).
        """
        results = {}
        try:
            from module_3.task_calculator_db import _db_lock, ensure_connection_alive
            with _db_lock:
                conn = self._get_db_connection()
                if conn:
                    try:
                        ensure_connection_alive(conn)
                        cursor = conn.cursor()
                        global _camera_mode_table_ensured
                        if '_camera_mode_table_ensured' not in globals() or not _camera_mode_table_ensured:
                            cursor.execute("CREATE DATABASE IF NOT EXISTS `ITEM_CODE_SAVE`")
                            cursor.execute("""
                                CREATE TABLE IF NOT EXISTS `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT` (
                                    id               INT AUTO_INCREMENT PRIMARY KEY,
                                    camera_key       VARCHAR(255) NOT NULL,
                                    mode_key         VARCHAR(255) NOT NULL,
                                    item_code        VARCHAR(255) DEFAULT '',
                                    date_time        DATETIME NOT NULL,
                                    UNIQUE KEY uq_camera_key (camera_key)
                                )
                            """)
                            _camera_mode_table_ensured = True
                        cursor.execute("SELECT camera_key, mode_key, item_code, date_time FROM `ITEM_CODE_SAVE`.`CAMERA_MODE_SAVE_DEFAULT`")
                        rows = cursor.fetchall()
                        cursor.close()
                        for row in rows:
                            c_key = self._normalize_camera_key(str(row[0]))
                            results[c_key] = {
                                'mode_key': str(row[1]),
                                'item_code': str(row[2]) if row[2] else '',
                                'date_time': str(row[3])
                            }
                    except Exception as e:
                        _log.error("Error reading camera mode save default from MySQL: %s", e)
        except Exception as e:
            _log.error("read_camera_mode_save_default lock error: %s", e)

        try:
            import json, os
            cache_file = self._get_mode_cache_path()
            if os.path.exists(cache_file):
                with open(cache_file, 'r', encoding='utf-8') as f:
                    cache_data = json.load(f)
                    for k, v in cache_data.items():
                        c_key = self._normalize_camera_key(k)
                        if c_key not in results and isinstance(v, dict):
                            results[c_key] = v
        except Exception as e:
            _log.debug("Error reading camera mode local cache: %s", e)

        if camera_key:
            norm_key = self._normalize_camera_key(camera_key)
            return results.get(norm_key)
        return results

    def set_built_in_config(self, objects, mapping):
        self.built_in_objects = objects
        self.built_in_mapping_mode = mapping
        saved_modes = self.read_camera_mode_save_default()
        restored_cams = {}

        with self._mode_lock:
            for cam_key, cam_info in mapping.items():
                norm_cam = self._normalize_camera_key(cam_key)
                cam_auto_mode = cam_info.get('mapping', {}).get('automatic', {}).get('mapping_mode')
                saved_info = saved_modes.get(norm_cam) if isinstance(saved_modes, dict) else None
                saved_mode_key = saved_info.get('mode_key') if saved_info else None

                modes_dict = {}
                if self.processor and hasattr(self.processor, 'built_in_modes'):
                    modes_dict = self.processor.built_in_modes.get(cam_key, {}).get('modes', {})

                valid_mode = False
                if saved_mode_key:
                    if saved_mode_key in modes_dict:
                        valid_mode = True
                    elif any(item.get('mapping_mode') == saved_mode_key for item in cam_info.get('mapping', {}).values()):
                        valid_mode = True

                if valid_mode and saved_mode_key:
                    self.camera_modes[cam_key] = saved_mode_key
                    restored_cams[cam_key] = saved_mode_key
                    _log.info(
                        "[%s] Auto-restoring mode from last kick: '%s' (saved at %s, item: %s, fallback was '%s')",
                        cam_key, saved_mode_key, saved_info.get('date_time'), saved_info.get('item_code'), cam_auto_mode
                    )
                else:
                    if cam_auto_mode and cam_key not in self.camera_modes:
                        self.camera_modes[cam_key] = cam_auto_mode
                        _log.info("[%s] Sử dụng mode mặc định ban đầu: '%s'", cam_key, cam_auto_mode)

            if self.default_mode is None and self.camera_modes:
                self.default_mode = next(iter(self.camera_modes.values()), None)

        self._update_trigger_cache()
        self._set_mode_reg_process()
        for cam_key, restored_mode in restored_cams.items():
            # Đặt trước latch thanh ghi chuyển mode cho camera đã khôi phục từ DB,
            # tránh trường hợp PLC vẫn giữ sẵn bit chuyển mode = ON từ trước lúc tắt app
            # khiến _activate_mode() nạp lại UserSet lần thứ 2 ngay sau khi khởi động.
            try:
                if self.processor and hasattr(self.processor, 'built_in_modes'):
                    modes_dict = self.processor.built_in_modes.get(cam_key, {}).get('modes', {})
                    reg = modes_dict.get(restored_mode, {}).get('register')
                    val_on = modes_dict.get(restored_mode, {}).get('value_bit_on')
                    if reg and val_on is not None and str(reg).strip() != "" and str(reg).strip().lower() not in ('none', 'no value'):
                        self._last_mode_plc_val[(cam_key, restored_mode, str(reg).strip())] = int(val_on)
            except Exception as e:
                _log.debug("Could not pre-latch mode register for %s (%s): %s", cam_key, restored_mode, e)

            # Trường hợp tắt/bật lại phần mềm giữa ca (đã có mode lưu từ lần PLC kích trước đó):
            # 1) Khóa Trigger ngay lập tức (_begin_mode_switch) trong khi nạp lại UserSet + Params.
            # 2) Ngay khi nạp lại UserSet + Params hoàn tất 100% -> tự động mở khóa _mode_ready_for_trigger[cam_key] = True.
            #    Nếu PLC đang giữ sẵn Trigger = ON từ trước lúc bật lại app thì sẽ lập tức nhận và xử lý ngay.
            switch_token = self._begin_mode_switch(cam_key, restored_mode, source='startup_restore')
            restore_failed = False
            try:
                self._log_and_toast(
                    'info',
                    "[%s] 🔒 Khởi động lại: đang tự khôi phục mode đã lưu '%s' (UserSet + Params) — Tạm khóa nhận Trigger",
                    cam_key, restored_mode
                )
                us_dispatched = self.load_user_set_selector_from_mode(
                    target_camera=cam_key, switch_token=switch_token
                )
                if not us_dispatched:
                    self._complete_mode_switch_step(cam_key, 'user_set', token=switch_token)

                params_dispatched = self.load_params_from_activated_mode(
                    mode_name=restored_mode, target_camera=cam_key, switch_token=switch_token
                )
                if not params_dispatched:
                    self._complete_mode_switch_step(cam_key, 'load_params', token=switch_token)
            except Exception as e:
                restore_failed = True
                _log.error("Error restoring mode state on startup for %s (%s): %s", cam_key, restored_mode, e)
                with self._mode_lock:
                    info = self._mode_switch_pending.get(cam_key)
                    if info and info.get('token') == switch_token:
                        self._mode_switch_pending.pop(cam_key, None)
                        self._mode_switching_keys.discard(cam_key)
                        self._mode_ready_for_trigger[cam_key] = False
            finally:
                if not restore_failed:
                    # Khôi phục lúc khởi động không có bước handshake thanh ghi PLC -> đánh dấu xong bước plc_handshake
                    self._complete_mode_switch_step(cam_key, 'plc_handshake', token=switch_token)

    def _update_counter_settings(self,automation_ui):
        if automation_ui:
            if automation_ui.radioButton_counter_pc.isChecked():
                return 'PC'
            elif automation_ui.radioButton_counter_plc.isChecked():
                return 'PLC'
            elif automation_ui.radioButton_condition_plc_pc.isChecked():
                return 'PLC_TO_PC'
                
    # -----------------------------------------------------------------------
    # reset counter from PLC
    # -----------------------------------------------------------------------
    def reset_counter_from_plc(self):
        if not self.built_in_objects or not self.dict_signal_complete:
            return

        with self._signal_rwlock.read():
            for key, value in self.built_in_objects.items():
                automation_ui = value.get('automation_ui')
                if not automation_ui or not hasattr(automation_ui, 'radioButton_reset') or not automation_ui.radioButton_reset.isChecked():
                    continue

                signals_selected = automation_ui.comboBox_reset_counter_signal_selected.currentText().strip()
                if not signals_selected:
                    continue

                signals = self.dict_signal_complete.get(key, {})
                if signals_selected not in signals:
                    continue

                sig_info = signals.get(signals_selected, {})
                reg = sig_info.get('reg')
                if not reg:
                    continue

                plc_val = self._safe_read_plc(reg)
                try:
                    val_int = int(plc_val) if plc_val is not None else 0
                except (ValueError, TypeError):
                    val_int = 0

                if val_int != 0:
                    self._reset_counter(key)
                    self._log_and_toast('info', "[PLCHandler] Reset counter %s via register %s", key, reg)
                    off_val = sig_info.get('off')
                    if off_val is not None and str(off_val).strip() != "" and str(off_val).strip().lower() not in ('none', 'no value'):
                        try:
                            self._safe_write_plc(reg, int(off_val))
                        except (ValueError, TypeError):
                            pass

    # -----------------------------------------------------------------------
    # Mode reg / trigger cache
    # -----------------------------------------------------------------------

    def _set_mode_reg_process(self, target_camera=None):
        if not self.built_in_objects:
            return

        with self._signal_rwlock.write():
            new_dict = dict(self.dict_signal_complete) if target_camera else {}
            try:
                targets = [target_camera] if target_camera else list(self.built_in_objects.keys())
                for key in targets:
                    values = self.built_in_objects.get(key)
                    if not values:
                        continue
                    cam_mode = self.camera_modes.get(key, self.default_mode)
                    if not cam_mode:
                        continue

                    signals = values.get('signals')
                    if not isinstance(signals, dict) or not isinstance(signals.get(cam_mode), dict):
                        self._log_and_toast('warning', "[PLCHandler] Signals not found or invalid for mode: %s on camera %s", cam_mode, key)
                        continue

                    values_signals = signals[cam_mode].get('values_signals')
                    if not isinstance(values_signals, dict):
                        self._log_and_toast('warning', "[PLCHandler] values_signals is missing or invalid for mode: %s on camera %s", cam_mode, key)
                        continue

                    cam_dict = {}
                    for reg, target_reg in values_signals.items():
                        if target_reg.get('read_register'):
                            mode_reg = 'read'
                        elif target_reg.get('write_register'):
                            mode_reg = 'write'
                        else:
                            continue
                        
                        reg_addr = f"{target_reg.get('address', '')}{target_reg.get(f'{mode_reg}_register', '')}"
                        cam_dict[reg] = {
                            'reg': reg_addr,
                            'on' : target_reg.get(f'{mode_reg}_value_on'),
                            'off': target_reg.get(f'{mode_reg}_value_off'),
                        }
                    new_dict[key] = cam_dict
            except Exception:
                _log.exception("[PLCHandler] _set_mode_reg_process failed")
                return

            self.dict_signal_complete = new_dict

        self._log_and_toast('info', "[PLCHandler] Updated dict_signal_complete (target_camera=%s)", target_camera or "ALL")

    def _find_mode_mapping(self, camera_key, mode_key):
        mapping = self.built_in_mapping_mode.get(camera_key, {}).get('mapping', {})
        for mode_name, cfg in mapping.items():
            if cfg.get('mapping_mode') == mode_key:
                return mode_name, cfg
        return None, {}

    def _resolve_signal(self, key, field):
        cam_mode = self.camera_modes.get(key, self.default_mode)
        name = self._find_mode_mapping(key, cam_mode)[1].get(field)
        if not name or name == 'None':
            return None
        if key in self.dict_signal_complete and name in self.dict_signal_complete[key]:
            return dict(self.dict_signal_complete[key][name])
        else:
            return None

    def _update_trigger_cache(self, trigger_selected=None, target_camera=None):
        try:
            if not self.built_in_objects:
                return

            with self._mode_lock:
                existing_triggers = {item['key']: item for item in self._active_triggers} if target_camera else {}
                targets = [target_camera] if target_camera else list(self.built_in_objects.keys())
                
                for key in targets:
                    values = self.built_in_objects.get(key)
                    if not values:
                        continue
                    cam_mode = self.camera_modes.get(key, self.default_mode)
                    if not cam_mode:
                        continue

                    signals = values.get('signals')
                    mode_signals = signals.get(cam_mode) if isinstance(signals, dict) else None
                    if not isinstance(mode_signals, dict):
                        self._log_and_toast('warning', "[PLCHandler] Signals not found or invalid for mode: %s on camera %s", cam_mode, key)
                        continue

                    if trigger_selected is None:
                        trigger = self._find_mode_mapping(key, cam_mode)[1].get('trigger_selected')
                    elif isinstance(trigger_selected, dict):
                        trigger = trigger_selected.get(key) or self._find_mode_mapping(key, cam_mode)[1].get('trigger_selected')
                    else:
                        trigger = trigger_selected

                    vals_sig = mode_signals.get('values_signals')
                    target_reg = vals_sig.get(trigger) if isinstance(vals_sig, dict) else None
                    if not target_reg:
                        self._log_and_toast('warning', "[PLCHandler] Target register not found for trigger: %s on camera %s", trigger, key)
                        continue

                    read_value_on  = target_reg.get('read_value_on')
                    read_value_off = target_reg.get('read_value_off')
                    if read_value_on is None or str(read_value_on).strip() == "" or str(read_value_on).strip().lower() == 'none':
                        self._log_and_toast('warning', "[PLCHandler] Target register ON value not found for key: %s on camera %s", trigger, key)
                        continue

                    off_val = None
                    if read_value_off is not None and str(read_value_off).strip() != "" and str(read_value_off).strip().lower() != 'none':
                        try:
                            off_val = int(read_value_off)
                        except (ValueError, TypeError):
                            off_val = None

                    existing_triggers[key] = {
                        'reg' : f"{target_reg['address']}{target_reg['read_register']}",
                        'on'  : int(read_value_on),
                        'off' : off_val,
                        'key' : key,
                        'data': values,
                    }

                self._active_triggers = list(existing_triggers.values())

            self._log_and_toast(
                'info',
                "[PLCHandler] Trigger cache updated (target_camera=%s, count=%s)",
                target_camera or "ALL", len(self._active_triggers)
            )
        except Exception:
            _log.exception("[PLCHandler] _update_trigger_cache failed")

    # -----------------------------------------------------------------------
    # Node / mode switching
    # -----------------------------------------------------------------------

    def reset_mode_plc_latch(self, camera_key=None):
        """Reset latch đọc thanh ghi mode PLC để cho phép đọc lại giá trị kích hoạt."""
        if not hasattr(self, '_last_mode_plc_val') or not isinstance(self._last_mode_plc_val, dict):
            self._last_mode_plc_val = {}
            return
        if camera_key:
            for k in list(self._last_mode_plc_val.keys()):
                if k[0] == camera_key:
                    del self._last_mode_plc_val[k]
        else:
            self._last_mode_plc_val.clear()

    def _has_plc_mode_register(self, cam_key: str) -> bool:
        """Kiểm tra camera cam_key có cấu hình ít nhất 1 thanh ghi chuyển mode PLC hợp lệ hay không."""
        if not self.processor or not getattr(self.processor, 'built_in_modes', None):
            return False
        values = self.processor.built_in_modes.get(cam_key)
        if not values:
            alt_key = f"built-in-{cam_key}" if not str(cam_key).startswith("built-in-") else str(cam_key)
            values = self.processor.built_in_modes.get(alt_key)
        if not isinstance(values, dict):
            return False
        modes_dict = values.get('modes', {}) or {}
        for _mk, mv in modes_dict.items():
            if not isinstance(mv, dict):
                continue
            reg = mv.get('register')
            val_on = mv.get('value_bit_on')
            if reg and str(reg).strip() != "" and str(reg).strip().lower() not in ('none', 'no value') and val_on is not None:
                return True
        return False

    def _resolve_interlock_cam_key(self, cam_key: str) -> str:
        """Chuẩn hóa khóa camera dùng thống nhất cho cơ chế khóa liên động Trigger <-> Chuyển Mode."""
        k = str(cam_key or '').strip()
        if not k:
            return k
        if k in self._mode_switch_pending or k in self._mode_switching_keys or k in self._mode_ready_for_trigger:
            return k
        alt = f"built-in-{k}" if not k.startswith("built-in-") else k.removeprefix("built-in-")
        if alt in self._mode_switch_pending or alt in self._mode_switching_keys or alt in self._mode_ready_for_trigger:
            return alt
        return k

    def _begin_mode_switch(self, cam_key: str, mode_key: str, source: str = 'plc') -> int:
        """
        Đánh dấu camera bắt đầu quá trình chuyển mode (từ PLC hoặc khôi phục mode đã lưu lúc khởi động):
        - Khóa ngay nhận Trigger (_mode_switching_keys.add + _mode_ready_for_trigger=False).
        - Sinh token mới để bảo vệ khi PLC kích chuyển mode liên tiếp (tránh callback cũ mở khóa nhầm).
        """
        with self._mode_lock:
            self._mode_switch_tokens[cam_key] += 1
            token = self._mode_switch_tokens[cam_key]
            self._mode_switching_keys.add(cam_key)
            self._mode_ready_for_trigger[cam_key] = False
            self._mode_switch_pending[cam_key] = {
                'token': token,
                'mode': mode_key,
                'source': source,
                'steps': {'plc_handshake', 'user_set', 'load_params'},
            }
            return token

    def _enqueue_mode_step_token(self, cam_key: str, step_name: str, token: int):
        with self._mode_lock:
            self._mode_step_token_queues[(cam_key, step_name)].append(token)

    def _complete_mode_switch_step(self, cam_key: str, step_name: str, token: int = None):
        """
        Đánh dấu 1 bước con trong quá trình chuyển mode đã hoàn tất (plc_handshake / user_set / load_params).
        Chỉ khi TẤT CẢ các bước của token mới nhất hoàn tất mới mở khóa cho phép nhận Trigger từ PLC.
        """
        if not cam_key:
            return
        with self._mode_lock:
            resolved_key = self._resolve_interlock_cam_key(cam_key)
            if token is None:
                q = self._mode_step_token_queues.get((resolved_key, step_name))
                if q:
                    token = q.popleft()
                else:
                    return
            info = self._mode_switch_pending.get(resolved_key)
            if not info or info.get('token') != token:
                return
            info['steps'].discard(step_name)
            if not info['steps']:
                finished_mode = info.get('mode', '')
                finish_source = info.get('source', 'plc')
                self._mode_switch_pending.pop(resolved_key, None)
                self._mode_switching_keys.discard(resolved_key)
                self._mode_ready_for_trigger[resolved_key] = True
                self._last_trigger_block_log.pop(resolved_key, None)
                if finish_source == 'startup_restore':
                    self._log_and_toast(
                        'info',
                        "[%s] ✅ Khôi phục mode đã lưu '%s' hoàn tất 100%% (UserSet + Params) — ĐÃ MỞ KHÓA nhận Trigger từ PLC!",
                        resolved_key, finished_mode
                    )
                else:
                    self._log_and_toast(
                        'info',
                        "[%s] ✅ Chuyển mode '%s' hoàn tất (UserSet + Params + Handshake) — ĐÃ MỞ KHÓA nhận Trigger từ PLC!",
                        resolved_key, finished_mode
                    )

    def _on_show_mode_toast(self, level: str, message: str):
        """Slot chạy hoàn toàn ngoài tiến trình chính (QueuedConnection trên Main GUI Thread) để hiện thanh toast 1s."""
        try:
            show_plc_mode_toast(level=level, message=message, duration_ms=1000)
        except Exception:
            pass

    def _log_and_toast(self, level: str, fmt: str, *args):
        """
        Ghi log chuẩn (_log.info / _log.warning / _log.error) và phát tín hiệu hiển thị thanh thông báo nhỏ (1s) ngoài tiến trình.
        Tuyệt đối không chặn luồng chính, mọi ngoại lệ từ lớp hiển thị đều bị cô lập.
        """
        lvl = str(level).lower()
        if lvl == 'error':
            _log.error(fmt, *args)
        elif lvl == 'warning':
            _log.warning(fmt, *args)
        else:
            _log.info(fmt, *args)
        try:
            msg = (fmt % args) if args else str(fmt)
            if hasattr(self, 'signals') and hasattr(self.signals, 'show_mode_toast'):
                self.signals.show_mode_toast.emit(lvl, msg)
        except Exception:
            pass

    def _is_trigger_allowed_for_camera(self, cam_key: str) -> tuple:
        """
        Kiểm tra camera có được phép nhận Trigger từ PLC hay không:
        1. Nếu đang trong quá trình chuyển mode hoặc đang khôi phục mode lúc khởi động (_mode_switching_keys) -> CHẶN (False).
        2. Nếu camera có cấu hình thanh ghi chuyển mode PLC nhưng chưa có mode nào được kích hoạt/khôi phục
           hoàn tất (_mode_ready_for_trigger != True) -> CHẶN (False).
        """
        with self._mode_lock:
            resolved_key = self._resolve_interlock_cam_key(cam_key)
            if resolved_key in self._mode_switching_keys:
                info = self._mode_switch_pending.get(resolved_key) or {}
                if info.get('source') == 'startup_restore':
                    return False, "Đang khôi phục mode đã lưu (UserSet + Params) lúc khởi động"
                return False, "Đang trong quá trình chuyển mode từ PLC"
            if self._has_plc_mode_register(resolved_key) and not self._mode_ready_for_trigger.get(resolved_key, False):
                return False, "Chưa nhận sự kiện PLC kích chuyển mode hoàn tất"
            return True, ""

    def _activate_mode(self):
        try:
            if not self.layer_core or not self.layer_core.driver_loader:
                return

            if not self.processor.built_in_modes:
                return

            if not hasattr(self, '_last_mode_plc_val') or not isinstance(self._last_mode_plc_val, dict):
                self._last_mode_plc_val = {}

            plc_read_cache: dict[str, Any] = {}

            for cam_key, values in self.processor.built_in_modes.items():
                modes_dict = values.get('modes', {})
                if not modes_dict:
                    continue

                for mode_key, value in modes_dict.items():
                    register = value.get('register')
                    if not register or str(register).strip() == "" or str(register).strip().lower() in ('none', 'no value'):
                        continue

                    reg_str = str(register).strip()
                    value_bit_off = value.get('value_bit_off')
                    raw_target_on = value.get('value_bit_on')
                    if raw_target_on is None:
                        continue

                    try:
                        target_on = int(raw_target_on)
                    except (ValueError, TypeError):
                        continue

                    try:
                        if reg_str in plc_read_cache:
                            current_value = plc_read_cache[reg_str]
                        else:
                            current_value = self._safe_read_plc(register)
                            plc_read_cache[reg_str] = current_value

                        if current_value is None or str(current_value).strip() == "":
                            continue
                        plc_val = int(current_value)

                        # Cơ chế single-read latch: chỉ xử lý khi giá trị thay đổi (rising edge / edge-triggered)
                        latch_key = (cam_key, mode_key, reg_str)
                        last_val = self._last_mode_plc_val.get(latch_key)
                        if last_val is not None and last_val == plc_val:
                            continue

                        # Cập nhật latch giá trị vừa đọc từ PLC
                        self._last_mode_plc_val[latch_key] = plc_val

                        # Chỉ kích hoạt mode khi giá trị chuyển sang đúng value_bit_on
                        if plc_val != target_on:
                            continue

                        # Khóa nhận Trigger ngay khi phát hiện sự kiện PLC kích chuyển mode
                        switch_token = self._begin_mode_switch(cam_key, mode_key)
                        try:
                            # Cập nhật mode độc lập cho riêng camera cam_key
                            with self._mode_lock:
                                self.camera_modes[cam_key] = mode_key
                                self.default_mode = mode_key

                            # Cơ chế lưu lại mode_key của lần kick cuối cùng của từng camera riêng
                            self.write_camera_mode_save_default(cam_key, mode_key)

                            mode_name, _ = self._find_mode_mapping(cam_key, mode_key)
                            self._log_and_toast(
                                'info',
                                "[%s] 🔒 Bắt đầu chuyển mode '%s' (mapping=%s) từ thanh ghi %s=%s — Tạm khóa nhận Trigger",
                                cam_key, mode_key, mode_name, register, current_value
                            )

                            # Chỉ đổi UserSet, nạp tham số và cập nhật trigger cho RIÊNG camera cam_key
                            us_dispatched = self.load_user_set_selector_from_mode(
                                target_camera=cam_key, switch_token=switch_token
                            )
                            if not us_dispatched:
                                self._complete_mode_switch_step(cam_key, 'user_set', token=switch_token)

                            params_dispatched = self.load_params_from_activated_mode(
                                mode_name=mode_key, target_camera=cam_key, switch_token=switch_token
                            )
                            if not params_dispatched:
                                self._complete_mode_switch_step(cam_key, 'load_params', token=switch_token)

                            self._update_trigger_cache(target_camera=cam_key)
                            self._set_mode_reg_process(target_camera=cam_key)

                            # Tắt bit kích hoạt (handshake với PLC nếu có value_bit_off)
                            if value_bit_off is not None and str(value_bit_off).strip() != "" and str(value_bit_off).strip().lower() not in ('none', 'no value'):
                                try:
                                    self._safe_write_plc(str(register), int(value_bit_off))
                                    if reg_str in plc_read_cache:
                                        del plc_read_cache[reg_str]
                                except (TypeError, ValueError):
                                    pass
                        finally:
                            self._complete_mode_switch_step(cam_key, 'plc_handshake', token=switch_token)
                    except (TypeError, ValueError) as e:
                        _log.debug("[PLCHandler] _activate_mode value error for register %s on %s: %s", register, cam_key, e)
                        continue
        except Exception:
            _log.exception("[PLCHandler] _activate_mode unexpected error")

    def load_params_from_activated_mode(self, mode_name=None, target_camera=None, switch_token: int = None) -> bool:
        mode_str = mode_name or ""
        cam_str = target_camera or ""
        if switch_token is not None and cam_str:
            self._enqueue_mode_step_token(cam_str, 'load_params', switch_token)
        if threading.current_thread() is threading.main_thread():
            self._load_params_signals_mode(mode_str, cam_str)
        else:
            self.signals.load_mode_params.emit(mode_str, cam_str)
        return True

    def _on_load_mode_params(self, mode_name: str, target_camera: str = ""):
        self._load_params_signals_mode(mode_name, target_camera)

    def _on_update_mirror_ui(self, mirror_dev, dict_data):
        try:
            if mirror_dev and dict_data:
                mirror_dev.set_value(dict_data)
                mirror_dev.check_all_status()
        except Exception as e:
            _log.debug("Lỗi cập nhật giao diện Mirror: %s", e)

    def _load_params_signals_mode(self, mode_name: str = "", target_camera: str = ""):
        try:
            if not self.built_in_objects:
                return

            cursor = None
            connect_db = None
            if self.processor and hasattr(self.processor, 'db_manager') and self.processor.db_manager:
                cursor = self.processor.db_manager.cursor
                connect_db = self.processor.db_manager.connect_db

            if cursor is None:
                self._log_and_toast('warning', "[PLCHandler] Cannot load params for mode %s: db_manager cursor is None", mode_name)
                return

            from module_3.task_calculator_db import _db_lock, ensure_connection_alive
            with _db_lock:
                ensure_connection_alive(cursor)
                targets = [target_camera] if target_camera else list(self.built_in_objects.keys())
                for key in targets:
                    values = self.built_in_objects.get(key)
                    if not values:
                        continue

                    cam_mode = mode_name or self.camera_modes.get(key, self.default_mode)
                    if not cam_mode:
                        continue

                    automation_ui = values.get('automation_ui')
                    signals_processor = values.get('signals_processor') or getattr(automation_ui, 'signals_processor', None)
                    camera_id = values.get('camera_id') or getattr(automation_ui, 'camera_id', None)
                    item_code_id = values.get('item_code_id') or getattr(automation_ui, 'item_code_id', None)
                    models = values.get('models') or getattr(automation_ui, 'models', None)

                    if not signals_processor:
                        continue

                    try:
                        # 1. Tải mapping thông số tín hiệu của mode từ Database
                        mode_auto_id = signals_processor.load_params_signals_from_gui_mapping_db(
                            cursor, camera_id, mode_name=cam_mode, show_message=False
                        )
                        if mode_auto_id:
                            if connect_db:
                                num_models_str = str(len(models)) if models else "0"
                                signals_processor.load_shotxmodel_from_db(
                                    cursor, connect_db, mode_auto_id, num_models_str
                                )
                            if hasattr(signals_processor, 'load_counter_shot'):
                                signals_processor.load_counter_shot(
                                    cursor, mode_auto_id=mode_auto_id, connect_db=connect_db
                                )
                            shot_complete, dict_shot = signals_processor.dict_shotxmodel()
                            values['shot'] = dict_shot
                            values['shot_complete'] = shot_complete
                            self._log_and_toast('info', "[%s] Tải thành công mode '%s': %s shots, mapping=%s", key, cam_mode, shot_complete, dict_shot)
                        else:
                            self._log_and_toast('warning', "[%s] Chế độ '%s' chưa được cấu hình tín hiệu trong CSDL cho camera_id=%s", key, cam_mode, camera_id)

                        # 2. Lưu bảng thông số tín hiệu an toàn vào dictionary 'signals'
                        if hasattr(signals_processor, 'get_table_params'):
                            tbl_params = signals_processor.get_table_params()
                            if tbl_params:
                                if not isinstance(values.get('signals'), dict):
                                    values['signals'] = {}
                                signals_dict = values['signals']

                                if not isinstance(signals_dict.get(cam_mode), dict):
                                    signals_dict[cam_mode] = {}
                                signals_dict[cam_mode]['values_signals'] = tbl_params
                                _log.debug("[%s] Đã cập nhật bảng thông số tín hiệu cho mode '%s'", key, cam_mode)
                            else:
                                self._log_and_toast('warning', "[%s] Bảng thông số tín hiệu (table_params) trống hoặc chưa cấu hình cho mode '%s'", key, cam_mode)

                        # 3. Kiểm tra Logger ban đầu
                        if hasattr(automation_ui, 'config_logger') and automation_ui.config_logger:
                            item_code_text = automation_ui.comboBox_Itemcode.currentText() if hasattr(automation_ui, 'comboBox_Itemcode') else ""
                            automation_ui.config_logger.check_initial_db(
                                cursor,
                                camera_id,
                                item_code_id,
                                cam_mode,
                                item_code_text
                            )
                    except Exception as e:
                        self._log_and_toast('warning', "[%s] Không thể tải đầy đủ thông số cho mode '%s' (camera_id=%s): %s", key, cam_mode, camera_id, e)

            # Cập nhật cache trigger và signal complete chỉ cho target_camera (hoặc tất cả nếu rỗng)
            self._update_trigger_cache(target_camera=target_camera if target_camera else None)
            self._set_mode_reg_process(target_camera=target_camera if target_camera else None)
        finally:
            if target_camera:
                self._complete_mode_switch_step(target_camera, 'load_params')

    def load_user_set_selector_from_mode(self, target_camera=None, switch_token: int = None) -> bool:
        dispatched = False
        targets = [target_camera] if target_camera else list(self.processor.built_in_modes.keys())
        for camera in targets:
            values = self.processor.built_in_modes.get(camera)
            if not values:
                continue
            with self._mode_lock:
                cam_mode = self.camera_modes.get(camera, self.default_mode)
            modes = values.get('modes', {}).get(cam_mode, {})
            if modes:
                if switch_token is not None:
                    self._enqueue_mode_step_token(camera, 'user_set', switch_token)
                self.signals.set_user_index.emit(
                    values,
                    modes.get('index', {}),
                    cam_mode,
                    camera,
                )
                dispatched = True
        return dispatched

    def _on_set_user_index(self, values, index, current_mode, camera):
        self._submit(self.executor, self.set_index_user, values, index, current_mode, camera)

    def set_index_user(self, values, index, current_mode, camera):
        orig_cam_key = camera
        try:
            if not values:
                self._warn("Cảnh báo", "Không có thông tin thiết bị Camera")
                _log.error("[set_index_user] values is None/empty for mode=%s camera=%s", current_mode, camera)
                return

            device = values.get('device')
            if not device:
                self._warn("Cảnh báo", "Kiểm tra kết nối thiết bị Camera")
                _log.error("[set_index_user] device is None for mode=%s camera=%s", current_mode, camera)
                return

            camera = camera.removeprefix('built-in-')

            # Kiểm tra nhanh xem camera đã mở / đã kết nối phần cứng hay chưa
            # (chế độ Manual / Offline thường chưa kết nối phần cứng camera hoặc PLC).
            try:
                is_open_flag = getattr(device, 'isOpen', None)
                has_uninit_hik = hasattr(device, 'obj_cam_operation') and (
                    device.obj_cam_operation is None or isinstance(device.obj_cam_operation, int)
                )
                has_uninit_basler = hasattr(device, 'camera') and device.camera is None and is_open_flag is False
                if is_open_flag is False or has_uninit_hik or has_uninit_basler:
                    self._log_and_toast(
                        'info',
                        '[set_index_user] Bỏ qua set UserSet%s (Mode: %s) cho %s vì camera chưa mở hoặc chưa kết nối phần cứng',
                        index, current_mode, camera,
                    )
                    return
            except Exception:
                pass

            try:
                try:
                    if hasattr(device, 'stop_grabbing_array_class'):
                        device.stop_grabbing_array_class()
                    elif hasattr(device, 'stop_grabbing_public_class'):
                        device.stop_grabbing_public_class()
                    elif hasattr(device, 'stop_grabbing'):
                        device.stop_grabbing()
                except Exception as e:
                    self._log_and_toast('warning', '[set_index_user] stop_grabbing bỏ qua trên %s (Mode: %s): %s', camera, current_mode, e)

                try:
                    if hasattr(device, 'set_user_selector_class'):
                        device.set_user_selector_class(user_index=index)
                    elif hasattr(device, 'user_set_load_public_class'):
                        device.user_set_load_public_class()
                except Exception as e:
                    self._log_and_toast('warning', '[set_index_user] set_user_selector bỏ qua trên %s (Mode: %s): %s', camera, current_mode, e)

                try:
                    if hasattr(device, 'start_grabbing_array_class'):
                        device.start_grabbing_array_class()
                    elif hasattr(device, 'start_grabbing_public_class'):
                        device.start_grabbing_public_class()
                    elif hasattr(device, 'start_grabbing'):
                        device.start_grabbing()
                except Exception as e:
                    self._log_and_toast('warning', '[set_index_user] start_grabbing bỏ qua trên %s (Mode: %s): %s', camera, current_mode, e)

                self._log_and_toast('info', 'UserSet%s from Mode: %s in %s loaded successfully', index, current_mode, camera)
            except Exception as e:
                self._log_and_toast('warning', '[set_index_user] UserSet%s from Mode: %s in %s skipped/failed: %s', index, current_mode, camera, e)
        finally:
            self._complete_mode_switch_step(orig_cam_key, 'user_set')

    # -----------------------------------------------------------------------
    # Main trigger loop
    # -----------------------------------------------------------------------

    def _run_trigger_from_activated_mode(self) -> int:
        with self._mode_lock:
            triggers = list(self._active_triggers)

        any_camera_in_logging = any(
            v.get('mapping', {}).get('logging', {}).get('mapping_mode') == self.camera_modes.get(k, self.default_mode)
            for k, v in self.built_in_mapping_mode.items()
        )

        if not any_camera_in_logging:
            self.stop_monitoring_auto_logging()

        if not triggers:
            # _log.error("[PLCHandler] _run_trigger_from_activated_mode failed for triggers: %s", triggers)
            return 0

        activated = 0
        for item in triggers:
            key = item['key']
            try:
                # Khống chế an toàn: chặn tuyệt đối Trigger nếu chưa từng có sự kiện PLC chuyển mode
                # hoặc đang trong quá trình chuyển mode (kể cả khi thanh ghi Trigger đã ON sẵn từ trước).
                allowed, block_reason = self._is_trigger_allowed_for_camera(key)
                if not allowed:
                    now_ts = time.monotonic()
                    last_ts = self._last_trigger_block_log.get(key, 0.0)
                    if (now_ts - last_ts) >= 2.0:
                        cur_dbg = self._safe_read_plc(str(item['reg']))
                        if cur_dbg is not None and str(cur_dbg).strip() != "":
                            try:
                                if int(cur_dbg) == item['on']:
                                    self._last_trigger_block_log[key] = now_ts
                                    self._log_and_toast(
                                        'warning',
                                        "[%s] ⛔ Chặn Trigger (%s=%s): %s — Bỏ qua toàn bộ xử lý phía sau!",
                                        key, item['reg'], cur_dbg, block_reason
                                    )
                            except (ValueError, TypeError):
                                pass
                    continue

                if not self._try_acquire_key(key):
                    _log.debug('Key %s đang xử lý, bỏ qua trigger', key)
                    continue
                current_value = self._safe_read_plc(str(item['reg']))
                if current_value is None or str(current_value).strip() == "":
                    self._release_key(key)
                    continue

                if int(current_value) == item['on']:
                    # Kiểm tra chốt lần 2 trước khi thực thi (phòng trường hợp mode vừa bắt đầu chuyển)
                    allowed2, block_reason2 = self._is_trigger_allowed_for_camera(key)
                    if not allowed2:
                        self._log_and_toast(
                            'warning',
                            "[%s] ⛔ Chặn Trigger (%s=%s) tại bước xác nhận: %s",
                            key, item['reg'], current_value, block_reason2
                        )
                        self._release_key(key)
                        continue

                    self._get_reg_trigger_off(key,item)
                    self._off_camera_trigger(key)
                    
                    with self._mode_lock:
                        cam_mode = self.camera_modes.get(key, self.default_mode)

                    mapping = self.built_in_mapping_mode.get(key, {}).get('mapping', {})
                    automatic_mode = mapping.get('automatic', {}).get('mapping_mode')
                    mirror_mode    = mapping.get('mirror', {}).get('mapping_mode')
                    logging_mode   = mapping.get('logging', {}).get('mapping_mode')

                    if cam_mode == logging_mode:
                        self.handle_auto_logging_table_ui(key, item['data'])
                        self.start_monitoring_auto_logging()
                        self._release_key(key)
                        activated += 1
                        continue

                    handler = None
                    if cam_mode == automatic_mode:
                        handler = self.handle_result_mode_auto
                    elif cam_mode == mirror_mode:
                        handler = self.handle_result_mode_geji

                    if handler:
                        self._submit(
                            self.executor,
                            self._run_handler_with_release,
                            handler, key, item['data'],
                        )
                        activated += 1
                    else:
                        self._log_and_toast('warning', "[%s] No handler mapped for camera mode: %s", key, cam_mode)
                        self._release_key(key)
                else:
                    self._release_key(key)

            except Exception:
                _log.exception("[_run_trigger_from_activated_mode] Error processing key: %s", key)
                self._release_key(key)

        return activated

    def _off_camera_trigger(self, key: str):
        """
        Tat thanh ghi trigger dich danh cua camera 'key' sau khi hoan tat chu trinh gui tin hieu post trong take_image().
        Su dung pop() trong lock de dam bao nguyen tu, chong tat dup va khong tat nham camera khac.
        """
        with self._get_register_lock(key):
            trigger_info = getattr(self, '_pending_trigger_off', {}).pop(key, None)

        if trigger_info:
            reg = trigger_info.get('reg')
            off_val = trigger_info.get('off')
            if reg and off_val is not None:
                try:
                    self._safe_write_plc(str(reg), int(off_val))
                    _log.info('[%s] Da tat trigger %s -> %s', key, reg, off_val)
                except Exception as e:
                    _log.error('[%s] Loi khi tat trigger %s -> %s: %s', key, reg, off_val, e)

    def _get_reg_trigger_off(self,key,item):
        off_val = item.get('off')
        if off_val is not None and str(off_val).strip() != "" and str(off_val).strip().lower() not in ('none', 'no value'):
            with self._get_register_lock(key):
                self._pending_trigger_off[key] = {
                    'reg': str(item['reg']),
                    'off': int(off_val)
                }

    def _run_handler_with_release(self, handler, key, data):
        try:
            handler(key, data)
        except Exception:
            _log.exception("[PLCHandler] Exception in handler %s for key %s", handler.__name__, key)
        finally:
            self._release_key(key)

    # -----------------------------------------------------------------------
    # Image capture
    # -----------------------------------------------------------------------

    @staticmethod
    def snapshot_capture_config(automation_ui) -> dict:
        cached = getattr(automation_ui, '_cached_capture_cfg', None)
        if cached is not None:
            return cached

        def _safe_float(widget) -> float:
            try:
                txt = widget.text().strip()
                return float(txt) if txt else 0.0
            except (ValueError, AttributeError):
                return 0.0

        def _safe_int(widget, default=0) -> int:
            try:
                if hasattr(widget, 'value') and callable(widget.value):
                    return int(widget.value())
                if hasattr(widget, 'currentText') and callable(widget.currentText):
                    txt = widget.currentText().strip()
                    return int(txt) if txt else default
                if hasattr(widget, 'text') and callable(widget.text):
                    txt = widget.text().strip()
                    return int(txt) if txt else default
            except Exception:
                pass
            return default

        cfg = {
            'gate':  {
                'pre':  {
                    'enabled': automation_ui.checkBox_join_gate_2.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_gate_2),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_gate_2),
                    'before':  automation_ui.checkBox_before_gate_2.isChecked(),
                    'after':   automation_ui.checkBox_after_gate_2.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_gate_2),
                },
                'post': {
                    'enabled': automation_ui.checkBox_join_gate_3.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_gate_3),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_gate_3),
                    'before':  automation_ui.checkBox_before_gate_3.isChecked(),
                    'after':   automation_ui.checkBox_after_gate_3.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_gate_3),
                },
            },
            'busy':  {
                'pre':  {
                    'enabled': automation_ui.checkBox_join_busy_2.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_busy_2),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_busy_2),
                    'before':  automation_ui.checkBox_before_busy_2.isChecked(),
                    'after':   automation_ui.checkBox_after_busy_2.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_busy_2),
                },
                'post': {
                    'enabled': automation_ui.checkBox_join_busy_3.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_busy_3),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_busy_3),
                    'before':  automation_ui.checkBox_before_busy_3.isChecked(),
                    'after':   automation_ui.checkBox_after_busy_3.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_busy_3),
                },
            },
            'ready': {
                'pre':  {
                    'enabled': automation_ui.checkBox_join_ready_2.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_ready_2),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_ready_2),
                    'before':  automation_ui.checkBox_before_ready_2.isChecked(),
                    'after':   automation_ui.checkBox_after_ready_2.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_ready_2),
                },
                'post': {
                    'enabled': automation_ui.checkBox_join_ready_3.isChecked(),
                    'value':   _safe_int(automation_ui.comboBox_value_ready_3),
                    'ordinal': _safe_int(automation_ui.spinBox_Ordinal_ready_3),
                    'before':  automation_ui.checkBox_before_ready_3.isChecked(),
                    'after':   automation_ui.checkBox_after_ready_3.isChecked(),
                    'delay':   _safe_float(automation_ui.lineEdit_timer_ready_3),
                },
            },
        }
        try:
            automation_ui._cached_capture_cfg = cfg
        except Exception:
            pass
        return cfg

    def _apply_signal_phase(self, cfg: dict, signals: dict, phase: str, sig_keys: list, key: str = "") -> tuple:
        """
        Thực thi ghi tuần tự các tín hiệu bắt buộc (gate, busy, ready) trong pha 'pre' hoặc 'post'
        theo đúng thứ tự ordinal, sử dụng cơ chế ghi đảm bảo (ACK 'OK' + Read-Back Verify + Retry).
        Trả về (all_ok: bool, failed_signals: list).
        """
        t_phase_start = time.perf_counter()
        tasks = []
        missing_signals = []
        for sig_key in sig_keys:
            phase_cfg = cfg.get(sig_key, {}).get(phase, {})
            if not phase_cfg.get('enabled'):
                continue
            sig = signals.get(sig_key)
            if not sig:
                missing_signals.append(sig_key)
                _log.warning(
                    "[_apply_signal_phase][%s] Pha '%s': Tín hiệu '%s' được bật nhưng không tìm thấy trong dict_signal_complete!",
                    key, phase, sig_key
                )
                continue
            reg = str(sig.get('reg', '') or '').strip()
            if not reg:
                missing_signals.append(sig_key)
                _log.warning(
                    "[_apply_signal_phase][%s] Pha '%s': Tín hiệu '%s' không có địa chỉ thanh ghi PLC!",
                    key, phase, sig_key
                )
                continue
            try:
                ordinal = int(phase_cfg.get('ordinal', 0))
            except (ValueError, TypeError):
                ordinal = 0
            tasks.append((ordinal, sig_key, phase_cfg, reg))

        tasks.sort(key=lambda x: x[0])

        failed_signals = list(missing_signals)
        written_summary = []

        for ordinal, sig_key, phase_cfg, reg in tasks:
            delay = float(phase_cfg.get('delay', 0.0) or 0.0)
            value = int(phase_cfg.get('value', 0))

            if phase_cfg.get('before'):
                if delay > 0:
                    time.sleep(delay)
                ok = self._write_plc_guaranteed(reg, value, max_retries=3, verify_readback=True)
            elif phase_cfg.get('after'):
                ok = self._write_plc_guaranteed(reg, value, max_retries=3, verify_readback=True)
                if delay > 0:
                    time.sleep(delay)
            else:
                # Nhánh dự phòng: enabled=True nhưng không tích cả before lẫn after -> vẫn phải ghi ngay!
                ok = self._write_plc_guaranteed(reg, value, max_retries=3, verify_readback=True)

            if ok:
                written_summary.append(f"{sig_key}({reg})={value}")
            else:
                failed_signals.append(f"{sig_key}({reg})={value}")

        elapsed_ms = (time.perf_counter() - t_phase_start) * 1000.0
        if failed_signals:
            _log.error(
                "[_apply_signal_phase][%s] ❌ Pha '%s' có tín hiệu lỗi: %s | Đã ghi OK: %s (%.1fms)",
                key, phase, failed_signals, written_summary, elapsed_ms
            )
            return False, failed_signals

        if written_summary:
            _log.info(
                "[_apply_signal_phase][%s] ✅ Pha '%s' xác nhận thành công (ACK+ReadBack): %s (%.1fms)",
                key, phase, ", ".join(written_summary), elapsed_ms
            )
        return True, []

    def handle_camera_disconnect(self, key):
        """
        Xử lý khi camera bị mất kết nối / chụp lỗi (lỏng cáp, hỏng camera, buffer None):
        Lập tức gửi giá trị OFF cho toàn bộ các tín hiệu đã chọn trong Program Signal Ready
        và cập nhật trạng thái luồng nền heartbeat sang status=False.
        """
        camera_name = str(key).replace('built-in-camera-', '').replace('built-in-', '').replace('camera-', '')
        self._log_and_toast('error', "[handle_camera_disconnect] ❌ Camera '%s' (key=%s) mất kết nối / chụp ảnh thất bại! Tiến hành OFF các tín hiệu PLC...", camera_name, key)

        if not self.processor:
            return

        plc_signals = {}
        matched_key = camera_name

        with getattr(self.processor, '_continuous_signals_lock', threading.RLock()):
            cont_dict = getattr(self.processor, '_continuous_signals_dict', {})
            for k, cfg in cont_dict.items():
                if k == camera_name or k == key or str(k) in str(key):
                    plc_signals = cfg.get('signals', {})
                    matched_key = k
                    break

        if not plc_signals and hasattr(self.processor, 'get_camera_program_signals'):
            cam_id = getattr(self.processor, 'dict_camera_name_to_id', {}).get(camera_name)
            plc_signals = self.processor.get_camera_program_signals(camera_name, cam_id)

        if plc_signals:
            if hasattr(self.processor, 'set_camera_continuous_status'):
                self.processor.set_camera_continuous_status(matched_key, plc_signals, status=False)
            elif hasattr(self.processor, '_write_camera_signals_now'):
                self.processor._write_camera_signals_now(plc_signals, status=False)

        if hasattr(self.processor, 'notify_camera_disconnect'):
            self.processor.notify_camera_disconnect(camera_name)

    def _ensure_camera_connected_status(self, key):
        """Khôi phục trạng thái ON (status=True) nếu camera trước đó từng bị lỗi nhưng nay đã chụp thành công."""
        if not self.processor:
            return
        camera_name = str(key).replace('built-in-camera-', '').replace('built-in-', '').replace('camera-', '')
        target_k = None
        plc_signals = None
        with getattr(self.processor, '_continuous_signals_lock', threading.RLock()):
            cont_dict = getattr(self.processor, '_continuous_signals_dict', {})
            for k, cfg in cont_dict.items():
                if (k == camera_name or k == key or str(k) in str(key)) and not cfg.get('status', True):
                    self._log_and_toast('info', "[_ensure_camera_connected_status] Camera '%s' đã kết nối và lấy ảnh lại thành công. Bật lại trạng thái ON.", camera_name)
                    target_k = k
                    plc_signals = cfg.get('signals', {})
                    break

        if target_k is not None and plc_signals:
            if hasattr(self.processor, 'set_camera_continuous_status'):
                self.processor.set_camera_continuous_status(target_k, plc_signals, status=True)
            elif hasattr(self.processor, '_write_camera_signals_now'):
                self.processor._write_camera_signals_now(plc_signals, status=True)

        if hasattr(self.processor, 'notify_camera_connect'):
            self.processor.notify_camera_connect(camera_name)

    def take_image(self, device, key, capture_cfg: dict):
        with self._signal_rwlock.read():
            signals = dict(self.dict_signal_complete.get(key, {}))
        def grab_with_retry(max_attempts: int = 3, delay: float = 0.03):
            for attempt in range(max_attempts):
                t0  = time.perf_counter()
                img = device.Retrieve_Image_Buffer()
                _log.debug('[take_image] Retrieve latency (attempt %d): %.2fms',
                           attempt + 1, (time.perf_counter() - t0) * 1000)
                if img is not None:
                    return img
                if attempt < max_attempts - 1:
                    time.sleep(delay)
            return None

        # Tạm khóa luồng ContinuousPLCSignalsWorker không ghi đè gate/busy/ready trong suốt chu kỳ chụp
        if self.processor and hasattr(self.processor, 'pause_camera_continuous_signals'):
            self.processor.pause_camera_continuous_signals(key)

        try:
            pre_ok, pre_failed = self._apply_signal_phase(
                capture_cfg, signals, 'pre', ['gate', 'busy', 'ready'], key=key
            )
            if not pre_ok:
                self._log_and_toast(
                    'error',
                    "[take_image][%s] ❌ Ghi tín hiệu pha PRE thất bại: %s",
                    key, pre_failed
                )
                if self.layer_core and hasattr(self.layer_core, 'notify_plc_communication_error'):
                    self.layer_core.notify_plc_communication_error()

            raw_image_rgb = grab_with_retry()

            if raw_image_rgb is None:
                self._log_and_toast('warning', '[%s] First grab failed — attempting camera soft reset...', key)
                try:
                    device.stop_grabbing_array_class()
                    time.sleep(0.1)
                    device.start_grabbing_array_class()
                    time.sleep(0.1)
                except Exception as e:
                    self._log_and_toast('error', '[%s] Camera soft reset failed: %s', key, e)
                raw_image_rgb = grab_with_retry()

            if raw_image_rgb is None:
                _log.error('[%s] Lấy ảnh từ camera thất bại (Mất kết nối Camera / lỗi phần cứng)!', key)
                self.handle_camera_disconnect(key)
                return None

            self._ensure_camera_connected_status(key)
            post_ok, post_failed = self._apply_signal_phase(
                capture_cfg, signals, 'post', ['gate', 'busy', 'ready'], key=key
            )
            if not post_ok:
                self._log_and_toast(
                    'error',
                    "[take_image][%s] ❌ Ghi tín hiệu pha POST thất bại: %s",
                    key, post_failed
                )
                if self.layer_core and hasattr(self.layer_core, 'notify_plc_communication_error'):
                    self.layer_core.notify_plc_communication_error()

            return raw_image_rgb
        finally:
            # Mở lại luồng ContinuousPLCSignalsWorker sau khi kết thúc pha post (kể cả khi gặp lỗi)
            if self.processor and hasattr(self.processor, 'resume_camera_continuous_signals'):
                self.processor.resume_camera_continuous_signals(key)

    # -----------------------------------------------------------------------
    # handler counter shot
    # -----------------------------------------------------------------------

    def counter_shot(self,key, automation_ui):

        counter_mode = self._update_counter_settings(automation_ui)
        read = self._safe_read_plc
        signals = dict(self.dict_signal_complete.get(key, {}))
        current_count = 0
        if counter_mode == 'PC':
            current_count = self._increment_counter(key)
        elif counter_mode == 'PLC':
            reg = signals.get(automation_ui.comboBox_increment_counter_signal_selected.currentText(), {}).get('reg')
            if reg:
                current_count = read(str(reg))
        elif counter_mode == 'PLC_TO_PC':
            current_count_pc = self._increment_counter(key)
            reg = signals.get(automation_ui.comboBox_increment_counter_signal_selected.currentText(), {}).get('reg')
            if reg:
                current_count_plc = read(str(reg))
                if current_count_pc == current_count_plc:
                    current_count = current_count_plc
                else:
                    self._log_and_toast('warning', "[%s] PC count (%s) and PLC count (%s) mismatch!", key, current_count_pc, current_count_plc)
                    current_count = current_count_plc
        
        return current_count

    # -----------------------------------------------------------------------
    # Mode handlers
    # -----------------------------------------------------------------------

    def handle_result_mode_auto(self, key: str, values: dict) -> None:
        start_time    = time.perf_counter()

        automation_ui = values.get('automation_ui')

        current_count = self.counter_shot(key, automation_ui)

        _log.info('[%s] Current count for: %s', key, current_count)
        
        num_model = values.get('shot', {}).get(str(current_count))
        if not num_model:
            _log.debug('[%s] No model for shot %s — skipping', key, current_count)
            return

        device = values.get('device')
        if not device:
            self._log_and_toast('error', '[%s] device is None at shot %s', key, current_count)
            self._warn("Cảnh báo", "Kiểm tra kết nối thiết bị Camera")
            return

        camera        = key.removeprefix('built-in-')
        key_model     = (camera, f'model-{num_model}')
        model_loader  = values.get('model_loader', {}).get(key_model)
        pyuic         = values.get('pyuic', {}).get(key_model)
        
        if not model_loader:
            self._log_and_toast('error', '[%s] model_loader missing for key_model=%s', key, key_model)
            return
        if not pyuic:
            self._log_and_toast('error', '[%s] pyuic missing for key_model=%s', key, key_model)
            return
        if not automation_ui:
            self._log_and_toast('error', '[%s] automation_ui missing', key)
            return

        # -------------------------------------------------------------------
        # TÍCH LŨY CẤU HÌNH THANH GHI VÀ GỬI VALUE STATE TRƯỚC KHI CHỤP ẢNH & CHẠY AI
        # (Chỉ gửi Value State ở lần tổng hợp: shot cuối của Cycle Frame hoặc Single Frame)
        # -------------------------------------------------------------------
        shot_cfg_rows = self._extract_shot_cfg_rows(pyuic, key_model)
        is_cycle_frame = automation_ui.radioButton_cycle_frame.isChecked()
        is_single_frame = automation_ui.radioButton_single_frame.isChecked()

        if is_cycle_frame:
            # Tích lũy cấu hình thanh ghi của shot hiện tại vào kho trước khi chụp/chạy AI
            self._accumulate_cfg_registers(key, shot_cfg_rows)

            shot_complete = values.get('shot_complete', 0)
            # Chỉ gửi Value State tại lần tổng hợp (shot cuối cùng của chu kỳ)
            if current_count >= shot_complete:
                self._init_cfg_registers(key)
        elif is_single_frame:
            # Single frame là chu kỳ 1 shot -> gửi Value State trước khi chụp/chạy AI
            self._init_cfg_registers(key, shot_cfg_rows)

        capture_cfg = self.snapshot_capture_config(automation_ui)

        try:
            raw_image = self.take_image(device, key, capture_cfg)
        except Exception:
            _log.exception('[%s] take_image failed at shot %s', key, current_count)
            self.handle_camera_disconnect(key)
            self._warn("Cảnh báo", "Lỗi lấy ảnh từ camera")
            return

        if raw_image is None:
            _log.error('[%s] raw_image is None at shot %s', key, current_count)
            self.handle_camera_disconnect(key)
            self._warn("Cảnh báo", "Kiểm tra kết nối thiết bị Camera")
            return

        if not raw_image.flags['C_CONTIGUOUS']:
            raw_image = np.ascontiguousarray(raw_image)

        model_processor = self.processor.dict_processors.get(key_model)
        if not model_processor or not model_processor.process_image_func:
            self._log_and_toast('error', '[%s] process_image_func is missing for key_model=%s. Check model loading (e.g., YoloFactory result_model).', key, key_model)
            return

        shot_complete = values.get('shot_complete', 0)
        try:
            res_process = model_processor.process_image_func(
                raw_image, model_loader, pyuic, camera, key_model,
                current_count=current_count, shot_complete=shot_complete
            )
            if len(res_process) >= 5:
                result_img, flag, list_register, logo_text, cfg_rows = res_process[:5]
            else:
                result_img, flag, list_register, logo_text = res_process[:4]
                cfg_rows = shot_cfg_rows
        except Exception:
            _log.exception('[%s] process_image_func failed at shot %s', key, current_count)
            return

        if is_cycle_frame:
            if cfg_rows:
                self._accumulate_cfg_registers(key, cfg_rows)
            self._accumulate_registers(key, list_register or {}, is_shot_ok=bool(flag))

            shot_complete = values.get('shot_complete', 0)

            if current_count >= shot_complete:
                all_registers = self._pop_registers(key)
                is_all_ok = self._pop_cycle_flag(key)

                try:
                    with self._signal_rwlock.read():
                        comp_sig  = self._resolve_signal(key, 'completed')
                        reset_sig = self._resolve_signal(key, 'component')
                except KeyError:
                    _log.exception('[%s] Missing complete/reset signal in dict_signal_complete', key)
                    if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                        self._reset_counter(key)
                    return

                plc_tasks = []
                if all_registers:
                    _log.info('[%s] Registers to write (OK/NG): %s', key, all_registers)
                    if isinstance(all_registers, dict):
                        for reg, val in all_registers.items():
                            if val is not None and str(val).strip() != "" and str(val).strip().lower() not in ('none', 'no value', 'null'):
                                plc_tasks.append((reg, val))
                    else:
                        for reg in all_registers:
                            if reg and str(reg).strip():
                                plc_tasks.append((reg, 1))
                if is_all_ok and reset_sig:
                    _log.info(f'Send Reset Signal OK {reset_sig}')
                    plc_tasks.append((reset_sig.get('reg'), int(reset_sig.get('on', 1))))

                if comp_sig:
                    _log.info(f'Send Complete Signal {comp_sig}')
                    plc_tasks.append((comp_sig.get('reg'), int(comp_sig.get('on', 1))))

                self._dispatch_plc_writes(plc_tasks)

                if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                    self._reset_counter(key)

                _log.info('[%s] Complete Cycle Shot %s | registers written: %s', key, current_count, len(all_registers))
                _log.info(f'_____________COMPLETE A CYCLE FRAME FROM {key.upper()}_____________')
                _log.info(f'* Restart New Cycle')

        elif is_single_frame:
            try:
                with self._signal_rwlock.read():
                    comp_sig  = self._resolve_signal(key, 'completed')
                    reset_sig = self._resolve_signal(key, 'component')
            except KeyError:
                _log.exception('[%s] Missing complete/reset signal in dict_signal_complete', key)
                if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                    self._reset_counter(key)
                return

            plc_tasks = []
            if list_register:
                _log.info('[%s] Single frame registers to write (OK/NG): %s', key, list_register)
                if isinstance(list_register, dict):
                    for reg, val in list_register.items():
                        if val is not None and str(val).strip() != "" and str(val).strip().lower() not in ('none', 'no value', 'null'):
                            plc_tasks.append((reg, val))
                else:
                    for reg in list_register:
                        if reg and str(reg).strip():
                            plc_tasks.append((reg, 1))

            if flag and reset_sig:
                _log.info(f'Send Reset Signal OK {reset_sig}')
                plc_tasks.append((reset_sig.get('reg'), int(reset_sig.get('on', 1))))

            if comp_sig:
                _log.info(f'Send Complete Signal {comp_sig}')
                plc_tasks.append((comp_sig.get('reg'), int(comp_sig.get('on', 1))))

            self._dispatch_plc_writes(plc_tasks)

            if current_count >= shot_complete:
                if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                    self._reset_counter(key)

            _log.info('[%s] Complete Single frame %s | registers written: %s', key, current_count, len(list_register))
            _log.info(f'_____________COMPLETE A SINGLE FRAME FROM {key.upper()}_____________')
            _log.info(f'* Restart New Single Frame')

        state_str = 'OK' if flag else 'NG'
        image_format = pyuic.Image_format.currentText().strip() if hasattr(pyuic, 'Image_format') else 'PNG'

        chk_orig = pyuic.checkBox_OK_image_original if flag else pyuic.checkBox_NG_image_original
        path_orig = (pyuic.lineEdit_OK_image_original if flag else pyuic.lineEdit_NG_image_original).text().strip()

        chk_det = pyuic.checkBox_OK_image_detected if flag else pyuic.checkBox_NG_image_detected
        path_det = (pyuic.lineEdit_OK_image_detected if flag else pyuic.lineEdit_NG_image_detected).text().strip()
        if not path_det and path_orig:
            path_det = path_orig

        if chk_orig.isChecked() and path_orig and raw_image is not None:
            self.executor.submit(
                self._save_single_image,
                raw_image,
                path_orig,
                key,
                state_str,
                'Original',
                image_format,
                False
            )

        if chk_det.isChecked() and path_det and result_img is not None:
            save_in_sub = (path_det == path_orig and chk_orig.isChecked())
            self.executor.submit(
                self._save_single_image,
                result_img.copy(),
                path_det,
                key,
                state_str,
                'Detected',
                image_format,
                save_in_sub
            )
        elapsed = (time.perf_counter() - start_time) * 1000
        hud_ctx = self._extract_hud_context(pyuic, result_img)
        display_img = self._resolve_live_display_image(raw_image, result_img, hud_ctx)
        self.signals.update_display.emit(
            [(key_model, pyuic, display_img, flag, list_register, logo_text, raw_image, result_img, hud_ctx)],
            f"⏱️: {elapsed:.2f} ms",
        )

    # -----------------------------------------------------------------------
    # Mode handlers mode manual
    # -----------------------------------------------------------------------

    def handle_result_mode_auto_manual(self, key: str, values: dict) -> None:
        time_start = time.perf_counter()
        start_time    = time.perf_counter()

        automation_ui = values.get('automation_ui')

        current_count = self.counter_shot(key, automation_ui)
        
        num_model = values.get('shot', {}).get(str(current_count))
        if not num_model:
            _log.debug('[%s] No model for shot %s — skipping', key, current_count)
            return

        camera        = key.removeprefix('built-in-')
        key_model     = (camera, f'model-{num_model}')
        model_loader  = values.get('model_loader', {}).get(key_model)
        pyuic         = values.get('pyuic', {}).get(key_model)
        
        if not model_loader:
            _log.error('[%s] model_loader missing for key_model=%s', key, key_model)
            return
        if not pyuic:
            _log.error('[%s] pyuic missing for key_model=%s', key, key_model)
            return
        if not automation_ui:
            _log.error('[%s] automation_ui missing', key)
            return

        # Snapshot UI state trên main thread trước khi chuyển sang background thread
        capture_cfg = self.snapshot_capture_config(automation_ui)
        # time.sleep(30)
        import random
        folder_path = r'C:\Users\VDM\Documents\New folder'
        image_extensions = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp')
        images = [f for f in os.listdir(folder_path) if f.lower().endswith(image_extensions)]
        if images:
            random_image_name = random.choice(images)
            raw_image = os.path.join(folder_path, random_image_name) 
                
        raw_image = cv2.imread(raw_image)
        if raw_image is not None:
            raw_image = cv2.cvtColor(raw_image, cv2.COLOR_BGR2RGB)

        shot_complete = values.get('shot_complete', 0)
        try:
            model_processor = self.processor.dict_processors.get(key_model)
            if not model_processor or not model_processor.process_image_func:
                _log.error('[%s] process_image_func is missing for key_model=%s', key, key_model)
                return
            result_img, flag, list_register, logo_text, _ = model_processor.process_image_func(
                raw_image, model_loader, pyuic, camera, key_model,
                current_count=current_count, shot_complete=shot_complete
            )
        except Exception:
            _log.exception('[%s] process_image_func failed at shot %s', key, current_count)
            return

        elapsed = (time.perf_counter() - start_time) * 1000

        self._accumulate_registers(key, list_register or [])

        shot_complete = values.get('shot_complete', 0)
        if current_count >= shot_complete:
            all_registers = self._pop_registers(key)

            try:
                with self._signal_rwlock.read():
                    comp_sig  = dict(self.dict_signal_complete[key]['complete'])
                    reset_sig = dict(self.dict_signal_complete[key]['reset_ok'])
            except KeyError:
                _log.exception('[%s] Missing complete/reset signal in dict_signal_complete', key)
                if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                    self._reset_counter(key)
                return

            if all_registers:
                _log.info('[%s] NG registers: %s', key, all_registers)
                if isinstance(all_registers, dict):
                    for reg, val in all_registers.items():
                        if reg and str(reg).strip():
                            self._safe_write_plc(str(reg).strip(), val)
            else:
                self._safe_write_plc(str(reset_sig['reg']), int(reset_sig['on']))

            self._safe_write_plc(str(comp_sig['reg']), int(comp_sig['on']))
            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                self._reset_counter(key)
            _log.info('[%s] Complete shot %s | registers: %s | %.2fms',
                      key, current_count, len(all_registers), elapsed)

        state_str = 'OK' if flag else 'NG'
        image_format = pyuic.Image_format.currentText().strip() if hasattr(pyuic, 'Image_format') else 'PNG'

        chk_orig = pyuic.checkBox_OK_image_original if flag else pyuic.checkBox_NG_image_original
        path_orig = (pyuic.lineEdit_OK_image_original if flag else pyuic.lineEdit_NG_image_original).text().strip()

        chk_det = pyuic.checkBox_OK_image_detected if flag else pyuic.checkBox_NG_image_detected
        path_det = (pyuic.lineEdit_OK_image_detected if flag else pyuic.lineEdit_NG_image_detected).text().strip()
        if not path_det and path_orig:
            path_det = path_orig

        # Tích ô nào thì lưu ảnh vào ô đó độc lập, không xét điều kiện ràng buộc lẫn nhau
        if chk_orig.isChecked() and path_orig and raw_image is not None:
            self.executor.submit(
                self._save_single_image,
                raw_image,
                path_orig,
                key,
                state_str,
                'Original',
                image_format,
                False
            )

        if chk_det.isChecked() and path_det and result_img is not None:
            save_in_sub = (path_det == path_orig and chk_orig.isChecked())
            self.executor.submit(
                self._save_single_image,
                result_img.copy(),
                path_det,
                key,
                state_str,
                'Detected',
                image_format,
                save_in_sub
            )
        
        hud_ctx = self._extract_hud_context(pyuic, result_img)
        display_img = self._resolve_live_display_image(raw_image, result_img, hud_ctx)
        self.signals.update_display.emit(
            [(key_model, pyuic, display_img, flag, list_register, logo_text, raw_image, result_img, hud_ctx)],
            f"⏱️: {elapsed:.2f} ms",
        )
        time_end = time.perf_counter()
        time_elapsed = (time_end - time_start) * 1000
        time_str = f"⏱️: {time_elapsed:.2f} ms"

    # -----------------------------------------------------------------------
    # Mode handlers mode_geji
    # -----------------------------------------------------------------------
    def handle_result_mode_geji(self, key, values):
        start_time = time.perf_counter()
        automation_ui = values.get('automation_ui')
        current_count = self._increment_counter(key)
        num_model = values.get('shot', {}).get(str(current_count))
        device = values.get('device')
        if not device:
            _log.error('[handle_result_mode_geji][%s] device is None', key)
            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                self._reset_counter(key)
            self._warn("Cảnh báo", "Kiểm tra kết nối thiết bị Camera")
            return

        camera    = key.removeprefix('built-in-')
        key_model     = (camera, f'model-{num_model}')
        pyuic     = values.get('pyuic', {}).get(key_model)
        mirror_dev = values.get('mirror_dev')

        if pyuic is None:
            _log.error('[handle_result_mode_geji][%s] pyuic missing for key_model=%s', key, key_model)
            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                self._reset_counter(key)
            return

        try:
            raw_image_rgb = device.Retrieve_Image_Buffer()
        except Exception:
            _log.exception('[handle_result_mode_geji][%s] Retrieve_Image_Buffer failed', key)
            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                self._reset_counter(key)
            return

        MIRROR_DATA_CAMERA1 = mirror_dev.MIRROR_DATA_CAMERA1
        CONFIG_CAMERA1 = mirror_dev.CONFIG_CAMERA1
        
        try:
            obj        = KiemGuong(MIRROR_DATA_CAMERA1, CONFIG_CAMERA1)
            img, check, dict_data = obj.run(raw_image_rgb)
        except Exception:
            _log.exception('[handle_result_mode_geji][%s] KiemGuong.run failed', key)
            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                self._reset_counter(key)
            return

        result_img = img
        flag       = check

        if mirror_dev:
            self.signals.update_mirror_ui.emit(mirror_dev, dict_data)

        list_register = {}
        if mirror_dev and hasattr(mirror_dev, 'get_plc_result_registers'):
            try:
                mirror_plc_regs = mirror_dev.get_plc_result_registers(dict_data)
                if mirror_plc_regs:
                    _log.info('[handle_result_mode_geji][%s] Mirror result registers to PLC: %s', key, mirror_plc_regs)
                    list_register.update(mirror_plc_regs)
            except Exception as e_reg:
                _log.error('[handle_result_mode_geji][%s] Lỗi lấy thanh ghi Mirror: %s', key, e_reg)

        try:
            with self._signal_rwlock.read():
                reset_ok_sig = self._resolve_signal(key, 'component')
                complete_sig = self._resolve_signal(key, 'completed')
        except KeyError:
            _log.exception('[handle_result_mode_geji][%s] Missing signal config in dict_signal_complete', key)
            reset_ok_sig = None
            complete_sig = None

        plc_tasks = []

        if list_register:
            for m_reg, m_val in list_register.items():
                plc_tasks.append((m_reg, m_val))

        if reset_ok_sig and reset_ok_sig.get('reg'):
            reg_target = str(reset_ok_sig['reg']).strip()
            if flag:
                val_on = reset_ok_sig.get('on', 1)
                plc_tasks.append((reg_target, int(val_on)))
            else:
                val_off = reset_ok_sig.get('off')
                if val_off is not None and str(val_off).strip() != "" and str(val_off).strip().lower() not in ('none', 'no value'):
                    plc_tasks.append((reg_target, int(val_off)))

        if complete_sig and complete_sig.get('reg'):
            val_comp = complete_sig.get('on', 1)
            plc_tasks.append((str(complete_sig['reg']).strip(), int(val_comp)))
  
        if plc_tasks:
            self._dispatch_plc_writes(plc_tasks)

        elapsed       = (time.perf_counter() - start_time) * 1000
        if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
            self._reset_counter(key)
        hud_ctx = self._extract_hud_context(pyuic, result_img)
        display_img = self._resolve_live_display_image(raw_image_rgb, result_img, hud_ctx)
        self.signals.update_display.emit(
            [(key_model, pyuic, display_img, flag, list_register, "Mirror (Use Mirror Model)", raw_image_rgb, result_img, hud_ctx)],
            f"⏱️: {elapsed:.2f} ms",
        )

    # -----------------------------------------------------------------------
    # auto_logging_ui
    # -----------------------------------------------------------------------

    def handle_auto_logging_table_ui(self, key: str, values: dict) -> None:
        camera        = key.removeprefix('built-in-')
        auto_log_ui = values.get('auto_logging_ui')
        if not auto_log_ui: return

        table_logging = auto_log_ui.tableWidget
        
        if not hasattr(self, 'register_table_logging') or not isinstance(self.register_table_logging, dict):
            self.register_table_logging = {}

        if not hasattr(self, '_last_logging_plc_val') or not isinstance(self._last_logging_plc_val, dict):
            self._last_logging_plc_val = {}

        for reg in list(self.register_table_logging.keys()):
            self.register_table_logging[reg] = [
                item for item in self.register_table_logging[reg] if item.get('key') != key
            ]
            if not self.register_table_logging[reg]:
                del self.register_table_logging[reg]

        for row in range(table_logging.rowCount()):
            container = table_logging.cellWidget(row, 0)
            if container is not None:
                chk = container.findChild(QCheckBox)
                if chk and chk.isChecked():
                    reg_item = table_logging.item(row, 7)
                    val_on_item = table_logging.item(row, 8)
                    val_off_item = table_logging.item(row, 9)
                    path_item = table_logging.item(row, 1)
                    desc_item = table_logging.item(row, 2)
                    
                    register = reg_item.text().strip() if reg_item else ""
                    val_on = val_on_item.text().strip() if val_on_item else ""
                    val_off = val_off_item.text().strip() if val_off_item else ""
                    path = path_item.text().strip() if path_item else ""
                    desc = desc_item.text().strip() if desc_item else ""
                    
                    cam_combo = table_logging.cellWidget(row, 3)
                    model_combo = table_logging.cellWidget(row, 4)
                    shot_combo = table_logging.cellWidget(row, 5)
                    
                    sel_cam = cam_combo.currentText() if cam_combo else ""
                    sel_model = model_combo.currentText() if model_combo else ""
                    sel_shot = shot_combo.currentText().strip() if shot_combo else "None"

                    if register:
                        self.register_table_logging.setdefault(register, []).append({
                            'path_image': path,
                            'description': desc,
                            'selected_camera': sel_cam,
                            'selected_model': sel_model,
                            'selected_shot': sel_shot,
                            'value_on': val_on,
                            'value_off': val_off,
                            'values': values,
                            'key': key
                        })

        if hasattr(self, '_last_logging_plc_val') and isinstance(self._last_logging_plc_val, dict):
            for reg in list(self._last_logging_plc_val.keys()):
                if reg not in self.register_table_logging:
                    del self._last_logging_plc_val[reg]

    def handle_auto_logging_process_image(self):
        if not getattr(self, 'register_table_logging', None):
            return

        if not hasattr(self, '_last_logging_plc_val') or not isinstance(self._last_logging_plc_val, dict):
            self._last_logging_plc_val = {}

        for register, list_configs in list(self.register_table_logging.items()):
            try:
                plc_raw = self._safe_read_plc(register)
                if plc_raw is None or str(plc_raw).strip() == "":
                    continue
                plc_val = int(plc_raw)
            except (ValueError, TypeError):
                continue

            last_val = self._last_logging_plc_val.get(register)
            if last_val is not None and last_val == plc_val:
                continue

            # Cập nhật latch giá trị vừa đọc từ PLC
            self._last_logging_plc_val[register] = plc_val

            # Lọc các cấu hình khớp chính xác với value_on
            matching_configs = []
            for data_info in list_configs:
                raw_target = data_info.get('value_on', data_info.get('value', 1))
                try:
                    target_val = int(raw_target)
                except (ValueError, TypeError):
                    continue
                if target_val == plc_val:
                    matching_configs.append(data_info)

            if not matching_configs:
                continue

            for data_info in matching_configs:
                key = data_info['key']
                if self._flag_logging.get(key, False):
                    continue
                self._flag_logging[key] = True

                try:
                    start_time = time.perf_counter()
                    values = data_info['values']
                    camera = key.removeprefix('built-in-')
                    key_model = (data_info['selected_camera'], data_info['selected_model'])
                    path = data_info['path_image']
                    model_loader = values.get('model_loader', {}).get(key_model)
                    pyuic = values.get('pyuic', {}).get(key_model)
                    automation_ui = values.get('automation_ui')

                    if not os.path.exists(path):
                        _log.error('[%s] Đường dẫn không tồn tại: %s', key, path)
                        continue

                    if not pyuic:
                        _log.error('[%s] pyuic is None for key_model=%s', key, key_model)
                        continue
                    
                    if not model_loader:
                        _log.error('[%s] model_loader is None for key_model=%s', key, key_model)
                        continue

                    # Nếu cột Select Shot chỉ định cụ thể (Shot 1..N) -> ưu tiên lấy shot đó;
                    # nếu để None -> đếm theo counter_shot của hệ thống như cũ.
                    sel_shot_raw = str(data_info.get('selected_shot') or 'None').strip()
                    explicit_shot = None
                    if sel_shot_raw and sel_shot_raw.lower() != 'none':
                        import re as _re_shot
                        _m_digits = _re_shot.findall(r'\d+', sel_shot_raw)
                        if _m_digits:
                            _v_shot = int(_m_digits[0])
                            if _v_shot >= 1:
                                explicit_shot = _v_shot

                    if explicit_shot is not None:
                        current_count = explicit_shot
                        _log.info('[%s] Auto logging using explicit Select Shot: %s', key, current_count)
                    else:
                        current_count = self.counter_shot(key, automation_ui)
                        try:
                            current_count = int(current_count)
                        except (ValueError, TypeError):
                            current_count = 1
                        _log.info('[%s] Auto logging current count for: %s', key, current_count)

                    shot_cfg_rows = self._extract_shot_cfg_rows(pyuic, key_model)
                    is_cycle_frame = automation_ui.radioButton_cycle_frame.isChecked() if (automation_ui and hasattr(automation_ui, 'radioButton_cycle_frame')) else False
                    is_single_frame = automation_ui.radioButton_single_frame.isChecked() if (automation_ui and hasattr(automation_ui, 'radioButton_single_frame')) else True

                    shot_complete = values.get('shot_complete', 0)
                    if not shot_complete and isinstance(values.get('shot'), dict):
                        shot_complete = len(values.get('shot'))
                    try:
                        shot_complete = int(shot_complete)
                    except (ValueError, TypeError):
                        shot_complete = 0

                    if is_cycle_frame:
                        self._accumulate_cfg_registers(key, shot_cfg_rows)
                        if current_count >= shot_complete:
                            self._init_cfg_registers(key)
                    elif is_single_frame:
                        self._init_cfg_registers(key, shot_cfg_rows)

                    _log.info('[%s] handle_auto_logging_process_image — processing image: %s (register=%s, value_on=%s, shot=%s/%s)', key, path, register, plc_val, current_count, shot_complete)
                    raw_image = cv2.imread(path)
                    if raw_image is None:
                        _log.error('[%s] cv2.imread returned None for: %s', key, path)
                        continue

                    raw_image = cv2.cvtColor(raw_image, cv2.COLOR_BGR2RGB)
                    if not raw_image.flags['C_CONTIGUOUS']:
                        raw_image = np.ascontiguousarray(raw_image)

                    model_processor = self.processor.dict_processors.get(key_model) if (self.processor and hasattr(self.processor, 'dict_processors')) else None
                    if not model_processor or not getattr(model_processor, 'process_image_func', None):
                        proc = getattr(self.processor, 'processor', self.processor)
                        if hasattr(proc, 'process_image_func'):
                            model_processor = proc
                        else:
                            _log.error('[%s] process_image_func is missing for key_model=%s', key, key_model)
                            continue

                    try:
                        res_process = model_processor.process_image_func(
                            raw_image, model_loader, pyuic, camera, key_model,
                            current_count=current_count, shot_complete=shot_complete
                        )
                        if len(res_process) >= 5:
                            result_img, flag, list_register, logo_text, cfg_rows = res_process[:5]
                        else:
                            result_img, flag, list_register, logo_text = res_process[:4]
                            cfg_rows = shot_cfg_rows or getattr(pyuic, '_cached_model_config', [])
                    except Exception:
                        _log.exception('[%s] process_image_func failed for logging image %s at shot %s', key, path, current_count)
                        continue

                    if is_cycle_frame:
                        if cfg_rows:
                            self._accumulate_cfg_registers(key, cfg_rows)
                        self._accumulate_registers(key, list_register or {}, is_shot_ok=bool(flag))

                        if current_count >= shot_complete:
                            all_registers = self._pop_registers(key)
                            is_all_ok = self._pop_cycle_flag(key)

                            try:
                                with self._signal_rwlock.read():
                                    comp_sig  = self._resolve_signal(key, 'completed')
                                    reset_sig = self._resolve_signal(key, 'component')
                            except KeyError:
                                _log.exception('[%s] Missing complete/reset signal in dict_signal_complete', key)
                                if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                                    self._reset_counter(key)
                                continue

                            plc_tasks = []
                            if all_registers:
                                _log.info('[%s] Auto logging registers to write (OK/NG): %s', key, all_registers)
                                if isinstance(all_registers, dict):
                                    for reg_addr, reg_val in all_registers.items():
                                        if reg_val is not None and str(reg_val).strip() != "" and str(reg_val).strip().lower() not in ('none', 'no value', 'null'):
                                            plc_tasks.append((reg_addr, reg_val))
                                else:
                                    for reg_addr in all_registers:
                                        if reg_addr and str(reg_addr).strip():
                                            plc_tasks.append((reg_addr, 1))
                            if is_all_ok and reset_sig:
                                _log.info('[%s] Send Reset Signal OK %s', key, reset_sig)
                                plc_tasks.append((reset_sig.get('reg'), int(reset_sig.get('on', 1))))

                            if comp_sig:
                                _log.info('[%s] Send Complete Signal %s', key, comp_sig)
                                plc_tasks.append((comp_sig.get('reg'), int(comp_sig.get('on', 1))))

                            if plc_tasks:
                                self._dispatch_plc_writes(plc_tasks)
                            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                                self._reset_counter(key)
                            _log.info('[%s] Complete Auto Logging Cycle Shot %s | registers written: %s', key, current_count, len(all_registers))
                            _log.info(f'_____________COMPLETE AN AUTO LOGGING CYCLE FRAME FROM {key.upper()}_____________')
                            _log.info(f'* Restart New Cycle')

                    elif is_single_frame:
                        try:
                            with self._signal_rwlock.read():
                                comp_sig  = self._resolve_signal(key, 'completed')
                                reset_sig = self._resolve_signal(key, 'component')
                        except KeyError:
                            _log.exception('[handle_auto_logging][%s] Missing signal config in dict_signal_complete', key)
                            comp_sig = None
                            reset_sig = None

                        plc_tasks = []
                        if list_register:
                            _log.info('[%s] Logging single frame registers to write (OK/NG): %s', key, list_register)
                            if isinstance(list_register, dict):
                                for reg_addr, reg_val in list_register.items():
                                    if reg_val is not None and str(reg_val).strip() != "" and str(reg_val).strip().lower() not in ('none', 'no value', 'null'):
                                        plc_tasks.append((reg_addr, reg_val))
                            else:
                                for reg_addr in list_register:
                                    if reg_addr and str(reg_addr).strip():
                                        plc_tasks.append((reg_addr, 1))

                        if flag and reset_sig:
                            _log.info('[%s] Send Reset Signal OK %s', key, reset_sig)
                            plc_tasks.append((reset_sig.get('reg'), int(reset_sig.get('on', 1))))

                        if comp_sig:
                            _log.info('[%s] Send Complete Signal %s', key, comp_sig)
                            plc_tasks.append((comp_sig.get('reg'), int(comp_sig.get('on', 1))))

                        if plc_tasks:
                            self._dispatch_plc_writes(plc_tasks)
                        _log.info('[%s] Complete Auto Logging Single frame %s | registers written: %s', key, current_count, len(list_register or {}))

                        if current_count >= shot_complete:
                            if automation_ui and hasattr(automation_ui, 'radioButton_reset') and automation_ui.radioButton_reset.isChecked():
                                self._reset_counter(key)


                    elapsed = (time.perf_counter() - start_time) * 1000
                    hud_ctx = self._extract_hud_context(pyuic, result_img)
                    display_img = self._resolve_live_display_image(raw_image, result_img, hud_ctx)
                    self.signals.update_display.emit(
                        [(key_model, pyuic, display_img, flag, list_register, logo_text or "Logging (Model Representation Mapping)", raw_image, result_img, hud_ctx)],
                        f"⏱️: {elapsed:.2f} ms",
                    )

                    if not flag:
                        _log.info('[%s] NG detected for image: %s', key, path)
                finally:
                    self._flag_logging[key] = False


    # -----------------------------------------------------------------------
    # UI update slot (main thread)
    # -----------------------------------------------------------------------

    def get_display_mode(self) -> str:
        """Lấy chế độ hiển thị từ giao diện chính (Show Bounding Boxes / Hide Bounding Boxes)."""
        try:
            if hasattr(self, 'processor') and self.processor:
                if hasattr(self.processor, 'display_mode') and self.processor.display_mode:
                    return str(self.processor.display_mode).strip()
                if hasattr(self.processor, 'ui_mother') and self.processor.ui_mother:
                    cb = getattr(self.processor.ui_mother, 'comboBox_display_mode', None)
                    if cb is not None:
                        return cb.currentText().strip()
        except Exception as e:
            _log.warning("[get_display_mode] Error reading display mode: %s", e)
        return "Show Bounding Boxes"

    def get_hud_mode(self) -> str:
        """Lấy chế độ hiển thị HUD live (Show HUD / Show HUD (ONLY NG) / Hide HUD)."""
        try:
            if hasattr(self, 'processor') and self.processor:
                if hasattr(self.processor, 'hud_mode') and self.processor.hud_mode:
                    return str(self.processor.hud_mode).strip()
                if hasattr(self.processor, 'ui_mother') and self.processor.ui_mother:
                    cb = getattr(self.processor.ui_mother, 'comboBox_display_HUD', None)
                    if cb is not None:
                        txt = cb.currentText().strip()
                        if txt:
                            return txt
        except Exception as e:
            _log.warning("[get_hud_mode] Error reading HUD mode: %s", e)
        return "Show HUD"

    def _extract_hud_context(self, pyuic, result_img):
        """Trích xuất ngữ cảnh HUD khớp chính xác với result_img vừa chạy (tránh lệch frame đa luồng)."""
        if pyuic is None or result_img is None:
            return None
        ctx = getattr(pyuic, '_last_hud_context', None)
        if (
            isinstance(ctx, dict)
            and ctx.get('result_id') == id(result_img)
            and ctx.get('no_hud_img') is not None
        ):
            return ctx
        return None

    def _resolve_live_display_image(self, raw_image, result_img, hud_ctx=None):
        """
        Chọn ảnh hiển thị LIVE theo comboBox_display_mode và comboBox_display_HUD.
        Lưu ý: Hàm này CHỈ áp dụng cho màn hình hiển thị live; ảnh lưu QA/QC (Detected)
        luôn dùng `result_img` đầy đủ HUD + kết quả đo OK/NG.
        """
        display_mode = self.get_display_mode()
        if display_mode == "Hide Bounding Boxes" and raw_image is not None:
            return raw_image

        from module_3.hud_renderer import (
            HUD_MODE_HIDE,
            HUD_MODE_NG_ONLY,
            normalize_hud_mode,
            render_compact_inspection_hud,
        )
        hud_mode = normalize_hud_mode(self.get_hud_mode())
        if isinstance(hud_ctx, dict) and hud_ctx.get('no_hud_img') is not None:
            if hud_mode == HUD_MODE_HIDE:
                return hud_ctx['no_hud_img']
            if hud_mode == HUD_MODE_NG_ONLY:
                try:
                    return render_compact_inspection_hud(
                        hud_ctx['no_hud_img'],
                        hud_ctx.get('draw_list') or [],
                        hud_ctx.get('fail_labels'),
                        title_text=hud_ctx.get('title_text') or "INSPECTION HUD",
                        hud_mode=HUD_MODE_NG_ONLY,
                        max_height_ratio=0.38,
                        copy_image=True,
                    )
                except Exception as e:
                    _log.warning("[_resolve_live_display_image] ONLY NG HUD render fallback: %s", e)
        return result_img if result_img is not None else raw_image

    def clear_ui_caches(self):
        """Xóa cache kích thước label và pixmap khi thay đổi layout mode."""
        self._label_sizes.clear()
        with self._pixmap_cache_lock:
            self._pixmap_cache.clear()

    def re_render_latest_ui(self):
        """Hiển thị lại ảnh kết quả gần nhất khớp với layout mode, display mode hoặc HUD mode mới."""
        if not getattr(self, '_last_results_map', None):
            return
        for key_model, val in list(self._last_results_map.items()):
            if isinstance(val, dict):
                raw_img = val.get('raw_image')
                res_img = val.get('result_img')
                hud_ctx = val.get('hud_ctx')
                cur_img = self._resolve_live_display_image(raw_img, res_img, hud_ctx)
                if cur_img is None:
                    continue
                item = (val['key_model'], val['pyuic'], cur_img, val['flag'], val['list_register'], val.get('logo_text', ''), raw_img, res_img, hud_ctx)
                self.update_ui_slot([item], val['time_str'])
            elif isinstance(val, (tuple, list)) and len(val) == 2:
                item, time_str = val
                self.update_ui_slot([item], time_str)

    def update_ui_slot(self, results, time_str):
        if not hasattr(self, '_last_results_map'):
            self._last_results_map = {}
        for item in results:
            try:
                hud_ctx = None
                if len(item) >= 9:
                    key_model, _pyuic5, display_img, flag, list_register, logo_text, raw_image, base_result_img, hud_ctx = item[:9]
                elif len(item) == 8:
                    key_model, _pyuic5, display_img, flag, list_register, logo_text, raw_image, base_result_img = item[:8]
                elif len(item) == 7:
                    key_model, _pyuic5, display_img, flag, list_register, logo_text, raw_image = item[:7]
                    base_result_img = display_img
                else:
                    key_model, _pyuic5, display_img, flag, list_register, logo_text = item[:6]
                    raw_image = None
                    base_result_img = display_img

                set_style = 'background-color:#2e7d32; color:white' if flag else 'background-color:#c62828; color:white'
                result_text = "OK" if flag else "NG"
                if logo_text and display_img is not None:
                    render_img = display_img.copy()
                    img_h, img_w = render_img.shape[:2]
                    font = cv2.FONT_HERSHEY_SIMPLEX
                    font_scale = max(0.4, min(0.55, img_w / 3000.0))
                    thickness = 1
                    (tw, th), baseline = cv2.getTextSize(logo_text, font, font_scale, thickness)
                    
                    pad_x = 8
                    pad_y = 5
                    margin_x = 10
                    margin_y = 8
                    
                    box_w = tw + 2 * pad_x
                    box_h = th + baseline + 2 * pad_y
                    
                    x2 = img_w - margin_x
                    y2 = img_h - margin_y
                    x1 = max(0, x2 - box_w)
                    y1 = max(0, y2 - box_h)
                    
                    if x2 > x1 and y2 > y1:
                        roi = render_img[y1:y2, x1:x2]
                        overlay_roi = roi.copy()
                        
                        # Nền đen mờ tinh tế cho watermark
                        cv2.rectangle(overlay_roi, (0, 0), (x2 - x1, y2 - y1), (25, 25, 25), -1)
                        # Chữ watermark màu trắng xám sắc nét, thanh mảnh
                        cv2.putText(overlay_roi, logo_text, (pad_x, pad_y + th), font, font_scale, (225, 225, 225), thickness, cv2.LINE_AA)
                        
                        # Blend overlay với ROI gốc (65% độ đậm cho chữ, 35% giữ lại nền ảnh)
                        cv2.addWeighted(overlay_roi, 0.65, roi, 0.35, 0, roi)
                        render_img[y1:y2, x1:x2] = roi
                else:
                    render_img = display_img
                # -----------------------
                
                # Lưu lại tham chiếu kết quả gần nhất (zero copy)
                self._last_results_map[key_model] = {
                    'key_model': key_model,
                    'pyuic': _pyuic5,
                    'raw_image': raw_image,
                    'result_img': base_result_img if base_result_img is not None else display_img,
                    'hud_ctx': hud_ctx,
                    'flag': flag,
                    'list_register': list_register,
                    'logo_text': logo_text,
                    'time_str': time_str,
                }
                
                child = self.processor.dict_child.get(key_model) if self.processor and hasattr(self.processor, 'dict_child') else None
                if not child or render_img is None:
                    continue
                label_image = child['ldi']
                label_okng  = child['ldr']
                label_time  = child['ldt']

                # Lấy kích thước thực tế hiện tại của label_image (thay đổi theo layout mode)
                w, h = label_image.width(), label_image.height()
                if w > 10 and h > 10:
                    self._label_sizes[key_model] = (w, h)

                target_w, target_h = self._label_sizes.get(key_model, (w, h))

                h_img, w_img = render_img.shape[:2]
                if target_w > 0 and target_h > 0:
                    aspect = w_img / h_img
                    if target_w / target_h > aspect:
                        new_h = target_h
                        new_w = int(new_h * aspect)
                    else:
                        new_w = target_w
                        new_h = int(new_w / aspect)
                    resized = cv2.resize(render_img, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
                else:
                    resized = render_img

                h_r, w_r  = resized.shape[:2]
                cache_key = (key_model, w_r, h_r)
                cached    = self._pixmap_cache.get(cache_key)

                if cached is None or cached[0].shape != resized.shape:
                    buf  = np.ascontiguousarray(resized)
                    qimg = QtGui.QImage(buf.data, w_r, h_r, buf.strides[0],
                                        QtGui.QImage.Format_RGB888)
                    pix  = QtGui.QPixmap.fromImage(qimg)
                    self._pixmap_cache[cache_key] = (buf, pix)
                else:
                    buf, pix = cached
                    np.copyto(buf, resized)
                    qimg = QtGui.QImage(buf.data, w_r, h_r, buf.strides[0],
                                        QtGui.QImage.Format_RGB888)
                    pix  = QtGui.QPixmap.fromImage(qimg)
                    self._pixmap_cache[cache_key] = (buf, pix)

                invoke = QtCore.QMetaObject.invokeMethod
                Q      = QtCore.Qt.QueuedConnection

                if label_image:
                    invoke(label_image, "setPixmap", Q, QtCore.Q_ARG(QtGui.QPixmap, pix))
                if label_okng:
                    invoke(label_okng,  "setText",   Q, QtCore.Q_ARG(str, result_text))
                    invoke(label_okng,  "setStyleSheet",   Q, QtCore.Q_ARG(str, set_style))
                if label_time:
                    invoke(label_time,  "setText",   Q, QtCore.Q_ARG(str, time_str))
            
            except Exception:
                # Log đầy đủ — không nuốt lỗi nữa
                _log.exception("[update_ui_slot] Error rendering key_model=%s", key_model)

    # -----------------------------------------------------------------------
    # Cleanup
    # -----------------------------------------------------------------------
    def cleanup(self):
        self.stop_monitoring()
        self.stop_monitoring_auto_logging()

        # Dừng luồng liên tục và gửi trạng thái OFF cho toàn bộ tín hiệu (Program Signal Ready) của tất cả camera
        if self.processor:
            if hasattr(self.processor, 'cleanup_all_camera_plc_signals'):
                try:
                    self.processor.cleanup_all_camera_plc_signals()
                except Exception:
                    _log.exception("Cleanup PLC: Lỗi khi dọn dẹp tín hiệu PLC qua cleanup_all_camera_plc_signals")
            elif hasattr(self.processor, 'stop_continuous_signals_worker'):
                self.processor.stop_continuous_signals_worker()

        self.executor.shutdown(wait=True)
        if self.processor and hasattr(self.processor, 'built_in_objects'):
            for key, data in self.processor.built_in_objects.items():
                device = data.get('device')
                if device:
                    try:
                        _log.info("Cleanup: Closing camera %s", key)
                        if hasattr(device, 'stop_grabbing_array_class'):
                            device.stop_grabbing_array_class()
                        elif hasattr(device, 'stop_grabbing'):
                            device.stop_grabbing()
                        if hasattr(device, 'close_thread'):
                            device.close_thread()
                        if hasattr(device, 'close_device'):
                            device.close_device()
                    except Exception:
                        _log.exception("Cleanup: Error closing camera %s", key)
                        pass


    # -----------------------------------------------------------------------
    # Save image
    # -----------------------------------------------------------------------

    def _save_ng_image(self, image: np.ndarray, path_save_image: str,
                       key: str, state: str, image_result: np.ndarray, save_detected: bool,
                       image_format: str = 'PNG') -> None:
        if not path_save_image:
            _log.warning('[%s] path_save_image rỗng, bỏ qua lưu ảnh.', key)
            return

        try:
            today = datetime.now().strftime('%Y-%m-%d')
            folder = os.path.join(path_save_image, state, today)
            os.makedirs(folder, exist_ok=True)

            fmt = (image_format or 'PNG').strip().lower()
            ext = fmt if fmt in ['png', 'jpg', 'jpeg', 'bmp', 'tiff', 'tif', 'raw'] else 'png'
            filename = f'{self.time_to_name_file_image()}.{ext}'
            filepath = os.path.join(folder, filename)
            
            bgr_image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
            if ext == 'raw':
                bgr_image.tofile(filepath)
            else:
                cv2.imwrite(filepath, bgr_image)

            if save_detected and image_result is not None:
                folder_detect = os.path.join(folder, 'Image_Detect')
                os.makedirs(folder_detect, exist_ok=True)
                filepath_detect = os.path.join(folder_detect, filename)
                bgr_detect = cv2.cvtColor(image_result, cv2.COLOR_RGB2BGR)
                if ext == 'raw':
                    bgr_detect.tofile(filepath_detect)
                else:
                    cv2.imwrite(filepath_detect, bgr_detect)

            _log.info('[%s] %s image saved: %s', key, state, filepath)

        except Exception:
            _log.exception('[%s] _save_ng_image failed (state=%s)', key, state)

    def _save_single_image(self, image: np.ndarray, path_save_image: str,
                           key: str, state: str, tag: str = '',
                           image_format: str = 'PNG', save_in_subfolder: bool = False) -> None:
        """
        Lưu ảnh đơn lẻ (Original hoặc Detected) độc lập vào thư mục được chỉ định.
        Không phụ thuộc lẫn nhau, tích ô nào thì lưu vào ô đó.
        """
        if not path_save_image or image is None:
            return

        try:
            today = datetime.now().strftime('%Y-%m-%d')
            folder = os.path.join(path_save_image, state, today)
            if save_in_subfolder:
                folder = os.path.join(folder, 'Image_Detect')
            os.makedirs(folder, exist_ok=True)

            fmt = (image_format or 'PNG').strip().lower()
            ext = fmt if fmt in ['png', 'jpg', 'jpeg', 'bmp', 'tiff', 'tif', 'raw'] else 'png'
            filename = f'{self.time_to_name_file_image()}.{ext}'
            filepath = os.path.join(folder, filename)

            bgr_image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
            if ext == 'raw':
                bgr_image.tofile(filepath)
            else:
                cv2.imwrite(filepath, bgr_image)

            _log.info('[%s] %s %s image saved: %s', key, state, tag, filepath)

        except Exception:
            _log.exception('[%s] _save_single_image failed (state=%s, tag=%s)', key, state, tag)

#$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$$


class DatabaseManager:
    
    def __init__(self, database,connect_db):
        self.db = database
        self.connect_db = connect_db
        self.cursor = self.connect_db.connection.cursor()

    def ensure_schema_compatibility(self):
        """Tự động nâng cấp cấu trúc bảng nếu database cũ chưa có:
        - ITEMS_CODE.value_bit_off -> VARCHAR(255)
        - MODE_AUTO.value_bit_off -> VARCHAR(255)
        - SHOTXMODEL.Discription -> VARCHAR(255)
        """
        try:
            self.cursor.execute(f"ALTER TABLE `{self.db}`.ITEMS_CODE MODIFY COLUMN value_bit_off VARCHAR(255) NOT NULL DEFAULT '0'")
            self.connect_db.connection.commit()
        except Exception as e:
            _log.debug("ITEMS_CODE modify value_bit_off check: %s", e)

        try:
            self.cursor.execute(f"ALTER TABLE `{self.db}`.MODE_AUTO MODIFY COLUMN value_bit_off VARCHAR(255) NOT NULL DEFAULT '0'")
            self.connect_db.connection.commit()
        except Exception as e:
            _log.debug("MODE_AUTO modify value_bit_off check: %s", e)

        try:
            self.cursor.execute(f"""
                SELECT COUNT(*) FROM information_schema.COLUMNS 
                WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'SHOTXMODEL' AND COLUMN_NAME = 'Discription'
            """, (self.db,))
            row = self.cursor.fetchone()
            if not row or row[0] == 0:
                self.cursor.execute(f"ALTER TABLE `{self.db}`.SHOTXMODEL ADD COLUMN Discription VARCHAR(255) DEFAULT '' AFTER no_of_model")
                self.connect_db.connection.commit()
                _log.info("Added column Discription to `%s`.SHOTXMODEL", self.db)
        except Exception as e:
            _log.debug("SHOTXMODEL add Discription check: %s", e)

        try:
            from module_3.signal_process import _ensure_counter_shot_setup_schema
            _ensure_counter_shot_setup_schema(self.cursor, self.connect_db)
        except Exception as e:
            _log.debug("counter_shot_setup schema check: %s", e)

    def select_database(self):
        """Chọn database làm việc cho phiên kiểm tra"""
        try:
            self.cursor.execute(f"USE `{self.db}`")
            _log.info(f'Select database: {self.db}')
            self.ensure_schema_compatibility()
        except Exception as e:
            _log.error(f'Failed to select database {self.db}: {e}')
        
    def get_item_code_id(self, item_code):
        """Lấy item code ID từ database"""
        self.cursor.execute(
            f"SELECT id FROM `{self.db}`.ITEMS_CODE WHERE name_line_code = %s",
            (item_code,)
        )
        _log.info(f'Get item code id: {item_code}')
        result = self.cursor.fetchone()
        return result[0] if result else None
        
    def get_camera_records(self, item_code_id):
        """Lấy danh sách camera records cho item code"""
        self.cursor.execute(
            f"SELECT * FROM `{self.db}`.NUMS_CAMERA WHERE item_code_id = %s",
            (item_code_id,)
        )
        _log.info(f'Get camera records for item code: {item_code_id}')
        return self.cursor.fetchall()
        
    def get_models_for_camera(self, camera_id):
        """Lấy danh sách models cho camera cụ thể"""
        self.cursor.execute(
            f"SELECT * FROM `{self.db}`.NUMS_MODEL WHERE camera_id = %s",
            (camera_id,)
        )
        _log.info(f'Get models for camera: {camera_id}')
        return self.cursor.fetchall()


class CameraTabManager:
    
    def __init__(self, db_manager, i_code,connect_db,database):
        self.database=database
        self.db_manager = db_manager
        self.i_code = i_code
        self.connect_plc = connect_db
        self.built_in_objects = {}
        self.built_in_modes = {}
        self.built_in_dict_device = {}
        self.built_in_mapping_mode = {}
        self.dict_child = {}
        self.dict_processors = {}
        self.frame_count = 0
        self.set_list_model = []
        self.total_key = []
        self.device = None
        self.camera_colors = {}
        self.display_mode = "Show Bounding Boxes"
        self._continuous_signals_lock = threading.RLock()
        self._continuous_signals_dict = {}
        self._continuous_signals_running = False
        self.status_signal_interval = 0.1
        self.camera_configs = {}
        self.camera_watchdog = None
        from module_3.camera_alert_ui import CameraWatchdogSignals
        self.camera_signals = CameraWatchdogSignals()
        self._camera_alert_overlay = None
        self._camera_success_banner = None
        self.camera_signals.camera_lost.connect(self._on_camera_connection_lost)
        self.camera_signals.reconnect_attempt.connect(self._on_camera_reconnect_attempt)
        self.camera_signals.camera_restored.connect(self._on_camera_connection_restored)
        self.camera_signals.camera_status_changed.connect(self._on_camera_status_label_updated)
        self._camera_conn_status = {}  # {normalized_camera_name: bool} lưu trạng thái kết nối để đồng bộ cả khi đổi Layout
        self.all_device_tabs = []
        self.all_mirror_tabs = []
        self.all_auto_log_tabs = []
        self.all_signal_processors = []

    def _set_container_widgets_enabled(self, container, enabled=False):
        """Khóa hoặc mở khóa tất cả các widget tương tác trong tab container mà không làm vô hiệu hóa scroll hoặc tab widget."""
        if not container:
            return
        widget_types = (
            QtWidgets.QPushButton, QtWidgets.QLineEdit, QtWidgets.QComboBox,
            QtWidgets.QSpinBox, QtWidgets.QDoubleSpinBox, QtWidgets.QCheckBox,
            QtWidgets.QRadioButton, QtWidgets.QSlider, QtWidgets.QTableView,
            QtWidgets.QTableWidget, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit
        )
        for w in container.findChildren(widget_types):
            w.setEnabled(enabled)

    def set_all_tabs_enabled(self, enabled=False, role='full_control', username='__ADMIN__'):
        # 1. Các tab Model
        if hasattr(self, 'dict_processors'):
            for key, proc in self.dict_processors.items():
                if proc:
                    proc.is_unlocked = enabled
                    proc.current_role = role if enabled else None
                    proc.current_user = username if enabled else None
                    proc.set_ui_enabled(enabled, role=role if enabled else 'read_only')
                    if hasattr(proc, 'uic') and hasattr(proc.uic, 'pushButton_edit_params'):
                        proc.uic.pushButton_edit_params.setText("LOCK" if enabled else "Edit Parameters")
                    if hasattr(proc, '_update_runtime_ui'):
                        proc._update_runtime_ui()

        # 2. Các tab Camera Device
        if hasattr(self, 'all_device_tabs'):
            for d_tab in self.all_device_tabs:
                if d_tab:
                    self._set_container_widgets_enabled(d_tab, enabled)

        # 3. Các tab Mirror
        if hasattr(self, 'all_mirror_tabs'):
            for m_tab in self.all_mirror_tabs:
                if m_tab:
                    self._set_container_widgets_enabled(m_tab, enabled)

        # 4. Các tab Auto Logging
        if hasattr(self, 'all_auto_log_tabs'):
            for a_tab in self.all_auto_log_tabs:
                if a_tab:
                    self._set_container_widgets_enabled(a_tab, enabled)
        if hasattr(self, 'logging_processes'):
            for lp in self.logging_processes.values():
                if lp:
                    lp.is_unlocked = enabled
                    lp.current_role = role if enabled else None
                    lp.current_user = username if enabled else None
        if hasattr(self, 'logging_process') and self.logging_process:
            self.logging_process.is_unlocked = enabled
            self.logging_process.current_role = role if enabled else None
            self.logging_process.current_user = username if enabled else None

    def _apply_tab_bar_font(self, tab_widget_2):
        """Cài đặt font Segoe UI, size 10 cho QTabBar của tab_widget_2."""
        if tab_widget_2 is not None:
            font = QtGui.QFont("Segoe UI", 10)
            tab_bar = tab_widget_2.tabBar()
            if tab_bar:
                tab_bar.setFont(font)
            tab_widget_2.setFont(font)

    def get_camera_frame_style(self, camera_id):
        """Trả về stylesheet màu nền sáng, nhạt, dịu mắt đồng bộ cho các frame cùng camera."""
        if not hasattr(self, 'camera_colors'):
            self.camera_colors = {}

        cam_key = str(camera_id).strip()
        if cam_key not in self.camera_colors:
            used_bgs = {v.get("bg") for v in self.camera_colors.values() if isinstance(v, dict)}
            available = [c for c in palette if c["bg"] not in used_bgs]
            if not available:
                available = palette

            try:
                digits = ''.join(filter(str.isdigit, cam_key))
                if digits:
                    cam_idx = (int(digits) - 1) % len(palette)
                    if palette[cam_idx]["bg"] not in used_bgs:
                        chosen = palette[cam_idx]
                    else:
                        chosen = available[0]
                else:
                    chosen = random.choice(available)
            except Exception:
                chosen = random.choice(available)

            self.camera_colors[cam_key] = chosen

        entry = self.camera_colors[cam_key]
        bg = entry["bg"]
        border = entry["border"]
        return f"QFrame#frame {{ background-color: {bg}; border: 2px solid {border}; border-radius: 6px; }}"

    def get_camera_label_style(self, camera_id):
        """Trả về stylesheet cho label_4 nổi bật đồng bộ với màu của camera."""
        if not hasattr(self, 'camera_colors'):
            self.camera_colors = {}

        cam_key = str(camera_id).strip()
        if cam_key not in self.camera_colors:
            self.get_camera_frame_style(camera_id)

        entry = self.camera_colors.get(cam_key, {})
        border = entry.get("border", "#364554")
        return f"QLabel {{ background-color: {border}; color: #ffffff; border: 1px solid {border}; border-radius: 4px; padding: 4px; font-weight: bold; }}"

    def create_camera_tab(self):

        tab = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(tab)
        inner_tab = QtWidgets.QTabWidget()
        layout.addWidget(inner_tab)
        return tab

    def add_child_window_follow_on_cameras(self,ui_mother,camera_id,model_id,total_cameras):
        ui_mother.label_3.setText(f"{self.i_code.upper()}")
        ui_mother.label.setText(f"{self.database.upper()}")
        num_cameras = total_cameras
        max_columns = 4
        screen_geo = QtWidgets.QApplication.primaryScreen().availableGeometry()
        screen_w = screen_geo.width()
        screen_h = screen_geo.height()
        if not hasattr(self, 'dict_camera_ui'):
            self.dict_camera_ui = {}

        if camera_id not in self.dict_camera_ui:
            child_window = QtWidgets.QMainWindow()
            ui_child = Ui_MainWindow_child()
            ui_child.setupUi(child_window)
            ui_child.label_4.setText(f"CAMERA [{camera_id}]")
            ui_child.label_4.setStyleSheet(self.get_camera_label_style(camera_id))
        
            child_frame = ui_child.frame
            child_frame.setStyleSheet(self.get_camera_frame_style(camera_id))
            child_frame.setParent(ui_mother.scrollAreaWidgetContents_display)
            
            child_frame.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
            # Áp dụng chung 1 kích thước tối thiểu cho tất cả các khối để đảm bảo sự đồng đều
            child_frame.setMinimumHeight(int(screen_h * 0.4))

            old_layout = ui_mother.scrollAreaWidgetContents_display.layout()
            if old_layout is not None and not isinstance(old_layout, QtWidgets.QGridLayout):
                QtWidgets.QWidget().setLayout(old_layout)

            if not ui_mother.scrollAreaWidgetContents_display.layout():
                layout = QtWidgets.QGridLayout()
                layout.setContentsMargins(10, 10, 10, 10)
                layout.setSpacing(10)
                ui_mother.scrollAreaWidgetContents_display.setLayout(layout)
            frame_layout = ui_mother.scrollAreaWidgetContents_display.layout()
            row = self.frame_count // max_columns
            col = self.frame_count % max_columns
            frame_layout.addWidget(child_frame, row, col)
            self.frame_count += 1
            num_rows = (num_cameras - 1) // max_columns + 1
            for c in range(min(num_cameras, max_columns)):
                frame_layout.setColumnStretch(c, 1)
            for r in range(num_rows):
                frame_layout.setRowStretch(r, 1)
            self.dict_camera_ui[camera_id] = ui_child

        ui_child = self.dict_camera_ui[camera_id]
        norm_cid = self._normalize_cam_status_key(camera_id)
        if hasattr(ui_child, 'label_5') and norm_cid in getattr(self, '_camera_conn_status', {}):
            self._apply_camera_status_to_label(ui_child.label_5, self._camera_conn_status[norm_cid])
        self.dict_child[(f'camera-{camera_id}', f'model-{model_id}')] = {
            'ldi': ui_child.label_display_image,
            'ldr': ui_child.label_display_okng,
            'ldt': ui_child.label_display_time,
            'ldc': getattr(ui_child, 'label_5', None)
        }
        
    def _get_ui_hud_mode(self) -> str:
        """Lấy giá trị chế độ HUD hiện tại từ ui_mother.comboBox_display_HUD."""
        if hasattr(self, 'ui_mother') and hasattr(self.ui_mother, 'comboBox_display_HUD'):
            txt = self.ui_mother.comboBox_display_HUD.currentText().strip()
            if txt:
                return txt
        return str(getattr(self, 'hud_mode', 'Show HUD') or 'Show HUD').strip()

    def change_layout_mode(self):
        if not hasattr(self, 'ui_mother'): return
        display_mode = self.ui_mother.comboBox_display_mode.currentText()
        layout_mode = self.ui_mother.comboBox_layout_mode_by.currentText()
        show_layout = self.ui_mother.comboBox_show_ui.currentText()
        hud_mode = self._get_ui_hud_mode()
        self.processor.save_display_mode(
            self.db_manager.cursor, self.db_manager.connect_db,
            self.item_code_id, display_mode, layout_mode, show_layout, hud_mode=hud_mode
        )
        keys = list(self.dict_child.keys())
        if not keys: return
        
        layout = self.ui_mother.scrollAreaWidgetContents_display.layout()
        if layout is not None:
            # Xóa các item cũ thay vì gọi deleteLater ngay lập tức cho an toàn
            while layout.count():
                item = layout.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()
            QtWidgets.QWidget().setLayout(layout)
            
        self.frame_count = 0
        self.dict_camera_ui = {}
        self.dict_child.clear()
        
        unique_cameras = list(set([k[0] for k in keys]))
        total_cameras = len(unique_cameras)
        total_models = len(keys)
        
        # Sort keys để tạo UI theo đúng thứ tự Camera và Model
        keys.sort(key=lambda x: (x[0], int(x[1].split('-')[1])))

        for cam_key, mod_key in keys:

            camera_name = cam_key.split('-')[1]
            model_number = int(mod_key.split('-')[1])

            if layout_mode == 'Layout Models':
                self.add_child_window_follow_on_models(self.ui_mother, camera_name, model_number, total_models)
            elif layout_mode == 'Layout Camera':
                self.add_child_window_follow_on_cameras(self.ui_mother, camera_name, model_number, total_cameras)

        QtWidgets.QApplication.processEvents()

        if hasattr(self, 'plc_handler') and self.plc_handler:
            self.plc_handler.clear_ui_caches()
            QtCore.QTimer.singleShot(60, self.plc_handler.re_render_latest_ui)

    
    def add_child_window_follow_on_models(self,ui_mother,camera_id,model_id,total_models):
        ui_mother.label_3.setText(f"{self.i_code.upper()}")
        ui_mother.label.setText(f"{self.database.upper()}")
        num_models = total_models
        max_columns = 4

        # Dùng màn hình hiện tại để tính toán kích thước động
        screen_geo = QtWidgets.QApplication.primaryScreen().availableGeometry()
        screen_w = screen_geo.width()
        screen_h = screen_geo.height()

        child_window = QtWidgets.QMainWindow()
        self.ui_child = Ui_MainWindow_child()
        self.ui_child.setupUi(child_window)

        self.ui_child.label_4.setText(f"CAMERA [{camera_id}] 🔗 MODEL [{model_id}]")
        self.ui_child.label_4.setStyleSheet(self.get_camera_label_style(camera_id))
        norm_cid = self._normalize_cam_status_key(camera_id)
        if hasattr(self.ui_child, 'label_5') and norm_cid in getattr(self, '_camera_conn_status', {}):
            self._apply_camera_status_to_label(self.ui_child.label_5, self._camera_conn_status[norm_cid])
        self.dict_child[(f'camera-{camera_id}', f'model-{model_id}')] = {
            'ldi': self.ui_child.label_display_image,
            'ldr': self.ui_child.label_display_okng,
            'ldt': self.ui_child.label_display_time,
            'ldc': getattr(self.ui_child, 'label_5', None)
        }
    
        self.child_frame = self.ui_child.frame
        self.child_frame.setStyleSheet(self.get_camera_frame_style(camera_id))
        self.child_frame.setParent(ui_mother.scrollAreaWidgetContents_display)
        
        # Thiết lập policy thành Expanding ở cả hai chiều để layout tự quản lý độ co giãn
        self.child_frame.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        
        # Áp dụng chung 1 kích thước tối thiểu cho tất cả các khối để đảm bảo sự đồng đều
        self.child_frame.setMinimumHeight(int(screen_h * 0.5))

        old_layout = ui_mother.scrollAreaWidgetContents_display.layout()
        if old_layout is not None and not isinstance(old_layout, QtWidgets.QGridLayout):
            QtWidgets.QWidget().setLayout(old_layout)

        if not ui_mother.scrollAreaWidgetContents_display.layout():
            layout = QtWidgets.QGridLayout()
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(10)
            ui_mother.scrollAreaWidgetContents_display.setLayout(layout)

        frame_layout = ui_mother.scrollAreaWidgetContents_display.layout()

        row = self.frame_count // max_columns
        col = self.frame_count % max_columns

        frame_layout.addWidget(self.child_frame, row, col)
        self.frame_count += 1

        # Setup tỷ lệ dãn đều cho các cột và hàng
        num_rows = (num_models - 1) // max_columns + 1
        for c in range(min(num_models, max_columns)):
            frame_layout.setColumnStretch(c, 1)
        for r in range(num_rows):
            frame_layout.setRowStretch(r, 1)

    def apply_window_state(self, show_mode: str):
        """Áp dụng trạng thái cửa sổ hiển thị: Full Screen, Maximize, Minimize."""
        if not hasattr(self, 'MainWindoww') or self.MainWindoww is None:
            return
        mode_str = str(show_mode).strip()
        if mode_str == "Full Screen":
            self.MainWindoww.showFullScreen()
        elif mode_str == "Minimize":
            self.MainWindoww.showMinimized()
        elif mode_str == "Maximize":
            if self.MainWindoww.isFullScreen():
                self.MainWindoww.showNormal()
            self.MainWindoww.showMaximized()
        self.MainWindoww.raise_()
        self.MainWindoww.activateWindow()

    def save_show_ui_mode(self, show_mode: str):
        """Lưu trạng thái hiển thị vào database mode_display."""
        if not hasattr(self, 'ui_mother'):
            return
        display_mode = self.ui_mother.comboBox_display_mode.currentText()
        layout_mode = self.ui_mother.comboBox_layout_mode_by.currentText()
        hud_mode = self._get_ui_hud_mode()
        try:
            if hasattr(self, 'processor') and hasattr(self.processor, 'save_display_mode'):
                self.processor.save_display_mode(
                    self.db_manager.cursor,
                    self.db_manager.connect_db,
                    self.item_code_id,
                    display_mode,
                    layout_mode,
                    str(show_mode).strip(),
                    hud_mode=hud_mode,
                )
        except Exception as e:
            _log.warning("Could not save show_ui_mode to database: %s", e)

    def toggle_fullscreen(self):
        """Phím tắt F11: Chuyển đổi qua lại giữa Full Screen và Maximize."""
        if not hasattr(self, 'MainWindoww') or self.MainWindoww is None:
            return
        if self.MainWindoww.isFullScreen():
            new_mode = "Maximize"
        else:
            new_mode = "Full Screen"
        self.apply_window_state(new_mode)
        if hasattr(self, 'ui_mother') and hasattr(self.ui_mother, 'comboBox_show_ui'):
            self.ui_mother.comboBox_show_ui.setCurrentText(new_mode)
        self.save_show_ui_mode(new_mode)

    def exit_fullscreen_on_esc(self):
        """Phím tắt Escape: Nếu đang ở Full Screen thì trở về Maximize."""
        if not hasattr(self, 'MainWindoww') or self.MainWindoww is None:
            return
        if self.MainWindoww.isFullScreen():
            new_mode = "Maximize"
            self.apply_window_state(new_mode)
            if hasattr(self, 'ui_mother') and hasattr(self.ui_mother, 'comboBox_show_ui'):
                self.ui_mother.comboBox_show_ui.setCurrentText(new_mode)
            self.save_show_ui_mode(new_mode)

    def on_show_ui_activated(self):
        """Xử lý khi người dùng tương tác chọn mục trên comboBox_show_ui."""
        if not hasattr(self, 'ui_mother') or not hasattr(self, 'MainWindoww'):
            return
        selected_mode = self.ui_mother.comboBox_show_ui.currentText()
        self.apply_window_state(selected_mode)
        self.save_show_ui_mode(selected_mode)

    def on_display_mode_activated(self):
        """Xử lý khi người dùng chọn Show/Hide Bounding Boxes."""
        if not hasattr(self, 'ui_mother'):
            return
        display_mode = self.ui_mother.comboBox_display_mode.currentText().strip()
        self.display_mode = display_mode
        layout_mode = self.ui_mother.comboBox_layout_mode_by.currentText()
        show_layout = self.ui_mother.comboBox_show_ui.currentText()
        hud_mode = self._get_ui_hud_mode()
        try:
            if hasattr(self, 'processor') and hasattr(self.processor, 'save_display_mode'):
                self.processor.save_display_mode(
                    self.db_manager.cursor,
                    self.db_manager.connect_db,
                    self.item_code_id,
                    display_mode,
                    layout_mode,
                    show_layout,
                    hud_mode=hud_mode,
                )
        except Exception as e:
            _log.warning("Could not save display_mode to database: %s", e)

        if hasattr(self, 'plc_handler') and self.plc_handler:
            self.plc_handler.re_render_latest_ui()

    def on_hud_mode_activated(self):
        """Xử lý khi người dùng chọn Show HUD / Show HUD (ONLY NG) / Hide HUD trên giao diện chính."""
        if not hasattr(self, 'ui_mother'):
            return
        hud_mode = self._get_ui_hud_mode()
        self.hud_mode = hud_mode
        display_mode = self.ui_mother.comboBox_display_mode.currentText().strip()
        layout_mode = self.ui_mother.comboBox_layout_mode_by.currentText()
        show_layout = self.ui_mother.comboBox_show_ui.currentText()
        try:
            if hasattr(self, 'processor') and hasattr(self.processor, 'save_display_mode'):
                self.processor.save_display_mode(
                    self.db_manager.cursor,
                    self.db_manager.connect_db,
                    self.item_code_id,
                    display_mode,
                    layout_mode,
                    show_layout,
                    hud_mode=hud_mode,
                )
        except Exception as e:
            _log.warning("Could not save hud_mode to database: %s", e)

        if hasattr(self, 'plc_handler') and self.plc_handler:
            self.plc_handler.re_render_latest_ui()

    def create_model_tabs(self, models, camera_name, camera_id, tab_widget_2, product_code_forms,total_models,total_cameras,item_code_id,progress_callback=None, base_progress=0, step_progress=0):

        ui_instances = {}
        ui_modelloader = {}
        path_instances = {}
        parameter_models = {}

        if not hasattr(self, 'MainWindoww'):
            self.MainWindoww = QtWidgets.QMainWindow()
            self.ui_mother = Ui_MainWindow_mother()
            self.ui_mother.setupUi(self.MainWindoww)

            # Đăng ký phím tắt F11 (toggle Full Screen <-> Maximize)
            self.shortcut_f11 = QtWidgets.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_F11), self.MainWindoww)
            self.shortcut_f11.setContext(QtCore.Qt.ApplicationShortcut)
            self.shortcut_f11.activated.connect(self.toggle_fullscreen)

            # Đăng ký phím tắt Escape (thoát Full Screen về Maximize)
            self.shortcut_esc = QtWidgets.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Escape), self.MainWindoww)
            self.shortcut_esc.setContext(QtCore.Qt.WindowShortcut)
            self.shortcut_esc.activated.connect(self.exit_fullscreen_on_esc)

            show_ui_default = "Maximize"
            self.hud_mode = "Show HUD"
            try:
                from module_3.task_calculator_db import _db_lock
                with _db_lock:
                    try:
                        self.db_manager.cursor.execute(
                            f"SHOW COLUMNS FROM `{self.db_manager.db}`.mode_display LIKE 'hud_mode'"
                        )
                        if not self.db_manager.cursor.fetchone():
                            self.db_manager.cursor.execute(
                                f"ALTER TABLE `{self.db_manager.db}`.mode_display "
                                "ADD COLUMN hud_mode VARCHAR(255) NOT NULL DEFAULT 'Show HUD' AFTER show_layout"
                            )
                            conn_obj = getattr(self.db_manager.connect_db, 'connection', self.db_manager.connect_db)
                            if conn_obj is not None and hasattr(conn_obj, 'commit'):
                                conn_obj.commit()
                    except Exception as mig_err:
                        _log.debug("mode_display hud_mode auto-migration notice: %s", mig_err)

                    self.db_manager.cursor.execute(
                        f"SELECT display_mode, layout_mode, show_layout, hud_mode FROM `{self.db_manager.db}`.mode_display WHERE item_code_id = %s",
                        (item_code_id,)
                    )
                    result_cursor = self.db_manager.cursor.fetchone()
                if result_cursor:
                    if result_cursor[0]:
                        self.display_mode = str(result_cursor[0]).strip()
                        self.ui_mother.comboBox_display_mode.setCurrentText(self.display_mode)
                    if result_cursor[1]:
                        self.ui_mother.comboBox_layout_mode_by.setCurrentText(str(result_cursor[1]))
                    if result_cursor[2]:
                        show_ui_default = str(result_cursor[2]).strip()
                        self.ui_mother.comboBox_show_ui.setCurrentText(show_ui_default)
                    if len(result_cursor) > 3 and result_cursor[3]:
                        from module_3.hud_renderer import normalize_hud_mode
                        self.hud_mode = normalize_hud_mode(result_cursor[3])
                    if hasattr(self.ui_mother, 'comboBox_display_HUD'):
                        self.ui_mother.comboBox_display_HUD.setCurrentText(self.hud_mode)
                else:
                    self.ui_mother.comboBox_show_ui.setCurrentText(show_ui_default)
                    if hasattr(self.ui_mother, 'comboBox_display_HUD'):
                        self.ui_mother.comboBox_display_HUD.setCurrentText(self.hud_mode)
            except Exception as e:
                _log.warning("Could not read mode_display: %s", e)
                self.ui_mother.comboBox_show_ui.setCurrentText(show_ui_default)
                if hasattr(self.ui_mother, 'comboBox_display_HUD'):
                    self.ui_mother.comboBox_display_HUD.setCurrentText(self.hud_mode)

            # Áp dụng trạng thái hiển thị ban đầu từ cấu hình đã lưu
            self.apply_window_state(show_ui_default)

            try:
                self.ui_mother.comboBox_layout_mode_by.currentIndexChanged.disconnect(self.change_layout_mode)
            except (TypeError, RuntimeError):
                pass
            self.ui_mother.comboBox_layout_mode_by.currentIndexChanged.connect(self.change_layout_mode)

            try:
                self.ui_mother.comboBox_show_ui.activated.disconnect(self.on_show_ui_activated)
            except (TypeError, RuntimeError):
                pass
            self.ui_mother.comboBox_show_ui.activated.connect(self.on_show_ui_activated)

            try:
                self.ui_mother.comboBox_display_mode.currentIndexChanged.disconnect(self.on_display_mode_activated)
            except (TypeError, RuntimeError):
                pass
            self.ui_mother.comboBox_display_mode.currentIndexChanged.connect(self.on_display_mode_activated)

            if hasattr(self.ui_mother, 'comboBox_display_HUD'):
                try:
                    self.ui_mother.comboBox_display_HUD.currentIndexChanged.disconnect(self.on_hud_mode_activated)
                except (TypeError, RuntimeError):
                    pass
                self.ui_mother.comboBox_display_HUD.currentIndexChanged.connect(self.on_hud_mode_activated)

        self.item_code_id = item_code_id
        layout_mode = self.ui_mother.comboBox_layout_mode_by.currentText()
        total_m = len(models)
        for model_index, _ in enumerate(models):
            if progress_callback and total_m > 0:
                cur_val = base_progress + int(step_progress * (model_index / total_m))
                progress_callback(cur_val, f"Đang tải giao diện (Model {model_index+1}/{total_m}) cho camera {camera_name}...")
                
            model_number = model_index + 1
            new_tab = QtWidgets.QMainWindow()
            
            ui_child = uicmain()
            ui_child.setupUi(new_tab)
            
            if progress_callback and total_m > 0:
                cur_val = base_progress + int(step_progress * ((model_index + 0.3) / total_m))
                progress_callback(cur_val, f"Đang gán giá trị (Model {model_index+1}/{total_m}) cho camera {camera_name}...")
        
            self.processor = Process_Model(ui_child)
            self.processor.main_core = self
            Process_Model.main_core = self
            self.processor.assign_values(model_number, camera_name, self.i_code)
            self.processor.collect_device()
            
            if progress_callback and total_m > 0:
                cur_val = base_progress + int(step_progress * ((model_index + 0.6) / total_m))
                
                progress_callback(cur_val, f"Đang thêm cửa sổ phụ (Model {model_index+1}/{total_m}) cho camera {camera_name}...")
            
            if layout_mode == 'Layout Models':
                self.add_child_window_follow_on_models(self.ui_mother,camera_name,model_number,total_models)
            elif layout_mode == 'Layout Camera':
                self.add_child_window_follow_on_cameras(self.ui_mother,camera_name,model_number,total_cameras)
            
            if progress_callback and total_m > 0:
                cur_val = base_progress + int(step_progress * ((model_index + 0.8) / total_m))
                progress_callback(cur_val, f"Đang tải parameters & weight (Model {model_index+1}/{total_m}) cho camera {camera_name}...")
                
            self.processor.load_parameter_injection_safe(
                camera_id, model_number, 
                self.db_manager.cursor, self.db_manager.connect_db, 
                None, ui_instances
            )
            
            key = (f'camera-{camera_name}', f'model-{model_number}')
            self.total_key.append(key)
            ui_instances[key] = ui_child
            ui_modelloader[key] = self.processor.model_loader
            path_instances[key] = self.processor.path_object
            parameter_models[key] = self.processor.parametes_model
            self.dict_processors[key] = self.processor
            
            self._connect_model_signals(ui_child, self.processor)
            self.processor.set_ui_enabled(False, role='read_only')
            
            tab_widget_2.addTab(new_tab, f"📌 Model {model_number}")
            self._apply_tab_bar_font(tab_widget_2)
            product_code_forms.append(new_tab)

        return ui_instances, ui_modelloader, path_instances, parameter_models
    
        
    def _connect_model_signals(self, ui_child, processor):
        ui_child.pushButton_weight_pytorch.clicked.connect(lambda _: processor.browse_file())
        ui_child.pushButton_weight_pytorch_2.clicked.connect(lambda _: self._on_reload_model_clicked(processor))
        ui_child.pushButton_save_data.clicked.connect(lambda _: processor.save_values_injection_safe(self.db_manager.cursor, self.db_manager.connect_db))
        ui_child.pushButton_edit_params.clicked.connect(lambda _: processor.toggle_lock(self.db_manager.cursor, self.db_manager.connect_db))
        ui_child.pushButton_load_parameters.clicked.connect(lambda _: processor.load_data_injection_safe())
        ui_child.pushButton_data_change.clicked.connect(lambda _: processor.browse_folder_activity_history())
        ui_child.pushButton_broswer_tensort.clicked.connect(lambda _: processor.browse_file_engine_tensorrt())
        ui_child.pushButton_classes_txt.clicked.connect(lambda _: processor.browse_file_classes())
        ui_child.pushButton_NG_image_original.clicked.connect(lambda _: processor.browse_folder_ng_img_original())
        ui_child.pushButton_NG_image_detected.clicked.connect(lambda _: processor.browse_folder_ng_img_detected())
        ui_child.pushButton_OK_image_original.clicked.connect(lambda _: processor.browse_folder_ok_img_original())
        ui_child.pushButton_OK_image_detected.clicked.connect(lambda _: processor.browse_folder_ok_img_detected())
        if hasattr(ui_child, 'pushButton_logging_image') and ui_child.pushButton_logging_image is not None:
            ui_child.pushButton_logging_image.clicked.connect(lambda _: processor.browse_folder_image_logging())
        if hasattr(ui_child, 'pushButton_add_tasks'):
            ui_child.pushButton_add_tasks.clicked.connect(lambda _: processor.open_task_workspace())
        if hasattr(ui_child, 'pushButton_data_calculator'):
            ui_child.pushButton_data_calculator.clicked.connect(lambda _: processor.dialog_task_will_be_update_soon())
        if hasattr(ui_child, 'pushButton_config_history'):
            try:
                ui_child.pushButton_config_history.clicked.disconnect()
            except Exception:
                pass
            ui_child.pushButton_config_history.clicked.connect(lambda _: processor.open_config_history(self.db_manager.cursor, self.db_manager.connect_db))
        
        def _update_runtime_ui(text=None):
            runtime = str(text or ui_child.comboBox_model_runtime.currentText() or 'PyTorch').strip()
            is_unlocked = getattr(processor, 'is_unlocked', False)
            if not is_unlocked:
                ui_child.lineEdit_weight_tensorrt.setEnabled(False)
                ui_child.pushButton_broswer_tensort.setEnabled(False)
                ui_child.pushButton_model_tensorrt.setEnabled(False)
                ui_child.lineEdit_classes_txt.setEnabled(False)
                ui_child.pushButton_classes_txt.setEnabled(False)
                ui_child.pushButton_class_file.setEnabled(False)
                ui_child.lineEdit_weight_pytorch.setEnabled(False)
                ui_child.pushButton_weight_pytorch.setEnabled(False)
                ui_child.pushButton_weight_pytorch_2.setEnabled(False)
                return

            if runtime.lower() == 'tensorrt':
                ui_child.lineEdit_weight_tensorrt.setEnabled(True)
                ui_child.pushButton_broswer_tensort.setEnabled(True)
                ui_child.pushButton_model_tensorrt.setEnabled(True)
                ui_child.lineEdit_classes_txt.setEnabled(True)
                ui_child.pushButton_classes_txt.setEnabled(True)
                ui_child.pushButton_class_file.setEnabled(True)
                ui_child.lineEdit_weight_pytorch.setEnabled(False)
                ui_child.pushButton_weight_pytorch.setEnabled(False)
                ui_child.pushButton_weight_pytorch_2.setEnabled(False)
            else:
                ui_child.lineEdit_weight_tensorrt.setEnabled(False)
                ui_child.pushButton_broswer_tensort.setEnabled(False)
                ui_child.pushButton_model_tensorrt.setEnabled(False)
                ui_child.lineEdit_classes_txt.setEnabled(False)
                ui_child.pushButton_classes_txt.setEnabled(False)
                ui_child.pushButton_class_file.setEnabled(False)
                ui_child.lineEdit_weight_pytorch.setEnabled(True)
                ui_child.pushButton_weight_pytorch.setEnabled(True)
                ui_child.pushButton_weight_pytorch_2.setEnabled(True)
                
        ui_child.comboBox_model_runtime.currentTextChanged.connect(_update_runtime_ui)
        processor._update_runtime_ui = _update_runtime_ui
        _update_runtime_ui()

    def _on_reload_model_clicked(self, processor):
        """Xử lý sự kiện khi bấm nút nạp model weight mới (pushButton_weight_pytorch_2)."""
        processor.load_model()
        self.update_model_loader_for_processor(processor)

    def update_model_loader_for_processor(self, processor):
        """
        Cập nhật trực tiếp model_loader mới của processor vào:
        1. self.dict_processors[key_model]
        2. self.built_in_objects[key_cam]['model_loader'][key_model]
        3. self.built_in_objects[key_cam]['path_instances'][key_model]
        4. self.built_in_objects[key_cam]['pyuic'][key_model]
        5. Đảm bảo plc_handler cũng nhận diện được model_loader mới ngay lập tức
        6. Xóa cache cấu hình để lần detect tiếp theo dùng model và parameter mới
        """
        try:
            cam_name = str(processor.camera_name)
            model_num = str(processor.model_number)
            
            cam_prefix = cam_name if cam_name.startswith('camera-') else f'camera-{cam_name}'
            model_prefix = f'model-{model_num}' if not str(model_num).startswith('model-') else str(model_num)
            key_model = (cam_prefix, model_prefix)
            
            _log.info("[CameraTabManager] Đồng bộ model_loader mới: cam=%s, model=%s, key_model=%s", cam_name, model_num, key_model)
            
            # Cập nhật dict_processors
            self.dict_processors[key_model] = processor
            for k in list(self.dict_processors.keys()):
                if isinstance(k, tuple) and len(k) == 2:
                    if (cam_name in str(k[0])) and (str(model_num) in str(k[1])):
                        self.dict_processors[k] = processor
            
            # Cập nhật built_in_objects
            for cam_key, cam_data in self.built_in_objects.items():
                if cam_key == f'built-in-camera-{cam_name}' or cam_key.endswith(f'camera-{cam_name}') or cam_key.endswith(f'-{cam_name}'):
                    if 'model_loader' in cam_data and isinstance(cam_data['model_loader'], dict):
                        cam_data['model_loader'][key_model] = processor.model_loader
                        for km in list(cam_data['model_loader'].keys()):
                            if isinstance(km, tuple) and len(km) == 2:
                                if (cam_name in str(km[0])) and (str(model_num) in str(km[1])):
                                    cam_data['model_loader'][km] = processor.model_loader
                                    
                    if 'path_instances' in cam_data and isinstance(cam_data['path_instances'], dict):
                        cam_data['path_instances'][key_model] = processor.path_object
                        for km in list(cam_data['path_instances'].keys()):
                            if isinstance(km, tuple) and len(km) == 2:
                                if (cam_name in str(km[0])) and (str(model_num) in str(km[1])):
                                    cam_data['path_instances'][km] = processor.path_object
                                    
                    if 'pyuic' in cam_data and isinstance(cam_data['pyuic'], dict):
                        cam_data['pyuic'][key_model] = processor.uic
                        for km in list(cam_data['pyuic'].keys()):
                            if isinstance(km, tuple) and len(km) == 2:
                                if (cam_name in str(km[0])) and (str(model_num) in str(km[1])):
                                    cam_data['pyuic'][km] = processor.uic
                                    
                    _log.info("[CameraTabManager] Đã cập nhật model_loader vào self.built_in_objects['%s']", cam_key)
            
            # Đồng bộ plc_handler nếu built_in_objects không cùng tham chiếu
            if hasattr(self, 'plc_handler') and self.plc_handler:
                if hasattr(self.plc_handler, 'built_in_objects') and self.plc_handler.built_in_objects is not self.built_in_objects:
                    for cam_key, cam_data in self.plc_handler.built_in_objects.items():
                        if cam_key == f'built-in-camera-{cam_name}' or cam_key.endswith(f'camera-{cam_name}') or cam_key.endswith(f'-{cam_name}'):
                            if 'model_loader' in cam_data and isinstance(cam_data['model_loader'], dict):
                                cam_data['model_loader'][key_model] = processor.model_loader
                                for km in list(cam_data['model_loader'].keys()):
                                    if isinstance(km, tuple) and len(km) == 2:
                                        if (cam_name in str(km[0])) and (str(model_num) in str(km[1])):
                                            cam_data['model_loader'][km] = processor.model_loader
                            if 'path_instances' in cam_data and isinstance(cam_data['path_instances'], dict):
                                cam_data['path_instances'][key_model] = processor.path_object
                            if 'pyuic' in cam_data and isinstance(cam_data['pyuic'], dict):
                                cam_data['pyuic'][key_model] = processor.uic
                                
            # Invalidate UI cached model config
            if hasattr(processor, 'uic') and hasattr(processor.uic, '_cached_model_config'):
                processor.uic._cached_model_config = None
                
            return True
        except Exception as e:
            _log.exception("[CameraTabManager] Lỗi update_model_loader_for_processor: %s", e)
            return False
        
    def create_automation_interface(self, camera_id, camera_name, item_code_id, models, tab_widget_2, product_code_forms):
        _translate = QtCore.QCoreApplication.translate
        automation_tab = QtWidgets.QMainWindow()
        self.automation_ui = AutomationInterface()
        self.automation_ui.setupUi(automation_tab)
        tab_widget_2.addTab(automation_tab, "🔷 PLC Device")
        self._apply_tab_bar_font(tab_widget_2)
        
        _signals_processor = signals(self.automation_ui)
        _signals_processor.cursor = self.db_manager.cursor
        _signals_processor.connect_db = self.db_manager.connect_db
        _signals_processor.tab_manager = self
        if not hasattr(self, 'all_signal_processors'):
            self.all_signal_processors = []
        self.all_signal_processors.append(_signals_processor)
        self.automation_ui.signals_processor = _signals_processor
        self.automation_ui.camera_id = camera_id
        self.automation_ui.camera_name = camera_name
        self.automation_ui.item_code_id = item_code_id
        self.automation_ui.models = models
        _automation_ui = self.automation_ui
        _automation_ui.comboBox_camera.setItemText(0, _translate("MainWindow", str(camera_name)))
        _automation_ui.comboBox_n_model.setItemText(0, _translate("MainWindow", str(len(models))))
        _automation_ui.comboBox_Itemcode.setItemText(0, _translate("MainWindow", str(self.i_code)))
        _automation_ui.spinBox_num_shot.valueChanged.connect(lambda _, processor=_signals_processor: processor.generate_table())
        _automation_ui.pushButton_admin.clicked.connect(lambda _, processor=_signals_processor: processor.toggle_lock(self.db_manager.cursor, self.db_manager.connect_db))
        dict_signals = _signals_processor.get_dict_mode_params(self.db_manager.cursor, camera_id)
        _signals_processor.load_data_plc(self.connect_plc.connection.cursor())
        mode_auto_id = _signals_processor.load_values_signal_default_mode_from_db_up_to_gui(self.db_manager.cursor, camera_id)
        _signals_processor.load_shotxmodel_from_db(self.db_manager.cursor, self.db_manager.connect_db, mode_auto_id,str(len(models)))
        _signals_processor.load_register_name_line_code(self.db_manager.cursor)
        shot_complete, dict_shot = _signals_processor.dict_shotxmodel()
        self.automation_ui.pushButton_applyshotxmodel.clicked.connect(lambda _: _signals_processor.save_shotxmodel_to_db(self.db_manager.cursor, self.db_manager.connect_db, item_code_id))
        self.automation_ui.pushButton_applysignalplc.clicked.connect(lambda _: _signals_processor.save_values_signal_to_db_from_gui(self.db_manager.cursor, self.db_manager.connect_db, item_code_id))
        self.automation_ui.pushButton_set_save_mode.clicked.connect(lambda _: _signals_processor.save_mode_auto(self.db_manager.cursor, self.db_manager.connect_db, item_code_id))
        def _on_load_mode(_=None, show_message=False):
            mode_name = _automation_ui.comboBox_mode_auto.currentText()
            mode_auto_id = _signals_processor.load_params_signals_from_gui_mapping_db(
                self.db_manager.cursor, camera_id, mode_name=mode_name, show_message=show_message
            )
            if mode_auto_id:
                _signals_processor.load_shotxmodel_from_db(
                    self.db_manager.cursor, self.db_manager.connect_db, mode_auto_id, str(len(models))
                )
                _signals_processor.load_counter_shot(
                    self.db_manager.cursor, mode_auto_id=mode_auto_id, connect_db=self.db_manager.connect_db
                )
                shot_complete, dict_shot = _signals_processor.dict_shotxmodel()
                cam_key = f'built-in-camera-{camera_name}'
                if hasattr(self, 'built_in_objects') and cam_key in self.built_in_objects:
                    self.built_in_objects[cam_key]['shot'] = dict_shot
                    self.built_in_objects[cam_key]['shot_complete'] = shot_complete
            if hasattr(_automation_ui, 'config_logger') and _automation_ui.config_logger:
                _automation_ui.config_logger.check_initial_db(
                    self.db_manager.cursor,
                    camera_id,
                    item_code_id,
                    _automation_ui.comboBox_mode_auto.currentText(),
                    _automation_ui.comboBox_Itemcode.currentText()
                )
            if show_message and hasattr(self, 'plc_handler') and self.plc_handler:
                cam_key = f'built-in-camera-{camera_name}'
                self.plc_handler.write_camera_mode_save_default(cam_key, mode_name)
                
        cam_key = f'built-in-camera-{camera_name}'
        saved_mode_name = None
        if hasattr(self, 'plc_handler') and self.plc_handler:
            saved_info = self.plc_handler.read_camera_mode_save_default(cam_key)
            if saved_info and saved_info.get('mode_key'):
                saved_mode_name = saved_info.get('mode_key')

        if saved_mode_name:
            idx = _automation_ui.comboBox_mode_auto.findText(str(saved_mode_name))
            if idx >= 0:
                _automation_ui.comboBox_mode_auto.blockSignals(True)
                _automation_ui.comboBox_mode_auto.setCurrentIndex(idx)
                _automation_ui.comboBox_mode_auto.blockSignals(False)
            else:
                _automation_ui.comboBox_mode_auto.setCurrentText(str(saved_mode_name))
            _log.info("[%s] Khởi tạo giao diện theo mode_key kích lần cuối: '%s'", cam_key, saved_mode_name)

        _on_load_mode(show_message=False)
        self.automation_ui.pushButton_load_params_from_mode.clicked.connect(lambda _: _on_load_mode(show_message=True))
        self.automation_ui.pushButton_apply_itemcode_assign.clicked.connect(lambda _: _signals_processor.save_register_name_line_code(self.db_manager.cursor, self.db_manager.connect_db))
        mode_dict = self.get_mode(_signals_processor,camera_id)

        #setup_counter_shot
        def apply_counter_shot_setup():
            _signals_processor.setup_counter_shot(self.db_manager.cursor, self.db_manager.connect_db, item_code_id)

        def load_counter_shot_setup(show_message=True):
            _signals_processor.load_counter_shot(
                self.db_manager.cursor,
                connect_db=self.db_manager.connect_db,
                item_code_id=item_code_id,
                show_message=show_message
            )

        self.automation_ui.pushButton_apply_setting_for_counter.clicked.connect(apply_counter_shot_setup)
        self.automation_ui.pushButton_load_setting_for_counter.clicked.connect(lambda _: load_counter_shot_setup(show_message=True))
        load_counter_shot_setup(show_message=False)
        
        #setup_mapping_mode
        self.automation_ui.pushButton_apply_Set_mode.clicked.connect(lambda _: _signals_processor.save_mapping_mode(self.db_manager.cursor, self.db_manager.connect_db, camera_id))
        self.automation_ui.pushButton_load_Set_mode.clicked.connect(lambda _: _signals_processor.load_mapping_mode(self.db_manager.cursor, camera_id))
        list_mode = _signals_processor.load_mapping_mode(self.db_manager.cursor, camera_id)
        #save_signal_transmission_and_receptions
        def _clear_capture_cache(*_):
            if hasattr(self.automation_ui, '_cached_capture_cfg'):
                self.automation_ui._cached_capture_cfg = None

        self.automation_ui.pushButton_apply_tranmission_reception.clicked.connect(lambda _: (_clear_capture_cache(), _signals_processor.save_all_data(self.db_manager.cursor, self.db_manager.connect_db, camera_id)))
        self.automation_ui.pushButton_load_tranmission_reception.clicked.connect(lambda _: (_clear_capture_cache(), _signals_processor.load_all_data(self.db_manager.cursor, camera_id)))
        _signals_processor.load_all_data(self.db_manager.cursor,camera_id)
        if hasattr(self.automation_ui, 'pushButton_config_history'):
            try:
                self.automation_ui.pushButton_config_history.clicked.disconnect()
            except Exception:
                pass
            self.automation_ui.pushButton_config_history.clicked.connect(
                lambda _: _signals_processor.open_config_history(self.db_manager.cursor, self.db_manager.connect_db)
            )

        # setup Program Signal Ready
        def _apply_program_signal_ready():
            _signals_processor.save_program_signal_ready(self.db_manager.cursor, self.db_manager.connect_db, camera_id)
            try:
                self.reload_camera_program_signals(camera_name, camera_id)
            except Exception:
                pass

        if hasattr(self.automation_ui, 'pushButton_apply_setting_ProgramSignalReady'):
            self.automation_ui.pushButton_apply_setting_ProgramSignalReady.clicked.connect(_apply_program_signal_ready)
        if hasattr(self.automation_ui, 'pushButton_load_setting_ProgramSignalReady'):
            self.automation_ui.pushButton_load_setting_ProgramSignalReady.clicked.connect(
                lambda _: _signals_processor.load_program_signal_ready(self.db_manager.cursor, camera_id)
            )
        _signals_processor.load_program_signal_ready(self.db_manager.cursor, camera_id)
        _signals_processor.set_ui_enabled(getattr(_signals_processor, 'is_unlocked', False))

        # Quét trạng thái CSDL ban đầu và hiển thị lên log realtime
        self.automation_ui.config_logger.check_initial_db(
            self.db_manager.cursor,
            camera_id,
            item_code_id,
            self.automation_ui.comboBox_mode_auto.currentText(),
            self.automation_ui.comboBox_Itemcode.currentText()
        )

        def _on_mode_combo_changed(mode_name):
            if hasattr(self.automation_ui, 'config_logger') and self.automation_ui.config_logger:
                self.automation_ui.config_logger.check_initial_db(
                    self.db_manager.cursor,
                    camera_id,
                    item_code_id,
                    mode_name,
                    self.automation_ui.comboBox_Itemcode.currentText()
                )
        self.automation_ui.comboBox_mode_auto.currentTextChanged.connect(_on_mode_combo_changed)

        product_code_forms.append(automation_tab)
        return dict_signals, shot_complete, dict_shot,mode_dict,self.automation_ui,list_mode
        
    def create_camera_device_interface_manual(self, camera_id, camera_name, item_code_id, tab_widget_2, product_code_forms):
        _translate = QtCore.QCoreApplication.translate
        device_tab = QtWidgets.QMainWindow()
        _device_tab_ui = Camera_Device()
        _device_tab_ui.setupUi(device_tab)
        tab_widget_2.addTab(device_tab, "🔷 Camera Device")
        self._apply_tab_bar_font(tab_widget_2)
        _mirror_tab_widget,dev = self.create_mirror_gui(tab_widget_2)
        driver = Process_Camera_Device(self.db_manager.connect_db, self.db_manager.cursor,self.automation_ui)
        device_launch = DICT_DEVICE_MANUAL[driver.query_camera_type(item_code_id, camera_name)[0]]
        device_camera = device_launch(device_tab, _device_tab_ui,_mirror_tab_widget)
        if not hasattr(self, 'all_device_tabs'):
            self.all_device_tabs = []
        self.all_device_tabs.append(device_tab)
        if not hasattr(self, 'manual_device_cameras'):
            self.manual_device_cameras = {}
        self.manual_device_cameras[str(camera_name)] = device_camera
        device_tab.device_camera = device_camera
        self._set_container_widgets_enabled(device_tab, False)
        
        #auto action
        _device_tab_ui.comboBox_camera_id.setItemText(0, _translate("MainWindow", str({camera_name})))
        _device_tab_ui.pushButton_find_device.clicked.connect(partial(device_camera.enum_devices_public_class))
        _device_tab_ui.pushButton_Connect_Device.clicked.connect(partial(device_camera.open_device_camera_public_class))
        _device_tab_ui.pushButton_disconnect_dev.clicked.connect(partial(device_camera.close_device_public_class))
        _device_tab_ui.pushButton_set_load.clicked.connect(partial(device_camera.user_set_load_public_class))
        _device_tab_ui.pushButton_set_save.clicked.connect(partial(device_camera.set_param_public_class))
        _device_tab_ui.radioButton_check_continous.clicked.connect(partial(device_camera.set_continue_mode_public_class))
        _device_tab_ui.radioButton_triggermode.clicked.connect(partial(device_camera.set_software_trigger_mode_public_class))
        _device_tab_ui.pushButton_start_stream.clicked.connect(partial(device_camera.start_grabbing_public_class))
        _device_tab_ui.pushButton_stop_stream.clicked.connect(partial(device_camera.stop_grabbing_public_class))
        _device_tab_ui.pushButton_start_grab.clicked.connect(partial(device_camera.start_grabbing_public_class))
        _device_tab_ui.pushButton_stop_grab.clicked.connect(partial(device_camera.stop_grabbing_public_class))
        _device_tab_ui.radioButton_free_run.clicked.connect(partial(device_camera.start_grabbing_array_public_class))
        _device_tab_ui.pushButton_trigger_software.clicked.connect(partial(device_camera.trigger_once_public_class))
        _device_tab_ui.pushButton_trigger_get_img_buffer.clicked.connect(partial(device_camera.GetImgArayBuffer_public_class))
        _device_tab_ui.pushButton.clicked.connect(lambda _: driver.query_mode_id_to_user_index(item_code_id,_device_tab_ui))
        # device_camera.user_set_load_public_class()
        #mirror action
        _mirror_tab_widget.pushButton_streaming.clicked.connect(lambda _: dev.set_live_stream(True))
        if hasattr(device_camera, 'start_grabbing_public_class_mirror'):
            _mirror_tab_widget.pushButton_streaming.clicked.connect(partial(device_camera.start_grabbing_public_class_mirror))
            
        _mirror_tab_widget.pushButton_stop_grab.clicked.connect(lambda _: dev.set_live_stream(False))
        if hasattr(device_camera, 'stop_grabbing_public_class_mirror'):
            _mirror_tab_widget.pushButton_stop_grab.clicked.connect(partial(device_camera.stop_grabbing_public_class_mirror))
            
        if hasattr(device_camera, 'start_grabbing_array_public_class_mirror'):
            _mirror_tab_widget.pushButton_start_grab.clicked.connect(partial(device_camera.start_grabbing_array_public_class_mirror))
            
        if hasattr(device_camera, 'GetImgArayBuffer_public_class_mirror'):
            _mirror_tab_widget.pushButton_capture.clicked.connect(partial(device_camera.GetImgArayBuffer_public_class_mirror))

        #mirror action with line
        _mirror_tab_widget.pushButton_show_crossline.setCheckable(True)
        _mirror_tab_widget.pushButton_drag_crossline.setCheckable(True)
        _mirror_tab_widget.pushButton_show_gridline.setCheckable(True)
        _mirror_tab_widget.pushButton_broswer_file_img.clicked.connect(partial(dev.browse_file))
        _mirror_tab_widget.pushButton_show_crossline.toggled.connect(partial(dev.on_toggle_show_cross))
        _mirror_tab_widget.pushButton_drag_crossline.toggled.connect(partial(dev.on_toggle_drag_cross))
        _mirror_tab_widget.pushButton_show_gridline.toggled.connect(partial(dev.on_toggle_show_grid))
        _mirror_tab_widget.pushButton_reset_cross.clicked.connect(partial(dev.reset_center))
        _mirror_tab_widget.pushButton_run_check.clicked.connect(lambda: dev.run_check(dev.image))
        _mirror_tab_widget.pushButton_streaming.clicked.connect(lambda _: dev.start_stream_detect())
        _mirror_tab_widget.pushButton_stop_grab.clicked.connect(lambda _: dev.stop_stream_detect())
        _mirror_tab_widget.pushButton_load_setting.clicked.connect(lambda _: dev.load_params(item_code_id,camera_name))
        _mirror_tab_widget.pushButton_appl_setting.clicked.connect(lambda _: dev.save_params(item_code_id,camera_name))
        if hasattr(_mirror_tab_widget, 'pushButton_config_history'):
            try:
                _mirror_tab_widget.pushButton_config_history.clicked.disconnect()
            except Exception:
                pass
            _mirror_tab_widget.pushButton_config_history.clicked.connect(lambda _: dev.open_config_history(camera_name))
        dev.load_params(item_code_id,camera_name)
        product_code_forms.append(device_tab)
        return device_camera,dev,_device_tab_ui

    def create_mirror_gui(self,tab_widget_2):
        _translate = QtCore.QCoreApplication.translate
        mirror_tab_widget = QtWidgets.QMainWindow()
        self._mirror_tab_widget = Mirror_Tab_Detect()
        self._mirror_tab_widget.setupUi(mirror_tab_widget)
        tab_widget_2.addTab(mirror_tab_widget, "🔷 Mirror")
        self._apply_tab_bar_font(tab_widget_2)
        dev = Process_Mirror_Device(self._mirror_tab_widget,self.db_manager.connect_db,self.db_manager.cursor)
        tab_widget_2.mirror_device = dev
        self._mirror_tab_widget.mirror_device = dev
        if not hasattr(self, 'all_mirror_tabs'):
            self.all_mirror_tabs = []
        self.all_mirror_tabs.append(mirror_tab_widget)
        self._set_container_widgets_enabled(mirror_tab_widget, False)

        return self._mirror_tab_widget,dev
    
    def auto_initial_device(self, camera_id, camera_name, item_code_id, tab_widget_2, product_code_forms, dict_signals, progress_callback=None, device_tab_ui=None):
        driver = Process_Camera_Device(self.db_manager.connect_db, self.db_manager.cursor, self.automation_ui)
        device_type, serial, conn_type, ip_address = driver.query_camera_type(item_code_id, camera_name)
        device_launch = DICT_DEVICE_AUTO[device_type]
        identifier = ip_address if conn_type == 'GigE' else serial
        conn_mode = 'GigE' if conn_type == 'GigE' else 'USB'
        self.device_type = device_type
        self.PartNo = "#N/A"
        self.identifier = identifier
        self.conn_mode = conn_mode
        self.ip_address = ip_address
        if not hasattr(self, 'dict_camera_name_to_id'):
            self.dict_camera_name_to_id = {}
        self.dict_camera_name_to_id[str(camera_name)] = camera_id
        plc_signals = self.get_camera_program_signals(camera_name, camera_id)
        if not plc_signals:
            _log.warning(
                "[auto_initial_device] Camera %s: Không tìm thấy tín hiệu PLC nào để gửi. "
                "Hãy thiết lập Program Signal Ready hoặc MODE_AUTO.",
                camera_name
            )

        # Đăng ký thông tin cấu hình camera vào bộ giám sát watchdog
        if not hasattr(self, 'camera_configs'):
            self.camera_configs = {}
        self.camera_configs[str(camera_name)] = {
            'camera_id': camera_id,
            'camera_name': str(camera_name),
            'key': f'built-in-camera-{camera_name}',
            'item_code_id': item_code_id,
            'device_type': device_type,
            'serial': serial,
            'conn_type': conn_type,
            'ip_address': ip_address,
            'identifier': identifier,
            'conn_mode': conn_mode,
            'device_launch': device_launch,
            'plc_signals': plc_signals,
            'device_tab_ui': device_tab_ui,
            'PartNo': '#N/A'
        }

        retry_interval = 1
        attempt = 0

        while True:
            attempt += 1
            plc = self.connect_plc.driver_loader
            
            if plc:
                try:
                    _log.info("[Camera %s] Lần thử %s: Đang kết nối (%s - %s)...", camera_name, attempt, conn_mode, identifier)
                    self.device = device_launch(identifier, conn_mode)
                    self.device.enum_devices_class()
                    self.device.open_device_camera_class()
                    self.device.start_grabbing_array_class()
                    model_name = getattr(self.device, 'chModelName', None) or getattr(self.device, 'PartNo', None)
                    if not model_name and hasattr(self.device, 'dict_device'):
                        try:
                            for dev_entries in self.device.dict_device.values():
                                if dev_entries and isinstance(dev_entries, list) and 'model_name' in dev_entries[0]:
                                    model_name = dev_entries[0]['model_name']
                                    break
                        except Exception:
                            pass
                    if model_name:
                        self.PartNo = str(model_name).strip()
                        self.camera_configs[str(camera_name)]['PartNo'] = self.PartNo
                    
                    _log.info("[Camera %s] ✅ Kết nối thành công sau %s lần thử!", camera_name, attempt)
                    self.set_camera_continuous_status(camera_name, plc_signals, status=True)
                    self.notify_camera_connect(camera_name)
                    return self.device
                    
                except Exception as e:
                    _log.warning("[Camera %s] ❌ Lần thử %s thất bại: %s", camera_name, attempt, e)
                    if progress_callback:
                        progress_callback(None, f"Camera {camera_name} kết nối thất bại (Lần {attempt}). Đang thử lại...")
                    self._write_camera_signals_now(plc_signals, status=False)
                    _log.info("[Camera %s] Thử lại sau %s giây...", camera_name, retry_interval)
                    time.sleep(retry_interval)
                    if attempt == 3:
                        _log.error("[Camera %s] Kết nối thất bại sau %s lần thử!", camera_name, attempt)
                        self.set_camera_continuous_status(camera_name, plc_signals, status=False)
                        self.notify_camera_disconnect(camera_name)
                        return None
            else:
                _log.warning("[Camera %s] PLC Driver chưa sẵn sàng...", camera_name)
                if progress_callback:
                    progress_callback(None, f"PLC Driver chưa sẵn sàng (Lần {attempt}). Đang đợi...")
                if attempt == 3:
                    _log.error("[Camera %s] PLC Driver chưa sẵn sàng sau %s lần thử!", camera_name, attempt)
                    self.set_camera_continuous_status(camera_name, plc_signals, status=False)
                    self.notify_camera_disconnect(camera_name)
                    return None

    def start_camera_watchdog(self, check_interval_ms: int = 1500):
        """Khởi động luồng giám sát và tự động khôi phục kết nối Camera liên tục."""
        try:
            from Administrator.user_db import is_watchdog_enabled
            db_conn = getattr(self, 'cursor', None) or getattr(self, 'connect_plc', None) or getattr(getattr(self, 'db_manager', None), 'connect_db', None)
            if not is_watchdog_enabled('camera', conn_or_cursor=db_conn):
                _log.info("[CameraTabManager] Camera Watchdog bị TẮT theo cấu hình của Administrator.")
                return
        except Exception as e:
            _log.debug("Lỗi kiểm tra is_watchdog_enabled('camera'): %s", e)

        if self.camera_watchdog is None or not self.camera_watchdog.isRunning():
            from module_3.camera_watchdog import CameraWatchdogThread
            self.camera_watchdog = CameraWatchdogThread(self, check_interval_ms=check_interval_ms)
            if hasattr(self, '_initial_connected_cams'):
                for cam in self._initial_connected_cams:
                    self.camera_watchdog.notify_camera_connected(cam)
            self.camera_watchdog.start()
            _log.info("[CameraTabManager] Camera Watchdog Thread đã khởi động thành công.")

    def stop_camera_watchdog(self):
        """Dừng luồng giám sát Camera an toàn."""
        if self.camera_watchdog is not None and self.camera_watchdog.isRunning():
            self.camera_watchdog.stop()
            self.camera_watchdog = None
            _log.info("[CameraTabManager] Camera Watchdog Thread đã dừng.")

    @staticmethod
    def _normalize_cam_status_key(camera_name: str) -> str:
        """Chuẩn hóa tên camera về dạng ngắn gọn (VD: 'built-in-camera-1' / 'camera-1' / '1' -> '1')."""
        return (
            str(camera_name or '')
            .replace('built-in-camera-', '')
            .replace('built-in-', '')
            .replace('camera-', '')
            .strip()
        )

    @staticmethod
    def _apply_camera_status_to_label(lbl, is_connected: bool):
        """Cập nhật text và màu sắc trực quan lên label_5 (🟢reConnected / 🔴 Disconnect)."""
        if lbl is None:
            return
        try:
            if is_connected:
                lbl.setText("🟢 reConnected")
                lbl.setStyleSheet(
                    "QLabel { background-color:#e8f5e9; border:1px solid #2e7d32; "
                    "border-radius:4px; color:#1b5e20; font-weight:bold; }"
                )
            else:
                lbl.setText("⚠️ Disconnect")
                lbl.setStyleSheet(
                    "QLabel { background-color:#ffebee; border:1px solid #c62828; "
                    "border-radius:4px; color:#b71c1c; font-weight:bold; }"
                )
        except RuntimeError:
            pass

    def update_camera_connection_label(self, camera_name: str, is_connected: bool):
        """
        Thread-safe: lưu trạng thái kết nối camera và phát tín hiệu cập nhật label_5 lên toàn bộ
        khung display tương ứng (cả Layout Camera lẫn Layout Models).
        """
        norm_cam = self._normalize_cam_status_key(camera_name)
        if not norm_cam:
            return
        if not hasattr(self, '_camera_conn_status') or not isinstance(self._camera_conn_status, dict):
            self._camera_conn_status = {}
        self._camera_conn_status[norm_cam] = bool(is_connected)
        try:
            if hasattr(self, 'camera_signals') and hasattr(self.camera_signals, 'camera_status_changed'):
                self.camera_signals.camera_status_changed.emit(norm_cam, bool(is_connected))
            else:
                self._on_camera_status_label_updated(norm_cam, bool(is_connected))
        except Exception as e:
            _log.debug("update_camera_connection_label error for %s: %s", norm_cam, e)

    def _on_camera_status_label_updated(self, camera_name: str, is_connected: bool):
        """
        Slot chạy trên Main GUI Thread: cập nhật đồng bộ label_5 của camera_name trên:
          - Layout Camera: khung display đại diện của camera đó.
          - Layout Models: toàn bộ các khung display của mọi model thuộc camera đó.
        """
        try:
            norm_target = self._normalize_cam_status_key(camera_name)
            if not norm_target:
                return
            if not hasattr(self, '_camera_conn_status') or not isinstance(self._camera_conn_status, dict):
                self._camera_conn_status = {}
            self._camera_conn_status[norm_target] = bool(is_connected)

            updated_ids = set()

            # 1. Cập nhật tất cả khung trong dict_child thuộc camera_name (bao trọn cả Layout Camera & Layout Models)
            for (cam_key, _mod_key), widgets in list(getattr(self, 'dict_child', {}).items()):
                if self._normalize_cam_status_key(cam_key) == norm_target and isinstance(widgets, dict):
                    lbl = widgets.get('ldc')
                    if lbl is not None and id(lbl) not in updated_ids:
                        self._apply_camera_status_to_label(lbl, bool(is_connected))
                        updated_ids.add(id(lbl))

            # 2. Fallback cho dict_camera_ui (Layout Camera) phòng trường hợp chưa có model trong dict_child
            for cam_key, ui_child in list(getattr(self, 'dict_camera_ui', {}).items()):
                if self._normalize_cam_status_key(cam_key) == norm_target and ui_child is not None:
                    lbl = getattr(ui_child, 'label_5', None)
                    if lbl is not None and id(lbl) not in updated_ids:
                        self._apply_camera_status_to_label(lbl, bool(is_connected))
                        updated_ids.add(id(lbl))
        except Exception as e:
            _log.debug("Error in _on_camera_status_label_updated for %s: %s", camera_name, e)

    def notify_camera_disconnect(self, camera_name: str):
        """Thông báo mất kết nối tới Camera Watchdog để kích hoạt reconnect ngay."""
        self.update_camera_connection_label(camera_name, False)
        if hasattr(self, 'camera_watchdog') and self.camera_watchdog and self.camera_watchdog.isRunning():
            self.camera_watchdog.notify_camera_disconnected(camera_name)
        else:
            # Nếu watchdog chưa khởi động (ví dụ lỗi kết nối lúc khởi động phần mềm), lập tức phát tín hiệu hiển thị Alert UI
            cam_cfg = getattr(self, 'camera_configs', {}).get(str(camera_name), {})
            if hasattr(self, 'camera_signals'):
                self.camera_signals.camera_lost.emit(
                    str(camera_name),
                    str(cam_cfg.get('device_type', 'Camera')),
                    str(cam_cfg.get('identifier', 'N/A')),
                    str(cam_cfg.get('conn_mode', 'N/A')),
                    1
                )

    def notify_camera_connect(self, camera_name: str):
        """Thông báo camera đã kết nối bình thường."""
        self.update_camera_connection_label(camera_name, True)
        if not hasattr(self, '_initial_connected_cams'):
            self._initial_connected_cams = set()
        self._initial_connected_cams.add(str(camera_name))
        if hasattr(self, 'camera_watchdog') and self.camera_watchdog and self.camera_watchdog.isRunning():
            self.camera_watchdog.notify_camera_connected(camera_name)

    def _on_camera_connection_lost(self, camera_name: str, device_type: str, identifier: str, conn_mode: str, attempts: int):
        """Slot xử lý khi mất kết nối Camera: hiển thị UI cảnh báo đẹp mắt, chỉ rõ camera nào bị lỗi."""
        try:
            self._on_camera_status_label_updated(camera_name, False)
            if self._camera_success_banner and self._camera_success_banner.isVisible():
                self._camera_success_banner.close()
            if self._camera_alert_overlay is None:
                from module_3.camera_alert_ui import CameraAlertOverlay
                self._camera_alert_overlay = CameraAlertOverlay()
            self._camera_alert_overlay.set_camera_info(camera_name, device_type, identifier, conn_mode, attempts)
            self._camera_alert_overlay.show_alert()
        except Exception as e:
            _log.error("Error in _on_camera_connection_lost: %s", e)

    def _on_camera_reconnect_attempt(self, camera_name: str, attempts: int):
        """Slot cập nhật số lần thử kết nối lại trên UI cảnh báo."""
        try:
            self._on_camera_status_label_updated(camera_name, False)
            if self._camera_alert_overlay is None:
                from module_3.camera_alert_ui import CameraAlertOverlay
                self._camera_alert_overlay = CameraAlertOverlay()

            user_dismissed = getattr(self._camera_alert_overlay, 'user_dismissed', False)
            if not self._camera_alert_overlay.isVisible() and not user_dismissed:
                cam_cfg = getattr(self, 'camera_configs', {}).get(str(camera_name), {})
                self._camera_alert_overlay.set_camera_info(
                    camera_name,
                    cam_cfg.get('device_type', 'Camera'),
                    cam_cfg.get('identifier', 'N/A'),
                    cam_cfg.get('conn_mode', 'N/A'),
                    attempts
                )
                self._camera_alert_overlay.show_alert()
            else:
                self._camera_alert_overlay.update_attempts(camera_name, attempts)
        except Exception as e:
            _log.debug("Error in _on_camera_reconnect_attempt: %s", e)

    def _on_camera_connection_restored(self, camera_name: str, device_type: str, identifier: str, conn_mode: str):
        """Slot xử lý khi khôi phục kết nối thành công: ẩn cảnh báo, hiển thị banner thành công 5s."""
        try:
            self._on_camera_status_label_updated(camera_name, True)
            if self._camera_alert_overlay:
                has_remaining = self._camera_alert_overlay.remove_camera(camera_name)
                if not has_remaining:
                    self._camera_alert_overlay.hide_alert()
            if self._camera_success_banner is None:
                from module_3.camera_alert_ui import CameraSuccessBanner
                self._camera_success_banner = CameraSuccessBanner()
            self._camera_success_banner.show_success(camera_name, device_type, identifier, conn_mode, duration_ms=5000)
        except Exception as e:
            _log.error("Error in _on_camera_connection_restored: %s", e)

    def set_camera_continuous_status(self, camera_name, plc_signals, status=True):
        if not hasattr(self, '_continuous_signals_lock'):
            self._continuous_signals_lock = threading.RLock()
        if not hasattr(self, '_continuous_signals_dict'):
            self._continuous_signals_dict = {}

        with self._continuous_signals_lock:
            self._continuous_signals_dict[str(camera_name)] = {
                'signals': plc_signals,
                'status': bool(status)
            }
        self._write_camera_signals_now(plc_signals, status)
        self._ensure_continuous_signals_worker_started()

    def get_camera_program_signals(self, camera_name, camera_id):
        plc_signals = {}
        configured = []
        has_db_config = False

        try:
            self.db_manager.cursor.execute("""
                SELECT signal_name, val_on, val_off, is_enabled, is_continuous
                FROM program_signal_ready
                WHERE camera_id = %s
                ORDER BY order_index ASC, id ASC
            """, (camera_id,))
            rows = self.db_manager.cursor.fetchall()
            if rows:
                has_db_config = True
                for r in rows:
                    sig_name = str(r[0]).strip()
                    val_on = r[1]
                    val_off = r[2]
                    is_enabled = _parse_bool(r[3], default=True) if len(r) > 3 else True
                    is_cont = _parse_bool(r[4], default=True) if len(r) > 4 else True

                    if not is_enabled:
                        _log.info(
                            "[get_camera_program_signals] Camera %s: Tín hiệu '%s' không được tích 'Kích hoạt' (is_enabled=False) -> Bỏ qua",
                            camera_name, sig_name
                        )
                        continue

                    configured.append({
                        'signal_name': sig_name,
                        'val_on': val_on,
                        'val_off': val_off,
                        'is_enabled': is_enabled,
                        'is_continuous': is_cont
                    })
        except Exception as e:
            _log.warning("[get_camera_program_signals] Lỗi truy vấn program_signal_ready: %s", e)

        if configured:
            for item in configured:
                sig = item['signal_name']
                addr, _, _, _, write_reg, _, _ = self.return_reg(camera_name, name_signal=sig, mode_name='Auto 1')
                if addr is not None and write_reg is not None:
                    plc_signals[sig] = {
                        'reg': f"{addr}{write_reg}",
                        'on': item['val_on'],
                        'off': item['val_off'],
                        'enabled': item.get('is_enabled', True),
                        'continuous': item.get('is_continuous', True)
                    }
                else:
                    _log.warning(
                        "[get_camera_program_signals] Camera %s: Tín hiệu '%s' chưa được gán thanh ghi trong MODE_AUTO",
                        camera_name, sig
                    )
        if not has_db_config:
            for sig in ['run', 'ready', 'busy']:
                addr, _, _, _, write_reg, val_on, val_off = self.return_reg(camera_name, name_signal=sig, mode_name='Auto 1')
                if addr is not None and write_reg is not None:
                    plc_signals[sig] = {
                        'reg': f"{addr}{write_reg}",
                        'on': val_off if sig == 'busy' else val_on,
                        'off': val_on if sig == 'busy' else val_off,
                        'enabled': True,
                        'continuous': True
                    }
                else:
                    _log.warning(
                        "[get_camera_program_signals] Camera %s: signal mặc định '%s' chưa được cấu hình trong DB",
                        camera_name, sig
                    )

        return plc_signals

    def reload_camera_program_signals(self, camera_name, camera_id):
        new_signals = self.get_camera_program_signals(camera_name, camera_id)
        if not new_signals:
            return

        with getattr(self, '_continuous_signals_lock', threading.RLock()):
            cam_key = str(camera_name)
            if hasattr(self, '_continuous_signals_dict') and cam_key in self._continuous_signals_dict:
                current_status = self._continuous_signals_dict[cam_key].get('status', True)
                self._continuous_signals_dict[cam_key]['signals'] = new_signals
                self._write_camera_signals_now(new_signals, current_status)
                _log.info("[reload_camera_program_signals] Đã cập nhật %s tín hiệu liên tục cho Camera %s", len(new_signals), camera_name)

    def _normalize_cam_key(self, key) -> str:
        return str(key).replace('built-in-camera-', '').replace('built-in-', '').replace('camera-', '').strip()

    def pause_camera_continuous_signals(self, key):
        """Tạm khóa luồng heartbeat ContinuousPLCSignalsWorker không ghi đè gate/busy/ready trong lúc camera đang chụp."""
        if not hasattr(self, '_continuous_signals_lock'):
            self._continuous_signals_lock = threading.RLock()
        if not hasattr(self, '_capturing_cameras'):
            self._capturing_cameras = set()
        cam_norm = self._normalize_cam_key(key)
        with self._continuous_signals_lock:
            self._capturing_cameras.add(cam_norm)

    def resume_camera_continuous_signals(self, key):
        """Mở lại luồng heartbeat ContinuousPLCSignalsWorker sau khi camera hoàn tất pha post."""
        if not hasattr(self, '_continuous_signals_lock') or not hasattr(self, '_capturing_cameras'):
            return
        cam_norm = self._normalize_cam_key(key)
        with self._continuous_signals_lock:
            self._capturing_cameras.discard(cam_norm)

    def is_camera_capturing(self, key) -> bool:
        if not hasattr(self, '_capturing_cameras'):
            return False
        cam_norm = self._normalize_cam_key(key)
        with getattr(self, '_continuous_signals_lock', threading.RLock()):
            return cam_norm in self._capturing_cameras

    def _write_camera_signals_now(self, plc_signals, status: bool, continuous_only: bool = False, cam_key=None):
        try:
            plc = getattr(self.connect_plc, 'driver_loader', None)
            if not plc or not plc_signals:
                return

            val_key = 'on' if status else 'off'
            for sig_name, sig_info in plc_signals.items():
                if not isinstance(sig_info, dict):
                    continue
                if not sig_info.get('enabled', True):
                    continue
                if continuous_only and not sig_info.get('continuous', True):
                    continue
                if (
                    continuous_only
                    and cam_key is not None
                    and str(sig_name).strip().lower() in ('gate', 'busy', 'ready')
                    and self.is_camera_capturing(cam_key)
                ):
                    # Tuyệt đối không ghi đè gate/busy/ready trong lúc camera đang thực thi pre -> grab -> post
                    continue
                
                reg = sig_info.get('reg')
                val = sig_info.get(val_key)
                if reg is not None and val is not None:
                    val_str = str(val).strip()
                    if val_str != "" and val_str.lower() not in ("none", "no value"):   
                        try:
                            val_int = int(val)
                            if hasattr(self, 'plc_handler') and self.plc_handler:
                                self.plc_handler._safe_write_plc(str(reg), val_int)
                            else:
                                plc.write_plc(str(reg), val_int)
                        except Exception:
                            pass
        except Exception:
            pass

    def _ensure_continuous_signals_worker_started(self):
        if not hasattr(self, '_continuous_signals_running'):
            self._continuous_signals_running = False

        if not self._continuous_signals_running:
            self._continuous_signals_running = True
            t = threading.Thread(
                target=self._continuous_signals_worker,
                name="ContinuousPLCSignalsWorker",
                daemon=True
            )
            t.start()

    def _continuous_signals_worker(self):
        _log.info("[ContinuousPLCSignalsWorker] Luồng gửi tín hiệu PLC liên tục (ready, run, busy) đã bắt đầu.")
        interval = getattr(self, 'status_signal_interval', 0.1)

        while getattr(self, '_continuous_signals_running', False):
            try:
                plc = getattr(self.connect_plc, 'driver_loader', None)
                if plc:
                    with getattr(self, '_continuous_signals_lock', threading.RLock()):
                        snapshot = list(getattr(self, '_continuous_signals_dict', {}).items())

                    for cam_name, cam_cfg in snapshot:
                        plc_signals = cam_cfg.get('signals', {})
                        status = cam_cfg.get('status', False)
                        self._write_camera_signals_now(
                            plc_signals, status, continuous_only=True, cam_key=cam_name
                        )
            except Exception:
                _log.exception("[ContinuousPLCSignalsWorker] Lỗi trong vòng lặp gửi tín hiệu PLC liên tục")

            time.sleep(interval)

    def stop_continuous_signals_worker(self):
        self._continuous_signals_running = False

    def cleanup_all_camera_plc_signals(self):
        self.stop_camera_watchdog()
        self.stop_continuous_signals_worker()
        if hasattr(self, 'manual_device_cameras'):
            for cam_name, dev_cam in list(self.manual_device_cameras.items()):
                try:
                    if hasattr(dev_cam, 'close_thread'):
                        dev_cam.close_thread()
                    if hasattr(dev_cam, 'close_device'):
                        dev_cam.close_device()
                except Exception:
                    pass
        if hasattr(self, '_camera_alert_overlay') and self._camera_alert_overlay:
            try:
                self._camera_alert_overlay.hide_alert()
            except Exception:
                pass
        if hasattr(self, '_camera_success_banner') and self._camera_success_banner:
            try:
                self._camera_success_banner.close()
            except Exception:
                pass

        with getattr(self, '_continuous_signals_lock', threading.RLock()):
            snapshot = dict(getattr(self, '_continuous_signals_dict', {}))

        if hasattr(self, 'built_in_dict_device'):
            for key in list(self.built_in_dict_device.keys()):
                cam_name = key.replace('built-in-camera-', '')
                if cam_name not in snapshot:
                    cam_id = getattr(self, 'dict_camera_name_to_id', {}).get(cam_name)
                    plc_signals = self.get_camera_program_signals(cam_name, cam_id)
                    if plc_signals:
                        snapshot[cam_name] = {'signals': plc_signals, 'status': False}
        for cam_name, cam_cfg in snapshot.items():
            plc_signals = cam_cfg.get('signals', {})
            if plc_signals:
                _log.info("[Cleanup PLC] Gửi toàn bộ tín hiệu OFF cho Camera %s: %s", cam_name, list(plc_signals.keys()))
                self._write_camera_signals_now(plc_signals, status=False)
    
    def get_mode(self,signals_processor,camera_id):
        return signals_processor.collect_dict_from_mode_auto(self.db_manager.cursor, camera_id)
    
    def create_auto_log_tab(self,tab_widget_2,built_in_objects,camera_id,camera_name,item_code_id,total_key,product_code_forms,process):
        _translate = QtCore.QCoreApplication.translate
        auto_log_tab = QtWidgets.QMainWindow()
        auto_log_tab_ui = Auto_Logging()
        auto_log_tab_ui.setupUi(auto_log_tab)
        tab_widget_2.addTab(auto_log_tab, "🔷 Auto Logging")
        self._apply_tab_bar_font(tab_widget_2)
        product_code_forms.append(auto_log_tab)
        auto_log_tab_ui.comboBox_item_code.clear()
        auto_log_tab_ui.comboBox_item_code.addItem(str(self.i_code))

        logging_process = AutoLoggingProcess(auto_log_tab_ui,self.connect_plc.connection.cursor(),process,built_in_objects,camera_id=camera_id,connection=self.connect_plc.connection)
        logging_process.is_unlocked = False
        # Giữ tham chiếu mạnh cho từng camera, không bị GC khi camera sau tạo tab
        if not hasattr(self, 'logging_processes'):
            self.logging_processes = {}
        self.logging_processes[(camera_id, camera_name)] = logging_process
        self.logging_process = logging_process

        logging_process.load_data_from_db(camera_id,self.connect_plc.connection)
        if not hasattr(self, 'all_auto_log_tabs'):
            self.all_auto_log_tabs = []
        self.all_auto_log_tabs.append(auto_log_tab)
        self._set_container_widgets_enabled(auto_log_tab, False)
        auto_log_tab_ui.pushButton_broswer_folder.clicked.connect(logging_process.broswer_folder)
        auto_log_tab_ui.pushButton_import.clicked.connect(lambda _=False, lp=logging_process, cn=camera_name: lp.generate_table([k for k in self.total_key if k[0] == f'camera-{cn}']))
        auto_log_tab_ui.tableWidget.itemSelectionChanged.connect(logging_process.show_image_preview)
        auto_log_tab_ui.pushButton_set_save.clicked.connect(lambda _=False, lp=logging_process: lp.save_values_auto_log_to_db(camera_id,self.connect_plc.connection))
        auto_log_tab_ui.pushButton_set_load.clicked.connect(lambda _=False, lp=logging_process: lp.load_data_from_db(camera_id,self.connect_plc.connection))
        if hasattr(auto_log_tab_ui, 'pushButton_config_history'):
            try:
                auto_log_tab_ui.pushButton_config_history.clicked.disconnect()
            except Exception:
                pass
            auto_log_tab_ui.pushButton_config_history.clicked.connect(
                lambda _=False, lp=logging_process: lp.open_config_history(self.connect_plc.connection, camera_id)
            )

        return auto_log_tab_ui


    def set_camera_data(self, camera_name, ui_instances, ui_modelloader, path_instances, 
        dict_signals, shot_complete, dict_shot, parameter_models,automation_ui,device=None,dev=None,auto_logging_ui=None):
        key = f'built-in-camera-{camera_name}'
        self.built_in_objects[key] = {
            'pyuic': ui_instances,
            'model_loader': ui_modelloader,
            'path_instances': path_instances,
            'signals': dict_signals if isinstance(dict_signals, dict) else {},
            'shot': dict_shot,
            'shot_complete': shot_complete,
            'parameter_models_x': parameter_models,
            'device': device,
            'automation_ui': automation_ui,
            'mirror_dev': dev,
            'auto_logging_ui': auto_logging_ui,
            'signals_processor': getattr(automation_ui, 'signals_processor', None),
            'camera_id': getattr(automation_ui, 'camera_id', None),
            'camera_name': camera_name,
            'item_code_id': getattr(automation_ui, 'item_code_id', None),
            'models': getattr(automation_ui, 'models', None),
        }

    def set_signals_device_camera(self, camera_name,dict_signals):
        key = f'built-in-camera-{camera_name}'
        self.built_in_dict_device[key] = {
            'signals': dict_signals,
        }
    
    def set_mode_data(self, camera_name, mode_dict, device=None):
        key = f'built-in-camera-{camera_name}'
        self.built_in_modes[key] = {
            'modes': mode_dict,
            'device': device
        }
        if hasattr(self, 'plc_handler') and self.plc_handler:
            self.plc_handler.reset_mode_plc_latch(key)

    def set_list_mapping_mode(self,camera_name,list_mode):
        key = f'built-in-camera-{camera_name}'
        self.built_in_mapping_mode[key] = {
            'mapping': list_mode,
        }

    def return_reg(self,name_camera,name_signal=None,mode_name=None):
        try:
            cam_data = self.built_in_dict_device.get(f'built-in-camera-{name_camera}', {})
            signals = cam_data.get('signals', {}) if cam_data else {}
            mode_data = signals.get(mode_name, {}) if signals else {}
            values_signals = mode_data.get('values_signals', {}) if mode_data else {}
            reg = values_signals.get(name_signal, {}) if values_signals else {}
            
            if not reg:
                return None, None, None, None, None, None, None

            address = reg.get('address')
            read_register = reg.get('read_register')
            read_value_on = reg.get('read_value_on')
            read_value_off = reg.get('read_value_off')
            write_register = reg.get('write_register')
            write_value_on = reg.get('write_value_on')
            write_value_off = reg.get('write_value_off')
            return address, read_register, read_value_on, read_value_off, write_register, write_value_on, write_value_off
        except Exception as e:
            _log.error("Error in return_reg: %s", e)
            return None, None, None, None, None, None, None

