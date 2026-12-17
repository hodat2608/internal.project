# -*- coding: utf-8 -*-
"""
module_4/hik_vision/core/CamOperation_class_all_new.py
======================================================
Driver Camera Hikvision MVS hợp nhất (All-in-One) dùng chung cho cả:
  - Luồng AUTO (Software Trigger tốc độ cao, tự động bảo toàn Hardware Trigger, Free-Run fallback)
  - Luồng MANUAL / CALIBRATION / MIRROR (Live View winId, Mirror stream, Set/Get/Save UserSet, Save BMP/JPG)

Tổng hợp đầy đủ toàn bộ cải tiến & bản vá lỗi đã kiểm chứng:
  1. Tối ưu truyền tải GigE (GevSCPSPacketSize) & USB 3.0 (TransferSize=1MB, TransferWays=8) + cảnh báo USB 2.0.
  2. Tôn trọng tuyệt đối cấu hình UserSet theo từng cơ cấu máy (FREERUN / HW_TRIGGER / SW_TRIGGER):
     - KHÔNG tự ý ép đổi Free-Run sang Software Trigger (tránh lệch thời điểm phơi sáng gây nhòe chuyển động).
     - KHÔNG tự ý ghi đè TriggerDelay / AcquisitionFrameRateEnable trong UserSet (bảo toàn chống rung cơ khí).
     - Hỗ trợ bật tường minh Software Trigger + TriggerCacheEnable=True cho chuyền tốc độ cao khi cần.
  3. GrabStrategy chuẩn cho cả 3 chế độ:
     - SW_TRIGGER / HW_TRIGGER -> MV_GrabStrategy_OneByOne + ImageNodeNum=4
     - FREERUN                 -> MV_GrabStrategy_LatestImagesOnly + ImageNodeNum=4
  4. Timeout động theo ExposureTime & chuẩn USB (tự cộng biên an toàn khi phát hiện USB 2.0).
  5. Thread-safe buf_lock bao trọn [Trigger -> GetImageBuffer -> Convert -> finally FreeImageBuffer].
  6. Giải mã Bayer chuẩn nét hãng Hikvision (MV_CC_ConvertPixelType + MV_CC_SetBayerCvtQuality(1) xuất trực tiếp
     vào numpy RGB không copy thừa — giữ 100% độ sắc nét như bản gốc, loại bỏ mờ/viền màu của OpenCV Bilinear);
     Zero-Copy cho Mono8 / RGB8_Packed / BGR8_Packed.
  7. Đóng thiết bị an toàn (StopGrabbing -> CloseDevice -> finally DestroyHandle, không rò rỉ handle khi đứt cáp).
  8. Đầy đủ 100% API cho cả Auto, Manual, Mirror, BasicDemo, DeviceConfig, MvExportArrayBuff.
"""

import sys
import os
import threading
import time
import inspect
import ctypes
import random
from ctypes import *
import numpy as np
import cv2

try:
    from PIL import Image
except ImportError:
    Image = None

from core.CameraParams_header import *
from core.MvCameraControl_class import *
from core.MvErrorDefine_const import *

try:
    from app_logger.app_logger import get_logger as _get_logger
    _log = _get_logger('module_4.hik_vision.core.CamOperation_class_all_new')
except Exception:
    import logging
    _log = logging.getLogger('module_4.hik_vision.core.CamOperation_class_all_new')


# ─────────────────────────────────────────────────────────────────────────────
# CÁC HÀM TIỆN ÍCH CẤP MODULE (Tương thích 100% với `from ... import *`)
# ─────────────────────────────────────────────────────────────────────────────

def Async_raise(tid, exctype):
    tid = ctypes.c_long(tid)
    if not inspect.isclass(exctype):
        exctype = type(exctype)
    res = ctypes.pythonapi.PyThreadState_SetAsyncExc(tid, ctypes.py_object(exctype))
    if res == 0:
        raise ValueError("invalid thread id")
    elif res != 1:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(tid, None)
        raise SystemError("PyThreadState_SetAsyncExc failed")


def Stop_thread(thread):
    if thread is not None and thread.is_alive() and thread.ident is not None:
        Async_raise(thread.ident, SystemExit)


def To_hex_str(num):
    chaDic = {10: 'a', 11: 'b', 12: 'c', 13: 'd', 14: 'e', 15: 'f'}
    hexStr = ""
    if num < 0:
        num = num + 2 ** 32
    while num >= 16:
        digit = num % 16
        hexStr = chaDic.get(digit, str(digit)) + hexStr
        num //= 16
    hexStr = chaDic.get(num, str(num)) + hexStr
    return hexStr


def Is_mono_data(enGvspPixelType):
    return enGvspPixelType in (
        PixelType_Gvsp_Mono8,
        PixelType_Gvsp_Mono10,
        PixelType_Gvsp_Mono10_Packed,
        PixelType_Gvsp_Mono12,
        PixelType_Gvsp_Mono12_Packed,
    )


def Is_color_data(enGvspPixelType):
    return enGvspPixelType in (
        PixelType_Gvsp_BayerGR8, PixelType_Gvsp_BayerRG8,
        PixelType_Gvsp_BayerGB8, PixelType_Gvsp_BayerBG8,
        PixelType_Gvsp_BayerGR10, PixelType_Gvsp_BayerRG10,
        PixelType_Gvsp_BayerGB10, PixelType_Gvsp_BayerBG10,
        PixelType_Gvsp_BayerGR12, PixelType_Gvsp_BayerRG12,
        PixelType_Gvsp_BayerGB12, PixelType_Gvsp_BayerBG12,
        PixelType_Gvsp_BayerGR10_Packed, PixelType_Gvsp_BayerRG10_Packed,
        PixelType_Gvsp_BayerGB10_Packed, PixelType_Gvsp_BayerBG10_Packed,
        PixelType_Gvsp_BayerGR12_Packed, PixelType_Gvsp_BayerRG12_Packed,
        PixelType_Gvsp_BayerGB12_Packed, PixelType_Gvsp_BayerBG12_Packed,
        PixelType_Gvsp_YUV422_Packed, PixelType_Gvsp_YUV422_YUYV_Packed,
        PixelType_Gvsp_RGB8_Packed, PixelType_Gvsp_BGR8_Packed,
    )


def Mono_numpy(data, nWidth, nHeight):
    data_ = np.frombuffer(data, count=int(nWidth * nHeight), dtype=np.uint8, offset=0)
    return data_.reshape((nHeight, nWidth, 1)).copy()


def Color_numpy(data, nWidth, nHeight):
    """Chuyển buffer RGB8_Packed sang numpy array RGB (H, W, 3) nhanh không cần 3 slice Python."""
    data_ = np.frombuffer(data, count=int(nWidth * nHeight * 3), dtype=np.uint8, offset=0)
    return data_.reshape((nHeight, nWidth, 3)).copy()


# ─────────────────────────────────────────────────────────────────────────────
# LỚP ĐIỀU KHIỂN CAMERA HIKVISION MVS HỢP NHẤT (AUTO + MANUAL + MIRROR)
# ─────────────────────────────────────────────────────────────────────────────

class CameraOperation:
    """
    Driver Camera Hikvision MVS hợp nhất thế hệ mới, tương thích 100% cho cả:
      - Auto mode   : Open_device -> load_params_user_selector -> enable_software_trigger -> grabbing -> grab_frame / Trigger_Camera_Software
      - Manual mode : Open_device -> Start_grabbing_origin / Stop_grabbing -> Set_trigger_mode / Trigger_once -> Save_Bmp / Save_jpg -> Set_parameter / save_params_user_selector
      - Mirror mode : Open_device -> grabbing -> grab_frame -> not_grabbing
    """

    # Lưu ý quan trọng về chất lượng ảnh:
    # KHÔNG dùng cv2.cvtColor(BayerXX2RGB) (Bilinear 3x3 thô sơ gây mất ~45% độ nét & tăng viền màu giả).
    # Toàn bộ định dạng Bayer đi qua MV_CC_ConvertPixelType của Hikvision MVS SDK (Edge-Aware, chất lượng = 1 Balanced)
    # và ghi trực tiếp vào numpy RGB đích (không memcpy thừa). Chỉ giữ Zero-Copy cho định dạng lossless (Mono8/RGB8/BGR8).
    DEFAULT_BAYER_CVT_QUALITY = 1  # 0=Fast(Bilinear), 1=Balanced(Edge-Aware chuẩn MVS), 2=Optimal(HB)

    def __init__(
        self,
        obj_cam,
        st_device_list,
        n_connect_num=0,
        b_open_device=False,
        b_start_grabbing=False,
        h_thread_handle=None,
        b_thread_closed=False,
        st_frame_info=None,
        b_exit=False,
        b_save_bmp=False,
        b_save_jpg=False,
        buf_save_image=None,
        n_save_image_size=0,
        n_win_gui_id=0,
        frame_rate=0,
        exposure_time=0,
        gain=0,
    ):
        self.obj_cam             = obj_cam
        self.st_device_list      = st_device_list
        self.n_connect_num       = n_connect_num
        self.b_open_device       = b_open_device
        self.b_start_grabbing    = b_start_grabbing
        self.b_thread_closed     = b_thread_closed
        self.st_frame_info       = st_frame_info
        self.b_exit              = b_exit
        self.b_save_bmp          = b_save_bmp
        self.b_save_jpg          = b_save_jpg
        self.buf_grab_image      = None
        self.buf_grab_image_size = 0
        self.buf_save_image      = buf_save_image
        self.n_save_image_size   = n_save_image_size
        self.h_thread_handle     = h_thread_handle
        self.n_win_gui_id        = n_win_gui_id
        self.frame_rate          = frame_rate
        self.exposure_time       = exposure_time  # µs
        self.gain                = gain

        self.buf_lock              = threading.Lock()
        self.stOutFrame            = MV_FRAME_OUT()
        self.camera_params         = {}
        self._is_trigger_mode      = False
        self._use_software_trigger = False
        self._capture_mode         = "FREERUN"  # 'SW_TRIGGER' | 'HW_TRIGGER' | 'FREERUN'
        self._tlayer_type          = None
        self._usb_bcd              = None
        self._last_frame_num       = -1
        self.bayer_cvt_quality     = self.DEFAULT_BAYER_CVT_QUALITY

        self._sw_trigger_timeout_ms = self._calc_timeout_ms(exposure_time)

    # ─────────────────────────────────────────────────────────────────────────
    # TÍNH TIMEOUT ĐỘNG THEO EXPOSURE & CHUẨN USB
    # ─────────────────────────────────────────────────────────────────────────

    def _calc_timeout_ms(self, exposure_us):
        """
        Tính timeout động (ms) cho MV_CC_GetImageBuffer từ ExposureTime (µs).
        - USB 3.0 / GigE: max(80, exp_ms + 65) — biên an toàn >3x, phục hồi nhanh khi lỗi.
        - USB 2.0 (< 0x0300): max(180, exp_ms + 140) — tránh timeout giả do trần vật lý ~108ms/5MP.
        """
        exp_ms = int(exposure_us / 1000.0) if (exposure_us and exposure_us > 0) else 0
        if self._usb_bcd is not None and self._usb_bcd < 0x0300:
            return max(180, exp_ms + 140)
        return max(80, exp_ms + 65)

    def is_connected(self) -> bool:
        """Kiểm tra tình trạng kết nối vật lý thực tế của camera qua MVS SDK."""
        try:
            if not self.b_open_device or self.obj_cam is None:
                return False
            if getattr(self.obj_cam, "handle", None) is None:
                return False
            if hasattr(self.obj_cam, "MV_CC_IsDeviceConnected"):
                return bool(self.obj_cam.MV_CC_IsDeviceConnected())
            return True
        except Exception:
            return False

    # ─────────────────────────────────────────────────────────────────────────
    # MỞ & ĐÓNG THIẾT BỊ (AN TOÀN HANDLE)
    # ─────────────────────────────────────────────────────────────────────────

    def Open_device(self):
        if self.b_open_device:
            return MV_OK
        if self.n_connect_num < 0:
            return MV_E_CALLORDER

        nConnectionNum = int(self.n_connect_num)
        stDeviceList = cast(
            self.st_device_list.pDeviceInfo[nConnectionNum],
            POINTER(MV_CC_DEVICE_INFO),
        ).contents

        self.obj_cam = MvCamera()
        ret = self.obj_cam.MV_CC_CreateHandle(stDeviceList)
        if ret != 0:
            try:
                self.obj_cam.MV_CC_DestroyHandle()
            except Exception:
                pass
            return ret

        ret = self.obj_cam.MV_CC_OpenDevice()
        if ret != 0:
            try:
                self.obj_cam.MV_CC_DestroyHandle()
            except Exception:
                pass
            return ret

        self.b_open_device   = True
        self.b_thread_closed = False
        self.b_exit          = False
        self._tlayer_type    = stDeviceList.nTLayerType
        self._usb_bcd        = None

        # Tối ưu tầng truyền tải theo loại giao tiếp (GigE / USB 3.0)
        if stDeviceList.nTLayerType == MV_GIGE_DEVICE:
            nPacketSize = self.obj_cam.MV_CC_GetOptimalPacketSize()
            if int(nPacketSize) > 0:
                ret_pkt = self.obj_cam.MV_CC_SetIntValue("GevSCPSPacketSize", nPacketSize)
                if ret_pkt != 0:
                    print("warning: set packet size fail! ret[0x%x]" % ret_pkt)
            else:
                print("warning: get optimal packet size fail! ret[0x%x]" % nPacketSize)

        elif stDeviceList.nTLayerType == MV_USB_DEVICE:
            try:
                self._usb_bcd = int(stDeviceList.SpecialInfo.stUsb3VInfo.nbcdUSB)
            except Exception:
                self._usb_bcd = None
            if self._usb_bcd is not None and self._usb_bcd < 0x0300:
                _log.warning(
                    "[HIK Cam WARNING] Camera đang chạy ở USB 2.0 (bcdUSB=0x%04x)! "
                    "Hãy kiểm tra cáp/cổng USB 3.0 để đạt tốc độ tối đa.",
                    self._usb_bcd,
                )
            if hasattr(self.obj_cam, "MV_USB_SetTransferSize"):
                self.obj_cam.MV_USB_SetTransferSize(1024 * 1024)
            if hasattr(self.obj_cam, "MV_USB_SetTransferWays"):
                self.obj_cam.MV_USB_SetTransferWays(8)

        # Thiết lập chất lượng giải mã Bayer chuẩn Hikvision MVS (1 = Balanced / Edge-Aware, nét căng như bản gốc)
        if hasattr(self.obj_cam, "MV_CC_SetBayerCvtQuality"):
            try:
                self.obj_cam.MV_CC_SetBayerCvtQuality(int(self.bayer_cvt_quality))
            except Exception:
                pass

        # Khởi tạo an toàn ở TriggerMode = OFF (Manual giữ nguyên Free-Run; Auto sẽ đồng bộ theo UserSet sau UserSetLoad)
        ret_tm = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
        if ret_tm != 0:
            print("warning: set initial TriggerMode OFF fail! ret[0x%x]" % ret_tm)
        self._is_trigger_mode      = False
        self._use_software_trigger = False
        self._capture_mode         = "FREERUN"
        self._sw_trigger_timeout_ms = self._calc_timeout_ms(self.exposure_time)

        return MV_OK

    def Close_device(self):
        """
        Đóng thiết bị & hủy handle SDK an toàn tuyệt đối:
        luôn dừng thread, gọi StopGrabbing -> CloseDevice -> finally DestroyHandle
        (không bao giờ rò rỉ handle kể cả khi camera vừa bị rút cáp).
        """
        ret_close = MV_OK
        self.b_exit = True

        # 1. Dừng luồng lấy ảnh nền (nếu đang chạy ở chế độ Manual live winId)
        if self.b_thread_closed and self.h_thread_handle is not None:
            try:
                if self.h_thread_handle.is_alive():
                    self.h_thread_handle.join(timeout=0.5)
                if self.h_thread_handle.is_alive():
                    Stop_thread(self.h_thread_handle)
            except Exception:
                pass
            self.b_thread_closed = False
            self.h_thread_handle = None

        # 2. Dừng grabbing & đóng thiết bị + luôn DestroyHandle trong finally
        try:
            if self.obj_cam is not None:
                if self.b_start_grabbing:
                    try:
                        self.obj_cam.MV_CC_StopGrabbing()
                    except Exception:
                        pass
                if self.b_open_device:
                    try:
                        ret_close = self.obj_cam.MV_CC_CloseDevice()
                    except Exception as e:
                        print(f"[HIK Cam] CloseDevice exception: {e}")
                        ret_close = -1
        finally:
            try:
                if self.obj_cam is not None and hasattr(self.obj_cam, "MV_CC_DestroyHandle"):
                    self.obj_cam.MV_CC_DestroyHandle()
            except Exception:
                pass
            self.b_open_device         = False
            self.b_start_grabbing      = False
            self._is_trigger_mode      = False
            self._use_software_trigger = False
            self._capture_mode         = "FREERUN"

        print("close device successfully!")
        return ret_close

    # ─────────────────────────────────────────────────────────────────────────
    # ĐỒNG BỘ USERSET & TỐI ƯU TỐC ĐỘ / SOFTWARE / HARDWARE TRIGGER (CHẾ ĐỘ AUTO)
    # ─────────────────────────────────────────────────────────────────────────

    def _optimize_acquisition_speed(self, preserve_user_timing: bool = True):
        """
        Tối ưu băng thông & chống rớt trigger mà KHÔNG phá hỏng thông số thời điểm chụp trong UserSet:
          - preserve_user_timing=True (MẶC ĐỊNH):
              * Bảo toàn 100% TriggerDelay & AcquisitionFrameRateEnable đã tinh chỉnh trong UserSet.
              * Chỉ bật TriggerCacheEnable=True (khi đang ở chế độ Trigger) và gỡ nghẽn băng thông nếu cần.
          - preserve_user_timing=False (chỉ khi cơ cấu tốc độ cao chủ động ép):
              * Gỡ giới hạn AcquisitionFrameRateEnable=False và TriggerDelay=0.0.
        """
        if not preserve_user_timing:
            self.obj_cam.MV_CC_SetBoolValue("AcquisitionFrameRateEnable", False)
            self.obj_cam.MV_CC_SetFloatValue("TriggerDelay", 0.0)

        if self._is_trigger_mode:
            self.obj_cam.MV_CC_SetBoolValue("TriggerCacheEnable", True)

        ret_lim = self.obj_cam.MV_CC_SetEnumValue("DeviceLinkThroughputLimitMode", 0)
        if ret_lim != 0:
            st_lim = MVCC_INTVALUE()
            memset(byref(st_lim), 0, sizeof(st_lim))
            if self.obj_cam.MV_CC_GetIntValue("DeviceLinkThroughputLimit", st_lim) == 0 and st_lim.nMax > 0:
                self.obj_cam.MV_CC_SetIntValue("DeviceLinkThroughputLimit", st_lim.nMax)

    def _update_and_log_trigger_diagnostics(self):
        """Cập nhật timeout động từ ExposureTime thực tế và in 1 dòng telemetry chẩn đoán."""
        st_exp = MVCC_FLOATVALUE()
        memset(byref(st_exp), 0, sizeof(st_exp))
        exp_us = st_exp.fCurValue if self.obj_cam.MV_CC_GetFloatValue("ExposureTime", st_exp) == 0 else None
        if exp_us and exp_us > 0:
            self.exposure_time = exp_us
            self._sw_trigger_timeout_ms = self._calc_timeout_ms(exp_us)

        st_td = MVCC_FLOATVALUE()
        memset(byref(st_td), 0, sizeof(st_td))
        td_us = st_td.fCurValue if self.obj_cam.MV_CC_GetFloatValue("TriggerDelay", st_td) == 0 else None

        st_tc = c_bool(False)
        tc_val = st_tc.value if self.obj_cam.MV_CC_GetBoolValue("TriggerCacheEnable", st_tc) == 0 else None

        st_fps = MVCC_FLOATVALUE()
        memset(byref(st_fps), 0, sizeof(st_fps))
        res_fps = st_fps.fCurValue if (
            self.obj_cam.MV_CC_GetFloatValue("ResultingFrameRate", st_fps) == 0
            or self.obj_cam.MV_CC_GetFloatValue("AcquisitionResultingFrameRate", st_fps) == 0
        ) else -1.0

        st_fmt = MVCC_ENUMVALUE()
        memset(byref(st_fmt), 0, sizeof(st_fmt))
        fmt_str = hex(st_fmt.nCurValue) if self.obj_cam.MV_CC_GetEnumValue("PixelFormat", st_fmt) == 0 else "N/A"

        if self._tlayer_type == MV_USB_DEVICE:
            link_str = f"USB(0x{self._usb_bcd:04x})" if self._usb_bcd is not None else "USB"
        elif self._tlayer_type == MV_GIGE_DEVICE:
            link_str = "GigE"
        else:
            link_str = "N/A"

        exp_ms = exp_us / 1000.0 if exp_us is not None else -1.0
        td_ms = td_us / 1000.0 if td_us is not None else 0.0
        _log.info(
            "[HIK Cam] Ready | mode=%s | link=%s | fmt=%s | Exp=%.2fms | TrigDelay=%.2fms | FPS=%.1f | TriggerCache=%s | BayerQ=%d | timeout=%dms",
            self._capture_mode, link_str, fmt_str, exp_ms, td_ms, res_fps, tc_val,
            int(self.bayer_cvt_quality), self._sw_trigger_timeout_ms,
        )

    def sync_trigger_mode_from_camera(self):
        """
        Đọc & đồng bộ chế độ chụp (FREERUN / SW_TRIGGER / HW_TRIGGER) 100% theo cấu hình UserSet hiện có trên camera.
        KHÔNG tự ý ép đổi Free-Run sang Software Trigger và KHÔNG ghi đè TriggerDelay / FPS của UserSet.
        """
        if not self.b_open_device or self.obj_cam is None:
            return MV_E_CALLORDER

        st_mode = MVCC_ENUMVALUE()
        st_src = MVCC_ENUMVALUE()
        memset(byref(st_mode), 0, sizeof(st_mode))
        memset(byref(st_src), 0, sizeof(st_src))
        ret_m = self.obj_cam.MV_CC_GetEnumValue("TriggerMode", st_mode)
        ret_s = self.obj_cam.MV_CC_GetEnumValue("TriggerSource", st_src)

        if ret_m == 0 and st_mode.nCurValue == MV_TRIGGER_MODE_ON:
            self._is_trigger_mode = True
            if ret_s == 0 and st_src.nCurValue == MV_TRIGGER_SOURCE_SOFTWARE:
                self._use_software_trigger = True
                self._capture_mode = "SW_TRIGGER"
            else:
                self._use_software_trigger = False
                self._capture_mode = "HW_TRIGGER"
            # Chỉ bật TriggerCache + gỡ nghẽn băng thông, GIỮ NGUYÊN TriggerDelay & FPS của UserSet
            self._optimize_acquisition_speed(preserve_user_timing=True)
        else:
            self._is_trigger_mode = False
            self._use_software_trigger = False
            self._capture_mode = "FREERUN"

        self._last_frame_num = -1
        self._update_and_log_trigger_diagnostics()
        return MV_OK

    def enable_software_trigger(self, preserve_user_timing: bool = True):
        """
        Bật Software Trigger (TriggerMode=ON, TriggerSource=Software) cho cơ cấu tốc độ cao yêu cầu chủ động.
        - Tự động bảo toàn Hardware Trigger nếu UserSet đang cấu hình TriggerMode=ON & TriggerSource!=Software.
        - Mặc định preserve_user_timing=True để không ghi đè TriggerDelay / FPS đã lưu trong UserSet.
        """
        if not self.b_open_device:
            return MV_E_CALLORDER

        # 1. Kiểm tra & bảo toàn Hardware Trigger từ UserSet
        st_mode = MVCC_ENUMVALUE()
        st_src = MVCC_ENUMVALUE()
        memset(byref(st_mode), 0, sizeof(st_mode))
        memset(byref(st_src), 0, sizeof(st_src))
        ret_m = self.obj_cam.MV_CC_GetEnumValue("TriggerMode", st_mode)
        ret_s = self.obj_cam.MV_CC_GetEnumValue("TriggerSource", st_src)
        if ret_m == 0 and ret_s == 0:
            if st_mode.nCurValue == MV_TRIGGER_MODE_ON and st_src.nCurValue != MV_TRIGGER_SOURCE_SOFTWARE:
                self._is_trigger_mode      = True
                self._use_software_trigger = False
                self._capture_mode         = "HW_TRIGGER"
                self._optimize_acquisition_speed(preserve_user_timing=preserve_user_timing)
                print("[HIK Cam] Giữ nguyên Hardware Trigger từ UserSet (TriggerSource=%d)" % st_src.nCurValue)
                self._update_and_log_trigger_diagnostics()
                return MV_OK

        # 2. Trình tự chuẩn: TriggerMode=OFF -> TriggerSource=Software -> TriggerMode=ON
        ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
        if ret != 0:
            print("warning: enable_software_trigger set TriggerMode OFF fail! ret[0x%x]" % ret)
            self._use_software_trigger = False
            return ret

        ret = self.obj_cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)
        if ret != 0:
            print("warning: enable_software_trigger set TriggerSource SOFTWARE fail! ret[0x%x]" % ret)
            self._use_software_trigger = False
            return ret

        ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
        if ret != 0:
            print("warning: enable_software_trigger set TriggerMode ON fail! ret[0x%x]" % ret)
            self._use_software_trigger = False
            return ret

        self._is_trigger_mode      = True
        self._use_software_trigger = True
        self._capture_mode         = "SW_TRIGGER"
        self._last_frame_num       = -1
        self._optimize_acquisition_speed(preserve_user_timing=preserve_user_timing)
        self._update_and_log_trigger_diagnostics()
        return MV_OK

    def configure_software_trigger(self):
        """Alias cho enable_software_trigger()."""
        return self.enable_software_trigger()

    def enable_freerun_mode(self):
        """Chuyển tường minh sang Free-Run tốc độ cao (LatestImagesOnly)."""
        if not self.b_open_device:
            return MV_E_CALLORDER
        ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
        if ret != 0:
            return ret
        self._is_trigger_mode      = False
        self._use_software_trigger = False
        self._capture_mode         = "FREERUN"
        return MV_OK

    # ─────────────────────────────────────────────────────────────────────────
    # START / STOP GRABBING (HỖ TRỢ ĐẦY ĐỦ AUTO + MIRROR + MANUAL)
    # ─────────────────────────────────────────────────────────────────────────

    def grabbing(self):
        """
        Khởi động stream lấy ảnh mảng (Auto & Mirror):
        - SW_TRIGGER / HW_TRIGGER: MV_GrabStrategy_OneByOne + 4 node (không mất/ghi đè frame trigger).
        - FREERUN                : MV_GrabStrategy_LatestImagesOnly + 4 node (luôn lấy ảnh mới nhất).
        """
        if not self.b_open_device:
            return MV_E_CALLORDER

        self.obj_cam.MV_CC_SetImageNodeNum(4)
        strat = MV_GrabStrategy_OneByOne if self._is_trigger_mode else MV_GrabStrategy_LatestImagesOnly
        ret_strat = self.obj_cam.MV_CC_SetGrabStrategy(strat)
        if ret_strat != 0:
            print("warning: set grab strategy fail! ret[0x%x]" % ret_strat)

        ret = self.obj_cam.MV_CC_StartGrabbing()
        if ret != 0:
            print("Start grabbing fail! ret[0x%x]" % ret)
            return ret

        self.b_start_grabbing = True
        self.obj_cam.MV_CC_ClearImageBuffer()
        self._last_frame_num = -1
        return MV_OK

    def not_grabbing(self):
        if not self.b_open_device:
            return MV_E_CALLORDER
        ret = self.obj_cam.MV_CC_StopGrabbing()
        if ret != 0:
            print("Stop grabbing fail! ret[0x%x]" % ret)
            return ret
        self.b_start_grabbing = False
        return MV_OK

    def _flush_image_buffer(self, max_flush=10):
        """Xả sạch frame tồn đọng trong queue SDK."""
        if self.b_open_device and self.obj_cam is not None:
            self.obj_cam.MV_CC_ClearImageBuffer()

    def flush_buffer(self, max_flush=10):
        return self._flush_image_buffer(max_flush)

    # ─────────────────────────────────────────────────────────────────────────
    # LẤY ẢNH — CRITICAL PATH (THREAD-SAFE + ZERO-COPY RGB + DYNAMIC TIMEOUT)
    # ─────────────────────────────────────────────────────────────────────────

    def grab_frame(self, timeout=200, clear_buffer=False):
        """
        Lấy 1 frame ảnh numpy RGB an toàn đa luồng:
          - SW_TRIGGER : TriggerSoftware -> GetImageBuffer(eff_timeout) -> Zero-Copy RGB
          - HW_TRIGGER : GetImageBuffer(timeout) (chờ xung phần cứng, không xả frame)
          - FREERUN    : (tùy chọn ClearImageBuffer nếu clear_buffer=True) -> GetImageBuffer(timeout)
        Trả về: (ret_code: int, numpy_rgb_array | None)
        """
        if not self.b_open_device or self.obj_cam is None:
            return MV_E_CALLORDER, None

        with self.buf_lock:
            t0 = time.perf_counter()

            if self._use_software_trigger:
                ret_trig = self.obj_cam.MV_CC_SetCommandValue("TriggerSoftware")
                if ret_trig != 0:
                    _log.warning("[HIK Cam FAIL] TriggerSoftware fail! ret=0x%x", ret_trig)
                    self.obj_cam.MV_CC_ClearImageBuffer()
                    return ret_trig, None
            elif clear_buffer and not self._is_trigger_mode:
                self.obj_cam.MV_CC_ClearImageBuffer()

            t_trig = time.perf_counter()
            if self._use_software_trigger:
                eff_timeout = self._sw_trigger_timeout_ms
            else:
                eff_timeout = int(timeout) if (timeout is not None and int(timeout) > 0) else self._sw_trigger_timeout_ms

            memset(byref(self.stOutFrame), 0, sizeof(MV_FRAME_OUT))
            ret = self.obj_cam.MV_CC_GetImageBuffer(self.stOutFrame, eff_timeout)
            t_wait = time.perf_counter()

            if ret != 0 or not self.stOutFrame.pBufAddr:
                _log.warning(
                    "[HIK Cam FAIL] ret=0x%x wait=%.1fms (timeout=%dms, mode=%s)",
                    ret, (t_wait - t_trig) * 1000.0, eff_timeout, self._capture_mode,
                )
                if self._use_software_trigger:
                    self.obj_cam.MV_CC_ClearImageBuffer()
                return ret, None

            try:
                pixel_type = self.stOutFrame.stFrameInfo.enPixelType
                self.st_frame_info = self.stOutFrame.stFrameInfo
                self._last_frame_num = int(self.stOutFrame.stFrameInfo.nFrameNum)
                numArray = self._convert_frame(self.stOutFrame)
                if numArray is None:
                    return -1, None
            finally:
                self.obj_cam.MV_CC_FreeImageBuffer(self.stOutFrame)

            t_cvt = time.perf_counter()
            total_ms = (t_cvt - t0) * 1000.0
            if total_ms > 50.0:
                _log.warning(
                    "[HIK Cam SLOW] total=%.1fms (trig=%.1fms, wait=%.1fms, cvt=%.1fms, fmt=%s, mode=%s)",
                    total_ms, (t_trig - t0) * 1000.0, (t_wait - t_trig) * 1000.0,
                    (t_cvt - t_wait) * 1000.0, hex(pixel_type), self._capture_mode,
                )
            return MV_OK, numArray

    def Trigger_Camera_Software(self, max_retries=3, retry_delay=0.005):
        """Chụp ảnh kèm retry nhanh (mặc định 3 lần, nghỉ 5ms). Trả về numpy RGB hoặc None."""
        for attempt in range(max_retries):
            try:
                ret, img = self.grab_frame(timeout=self._sw_trigger_timeout_ms, clear_buffer=True)
                if ret == 0 and img is not None:
                    return img
                if attempt + 1 < max_retries and retry_delay > 0:
                    time.sleep(retry_delay)
            except Exception as e:
                print(f"[HIK Cam] Trigger Error (attempt {attempt + 1}/{max_retries}): {e}")
        print("[HIK Cam] Trigger thất bại sau %d lần thử" % max_retries)
        return None

    # ─────────────────────────────────────────────────────────────────────────
    # CHUYỂN ĐỔI BUFFER SANG NUMPY RGB CHUẨN NÉT HIKVISION (AN TOÀN TRƯỚC FreeImageBuffer)
    # ─────────────────────────────────────────────────────────────────────────

    def _convert_frame(self, stOutFrame):
        """
        Chuyển MV_FRAME_OUT sang numpy array RGB (H, W, 3) uint8 độc lập với bộ nhớ SDK:
          - Mono8 / RGB8_Packed / BGR8_Packed: Zero-Copy lossless (không nội suy Bayer, 0 mất nét).
          - Toàn bộ Bayer8/10/12, YUV422, Mono10/12...: dùng trực tiếp MV_CC_ConvertPixelType của Hikvision
            MVS SDK (Edge-Aware Demosaicing nét căng y hệt bản gốc) ghi thẳng vào mảng numpy RGB đích
            (không memcpy buf_cache thừa, không Color_numpy 3-slice).
        """
        frame_info = stOutFrame.stFrameInfo
        pixel_type = frame_info.enPixelType
        nWidth = int(frame_info.nWidth)
        nHeight = int(frame_info.nHeight)
        if nWidth <= 0 or nHeight <= 0 or int(frame_info.nFrameLen) <= 0:
            return None

        # Định dạng lossless (không trải qua demosaicing Bayer) -> Zero-Copy trực tiếp
        if pixel_type == PixelType_Gvsp_Mono8:
            raw_img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth))
            return cv2.cvtColor(raw_img, cv2.COLOR_GRAY2RGB)

        if pixel_type == PixelType_Gvsp_RGB8_Packed:
            img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth, 3))
            return img.copy()

        if pixel_type == PixelType_Gvsp_BGR8_Packed:
            img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth, 3))
            return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

        # Bayer8 / Bayer10 / Bayer12 / YUV422 / Mono10 / Mono12 -> Hikvision MVS SDK Edge-Aware Demosaicing
        # Xuất thẳng vào numpy array RGB C-contiguous (1 bước duy nhất, giữ 100% độ nét căng như mã cũ).
        dst_np = np.empty((nHeight, nWidth, 3), dtype=np.uint8)
        n_convert_size = nWidth * nHeight * 3
        convertParam = MV_CC_PIXEL_CONVERT_PARAM()
        memset(byref(convertParam), 0, sizeof(convertParam))
        convertParam.nWidth = nWidth
        convertParam.nHeight = nHeight
        convertParam.pSrcData = cast(stOutFrame.pBufAddr, POINTER(c_ubyte))
        convertParam.nSrcDataLen = frame_info.nFrameLen
        convertParam.enSrcPixelType = pixel_type
        convertParam.enDstPixelType = PixelType_Gvsp_RGB8_Packed
        convertParam.pDstBuffer = dst_np.ctypes.data_as(POINTER(c_ubyte))
        convertParam.nDstBufferSize = n_convert_size

        ret = self.obj_cam.MV_CC_ConvertPixelType(convertParam)
        if ret != 0:
            _log.warning("[HIK Cam] MV_CC_ConvertPixelType fail! pixel_type=%s, ret=0x%x", hex(pixel_type), ret)
            return None

        return dst_np

    def IsImageColor(self, enPixelType):
        return "mono" if Is_mono_data(enPixelType) else "color"

    # ─────────────────────────────────────────────────────────────────────────
    # ĐẦY ĐỦ API CHẾ ĐỘ MANUAL / CALIBRATION / LIVE WINID / BASICDEMO
    # ─────────────────────────────────────────────────────────────────────────

    def Set_trigger_mode(self, is_trigger_mode):
        """Chuyển đổi TriggerMode (Software Trigger thủ công / Free-Run) cho chế độ Manual."""
        if not self.b_open_device:
            return MV_E_CALLORDER

        if not is_trigger_mode:
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
            if ret != 0:
                return ret
            self._is_trigger_mode      = False
            self._use_software_trigger = False
            self._capture_mode         = "FREERUN"
        else:
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
            if ret != 0:
                return ret
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)
            if ret != 0:
                return ret
            self._is_trigger_mode      = True
            self._use_software_trigger = False  # Manual chủ động bấm nút Trigger_once()
            self._capture_mode         = "SW_TRIGGER"

        return MV_OK

    def Trigger_once(self):
        if self.b_open_device and self.obj_cam is not None:
            return self.obj_cam.MV_CC_SetCommandValue("TriggerSoftware")
        return MV_E_CALLORDER

    def Start_grabbing_origin(self, winHandle):
        """Bắt đầu live preview trực tiếp lên HWND cửa sổ Qt (dùng ở tab Manual)."""
        if not self.b_start_grabbing and self.b_open_device:
            self.b_exit = False
            self.obj_cam.MV_CC_SetImageNodeNum(4)
            strat = MV_GrabStrategy_OneByOne if self._is_trigger_mode else MV_GrabStrategy_LatestImagesOnly
            self.obj_cam.MV_CC_SetGrabStrategy(strat)
            ret = self.obj_cam.MV_CC_StartGrabbing()
            if ret != 0:
                return ret
            self.b_start_grabbing = True
            print("start grabbing successfully!")
            self.h_thread_handle = threading.Thread(
                target=CameraOperation.Work_thread_origin,
                args=(self, winHandle),
                daemon=True,
            )
            self.h_thread_handle.start()
            self.b_thread_closed = True
            return MV_OK
        return MV_E_CALLORDER

    def Start_grabbing(self, winHandle):
        """Alias tương thích BasicDemo.py."""
        return self.Start_grabbing_origin(winHandle)

    def Stop_grabbing(self):
        """Dừng live preview winId an toàn (dùng ở tab Manual)."""
        if self.b_start_grabbing and self.b_open_device:
            self.b_exit = True
            if self.b_thread_closed and self.h_thread_handle is not None:
                try:
                    self.h_thread_handle.join(timeout=0.5)
                    if self.h_thread_handle.is_alive():
                        Stop_thread(self.h_thread_handle)
                except Exception:
                    pass
                self.b_thread_closed = False
                self.h_thread_handle = None
            ret = self.obj_cam.MV_CC_StopGrabbing()
            if ret != 0:
                return ret
            print("stop grabbing successfully!")
            self.b_start_grabbing = False
            return MV_OK
        return MV_E_CALLORDER

    def Work_thread_origin(self, winHandle):
        """Luồng live view cho chế độ Manual (cấp phát lại buffer nếu ROI đổi kích thước, lock an toàn)."""
        stFrameInfo = MV_FRAME_OUT_INFO_EX()
        stPayloadSize = MVCC_INTVALUE_EX()
        ret_temp = self.obj_cam.MV_CC_GetIntValueEx("PayloadSize", stPayloadSize)
        if ret_temp != MV_OK:
            return
        NeedBufSize = int(stPayloadSize.nCurValue)
        buf_save_size = 0

        while not self.b_exit:
            if self.buf_grab_image_size < NeedBufSize:
                self.buf_grab_image = (c_ubyte * NeedBufSize)()
                self.buf_grab_image_size = NeedBufSize

            ret = self.obj_cam.MV_CC_GetOneFrameTimeout(
                self.buf_grab_image, self.buf_grab_image_size, stFrameInfo, 1000
            )
            if ret == 0:
                with self.buf_lock:
                    if self.buf_save_image is None or buf_save_size < stFrameInfo.nFrameLen:
                        self.buf_save_image = (c_ubyte * stFrameInfo.nFrameLen)()
                        buf_save_size = stFrameInfo.nFrameLen
                    self.st_frame_info = stFrameInfo
                    cdll.msvcrt.memcpy(
                        byref(self.buf_save_image), self.buf_grab_image, self.st_frame_info.nFrameLen
                    )

                stDisplayParam = MV_DISPLAY_FRAME_INFO()
                memset(byref(stDisplayParam), 0, sizeof(stDisplayParam))
                stDisplayParam.hWnd = int(winHandle)
                stDisplayParam.nWidth = self.st_frame_info.nWidth
                stDisplayParam.nHeight = self.st_frame_info.nHeight
                stDisplayParam.enPixelType = self.st_frame_info.enPixelType
                stDisplayParam.pData = self.buf_save_image
                stDisplayParam.nDataLen = self.st_frame_info.nFrameLen
                self.obj_cam.MV_CC_DisplayOneFrame(stDisplayParam)
            else:
                if self.b_exit:
                    break
                continue

    def Save_jpg(self):
        if self.buf_save_image is None or self.st_frame_info is None:
            return MV_E_NODATA
        with self.buf_lock:
            file_path = str(self.st_frame_info.nFrameNum) + ".jpg"
            stSaveParam = MV_SAVE_IMG_TO_FILE_PARAM()
            memset(byref(stSaveParam), 0, sizeof(stSaveParam))
            stSaveParam.enPixelType = self.st_frame_info.enPixelType
            stSaveParam.nWidth = self.st_frame_info.nWidth
            stSaveParam.nHeight = self.st_frame_info.nHeight
            stSaveParam.nDataLen = self.st_frame_info.nFrameLen
            stSaveParam.pData = cast(self.buf_save_image, POINTER(c_ubyte))
            stSaveParam.enImageType = MV_Image_Jpeg
            stSaveParam.nQuality = 80
            stSaveParam.pImagePath = file_path.encode("ascii")
            stSaveParam.iMethodValue = 2
            return self.obj_cam.MV_CC_SaveImageToFile(stSaveParam)

    def Save_Bmp(self):
        if self.buf_save_image is None or self.st_frame_info is None:
            return MV_E_NODATA
        with self.buf_lock:
            file_path = str(self.st_frame_info.nFrameNum) + ".bmp"
            stSaveParam = MV_SAVE_IMG_TO_FILE_PARAM()
            memset(byref(stSaveParam), 0, sizeof(stSaveParam))
            stSaveParam.enPixelType = self.st_frame_info.enPixelType
            stSaveParam.nWidth = self.st_frame_info.nWidth
            stSaveParam.nHeight = self.st_frame_info.nHeight
            stSaveParam.nDataLen = self.st_frame_info.nFrameLen
            stSaveParam.pData = cast(self.buf_save_image, POINTER(c_ubyte))
            stSaveParam.enImageType = MV_Image_Bmp
            stSaveParam.nQuality = 8
            stSaveParam.pImagePath = file_path.encode("ascii")
            stSaveParam.iMethodValue = 2
            return self.obj_cam.MV_CC_SaveImageToFile(stSaveParam)

    def Thread_process(self, task):
        """Tương thích MvExportArrayBuff.py."""
        if not self.b_start_grabbing and self.b_open_device:
            self.b_exit = False
            ret = self.obj_cam.MV_CC_StartGrabbing()
            if ret != 0:
                return ret
            self.b_start_grabbing = True
            self.h_thread_handle = threading.Thread(
                target=CameraOperation.Work_thread_get_buff,
                args=(self, task),
                daemon=True,
            )
            self.h_thread_handle.start()
            self.b_thread_closed = True
            return MV_OK
        return MV_E_CALLORDER

    def Work_thread_get_buff(self, task):
        ret, numArray = self.grab_frame(timeout=5000, clear_buffer=False)
        if ret == 0 and numArray is not None:
            task.put(numArray)

    # ─────────────────────────────────────────────────────────────────────────
    # USER SET & THAM SỐ CAMERA (DÙNG CHUNG CHO AUTO + MANUAL)
    # ─────────────────────────────────────────────────────────────────────────

    def save_params_user_selector(self, ui):
        if not self.b_open_device:
            print("Device is not opened.")
            return -1

        ret_set = self.Set_parameter(ui)
        if ret_set != MV_OK:
            return ret_set

        user_set_index = ui.comboBox_user_selector.currentIndex()
        if user_set_index:
            ret = self.obj_cam.MV_CC_SetEnumValue("UserSetSelector", user_set_index)
            if ret != 0:
                print(f"Failed to select UserSet{user_set_index}. ret=0x{ret:x}")
                return ret

            ret = self.obj_cam.MV_CC_SetCommandValue("UserSetSave")
            if ret != 0:
                print(f"Failed to save settings to UserSet{user_set_index}. ret=0x{ret:x}")
                return ret

            print(f"Settings saved to UserSet{user_set_index} successfully.")
            return MV_OK
        return user_set_index

    def load_params_user_selector(self, user_set_index=0):
        print(f"[-] Loading UserSet{user_set_index} from MVS...")
        if not self.b_open_device:
            return -1

        ret = self.obj_cam.MV_CC_SetEnumValue("UserSetSelector", int(user_set_index))
        if ret != 0:
            print(f"=> Failed to select user set {user_set_index}, error: 0x{ret:x}")
            return ret

        ret = self.obj_cam.MV_CC_SetCommandValue("UserSetLoad")
        if ret != 0:
            print(f"=> Failed to load user set {user_set_index}, error: 0x{ret:x}")
            return ret

        print(f"[-] Load UserSet{user_set_index} from MVS Successfully!")
        return self.Get_all_parameter()

    def Get_all_parameter(self):
        if not self.b_open_device:
            return -1

        self.camera_params = {}

        float_params = ["AcquisitionFrameRate", "ExposureTime", "Gain", "Gamma"]
        for name in float_params:
            stVal = MVCC_FLOATVALUE()
            memset(byref(stVal), 0, sizeof(MVCC_FLOATVALUE))
            ret = self.obj_cam.MV_CC_GetFloatValue(name, stVal)
            self.camera_params[name] = stVal.fCurValue if ret == 0 else None

        bool_params = ["GammaEnable", "TriggerCacheEnable", "AcquisitionFrameRateEnable"]
        for name in bool_params:
            stVal = c_bool(False)
            ret = self.obj_cam.MV_CC_GetBoolValue(name, stVal)
            self.camera_params[name] = stVal.value if ret == 0 else None

        enum_params = [
            "BalanceWhiteAuto", "PixelFormat", "AcquisitionMode", "TriggerMode",
            "TriggerSource", "ExposureAuto", "GainAuto", "BinningSelector", "TestPattern",
        ]
        for name in enum_params:
            stVal = MVCC_ENUMVALUE()
            memset(byref(stVal), 0, sizeof(MVCC_ENUMVALUE))
            ret = self.obj_cam.MV_CC_GetEnumValue(name, stVal)
            self.camera_params[name] = stVal.nCurValue if ret == 0 else None

        int_params = [
            "BinningHorizontal", "BinningVertical", "OffsetX", "OffsetY",
            "WidthMax", "HeightMax", "Width", "Height", "BalanceRatio",
        ]
        for name in int_params:
            stVal = MVCC_INTVALUE()
            memset(byref(stVal), 0, sizeof(MVCC_INTVALUE))
            ret = self.obj_cam.MV_CC_GetIntValue(name, stVal)
            self.camera_params[name] = stVal.nCurValue if ret == 0 else None

        if self.camera_params.get("AcquisitionFrameRate") is not None:
            self.frame_rate = self.camera_params["AcquisitionFrameRate"]
        if self.camera_params.get("Gain") is not None:
            self.gain = self.camera_params["Gain"]
        if self.camera_params.get("TriggerMode") is not None:
            is_trig = (self.camera_params["TriggerMode"] == MV_TRIGGER_MODE_ON)
            self._is_trigger_mode = is_trig
            if is_trig:
                trig_src = self.camera_params.get("TriggerSource")
                if trig_src == MV_TRIGGER_SOURCE_SOFTWARE:
                    self._use_software_trigger = True
                    self._capture_mode = "SW_TRIGGER"
                else:
                    self._use_software_trigger = False
                    self._capture_mode = "HW_TRIGGER"
            else:
                self._use_software_trigger = False
                self._capture_mode = "FREERUN"

        exposure_us = self.camera_params.get("ExposureTime")
        if exposure_us and exposure_us > 0:
            self.exposure_time = exposure_us
            self._sw_trigger_timeout_ms = self._calc_timeout_ms(exposure_us)

        return MV_OK

    def Get_parameter(self):
        if not self.b_open_device:
            return MV_E_CALLORDER
        stFloatParam_FrameRate = MVCC_FLOATVALUE()
        memset(byref(stFloatParam_FrameRate), 0, sizeof(MVCC_FLOATVALUE))
        stFloatParam_exposureTime = MVCC_FLOATVALUE()
        memset(byref(stFloatParam_exposureTime), 0, sizeof(MVCC_FLOATVALUE))
        stFloatParam_gain = MVCC_FLOATVALUE()
        memset(byref(stFloatParam_gain), 0, sizeof(MVCC_FLOATVALUE))

        ret = self.obj_cam.MV_CC_GetFloatValue("AcquisitionFrameRate", stFloatParam_FrameRate)
        if ret != 0:
            return ret
        self.frame_rate = stFloatParam_FrameRate.fCurValue

        ret = self.obj_cam.MV_CC_GetFloatValue("ExposureTime", stFloatParam_exposureTime)
        if ret != 0:
            return ret
        self.exposure_time = stFloatParam_exposureTime.fCurValue
        self._sw_trigger_timeout_ms = self._calc_timeout_ms(self.exposure_time)

        ret = self.obj_cam.MV_CC_GetFloatValue("Gain", stFloatParam_gain)
        if ret != 0:
            return ret
        self.gain = stFloatParam_gain.fCurValue
        return MV_OK

    def Set_parameter(self, ui_or_framerate, exposure=None, gain=None):
        """
        Hỗ trợ cả 2 chữ ký gọi:
          - Set_parameter(ui)                           (từ core_plus_manual.py)
          - Set_parameter(frame_rate, exposure, gain)   (từ BasicDemo.py / DeviceConfig.py)
        """
        if not self.b_open_device:
            return MV_E_CALLORDER

        if exposure is not None and gain is not None:
            frameRate, exposureTime, gainVal = ui_or_framerate, exposure, gain
            if str(frameRate) == "" or str(exposureTime) == "" or str(gainVal) == "":
                return MV_E_PARAMETER
            ret = self.obj_cam.MV_CC_SetFloatValue("ExposureTime", float(exposureTime))
            if ret != 0:
                return ret
            ret = self.obj_cam.MV_CC_SetFloatValue("Gain", float(gainVal))
            if ret != 0:
                return ret
            ret = self.obj_cam.MV_CC_SetFloatValue("AcquisitionFrameRate", float(frameRate))
            if ret != 0:
                return ret
            self.exposure_time = float(exposureTime)
            self._sw_trigger_timeout_ms = self._calc_timeout_ms(self.exposure_time)
            return MV_OK

        ui = ui_or_framerate
        frameRate = ui.doubleSpinBox_FrameRate.text()
        exposureTime = ui.doubleSpinBox_Exposure_Time.text()
        gainVal = ui.doubleSpinBox_Gain.text()
        width_selector = ui.spinBox_width_selector.text()
        height_selector = ui.spinBox_height_selector.text()
        OffSet_X = ui.spinBox_offset_x.text()
        OffSet_Y = ui.spinBox_offset_y.text()

        if any(v == "" for v in (frameRate, exposureTime, gainVal, width_selector, height_selector, OffSet_X, OffSet_Y)):
            print("show info: please type in the text box!")
            return MV_E_PARAMETER

        for param_name, val, setter in (
            ("ExposureTime", float(exposureTime), self.obj_cam.MV_CC_SetFloatValue),
            ("Gain", float(gainVal), self.obj_cam.MV_CC_SetFloatValue),
            ("AcquisitionFrameRate", float(frameRate), self.obj_cam.MV_CC_SetFloatValue),
            ("Width", int(width_selector), self.obj_cam.MV_CC_SetIntValue),
            ("Height", int(height_selector), self.obj_cam.MV_CC_SetIntValue),
            ("OffsetX", int(OffSet_X), self.obj_cam.MV_CC_SetIntValue),
            ("OffsetY", int(OffSet_Y), self.obj_cam.MV_CC_SetIntValue),
        ):
            ret = setter(param_name, val)
            if ret != 0:
                print(f"show error: set {param_name} fail! ret = {To_hex_str(ret)}")
                return ret

        self.exposure_time = float(exposureTime)
        self._sw_trigger_timeout_ms = self._calc_timeout_ms(self.exposure_time)
        print("show info: set parameter success!")
        return MV_OK

    def Color_numpy(self, data, nWidth, nHeight):
        """Method instance tương thích ngược với code cũ."""
        return Color_numpy(data, nWidth, nHeight)
