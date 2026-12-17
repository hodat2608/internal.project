# -*- coding: utf-8 -*-
"""
module_4/hik_vision/core/core_plus_auto_all_new.py
==================================================
Lớp khởi tạo & quản lý Camera Hikvision MVS hợp nhất (All-in-One) dùng chung
`CamOperation_class_all_new.py` cho cả:
  1. Luồng AUTO   : `Initial_Device_Auto`, `Layer_Initial_Device_Auto`
  2. Luồng MANUAL : `Initial_Device_Manual` (alias `Initial_Device`), `Layer_Initial_Device_Manual`, `CameraWorker`

Toàn bộ các lỗi tồn đọng ở bản cũ đã được khắc phục triệt để:
  - Làm sạch `dict_device.clear()` trước mỗi lần `enum_devices()`.
  - Đọc đúng `stGigEInfo.chSerialNumber` (không đọc nhầm union `stUsb3VInfo`).
  - Không văng `UnboundLocalError` khi `nDeviceNum == 0`; gán đúng `chModelName`/`PartNo` cho đúng camera `self.serial`.
  - Tôn trọng tuyệt đối chế độ Trigger lưu trong `UserSet` (`FREERUN` / `HW_TRIGGER` / `SW_TRIGGER`) sau mỗi lần
    `open_device_camera()` và `set_user_selector()` (`UserSetLoad`), KHÔNG tự ý ép Free-Run sang Software Trigger
    hay ghi đè `TriggerDelay` (tránh nhòe chuyển động trên chuyền cơ cấu cũ). Chỉ bật ép `enable_software_trigger()`
    khi truyền tường minh `auto_software_trigger=True`.
  - Tự động dùng timeout động theo `ExposureTime` & chuẩn USB (không hardcode `timeout=115ms`), mặc định
    `clear_buffer=False` để không vứt bỏ frame tĩnh đang sẵn sàng trong `LatestImagesOnly`.
  - Tách biệt sạch giữa Auto (Software/Hardware Trigger) và Manual/Mirror (giữ nguyên hành vi Free-Run / thao tác tay).
"""

import sys
import os
import queue
import ctypes

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot, QThread, QMetaObject, Qt, Q_ARG
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QMessageBox

from core.CamOperation_class_all_new import *
from core.MvCameraControl_class import *
from core.MvErrorDefine_const import *
from core.CameraParams_header import *

try:
    from app_logger.app_logger import get_logger as _get_logger
    _log = _get_logger('module_4.hik_vision.core.core_plus_auto_all_new')
except Exception:
    import logging
    _log = logging.getLogger('module_4.hik_vision.core.core_plus_auto_all_new')


# ─────────────────────────────────────────────────────────────────────────────
# HÀM TIỆN ÍCH CHUNG (Tương thích 100% với core_plus_manual.py)
# ─────────────────────────────────────────────────────────────────────────────

def TxtWrapBy(start_str, end, all_str):
    start = all_str.find(start_str)
    if start >= 0:
        start += len(start_str)
        end_idx = all_str.find(end, start)
        if end_idx >= 0:
            return all_str[start:end_idx].strip()
    return None


def ToHexStr(num):
    return To_hex_str(num)


def _decode_c_char_array(arr) -> str:
    return ''.join(chr(b) for b in arr if b != 0).strip()


# ─────────────────────────────────────────────────────────────────────────────
# PHẦN 1: LUỒNG AUTO (SẢN XUẤT PLC + WATCHDOG)
# ─────────────────────────────────────────────────────────────────────────────

class Initial_Device_Auto(QObject):
    """
    Quản lý Camera Hikvision MVS cho chế độ AUTO:
      - Hỗ trợ định danh theo IP (GigE) hoặc Serial (USB 3.0 / GigE).
      - Tự động kích hoạt Software Trigger tốc độ cao (hoặc giữ nguyên Hardware Trigger từ UserSet).
      - Tương thích trực tiếp với `main_core.py`, `camera_watchdog.py` và `public_layer_class_auto.py`.
    """

    def __init__(self, serial, port, auto_software_trigger: bool = False):
        super().__init__()
        self.deviceList = MV_CC_DEVICE_INFO_LIST()
        self.cam = MvCamera()
        self.obj_cam_operation = None
        self.serial = str(serial).strip() if serial is not None else ""
        self.port_GigE = self.serial  # Alias tương thích ngược
        self.port_connect = port
        self.user_set_selector = 0
        self._active_user_set = 1
        self._auto_software_trigger = bool(auto_software_trigger)
        self.dict_device = {}
        self.chModelName = None
        self.PartNo = None

    def _has_cam_operation(self) -> bool:
        return self.obj_cam_operation is not None and not isinstance(self.obj_cam_operation, int)

    def enum_devices(self):
        """Quét toàn bộ camera GigE & USB3 đang kết nối, lập bảng tra cứu sạch không trùng lặp."""
        self.dict_device.clear()
        self.deviceList = MV_CC_DEVICE_INFO_LIST()
        ret = MvCamera.MV_CC_EnumDevices(MV_GIGE_DEVICE | MV_USB_DEVICE, self.deviceList)
        devList = []
        if ret != 0:
            _log.error("[HIK Auto] MV_CC_EnumDevices failed! ret=0x%x", ret)
            return devList

        matched_model_name = None
        first_model_name = None

        for index in range(0, self.deviceList.nDeviceNum):
            mvcc_dev_info = ctypes.cast(
                self.deviceList.pDeviceInfo[index],
                ctypes.POINTER(MV_CC_DEVICE_INFO),
            ).contents

            if mvcc_dev_info.nTLayerType == MV_GIGE_DEVICE:
                chModelName = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stGigEInfo.chModelName)
                gige_serial = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stGigEInfo.chSerialNumber)
                nip = mvcc_dev_info.SpecialInfo.stGigEInfo.nCurrentIp
                ip_str = '.'.join(str((nip >> offset) & 0xFF) for offset in [24, 16, 8, 0])

                entry = {
                    'index': index,
                    'PORT': self.port_connect,
                    'model_name': chModelName,
                    'serial': gige_serial,
                    'ip': ip_str,
                    'tlayer_type': MV_GIGE_DEVICE,
                }
                devList.append(f"[{index}]%{self.port_connect}%{chModelName}%{ip_str}")
                self.dict_device[ip_str] = [entry]
                if gige_serial:
                    self.dict_device.setdefault(gige_serial, [entry])

                if first_model_name is None:
                    first_model_name = chModelName
                if self.serial in (ip_str, gige_serial):
                    matched_model_name = chModelName

            elif mvcc_dev_info.nTLayerType == MV_USB_DEVICE:
                chModelName = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stUsb3VInfo.chModelName)
                usb_serial = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stUsb3VInfo.chSerialNumber)

                entry = {
                    'index': index,
                    'PORT': self.port_connect,
                    'model_name': chModelName,
                    'serial': usb_serial,
                    'ip': '',
                    'tlayer_type': MV_USB_DEVICE,
                }
                devList.append(f"[{index}]%{self.port_connect}%{chModelName}%{usb_serial}")
                self.dict_device[usb_serial] = [entry]

                if first_model_name is None:
                    first_model_name = chModelName
                if self.serial == usb_serial:
                    matched_model_name = chModelName

        self.chModelName = matched_model_name or first_model_name
        self.PartNo = self.chModelName
        return devList

    def open_device_camera(self, user_index: int = 1):
        """Mở camera khớp với `self.serial`, nạp UserSet và tự động kích hoạt Software Trigger (bảo toàn Hardware Trigger)."""
        if self.serial not in self.dict_device:
            err_msg = f"Không tìm thấy camera HIK với định danh '{self.serial}' trong danh sách thiết bị!"
            _log.error("[HIK Auto] %s", err_msg)
            raise RuntimeError(err_msg)

        dev_entry = self.dict_device[self.serial][0]
        nSelCamIndex = int(dev_entry['index'])
        if dev_entry.get('model_name'):
            self.chModelName = dev_entry['model_name']
            self.PartNo = dev_entry['model_name']

        self.obj_cam_operation = CameraOperation(self.cam, self.deviceList, nSelCamIndex)
        ret = self.obj_cam_operation.Open_device()
        if ret != 0:
            strError = "[-] Open device failed ret:" + hex(ret)
            _log.error('[HIK Auto] Open camera HIK Failed (%s)! Error: %s', self.serial, strError)
            raise RuntimeError(f"Open camera HIK '{self.serial}' failed: {strError}")

        _log.info('[HIK Auto] Open camera HIK successfully (%s)', self.serial)
        self.set_user_selector(user_index=user_index)
        return True

    def start_grabbing_array(self):
        if not self._has_cam_operation():
            _log.error('[HIK Auto] Start Grabbing failed: obj_cam_operation chưa được khởi tạo.')
            return MV_E_CALLORDER
        ret = self.obj_cam_operation.grabbing()
        if ret != 0:
            _log.error('[HIK Auto] Start Grabbing MVS DRIVER Failed! ret=0x%x', ret)
            return ret
        _log.info('[HIK Auto] Start Grabbing MVS DRIVER Successfully! (mode=%s)', self.obj_cam_operation._capture_mode)
        return MV_OK

    def stop_grabbing_array(self):
        if not self._has_cam_operation():
            return MV_OK
        ret = self.obj_cam_operation.not_grabbing()
        if ret != 0:
            _log.error('[HIK Auto] Stop Grabbing MVS DRIVER Failed! ret=0x%x', ret)
            return ret
        _log.info('[HIK Auto] Stop Grabbing MVS DRIVER Successfully!')
        return MV_OK

    def GetImgArayBuffer(self, timeout=None, clear_buffer: bool = False):
        """
        Lấy 1 frame RGB chuẩn nét theo đúng chế độ đang hoạt động từ UserSet:
          - FREERUN   : lấy ngay frame mới nhất trong slot LatestImagesOnly (mặc định clear_buffer=False để
                        không vứt bỏ frame tĩnh vừa chụp đúng nhịp PLC).
          - SW_TRIGGER: phát TriggerSoftware -> GetImageBuffer theo timeout động (ExposureTime + chuẩn USB).
          - HW_TRIGGER: đợi xung phần cứng (không xả frame đang chờ).
        """
        if not self._has_cam_operation():
            return None
        eff_timeout = timeout if (timeout is not None and int(timeout) > 0) else max(200, self.obj_cam_operation._sw_trigger_timeout_ms)
        ret, img = self.obj_cam_operation.grab_frame(timeout=eff_timeout, clear_buffer=clear_buffer)
        return img if ret == 0 else None

    def Trigger_Camera_Software(self, max_retries: int = 3, retry_delay: float = 0.005):
        if not self._has_cam_operation():
            return None
        return self.obj_cam_operation.Trigger_Camera_Software(max_retries=max_retries, retry_delay=retry_delay)

    def flush_buffer(self):
        if self._has_cam_operation():
            self.obj_cam_operation.flush_buffer()

    def close_device(self):
        if self._has_cam_operation():
            self.obj_cam_operation.Close_device()
            _log.info('[HIK Auto] Close device camera HIK successfully (%s)', self.serial)

    def set_user_selector(self, user_index=None):
        """
        Nạp UserSet từ camera và đồng bộ chính xác chế độ chụp theo cấu hình đã lưu trong UserSet:
          - Mặc định (auto_software_trigger=False): gọi sync_trigger_mode_from_camera() -> tôn trọng 100%
            FREERUN / HW_TRIGGER / SW_TRIGGER & TriggerDelay lưu trong UserSet.
          - Khi chủ đích bật auto_software_trigger=True: gọi enable_software_trigger() (vẫn bảo toàn HW_TRIGGER).
        """
        if not self._has_cam_operation():
            return MV_E_CALLORDER

        target_idx = int(user_index) if user_index is not None else int(self.user_set_selector)
        self._active_user_set = target_idx

        was_grabbing = bool(getattr(self.obj_cam_operation, 'b_start_grabbing', False))
        if was_grabbing:
            self.obj_cam_operation.not_grabbing()

        ret = self.obj_cam_operation.load_params_user_selector(user_set_index=target_idx)
        if ret != 0:
            _log.warning('[HIK Auto] Load UserSet%s warning ret=0x%x', target_idx, ret)

        if self._auto_software_trigger:
            ret_sw = self.obj_cam_operation.enable_software_trigger(preserve_user_timing=True)
            if ret_sw != 0:
                _log.warning('[HIK Auto] enable_software_trigger after UserSet%s warning ret=0x%x', target_idx, ret_sw)
        else:
            self.obj_cam_operation.sync_trigger_mode_from_camera()

        if was_grabbing:
            self.obj_cam_operation.grabbing()

        _log.info('[HIK Auto] Set UserSet%s successfully (mode=%s)', target_idx, self.obj_cam_operation._capture_mode)
        return ret

    def is_connected(self) -> bool:
        if self._has_cam_operation():
            return self.obj_cam_operation.is_connected()
        return False

    # Alias chuẩn tương thích Layer_Initial_Device_Auto / main_core.py / camera_watchdog.py
    def enum_devices_class(self):
        return self.enum_devices()

    def open_device_camera_class(self):
        return self.open_device_camera()

    def start_grabbing_array_class(self):
        return self.start_grabbing_array()

    def stop_grabbing_array_class(self):
        return self.stop_grabbing_array()

    def Retrieve_Image_Buffer(self):
        return self.GetImgArayBuffer()

    def close_device_class(self):
        return self.close_device()

    def set_user_selector_class(self, user_index=None):
        return self.set_user_selector(user_index=user_index)

    def is_connected_class(self) -> bool:
        return self.is_connected()


class Layer_Initial_Device_Auto(Initial_Device_Auto):
    """Lớp bọc công khai tương thích 100% với `public_layer_class_auto.Layer_Initial_Device_Auto`."""
    def __init__(self, serial, port, auto_software_trigger: bool = False):
        super().__init__(serial, port, auto_software_trigger=auto_software_trigger)


# ─────────────────────────────────────────────────────────────────────────────
# PHẦN 2: LUỒNG MANUAL / CALIBRATION / MIRROR (DÙNG CHUNG CamOperation_class_all_new)
# ─────────────────────────────────────────────────────────────────────────────

class CameraWorker(QObject):
    image_ready = pyqtSignal(object)
    mirror_image_ready = pyqtSignal(object)

    def __init__(self, device):
        super().__init__()
        self.device = device
        self._streaming_mirror = False

    @pyqtSlot()
    def get_image(self):
        img = self.device._internal_get_img()
        self.image_ready.emit(img)

    @pyqtSlot()
    def stream_mirror(self):
        self._streaming_mirror = True
        while self._streaming_mirror:
            img = self.device._internal_get_img()
            if img is not None:
                self.mirror_image_ready.emit(img)
            QThread.msleep(15)

    @pyqtSlot()
    def capture_mirror(self):
        img = self.device._internal_get_img()
        if img is not None:
            self.mirror_image_ready.emit(img)
        QThread.msleep(15)

    def stop_stream_mirror(self):
        self._streaming_mirror = False


class Initial_Device_Manual(QObject):
    """
    Quản lý Camera Hikvision MVS cho chế độ MANUAL / CALIBRATION / MIRROR:
      - Giữ nguyên 100% hành vi thao tác tay (Free-Run live view winId, Mirror stream,
        chuyển Continuous/Software Trigger thủ công, Trigger_once, Save BMP, Get/Set/Save UserSet).
      - Thừa hưởng toàn bộ tốc độ Zero-Copy RGB, khóa buf_lock an toàn, USB 3.0 tuning và
        Close_device() không rò rỉ handle từ `CamOperation_class_all_new.py`.
    """

    def __init__(self, mainWindow, ui, _mirror_tab_widget):
        super().__init__()
        self.mainWindow = mainWindow
        self.ui = ui
        self._mirror_tab_widget = _mirror_tab_widget
        self.deviceList = MV_CC_DEVICE_INFO_LIST()
        self.cam = MvCamera()
        self.obj_cam_operation = None
        self.isOpen = False
        self.isGrabbing = False
        self.isCalibMode = False
        self.task = queue.Queue()
        self.thread = QThread(self)
        self.worker = CameraWorker(self)
        self.worker.moveToThread(self.thread)
        self.thread.start()
        self.worker.image_ready.connect(self._display_image_to_ui)
        self.worker.mirror_image_ready.connect(self._display_mirror_image)
        self.list_size = []

    def close_thread(self):
        """Dừng luồng CameraWorker an toàn trước khi hủy đối tượng hoặc tắt app."""
        try:
            if hasattr(self, 'worker') and self.worker:
                self.worker.stop_stream_mirror()
            if hasattr(self, 'thread') and self.thread and self.thread.isRunning():
                self.thread.quit()
                if not self.thread.wait(1500):
                    self.thread.terminate()
                    self.thread.wait(500)
        except Exception:
            pass

    def __del__(self):
        try:
            self.close_thread()
        except Exception:
            pass

    @pyqtSlot(object)
    def _display_mirror_image(self, img):
        if img is None:
            return
        try:
            if hasattr(self._mirror_tab_widget, 'mirror_device'):
                self._mirror_tab_widget.mirror_device.image = img
        except Exception:
            pass
        h, w = img.shape[:2]
        qimg = QtGui.QImage(img.data, w, h, img.strides[0], QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(qimg)
        QtCore.QMetaObject.invokeMethod(
            self._mirror_tab_widget.label_display_image, "set_pixmap_image",
            QtCore.Qt.QueuedConnection,
            QtCore.Q_ARG(QtGui.QPixmap, pix),
        )

    def _has_cam_operation(self) -> bool:
        return self.obj_cam_operation is not None and not isinstance(self.obj_cam_operation, int)

    def _internal_get_img(self):
        if not self._has_cam_operation():
            return None
        try:
            ret, img = self.obj_cam_operation.grab_frame(timeout=5000, clear_buffer=False)
            if ret != 0 or img is None:
                print(f"Failed to grab frame! ret=0x{ret:08X}")
                return None
            return img
        except Exception as e:
            print(f"Failed to grab frame: {e}")
            return None

    def save_user_default(self):
        print(self.ui.comboBox_default_user.currentText())

    def enum_devices(self):
        self.deviceList = MV_CC_DEVICE_INFO_LIST()
        ret = MvCamera.MV_CC_EnumDevices(MV_GIGE_DEVICE | MV_USB_DEVICE, self.deviceList)
        if ret != 0:
            strError = "Enum devices fail! ret = :" + hex(ret)
            QMessageBox.warning(self.mainWindow, "Error", strError, QMessageBox.Ok)
            return ret

        if self.deviceList.nDeviceNum == 0:
            QMessageBox.warning(self.mainWindow, "Info", "Find no device", QMessageBox.Ok)
            return ret

        devList = []
        for i in range(0, self.deviceList.nDeviceNum):
            mvcc_dev_info = ctypes.cast(
                self.deviceList.pDeviceInfo[i], ctypes.POINTER(MV_CC_DEVICE_INFO)
            ).contents
            if mvcc_dev_info.nTLayerType == MV_GIGE_DEVICE:
                PORT = 'GigE'
                chModelName = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stGigEInfo.chModelName)
                nip = mvcc_dev_info.SpecialInfo.stGigEInfo.nCurrentIp
                ip_str = '.'.join(str((nip >> offset) & 0xFF) for offset in [24, 16, 8, 0])
                devList.append(f"[{i}]%{PORT}%{chModelName}%{ip_str}")
            elif mvcc_dev_info.nTLayerType == MV_USB_DEVICE:
                PORT = 'USB'
                chModelName = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stUsb3VInfo.chModelName)
                serial = _decode_c_char_array(mvcc_dev_info.SpecialInfo.stUsb3VInfo.chSerialNumber)
                devList.append(f"[{i}]%{PORT}%{chModelName}%{serial}")

        self.ui.comboBox_device_list.clear()
        self.ui.comboBox_device_list.addItems(devList)
        self.ui.comboBox_device_list.setCurrentIndex(0)
        return MV_OK

    def open_device_camera(self):
        if self.isOpen:
            QMessageBox.warning(self.mainWindow, "Error", 'Camera is Running!', QMessageBox.Ok)
            return MV_E_CALLORDER

        nSelCamIndex = self.ui.comboBox_device_list.currentIndex()
        if nSelCamIndex < 0:
            QMessageBox.warning(self.mainWindow, "Error", 'Please select a camera!', QMessageBox.Ok)
            return MV_E_CALLORDER

        try:
            parts = self.ui.comboBox_device_list.currentText().split('%')
            port = parts[1]
            chModeName = parts[2]
            strSerialNumberorIPaddress = parts[3]

            self.ui.label_dev_name.setText('HIK Vision')
            self.ui.label_PartNo.setText(chModeName)
            if port == 'GigE':
                self.ui.label_IP.setText(strSerialNumberorIPaddress)
                self.ui.label_SerialNo.setText('N/A')
            else:
                self.ui.label_SerialNo.setText(strSerialNumberorIPaddress)
                self.ui.label_IP.setText('N/A')
            self.ui.label_Port.setText(port)
        except Exception:
            pass

        self.obj_cam_operation = CameraOperation(self.cam, self.deviceList, nSelCamIndex)
        ret = self.obj_cam_operation.Open_device()
        if ret != 0:
            strError = "Open device failed ret:" + hex(ret)
            QMessageBox.warning(self.mainWindow, "Error", strError, QMessageBox.Ok)
            self.isOpen = False
            return ret
        else:
            self.get_param()
            self.isOpen = True
            self.enable_controls()
            return MV_OK

    def start_grabbing_array(self):
        if not self._has_cam_operation():
            return
        try:
            if self.ui.radioButton_free_run.isChecked():
                ret = self.obj_cam_operation.grabbing()
                if ret != 0:
                    QMessageBox.warning(
                        self.mainWindow, "Error",
                        f"Failed to start grabbing array frame! ret=0x{ret:08X}",
                        QMessageBox.Ok,
                    )
            else:
                ret = self.obj_cam_operation.not_grabbing()
                if ret != 0:
                    QMessageBox.warning(
                        self.mainWindow, "Error",
                        f"Failed to stop grabbing array frame! ret=0x{ret:08X}",
                        QMessageBox.Ok,
                    )
        except Exception as e:
            print(f"start_grabbing_array error: {e}")

    def start_grabbing_array_mirror(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.grabbing()
            if ret != 0:
                QMessageBox.warning(
                    self.mainWindow, "Error",
                    f"Failed to start grabbing array frame! ret=0x{ret:08X}",
                    QMessageBox.Ok,
                )
        except Exception:
            QMessageBox.warning(
                self.mainWindow, "Error",
                "Failed to start grabbing array frame!",
                QMessageBox.Ok,
            )

    def GetImgArayBufferPushButton(self):
        if not self._has_cam_operation():
            return
        QMetaObject.invokeMethod(self.worker, "get_image", Qt.QueuedConnection)

    def GetImgArayBuffer(self):
        if not self._has_cam_operation():
            return None
        try:
            ret, img = self.obj_cam_operation.grab_frame(timeout=5000, clear_buffer=False)
        except Exception as e:
            print(f"GetImgArayBuffer error: {e}")
            return None
        if ret != 0 or img is None:
            QMessageBox.warning(
                self.mainWindow, "Error",
                f"Failed to grab frame! ret=0x{ret:08X}",
                QMessageBox.Ok,
            )
            return None
        if self.ui.checkBox_display_img.isChecked():
            h, w = img.shape[:2]
            qimg = QtGui.QImage(img.data, w, h, img.strides[0], QtGui.QImage.Format_RGB888)
            pix = QtGui.QPixmap.fromImage(qimg)
            label_size = self.ui.label_display_image.size()
            if not self.list_size:
                self.list_size.append(label_size)
            pix = pix.scaled(
                self.list_size[0],
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.SmoothTransformation,
            )
            QtCore.QMetaObject.invokeMethod(
                self.ui.label_display_image, "setPixmap",
                QtCore.Qt.QueuedConnection,
                QtCore.Q_ARG(QtGui.QPixmap, pix),
            )
        return img

    def GetImgArayBuffer_mirror(self):
        if not self._has_cam_operation():
            return None
        try:
            ret, img = self.obj_cam_operation.grab_frame(timeout=5000, clear_buffer=False)
        except Exception as e:
            print(f"GetImgArayBuffer_mirror error: {e}")
            return None
        if ret != 0 or img is None:
            QMessageBox.warning(
                self.mainWindow, "Error",
                f"Failed to grab frame! ret=0x{ret:08X}",
                QMessageBox.Ok,
            )
            return None
        try:
            if hasattr(self._mirror_tab_widget, 'mirror_device'):
                self._mirror_tab_widget.mirror_device.image = img
        except Exception:
            pass

        h, w = img.shape[:2]
        qimg = QtGui.QImage(img.data, w, h, img.strides[0], QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(qimg)
        label_size = self._mirror_tab_widget.label_display_image.size()
        if not self.list_size:
            self.list_size.append(label_size)
        pix = pix.scaled(
            self.list_size[0],
            QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation,
        )
        QtCore.QMetaObject.invokeMethod(
            self._mirror_tab_widget.label_display_image, "set_pixmap_image",
            QtCore.Qt.QueuedConnection,
            QtCore.Q_ARG(QtGui.QPixmap, pix),
        )
        return img

    @pyqtSlot(object)
    def _display_image_to_ui(self, img):
        if img is None:
            return
        if self.ui.checkBox_display_img.isChecked():
            h, w = img.shape[:2]
            qimg = QImage(img.data, w, h, img.strides[0], QImage.Format_RGB888)
            pix = QPixmap.fromImage(qimg)
            QMetaObject.invokeMethod(
                self.ui.label_display_image, "setPixmap",
                Qt.QueuedConnection,
                Q_ARG(QPixmap, pix),
            )

    def start_grabbing(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.Start_grabbing_origin(self.ui.label_display_image.winId())
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Start grabbing failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.isGrabbing = True
                self.enable_grabbing_controls()
        except Exception as e:
            print(f"start_grabbing error: {e}")

    def start_grabbing_mirror(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.grabbing()
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Start grabbing failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.isGrabbing = True
                self.enable_grabbing_controls()
                QtCore.QMetaObject.invokeMethod(self.worker, "stream_mirror", QtCore.Qt.QueuedConnection)
        except Exception as e:
            print(f"start_grabbing_mirror error: {e}")

    def stop_grabbing(self):
        if not self._has_cam_operation():
            self.isGrabbing = False
            return
        try:
            ret = self.obj_cam_operation.Stop_grabbing()
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Stop grabbing failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.isGrabbing = False
                self.enable_grabbing_controls()
        except Exception as e:
            self.isGrabbing = False
            print(f"stop_grabbing error: {e}")

    def stop_grabbing_mirror(self):
        try:
            self.worker.stop_stream_mirror()
        except Exception:
            pass
        if not self._has_cam_operation():
            self.isGrabbing = False
            return
        try:
            ret = self.obj_cam_operation.not_grabbing()
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Stop grabbing failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.isGrabbing = False
                self.enable_grabbing_controls()
        except Exception as e:
            self.isGrabbing = False
            print(f"stop_grabbing_mirror error: {e}")

    def close_device(self):
        if self.isOpen and self._has_cam_operation():
            try:
                self.obj_cam_operation.Close_device()
            except Exception as e:
                print(f"close_device error: {e}")
            self.isOpen = False
        self.isGrabbing = False
        try:
            self.enable_controls()
        except Exception:
            pass
        self.close_thread()

    def set_continue_mode(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.Set_trigger_mode(False)
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Set continue mode failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.ui.radioButton_triggermode.setChecked(False)
        except Exception as e:
            print(f"set_continue_mode error: {e}")

    def set_software_trigger_mode(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.Set_trigger_mode(True)
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "Set trigger mode failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                self.ui.radioButton_check_continous.setChecked(False)
        except Exception as e:
            print(f"set_software_trigger_mode error: {e}")

    def trigger_once(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.Trigger_once()
            if ret != 0:
                QMessageBox.warning(self.mainWindow, "Error", "TriggerSoftware failed ret:" + ToHexStr(ret), QMessageBox.Ok)
        except Exception as e:
            print(f"trigger_once error: {e}")

    def save_bmp(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.Save_Bmp()
            if ret != MV_OK:
                QMessageBox.warning(self.mainWindow, "Error", "Save BMP failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                print("Save image success")
        except Exception as e:
            print(f"save_bmp error: {e}")

    def get_param(self):
        if not self._has_cam_operation():
            return
        try:
            ret = self.obj_cam_operation.load_params_user_selector(
                user_set_index=self.ui.comboBox_user_selector.currentIndex()
            )
            if ret != MV_OK:
                QMessageBox.warning(self.mainWindow, "Error", "Get param failed ret:" + ToHexStr(ret), QMessageBox.Ok)
            else:
                params = self.obj_cam_operation.camera_params
                if params.get('ExposureTime') is not None:
                    self.ui.doubleSpinBox_Exposure_Time.setValue(params['ExposureTime'])
                if params.get('Gain') is not None:
                    self.ui.doubleSpinBox_Gain.setValue(params['Gain'])
                if params.get('AcquisitionFrameRate') is not None:
                    self.ui.doubleSpinBox_FrameRate.setValue(params['AcquisitionFrameRate'])
                if params.get('WidthMax') is not None:
                    self.ui.spinBox_default_width.setValue(params['WidthMax'])
                if params.get('HeightMax') is not None:
                    self.ui.spinBox_default_height.setValue(params['HeightMax'])
                if params.get('Width') is not None:
                    self.ui.spinBox_width_selector.setValue(params['Width'])
                if params.get('Height') is not None:
                    self.ui.spinBox_height_selector.setValue(params['Height'])
                if params.get('OffsetX') is not None:
                    self.ui.spinBox_offset_x.setValue(params['OffsetX'])
                if params.get('OffsetY') is not None:
                    self.ui.spinBox_offset_y.setValue(params['OffsetY'])
        except Exception as e:
            print(f"get_param error: {e}")

    def set_param(self):
        if not self._has_cam_operation():
            return None
        try:
            ret = self.obj_cam_operation.save_params_user_selector(self.ui)
            if ret != MV_OK:
                QMessageBox.warning(self.mainWindow, "Error", "Set param failed ret:" + ToHexStr(ret), QMessageBox.Ok)
                return ret
            QMessageBox.information(self.mainWindow, "Save Successful", "Lưu thông số camera thành công!", QMessageBox.Ok)
            return MV_OK
        except Exception as e:
            print(f"set_param error: {e}")
            return None

    def user_set_load(self):
        if not self._has_cam_operation():
            return
        try:
            self.get_param()
        except Exception as e:
            print(f"user_set_load error: {e}")

    def enable_controls(self):
        self.ui.groupBox_device_information.setEnabled(self.isOpen)
        self.ui.groupBox_throught.setEnabled(self.isOpen)
        self.ui.groupBox_grab_image.setEnabled(self.isOpen)
        self.ui.groupBox_TriggerSourceOff.setEnabled(self.isOpen)
        self.ui.groupBox_user_set_control.setEnabled(self.isOpen)
        self.ui.groupBox_Image_format_control.setEnabled(self.isOpen)
        self.ui.groupBox_acquisition_control.setEnabled(self.isOpen)
        self.ui.groupBox_analog_control.setEnabled(self.isOpen)
        self.ui.pushButton_stop_stream.setEnabled(self.isGrabbing)
        self.ui.pushButton_start_stream.setEnabled(not self.isGrabbing)

    def enable_grabbing_controls(self):
        self.ui.pushButton_start_stream.setEnabled(not self.isGrabbing)
        self.ui.pushButton_stop_stream.setEnabled(self.isGrabbing)


# Alias tương thích 100% với core_plus_manual.py
Initial_Device = Initial_Device_Manual


class Layer_Initial_Device_Manual(Initial_Device_Manual):
    """Lớp bọc công khai tương thích 100% với `public_layer_class_manual.Layer_Initial_Device_Manual`."""

    def __init__(self, mainWindow, ui, _mirror_tab_widget):
        super().__init__(mainWindow, ui, _mirror_tab_widget)

    def _internal_get_img_public_class(self):
        return self._internal_get_img()

    def save_user_default_public_class(self):
        return self.save_user_default()

    def enum_devices_public_class(self):
        return self.enum_devices()

    def open_device_camera_public_class(self):
        return self.open_device_camera()

    def start_grabbing_array_public_class(self):
        return self.start_grabbing_array()

    def start_grabbing_array_public_class_mirror(self):
        return self.start_grabbing_array_mirror()

    def GetImgArayBufferPushButton_public_class(self):
        return self.GetImgArayBufferPushButton()

    def GetImgArayBuffer_public_class(self):
        return self.GetImgArayBuffer()

    def GetImgArayBuffer_public_class_mirror(self):
        return self.GetImgArayBuffer_mirror()

    @pyqtSlot(object)
    def _display_image_to_ui_public_class(self, img=None):
        return self._display_image_to_ui(img)

    def start_grabbing_public_class(self):
        return self.start_grabbing()

    def start_grabbing_public_class_mirror(self):
        return self.start_grabbing_mirror()

    def stop_grabbing_public_class(self):
        return self.stop_grabbing()

    def stop_grabbing_public_class_mirror(self):
        return self.stop_grabbing_mirror()

    def close_device_public_class(self):
        return self.close_device()

    def set_continue_mode_public_class(self):
        return self.set_continue_mode()

    def set_software_trigger_mode_public_class(self):
        return self.set_software_trigger_mode()

    def trigger_once_public_class(self):
        return self.trigger_once()

    def save_bmp_public_class(self):
        return self.save_bmp()

    def get_param_public_class(self):
        return self.get_param()

    def set_param_public_class(self):
        return self.set_param()

    def user_set_load_public_class(self):
        return self.user_set_load()

    def enable_controls_public_class(self):
        return self.enable_controls()

    def enable_grabbing_controls_public_class(self):
        return self.enable_grabbing_controls()
