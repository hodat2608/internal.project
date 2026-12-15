# -*- coding: utf-8 -*-
"""
Module: _source/v8/v8_obb.py
Mục đích: Engine suy luận độc lập cho Ultralytics YOLO Rotation Box (OBB — Oriented Bounding Box).
Hoàn toàn tách biệt với _source/v8/v8.py và _source/v5/v5.py (ZERO-TOUCH cho luồng Bounding Box cũ).
Tuân thủ cùng hợp đồng đầu ra 5 phần tử:
    (result_image_rgb, flag, list_register, LOGO_WATERMARK, final_cfg_rows)
để chạy trộn lẫn tùy ý với Bounding Box và Segmentation trên cùng 1 Camera (Cycle/Single/Auto Logging/PLC).
"""

import math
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
from module_3.obb_task_engine import (
    normalize_obb_angle_deg,
    get_candidate_angle,
    apply_obb_roi_spatial_filter,
    is_label_managed_by_obb_presence,
    evaluate_obb_tasks,
)
from app_logger.app_logger import get_logger as _get_logger

_log = _get_logger('source.v8_obb')

LOGO_WATERMARK = "Detected by Ultralytics OBB Engine"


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
    title_text: str = "INSPECTION HUD (OBB)",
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


def draw_obb_detections(
    image_rgb: np.ndarray,
    draw_list: list,
    fail_labels=None,
    angle_display_mode: str = 'SIGNED_90',
    hud_mode: str = "Show HUD",
    out_meta: dict = None,
) -> np.ndarray:
    """
    Vẽ kết quả OBB trực quan trên ảnh RGB:
      - Khung đa giác xoay 4 đỉnh (cv2.polylines, khử răng cưa LINE_AA).
      - Tâm OBB + mũi tên trục hướng chính để nhìn rõ góc nghiêng.
      - Tag nhãn kèm kích thước thực và góc độ (VD: cuon_cam 0.96 142x58 +4.2deg).
      - Bảng HUD tổng hợp OK/NG đồng phong cách với hệ thống chính.
    """
    out = image_rgb.copy()
    img_h, img_w = out.shape[:2]

    base_dim = max(img_w, img_h)
    scale = max(0.5, min(2.5, base_dim / 1280.0))
    box_thickness = max(2, int(round(scale * 1.8)))
    font_scale = max(0.40, min(1.0, 0.46 * scale))
    font_thickness = max(1, int(round(scale * 1.0)))

    for d in draw_list:
        color = d.get('color', COLOR_OK)
        pts = d.get('obb_pts')
        if pts is not None and len(pts) == 4:
            poly = np.asarray(pts, dtype=np.int32).reshape((-1, 1, 2))
            cv2.polylines(out, [poly], isClosed=True, color=color, thickness=box_thickness, lineType=cv2.LINE_AA)
            top_idx = int(np.argmin(poly[:, 0, 1]))
            tag_anchor_x = int(poly[top_idx, 0, 0])
            tag_anchor_y = int(poly[top_idx, 0, 1])
        else:
            x1, y1, x2, y2 = int(d['x1']), int(d['y1']), int(d['x2']), int(d['y2'])
            cv2.rectangle(out, (x1, y1), (x2, y2), color, box_thickness, cv2.LINE_AA)
            tag_anchor_x, tag_anchor_y = x1, y1

        # Vẽ tâm và trục hướng chính của OBB
        cx = float(d.get('cx', (d['x1'] + d['x2']) / 2.0))
        cy = float(d.get('cy', (d['y1'] + d['y2']) / 2.0))
        obb_w = float(d.get('obb_w', max(1.0, d['x2'] - d['x1'])))
        obb_h = float(d.get('obb_h', max(1.0, d['y2'] - d['y1'])))
        ang_show = get_candidate_angle(d, angle_display_mode)
        ang_rad = math.radians(float(d.get('angle_deg', 0.0)))
        axis_len = max(14.0, min(obb_w * 0.35, 65.0))
        ax_x = int(round(cx + axis_len * math.cos(ang_rad)))
        ax_y = int(round(cy + axis_len * math.sin(ang_rad)))
        cv2.circle(out, (int(round(cx)), int(round(cy))), max(2, int(round(3 * scale))), color, -1, cv2.LINE_AA)
        cv2.arrowedLine(
            out,
            (int(round(cx)), int(round(cy))),
            (ax_x, ax_y),
            color,
            max(1, box_thickness - 1),
            cv2.LINE_AA,
            tipLength=0.28,
        )

        # Tag thông tin (Nhãn + Conf + Kích thước thực + Góc độ)
        conf_val = float(d.get('conf', 1.0))
        ang_str = f"{ang_show:+.1f}deg" if angle_display_mode == 'SIGNED_90' else f"{ang_show:.1f}deg"
        if d.get('angle_ng'):
            text = f"{d['label']} {conf_val:.2f} {int(round(obb_w))}x{int(round(obb_h))} {ang_str} [ANG-NG]"
        else:
            text = f"{d['label']} {conf_val:.2f} {int(round(obb_w))}x{int(round(obb_h))} {ang_str}"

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
            out,
            text,
            (tag_x1 + pad_x, tag_y2 - baseline - pad_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            text_color,
            font_thickness,
            cv2.LINE_AA,
        )

    if isinstance(out_meta, dict):
        out_meta['no_hud_img'] = out.copy()

    # Bảng INSPECTION HUD góc dưới trái (gọn đa cột, đồng bộ phong cách hệ thống chính)
    out = _render_inspection_hud(out, draw_list, fail_labels, title_text="INSPECTION HUD (OBB)", hud_mode=hud_mode)
    return out


class v8_obb:
    """Engine suy luận độc lập cho Ultralytics YOLOv8/11/12 OBB (task='obb')."""

    def __init__(self, model_path: str, device: str, imgsz: int = 640, conf: float = 0.25):
        self.device = str(device or 'cpu').split('-')[0].strip()
        self.model = YOLO(model_path, task='obb').to(device=self.device)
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
                    if res and len(res) > 0 and getattr(res[0], 'obb', None) is not None:
                        _ = res[0].obb.xywhr.cpu().numpy()
                        _ = res[0].obb.xyxyxyxy.cpu().numpy()
                        _ = res[0].obb.cls.cpu().numpy()
                        _ = res[0].obb.conf.cpu().numpy()

            if is_cuda:
                torch.cuda.synchronize()

            self._warmed_sizes.add(sz)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            _log.info(
                "[v8_obb] Black-image warmup completed for imgsz=%s (%d shapes) on %s in %.1f ms",
                sz, len(unique_shapes), self.device, elapsed_ms,
            )
        except Exception as e:
            _log.warning("[v8_obb] Model warmup warning: %s", e)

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
        obb = getattr(r0, 'obb', None)
        names = getattr(r0, 'names', None) or getattr(model_loader, 'names', {})

        cfg_rows = get_model_config(pyuic, self.keys_mapping)
        label_cfg = {}
        for cfg in cfg_rows:
            lbl = cfg.get('label')
            if lbl and 'quantity' in cfg and lbl not in label_cfg:
                label_cfg[lbl] = cfg

        draw_candidates = []
        if obb is not None and len(obb) > 0:
            xywhr_arr = obb.xywhr.cpu().numpy()
            xyxyxyxy_arr = obb.xyxyxyxy.cpu().numpy()
            xyxy_arr = obb.xyxy.cpu().numpy()
            cls_arr = obb.cls.cpu().numpy()
            conf_arr = obb.conf.cpu().numpy()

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

                cx, cy, w_raw, h_raw, r_rad = [float(v) for v in xywhr_arr[i]]
                ang_signed, ang_180, long_len, short_len = normalize_obb_angle_deg(w_raw, h_raw, r_rad)
                xmin, ymin, xmax, ymax = [float(v) for v in xyxy_arr[i]]
                confidence = float(conf_arr[i])

                if confidence < cfg['conf_thr']:
                    continue
                # Lọc kích thước theo kích thước thực của hộp xoay OBB (long_len, short_len)
                if (long_len < cfg['wmin'] or long_len > cfg['wmax'] or
                        short_len < cfg['hmin'] or short_len > cfg['hmax']):
                    continue

                pts_list = [[float(p[0]), float(p[1])] for p in xyxyxyxy_arr[i]]
                draw_candidates.append({
                    'task_type': 'obb',
                    'x1': int(xmin),
                    'y1': int(ymin),
                    'x2': int(xmax),
                    'y2': int(ymax),
                    'cx': cx,
                    'cy': cy,
                    'obb_w': long_len,
                    'obb_h': short_len,
                    'obb_raw_w': w_raw,
                    'obb_raw_h': h_raw,
                    'obb_area': round(long_len * short_len, 1),
                    'obb_pts': pts_list,
                    'angle_deg': ang_signed,
                    'angle_180': ang_180,
                    'angle_raw_rad': r_rad,
                    'label': label_name,
                    'conf': confidence,
                    'color': COLOR_OK,
                })

        flag = True
        list_register = {}
        fail_labels = InspectionItemList()
        ng_registers = set()

        # Lấy danh sách Task OBB_INSPECTION của riêng Model hiện tại (kiểm tra cả processor.active_tasks & Process_Model.dict_active_tasks)
        processor = getattr(pyuic, 'processor', None)
        tasks_for_model = _resolve_tasks_for_model(processor, key_model)

        obb_tasks = [
            t for t in tasks_for_model
            if t.get('enabled', True) and t.get('task_type') == 'OBB_INSPECTION'
        ]

        # Bước 1: Áp dụng bộ lọc không gian OBB ROI (EXCLUSION / INSPECTION) trước khi đếm bảng Parameters
        img_h, img_w = image.shape[:2]
        draw_candidates, effective_names = apply_obb_roi_spatial_filter(
            draw_candidates, obb_tasks, img_w, img_h
        )
        name_counts = Counter(effective_names)

        # Bước 2: Đánh giá bảng Parameters (đồng bộ 100% quy tắc & bảo vệ thanh ghi NG)
        for cfg in cfg_rows:
            if not cfg.get('join') or 'quantity' not in cfg:
                continue
            label = str(cfg.get('label') or '').strip()
            is_ok_rule = bool(cfg.get('ok'))
            is_ng_rule = bool(cfg.get('ng'))

            if is_label_managed_by_obb_presence(label, obb_tasks):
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

        # Bước 3: Chạy Task OBB_INSPECTION (Angle Rules + Relation Rules + OBB ROI Zones)
        angle_display_mode = 'SIGNED_90'
        if obb_tasks:
            first_cfg = obb_tasks[0].get('obb_rule') or {}
            angle_display_mode = str(first_cfg.get('angle_display_mode') or 'SIGNED_90').strip().upper()

            image, obb_pass, obb_results, obb_plc = evaluate_obb_tasks(
                image, draw_candidates, obb_tasks, key_model=key_model, draw_overlay=True
            )
            if not obb_pass:
                flag = False

            for tres in obb_results:
                t_ok = bool(tres.get('passed', True))
                t_name = tres.get('task_name', 'OBB Task')
                t_hud_items = tres.get('hud_items') or []
                if t_hud_items:
                    for hi in t_hud_items:
                        fail_labels.append(hi)
                else:
                    det_str = "; ".join(tres.get('details') or [])
                    fail_labels.append({
                        'type': 'OBB_TASK',
                        'label': t_name,
                        'status': 'OK' if t_ok else 'NG',
                        'is_ng': not t_ok,
                        'text': f"{t_name}: {'OK' if t_ok else 'NG'}" + (f" ({det_str})" if det_str else ""),
                    })

            # BẢO VỆ CHỐNG GHI ĐÈ NG (NG LUÔN WIN) theo từng Task độc lập:
            # - Nếu Task này NG => đánh dấu reg vào ng_registers và GHI ĐÈ value_ng (thắng mọi OK trước đó).
            # - Nếu Task này OK => TUYỆT ĐỐI KHÔNG ghi đè nếu reg đã nằm trong ng_registers (từ Nhãn hoặc Task khác).
            for tres in obb_results:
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

        # Bước 4: Vẽ khung xoay OBB + trục hướng + số độ + HUD (luôn đầy đủ cho ảnh lưu QA/QC)
        hud_meta = {}
        result_image_rgb = draw_obb_detections(
            image, draw_candidates, fail_labels, angle_display_mode=angle_display_mode, out_meta=hud_meta
        )
        hud_ctx = {
            'result_id': id(result_image_rgb),
            'no_hud_img': hud_meta.get('no_hud_img'),
            'draw_list': list(draw_candidates),
            'fail_labels': list(fail_labels),
            'title_text': 'INSPECTION HUD (OBB)',
        }
        self._last_hud_context = hud_ctx
        if pyuic is not None:
            try:
                pyuic._last_hud_context = hud_ctx
            except Exception:
                pass

        # Bước 5: Trả danh sách cấu hình thanh ghi đầy đủ cho Cycle Frame / Single Frame
        final_cfg_rows = [dict(c) for c in cfg_rows if 'quantity' in c]
        for t in obb_tasks:
            t_reg = str(t.get('assign_register') or '').strip()
            if t_reg and any(c.isdigit() for c in t_reg):
                val_state = t.get('value_state', t.get('Value_State', 1))
                final_cfg_rows.append({
                    'label': f"OBB:{t.get('task_name', '')}",
                    'register': t_reg,
                    'value_state': val_state,
                    'value_ok': t.get('value_ok', t.get('Value_OK', t.get('value_bit_on', 1))),
                    'value_ng': t.get('value_ng', t.get('Value_NG', t.get('value_bit_off', 0))),
                    'value': val_state,
                    'join': bool(t.get('enabled', True)),
                    'enabled': bool(t.get('enabled', True)),
                })

        return result_image_rgb, flag, list_register, LOGO_WATERMARK, final_cfg_rows
