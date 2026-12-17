import sys,os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot, QThread, QMetaObject, Qt, Q_ARG
from core.MvCameraControl_class import *
from core.MvErrorDefine_const import *
from core.CameraParams_header import *
# [BACKUP - MÃ CŨ]
# from core.core_plus_auto import Initial_Device_Auto
# from core.CamOperation_class import *
# [MÃ MỚI - ĐANG SỬ DỤNG (HỢP NHẤT AUTO + MANUAL)]
from core.core_plus_auto_all_new import Initial_Device_Auto
from core.CamOperation_class_all_new import *
import ctypes

class Layer_Initial_Device_Auto(Initial_Device_Auto, QObject):
    def __init__(self, serial, port):
        super().__init__(serial, port)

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
           
    def set_user_selector_class(self,user_index=None):
        print('-----------------------------------------------------')
        return self.set_user_selector(user_index=user_index)

    def is_connected_class(self):
        try:
            op = getattr(self, 'obj_cam_operation', None)
            if op is not None:
                # obj_cam là đối tượng MvCamera thực tế trong CameraOperation
                cam = getattr(op, 'obj_cam', None) or getattr(op, 'cam', None)
                if cam is not None and getattr(cam, 'handle', None) is not None:
                    if hasattr(cam, 'MV_CC_IsDeviceConnected'):
                        return bool(cam.MV_CC_IsDeviceConnected())
                if getattr(op, 'b_open_device', False):
                    return True
            cam = getattr(self, 'cam', None)
            if cam is not None and getattr(cam, 'handle', None) is not None:
                if hasattr(cam, 'MV_CC_IsDeviceConnected'):
                    return bool(cam.MV_CC_IsDeviceConnected())
        except Exception:
            return False
        return False
