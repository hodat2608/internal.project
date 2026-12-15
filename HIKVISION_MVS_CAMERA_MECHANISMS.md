# Hướng Dẫn Kỹ Thuật Tối Ưu Driver Camera Hikvision MVS (Auto Capture, Trigger, USB 3.0, Buffer, Timeout & Zero-Copy Convert)

> **Phạm vi tài liệu:** Tài liệu tổng quát, độc lập với bài toán cơ khí/ứng dụng cụ thể. Tập trung vào **6 cơ chế cốt lõi ở tầng Camera Driver (Hikvision MVS SDK + Python/OpenCV)** để đảm bảo chụp đúng thời điểm, không trễ frame cũ, không rớt trigger khi kích liên tiếp, đạt tốc độ phần cứng tối đa và chuyển đổi buffer nhanh (zero-copy) mà **không làm thay đổi hệ màu đang hoạt động đúng của dự án đích**.

---

## 1. Chế độ chụp Auto (Free-Run vs Software Trigger vs Hardware Trigger)

### 1.1. So sánh cơ chế

| Tiêu chí | Free-Run (`TriggerMode = OFF`) | Software Trigger (`TriggerMode = ON`, `TriggerSource = Software`) | Hardware Trigger (`TriggerMode = ON`, `TriggerSource = Line0/1/...`) |
|---|---|---|---|
| **Thời điểm phơi sáng** | Camera tự chụp liên tục theo chu kỳ FPS, không đồng bộ với lệnh gọi | Phơi sáng **ngay lập tức** tại thời điểm gọi `TriggerSoftware` | Phơi sáng theo xung điện trực tiếp từ PLC/cảm biến |
| **Rủi ro frame cũ (stale frame)** | **Cao** — buffer luôn tích tụ frame chụp từ trước khi đèn/vật ổn định | **Bằng 0** — mỗi lệnh `TriggerSoftware` sinh ra đúng 1 frame | **Bằng 0** — mỗi xung phần cứng sinh ra đúng 1 frame |
| **Hiệu lực của delay ổn định đèn (`time.sleep`)** | Kém (nếu không xả buffer đúng cách, `GetImageBuffer` vẫn lấy frame trước lúc ngủ) | **Tuyệt đối** — gửi `TriggerSoftware` sau khi đèn/cơ cấu đã ổn định | Do PLC định thời giữa tín hiệu đèn và xung kích camera |
| **Độ trễ lấy ảnh (`grab latency`)** | Nếu xả buffer trước khi lấy: phải đợi thêm `1–2 × (1/FPS)` | `~ExposureTime + Readout + Transfer + Convert` (không phải chờ chu kỳ FPS) | Tương đương Software Trigger |

### 1.2. Nguyên tắc thiết kế cho chế độ Auto

1. **Ưu tiên Software Trigger cho chế độ Auto** nếu camera vốn đang cấu hình Free-Run (`TriggerMode = OFF`) hoặc Software Trigger trong `UserSet`.
2. **Không ghi đè Hardware Trigger:** Trước khi bật Software Trigger, đọc `TriggerMode` và `TriggerSource` hiện tại từ camera (sau khi `UserSetLoad`). Nếu `TriggerMode == MV_TRIGGER_MODE_ON` và `TriggerSource != MV_TRIGGER_SOURCE_SOFTWARE` → giữ nguyên cấu hình Hardware Trigger của người dùng.
3. **Tách biệt với chế độ Manual / Calibration:** Chỉ tự động bật Software Trigger ở luồng khởi tạo **Auto** (không thay đổi hành vi của màn hình thao tác tay).
4. **Bắt buộc cấu hình lại sau `UserSetLoad`:** Lệnh `MV_CC_SetCommandValue("UserSetLoad")` sẽ khôi phục toàn bộ thanh ghi lưu trong `UserSet` (có thể đưa `TriggerMode` về `OFF` hoặc bật lại giới hạn FPS/băng thông). Do đó hàm cấu hình Software Trigger + tối ưu tốc độ **phải được gọi lại ngay sau mỗi lần `UserSetLoad`**.
5. **Trình tự bật Software Trigger chuẩn:**
   - Chú ý: Camera phải ở trạng thái chưa `StartGrabbing` (hoặc đã `StopGrabbing`) khi thay đổi các tham số liên quan đến cấu trúc stream/trigger.
   - Trình tự chuẩn: `TriggerMode = OFF` → `TriggerSource = MV_TRIGGER_SOURCE_SOFTWARE (7)` → `TriggerMode = ON`.

```python
def enable_software_trigger(self):
    if not self.b_open_device:
        return MV_E_CALLORDER

    # 1. Bảo toàn Hardware Trigger nếu UserSet đã cấu hình sẵn
    st_mode, st_src = MVCC_ENUMVALUE(), MVCC_ENUMVALUE()
    memset(byref(st_mode), 0, sizeof(st_mode))
    memset(byref(st_src), 0, sizeof(st_src))
    if (self.obj_cam.MV_CC_GetEnumValue("TriggerMode", st_mode) == 0 and
            self.obj_cam.MV_CC_GetEnumValue("TriggerSource", st_src) == 0):
        if st_mode.nCurValue == MV_TRIGGER_MODE_ON and st_src.nCurValue != MV_TRIGGER_SOURCE_SOFTWARE:
            self._is_trigger_mode = True
            self._use_software_trigger = False
            return MV_OK

    # 2. Gỡ các giới hạn tốc độ & bật TriggerCache (xem Mục 2)
    self._optimize_acquisition_speed()

    # 3. Cấu hình Software Trigger
    ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
    if ret != 0: return ret
    ret = self.obj_cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)
    if ret != 0: return ret
    ret = self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)
    if ret != 0: return ret

    self._is_trigger_mode = True
    self._use_software_trigger = True
    return MV_OK
```

---

## 2. Chống rớt trigger liên tiếp

### 2.1. Hiện tượng & nguyên nhân ở tầng phần cứng/firmware camera

Khi gửi các lệnh `TriggerSoftware` cách nhau khoảng thời gian ngắn (ví dụ 20–80 ms), lệnh đầu thành công rất nhanh (~20–25 ms), nhưng lệnh tiếp theo bị **camera im lặng bỏ qua**, khiến `MV_CC_GetImageBuffer()` chờ đến hết timeout (`MV_E_NODATA = 0x80000007`).

Nguyên nhân đến từ 4 tham số nội bộ của camera Hikvision (thường bị bật mặc định hoặc bị lưu nhầm trong `UserSet`):

1. **`TriggerCacheEnable = False` (nguyên nhân phổ biến nhất):**
   - Khi `False`: nếu một lệnh `TriggerSoftware` tới sớm hơn thời điểm cảm biến/đường truyền vừa kết thúc hoàn toàn chu kỳ khung trước (dù chỉ sớm vài ms), camera **hủy bỏ luôn lệnh trigger đó**.
   - Khi **`True`**: camera lưu lệnh trigger vào hàng đợi cache nội bộ (1 slot) và **tự động khởi chạy phơi sáng ngay khi cảm biến rảnh**, loại bỏ hoàn toàn hiện tượng mất trigger sát nhau.
2. **`DeviceLinkThroughputLimitMode = On` / `DeviceLinkThroughputLimit` thấp:**
   - Giới hạn băng thông xuất ảnh từ camera xuống PC (ví dụ 50 MB/s trên camera 5 MP sẽ kéo dài chu kỳ bận của đường truyền lên ~100 ms, khiến mọi trigger đến trong cửa sổ 100 ms đều bị từ chối hoặc bị trễ).
3. **`AcquisitionFrameRateEnable = True` với `AcquisitionFrameRate` thấp:**
   - Trên nhiều dòng camera Hikvision, ngay cả ở chế độ Trigger, bật giới hạn FPS vẫn có thể kìm khoảng cách tối thiểu giữa 2 lần kích.
4. **`TriggerDelay > 0`:**
   - Độ trễ cộng thẳng vào mọi phát trigger (đơn vị µs).

### 2.2. Cách cấu hình chuẩn

Gọi ngay trong hàm tối ưu tốc độ (lúc `Open_device` và sau mỗi `UserSetLoad`):

```python
def _optimize_acquisition_speed(self):
    # 1. Tắt giới hạn FPS
    self.obj_cam.MV_CC_SetBoolValue("AcquisitionFrameRateEnable", False)

    # 2. Xóa độ trễ trigger
    self.obj_cam.MV_CC_SetFloatValue("TriggerDelay", 0.0)

    # 3. Bật TriggerCache để không rớt trigger khi kích liên tiếp ở khoảng nghỉ ngắn
    self.obj_cam.MV_CC_SetBoolValue("TriggerCacheEnable", True)

    # 4. Tắt giới hạn băng thông; nếu model camera không cho tắt mode thì đẩy lên giá trị tối đa (nMax)
    ret_lim = self.obj_cam.MV_CC_SetEnumValue("DeviceLinkThroughputLimitMode", 0)
    if ret_lim != 0:
        st_lim = MVCC_INTVALUE()
        memset(byref(st_lim), 0, sizeof(st_lim))
        if self.obj_cam.MV_CC_GetIntValue("DeviceLinkThroughputLimit", st_lim) == 0 and st_lim.nMax > 0:
            self.obj_cam.MV_CC_SetIntValue("DeviceLinkThroughputLimit", st_lim.nMax)
```

> **Lưu ý:** Một số dòng camera không hỗ trợ đủ cả 4 node trên; lệnh `Set*` trả về lỗi không làm hỏng luồng chạy — có thể đọc lại `TriggerCacheEnable`, `ResultingFrameRate`, `DeviceLinkThroughputLimit` để log kiểm chứng thực tế.

---

## 3. Tối ưu truyền tải USB 3.0 (và đối chiếu GigE / băng thông)

### 3.1. Tham số SDK tầng truyền tải

Trong khi camera GigE cần tối ưu gói mạng bằng `MV_CC_GetOptimalPacketSize()` → `GevSCPSPacketSize`, camera USB 3.0 (`MV_USB_DEVICE`) cần tối ưu **Transfer Size** và **Transfer Ways** trước khi `MV_CC_StartGrabbing()`:

```python
if stDeviceList.nTLayerType == MV_GIGE_DEVICE:
    nPacketSize = self.obj_cam.MV_CC_GetOptimalPacketSize()
    if int(nPacketSize) > 0:
        self.obj_cam.MV_CC_SetIntValue("GevSCPSPacketSize", nPacketSize)

elif stDeviceList.nTLayerType == MV_USB_DEVICE:
    # Kiểm tra chuẩn USB thực tế mà hệ điều hành đang đàm phán với camera
    self._usb_bcd = int(stDeviceList.SpecialInfo.stUsb3VInfo.nbcdUSB)
    if self._usb_bcd < 0x0300:
        print(f"[Camera WARNING] Camera đang chạy ở USB 2.0 (bcdUSB=0x{self._usb_bcd:04x})!")

    # Tăng kích thước khối truyền USB3 (1 MB) và số luồng truyền bất đồng bộ (8)
    self.obj_cam.MV_USB_SetTransferSize(1024 * 1024)
    self.obj_cam.MV_USB_SetTransferWays(8)
```

### 3.2. Kiểm tra nghẽn vật lý USB 2.0 vs USB 3.0 & tối ưu dữ liệu truyền

- **Phát hiện cắm nhầm cổng/cáp/hub USB 2.0 qua `nbcdUSB`:**
  - `0x0300` / `0x0310` / `0x0320`: **USB 3.0 SuperSpeed** (~350–400 MB/s → truyền ảnh 5 MP 8-bit ~5 MB chỉ mất **~13–17 ms**).
  - `0x0200` / `0x0210`: **USB 2.0 High-Speed** (giới hạn thực ~45–46 MB/s → truyền ảnh 5 MP 8-bit bị trần vật lý **~105–110 ms/frame**, không thể khắc phục bằng phần mềm).
- **Chọn đúng `PixelFormat` trên camera:**
  - Nên dùng **`BayerRG8` / `BayerGR8` / `Mono8` (1 byte/pixel)** thay vì `RGB8_Packed` / `BGR8_Packed` (3 bytes/pixel — nặng gấp **3 lần** băng thông USB) hoặc `Bayer10/12` (1.5–2 bytes/pixel + phải convert nặng hơn).
- **Giảm lượng dữ liệu truyền nếu ứng dụng cho phép:**
  - Cắt **ROI** (`Width`, `Height`, `OffsetX`, `OffsetY`) hoặc bật **Binning 2×2** trực tiếp trên cảm biến giúp giảm băng thông truyền tải và thời gian đọc cảm biến theo tỷ lệ diện tích.
- **Lưu ý về `ExposureTime`:**
  - Thời gian `wait` tối thiểu của 1 frame luôn lớn hơn hoặc bằng `ExposureTime + Readout/Transfer`. Nếu cần giảm tổng latency nhưng `ExposureTime` đang cao (ví dụ > 20 ms), cần giảm `ExposureTime` và bù sáng bằng `Gain` hoặc cường độ đèn.

---

## 4. `GrabStrategy` & Quản lý Buffer SDK

### 4.1. Chọn `GrabStrategy` theo chế độ hoạt động

MVS SDK cung cấp các chiến lược hàng đợi (`MV_CC_SetGrabStrategy`, **phải gọi trước `MV_CC_StartGrabbing()`**):

| Chế độ chụp | `GrabStrategy` khuyến nghị | `MV_CC_SetImageNodeNum` | Lý do |
|---|---|---|---|
| **Software / Hardware Trigger** | **`MV_GrabStrategy_OneByOne`** | `4` (tối thiểu 2–4) | Mỗi phát trigger tạo đúng 1 frame; `OneByOne` đảm bảo nhận đủ theo thứ tự FIFO không bị ghi đè/rớt frame khi CPU bận nhẹ |
| **Free-Run (Continuous)** | **`MV_GrabStrategy_LatestImagesOnly`** | `2–4` | SDK luôn giữ frame **mới nhất** và tự động loại bỏ các frame cũ tích tụ, tránh hiệu ứng hàng đợi FIFO cũ |

### 4.2. Nguyên tắc dùng `MV_CC_ClearImageBuffer()`

- **Lúc khởi động (`StartGrabbing`) & sau khi cấu hình lại (`configure_software_trigger`):** Nên gọi `MV_CC_ClearImageBuffer()` 1 lần để đảm bảo hàng đợi bắt đầu hoàn toàn sạch.
- **Trên đường nóng (Hot Path) của Software Trigger (`attempt == 0`):**
  - **KHÔNG** gọi `MV_CC_ClearImageBuffer()` trước mỗi lần gửi `TriggerSoftware`. Lý do: hàng đợi đã rỗng sau khi tiêu thụ frame trước; gọi `ClearImageBuffer()` liên tục tạo overhead khóa stream nội bộ trong SDK.
  - **CHỈ** gọi `MV_CC_ClearImageBuffer()` khi xảy ra lỗi/timeout (`ret != 0`) hoặc ở lần retry (`attempt > 0`) để dọn sạch trạng thái bất thường.
- **Trên đường nóng của Free-Run (nếu buộc phải dùng Free-Run để chụp theo sự kiện):**
  - Cần gọi `MV_CC_ClearImageBuffer()` ngay sau khi chờ đèn ổn định để loại bỏ frame chụp trước thời điểm đổi đèn — nhưng chấp nhận đánh đổi phải chờ thêm `1–2` chu kỳ frame Free-Run. Vì vậy ở chế độ Auto nên dùng **Software Trigger** thay vì Free-Run + `ClearImageBuffer`.

### 4.3. Quản lý vòng đời buffer & Lock

1. **Luôn bọc `MV_CC_FreeImageBuffer(stOutFrame)` trong `try ... finally`:** Nếu quên trả buffer khi lỗi convert/exception xảy ra, các node buffer của SDK (ví dụ 4 node) sẽ cạn kiệt và camera ngừng trả ảnh hoàn toàn (`MV_E_NODATA`).
2. **Giữ `self.buf_lock` xuyên suốt cụm thao tác `[TriggerSoftware → GetImageBuffer → Convert → FreeImageBuffer]`:** Ngăn 2 thread gọi chồng lệnh trigger lên cùng 1 camera hoặc dùng chung biến `self.stOutFrame` gây ghi đè con trỏ bộ nhớ.
3. **Tái sử dụng struct `self._st_out_frame = MV_FRAME_OUT()`:** Cấp phát 1 lần trong `__init__` và `memset` về 0 trước mỗi lần gọi `GetImageBuffer` để giảm chi phí cấp phát đối tượng ctypes.

```python
def grabbing(self):
    self.obj_cam.MV_CC_SetImageNodeNum(4)
    strat = MV_GrabStrategy_OneByOne if self._use_software_trigger else MV_GrabStrategy_LatestImagesOnly
    self.obj_cam.MV_CC_SetGrabStrategy(strat)
    ret = self.obj_cam.MV_CC_StartGrabbing()
    if ret != 0:
        return ret
    self.obj_cam.MV_CC_ClearImageBuffer()
    return MV_OK
```

---

## 5. Cơ chế Timeout & Retry

### 5.1. Tính Timeout động theo `ExposureTime`

- **Sai lầm hay gặp:**
  - Đặt timeout **quá nhỏ** (ví dụ `10–20 ms`) → gây timeout giả liên tục trên ảnh độ phân giải cao (5 MP readout + USB3 mất ~16–20 ms cộng thêm `ExposureTime`).
  - Đặt timeout **quá lớn cố định** (ví dụ `300–5000 ms`) → nếu lỡ rớt 1 gói USB hoặc rớt 1 trigger, hệ thống bị treo cứng suốt `300–5000 ms` trước khi thực hiện retry.
- **Công thức thực nghiệm hiệu quả cho USB 3.0 (đến 5 MP):**
  ```python
  def _calc_timeout_ms(self, exposure_us):
      """Biên an toàn > 3x thời gian thực tế, vẫn phục hồi cực nhanh khi lỗi."""
      if exposure_us and exposure_us > 0:
          return max(80, int(exposure_us / 1000) + 65)
      return 80
  ```
  - Lưu ý: `MV_CC_GetImageBuffer(stOutFrame, timeout_ms)` **trả về ngay lập tức** khi frame tới (không đợi hết `timeout_ms`). `timeout_ms` chỉ là ngưỡng tối đa khi xảy ra sự cố.
  - Cần cập nhật lại `timeout_ms` ngay sau `Get_all_parameter()` / `UserSetLoad` vì mỗi `UserSet` có `ExposureTime` khác nhau.

### 5.2. Chiến lược Retry nhiều tầng

1. **Tầng Driver (nhanh, 2–3 lần thử):**
   - `attempt == 0`: `TriggerSoftware` → `GetImageBuffer(timeout_ms)`.
   - Nếu thất bại (`ret != 0` hoặc `pBufAddr` rỗng): log rõ `ret` hex + `wait_ms`, gọi `MV_CC_ClearImageBuffer()`, chờ rất ngắn (`delay = 0.005s` = 5 ms thay vì 30–50 ms), rồi thực hiện `attempt + 1`.
   - Loại bỏ các vòng `for poll in range(max_poll)` dư thừa (khi đã có timeout ở `GetImageBuffer`, chỉ cần 1 lần gọi mỗi lần `TriggerSoftware`).
2. **Tầng Ứng dụng (Soft Reset khi toàn bộ tầng Driver thất bại):**
   - Nếu sau `max_attempts` vẫn trả về `None`: thực hiện `StopGrabbing()` → ngủ ngắn → `StartGrabbing()` → thử grab lại.
   - Đảm bảo mọi đường thoát (thành công hay thất bại) đều trả tín hiệu an toàn cho PLC/hệ thống điều khiển ngoài.

---

## 6. Tối ưu chuyển đổi Buffer ảnh (Zero-Copy & An toàn bộ nhớ)

> **Lưu ý quan trọng:** Không thay đổi hệ màu (RGB/BGR) hay mã `cv2.COLOR_Bayer*` mà dự án đích đang dùng đúng. Phần này chỉ tập trung tối ưu **tốc độ đọc/chuyển đổi buffer** và **an toàn bộ nhớ SDK**.

### 6.1. Loại bỏ copy thừa bằng Zero-Copy (`np.ctypeslib.as_array`)

- **Cách cũ chậm:**
  - Dùng `MV_CC_ConvertPixelType` + hàm Python cắt từng kênh (`Color_numpy` tạo `np.zeros` và gán 3 slice): **~18–20 ms** cho ảnh 5 MP (`2448×2048`).
  - Cấp phát `(c_ubyte * data_len)()` + `memcpy` 5 MB + `cv2.cvtColor`: **~6.7 ms** cho ảnh 5 MP.
- **Cách tối ưu Zero-Copy (~3.2–3.9 ms cho ảnh 5 MP):**
  - Tạo numpy view trực tiếp trên con trỏ `stOutFrame.pBufAddr` (kiểu `POINTER(c_ubyte)`) rồi truyền thẳng vào `cv2.cvtColor` (dùng nguyên mã chuyển đổi màu hiện có của dự án):
    ```python
    raw_img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth))
    out_img = cv2.cvtColor(raw_img, existing_cvt_code)
    ```
  - **Quy tắc an toàn bộ nhớ với `MV_CC_FreeImageBuffer()`:**
    - Nếu đi qua `cv2.cvtColor(...)`: OpenCV tự cấp phát và trả về mảng numpy mới hoàn toàn độc lập với `pBufAddr` → an toàn khi giải phóng `MV_CC_FreeImageBuffer()` trong khối `finally`.
    - Nếu trả trực tiếp dữ liệu không qua `cv2.cvtColor(...)` (ví dụ `RGB8_Packed` / `BGR8_Packed` / `Mono8` giữ nguyên): **bắt buộc gọi `.copy()`** trước khi `MV_CC_FreeImageBuffer()` giải phóng bộ nhớ SDK, tránh lỗi đọc vùng nhớ đã giải phóng (dangling pointer / ảnh bị ghi đè bởi frame sau).

### 6.2. Xử lý an toàn các định dạng multi-byte (Fallback SDK)

- Không hardcode `data_length = nWidth * nHeight` cho mọi `enPixelType`:
  - Ảnh 8-bit 1 kênh (`Bayer*8`, `Mono8`): `shape = (nHeight, nWidth)` (`1 byte/pixel`).
  - Ảnh 8-bit 3 kênh (`RGB8_Packed`, `BGR8_Packed`): `shape = (nHeight, nWidth, 3)` (`3 bytes/pixel`).
  - Các định dạng khác (`Bayer10/12`, `Bayer10/12_Packed`, `YUV422`, ...): dùng `stOutFrame.stFrameInfo.nFrameLen` để fallback qua `MV_CC_ConvertPixelType(...)` sang định dạng đích mà dự án đang dùng, sau đó `np.frombuffer(dst_buf, ...).reshape(nHeight, nWidth, 3).copy()`.

---

## 7. Telemetry chẩn đoán & Kiểm thử nhanh khi triển khai ở dự án mới

### 7.1. Log cần in lúc khởi tạo & khi frame chậm

1. **Lúc khởi tạo / sau `UserSetLoad`:**
   ```text
   [Camera] Software Trigger enabled (USB=0x0300, Exposure=5.00ms, ResultingFPS=60.0, TriggerCache=True, timeout=80ms)
   ```
   - Kiểm tra nhanh 4 điểm: `USB >= 0x0300`, `TriggerCache=True`, `ResultingFPS` đúng năng lực phần cứng, `Exposure` hợp lý.
2. **Khi tổng thời gian grab vượt ngưỡng (ví dụ `> 40–50 ms`):**
   ```text
   [SW_TRIG slow] total=XX.Xms (trig=A.Ams, wait=B.Bms, cvt=C.Cms, fmt=0x1080008)
   ```
   - `trig` cao (> 5 ms): nghẽn giao tiếp điều khiển USB/GigE hoặc tranh chấp lock.
   - `wait` cao (> `ExposureTime + 25 ms`): kiểm tra USB 2.0, `DeviceLinkThroughputLimit`, `TriggerDelay`, `ExposureTime`, `ADCBitDepth`, hoặc băng thông `PixelFormat`.
   - `cvt` cao (> 10 ms): kiểm tra `fmt` xem có đang rơi vào nhánh fallback `MV_CC_ConvertPixelType` hay chưa dùng zero-copy.
3. **Khi `GetImageBuffer` lỗi:**
   ```text
   [grab_frame fail] ret=0x80000007 wait=80.1ms (timeout=80ms)
   ```
   - `0x80000007` (`MV_E_NODATA`): không nhận được frame trong thời gian timeout → kiểm tra `TriggerCacheEnable`, `GrabStrategy=OneByOne`, nguồn trigger (`TriggerSource`), hoặc có lệnh `StopGrabbing`/`ClearImageBuffer` xen ngang hay không.

### 7.2. Unit Test xác minh (không cần phần cứng camera)

1. **Test cấu hình Software Trigger & bảo toàn Hardware Trigger:**
   - Mock camera có `TriggerMode = OFF` → gọi hàm khởi tạo Auto → kiểm tra đã gọi `AcquisitionFrameRateEnable=False`, `TriggerDelay=0.0`, `TriggerCacheEnable=True`, `DeviceLinkThroughputLimitMode=0`, `TriggerSource=Software`, `TriggerMode=ON`, `GrabStrategy=OneByOne`, và trên hot path gọi đúng trình tự `TriggerSoftware → GetImageBuffer → FreeImageBuffer` (không gọi `ClearImageBuffer`).
   - Mock camera có `TriggerMode = ON`, `TriggerSource = Line0 (0)` → kiểm tra hàm giữ nguyên Hardware Trigger, không ghi đè.
2. **Test an toàn bộ nhớ Zero-Copy:**
   - Sau khi `grab_frame()` / `_convert_frame()` trả về mảng `out_img`, ghi đè toàn bộ buffer gốc bằng `0` (giả lập SDK tái sử dụng buffer sau `MV_CC_FreeImageBuffer`) → xác nhận dữ liệu trong `out_img` không bị thay đổi.
