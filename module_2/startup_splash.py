# -*- coding: utf-8 -*-
"""
Module: startup_splash.py
Chức năng: Màn hình tiến trình khởi động (StartupSplashWindow) được hợp nhất hoàn toàn
với giao diện chuẩn của AppProgressBar (app_utils/progress_bar.py).
- Chỉ hiển thị DUY NHẤT 1 thanh tiến trình xuyên suốt toàn bộ quá trình khởi động
  (kể cả khi init_Pyuic5 / open_pyuic6 gọi AppProgressBar bên trong).
- Giữ trọn vẹn tone màu sáng dịu nhẹ, tối giản và API tương thích ngược 100% với module_2/run.py.
"""

from app_logger.app_logger import get_logger
from app_utils.progress_bar import AppProgressBar

_log = get_logger('module_2.startup_splash')


class StartupSplashWindow(AppProgressBar):
    """
    Wrapper hợp nhất của màn hình khởi động sử dụng trực tiếp giao diện AppProgressBar.
    """

    def __init__(self, parent=None):
        super().__init__(
            title="AI Vision Pro Inspector",
            message="Đang khởi tạo hệ thống kiểm tra...",
            maximum=100,
            parent=parent,
            subtitle="Đang chuẩn bị các mô-đun cốt lõi...",
            is_startup=True,
            modal=False
        )

    def update_status(self, message: str, detail: str = "", progress: int = -1):
        super().update_status(message=message, detail=detail, progress=progress)
        _log.info("[SplashProgress %s%%] %s | %s", self.current_value(), message, detail)
