# -*- coding: utf-8 -*-
"""
Module: _source/v8/v8_seg.py
Mục đích: Engine suy luận độc lập cho Ultralytics YOLO Instance Segmentation (task='segment').
Hoàn toàn tách biệt với _source/v8/v8.py, _source/v5/v5.py và _source/v8/v8_obb.py (ZERO-TOUCH).
Tuân thủ đúng hợp đồng đầu ra 5 phần tử:
    (result_image_rgb, flag, list_register, LOGO_WATERMARK, final_cfg_rows)
để chạy trộn lẫn tùy ý với Bounding Box và OBB trên cùng 1 Camera.
"""

import os
import sys
import time
import unicodedata
from collections import Counter

ultralytics_path = os.path.abspath(os.path.join(os.path.dirname(__file__), 'ultralytics'))
if ultralytics_path not in sys.path:
    sys.path.insert(0, ultralytics_path)

import cv2
import numpy as np
import torch
from ultralytics import YOLO

from _source.v5.v5 import (
    get_model_config,
    COLOR_OK,
    COLOR_NG,
    _normalize_key_model,
    InspectionItemList,
)
from module_3.handle_option_models import COLUMN_MAPPING
from module_3.seg_task_engine import (
    compute_polygon_metrics,
    apply_seg_roi_spatial_filter,
    is_label_managed_by_seg_presence,
    evaluate_seg_tasks,
)
from app_logger.app_logger import get_logger as _get_logger

_log = _get_logger('source.v8_seg')

LOGO_WATERMARK = "Detected by Ultralytics Segmentation Engine"


def _to_ascii_hud(text: str) -> str:
    """Chuyển chuỗi tiếng Việt / ký tự đặc biệt sang ASCII sạch để cv2.putText không hiển thị ???"""
    if not text:
        return ""
    s = str(text)
    for src, dst in (
        ("đ", "d"), ("Đ", "D"),
        ("°", "deg"), ("²", "2"), ("³", "3"),
        ("≥", ">="), ("≤", "<="), ("≠", "!="),
        ("×", "x"), ("÷", "/"), ("→", "->"),
        ("∩", "&"), ("∪", "|"), ("±", "+/-"), ("Δ", "d"),
    ):
        s = s.replace(src, dst)
    norm = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in norm if not unicodedata.combining(ch) and 32 <= ord(ch) <= 126)


def _lookup_tasks_in_dict(tasks_dict, key_model):
    if isinstance(tasks_dict, list):
        return tasks_dict
    if not isinstance(tasks_dict, dict) or not tasks_dict:
        return []
    if key_model in tasks_dict and tasks_dict[key_model]:
        return tasks_dict[key_model]
    target_norm = _normalize_key_model(key_model)
    if target_norm:
        for k, v in tasks_dict.items():
            if _normalize_key_model(k) == target_norm and v:
                return v
    return []


def _resolve_tasks_for_model(processor, key_model) -> list:
    """Tra cứu danh sách Task active cho key_model trên cả processor.active_tasks lẫn Process_Model.dict_active_tasks."""
    sources = []
    if processor is not None:
        sources.append(getattr(processor, 'active_tasks', None))
        sources.append(getattr(processor, 'dict_active_tasks', None))
    try:
        from module_3.handle_option_models import Process_Model
        sources.append(getattr(Process_Model, 'dict_active_tasks', None))
    except Exception:
        pass
    for src in sources:
        found = _lookup_tasks_in_dict(src, key_model)
        if found:
            return found
    return []


def _render_inspection_hud(
    out: np.ndarray,
    draw_list: list,
    fail_labels,
    title_text: str = "INSPECTION HUD (SEG)",
    hud_mode: str = "Show HUD",
    max_height_ratio: float = 0.45,
) -> np.ndarray:
    """Vẽ bảng INSPECTION HUD gọn đa cột dùng chung (bottom-left card)."""
    from module_3.hud_renderer import render_compact_inspection_hud
    return render_compact_inspection_hud(
        out,
        draw_list,
        fail_labels,
        title_text=title_text,
        hud_mode=hud_mode,
        max_height_ratio=max_height_ratio,
        copy_image=False,
    )


def draw_seg_detections(
    image_rgb: np.ndarray,
    draw_list: list,
    fail_labels=None,
    overlay_alpha: float = 0.35,
    draw_contour: bool = True,
    draw_bbox: bool = False,
    hud_mode: str = "Show HUD",
    out_meta: dict = None,
) -> np.ndarray:
    """
    Vẽ kết quả Segmentation trực quan trên ảnh RGB (tối ưu tốc độ bằng blend cục bộ theo ROI của từng mask):
      - Phủ lớp mask bán trong suốt (alpha blend).
      - Vẽ viền contour sắc nét (LINE_AA) và tùy chọn khung bao AABB.
      - Gắn tag hiển thị nhãn + độ tin cậy + diện tích thực (px²).
      - Vẽ HUD tổng hợp OK/NG.
    """
    out = image_rgb.copy()
    img_h, img_w = out.shape[:2]
    alpha = max(0.0, min(0.9, float(overlay_alpha)))

    base_dim = max(img_w, img_h)
    scale = max(0.5, min(2.5, base_dim / 1280.0))
    contour_th = max(2, int(round(scale * 1.8)))
    font_scale = max(0.40, min(1.0, 0.46 * scale))
    font_thickness = max(1, int(round(scale * 1.0)))

    for d in draw_list:
        color = d.get('color', COLOR_OK)
        poly = d.get('mask_poly')
        x1, y1, x2, y2 = int(d['x1']), int(d['y1']), int(d['x2']), int(d['y2'])

        if poly is not None and len(poly) >= 3:
            pts = np.asarray(poly, dtype=np.int32).reshape((-1, 2))
            bx1 = max(0, int(np.min(pts[:, 0])))
            by1 = max(0, int(np.min(pts[:, 1])))
            bx2 = min(img_w, int(np.max(pts[:, 0])) + 1)
            by2 = min(img_h, int(np.max(pts[:, 1])) + 1)
            if alpha > 0.01 and bx2 > bx1 and by2 > by1:
                roi_crop = out[by1:by2, bx1:bx2]
                local_pts = (pts - np.array([[bx1, by1]], dtype=np.int32)).reshape((-1, 1, 2))
                mask_bin = np.zeros((by2 - by1, bx2 - bx1), dtype=np.uint8)
                cv2.fillPoly(mask_bin, [local_pts], 1)
                idx_m = mask_bin == 1
                if np.any(idx_m):
                    col_arr = np.array(color, dtype=np.float32)
                    roi_crop[idx_m] = (
                        roi_crop[idx_m].astype(np.float32) * (1.0 - alpha) + col_arr * alpha
                    ).astype(np.uint8)
            if draw_contour:
                cv2.polylines(out, [pts.reshape((-1, 1, 2))], True, color, contour_th, cv2.LINE_AA)
            top_idx = int(np.argmin(pts[:, 1]))
            tag_anchor_x, tag_anchor_y = int(pts[top_idx, 0]), int(pts[top_idx, 1])
        else:
            cv2.rectangle(out, (x1, y1), (x2, y2), color, contour_th, cv2.LINE_AA)
            tag_anchor_x, tag_anchor_y = x1, y1

        if draw_bbox:
            cv2.rectangle(out, (x1, y1), (x2, y2), color, max(1, contour_th - 1), cv2.LINE_AA)

        conf_val = float(d.get('conf', 1.0))
        area_val = int(round(float(d.get('mask_area', 0.0))))
        text = f"{d['label']} {conf_val:.2f} S={area_val}px2"
        if d.get('seg_ng'):
            text += " [NG]"

        (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, font_thickness)
        pad_x = max(3, int(4 * scale))
        pad_y = max(2, int(3 * scale))
        tag_w = tw + pad_x * 2
        tag_h = th + baseline + pad_y * 2

        if tag_anchor_y - tag_h >= 0:
            tag_y1, tag_y2 = tag_anchor_y - tag_h, tag_anchor_y
        else:
            tag_y1, tag_y2 = max(0, tag_anchor_y), min(img_h - 1, max(0, tag_anchor_y) + tag_h)

        tag_x1 = max(0, min(tag_anchor_x, img_w - tag_w))
        tag_x2 = min(img_w - 1, tag_x1 + tag_w)
        cv2.rectangle(out, (tag_x1, tag_y1), (tag_x2, tag_y2), color, -1)

        lum = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
        text_color = (0, 0, 0) if lum > 140 else (255, 255, 255)
        cv2.putText(
            out, text, (tag_x1 + pad_x, tag_y2 - baseline - pad_y),
            cv2.FONT_HERSHEY_SIMPLEX, font_scale, text_color, font_thickness, cv2.LINE_AA,
        )

    if isinstance(out_meta, dict):
        out_meta['no_hud_img'] = out.copy()

    # Bảng INSPECTION HUD góc dưới trái (gọn đa cột, đồng bộ phong cách hệ thống chính)
    out = _render_inspection_hud(out, draw_list, fail_labels, title_text="INSPECTION HUD (SEG)", hud_mode=hud_mode)
    return out


class v8_seg:
    """Engine suy luận độc lập cho Ultralytics YOLOv8/11/12 Segmentation (task='segment')."""

    def __init__(self, model_path: str, device: str, imgsz: int = 640, conf: float = 0.25):
        self.device = str(device or 'cpu').split('-')[0].strip()
        self.model = YOLO(model_path, task='segment').to(device=self.device)
        self.keys_mapping = list(COLUMN_MAPPING.keys())
        self._warmed_sizes = set()
        self.warmup(imgsz=imgsz, conf=conf)

    def warmup(self, imgsz: int = 640, conf: float = 0.25):
        try:
            sz = int(imgsz)
            conf_val = float(conf) if conf is not None else 0.25
            if sz in self._warmed_sizes:
                return

            t0 = time.perf_counter()
            is_cuda = 'cuda' in self.device.lower() and torch.cuda.is_available()
            if is_cuda:
                torch.backends.cudnn.benchmark = False

            shapes_to_warm = [
                (sz, sz),
                (max(32, (int(sz * 3 // 4) // 32) * 32), sz),
                (max(32, (int(sz * 4 // 5) // 32) * 32), sz),
                (max(32, (int(sz * 9 // 16) // 32) * 32), sz),
            ]
            unique_shapes = []
            for shp in shapes_to_warm:
                if shp not in unique_shapes:
                    unique_shapes.append(shp)

            with torch.inference_mode():
                for bh, bw in unique_shapes:
                    black_img = np.zeros((bh, bw, 3), dtype=np.uint8)
                    res = self.model(
                        black_img,
                        imgsz=sz,
                        conf=conf_val,
                        device=self.device,
                        verbose=False,
                    )
                    if res and len(res) > 0 and getattr(res[0], 'boxes', None) is not None:
                        _ = res[0].boxes.xyxy.cpu().numpy()
                        _ = res[0].boxes.cls.cpu().numpy()
                        _ = res[0].boxes.conf.cpu().numpy()

            if is_cuda:
                torch.cuda.synchronize()

            self._warmed_sizes.add(sz)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            _log.info(
                "[v8_seg] Black-image warmup completed for imgsz=%s (%d shapes) on %s in %.1f ms",
                sz, len(unique_shapes), self.device, elapsed_ms,
            )
        except Exception as e:
            _log.warning("[v8_seg] Model warmup warning: %s", e)

    def run_model(self, image: np.ndarray, model_loader, pyuic, camera, key_model, *args, **kwargs):
        if len(image.shape) == 2:
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)

        imgsz = int(pyuic.comboBox_imgsz.currentText())
        conf_thr_global = int(pyuic.spinBox_confidenc_score.value()) / 100.0

        # Chuyển RGB -> BGR cho Ultralytics (giữ nguyên `image` gốc RGB để vẽ & hiển thị UI)
        image_bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

        with torch.inference_mode():
            results = model_loader(
                image_bgr,
                imgsz=imgsz,
                conf=conf_thr_global,
                device=self.device,
                verbose=False,
            )

        r0 = results[0]
        boxes = getattr(r0, 'boxes', None)
        masks = getattr(r0, 'masks', None)
        names = getattr(r0, 'names', None) or getattr(model_loader, 'names', {})

        cfg_rows = get_model_config(pyuic, self.keys_mapping)
        label_cfg = {}
        for cfg in cfg_rows:
            lbl = cfg.get('label')
            if lbl and 'quantity' in cfg and lbl not in label_cfg:
                label_cfg[lbl] = cfg

        draw_candidates = []
        if boxes is not None and len(boxes) > 0:
            xyxy_arr = boxes.xyxy.cpu().numpy()
            cls_arr = boxes.cls.cpu().numpy()
            conf_arr = boxes.conf.cpu().numpy()
            masks_xy = list(masks.xy) if (masks is not None and hasattr(masks, 'xy') and masks.xy is not None) else []

            for i in range(len(cls_arr)):
                cls_id = int(cls_arr[i])
                if isinstance(names, (list, tuple)) and cls_id < len(names):
                    label_name = str(names[cls_id])
                elif isinstance(names, dict):
                    label_name = str(names.get(cls_id, cls_id))
                else:
                    label_name = str(cls_id)

                cfg = label_cfg.get(label_name)
                if cfg is None or not cfg['join']:
                    continue

                xmin, ymin, xmax, ymax = [float(v) for v in xyxy_arr[i]]
                width = xmax - xmin
                height = ymax - ymin
                confidence = float(conf_arr[i])

                if confidence < cfg['conf_thr']:
                    continue
                if (width < cfg['wmin'] or width > cfg['wmax'] or
                        height < cfg['hmin'] or height > cfg['hmax']):
                    continue

                poly_raw = masks_xy[i] if i < len(masks_xy) else None
                metrics = compute_polygon_metrics(poly_raw, (xmin, ymin, xmax, ymax))
                poly_list = poly_raw.tolist() if (poly_raw is not None and len(poly_raw) >= 3) else None

                draw_candidates.append({
                    'task_type': 'segment',
                    'x1': int(xmin),
                    'y1': int(ymin),
                    'x2': int(xmax),
                    'y2': int(ymax),
                    'cx': metrics['cx'],
                    'cy': metrics['cy'],
                    'mask_poly': poly_list,
                    'mask_area': metrics['mask_area'],
                    'mask_perimeter': metrics['mask_perimeter'],
                    'fill_ratio': metrics['fill_ratio'],
                    'circularity': metrics['circularity'],
                    'label': label_name,
                    'conf': confidence,
                    'color': COLOR_OK,
                })

        flag = True
        list_register = {}
        fail_labels = InspectionItemList()
        ng_registers = set()

        # Lấy danh sách Task SEG_INSPECTION của riêng Model hiện tại (kiểm tra cả processor.active_tasks & Process_Model.dict_active_tasks)
        processor = getattr(pyuic, 'processor', None)
        tasks_for_model = _resolve_tasks_for_model(processor, key_model)

        seg_tasks = [
            t for t in tasks_for_model
            if t.get('enabled', True) and t.get('task_type') == 'SEG_INSPECTION'
        ]

        # Bước 1: Bộ lọc không gian Mask ROI trước khi đếm bảng Parameters
        img_h, img_w = image.shape[:2]
        draw_candidates, effective_names = apply_seg_roi_spatial_filter(
            draw_candidates, seg_tasks, img_w, img_h
        )
        name_counts = Counter(effective_names)

        # Bước 2: Đánh giá bảng Parameters + bảo vệ thanh ghi NG
        for cfg in cfg_rows:
            if not cfg.get('join') or 'quantity' not in cfg:
                continue
            label = str(cfg.get('label') or '').strip()
            is_ok_rule = bool(cfg.get('ok'))
            is_ng_rule = bool(cfg.get('ng'))

            if is_label_managed_by_seg_presence(label, seg_tasks):
                continue

            detected_count = name_counts.get(label, 0)
            reg = str(cfg.get('register') or '').strip()
            try:
                target_qty = int(cfg.get('quantity', 0))
            except (ValueError, TypeError):
                target_qty = 0

            is_label_ng = False
            if is_ok_rule and not is_ng_rule:
                if detected_count != target_qty:
                    is_label_ng = True
            elif is_ng_rule and not is_ok_rule:
                ng_target = target_qty if target_qty > 0 else 1
                if detected_count >= ng_target:
                    is_label_ng = True
            elif is_ok_rule and is_ng_rule:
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
                    'text': f"{label} - sl: {detected_count}",
                })
                if reg and any(c.isdigit() for c in reg):
                    ng_registers.add(reg)
                    v_ng = cfg.get('value_ng', cfg.get('Value_NG'))
                    if v_ng is not None and str(v_ng).strip() != '' and str(v_ng).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg] = int(v_ng)
                        except (ValueError, TypeError):
                            list_register[reg] = v_ng
                    else:
                        list_register.pop(reg, None)
            else:
                # Luôn hiển thị nhánh đơn nhãn (cả khi OK=0, NG=0 miễn Join=True) kèm số lượng thực tế lên HUD
                fail_labels.append({
                    'type': 'LABEL',
                    'label': label,
                    'status': 'OK',
                    'is_ng': False,
                    'count': detected_count,
                    'target': target_qty,
                    'text': f"{label} - sl: {detected_count}",
                })
                if reg and any(c.isdigit() for c in reg) and reg not in ng_registers:
                    v_ok = cfg.get('value_ok', cfg.get('Value_OK'))
                    if v_ok is not None and str(v_ok).strip() != '' and str(v_ok).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg] = int(v_ok)
                        except (ValueError, TypeError):
                            list_register[reg] = v_ok

        exact_ng_labels = {
            item['label'] for item in fail_labels
            if isinstance(item, dict) and item.get('is_ng') and item.get('type') == 'LABEL' and item.get('label')
        }
        for d in draw_candidates:
            if d.get('is_excluded') or d.get('is_outside_roi'):
                continue
            if d.get('label') in exact_ng_labels:
                d['color'] = COLOR_NG

        # Bước 3: Chạy Task SEG_INSPECTION (Area + S(A) vs S(B)/k + Coverage + Mask ROI)
        overlay_alpha = 0.35
        draw_contour = True
        draw_bbox = False
        if seg_tasks:
            first_cfg = seg_tasks[0].get('seg_rule') or {}
            overlay_alpha = float(first_cfg.get('overlay_alpha', 0.35))
            draw_contour = bool(first_cfg.get('draw_contour', True))
            draw_bbox = bool(first_cfg.get('draw_bbox', False))

            image, seg_pass, seg_results, seg_plc = evaluate_seg_tasks(
                image, draw_candidates, seg_tasks, key_model=key_model, draw_overlay=True
            )
            if not seg_pass:
                flag = False

            for tres in seg_results:
                t_ok = bool(tres.get('passed', True))
                t_name = tres.get('task_name', 'Seg Task')
                t_hud_items = tres.get('hud_items') or []
                if t_hud_items:
                    for hi in t_hud_items:
                        fail_labels.append(hi)
                else:
                    det_str = "; ".join(tres.get('details') or [])
                    fail_labels.append({
                        'type': 'SEG_TASK',
                        'label': t_name,
                        'status': 'OK' if t_ok else 'NG',
                        'is_ng': not t_ok,
                        'text': f"{t_name}: {'OK' if t_ok else 'NG'}" + (f" ({det_str})" if det_str else ""),
                    })

            # BẢO VỆ CHỐNG GHI ĐÈ NG (NG LUÔN WIN) theo từng Task độc lập:
            # - Nếu Task này NG => đánh dấu reg vào ng_registers và GHI ĐÈ value_ng (thắng mọi OK trước đó).
            # - Nếu Task này OK => TUYỆT ĐỐI KHÔNG ghi đè nếu reg đã nằm trong ng_registers (từ Nhãn hoặc Task khác).
            for tres in seg_results:
                reg = str(tres.get('register') or '').strip()
                if not reg or not any(c.isdigit() for c in reg):
                    continue
                t_ok = bool(tres.get('passed', True))
                if not t_ok:
                    ng_registers.add(reg)
                    v_ng = tres.get('value_ng')
                    if v_ng is not None and str(v_ng).strip() != '' and str(v_ng).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg] = int(v_ng)
                        except (ValueError, TypeError):
                            list_register[reg] = v_ng
                    else:
                        list_register.pop(reg, None)
                elif reg not in ng_registers:
                    v_ok = tres.get('value_ok')
                    if v_ok is not None and str(v_ok).strip() != '' and str(v_ok).strip().lower() not in ('none', 'no value', 'null'):
                        try:
                            list_register[reg] = int(v_ok)
                        except (ValueError, TypeError):
                            list_register[reg] = v_ok

        # Bước 4: Vẽ Mask bán trong suốt + contour + diện tích px² + HUD (luôn đầy đủ cho ảnh lưu QA/QC)
        hud_meta = {}
        result_image_rgb = draw_seg_detections(
            image, draw_candidates, fail_labels,
            overlay_alpha=overlay_alpha,
            draw_contour=draw_contour,
            draw_bbox=draw_bbox,
            out_meta=hud_meta,
        )
        hud_ctx = {
            'result_id': id(result_image_rgb),
            'no_hud_img': hud_meta.get('no_hud_img'),
            'draw_list': list(draw_candidates),
            'fail_labels': list(fail_labels),
            'title_text': 'INSPECTION HUD (SEG)',
        }
        self._last_hud_context = hud_ctx
        if pyuic is not None:
            try:
                pyuic._last_hud_context = hud_ctx
            except Exception:
                pass

        # Bước 5: Danh sách cấu hình thanh ghi đầy đủ
        final_cfg_rows = [dict(c) for c in cfg_rows if 'quantity' in c]
        for t in seg_tasks:
            t_reg = str(t.get('assign_register') or '').strip()
            if t_reg and any(c.isdigit() for c in t_reg):
                val_state = t.get('value_state', t.get('Value_State', 1))
                final_cfg_rows.append({
                    'label': f"SEG:{t.get('task_name', '')}",
                    'register': t_reg,
                    'value_state': val_state,
                    'value_ok': t.get('value_ok', t.get('Value_OK', t.get('value_bit_on', 1))),
                    'value_ng': t.get('value_ng', t.get('Value_NG', t.get('value_bit_off', 0))),
                    'value': val_state,
                    'join': bool(t.get('enabled', True)),
                    'enabled': bool(t.get('enabled', True)),
                })

        return result_image_rgb, flag, list_register, LOGO_WATERMARK, final_cfg_rows
