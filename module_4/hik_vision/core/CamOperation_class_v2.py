import sys
import os
import threading
import time
import inspect
import ctypes
from ctypes import *
import numpy as np
import cv2

from core.CameraParams_header import *
from core.MvCameraControl_class import *
from core.MvErrorDefine_const import *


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
    Async_raise(thread.ident, SystemExit)


class CameraOperation:
    """
    Driver camera Hikvision MVS (form gọn sạch từ CamOperation_class_new.py,
    áp dụng cơ chế thực thi đã kiểm chứng ổn định & tốc độ cao từ CamOperation_class.py).

    Tương thích trực tiếp với cả:
      - core_plus_auto.py     (gọi Open_device → load_params_user_selector → enable_software_trigger → grabbing → grab_frame)
      - core_plus_auto_new.py (gọi Open_device → configure_software_trigger → grabbing → Trigger_Camera_Software)
    """

    # Quy ước: GenICam đặt tên Bayer tại (0,0), OpenCV đặt tên tại (1,1)
    _BAYER8_TO_RGB = {
        PixelType_Gvsp_BayerGR8: cv2.COLOR_BayerGB2RGB,
        PixelType_Gvsp_BayerRG8: cv2.COLOR_BayerBG2RGB,
        PixelType_Gvsp_BayerGB8: cv2.COLOR_BayerGR2RGB,
        PixelType_Gvsp_BayerBG8: cv2.COLOR_BayerRG2RGB,
        PixelType_Gvsp_Mono8:    cv2.COLOR_GRAY2RGB,
    }

    def __init__(self, obj_cam, st_device_list, n_connect_num=0, b_open_device=False,
                 b_start_grabbing=False, h_thread_handle=None, b_thread_closed=False,
                 st_frame_info=None, b_exit=False, b_save_bmp=False, b_save_jpg=False,
                 buf_save_image=None, n_save_image_size=0, n_win_gui_id=0,
                 frame_rate=0, exposure_time=0, gain=0):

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
        self.frame_rate          = frame_rate
        self.exposure_time       = exposure_time  # µs
        self.gain                = gain

        self.buf_lock            = threading.Lock()
        self.stOutFrame          = MV_FRAME_OUT()
        self._is_trigger_mode    = False
        self._use_software_trigger = False
        self._tlayer_type        = None
        self._usb_bcd            = None
        self._last_frame_num     = -1

        # Timeout động theo ExposureTime (tối thiểu 80ms)
        self._sw_trigger_timeout_ms = self._calc_timeout_ms(exposure_time)

    def _calc_timeout_ms(self, exposure_us):
        """Tính timeout GetImageBuffer theo ExposureTime (µs), tối thiểu 80ms."""
        if exposure_us and exposure_us > 0:
            return max(80, int(exposure_us / 1000) + 65)
        return 80

    # ─────────────────────────────────────────────
    # MỞ THIẾT BỊ
    # ─────────────────────────────────────────────
    def Open_device(self):
        if not self.b_open_device:
            if self.n_connect_num < 0:
                return MV_E_CALLORDER

            nConnectionNum = int(self.n_connect_num)
            stDeviceList = cast(
                self.st_device_list.pDeviceInfo[nConnectionNum],
                POINTER(MV_CC_DEVICE_INFO)
            ).contents

            self.obj_cam = MvCamera()
            ret = self.obj_cam.MV_CC_CreateHandle(stDeviceList)
            if ret != 0:
                self.obj_cam.MV_CC_DestroyHandle()
                return ret

            ret = self.obj_cam.MV_CC_OpenDevice()
            if ret != 0:
                return ret

            self.b_open_device   = True
            self.b_thread_closed = False
            self._tlayer_type    = stDeviceList.nTLayerType

            # Tối ưu tầng truyền tải theo loại giao tiếp (GigE / USB 3.0)
            if stDeviceList.nTLayerType == MV_GIGE_DEVICE:
                nPacketSize = self.obj_cam.MV_CC_GetOptimalPacketSize()
                if int(nPacketSize) > 0:
                    ret = self.obj_cam.MV_CC_SetIntValue("GevSCPSPacketSize", nPacketSize)
                    if ret != 0:
                        print("warning: set packet size fail! ret[0x%x]" % ret)
                else:
                    print("warning: get packet size fail! ret[0x%x]" % nPacketSize)
            elif stDeviceList.nTLayerType == MV_USB_DEVICE:
                self._usb_bcd = int(stDeviceList.SpecialInfo.stUsb3VInfo.nbcdUSB)
                if self._usb_bcd < 0x0300:
                    print(f"[Camera WARNING] Camera đang chạy ở USB 2.0 (bcdUSB=0x{self._usb_bcd:04x})!")
                self.obj_cam.MV_USB_SetTransferSize(1024 * 1024)
                self.obj_cam.MV_USB_SetTransferWays(8)

            # Khởi tạo an toàn ở TriggerMode = OFF (chờ UserSetLoad / enable_software_trigger)
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
            if ret != 0:
                print("set trigger mode fail! ret[0x%x]" % ret)
            self._is_trigger_mode = False
            self._use_software_trigger = False

            return MV_OK

    # ─────────────────────────────────────────────
    # TỐI ƯU TỐC ĐỘ & CẤU HÌNH SOFTWARE TRIGGER
    # ─────────────────────────────────────────────
    def _optimize_acquisition_speed(self):
        """Gỡ giới hạn FPS/TriggerDelay/ThroughputLimit và bật TriggerCache chống rớt shot sát nhau."""
        self.obj_cam.MV_CC_SetBoolValue("AcquisitionFrameRateEnable", False)
        self.obj_cam.MV_CC_SetFloatValue("TriggerDelay", 0.0)
        self.obj_cam.MV_CC_SetBoolValue("TriggerCacheEnable", True)

        ret_lim = self.obj_cam.MV_CC_SetEnumValue("DeviceLinkThroughputLimitMode", 0)
        if ret_lim != 0:
            st_lim = MVCC_INTVALUE()
            memset(byref(st_lim), 0, sizeof(st_lim))
            if self.obj_cam.MV_CC_GetIntValue("DeviceLinkThroughputLimit", st_lim) == 0 and st_lim.nMax > 0:
                self.obj_cam.MV_CC_SetIntValue("DeviceLinkThroughputLimit", st_lim.nMax)

    def _update_and_log_trigger_diagnostics(self):
        """Cập nhật timeout theo ExposureTime thực tế và in thông số chẩn đoán."""
        st_exp = MVCC_FLOATVALUE()
        memset(byref(st_exp), 0, sizeof(st_exp))
        exp_us = st_exp.fCurValue if self.obj_cam.MV_CC_GetFloatValue("ExposureTime", st_exp) == 0 else None
        if exp_us and exp_us > 0:
            self.exposure_time = exp_us
            self._sw_trigger_timeout_ms = self._calc_timeout_ms(exp_us)

        st_tc = c_bool(False)
        tc_val = st_tc.value if self.obj_cam.MV_CC_GetBoolValue("TriggerCacheEnable", st_tc) == 0 else None

        st_fps = MVCC_FLOATVALUE()
        memset(byref(st_fps), 0, sizeof(st_fps))
        res_fps = st_fps.fCurValue if (
            self.obj_cam.MV_CC_GetFloatValue("ResultingFrameRate", st_fps) == 0
            or self.obj_cam.MV_CC_GetFloatValue("AcquisitionResultingFrameRate", st_fps) == 0
        ) else -1.0

        usb_str = f"0x{self._usb_bcd:04x}" if self._usb_bcd is not None else "N/A"
        exp_ms = exp_us / 1000.0 if exp_us is not None else -1.0
        print(
            f"[Camera] Software Trigger enabled (USB={usb_str}, Exposure={exp_ms:.2f}ms, "
            f"ResultingFPS={res_fps:.1f}, TriggerCache={tc_val}, timeout={self._sw_trigger_timeout_ms}ms)"
        )

    def enable_software_trigger(self):
        """
        Bật Software Trigger (TriggerMode=ON, TriggerSource=Software) cho chế độ Auto.
        Nếu UserSet đang cấu hình Hardware Trigger thì giữ nguyên không ghi đè.
        """
        if not self.b_open_device:
            return MV_E_CALLORDER

        # Bảo toàn Hardware Trigger nếu UserSet đã cấu hình sẵn
        st_mode = MVCC_ENUMVALUE()
        st_src = MVCC_ENUMVALUE()
        memset(byref(st_mode), 0, sizeof(st_mode))
        memset(byref(st_src), 0, sizeof(st_src))
        ret_m = self.obj_cam.MV_CC_GetEnumValue("TriggerMode", st_mode)
        ret_s = self.obj_cam.MV_CC_GetEnumValue("TriggerSource", st_src)
        if ret_m == 0 and ret_s == 0:
            if st_mode.nCurValue == MV_TRIGGER_MODE_ON and st_src.nCurValue != MV_TRIGGER_SOURCE_SOFTWARE:
                self._is_trigger_mode = True
                self._use_software_trigger = False
                print("[Camera] Giữ nguyên Hardware Trigger từ UserSet (TriggerSource=%d)" % st_src.nCurValue)
                return MV_OK

        self._optimize_acquisition_speed()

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

        self._is_trigger_mode = True
        self._use_software_trigger = True
        self._last_frame_num = -1
        self._update_and_log_trigger_diagnostics()
        return MV_OK

    def configure_software_trigger(self):
        """Alias cho enable_software_trigger() để tương thích với core_plus_auto_new."""
        return self.enable_software_trigger()

    def Set_trigger_mode(self, is_trigger_mode):
        """Chuyển đổi TriggerMode (Software Trigger / Free-Run) cho chế độ thao tác tay."""
        if not self.b_open_device:
            return MV_E_CALLORDER

        if not is_trigger_mode:
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
            if ret != 0:
                return ret
            self._is_trigger_mode = False
            self._use_software_trigger = False
        else:
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
            if ret != 0:
                return ret
            ret = self.obj_cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)
            if ret != 0:
                return ret
            self._is_trigger_mode = True
            self._use_software_trigger = False  # Manual dùng Trigger_once() riêng

        return MV_OK

    def Trigger_once(self):
        if self.b_open_device:
            return self.obj_cam.MV_CC_SetCommandValue("TriggerSoftware")

    # ─────────────────────────────────────────────
    # FLUSH BUFFER
    # ─────────────────────────────────────────────
    def _flush_image_buffer(self, max_flush=10):
        """Xả sạch frame tồn đọng trong queue SDK."""
        self.obj_cam.MV_CC_ClearImageBuffer()

    def flush_buffer(self, max_flush=10):
        return self._flush_image_buffer(max_flush)

    # ─────────────────────────────────────────────
    # LẤY ẢNH  ← CRITICAL PATH (CƠ CHẾ CAMOPERATION_CLASS.PY)
    # ─────────────────────────────────────────────
    def grab_frame(self, timeout=200, clear_buffer=False):
        """
        Lấy 1 frame RGB theo đúng cơ chế hiện hành:
          - Software Trigger: gửi TriggerSoftware → GetImageBuffer(eff_timeout) → zero-copy convert
          - Hardware Trigger: đợi GetImageBuffer(timeout) (không xả frame phần cứng)
          - Free-Run        : xả buffer cũ (nếu clear_buffer=True) → GetImageBuffer(timeout)
        Trả về: (ret_code, numpy_rgb_array | None)
        """
        with self.buf_lock:
            t0 = time.perf_counter()

            if self._use_software_trigger:
                ret_trig = self.obj_cam.MV_CC_SetCommandValue("TriggerSoftware")
                if ret_trig != 0:
                    print("TriggerSoftware fail! ret[0x%x]" % ret_trig)
                    self.obj_cam.MV_CC_ClearImageBuffer()
                    return ret_trig, None
            elif clear_buffer and not self._is_trigger_mode:
                self.obj_cam.MV_CC_ClearImageBuffer()

            t_trig = time.perf_counter()
            eff_timeout = self._sw_trigger_timeout_ms if self._use_software_trigger else timeout
            memset(byref(self.stOutFrame), 0, sizeof(MV_FRAME_OUT))
            ret = self.obj_cam.MV_CC_GetImageBuffer(self.stOutFrame, eff_timeout)
            t_wait = time.perf_counter()

            if ret != 0 or not self.stOutFrame.pBufAddr:
                print(
                    f"[grab_frame fail] ret=0x{ret:x} "
                    f"wait={(t_wait - t_trig)*1000:.1f}ms (timeout={eff_timeout}ms)"
                )
                if self._use_software_trigger:
                    self.obj_cam.MV_CC_ClearImageBuffer()
                return ret, None

            try:
                pixel_type = self.stOutFrame.stFrameInfo.enPixelType
                numArray = self._convert_frame(self.stOutFrame)
                if numArray is None:
                    return -1, None
            finally:
                self.obj_cam.MV_CC_FreeImageBuffer(self.stOutFrame)

            t_cvt = time.perf_counter()
            total_ms = (t_cvt - t0) * 1000.0
            if total_ms > 50.0:
                print(
                    f"[grab_frame slow] total={total_ms:.1f}ms "
                    f"(trig={(t_trig - t0)*1000:.1f}ms, wait={(t_wait - t_trig)*1000:.1f}ms, "
                    f"cvt={(t_cvt - t_wait)*1000:.1f}ms, fmt={hex(pixel_type)}, "
                    f"sw_trig={self._use_software_trigger})"
                )
            return 0, numArray

    def Trigger_Camera_Software(self, max_retries=3, retry_delay=0.005):
        """
        Wrapper tương thích core_plus_auto_new.py — gọi trực tiếp grab_frame() với retry ngắn.
        Trả về: numpy_rgb_array | None
        """
        for attempt in range(max_retries):
            try:
                ret, img = self.grab_frame(timeout=self._sw_trigger_timeout_ms, clear_buffer=True)
                if ret == 0 and img is not None:
                    return img
                if attempt + 1 < max_retries and retry_delay > 0:
                    time.sleep(retry_delay)
            except Exception as e:
                print(f"Trigger Error (attempt {attempt + 1}/{max_retries}): {e}")
        print("Trigger thất bại sau %d lần thử" % max_retries)
        return None

    # ─────────────────────────────────────────────
    # CONVERT PIXEL FORMAT → NUMPY ARRAY (RGB, ZERO-COPY)
    # ─────────────────────────────────────────────
    def _convert_frame(self, stOutFrame):
        """Chuyển đổi MV_FRAME_OUT sang numpy array RGB (zero-copy view trước khi FreeImageBuffer)."""
        frame_info = stOutFrame.stFrameInfo
        pixel_type = frame_info.enPixelType
        nWidth = frame_info.nWidth
        nHeight = frame_info.nHeight

        cvt_code = self._BAYER8_TO_RGB.get(pixel_type)
        if cvt_code is not None:
            raw_img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth))
            return cv2.cvtColor(raw_img, cvt_code)

        if pixel_type in (PixelType_Gvsp_RGB8_Packed, PixelType_Gvsp_BGR8_Packed):
            img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth, 3))
            if pixel_type == PixelType_Gvsp_BGR8_Packed:
                return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            return img.copy()

        # Fallback cho Bayer 10/12-bit, YUV422, v.v. qua Hikvision SDK
        n_convert_size = nWidth * nHeight * 3
        dst_buff = (c_ubyte * n_convert_size)()
        convertParam = MV_CC_PIXEL_CONVERT_PARAM()
        memset(byref(convertParam), 0, sizeof(convertParam))
        convertParam.nWidth = nWidth
        convertParam.nHeight = nHeight
        convertParam.pSrcData = cast(stOutFrame.pBufAddr, POINTER(c_ubyte))
        convertParam.nSrcDataLen = frame_info.nFrameLen
        convertParam.enSrcPixelType = pixel_type
        convertParam.enDstPixelType = PixelType_Gvsp_RGB8_Packed
        convertParam.pDstBuffer = dst_buff
        convertParam.nDstBufferSize = n_convert_size

        ret = self.obj_cam.MV_CC_ConvertPixelType(convertParam)
        if ret != 0:
            print(f"Convert pixel fail! pixel_type={hex(pixel_type)}, ret[0x{ret:x}]")
            return None

        return np.frombuffer(dst_buff, dtype=np.uint8, count=n_convert_size).reshape((nHeight, nWidth, 3)).copy()

    # ─────────────────────────────────────────────
    # START / STOP GRABBING
    # ─────────────────────────────────────────────
    def grabbing(self):
        # Software Trigger dùng OneByOne + 4 node; Free-Run dùng LatestImagesOnly
        self.obj_cam.MV_CC_SetImageNodeNum(4)
        strat = MV_GrabStrategy_OneByOne if self._use_software_trigger else MV_GrabStrategy_LatestImagesOnly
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
        ret = self.obj_cam.MV_CC_StopGrabbing()
        if ret != 0:
            print("Stop grabbing fail! ret[0x%x]" % ret)
            return ret
        self.b_start_grabbing = False
        return MV_OK

    # ─────────────────────────────────────────────
    # PIXEL FORMAT HELPER
    # ─────────────────────────────────────────────
    def IsImageColor(self, enPixelType):
        mono_formats = [
            PixelType_Gvsp_Mono8,
            PixelType_Gvsp_Mono10,
            PixelType_Gvsp_Mono12,
        ]
        return 'mono' if enPixelType in mono_formats else 'color'

    # ─────────────────────────────────────────────
    # LOAD USER SET PARAMS
    # ─────────────────────────────────────────────
    def load_params_user_selector(self, user_set_index=0):
        print(f'[-] Loading UserSet{user_set_index} from MVS...')
        if not self.b_open_device:
            return -1

        ret = self.obj_cam.MV_CC_SetEnumValue("UserSetSelector", user_set_index)
        if ret != 0:
            print(f"=> Failed to select user set {user_set_index}, error: {ret}")
            return ret

        ret = self.obj_cam.MV_CC_SetCommandValue("UserSetLoad")
        if ret != 0:
            print(f"=> Failed to load user set {user_set_index}, error: {ret}")
            return ret

        print(f"[-] Load UserSet{user_set_index} from MVS Successfully!")
        return self.Get_all_parameter()

    # ─────────────────────────────────────────────
    # ĐỌC TẤT CẢ PARAMS TỪ CAMERA
    # ─────────────────────────────────────────────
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

        bool_params = ["GammaEnable"]
        for name in bool_params:
            stVal = c_bool(False)
            ret = self.obj_cam.MV_CC_GetBoolValue(name, stVal)
            self.camera_params[name] = stVal.value if ret == 0 else None

        enum_params = [
            "BalanceWhiteAuto", "PixelFormat", "AcquisitionMode", "TriggerMode",
            "TriggerSource", "ExposureAuto", "GainAuto", "BinningSelector", "TestPattern"
        ]
        for name in enum_params:
            stVal = MVCC_ENUMVALUE()
            memset(byref(stVal), 0, sizeof(MVCC_ENUMVALUE))
            ret = self.obj_cam.MV_CC_GetEnumValue(name, stVal)
            self.camera_params[name] = stVal.nCurValue if ret == 0 else None

        int_params = [
            "BinningHorizontal", "BinningVertical", "OffsetX", "OffsetY",
            "WidthMax", "HeightMax", "Width", "Height", "BalanceRatio"
        ]
        for name in int_params:
            stVal = MVCC_INTVALUE()
            memset(byref(stVal), 0, sizeof(MVCC_INTVALUE))
            ret = self.obj_cam.MV_CC_GetIntValue(name, stVal)
            self.camera_params[name] = stVal.nCurValue if ret == 0 else None

        if self.camera_params.get("TriggerMode") is not None:
            self._is_trigger_mode = (self.camera_params["TriggerMode"] == MV_TRIGGER_MODE_ON)

        exposure_us = self.camera_params.get("ExposureTime")
        if exposure_us and exposure_us > 0:
            self.exposure_time = exposure_us
            self._sw_trigger_timeout_ms = self._calc_timeout_ms(exposure_us)

        return MV_OK

    # ─────────────────────────────────────────────
    # ĐÓNG THIẾT BỊ
    # ─────────────────────────────────────────────
    def Close_device(self):
        if self.b_open_device:
            if self.b_thread_closed:
                Stop_thread(self.h_thread_handle)
                self.b_thread_closed = False
            ret = self.obj_cam.MV_CC_CloseDevice()
            if ret != 0:
                return ret

        self.obj_cam.MV_CC_DestroyHandle()
        self.b_open_device    = False
        self.b_start_grabbing = False
        self.b_exit           = True
        print("close device successfully!")
        return MV_OK
