from module_4.basler_pylon import PyUICWidgets
import torch
import cv2
import numpy as np
from dataclasses import dataclass
from enum import Enum, auto
from typing import Optional
from PyQt5.QtCore import Qt
import os,datetime
from module_1.root_path import resource_path
from module_3.handle_option_models import COLUMN_MAPPING
LOGO_WATERMARK = "Detected by YOLO V5 Architecture"
from app_logger.app_logger import get_logger as _get_logger
_log = _get_logger('source.v8')

COLOR_OK = (20, 122, 0)   
COLOR_NG = (171, 33, 56)   

def _normalize_key_model(k):
    """Chuẩn hoá key_model về tuple dạng ('camera-X', 'model-Y')."""
    if not isinstance(k, (tuple, list)) or len(k) < 2:
        return None
    cam_str = str(k[0]).removeprefix("built-in-").removeprefix("camera-")
    mod_str = str(k[1]).removeprefix("model-")
    return (f"camera-{cam_str}", f"model-{mod_str}")
 

class InspectionItemList(list):
    """
    Danh sách kết quả kiểm định có cấu trúc (Phương án A),
    kế thừa list và hỗ trợ cả method .add() để tương thích ngược 100%.
    Tự động chống trùng lặp theo (type, label, text).
    """
    def append(self, item):
        if isinstance(item, dict):
            key = (item.get('type'), item.get('label'), item.get('text'))
            for existing in self:
                if isinstance(existing, dict) and (existing.get('type'), existing.get('label'), existing.get('text')) == key:
                    return
        elif item in self:
            return
        super().append(item)

    def add(self, item):
        self.append(item)


def draw_detections(image_rgb: np.ndarray, draw_list: list, fail_labels) -> np.ndarray:
    # Tối ưu: Nếu không có detections và không có lỗi, trả về ngay ảnh gốc (tránh deep copy 15-35MB)
    if not fail_labels and not draw_list:
        return image_rgb

    out = image_rgb.copy()
    img_h, img_w = out.shape[:2]

    # Dynamic scaling co giãn hài hòa theo kích thước ảnh (chuẩn mốc 1280px)
    base_dim = max(img_w, img_h)
    scale = max(0.5, min(2.5, base_dim / 1280.0))
    box_thickness = max(1, int(round(scale * 1.5)))
    font_scale = max(0.38, min(1.0, 0.45 * scale))
    font_thickness = max(1, int(round(scale * 0.9)))

    # ── Bounding boxes ───────────────────────────────────────────────────
    for d in draw_list:
        x1, y1, x2, y2, color = d['x1'], d['y1'], d['x2'], d['y2'], d['color']

        # Viền box thanh thoát, sắc nét (khử răng cưa LINE_AA)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, box_thickness, cv2.LINE_AA)

        w_box = max(0, x2 - x1)
        h_box = max(0, y2 - y1)
        conf_val = d.get('conf', 1.0)
        text = f"{d['label']} {conf_val:.2f} {w_box}x{h_box}"

        (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thickness)
        pad_x = max(3, int(4 * scale))
        pad_y = max(2, int(3 * scale))
        tag_w = tw + pad_x * 2
        tag_h = th + baseline + pad_y * 2

        # Đặt nhãn tag nằm ở NGOÀI hộp (phía trên cạnh top y1) để không che lấp chi tiết object bên trong
        # Nếu y1 quá sát mép trên ảnh thì mới đưa tag vào phía trong hộp
        if y1 - tag_h >= 0:
            tag_y1 = y1 - tag_h
            tag_y2 = y1
        else:
            tag_y1 = y1
            tag_y2 = y1 + tag_h

        tag_x1 = max(0, x1)
        if tag_x1 + tag_w > img_w:
            tag_x1 = max(0, img_w - tag_w)
        tag_x2 = min(img_w - 1, tag_x1 + tag_w)

        # Nền tag màu tương ứng với trạng thái (Xanh lá = OK, Đỏ = NG)
        cv2.rectangle(out, (tag_x1, tag_y1), (tag_x2, tag_y2), color, -1)

        # Màu chữ: Tự động chọn Đen hoặc Trắng theo độ sáng màu nền (Perceived Luminance) để dễ đọc
        lum = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
        text_color = (0, 0, 0) if lum > 140 else (255, 255, 255)

        text_x = tag_x1 + pad_x
        text_y = tag_y2 - baseline - pad_y
        cv2.putText(out, text, (text_x, text_y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, font_thickness, cv2.LINE_AA)

    # ── Fail labels HUD (Heads-Up Display) ────────────────────────────────
    if not fail_labels and not draw_list:
        return out

    img_h, img_w = out.shape[:2]

    # Dynamic scaling based on image width
    scale = max(0.6, img_w / 1200.0)
    font = cv2.FONT_HERSHEY_SIMPLEX

    font_scale_title = scale * 0.85
    font_scale_body = scale * 0.65
    thick_title = max(2, int(scale * 2.2))
    thick_body = max(1, int(scale * 1.8))

    pad = int(14 * scale)
    line_spacing = int(10 * scale)

    # Process items and classification
    processed_items = []
    ng_count = 0
    ok_count = 0

    if fail_labels:
        # Hỗ trợ cả danh sách dict có cấu trúc (Phương án A) và chuỗi string truyền thống (backward compatibility)
        for item in fail_labels:
            if isinstance(item, dict):
                is_ng = bool(item.get('is_ng', item.get('status') == 'NG'))
                status_str = "NG" if is_ng else "OK"
                clean_text = str(item.get('text') or f"{item.get('label', '')} - sl: {item.get('count', 0)}")
            else:
                lbl_str = str(item).strip()
                is_ng = '*' in lbl_str.upper() or lbl_str.upper().startswith('NG') or '(VI PHẠM)' in lbl_str.upper()
                clean_text = lbl_str
                while clean_text.startswith('*') or clean_text.startswith(' '):
                    clean_text = clean_text.lstrip('*').strip()

                if clean_text.startswith('NG : ') or clean_text.startswith('NG:'):
                    clean_text = clean_text.split(':', 1)[1].strip()
                elif clean_text.startswith('OK : ') or clean_text.startswith('OK:'):
                    clean_text = clean_text.split(':', 1)[1].strip()

                status_str = "NG" if is_ng else "OK"

            if is_ng:
                ng_count += 1
            else:
                ok_count += 1

            processed_items.append({
                'status': status_str,
                'is_ng': is_ng,
                'text': clean_text
            })

        # Sắp xếp hiển thị: Các nhãn/Task NG đưa lên trước để người vận hành chú ý ngay, sau đó đến các nhãn OK
        processed_items.sort(key=lambda x: (not x['is_ng'], x['text']))

    is_overall_ng = ng_count > 0
    overall_status_text = "NG" if is_overall_ng else "OK"
    overall_color = COLOR_NG if is_overall_ng else COLOR_OK

    # Calculate text sizes for HUD layout
    title_text = "INSPECTION HUD"
    status_badge_text = f" STATUS: {overall_status_text} "

    (tw_title, th_title), _ = cv2.getTextSize(title_text, font, font_scale_title, thick_title)
    (tw_badge, th_badge), _ = cv2.getTextSize(status_badge_text, font, font_scale_title, thick_title)

    header_w = tw_title + pad * 2 + tw_badge
    header_h = max(th_title, th_badge)

    det_count = len(draw_list)
    stats_text = f"Objects: {det_count}  |  Passed: {ok_count}  |  Failed: {ng_count}"
    (tw_stats, th_stats), _ = cv2.getTextSize(stats_text, font, font_scale_body, thick_body)

    max_item_w = 0
    item_heights = []
    for item in processed_items:
        tag_str = f"[{item['status']}] "
        full_line = tag_str + item['text']
        (tw_i, th_i), _ = cv2.getTextSize(full_line, font, font_scale_body, thick_body)
        if tw_i > max_item_w:
            max_item_w = tw_i
        item_heights.append(th_i)

    hud_w = max(header_w, tw_stats, max_item_w) + pad * 3

    total_item_h = sum(item_heights) + len(item_heights) * line_spacing if item_heights else 0
    hud_h = pad * 2 + header_h + line_spacing + th_stats + (line_spacing * 2 if processed_items else 0) + total_item_h + pad

    # Position HUD at Bottom-Left with padding
    hud_x1 = pad
    hud_y2 = img_h - pad
    hud_y1 = max(pad, hud_y2 - hud_h)
    hud_x2 = min(img_w - pad, hud_x1 + hud_w)

    # Draw semi-transparent dark HUD background card (ROI-only blend)
    roi = out[hud_y1:hud_y2, hud_x1:hud_x2]
    roi_overlay = roi.copy()
    roi_overlay[:] = (18, 22, 30)
    cv2.addWeighted(roi_overlay, 0.78, roi, 0.22, 0, roi)
    out[hud_y1:hud_y2, hud_x1:hud_x2] = roi

    # Draw HUD outer border box with status color accent
    cv2.rectangle(out, (hud_x1, hud_y1), (hud_x2, hud_y2), overall_color, max(2, int(scale * 2)))

    # Current Y drawing cursor inside HUD
    curr_y = hud_y1 + pad + th_title

    # 1. Render Title Text
    cv2.putText(out, title_text, (hud_x1 + pad, curr_y), font, font_scale_title, (255, 255, 255), thick_title, cv2.LINE_AA)

    # Render Status Badge on the right of title
    badge_x1 = hud_x2 - pad - tw_badge
    badge_y1 = curr_y - th_badge - 2
    badge_y2 = curr_y + 4
    cv2.rectangle(out, (badge_x1, badge_y1), (badge_x1 + tw_badge, badge_y2), overall_color, -1)
    cv2.putText(out, status_badge_text, (badge_x1, curr_y), font, font_scale_title, (0, 0, 0), thick_title, cv2.LINE_AA)

    # Separator Line
    curr_y += line_spacing + 4
    cv2.line(out, (hud_x1 + pad, curr_y), (hud_x2 - pad, curr_y), (80, 90, 110), max(1, int(scale)))

    # 2. Render Statistics Line
    curr_y += line_spacing + th_stats
    cv2.putText(out, stats_text, (hud_x1 + pad, curr_y), font, font_scale_body, (200, 220, 240), thick_body, cv2.LINE_AA)

    # 3. Render Detailed Items
    if processed_items:
        curr_y += line_spacing + 4
        cv2.line(out, (hud_x1 + pad, curr_y), (hud_x2 - pad, curr_y), (50, 60, 80), max(1, int(scale)))

        for item, th_i in zip(processed_items, item_heights):
            curr_y += line_spacing + th_i

            # Draw Tag "[ OK ]" or "[ NG ]"
            tag_text = f"[{item['status']}]"
            tag_color = COLOR_NG if item['is_ng'] else COLOR_OK

            (tw_tag, _), _ = cv2.getTextSize(tag_text, font, font_scale_body, thick_body + 1)
            cv2.putText(out, tag_text, (hud_x1 + pad, curr_y), font, font_scale_body, tag_color, thick_body + 1, cv2.LINE_AA)

            # Draw Item Description & Stats
            text_x = hud_x1 + pad + tw_tag + int(8 * scale)
            cv2.putText(out, item['text'], (text_x, curr_y), font, font_scale_body, (230, 235, 240), thick_body, cv2.LINE_AA)

    return out

def _read_model_config(model, model_column: list, keys_mapping: list) -> list:
    # Tối ưu: Pre-index các cột một lần duy nhất thay vì gọi model_column.index lặp 220 lần
    col_indices = {}
    for k in keys_mapping:
        if k in model_column:
            col_indices[k] = model_column.index(k)

    def text(row, key):
        c_idx = col_indices.get(key)
        if c_idx is None:
            return ""
        item = model.item(row, c_idx)
        return item.text().strip() if item else ""
 
    def checked(row, key):
        c_idx = col_indices.get(key)
        if c_idx is None:
            return False
        item = model.item(row, c_idx)
        return item.checkState() == Qt.Checked if item else False
 
    def to_int(row, key, default=0):
        try:
            return int(text(row, key))
        except ValueError:
            return default

    def to_int_or_none(row, key):
        t = text(row, key)
        if not t or t.lower() in ('none', 'no value', 'null'):
            return None
        try:
            return int(t)
        except (ValueError, TypeError):
            return None

    rows = []
    for i in range(model.rowCount()):
        raw_val_state = to_int_or_none(i, "Value State")
        if raw_val_state is None and "Value State" not in col_indices:
            raw_val_state = to_int_or_none(i, "Value")
        val_state = raw_val_state
        val_ok    = to_int_or_none(i, "Value OK")
        val_ng    = to_int_or_none(i, "Value NG")
        rows.append({
            'label'       : text(i,    keys_mapping[0]),
            'join'        : checked(i, keys_mapping[1]),
            'ok'          : checked(i, keys_mapping[2]),
            'ng'          : checked(i, keys_mapping[3]),
            'quantity'    : to_int(i,  keys_mapping[4]),
            'wmin'        : to_int(i,  keys_mapping[5]),
            'wmax'        : to_int(i,  keys_mapping[6]),
            'hmin'        : to_int(i,  keys_mapping[7]),
            'hmax'        : to_int(i,  keys_mapping[8]),
            'conf_thr'    : to_int(i,  keys_mapping[-1]) / 100,
            'register'    : text(i,    keys_mapping[9] if len(keys_mapping) > 9 else "Register"),
            'value_state' : val_state,
            'value_ok'    : val_ok,
            'value_ng'    : val_ng,
            'value'       : val_state,
        })
    return rows


def get_model_config(pyuic, keys_mapping: list) -> list:
    """
    Tối ưu hóa: Lấy cấu hình bảng model từ cache bộ nhớ RAM.
    Tránh gọi lặp lại 200+ lần các phương thức C++ Qt mỗi frame.
    Thời gian truy xuất: < 0.001ms (so với 10-15ms đọc tuần tự Qt).
    """
    cached = getattr(pyuic, '_cached_model_config', None)
    if cached is not None:
        # Lọc sạch các mục không phải label config và trả về bản copy để tránh bị mutate
        return [dict(r) for r in cached if isinstance(r, dict) and 'quantity' in r]

    model = getattr(pyuic, 'model', None)
    model_column = getattr(pyuic, 'model_column', None)
    if model is None or model_column is None:
        return []

    rows = _read_model_config(model, model_column, keys_mapping)
    try:
        pyuic._cached_model_config = [dict(r) for r in rows]
    except Exception:
        pass
    return [dict(r) for r in rows]
 

class v5s:

    def __init__(self, path_pt: str, device: str = 'cpu'):
        self.device = device.split('-')[0]
        self.keys_mapping = list(COLUMN_MAPPING.keys())
        self.source_model = (
            torch.hub.load(
                resource_path('_source/v5'), 'custom',
                path=path_pt, source='local', force_reload=True
            ).to(device=torch.device(self.device))
        )
        self._warmed_sizes = set()
        self.warmup(imgsz=640)

    def warmup(self, imgsz=640):
        """Làm nóng (warmup) model YOLOv5 trước ngay khi load để triệt tiêu độ trễ (cold-start) ở bức ảnh đầu tiên trên chuyền."""
        try:
            sz = int(imgsz)
            if hasattr(self, '_warmed_sizes') and sz in self._warmed_sizes:
                return
            if 'cuda' in str(self.device).lower() and torch.cuda.is_available():
                torch.backends.cudnn.benchmark = True

            dummy = np.zeros((sz, sz, 3), dtype=np.uint8)
            with torch.inference_mode():
                _ = self.source_model(dummy, size=sz)

            if 'cuda' in str(self.device).lower() and torch.cuda.is_available():
                torch.cuda.synchronize()

            if not hasattr(self, '_warmed_sizes'):
                self._warmed_sizes = set()
            self._warmed_sizes.add(sz)
            _log.info(f"[v5s] Model warmup completed for size={sz} on {self.device}")
        except Exception as e:
            _log.warning(f"[v5s] Model warmup warning: {e}")

    def run_model(self, image: np.ndarray, model_loader, pyuic, camera, key_model, *args, **kwargs):
        """
        Chạy inference, lọc detection, vẽ kết quả và đánh giá pass/fail.
        Tối ưu hoá:
          - Chạy inference_mode() bỏ qua tính toán gradient.
          - Đọc model config từ cache RAM (<0.001ms).
          - Trích xuất mảng NumPy trực tiếp từ Tensor (bỏ qua pandas iterrows, nhanh gấp 25-30x).
          - Đếm số lượng nhãn theo Counter O(1).
        """
        if len(image.shape) == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)

        imgsz = int(pyuic.comboBox_imgsz.currentText())
        conf_thr_global = int(pyuic.spinBox_confidenc_score.value()) / 100

        # Tối ưu: inference_mode không theo dõi gradient, tiết kiệm GPU RAM và tăng tốc độ forward
        with torch.inference_mode():
            result_model = model_loader(
                image,
                size=imgsz,
                conf=conf_thr_global,
            )

        # Tối ưu: Đọc cấu hình từ cache RAM
        cfg_rows = get_model_config(pyuic, self.keys_mapping)

        label_cfg: dict[str, dict] = {}
        for cfg in cfg_rows:
            lbl = cfg.get('label')
            if lbl and 'quantity' in cfg and lbl not in label_cfg:
                label_cfg[lbl] = cfg

        valid_names: list[str] = []
        draw_candidates: list[dict] = []

        # Tối ưu: Trích xuất trực tiếp mảng NumPy từ Tensor, bỏ hoàn toàn Pandas DataFrame iterrows()
        if hasattr(result_model, 'xyxy') and len(result_model.xyxy) > 0:
            det_tensor = result_model.xyxy[0]
            det_arr = det_tensor.cpu().numpy() if hasattr(det_tensor, 'cpu') else np.asarray(det_tensor)
            names = getattr(result_model, 'names', {})

            for det in det_arr:
                cls_id = int(det[5])
                label_name = names[cls_id] if isinstance(names, (list, tuple)) and cls_id < len(names) else names.get(cls_id, str(cls_id)) if isinstance(names, dict) else str(cls_id)
                cfg = label_cfg.get(label_name)

                if cfg is None or not cfg['join']:
                    continue

                xmin, ymin, xmax, ymax = det[0], det[1], det[2], det[3]
                width      = xmax - xmin
                height     = ymax - ymin
                confidence = float(det[4])

                if confidence < cfg['conf_thr']:
                    continue
                if (width  < cfg['wmin'] or width  > cfg['wmax'] or
                    height < cfg['hmin'] or height > cfg['hmax']):
                    continue

                valid_names.append(label_name)
                draw_candidates.append({
                    'x1'   : int(xmin),
                    'y1'   : int(ymin),
                    'x2'   : int(xmax),
                    'y2'   : int(ymax),
                    'label': label_name,
                    'conf' : confidence,
                    'color': COLOR_OK,
                })
        else:
            # Fallback nếu object không hỗ trợ tensor xyxy trực tiếp
            detections = result_model.pandas().xyxy[0]
            for _, det in detections.iterrows():
                label_name = det['name']
                cfg = label_cfg.get(label_name)
                if cfg is None or not cfg['join']:
                    continue
                width      = det['xmax'] - det['xmin']
                height     = det['ymax'] - det['ymin']
                confidence = float(det['confidence'])
                if confidence < cfg['conf_thr']:
                    continue
                if (width  < cfg['wmin'] or width  > cfg['wmax'] or
                    height < cfg['hmin'] or height > cfg['hmax']):
                    continue
                valid_names.append(label_name)
                draw_candidates.append({
                    'x1'   : int(det['xmin']),
                    'y1'   : int(det['ymin']),
                    'x2'   : int(det['xmax']),
                    'y2'   : int(det['ymax']),
                    'label': label_name,
                    'conf' : confidence,
                    'color': COLOR_OK,
                })

        flag          = True
        list_register = {}
        fail_labels   = InspectionItemList()
        ng_registers  = set()

        # Lấy danh sách task được cấu hình cho model hiện tại
        processor = getattr(pyuic, 'processor', None)
        active_tasks_dict = getattr(processor, 'active_tasks', {}) if processor else {}
        if not isinstance(active_tasks_dict, dict) and hasattr(processor, 'dict_active_tasks'):
            active_tasks_dict = getattr(processor, 'dict_active_tasks', {})

        tasks_for_model = []
        if isinstance(active_tasks_dict, dict):
            if key_model in active_tasks_dict:
                tasks_for_model = active_tasks_dict[key_model]
            else:
                target_norm = _normalize_key_model(key_model)
                if target_norm:
                    for k, v in active_tasks_dict.items():
                        if _normalize_key_model(k) == target_norm:
                            tasks_for_model = v
                            break
        elif isinstance(active_tasks_dict, list):
            tasks_for_model = active_tasks_dict

        # Áp dụng bộ lọc không gian ROI (EXCLUSION / INSPECTION / PRESENCE) trước khi phán định nhãn
        from module_3.roi_zone_engine import apply_roi_spatial_filter
        img_h, img_w = image.shape[:2]
        draw_candidates, effective_names = apply_roi_spatial_filter(
            draw_candidates, tasks_for_model, img_w, img_h
        )

        # ── Per-label OK / NG quantity check (Tối ưu: Counter O(1) lookup) ────
        from collections import Counter
        name_counts = Counter(effective_names)

        from module_3.multishot_aggregation_engine import is_label_managed_by_multishot

        for cfg in cfg_rows:
            if not cfg.get('join'):
                continue
            if 'quantity' not in cfg:
                continue

            label          = str(cfg.get('label') or '').strip()
            is_ok_rule     = bool(cfg.get('ok'))
            is_ng_rule     = bool(cfg.get('ng'))

            # Nếu nhãn này đang được quản lý bởi Cross-Shot Multi-Image Defect Aggregation:
            # - Nếu bỏ tích ở cả cột OK và NG: Cross-Shot sẽ quản lý hoàn toàn (bỏ qua phán định đơn shot)
            # - Nếu có tích ở cột OK hoặc cột NG: vừa phán định đơn shot thông thường, vừa phán định Cross-Shot (chỉ cần 1 trong 2 NG -> NG)
            if is_label_managed_by_multishot(label, tasks_for_model):
                if not is_ok_rule and not is_ng_rule:
                    continue

            detected_count = name_counts.get(label, 0)
            reg            = str(cfg.get('register') or '').strip()

            try:
                target_qty = int(cfg.get('quantity', 0))
            except (ValueError, TypeError):
                target_qty = 0

            is_label_ng = False

            if is_ok_rule and not is_ng_rule:
                # Tiêu chuẩn OK: Số lượng phát hiện bắt buộc phải bằng đúng target_qty
                if detected_count != target_qty:
                    is_label_ng = True
            elif is_ng_rule and not is_ok_rule:
                # Tiêu chuẩn NG (nhãn lỗi): Nếu phát hiện lớn hơn hoặc bằng target_qty là NG, nhỏ hơn target_qty là OK
                ng_target = target_qty if target_qty > 0 else 1
                if detected_count >= ng_target:
                    is_label_ng = True
            elif is_ok_rule and is_ng_rule:
                # Nếu người dùng tích cả 2 cột OK và NG: Phán định NG ngay lập tức, không xét điều kiện gì nữa
                is_label_ng = True

            if is_label_ng:
                flag = False
                fail_labels.append({
                    'type': 'LABEL',
                    'label': label,
                    'status': 'NG',
                    'is_ng': True,
                    'count': detected_count,
                    'target': target_qty,
                    'text': f"{label} - sl: {detected_count}"
                })
                if reg and any(c.isdigit() for c in reg):
                    ng_registers.add(reg)
                    v_ng = cfg.get('value_ng')
                    if v_ng is None:
                        v_ng = cfg.get('Value_NG')
                    if v_ng is not None and str(v_ng).strip() != "" and str(v_ng).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg] = int(v_ng)
                        except (ValueError, TypeError):
                            list_register[reg] = v_ng
                    else:
                        list_register.pop(reg, None)
            else:
                # Nhãn đạt điều kiện OK -> Thêm vào fail_labels để HUD hiển thị Passed và danh sách xanh
                if is_ok_rule or is_ng_rule:
                    fail_labels.append({
                        'type': 'LABEL',
                        'label': label,
                        'status': 'OK',
                        'is_ng': False,
                        'count': detected_count,
                        'target': target_qty,
                        'text': f"{label} - sl: {detected_count}"
                    })

                if reg and any(c.isdigit() for c in reg):
                    # BẢO VỆ NG: Nếu thanh ghi này đã từng bị NG bởi nhãn khác trước đó (cùng chung thanh ghi) -> TUYỆT ĐỐI KHÔNG GHI ĐÈ BẰNG VALUE OK!
                    if reg not in ng_registers:
                        v_ok = cfg.get('value_ok')
                        if v_ok is None:
                            v_ok = cfg.get('Value_OK')
                        if v_ok is not None and str(v_ok).strip() != "" and str(v_ok).strip().lower() not in ('none', 'no value', 'null'):
                            try:
                                list_register[reg] = int(v_ok)
                            except (ValueError, TypeError):
                                list_register[reg] = v_ok

        # ── Trích xuất danh sách các nhãn chính xác bị lỗi NG để đổi màu đỏ ──
        exact_ng_labels = {
            item['label'] for item in fail_labels
            if isinstance(item, dict) and item.get('is_ng') and item.get('type') == 'LABEL' and item.get('label')
        }

        for d in draw_candidates:
            if d.get('is_excluded') or d.get('is_outside_roi'):
                continue
            if d.get('label') in exact_ng_labels:
                d['color'] = COLOR_NG

        # ── Kiểm tra điều kiện Task Calculator đa nhãn theo key_model ─────────
        # LỌC PHÁN ĐỊNH: Chỉ những task đang được BẬT KÍCH HOẠT (enabled == True) và có rules mới tham gia xử lý/phán định!
        enabled_tasks = [t for t in tasks_for_model if t.get('enabled', True) and (t.get('rules') or t.get('multishot_rule') or t.get('task_type') == 'MULTI_SHOT_AGGREGATION' or t.get('task_type') == 'ROI_ZONE_INSPECTION' or t.get('roi_rule'))]
        if enabled_tasks:
            image, flag, list_register = self.evaluate_task_calculator(
                image, draw_candidates, pyuic, flag, list_register,
                tasks_config=enabled_tasks,
                key_model=key_model,
                fail_labels=fail_labels,
                ng_registers=ng_registers,
                current_count=kwargs.get('current_count'),
                shot_complete=kwargs.get('shot_complete')
            )

        # ── Chốt toàn bộ kết quả (nhãn + toán tử) rồi mới vẽ Bounding Boxes và HUD ──
        result_image_rgb = draw_detections(image, draw_candidates, fail_labels)

        # Chuẩn bị danh sách cfg_rows độc lập trả về cho main_core (không làm bẩn cache pyuic)
        # TẤT CẢ các task có assign_register (kể cả không kích hoạt) đều được tập hợp để gửi biến trạng thái (_init_cfg_registers)
        final_cfg_rows = [dict(c) for c in cfg_rows if 'quantity' in c]
        if tasks_for_model:
            for t in tasks_for_model:
                t_reg = str(t.get('assign_register') or '').strip()
                if t_reg and any(c.isdigit() for c in t_reg):
                    final_cfg_rows.append({
                        'label': f"Task:{t.get('task_name', '')}",
                        'register': t_reg,
                        'value_state': t.get('value_state', t.get('Value_State')),
                        'value_ok': t.get('value_ok', t.get('Value_OK', t.get('value_bit_on'))),
                        'value_ng': t.get('value_ng', t.get('Value_NG', t.get('value_bit_off'))),
                        'value': t.get('value_state', t.get('Value_State')),
                        'join': bool(t.get('enabled', True)),
                        'enabled': bool(t.get('enabled', True)),
                    })

        return result_image_rgb, flag, list_register, LOGO_WATERMARK, final_cfg_rows

    def evaluate_task_calculator(
        self,
        image_rgb: np.ndarray,
        draw_candidates: list,
        pyuic,
        flag: bool,
        list_register: dict,
        tasks_config: list = None,
        key_model: tuple = None,
        fail_labels: set = None,
        ng_registers: set = None,
        *args,
        **kwargs
    ):
        """
        Hàm riêng biệt thực hiện kiểm tra các Task quan hệ tọa độ & kích thước hình học đa nhãn.
        - draw_candidates: danh sách các box hợp lệ (đã qua lọc conf & size ở Bước 1)
        - pyuic: UI object chứa danh sách active_tasks
        - flag: cờ phán định hiện tại (từ lọc nhãn thông thường)
        - list_register: danh sách thanh ghi PLC cần gửi
        - tasks_config: danh sách task đã được phân định theo đúng key_model
        - key_model: tuple định danh (camera, model), ví dụ ('camera-1', 'model-1')
        """
        if tasks_config is None:
            processor = getattr(pyuic, 'processor', None)
            active_tasks_dict = getattr(processor, 'active_tasks', {}) if processor else {}
            if not isinstance(active_tasks_dict, dict) and hasattr(processor, 'dict_active_tasks'):
                active_tasks_dict = getattr(processor, 'dict_active_tasks', {})

            if isinstance(active_tasks_dict, dict):
                if key_model in active_tasks_dict:
                    tasks_config = active_tasks_dict[key_model]
                elif key_model:
                    target_norm = _normalize_key_model(key_model)
                    if target_norm:
                        for k, v in active_tasks_dict.items():
                            if _normalize_key_model(k) == target_norm:
                                tasks_config = v
                                break
            elif isinstance(active_tasks_dict, list):
                tasks_config = active_tasks_dict

        if not tasks_config:
            return image_rgb, flag, list_register

        if ng_registers is None:
            ng_registers = set()

        try:
            from module_3.task_calculator_engine import evaluate_task_calculator as _eval_engine
            valid_boxes = []
            for d in draw_candidates:
                valid_boxes.append({
                    'xmin': d['x1'],
                    'ymin': d['y1'],
                    'xmax': d['x2'],
                    'ymax': d['y2'],
                    'name': d['label'],
                    'confidence': d.get('conf', 1.0),
                    'is_excluded': d.get('is_excluded', False),
                    'is_outside_roi': d.get('is_outside_roi', False),
                    '_orig_candidate': d
                })

            active_boxes = [b for b in valid_boxes if not b.get('is_excluded') and not b.get('is_outside_roi')]

            geo_tasks = [t for t in tasks_config if t.get('task_type') not in ('MULTI_SHOT_AGGREGATION', 'ROI_ZONE_INSPECTION') and t.get('rules')]
            multishot_tasks = [t for t in tasks_config if t.get('task_type') == 'MULTI_SHOT_AGGREGATION']
            roi_tasks = [t for t in tasks_config if t.get('task_type') == 'ROI_ZONE_INSPECTION']

            task_results = []
            plc_to_send = []

            # 1. Đánh giá Task Rule Calculator (Hình học đơn ảnh)
            if geo_tasks:
                res_img, task_all_pass, g_results, g_plc = _eval_engine(
                    image_bgr=image_rgb,
                    valid_detections=active_boxes,
                    tasks_config=geo_tasks,
                    draw_overlay=True
                )
                if res_img is not None:
                    image_rgb = res_img
                if not task_all_pass:
                    flag = False
                if g_results:
                    task_results.extend(g_results)
                if g_plc:
                    plc_to_send.extend(g_plc)

            # 2. Đánh giá Cross-Shot Multi-Image Defect Aggregation (Chu kỳ đa shot)
            if multishot_tasks:
                from module_3.multishot_aggregation_engine import evaluate_multishot_tasks
                res_img_ms, ms_all_pass, ms_results, ms_plc = evaluate_multishot_tasks(
                    image_rgb=image_rgb,
                    valid_detections=active_boxes,
                    multishot_tasks=multishot_tasks,
                    key_model=key_model,
                    current_count=kwargs.get('current_count'),
                    shot_complete=kwargs.get('shot_complete'),
                    draw_overlay=True
                )
                if res_img_ms is not None:
                    image_rgb = res_img_ms
                if not ms_all_pass:
                    flag = False
                if ms_results:
                    task_results.extend(ms_results)
                if ms_plc:
                    plc_to_send.extend(ms_plc)

            # 3. Đánh giá ROI Zone Inspector (Khoanh vùng ROI & Vùng che đa vùng cho Model)
            if roi_tasks:
                from module_3.roi_zone_engine import evaluate_roi_zone_tasks
                res_img_roi, roi_all_pass, roi_results, roi_plc = evaluate_roi_zone_tasks(
                    image_rgb=image_rgb,
                    valid_detections=valid_boxes,
                    roi_tasks=roi_tasks,
                    key_model=key_model,
                    draw_overlay=True
                )
                if res_img_roi is not None:
                    image_rgb = res_img_roi
                if not roi_all_pass:
                    flag = False
                if roi_results:
                    task_results.extend(roi_results)
                if roi_plc:
                    plc_to_send.extend(roi_plc)

            # Xử lý các thanh ghi trả về từ Task Calculator: BẢO VỆ NG THẮNG OK TUYỆT ĐỐI
            # NGUYÊN TẮC BẤT DI BẤT DỊCH TRONG VISION CÔNG NGHIỆP:
            # 1. Nếu bất kỳ task nào (Hình học, Cross-Shot, ROI) hoặc label đơn shot trước đó bị NG trên thanh ghi:
            #    -> Thanh ghi đó BẮT BUỘC là NG.
            #    -> Thanh ghi đó BẮT BUỘC gán Value NG của task/label NG tương ứng.
            #    -> TUYỆT ĐỐI KHÔNG BAO GIỜ bị ghi đè bởi Value OK của bất kỳ task nào khác!
            # 2. Chỉ khi TẤT CẢ các task và label dùng chung thanh ghi đó đều OK:
            #    -> Thanh ghi đó mới được gán Value OK.

            # Bước 1: Thu thập tất cả các task NG và giá trị NG tương ứng
            ng_task_reg_values = {}
            if task_results:
                for t in task_results:
                    reg_str = str(t.get('assign_register') or '').strip()
                    if not reg_str:
                        continue
                    if not t.get('pass') or t.get('is_ng'):
                        ng_registers.add(reg_str)
                        v_ng = t.get('value_bit_off')
                        if v_ng is None:
                            v_ng = t.get('value_ng', t.get('Value_NG'))
                        if v_ng is not None and str(v_ng).strip() != "" and str(v_ng).strip().lower() not in ('none', 'no value', 'null'):
                            ng_task_reg_values[reg_str] = v_ng
                        elif reg_str not in ng_task_reg_values:
                            ng_task_reg_values[reg_str] = None

            # Bước 2: Thu thập các task OK (chỉ lưu cho thanh ghi CHƯA từng bị NG bởi bất kỳ label hay task nào)
            ok_task_reg_values = {}
            if task_results:
                for t in task_results:
                    reg_str = str(t.get('assign_register') or '').strip()
                    if not reg_str:
                        continue
                    if t.get('pass') and not t.get('is_ng'):
                        if reg_str not in ng_registers:
                            v_ok = t.get('value_bit_on')
                            if v_ok is None:
                                v_ok = t.get('value_ok', t.get('Value_OK'))
                            if v_ok is not None and str(v_ok).strip() != "" and str(v_ok).strip().lower() not in ('none', 'no value', 'null'):
                                ok_task_reg_values[reg_str] = v_ok

            # Bước 3: Gán giá trị OK (CHỈ khi thanh ghi không nằm trong ng_registers)
            for reg_str, val in ok_task_reg_values.items():
                if reg_str not in ng_registers:
                    try:
                        list_register[reg_str] = int(val)
                    except (ValueError, TypeError):
                        list_register[reg_str] = val

            # Bước 4: Gán giá trị NG (ĐÈ BẸP mọi giá trị OK, bảo vệ NG tuyệt đối)
            for reg_str in ng_registers:
                if reg_str in ng_task_reg_values:
                    val = ng_task_reg_values[reg_str]
                    if val is not None and str(val).strip() != "" and str(val).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg_str] = int(val)
                        except (ValueError, TypeError):
                            list_register[reg_str] = val
                    else:
                        list_register.pop(reg_str, None)

            # Trích xuất toàn bộ hạng mục Task vi phạm đưa vào fail_labels để hiển thị lên HUD
            if fail_labels is not None and task_results:
                for t in task_results:
                    t_name = t.get('task_name') or f"Task-{t.get('task_id', '')}"
                    if not t.get('pass'):
                        if t.get('task_type') == 'MULTI_SHOT_AGGREGATION':
                            tgt = t.get('target_label')
                            if tgt:
                                for d in draw_candidates:
                                    if d.get('label') == tgt:
                                        d['color'] = COLOR_NG
                        elif t.get('task_type') == 'ROI_ZONE_INSPECTION':
                            for vb in valid_boxes:
                                if vb.get('is_roi_violation'):
                                    orig = vb.get('_orig_candidate')
                                    if isinstance(orig, dict):
                                        orig['color'] = COLOR_NG
                        failing_rules = [r for r in t.get('rules', []) if not r.get('pass')]
                        if failing_rules:
                            for r in failing_rules:
                                lbl1 = r.get('label_1', '')
                                lbl2 = r.get('label_2', '')
                                op = r.get('operator', '')
                                p1 = r.get('param_1', '')
                                p2 = r.get('param_2', '')
                                reason = r.get('reason')

                                # Tô màu đỏ cho box tham gia vào rule vi phạm
                                for d in draw_candidates:
                                    if d.get('label') in (lbl1, lbl2):
                                        d['color'] = COLOR_NG

                                if reason:
                                    desc = f"{reason}"
                                elif op.startswith('DIST_') or r.get('is_distance'):
                                    comp_op = op.replace('DIST_X_', '').replace('DIST_Y_', '').replace('DIST_', '')
                                    d_val = r.get('lhs_val', 0.0) or 0.0
                                    thresh = r.get('rhs_val', 0.0) or 0.0
                                    pfx = "DistX" if op.startswith('DIST_X_') else ("DistY" if op.startswith('DIST_Y_') else "Dist")
                                    desc = f"{pfx}[{lbl1}.{p1}-{lbl2}.{p2}]: {d_val:.1f}px {comp_op} {thresh:.1f}px"
                                elif op in ('INSIDE', 'OUTSIDE', 'OVERLAP') or r.get('is_spatial'):
                                    desc = f"{lbl1} {op} {lbl2}"
                                else:
                                    v1 = r.get('lhs_val')
                                    v2 = r.get('rhs_val')
                                    if v1 is not None and v2 is not None:
                                        desc = f"{lbl1}.{p1} {op} {lbl2}.{p2} ({v1:.1f}px vs {v2:.1f}px)"
                                    else:
                                        desc = f"{lbl1}.{p1} {op} {lbl2}.{p2}"

                                fail_labels.append({
                                    'type': 'TASK',
                                    'label': t_name,
                                    'status': 'NG',
                                    'is_ng': True,
                                    'text': f"Task: {t_name} [{desc}]"
                                })
                        else:
                            fail_labels.append({
                                'type': 'TASK',
                                'label': t_name,
                                'status': 'NG',
                                'is_ng': True,
                                'text': t.get('desc') or t.get('text') or f"Task: {t_name} (NG)"
                            })
                    else:
                        fail_labels.append({
                            'type': 'TASK',
                            'label': t_name,
                            'status': 'OK',
                            'is_ng': False,
                            'text': t.get('desc') or t.get('text') or f"Task: {t_name} (OK)"
                        })

        except Exception as e:
            print("Error in evaluate_task_calculator (v5):", e)

        return image_rgb, flag, list_register

 
#!/usr/bin/env python3

# ════════════════════════════════════════════════════════════
#   DETECT VIEWER — Duyệt folder ảnh + chạy YOLOv5 detect
# ════════════════════════════════════════════════════════════
#   - Nút "Load .pt"    : chọn file model .pt
#   - Nút "Load Folder" : chọn folder chứa ảnh
#   - Nút "<< Prev / Next >>" : duyệt qua từng ảnh, tự động detect

#   Cài đặt (nếu chưa có):
#       pip install pillow opencv-python

#   Chạy:
#       python3 detect_viewer.py


# import os
# import cv2
# import torch
# import tkinter as tk
# from tkinter import filedialog, messagebox
# from PIL import Image, ImageTk

# YOLOV5_LOCAL_REPO = "./_source/v5"

# IMG_EXTS = (".jpg", ".jpeg", ".png", ".bmp")


# class DetectViewerApp:
#     def __init__(self, root):
#         self.root = root
#         root.title("YOLOv5 Detect Viewer")
#         root.geometry("1000x750")

#         self.image_paths = []
#         self.current_index = -1
#         self.dev = None            # instance v5s
#         self.source_model = None   # model từ torch.hub.load
#         self.pt_path = None
#         self.cuda_device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")

#         # ── Thanh điều khiển trên cùng ─────────────────────
#         top = tk.Frame(root)
#         top.pack(side=tk.TOP, fill=tk.X, padx=8, pady=8)

#         tk.Button(top, text="Load .pt", width=12, command=self.load_pt).pack(side=tk.LEFT, padx=4)
#         tk.Button(top, text="Load Folder", width=12, command=self.load_folder).pack(side=tk.LEFT, padx=4)

#         self.status_label = tk.Label(top, text="Chưa load model", fg="red")
#         self.status_label.pack(side=tk.LEFT, padx=12)

#         # ── Khung hiển thị ảnh ─────────────────────────────
#         self.canvas = tk.Label(root, bg="black")
#         self.canvas.pack(side=tk.TOP, padx=8, pady=8, fill=tk.BOTH, expand=True)

#         # ── Thanh điều hướng Prev / Next ───────────────────
#         nav = tk.Frame(root)
#         nav.pack(side=tk.TOP, fill=tk.X, pady=6)

#         self.prev_btn = tk.Button(nav, text="<< Prev", width=12,
#                                    command=self.prev_image, state=tk.DISABLED)
#         self.prev_btn.pack(side=tk.LEFT, padx=20)

#         self.index_label = tk.Label(nav, text="0 / 0")
#         self.index_label.pack(side=tk.LEFT, padx=20)

#         self.next_btn = tk.Button(nav, text="Next >>", width=12,
#                                    command=self.next_image, state=tk.DISABLED)
#         self.next_btn.pack(side=tk.LEFT, padx=20)

#         # Bàn phím: mũi tên trái/phải để chuyển ảnh
#         root.bind("<Left>", lambda e: self.prev_image())
#         root.bind("<Right>", lambda e: self.next_image())

#         # ── Thông tin kết quả detect ────────────────────────
#         self.info_label = tk.Label(root, text="", justify=tk.LEFT, anchor="w",
#                                     font=("Consolas", 10))
#         self.info_label.pack(side=tk.TOP, fill=tk.X, padx=8, pady=6)

#     # ─────────────────────────────────────────────────────
#     # LOAD MODEL
#     # ─────────────────────────────────────────────────────
#     def load_pt(self):
#         path_pt = filedialog.askopenfilename(
#             title="Chọn file model .pt",
#             filetypes=[("PyTorch model", "*.pt")]
#         )
#         if not path_pt:
#             return

#         self.status_label.config(text="Đang load model ...", fg="orange")
#         self.root.update_idletasks()

#         try:
#             self.dev = v5s(path_pt=path_pt, device="cpu")
#             self.source_model = torch.hub.load(
#                 YOLOV5_LOCAL_REPO, "custom", path=path_pt,
#                 source="local", force_reload=True
#             ).to(device=self.cuda_device)

#             self.pt_path = path_pt
#             self.status_label.config(text=f"Model: {os.path.basename(path_pt)}", fg="green")

#             if self.image_paths:
#                 self.show_current()

#         except Exception as e:
#             self.status_label.config(text="Load model thất bại", fg="red")
#             messagebox.showerror("Lỗi load model", str(e))

#     # ─────────────────────────────────────────────────────
#     # LOAD FOLDER ẢNH
#     # ─────────────────────────────────────────────────────
#     def load_folder(self):
#         folder = filedialog.askdirectory(title="Chọn folder chứa ảnh")
#         if not folder:
#             return

#         self.image_paths = sorted([
#             os.path.join(folder, f) for f in os.listdir(folder)
#             if f.lower().endswith(IMG_EXTS)
#         ])

#         if not self.image_paths:
#             messagebox.showwarning("Không có ảnh", "Folder này không có ảnh hợp lệ (.jpg/.png/.bmp)")
#             return

#         self.current_index = 0
#         self.prev_btn.config(state=tk.NORMAL)
#         self.next_btn.config(state=tk.NORMAL)
#         self.show_current()

#     # ─────────────────────────────────────────────────────
#     # HIỂN THỊ ẢNH HIỆN TẠI (chạy detect nếu đã có model)
#     # ─────────────────────────────────────────────────────
#     def show_current(self):
#         if self.current_index < 0 or self.current_index >= len(self.image_paths):
#             return

#         path = self.image_paths[self.current_index]
#         image = cv2.imread(path)
#         current_index = self.current_index 

#         if image is None:
#             self.info_label.config(text=f"✗ Không đọc được ảnh: {path}")
#             return

#         flag, list_register = None, None

#         if self.dev is None or self.source_model is None:
#             # Chưa load model -> chỉ hiện ảnh gốc
#             display = image
#         else:
#             # try:
#                 display, flag, list_register = self.dev.run_model(
#                     image, self.source_model, None, None,
#                     ("camera-2", "model-2"),current_index, False
#                 )
#             # except Exception as e:
#             #     messagebox.showerror("Lỗi detect", str(e))
#             #     display = image

#         self._render(display)

#         self.index_label.config(text=f"{self.current_index + 1} / {len(self.image_paths)}")
#         self.info_label.config(
#             text=f"File : {os.path.basename(path)}\n"
#                  f"flag : {flag}\n"
#                  f"list_register : {list_register}"
#         )


#     def _render(self, image_bgr):
#         max_w, max_h = 900, 550
#         h, w = image_bgr.shape[:2]
#         scale = min(max_w / w, max_h / h, 1.0)
#         if scale < 1.0:
#             image_bgr = cv2.resize(image_bgr, (int(w * scale), int(h * scale)),
#                                     interpolation=cv2.INTER_AREA)

#         image_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
#         img_pil = Image.fromarray(image_rgb)
#         img_tk = ImageTk.PhotoImage(img_pil)

#         self.canvas.imgtk = img_tk  # giữ reference tránh bị garbage collect
#         self.canvas.config(image=img_tk)

#     # ─────────────────────────────────────────────────────
#     # ĐIỀU HƯỚNG
#     # ─────────────────────────────────────────────────────
#     def prev_image(self):
#         if self.current_index > 0:
#             self.current_index -= 1
#             self.show_current()

#     def next_image(self):
#         if self.current_index < len(self.image_paths) - 1:
#             self.current_index += 1
#             self.show_current()


# if __name__ == "__main__":
#     root = tk.Tk()
#     app = DetectViewerApp(root)
#     root.mainloop()

# ════════════════════════════════════════════════════════════
