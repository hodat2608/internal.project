# Tài Liệu Phân Tích Lỗi, Debug & Nâng Cấp Cơ Chế Chụp Ảnh Liên Tục (Hikvision MVS + PLC + YOLOv5)

> **Mục đích tài liệu:** Tổng hợp toàn bộ nguyên nhân gốc rễ, bằng chứng debug thực tế, so sánh chi tiết giữa **Mã Cũ (nguyên bản)** và **Mã Cuối (đã test chạy ổn định, tốc độ ~25 ms/shot)** để làm đặc tả kỹ thuật cho một AI Agent / kỹ sư khác áp dụng sang dự án có kiến trúc tương tự.

---

## 1. Bối cảnh hệ thống & Cơ cấu vận hành

- **Camera:** Hikvision USB 3.0 màu (`HIK VCS-050C-60U-26V`, cảm biến 5 MP `2448 × 2048`, định dạng `BayerGR8 = 0x01080008` / `BayerRG8 = 0x01080009`).
- **PLC:** Keyence / Mitsubishi (giao tiếp TCP socket có lock, các thanh ghi bắt tay: `trigger`, `gate`, `busy`, `ready`, `complete`, `reset`).
- **Chu kỳ cơ khí:** 1 sản phẩm có **6 mặt**, tổng **12 shot/sản phẩm**:
  - Mỗi mặt chụp **2 lần liên tiếp rất sát nhau** (không xoay motor giữa 2 shot cùng mặt):
    - **Shot lẻ (1, 3, 5, 7, 9, 11):** đèn trước TẮT (chỉ đèn nền) → đẩy vào **Model 1** & UI Model 1.
    - **Shot chẵn (2, 4, 6, 8, 10, 12):** đèn trước BẬT (ảnh sáng) → đẩy vào **Model 2** & UI Model 2.
  - Sau Shot 2, 4, 6, 8, 10: motor xoay sang mặt tiếp theo (khoảng nghỉ dài hơn).
  - Sau Shot 12: tổng hợp toàn bộ thanh ghi NG của 12 shot, ghi thanh ghi NG (hoặc `reset`) rồi bật `complete = ON`.
- **Các file chính đã cải tiến trong dự án mẫu:**
  - `module_4/hik_vision/core/CamOperation_class.py` (driver đang được import mặc định bởi `public_layer_class_auto.py`)
  - `module_4/hik_vision/core/CamOperation_class_new.py` (driver Software Trigger thế hệ mới)
  - `module_4/hik_vision/core/core_plus_auto.py` (lớp khởi tạo & gọi `grab_frame` / `enable_software_trigger`)
  - `module_3/main_core.py` (`PLCHandler`: vòng polling trigger, `take_image`, `handle_result_mode_auto`, consumer tuần tự)

---

## 2. Tổng hợp 4 lỗi cốt lõi, bằng chứng Debug & Nguyên nhân gốc rễ

### Lỗi #1: Chụp liên tục bị lệch pha sáng/tối, trùng mặt, ảnh nhảy nhầm Model 1 ↔ Model 2 (và delay `0.02s` vô tác dụng)

- **Triệu chứng:**
  - Chụp từng bước chậm: ảnh sáng/tối đúng mặt, vào đúng Model 1 / Model 2.
  - Chụp liên tục nhanh (PLC kích liên tiếp): ảnh nhảy lộn xộn, cả ảnh tối và sáng cùng rơi vào UI Model 1, hoặc 2 shot liên tiếp giống hệt nhau.
  - Đã thêm `time.sleep(0.02)` trước và sau chụp (`timer = 0.02`, `timer1 = 0.02`) nhưng **hoàn toàn không cải thiện**.
- **Bằng chứng Debug định lượng từ 12 ảnh thực tế (`module_3/image`):**
  - Đo độ sáng vùng phản xạ đèn trước và độ trùng khớp đường viền mặt sản phẩm (silhouette IoU):
    - **Shot 1 (TỐI) & Shot 2 (TỐI):** cùng 1 mặt với **`IoU = 0.9996`, lệch pixel trung bình chỉ `0.69`** (Shot 2 lẽ ra phải SÁNG nhưng lại là frame TỐI cũ của Shot 1).
    - **Shot 3 (TỐI):** vẫn là frame cũ lúc mới bắt đầu xoay (`IoU = 0.9689` với Shot 2).
    - **Shot 4 (TỐI) & Shot 5 (SÁNG):** cùng 1 mặt (`IoU = 0.9742`) → **lệch pha đúng 1 nhịp**: chẵn = TỐI (nhảy vào Model 2), lẻ = SÁNG (nhảy vào Model 1)!
    - **Shot 6 (TỐI) & Shot 7 (SÁNG):** cùng 1 mặt (`IoU = 0.9533`) → tiếp tục lệch 1 nhịp.
    - **Shot 8 (TỐI) & Shot 9 (SÁNG):** cùng 1 mặt (`IoU = 0.9293`) → tiếp tục lệch 1 nhịp.
- **Nguyên nhân gốc rễ:**
  - Driver cũ mở camera ở chế độ **Free-Run (`TriggerMode = OFF`)**, không đặt `GrabStrategy` nên MVS SDK mặc định dùng **`MV_GrabStrategy_OneByOne` (hàng đợi FIFO nhiều frame)** và `grab_frame()` không xả buffer cũ.
  - Trước khi PLC bật đèn sáng, camera Free-Run đã nạp sẵn 2–4 frame TỐI vào hàng đợi FIFO.
  - Khi thêm `time.sleep(0.02)`, trong lúc ngủ camera chỉ tiếp tục đẩy frame vào **đuôi** FIFO, còn `MV_CC_GetImageBuffer()` vẫn rút **frame CŨ NHẤT ở đầu FIFO** → **delay `0.02` không làm mới được ảnh**, khiến chuỗi 12 shot bị trễ pha 1–3 frame so với trạng thái đèn và góc xoay của PLC.

---

### Lỗi #2: Race condition PLC Handshake — Bỏ lỡ xung trigger & nguy cơ kích đúp (Double-Trigger)

- **Bằng chứng Debug từ log thực tế:**
  ```text
  07:55:16 [DEBUG] legion.module_3.main_core: [take_image] Retrieve latency (attempt 1): 112.22ms
  07:55:16 [DEBUG] legion.module_3.main_core: Key built-in-camera-2 đang xử lý, bỏ qua trigger
  07:55:16 [DEBUG] legion.module_3.main_core: Key built-in-camera-2 đang xử lý, bỏ qua trigger
  ```
- **Nguyên nhân gốc rễ (2 lỗi song song trong `main_core.py`):**
  1. **Báo `ready = ON`, `busy = OFF` quá sớm so với thời điểm nhả khóa `_release_key(key)`:**
     - `take_image()` ghi `gate=OFF, busy=OFF, ready=ON` ngay sau khi chụp xong, báo cho PLC rằng PC đã rảnh.
     - Nhưng `handle_result_mode_auto()` vẫn tiếp tục chạy **YOLO inference (`process_image_func`) + vẽ ảnh + lưu file + emit UI** (mất thêm **30–100 ms**) rồi mới tới `finally: self._release_key(key)`.
     - Trong suốt 30–100 ms đó, PLC thấy `ready = ON` liền đổi đèn / xoay mặt và phát `trigger = 1` cho shot tiếp theo → PC chặn ở `_try_acquire_key(key)` và in `bỏ qua trigger` → **mất nhịp hoặc lệch `current_count` giữa PLC và PC**.
  2. **Đọc trigger theo mức (Level-triggered) thay vì bắt cạnh lên (`OFF → ON`):**
     - `PLCWorkerModeAuto1` quét mỗi `1–5 ms`. Nếu PC xử lý xong và nhả `_release_key(key)` khi PLC chưa kịp hạ thanh ghi `trigger` về `0`, vòng polling lập tức đọc lại mức `1` cũ và kích đúp thêm 1 shot → đảo ngược toàn bộ chẵn/lẻ các shot phía sau.
  3. **Tác vụ phụ chặn đường nóng:** `cv2.imwrite` debug chạy đồng bộ trong `take_image` tốn thêm 10–15 ms trước khi nhả `gate/busy/ready`, và không đặt `gate/busy/ready` trong `try ... finally` nên nếu chụp lỗi sẽ treo PLC.

---

### Lỗi #3: Độ trễ chụp tăng vọt lên `100–120 ms` & giải mã 5 MP chậm

- **Bằng chứng Debug:**
  - Khi vẫn giữ Free-Run + thêm `MV_CC_ClearImageBuffer()` trước mỗi shot, `grab latency` tăng lên `100–120 ms`.
  - Khi đo chi tiết từng bước:
    ```text
    [grab_frame slow] total=112.0ms (trig=0.8ms, wait=108.0ms, cvt=3.2ms, fmt=0x1080008, sw_trig=True)
    ```
- **Nguyên nhân gốc rễ:**
  1. **Free-Run + `ClearImageBuffer()` mỗi shot:** Xóa cả frame vừa hoàn tất lẫn frame đang truyền, buộc `GetImageBuffer` đợi thêm 1–2 chu kỳ FPS Free-Run.
  2. **Giới hạn băng thông/tốc độ nội bộ camera:** `DeviceLinkThroughputLimitMode = On` (hoặc `AcquisitionFrameRateEnable = True`, `TriggerDelay > 0`, chưa cấu hình `MV_USB_SetTransferSize` / `MV_USB_SetTransferWays` cho USB 3.0).
  3. **Giải mã ảnh chậm ở bản cũ:** `Color_numpy()` tạo `np.zeros` + cắt 3 slice từng kênh bằng Python + `memcpy` 5 MB tốn **~18–20 ms/frame** (thay vì **~3.2 ms** với zero-copy view + OpenCV `cv2.cvtColor`).

---

### Lỗi #4: 6/6 shot chẵn (khoảng cách ngắn ~50–70 ms) bị timeout 300 ms ở `attempt 1`, thành công 25 ms ở `attempt 2`

- **Bằng chứng Debug thực tế cực kỳ rõ ràng:**
  ```text
  Shot  1 (lẻ  - sau xoay): attempt 1 =  26.99 ms  [OK]
  Shot  2 (chẵn - cùng mặt): attempt 1 = 311.91 ms [TIMEOUT 300ms] -> attempt 2 = 26.78 ms [OK]
  Shot  3 (lẻ  - sau xoay): attempt 1 =  25.05 ms  [OK]
  Shot  4 (chẵn - cùng mặt): attempt 1 = 312.59 ms [TIMEOUT 300ms] -> attempt 2 = 26.30 ms [OK]
  Shot  5 (lẻ  - sau xoay): attempt 1 =  25.11 ms  [OK]
  Shot  6 (chẵn - cùng mặt): attempt 1 = 310.70 ms [TIMEOUT 300ms] -> attempt 2 = 24.95 ms [OK]
  Shot  7 (lẻ  - sau xoay): attempt 1 =  25.20 ms  [OK]
  Shot  8 (chẵn - cùng mặt): attempt 1 = 290.44 ms [TIMEOUT 300ms] -> attempt 2 = 25.30 ms [OK]
  Shot  9 (lẻ  - sau xoay): attempt 1 =  25.70 ms  [OK]
  Shot 10 (chẵn - cùng mặt): attempt 1 = 297.60 ms [TIMEOUT 300ms] -> attempt 2 = 26.18 ms [OK]
  Shot 11 (lẻ  - sau xoay): attempt 1 =  26.04 ms  [OK]
  Shot 12 (chẵn - cùng mặt): attempt 1 = 294.64 ms [TIMEOUT 300ms] -> attempt 2 = 26.15 ms [OK]
  ```
- **Nguyên nhân gốc rễ:**
  1. Trên camera Hikvision, mặc định **`TriggerCacheEnable = False`**: khi 2 lệnh `TriggerSoftware` cách nhau quá gần (~50–70 ms trên cùng 1 mặt) trong khi chu kỳ nội bộ/băng thông của shot trước chưa nhả hoàn toàn, camera **vứt bỏ luôn lệnh `TriggerSoftware` thứ 2** thay vì xếp hàng chờ!
  2. `DeviceLinkThroughputLimitMode` chưa được tắt (hoặc chưa đẩy `DeviceLinkThroughputLimit` lên `nMax`) + `MV_GrabStrategy_LatestImagesOnly` được dùng thay vì `MV_GrabStrategy_OneByOne` cho Software Trigger.
  3. Timeout cứng `300 ms` + `delay = 30 ms` trong `grab_with_retry` làm mỗi lần rớt trigger lãng phí tới **~330 ms** (6 shot chẵn × 330 ms ≈ **2.0 giây** lãng phí/sản phẩm), dù thực tế chụp chỉ cần **~25 ms** (`ExposureTime = 5 ms`).

---

## 3. So sánh chi tiết: Mã Cũ (Original) vs Mã Cuối (Final Tested)

| Hạng mục                                            | Mã Cũ (Original)                                                                                                                                                                                        | Mã Cuối (Final Tested)                                                                                                                                                                                                      | Tác động đo được                                                                                                                        |
| ----------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| **Chế độ chụp Auto**                        | Free-Run (`TriggerMode = OFF`) + FIFO mặc định (`OneByOne`) không xả buffer                                                                                                                      | **Software Trigger** (`TriggerMode = ON`, `TriggerSource = Software`), tự giữ nguyên nếu UserSet là Hardware Trigger                                                                                           | **0% frame cũ / 0% lệch pha sáng-tối**; `time.sleep(timer)` ổn định đèn có hiệu lực tuyệt đối                           |
| **Chống rớt trigger liên tiếp**             | `TriggerCacheEnable` mặc định `False`; không gỡ `DeviceLinkThroughputLimitMode` / `TriggerDelay` / `AcquisitionFrameRateEnable`                                                            | Bật **`TriggerCacheEnable = True`**, tắt **`DeviceLinkThroughputLimitMode = 0`** (hoặc set `nMax`), `TriggerDelay = 0.0`, `AcquisitionFrameRateEnable = False`                                       | Loại bỏ 6/6 lỗi timeout ở các shot chẵn sát nhau                                                                                        |
| **Tối ưu truyền tải USB 3.0**               | Chỉ set `GevSCPSPacketSize` cho GigE, bỏ qua USB3                                                                                                                                                     | Với `MV_USB_DEVICE`: set `MV_USB_SetTransferSize(1MB)`, `MV_USB_SetTransferWays(8)`, kiểm tra `nbcdUSB < 0x0300` cảnh báo USB 2.0                                                                                 | Tối đa thông lượng USB3, phát hiện ngay nếu cắm nhầm cổng USB 2.0                                                                   |
| **GrabStrategy & Buffer SDK**                   | Không đặt (mặc định FIFO) hoặc dùng `LatestImagesOnly` cho cả Trigger                                                                                                                          | Software Trigger: **`MV_GrabStrategy_OneByOne` + `ImageNodeNum = 4`**; Free-Run fallback: `LatestImagesOnly` + `ClearImageBuffer`                                                                               | Ổn định tuyệt đối cho cả Software Trigger lẫn Free-Run                                                                                 |
| **Timeout & Retry**                             | `timeout = 100 ms` hoặc cứng `300 ms`; `delay = 30 ms`                                                                                                                                            | Timeout động theo exposure: **`max(80, int(exp_ms) + 65)`**; `delay = 5 ms`; chỉ `ClearImageBuffer()` khi lỗi/retry                                                                                           | Không timeout giả, phục hồi siêu nhanh nếu có gói lỗi                                                                                 |
| **Tối ưu chuyển đổi buffer ảnh** | `CamOperation_class.py`: `MV_CC_ConvertPixelType` + `Color_numpy` (~18 ms). `CamOperation_class_new.py`: cấp phát buffer ctypes + `memcpy` 5 MB + hardcode 1 byte/pixel | **Zero-copy `np.ctypeslib.as_array`** trực tiếp vào `cv2.cvtColor` (giữ nguyên hệ màu đang đúng của dự án) + hỗ trợ đúng kích thước cho multi-byte / fallback `MV_CC_ConvertPixelType` | Thời gian chuyển đổi ảnh 5 MP giảm từ **~18 ms → ~3.2 ms** |
| **Lưu ảnh debug (`cv2.imwrite`)** | Chạy ghi đĩa đồng bộ ngay trong `take_image` | Bỏ/đẩy ghi đĩa sang chạy nền, không chặn cửa sổ chụp | Không làm trễ tín hiệu `busy/ready` |
| **Bắt trigger PLC (`run_mode_auto`)**        | Đọc theo mức (`level-triggered`): `if current_value == on`, dễ kích đúp khi PLC giữ mức 1                                                                                                    | **Rising-Edge (`OFF → ON`)** theo `_last_trigger_state[key]`; đọc PLC trước `_try_acquire_key` để không bỏ lỡ cạnh lên mới nếu trigger hạ về 0 trong lúc camera bận                             | 0% double-trigger, 0% missed-edge                                                                                                              |
| **Đồng bộ chụp vs YOLO (`main_core.py`)** | Chạy nối tiếp `take_image → YOLO → _release_key` dù `ready = ON` đã bật ở cuối `take_image` → bị `bỏ qua trigger`                                                                   | **Producer / Per-Camera Sequential Consumer**: mỗi camera 1 `queue.Queue` + 1 thread xử lý YOLO tuần tự; Producer nhả khóa ngay sau `take_image` và reset counter ngay tại shot cuối                      | Loại bỏ hoàn toàn `bỏ qua trigger`, tiết kiệm ~35–50 ms/shot, giữ nguyên thứ tự Shot `1 → 12` cho các biến state của model |
| **An toàn PLC khi lỗi**                       | `gate=OFF, busy=OFF, ready=ON` nằm ngoài `try...finally`                                                                                                                                            | Đặt `gate=OFF, busy=OFF, ready=ON` trong `finally` của `take_image`; kiểm tra `raw_image is not None` trước khi `.copy()` lưu ảnh                                                                           | PLC không bao giờ bị treo `busy=ON` khi camera gặp ngoại lệ                                                                            |

---

## 4. Kiến trúc & Mã mẫu chuẩn để áp dụng sang Project khác

### 4.1. Tối ưu Zero-Copy khi chuyển đổi buffer ảnh (giữ nguyên hệ màu đang đúng của dự án)

> **Lưu ý quan trọng:** Không thay đổi hệ màu (RGB/BGR) hay mã `cv2.COLOR_Bayer*` nếu dự án đích đang hiển thị/lưu đúng màu. Chỉ áp dụng kỹ thuật **Zero-Copy view** (`np.ctypeslib.as_array`) để loại bỏ `memcpy` / `Color_numpy` chậm và dùng đúng `nFrameLen` cho fallback SDK.

```python
def _convert_frame_zero_copy(self, stOutFrame, cvt_code):
    """
    Zero-copy view trực tiếp trên buffer SDK (stOutFrame.pBufAddr là POINTER(c_ubyte)).
    cv2.cvtColor tự cấp phát mảng numpy mới độc lập -> an toàn trước khi finally gọi MV_CC_FreeImageBuffer.
    Nếu nhánh nào KHÔNG qua cv2.cvtColor thì bắt buộc gọi .copy() trước khi FreeImageBuffer!
    """
    frame_info = stOutFrame.stFrameInfo
    nWidth = frame_info.nWidth
    nHeight = frame_info.nHeight

    # Nhánh 8-bit 1 kênh (Bayer8 / Mono8): dùng nguyên mã cvt_code hiện có của dự án
    raw_img = np.ctypeslib.as_array(stOutFrame.pBufAddr, shape=(nHeight, nWidth))
    return cv2.cvtColor(raw_img, cvt_code)
```

### 4.2. Cấu hình tốc độ tối đa & Software Trigger chống rớt shot liền kề

Gọi ngay sau `Open_device()` **và bắt buộc gọi lại sau mỗi lần `UserSetLoad`** (vì `UserSetLoad` sẽ ghi đè `TriggerMode` và các thông số giới hạn tốc độ):

```python
# 1. Trong Open_device() cho USB 3.0:
if stDeviceList.nTLayerType == MV_USB_DEVICE:
    self._usb_bcd = int(stDeviceList.SpecialInfo.stUsb3VInfo.nbcdUSB)
    if self._usb_bcd < 0x0300:
        print(f"[Camera WARNING] USB 2.0 detected (bcdUSB=0x{self._usb_bcd:04x})!")
    self.obj_cam.MV_USB_SetTransferSize(1024 * 1024)
    self.obj_cam.MV_USB_SetTransferWays(8)

# 2. Gỡ giới hạn & bật Software Trigger (nếu UserSet không phải Hardware Trigger):
def _optimize_and_enable_sw_trigger(self):
    self.obj_cam.MV_CC_SetBoolValue("AcquisitionFrameRateEnable", False)
    self.obj_cam.MV_CC_SetFloatValue("TriggerDelay", 0.0)
    self.obj_cam.MV_CC_SetBoolValue("TriggerCacheEnable", True)  # THEN CHỐT: chống rớt shot chẵn!

    ret_lim = self.obj_cam.MV_CC_SetEnumValue("DeviceLinkThroughputLimitMode", 0)
    if ret_lim != 0:
        st_lim = MVCC_INTVALUE()
        memset(byref(st_lim), 0, sizeof(st_lim))
        if self.obj_cam.MV_CC_GetIntValue("DeviceLinkThroughputLimit", st_lim) == 0 and st_lim.nMax > 0:
            self.obj_cam.MV_CC_SetIntValue("DeviceLinkThroughputLimit", st_lim.nMax)

    self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_OFF)
    self.obj_cam.MV_CC_SetEnumValue("TriggerSource", MV_TRIGGER_SOURCE_SOFTWARE)
    self.obj_cam.MV_CC_SetEnumValue("TriggerMode", MV_TRIGGER_MODE_ON)

    self.obj_cam.MV_CC_SetImageNodeNum(4)
    self.obj_cam.MV_CC_SetGrabStrategy(MV_GrabStrategy_OneByOne)
    # Timeout động theo ExposureTime:
    # timeout_ms = max(80, int(exposure_ms) + 65)
```

> **Nguyên tắc vàng trên đường nóng (Hot Path):**
>
> - **KHÔNG** gọi `MV_CC_ClearImageBuffer()` ở `attempt == 0` trong chế độ Software Trigger (chỉ gọi lúc `StartGrabbing` và khi có lỗi/timeout ở `attempt > 0`).
> - Luôn gọi `MV_CC_FreeImageBuffer(stOutFrame)` trong `finally` sau khi `_convert_frame()` đã trả về mảng numpy độc lập.

### 4.3. Đồng bộ PLC: Rising-Edge + Producer / Per-Camera Sequential Consumer

```text
[PLCWorker Thread (poll 1-5ms)]
   │ Đọc thanh ghi trigger
   ├─ cur != ON  ──► _last_trigger_state[key] = cur (mở khóa đón cạnh lên)
   ├─ prev == ON ──► bỏ qua (chống kích đúp khi PLC giữ mức 1)
   └─ OFF → ON   ──► _try_acquire_key(key)?
                       ├─ False: GIỮ _last_trigger_state = OFF (không làm rơi cạnh lên!)
                       └─ True : _last_trigger_state = ON → submit Producer vào executor

[Producer Thread (giữ _processing_keys[key] CHỈ trong lúc chụp ~25-45ms)]
   1. current_count = _increment_counter(key)
   2. is_last_shot  = (shot_complete > 0 and current_count >= shot_complete)
   3. take_image():
        gate=ON, busy=ON, ready=OFF
        try:
            sleep(timer)                 # Đợi đèn bật/tắt ổn định & motor dừng hẳn
            raw_image = grab_with_retry(max_attempts=3, delay=0.005)
            sleep(timer1)
        finally:
            gate=OFF, busy=OFF, ready=ON # Luôn nhả tín hiệu cho PLC dù có lỗi
   4. Nếu is_last_shot: _reset_counter(key) NGAY TẠI PRODUCER (tránh sản phẩm sau đếm thành 13)
   5. _enqueue_auto_task(key, task)      # Đẩy vào Queue FIFO riêng của camera key
   6. finally: _release_key(key)         # Camera sẵn sàng đón shot tiếp theo NGAY LẬP TỨC!

[Per-Camera Sequential Consumer Thread (1 thread duy nhất cho mỗi camera key)]
   Lấy task tuần tự Shot 1 → Shot 2 → ... → Shot 12:
   1. process_image_func(raw_image, ...)  # Chạy YOLO & logic kiểm tra có state (an toàn thứ tự!)
   2. _accumulate_registers(key, list_register)
   3. Nếu is_last_shot: pop registers → ghi NG / reset → ghi complete = ON
   4. Lưu ảnh OK/NG bất đồng bộ (theo đúng quy ước sẵn có của dự án)
   5. Emit update_display lên UI đúng tab (camera, model-1 / model-2)
```

---

## 5. Cẩm nang đọc Log & Chẩn đoán nhanh cho Project khác

Khi chạy trên máy mới, đọc ngay 2 nhóm log đã tích hợp:

1. **Log khởi tạo camera:**

   ```text
   [Camera] Software Trigger enabled (USB=0x0300, Exposure=5.00ms, ResultingFPS=60.0, TriggerCache=True, timeout=80ms)
   ```

   - `USB=0x0200` hoặc `0x0210`: **Đang cắm nhầm cổng/cáp/hub USB 2.0** → 5 MP bị trần vật lý ~108 ms/frame. Phải đổi sang cổng/cáp USB 3.0 (`0x0300`+).
   - `TriggerCache=False` hoặc `None`: Camera không hỗ trợ hoặc chưa bật được `TriggerCacheEnable` → cần tăng nhẹ khoảng nghỉ giữa 2 shot cùng mặt (`timer` / `timer1` tổng ≥ 1 chu kỳ readout).
   - `ResultingFPS` quá thấp (ví dụ < 20 fps dù `Exposure` nhỏ): Kiểm tra `DeviceLinkThroughputLimitMode`, `ADCBitDepth` (12-bit chậm hơn 8-bit), hoặc `PixelFormat` (nên dùng `BayerRG8`/`BayerGR8` thay vì `RGB8_Packed` vốn nặng gấp 3 lần băng thông USB!).
2. **Log chi tiết từng frame nếu chậm hoặc lỗi:**

   ```text
   [grab_frame slow] total=XXms (trig=A ms, wait=B ms, cvt=C ms, fmt=0x..., sw_trig=True)
   [grab_frame fail] ret=0x80000007 wait=80.1ms (timeout=80ms)
   ```

   - `wait` lớn (> `ExposureTime + 25 ms`): Nghẽn phần cứng (`ExposureTime` cao, USB 2.0, `DeviceLinkThroughputLimit`, hoặc độ phân giải quá lớn không cần thiết → có thể bật ROI hoặc Binning 2×2 nếu YOLO chỉ dùng `imgsz=640/768`).
   - `cvt` lớn (> 10 ms): Đang rơi vào nhánh `MV_CC_ConvertPixelType` (vì camera xuất 10/12-bit hoặc YUV422) thay vì nhánh zero-copy Bayer8 OpenCV.
   - `ret=0x80000007` (`MV_E_NODATA`) xảy ra lặp lại ở các shot có khoảng nghỉ ngắn: Kiểm tra lại `TriggerCacheEnable`, `GrabStrategy=OneByOne`, và đảm bảo không có luồng khác gọi `ClearImageBuffer()` hay `StopGrabbing()` xen ngang.

---

## 6. Checklist áp dụng cho AI Agent ở Project khác

Khi áp dụng tài liệu này sang project tương tự, hãy kiểm tra lần lượt các mục sau:

1. **Xác định chính xác file driver nào đang thực sự được import lúc chạy:**
   - Kiểm tra file lớp wrapper (tương đương `public_layer_class_auto.py`) để không sửa nhầm file đang bị comment `#` (trong dự án này từng có 2 bản `CamOperation_class.py` và `CamOperation_class_new.py` song song).
2. **Không phá chế độ Manual / Calibration:**
   - Chỉ tự động bật Software Trigger & `clear_buffer=True` ở luồng **Auto** (`core_plus_auto.py`); giữ nguyên hành vi của luồng Manual (`core_plus_manual.py`).
   - Nếu có camera trong cùng hệ thống dùng **Hardware Trigger** (`TriggerMode == ON` và `TriggerSource != Software` trong `UserSet`), phải kiểm tra trước và **giữ nguyên**, không ghi đè thành Software Trigger.
3. **Giữ nguyên hệ màu đang hoạt động đúng của dự án đích:**
   - Không đảo kênh màu hoặc sửa mã `COLOR_Bayer*` / `COLOR_RGB2BGR` / `COLOR_BGR2RGB` nếu dự án đích đang hiển thị và lưu đúng màu; chỉ thay phần đọc buffer sang zero-copy `np.ctypeslib.as_array` (và `.copy()` nếu trả thẳng mảng không qua `cvtColor`).
4. **Kiểm tra độ an toàn thread & vòng đời Consumer:**
   - Mỗi camera phải có **1 Queue + 1 Consumer thread riêng** (không dùng chung 1 thread pool không thứ tự cho cùng 1 camera vì sẽ làm hỏng thứ tự Shot `1 → N` và làm race condition các biến đếm/trạng thái trong lớp model).
   - Reset counter ở **Producer** ngay khi chụp xong shot cuối (`is_last_shot`), gửi cờ `is_last_shot` sang **Consumer** để chỉ ghi `complete = ON` sau khi shot cuối chạy xong AI.
   - Đóng sạch tất cả Consumer thread trong `stop_monitoring()` / `cleanup()` bằng sentinel `None`.
5. **Kiểm tra edge case bảo vệ:**
   - Trong `run_mode_auto()`, chỉ gọi `self._release_key(key)` trong `except` nếu cờ `acquired == True` (tránh nhả nhầm khóa của thread đang chụp khi `read_plc` ném exception).
   - Luôn kiểm tra `raw_image is not None` trước `raw_image.copy()` hoặc xử lý ảnh.
   - Đảm bảo driver PLC (`read_plc` / `write_plc`) có `threading.Lock` bảo vệ socket TCP vì Polling thread, Producer thread và Consumer thread cùng truy cập PLC.
6. **Kiểm thử xác nhận (Verification):**
   - Test unit cấu hình Software Trigger & bảo toàn Hardware Trigger.
   - Test unit 24 shot liên tiếp (2 sản phẩm × 12 shot, có giữ mức `trigger = 1` qua nhiều vòng poll) → xác nhận 0 double-trigger, đúng thứ tự `1..12` vào đúng Model 1/2, `complete` phát đúng 2 lần.
   - Test trên máy thật chạy liên tục ≥ 10 sản phẩm: xác nhận tất cả 12 shot đều đạt `attempt 1` ổn định (~20–30 ms với USB3 + Exposure 5 ms), ảnh tối 100% vào Model 1, ảnh sáng 100% vào Model 2.
