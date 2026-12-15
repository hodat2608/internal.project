# Báo Cáo Kiểm Toán Mã Nguồn Camera Hikvision MVS & Thiết Kế Kiến Trúc Cốt Lõi Đa Cơ Cấu

> **Ngày lập báo cáo:** 2026-12-14  
> **Tài liệu đối chiếu:** `HIK_PLC_VISION_MIGRATION_GUIDE.md`, `HIKVISION_MVS_CAMERA_MECHANISMS.md`  
> **Phạm vi kiểm toán trong project hiện tại:**
> - Driver Hikvision: `module_4/hik_vision/public_layer_class_auto.py`, `core/core_plus_auto.py`, `core/core_plus_auto_new.py`, `core/CamOperation_class.py`, `core/CamOperation_class_new.py`, `core/core_plus_manual.py`
> - Điều khiển PLC & Luồng chụp/AI: `module_3/main_core.py` (`PLCWorkerModeAuto1`, `PLCHandler`)
> - Watchdog & Auto-Reconnect: `module_3/camera_watchdog.py`
> - Giao tiếp PLC TCP: `module_6/keyence/initial.py`, `module_6/mitsubishi/initial.py`

---

## 1. Bức Tranh Tổng Quan: Điểm Giống & Khác Giữa Project Hiện Tại và Bản Chuẩn Đã Fix

### 1.1. Những điểm Project Hiện Tại ĐÃ LÀM TỐT HƠN (Cần bảo toàn 100%)

Trước khi sửa bất kỳ thứ gì, cần khẳng định project hiện tại có **6 điểm nền tảng rất mạnh** mà bản migration mẫu chưa đề cập hoặc còn đơn giản hơn — **tuyệt đối không được làm mất**:

1. **Pha tín hiệu `PRE / POST` linh hoạt theo UI (`snapshot_capture_config` + `_apply_signal_phase`):**
   - Trong `module_3/main_core.py` (`L1943-L2105`), từng tín hiệu `gate / busy / ready` ở cả pha `pre` và `post` đều cấu hình được `enabled`, `value`, `ordinal` (thứ tự ghi), `before / after`, và `delay`. Đây là lợi thế lớn để thích ứng nhiều cơ cấu PLC khác nhau.
2. **Cơ chế ghi bảo đảm `_write_plc_guaranteed()` (ACK + Read-Back Verify + Retry):**
   - `module_3/main_core.py` (`L474-L565`) xác nhận phản hồi `OK` và đọc ngược lại thanh ghi PLC cho các tín hiệu thiết yếu `gate / busy / ready`.
3. **Khóa socket TCP & chống dính gói trên Keyence (`module_6/keyence/initial.py`):**
   - Đã có `with self.locked:`, `_drain_socket_buffer()`, và `_recv_line()` (`L365-L415`).
4. **Cơ chế `Pause / Resume` luồng Heartbeat nền trong pha chụp:**
   - `take_image()` (`main_core.py:L2184-L2185, L2232-L2233`) tạm dừng `ContinuousPLCSignalsWorker` để luồng nền không ghi đè `gate / busy / ready` giữa pha chụp.
5. **Hệ thống Watchdog giám sát & tự kết nối lại Camera (`module_3/camera_watchdog.py`):**
   - Có luồng giám sát liên tục, tự OFF tín hiệu sẵn sàng xuống PLC khi đứt cáp và tự reconnect trong nền (tuy nhiên đang có 2 bug cần vá ở Mục 2).
6. **Không có `cv2.imwrite` debug đồng bộ chặn `take_image()`** và đã hỗ trợ đa chế độ đếm shot (`PC`, `PLC`, `PLC_TO_PC`) + `Single Frame` / `Cycle Frame` + đa kiến trúc AI (`HBB v5/v8`, `OBB`, `Segmentation`).

### 1.2. Bảng Đối Chiếu Chi Tiết: Code Hiện Tại vs Bản Chuẩn (2 Tài Liệu Tham Chiếu)

| # | Hạng mục kỹ thuật | Trạng thái trong Project hiện tại | Chuẩn khuyến nghị (từ 2 tài liệu) | Mức độ chênh lệch |
|---|---|---|---|---|
| 1 | **Driver đang được import thực tế** | `public_layer_class_auto.py:L7-10` đang import bản **CŨ** (`core_plus_auto.py` + `CamOperation_class.py`). Bản `_new` bị comment `#` và **chính bản `_new` cũng chưa hoàn thiện**! | Hợp nhất thành **1 driver chuẩn duy nhất** (tránh 2 file song song gây sửa nhầm). | **CRITICAL** |
| 2 | **Chế độ chụp Auto (`TriggerMode`)** | `CamOperation_class.py:L194` ép `TriggerMode = OFF` (**Free-Run**). `core_plus_auto.py:L62` load `UserSet1` và không kiểm tra/bật Software Trigger. | Ưu tiên **Software Trigger** (`OFF → Software → ON`), **tự bảo toàn Hardware Trigger** nếu `UserSet` dùng `Line0/1/...`, và gọi lại sau mọi `UserSetLoad`. | **CRITICAL** |
| 3 | **Chống rớt trigger sát nhau** | Cả `CamOperation_class.py` lẫn `CamOperation_class_new.py` đều **KHÔNG set** `TriggerCacheEnable`, `DeviceLinkThroughputLimitMode`, `AcquisitionFrameRateEnable`, `TriggerDelay`. | Bật `TriggerCacheEnable = True`, tắt `AcquisitionFrameRateEnable = False`, `TriggerDelay = 0.0`, gỡ `DeviceLinkThroughputLimitMode = 0` (hoặc đẩy `nMax`). | **CRITICAL** |
| 4 | **Tối ưu truyền tải USB 3.0** | `CamOperation_class.py:L179-186` và `_new.py:L104-111` **chỉ cấu hình GigE** (`GevSCPSPacketSize`), bỏ trống hoàn toàn nhánh `MV_USB_DEVICE`. | Với `MV_USB_DEVICE`: `MV_USB_SetTransferSize(1MB)`, `MV_USB_SetTransferWays(8)`, kiểm tra `nbcdUSB < 0x0300` cảnh báo cắm nhầm USB 2.0. | **HIGH** |
| 5 | **`GrabStrategy` & `ImageNodeNum`** | `CamOperation_class.py:L201` gọi thẳng `MV_CC_StartGrabbing()`, dùng mặc định FIFO `OneByOne` cho Free-Run mà **không xả buffer** → sinh lỗi lệch pha sáng/tối! | Trigger: `OneByOne` + `ImageNodeNum=4`; Free-Run: `LatestImagesOnly` + `ClearImageBuffer` lúc cần. Chỉ `ClearImageBuffer` khi init hoặc khi retry/lỗi. | **CRITICAL** |
| 6 | **Timeout & Retry lấy ảnh** | `core_plus_auto.py:L79` cứng `timeout=115ms`; `CamOperation_class_new.py:L215` cứng `50ms` (bỏ quên tham số `timeout_ms`!); `main_core.py:L2171` retry `delay=30ms`. | Timeout động: `max(80, int(exposure_ms) + 65)` cập nhật sau `UserSetLoad`; retry nhanh `delay=5ms` + `ClearImageBuffer()` khi fail; soft-reset có kiểm soát. | **HIGH** |
| 7 | **Chuyển đổi Buffer ảnh & An toàn bộ nhớ** | `CamOperation_class.py:L696-738`: **không có `buf_lock`**, **không có `try...finally` cho `FreeImageBuffer`**, dùng `memcpy` + `MV_CC_ConvertPixelType` + `Color_numpy` (~18–20 ms/5 MP). Bản `_new:L242` hardcode `nWidth * nHeight` (1 byte/px). | Giữ `buf_lock` xuyên suốt `[Trigger → Get → Convert → Free]`, `MV_CC_FreeImageBuffer` trong `finally`, **Zero-Copy `np.ctypeslib.as_array` → `cv2.cvtColor`** (~3.2 ms), fallback `MV_CC_ConvertPixelType` theo đúng `nFrameLen` cho multi-byte (giữ nguyên hệ màu RGB chuẩn dự án). | **CRITICAL** |
| 8 | **Bắt trigger PLC (`_run_trigger_from_activated_mode`)** | `main_core.py:L1851-1861`: `_try_acquire_key` **trước** `read_plc`; đọc **theo mức (Level-Triggered)** và ép gọi `_off_camera_trigger()` để tắt bit trigger. | **Rising-Edge (`OFF → ON`)** đọc PLC trước `_try_acquire_key` (không rơi cạnh lên khi bận); chỉ ghi `OFF` thanh ghi trigger nếu cơ cấu cấu hình chế độ `PC_RESET_TRIGGER`. | **CRITICAL** |
| 9 | **Đồng bộ Chụp vs Chạy AI (`main_core.py`)** | `handle_result_mode_auto` chạy nối tiếp `take_image (bật ready=ON) → YOLO (30–120ms) → _release_key` → mất xung trigger khi PLC kích shot tiếp theo sớm! | Tách **Producer (chụp)** & **Per-Camera Sequential Consumer (Queue FIFO + 1 thread/camera)**, kèm **`cycle_id` tách biệt kho thanh ghi** (tránh lỗi xóa nhầm kho thanh ghi giữa 2 sản phẩm!). | **CRITICAL** |
| 10 | **An toàn pha POST PLC khi lỗi chụp** | `main_core.py:L2212-2229`: Nếu chụp trả `None` hoặc exception thì `return None` sớm, **bỏ qua pha POST (`gate/busy/ready`)** → treo PLC! | Đảm bảo luôn nhả `busy=OFF` / `gate=OFF` trong `finally` (và chỉ bật `ready=ON` khi camera còn sống, hoặc bật cờ lỗi camera theo cấu hình an toàn dây chuyền). | **CRITICAL** |

---

## 2. Danh Sách 12 Lỗi Thực Tế & Nguy Cơ Tiềm Ẩn Cần Fix Trong Project Hiện Tại

### Nhóm A — Mức độ `CRITICAL` (Gây sai ảnh, mất shot, treo dây chuyền khi đổi cơ cấu)

#### BUG #1 — Free-Run + FIFO không xả buffer → Lệch pha sáng/tối, trùng mặt, nhảy nhầm Model
- **Vị trí:** `module_4/hik_vision/core/CamOperation_class.py:L194, L201-205, L696-738` và `module_4/hik_vision/core/core_plus_auto.py:L62, L78-80`.
- **Cơ chế lỗi:** Camera chạy Free-Run tự đẩy frame vào hàng đợi FIFO. Ở cơ cấu 1 shot chậm, frame cũ trùng cảnh với frame mới nên khó nhận ra. Khi sang cơ cấu **nhiều shot đổi đèn sáng/tối hoặc quay góc sát nhau**, `MV_CC_GetImageBuffer()` rút frame cũ ở đầu FIFO → lệch pha 1–3 nhịp; thêm `time.sleep` trước chụp hoàn toàn vô tác dụng.

#### BUG #2 — Thiếu `TriggerCacheEnable = True` và chưa gỡ giới hạn băng thông/FPS → Timeout 100% ở các shot cách nhau ngắn
- **Vị trí:** `CamOperation_class.py` (toàn bộ) và `CamOperation_class_new.py:L124-148`.
- **Cơ chế lỗi:** Mặc định firmware Hikvision đặt `TriggerCacheEnable = False`. Khi 2 phát trigger cách nhau ~30–70 ms (cùng 1 mặt chụp 2 nguồn sáng), phát thứ 2 đến khi chu kỳ readout/USB trước chưa nhả hẳn sẽ bị camera vứt bỏ → treo tới hết timeout (`MV_E_NODATA = 0x80000007`), mất 100–330 ms/lần.

#### BUG #3 — Race Condition trong `grab_frame()` + Rò rỉ SDK Buffer khi có ngoại lệ
- **Vị trí:** `CamOperation_class.py:L696-738`.
- **Cơ chế lỗi:**
  1. Không dùng `with self.buf_lock:` khi thao tác trên biến instance `self.stOutFrame`.
  2. Không bọc `MV_CC_FreeImageBuffer(self.stOutFrame)` trong `try ... finally`. Nếu `memcpy` / `Color_numpy` lỗi ở giữa, node buffer SDK không bao giờ được trả lại → sau vài lần lỗi, camera cạn buffer và đứng hình vĩnh viễn.
  3. Dùng `memcpy` + `MV_CC_ConvertPixelType` + `Color_numpy` bằng Python slicing tốn **~18–20 ms/ảnh 5 MP** (gấp ~6 lần Zero-Copy OpenCV).

#### BUG #4 — Bật `POST (ready=ON, busy=OFF)` ở cuối `take_image()` nhưng vẫn khóa `_processing_keys[key]` suốt quá trình chạy YOLO
- **Vị trí:** `module_3/main_core.py:L2218-2229` vs `L2326-2493` vs `L1930-1936`.
- **Cơ chế lỗi:** PLC nhận `ready=ON` và lập tức kích shot kế tiếp trong khi `handle_result_mode_auto()` vẫn đang chạy YOLO + vẽ HUD (30–120 ms) nên chưa tới `finally: self._release_key(key)`. Vòng polling gặp `_try_acquire_key(key) == False` liền in `Key ... đang xử lý, bỏ qua trigger` → **mất shot, lệch `current_count`, sai Model**.

#### BUG #5 — Bắt trigger theo mức (Level-Triggered) phụ thuộc vào việc PC tự ghi tắt thanh ghi trigger
- **Vị trí:** `module_3/main_core.py:L1851-1896`.
- **Cơ chế lỗi:**
  - Hiện tại `_run_trigger_from_activated_mode()` gọi `_try_acquire_key(key)` trước khi đọc PLC, so sánh `int(current_value) == item['on']`, rồi cố ghi `OFF` vào thanh ghi trigger qua `_off_camera_trigger(key)`.
  - Khi sang cơ cấu mà **PLC tự giữ bit trigger = 1** (không cho PC ghi đè, hoặc cột `off` để trống `None`), PC xử lý xong sẽ đọc lại mức `1` cũ → **kích đúp (Double/Triple Trigger)** làm hỏng hoàn toàn chu kỳ đếm shot!
  - Ngược lại, nếu chỉ đổi sang Rising-Edge mà vẫn giữ `_try_acquire_key` trước `read_plc` thì khi PLC hạ `1 → 0` rồi bật `0 → 1` lúc camera bận, PC không quan sát được mức `0` nên sẽ **mất cạnh lên**!

#### BUG #6 — Pha `POST` (`gate/busy/ready`) bị bỏ qua hoàn toàn khi chụp ảnh lỗi → Treo PLC
- **Vị trí:** `module_3/main_core.py:L2188-L2233`.
- **Cơ chế lỗi:** Sau khi pha `PRE` đã bật `busy=ON, ready=OFF`, nếu `grab_with_retry()` trả `None` (L2212) hoặc có exception, hàm `return None` ngay mà **không thực thi pha nhả tín hiệu an toàn**, khiến PLC bị kẹt chờ `busy=OFF` mãi mãi.

#### BUG #7 — Cạm bẫy kiến trúc `_reset_counter(key)` nếu tách Producer/Consumer mà không tách `cycle_id` *(Phát hiện mới đặc thù của project này!)*
- **Vị trí:** `module_3/main_core.py:L678-L706` và `L2311-L2406`.
- **Cơ chế lỗi:** Trong project hiện tại, `_reset_counter(key)` **vừa reset `_counters[key] = 0`, vừa `.clear()` toàn bộ `_register_store[key]`, `_cfg_registers_*[key]`, `_ng_registers_store[key]`, `_cycle_flags[key]`**!
- Nếu áp dụng mô hình Producer/Consumer từ tài liệu migration và gọi `_reset_counter(key)` ngay tại Producer sau shot cuối (Shot 12) trong khi Consumer vẫn đang chạy YOLO cho Shot 11–12, **Producer sẽ xóa trắng toàn bộ thanh ghi NG của Sản phẩm #1 trước khi Consumer kịp gửi xuống PLC** (hoặc Sản phẩm #2 Shot 1 ghi trộn thanh ghi vào Sản phẩm #1)!
- **Yêu cầu bắt buộc:** Phải tách hoàn toàn **Shot Counter (Producer)** với **Per-Cycle Register Accumulator theo `cycle_id` (Consumer)**!

---

### Nhóm B — Mức độ `HIGH` (Gây lỗi âm thầm ở cơ cấu khác / camera khác / PLC khác)

#### BUG #8 — Nhiều bug thực tế nằm sẵn trong `core_plus_auto.py` & `CamOperation_class_new.py`
- `core_plus_auto.py:L31`: Nhánh `MV_GIGE_DEVICE` đọc nhầm `stUsb3VInfo.chSerialNumber` (đọc sai vùng C-union).
- `core_plus_auto.py:L51`: `self.chModelName = chModelName` nằm ngoài vòng `for` → crash `UnboundLocalError` nếu chưa cắm camera (`nDeviceNum == 0`), và gán nhầm tên của camera cuối cùng khi hệ thống có ≥ 2 camera!
- `core_plus_auto.py:L25`: `enum_devices()` không `self.dict_device.clear()`.
- `core_plus_auto.py:L79`: Hardcode `timeout=115` ms cố định → lỗi 100% nếu cơ cấu cần `ExposureTime > 100 ms`.
- `CamOperation_class_new.py:L215`: Nhận tham số `timeout_ms` nhưng bên trong hardcode **`MV_CC_GetImageBuffer(stOutFrame, 50)`** → vô hiệu hóa `_calc_timeout_ms`, thất bại ngay trên camera Exposure ≥ 40 ms hoặc USB 2.0.
- `CamOperation_class_new.py:L242-L246`: Hardcode `data_length = nWidth * nHeight` (1 byte/pixel) → cắt hỏng ảnh hoặc crash khi gặp `RGB8_Packed` (3 bytes/px) hay `Bayer10/12` (2 bytes/px).
- `CamOperation_class_new.py:L124-L148`: Ghi đè thẳng `TriggerSource = Software` mà **không kiểm tra bảo toàn Hardware Trigger**.

#### BUG #9 — Lỗi rò rỉ handle & thiếu khôi phục cấu hình trong `Close_device()` và `camera_watchdog.py`
- `CamOperation_class.py:L252-L263` & `CamOperation_class_new.py:L399-L408`: Không gọi `MV_CC_StopGrabbing()` trước `MV_CC_CloseDevice()`; nếu `CloseDevice` trả lỗi thì `return` sớm bỏ qua `MV_CC_DestroyHandle()`.
- `camera_watchdog.py:L98`: Truy cập sai tên thuộc tính `getattr(device.obj_cam_operation, 'cam', None)` trong khi `CameraOperation` lưu handle mới tại **`obj_cam`** (còn `device.cam` là đối tượng rỗng chưa `CreateHandle`)!
- `camera_watchdog.py:L282-L285`: Sau khi auto-reconnect, Watchdog chỉ mở lại camera mặc định mà **chưa nạp lại `UserSet` đúng với mode đang hoạt động** và chưa cấu hình lại Software Trigger / USB3 tối ưu.

#### BUG #10 — Thiếu tối ưu USB 3.0 & không cảnh báo cắm nhầm USB 2.0
- `CamOperation_class.py:L179-L186`: Không gọi `MV_USB_SetTransferSize(1024*1024)`, `MV_USB_SetTransferWays(8)` và không kiểm tra `nbcdUSB < 0x0300`. Khi lắp máy mới ở xưởng, chỉ cần kỹ thuật cắm nhầm sang cổng USB 2.0 là camera 5 MP bị trần ~108 ms/frame mà không có log cảnh báo nào.

#### BUG #11 — `module_6/mitsubishi/initial.py` thiếu khóa chống dính gói TCP & `_dispatch_plc_writes` chưa dùng ghi bảo đảm cho kết quả NG + `complete`
- `module_6/mitsubishi/initial.py:L142-L171`: Có `with self.locked:` nhưng không có `_drain_socket_buffer()` và chỉ gọi `recv(1024)` một lần (không đọc tới `\r\n` như Keyence) → dễ dính gói/cắt gói khi chạy đa luồng (Polling + Producer + Consumer).
- `module_3/main_core.py:L2402, L2442`: `_dispatch_plc_writes(plc_tasks)` ghi các thanh ghi kết quả NG và `complete=ON` bằng `_safe_write_plc` không có `verify_readback` — nếu thanh ghi NG bị rớt gói trong khi `complete=ON` ghi thành công thì PLC sẽ **lọt lỗi NG sang khay OK**!

#### BUG #12 — `counter_shot()` thiếu kiểm tra `None` ở chế độ `PLC` / `PLC_TO_PC` + trùng lặp `.clear()` trong `_reset_counter`
- `module_3/main_core.py:L2247-L2260`: Nếu đọc thanh ghi đếm từ PLC bị rớt gói (`current_count = None`), xuống dòng `L2317` (`if current_count >= shot_complete:`) sẽ văng `TypeError`.
- `module_3/main_core.py:L686-L699`: Code gọi lặp 2 lần `.clear()` cho `_cfg_registers_ok_values`, `_cfg_registers_ng_sets`, `_cfg_registers_ok_sets`.

---

## 3. Phân Tích Ma Trận Các Cơ Cấu Thực Tế (Vì Sao Code Chạy Ổn Ở Máy A Nhưng Lỗi Ở Máy B?)

Mỗi máy kiểm tra công nghiệp khác nhau ở **5 đặc tính vận hành**. Nếu hardcode giả định của 1 máy vào core, sang máy khác chắc chắn phát sinh lỗi:

| Cơ cấu thực tế | Đặc trưng vận hành | Lỗi sẽ xảy ra với code hiện tại | Cơ chế chuẩn cần bật |
|---|---|---|---|
| **Cơ cấu 1: Single-Shot tĩnh (1 sản phẩm = 1 ảnh, nhịp chậm 1–3s)** | Sản phẩm dừng hẳn, đèn cố định, PLC chờ `complete` rồi mới đẩy phôi mới | Ít lộ lỗi (vì có nhiều thời gian nghỉ, cảnh không đổi sáng/tối) | `AUTO_SW_TRIGGER` + `RISING_EDGE` + `SYNC_WAIT_AI` (hoặc `ASYNC`) |
| **Cơ cấu 2: Multi-Shot đổi đèn / xoay mặt sát nhau (VD: 6 mặt × 2 shot sáng/tối)** | 2 shot cách nhau chỉ 30–70 ms, đèn bật/tắt liên tục, dùng chung 1 camera cho Model 1 & Model 2 | **BUG #1** (lệch pha sáng/tối), **BUG #2** (6/6 shot chẵn timeout 300ms), **BUG #4** (`bỏ qua trigger`), **BUG #7** (xóa nhầm kho thanh ghi nếu tách luồng sai) | `AUTO_SW_TRIGGER` + `TriggerCache=True` + `RISING_EDGE` + `ASYNC_PRODUCER_CONSUMER` (có `cycle_id`) |
| **Cơ cấu 3: Băng tải tốc độ cao dùng Hardware Trigger (`Line0/Line1`)** | Cảm biến quang/encoder kích điện trực tiếp vào chân camera; PLC chỉ đọc kết quả | Bản `_new` sẽ **ghi đè phá hỏng `TriggerSource=Line0`** thành `Software`! | `AUTO_SW_TRIGGER` tự phát hiện `TriggerMode==ON && Source!=Software` ⇒ **giữ nguyên Hardware Trigger** |
| **Cơ cấu 4: Vật tối / Exposure dài (`80–300 ms`) hoặc Camera GigE phân giải lớn (12–20 MP)** | Thời gian phơi sáng + readout dài hơn 115 ms | `core_plus_auto.py` cứng `timeout=115ms` và `_new.py` cứng `50ms` ⇒ **100% ảnh bị timeout fail**! | Timeout động `max(80, int(exposure_ms) + 65 + extra_margin)` + hỗ trợ multi-byte fallback |
| **Cơ cấu 5: PLC tự giữ bit Trigger (không cho PC ghi tắt) vs PLC yêu cầu PC reset Trigger** | PLC A tự hạ trigger khi thấy `busy=ON`; PLC B giữ trigger tới khi PC ghi `0` | Với PLC A: `_off_camera_trigger` bị ghi đè lại → **kích đúp**; với PLC B: nếu không ghi `0` thì kẹt | `RISING_EDGE` (`OFF → ON`) làm lõi chuẩn + tùy chọn bật/tắt `auto_reset_trigger_reg` theo cấu hình cột `off` |
| **Cơ cấu 6: Multi-Camera (2–4 camera Hik USB3 + GigE + Basler) chạy đồng thời trên 1 PLC** | Nhiều luồng đọc/ghi chung 1 socket PLC, nhiều camera mở cùng lúc | Tranh chấp socket Mitsubishi, `core_plus_auto.py` ghi đè nhầm `chModelName`, Watchdog không nạp lại đúng `UserSet` của camera bị rớt | 1 Queue + 1 Consumer riêng/camera, PLC socket lock + `_recv_line()`, Watchdog lưu & nạp lại đúng `UserSet` + Trigger config |

---

## 4. Thiết Kế Kiến Trúc Cốt Lõi Đa Cơ Cấu (Unified Multi-Mechanism Core Architecture)

Mục tiêu: **1 bộ mã nguồn lõi duy nhất**, triển khai được cho **mọi cơ cấu trên** bằng cấu hình tự động / tùy chọn mà **KHÔNG đụng chạm tới logic AI (`v5`, `v8`, `v8_obb`, `v8_seg`), Parameters, Task Calculator, ROI Zone, Multi-Shot Aggregation hay DB nghiệp vụ hiện tại**.

### 4.1. Sơ đồ kiến trúc tổng thể

```mermaid
flowchart TB
    subgraph PLC_LAYER["Tầng 1: PLC Transport & Handshake (Thread-Safe)"]
        P_SOCK["PLC Driver (Keyence / Mitsubishi)<br/>Lock + Drain + Recv-Line + Guaranteed Write (ACK+ReadBack)"]
        P_POLL["PLCWorkerModeAuto1 (Poll 1-5ms)<br/>Đọc Trigger TRƯỚC _try_acquire_key<br/>Rising-Edge (OFF -> ON) + Tùy chọn PC Reset Trigger"]
    end

    subgraph CAM_LAYER["Tầng 2: Unified Hikvision MVS Driver (1 bản duy nhất)"]
        C_INIT["Open + USB3/GigE Tune + UserSetLoad<br/>Auto-Detect: Giữ Hardware Trigger | Bật Software Trigger<br/>TriggerCache=True | ThroughputLimit=OFF | Dynamic Timeout"]
        C_GRAB["grab_frame() Thread-Safe (buf_lock)<br/>Trigger -> GetImageBuffer(dyn_timeout) -> Zero-Copy RGB<br/>try...finally MV_CC_FreeImageBuffer + Fast Retry (5ms)"]
    end

    subgraph PIPE_LAYER["Tầng 3: Configurable Pipeline (Producer / Per-Camera Consumer)"]
        PROD["Producer (giữ _processing_keys CHỈ trong pha chụp)<br/>1. Assign (cycle_id, shot_idx, is_last_shot)<br/>2. take_image: PRE -> Grab -> finally POST (safe release)<br/>3. Push Job vào FIFO Queue của Camera Key"]
        Q["Per-Camera FIFO Queue<br/>(camera-1: Q1, camera-2: Q2, ...)"]
        CONS["Per-Camera Sequential Consumer (1 thread/camera)<br/>1. Chạy AI tuần tự Shot 1 -> N (giữ nguyên mọi engine)<br/>2. Tích lũy thanh ghi theo (key, cycle_id) độc lập<br/>3. Nếu is_last_shot: Guaranteed Write NG -> Complete=ON<br/>4. Lưu ảnh QA/QC async + Emit UI"]
    end

    P_POLL -->|Cạnh lên OFF->ON| PROD
    PROD <--> C_GRAB
    PROD -->|Enqueue Job| Q
    Q --> CONS
    CONS --> P_SOCK
    PROD <--> P_SOCK
    P_POLL <--> P_SOCK
```

### 4.2. Năm Trụ Cột Kỹ Thuật Cốt Lõi

#### Trụ cột 1 — Hợp nhất Driver Hikvision MVS thành 1 chuẩn duy nhất (`CamOperation_class.py` + `core_plus_auto.py`)
- **Không duy trì 2 bộ file song song** (`_new` vs cũ). `public_layer_class_auto.py` chỉ dùng 1 lớp `CameraOperation` thống nhất cho Auto (vẫn giữ nguyên luồng Manual tách biệt tại `core_plus_manual.py` để không phá giao diện Calibration/Live View).
- **Hàm `_optimize_and_configure_trigger()` gọi cả ở `Open_device()` VÀ ngay sau mỗi `load_params_user_selector()`:**
  1. **GigE:** `MV_CC_GetOptimalPacketSize()` → `GevSCPSPacketSize`.
  2. **USB 3.0:** Kiểm tra `nbcdUSB` (log `WARNING` nổi bật nếu `< 0x0300`), gọi `MV_USB_SetTransferSize(1024 * 1024)` và `MV_USB_SetTransferWays(8)`.
  3. **Gỡ giới hạn tốc độ:** `AcquisitionFrameRateEnable = False`, `TriggerDelay = 0.0`, `TriggerCacheEnable = True`, `DeviceLinkThroughputLimitMode = 0` (fallback `DeviceLinkThroughputLimit = nMax`).
  4. **Tự động nhận diện chế độ Trigger (Chìa khóa đa cơ cấu):**
     - Đọc `TriggerMode` và `TriggerSource` sau `UserSetLoad`.
     - Nếu `TriggerMode == ON` và `TriggerSource != Software` → **Bảo toàn Hardware Trigger** (`_capture_mode = 'HW_TRIGGER'`).
     - Nếu người dùng chọn chế độ `FREERUN` tường minh → đặt `TriggerMode = OFF`, `GrabStrategy = LatestImagesOnly` (`_capture_mode = 'FREERUN'`).
     - Mặc định còn lại (Auto) → bật **Software Trigger** (`OFF → Software → ON`), `ImageNodeNum = 4`, `GrabStrategy = OneByOne` (`_capture_mode = 'SW_TRIGGER'`).
  5. **Timeout động:** Đọc `ExposureTime` thực tế và cập nhật `_retrieve_timeout_ms = max(80, int(exposure_ms) + 65)` (tự cộng thêm biên an toàn nếu phát hiện USB 2.0 `nbcdUSB < 0x0300`, VD `max(180, int(exposure_ms) + 140)` để không timeout giả ngay cả khi xưởng cắm nhầm cổng USB 2.0!).
  6. **Zero-Copy Convert giữ nguyên hệ màu RGB chuẩn dự án:**
     - Giữ `with self.buf_lock:` bao trọn `[TriggerSoftware → GetImageBuffer → Convert → FreeImageBuffer]`.
     - Luôn đặt `MV_CC_FreeImageBuffer(self.stOutFrame)` trong `finally`.
     - Dùng `np.ctypeslib.as_array` + `cv2.cvtColor` cho `Bayer*8` / `Mono8`; dùng `.copy()` cho `RGB8_Packed` / `BGR8_Packed`; và fallback `MV_CC_ConvertPixelType` dùng `frame_info.nFrameLen` (không hardcode `nWidth * nHeight`) cho `10/12-bit / YUV422`.
  7. **Sửa triệt để bug `core_plus_auto.py` & `Close_device()`:**
     - Fix `stGigEInfo.chSerialNumber`, `dict_device.clear()`, `chModelName` tra đúng theo `self.serial` (tránh `UnboundLocalError` khi `nDeviceNum == 0`).
     - `Close_device()` luôn `StopGrabbing()` → `CloseDevice()` → `DestroyHandle()` trong `try...finally`.

#### Trụ cột 2 — Chuẩn hóa Rising-Edge Trigger (`OFF → ON`) cho mọi loại PLC
- Trong `_run_trigger_from_activated_mode()`:
  1. Đọc giá trị thanh ghi trigger **TRƯỚC** `_try_acquire_key(key)` để luôn quan sát được nhịp hạ `1 → 0` ngay cả khi camera đang bận.
  2. Nếu `cur != on_val`: cập nhật `_last_trigger_state[key] = cur` rồi bỏ qua.
  3. Nếu `_last_trigger_state.get(key) == on_val`: bỏ qua (**chống double-trigger tuyệt đối kể cả khi PLC giữ mức `1`!**).
  4. Khi phát hiện cạnh lên `OFF → ON`:
     - Gọi `_try_acquire_key(key)`.
     - Nếu `False` (camera đang chụp): **GIỮ NGUYÊN `_last_trigger_state[key] = OFF`** để vòng poll kế tiếp sau 1–2 ms bắt lại ngay cạnh lên này (không làm rơi xung!).
     - Nếu `True`: đặt `_last_trigger_state[key] = on_val`, chỉ gọi `_off_camera_trigger(key)` nếu cấu hình `off` hợp lệ, rồi submit job.
  5. Trong khối `except`: chỉ gọi `self._release_key(key)` nếu cờ `acquired == True` (tránh nhả nhầm khóa của luồng đang chụp).

#### Trụ cột 3 — Pipeline Producer / Per-Camera Sequential Consumer kèm `cycle_id` Cách Ly
- Cho phép hỗ trợ cả 2 chế độ vận hành theo cấu hình máy (mặc định `ASYNC_PRODUCER_CONSUMER` cho cơ cấu nhanh, tùy chọn `SYNC_WAIT_AI` nếu cơ cấu bắt buộc chờ kết quả AI trước khi bật `ready=ON`):
  - **Producer (`_capture_producer_mode_auto`):**
    1. Đọc/tăng `current_count` (có bảo vệ `None` cho chế độ `PLC`/`PLC_TO_PC`).
    2. Xác định `cycle_id` hiện tại của `key` và cờ `is_last_shot = (shot_complete > 0 and current_count >= shot_complete)`.
    3. Thực thi `take_image()`:
       - `PRE` (`gate/busy/ready`) → `grab_with_retry(max_attempts=3, delay=0.005)` (chỉ soft-reset nếu vẫn `None`).
       - Trong **`finally`**: luôn ghi tín hiệu nhả an toàn (`busy=OFF, gate=OFF`; chỉ bật `ready=ON` khi chụp thành công, nếu chụp lỗi gọi `handle_camera_disconnect` để PLC biết camera lỗi chứ không bị treo!).
    4. Nếu `is_last_shot` (và chế độ đếm `PC` + `radioButton_reset`): chỉ reset **shot counter** (`self._counters[key] = 0`) và tăng `self._cycle_seq[key] += 1` (**TUYỆT ĐỐI KHÔNG xóa `_register_store` của `cycle_id` cũ!**).
    5. Đẩy gói job `(cycle_id, current_count, is_last_shot, raw_image, ...)` vào FIFO `Queue` riêng của `key`.
    6. `finally: self._release_key(key)` → camera sẵn sàng đón shot tiếp theo ngay sau ~25–45 ms!
  - **Per-Camera Sequential Consumer (1 thread duy nhất / camera `key`):**
    1. Lấy lần lượt từng job theo đúng thứ tự Shot `1 → 2 → ... → N`.
    2. Chạy `process_image_func(...)` tuần tự → 100% an toàn cho `Multi-Shot Aggregation` và mọi trạng thái model.
    3. Tích lũy thanh ghi vào kho **khóa theo `(key, cycle_id)`** → Sản phẩm #1 (Shot 12) và Sản phẩm #2 (Shot 1) **không bao giờ ghi đè hay xóa nhầm dữ liệu của nhau**!
    4. Nếu `is_last_shot` (hoặc `Single Frame`): pop toàn bộ thanh ghi của `(key, cycle_id)`, ghi toàn bộ thanh ghi NG/OK **trước** bằng `_write_plc_guaranteed(..., verify_readback=False hoặc True theo yêu cầu tốc độ)` rồi **cuối cùng mới ghi `complete = ON`**!
    5. Dọn sạch tất cả Consumer thread bằng sentinel `None` trong `stop_monitoring()`.

#### Trụ cột 4 — Đồng bộ Driver PLC & Watchdog Reconnect
- **`module_6/mitsubishi/initial.py`:** Bổ sung `_drain_socket_buffer()`, `_recv_line()`, kiểm tra `self.sock is None`, và log lỗi đồng bộ giống `module_6/keyence/initial.py`.
- **`module_3/camera_watchdog.py`:**
  - Sửa `cleanup_camera_device()` (`L98`) từ `getattr(op, 'cam', None)` thành `getattr(op, 'obj_cam', None) or getattr(op, 'cam', None)`.
  - Sau khi reconnect thành công (`L282-L286`), tự động gọi lại `set_index_user()` theo mode đang kích hoạt của camera đó để khôi phục đúng `UserSet`, `ExposureTime`, `TriggerMode` và `TriggerCacheEnable`.

#### Trụ cột 5 — Telemetry Chẩn Đoán Chuẩn Hóa Khi Cài Đặt Ở Máy Mới
Mỗi khi mở camera / nạp `UserSet` in 1 dòng log cấu trúc duy nhất:
```text
[HIK Cam] Ready | mode=SW_TRIGGER | link=USB(0x0300) | fmt=0x01080008 | Exp=5.00ms | FPS=60.0 | TriggerCache=True | timeout=80ms
```
Và khi frame chậm (`total > 45 ms`) hoặc lỗi:
```text
[HIK Cam SLOW] total=92.4ms (trig=0.6ms, wait=88.5ms, cvt=3.3ms, fmt=0x01080008, mode=SW_TRIGGER)
[HIK Cam FAIL] attempt=1/3 ret=0x80000007 wait=80.2ms (timeout=80ms, mode=SW_TRIGGER)
```
→ Kỹ sư chỉ cần nhìn đúng 2 dòng log này là xác định được lỗi trong **30 giây** (USB 2.0, Exposure cao, TriggerCache tắt, Hardware Trigger mất xung hay lỗi dây cáp).

---

## 5. Lộ Trình Triển Khai Đề Xuất (An Toàn, Không Ảnh Hưởng Luồng Hiện Tại)

Để giảm rủi ro tối đa trên máy đang chạy sản xuất, nên triển khai theo **3 Phase độc lập**, kiểm thử từng Phase bằng Unit Test (Mock Camera + Mock PLC) trước khi chạy máy thật:

1. **Phase 1 — Nâng cấp & Hợp nhất Driver Hikvision MVS + Watchdog (Tầng Camera):**
   - Nâng cấp `CamOperation_class.py` & `core_plus_auto.py` (Software Trigger + bảo toàn Hardware Trigger, `TriggerCacheEnable=True`, USB3 tuning + cảnh báo USB 2.0, timeout động, `buf_lock` + `finally FreeImageBuffer`, Zero-Copy giữ nguyên hệ màu RGB chuẩn dự án, telemetry log).
   - Vá bug `cleanup_camera_device` và khôi phục `UserSet` trong `camera_watchdog.py`.
   - **Kiểm thử:** Mock unit test cho `SW_TRIGGER`, bảo toàn `HW_TRIGGER`, `UserSetLoad`, bộ nhớ Zero-Copy (ghi đè buffer gốc kiểm tra không corrupt ảnh trả về), và test màu thực tế trên ảnh camera thật.
2. **Phase 2 — Nâng cấp Bắt Tay PLC & An toàn Pha `POST` (Tầng PLC):**
   - Nâng cấp Rising-Edge trigger (`OFF → ON`) + đọc PLC trước `_try_acquire_key` + giữ nguyên tùy chọn reset trigger khi có cấu hình `off`.
   - Đảm bảo `take_image()` luôn giải phóng tín hiệu an toàn trong `finally`, kiểm tra `None` ở `counter_shot()`, và bổ sung `_recv_line()`/`_drain_socket_buffer()` cho `mitsubishi/initial.py`.
   - Đảm bảo ghi thanh ghi kết quả NG hoàn tất trước khi bật `complete = ON`.
   - **Kiểm thử:** Unit test mô phỏng PLC giữ mức `trigger=1` qua nhiều vòng poll (0 double-trigger), mô phỏng camera lỗi giữa pha chụp (PLC không bị treo `busy=ON`).
3. **Phase 3 — Tách Producer / Per-Camera Sequential Consumer với `cycle_id` Cách Ly (Tầng Pipeline):**
   - Tách bộ tích lũy thanh ghi theo `(key, cycle_id)` để `_reset_shot_counter(key)` ở Producer **không bao giờ xóa nhầm** dữ liệu đang xử lý ở Consumer.
   - Hỗ trợ chuyển đổi mượt giữa `ASYNC_PRODUCER_CONSUMER` (cơ cấu multi-shot tốc độ cao) và `SYNC_WAIT_AI` (cơ cấu single-shot chờ AI xong mới bật `ready`).
   - Dọn sạch Consumer thread trong `stop_monitoring()`.
   - **Kiểm thử:** Unit test 24 shot liên tiếp (2 sản phẩm × 12 shot, sản phẩm #2 kích ngay trong lúc sản phẩm #1 đang chạy AI ở Shot 12) → xác nhận 0 mất shot, đúng thứ tự `1..12`, đúng 2 lần `complete`, thanh ghi NG sản phẩm #1 không bị sản phẩm #2 ghi đè.
