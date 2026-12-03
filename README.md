# AI Vision Pro Inspector — Hướng Dẫn Sử Dụng Nhanh

## 1. Giới thiệu
**AI Vision Pro Inspector** là phần mềm kiểm tra chất lượng sản phẩm công nghiệp ứng dụng thị giác máy tính và AI (**YOLOv5 / YOLOv8**), hỗ trợ:
- **Camera công nghiệp:** Basler (Pylon), Hikvision (MVS) và Omron (StcViewer).
- **Giao tiếp PLC:** Keyence, Mitsubishi, Omron qua Ethernet Socket.

---

## 2. Khởi động & Xác thực bản quyền
1. Nếu được Admin cung cấp USB KEY, Hãy cắm **USB License Key** đã được Administrator đăng ký vào máy tính, .
2. Nhấn đúp biểu tượng **MBC AI Vision Inspector** trên màn hình Desktop.
3. Chờ thanh tiến trình khởi động hoàn tất (hệ thống tự động kết nối MySQL, kiểm tra bản quyền, khởi tạo Camera & PLC).
4. **Trường hợp chưa có USB License Key và không có mật khẩu Developer:**
   - Mở phần mềm lên, Khi hộp thoại *Yêu cầu USB license Key* xuất hiện, nhấn nút **"Không có USB License Key?"** và nhập mã xác thực do Administrator cung cấp để mở khóa sử dụng cho phiên hiện tại *(lưu ý: cần nhập lại mỗi lần mở phần mềm)*. Mã xác thực: 6c020b07f11d7ca75f0074ff7378db0ae2de5d751536c810ed89c5e8268b8821
---

## 3. Quy trình vận hành cơ bản

### Bước 1: Import cấu hình và model đã setup sẵn (`VisionBackup_20261015_144912.zip`)
*(Thực hiện 1 lần trên máy mới để nạp sẵn toàn bộ Item Code, thông số và Model Weights)*
1. Trên thanh menu chính, chọn **Tools → Data Import**.
2. Nhập pass Administrator : 123123
3. Giữ tùy chọn mặc định đầu tiên (**Import from Dump Project Folder**), bấm biểu tượng thư mục (`📁`) và chọn file **`VisionBackup_20261015_144912.zip`**.
4. Bấm **`Load Folder Contents`** để hệ thống tự động giải nén và hiển thị danh sách Mã Hàng/bảng dữ liệu trong gói cài đặt backup.
5. Tích chọn các MÃ HÀNG cần nạp, bấm **`Start Import`** và chờ quá trình hoàn tất.
6. Khởi động lại phần mềm để áp dụng toàn bộ dữ liệu vừa import.

### Bước 2: Chọn mã hàng (Item Code) & chế độ chạy
- **Chế độ Auto:** Phần mềm tự động tải cấu hình đã import từ (`VisionBackup_20261015_144912.zip`), nếu đã vào chế độ **Chế độ Manual:** và chọn tay **Item Code** 
- **Chế độ Manual:** Người vận hành tự chọn **Item Code** từ cấu hình đã import từ (`VisionBackup_20261015_144912.zip`), bật giao diện và thao tác chụp/kiểm tra thủ công từng ảnh (dùng khi căn chỉnh hoặc test không có phần cứng PLC/Camera).


## 3. Tóm tắt các menu chính

| Menu | Chức năng chính |
| :--- | :--- |
| **Systems** | Cấu hình kết nối MySQL/PLC, quản lý tín hiệu Reset / Close tự động từ PLC, khởi động lại hoặc thoát phần mềm. |
| **Create Device** | Cài đặt Camera, quản lý Item Code, nạp Model AI và cấu hình thông số kiểm tra. |
| **Users and Group** | Cấu hình quản trị, tạo/xóa tài khoản người dùng và quản lý **USB Hardware Key** *(yêu cầu quyền Admin/Developer)*. |
| **Tools** | Xuất / Nhập dữ liệu cấu hình (**Data Export / Data Import**), mở trình chỉnh sửa cấu hình (**Scripts Editor**). |
| **Monitor / Help** | Xem tổng quan hiệu năng hệ thống (CPU, RAM, GPU), tóm tắt trạng thái kết nối PLC/DB và thông tin phiên bản. |

---

## 5. Phím tắt & Lưu ý vận hành
- **`F11`**: Bật / tắt chế độ toàn màn hình (Full Screen).
- **`Esc`**: Thoát chế độ toàn màn hình về cửa sổ phóng to.
- **Không rút USB License Key** trong lúc máy đang vận hành (nếu rút ra, phần mềm sẽ tạm dừng kiểm tra và yêu cầu cắm lại).
- Luôn đóng phần mềm bằng nút đóng trên giao diện để đảm bảo giải phóng Camera và ngắt kết nối PLC an toàn.
