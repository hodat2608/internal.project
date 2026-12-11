# -*- coding: utf-8 -*-
r"""
Module: seg_task_engine.py
Mục đích: Engine tính toán & kiểm tra chuyên biệt cho Instance Segmentation (SEG_INSPECTION).
Độc lập hoàn toàn với 3 task Bounding Box cũ và OBB.

Hỗ trợ đầy đủ:
  1. Luật Diện Tích & Hình Dạng Mask (SINGLE_AREA, TOTAL_AREA, MAX_AREA, MIN_AREA,
     SINGLE_PERIMETER, TOTAL_PERIMETER, FILL_RATIO %, CIRCULARITY).
  2. Toán Tử So Sánh Diện Tích & Che Phủ Mask giữa 2 nhãn A và B:
     - AREA_COMPARE:      S(A) [op] (S(B) [*, /, +, -] k)   (VD: S(A) >= S(B) / 2 => NG)
     - COVERAGE_A_ON_B:   S(A ∩ B) / S(B) * 100% [op] T%    (VD: A che phủ >= 50% (1/2) S(B) => NG)
     - CONTAINMENT_A_IN_B:S(A ∩ B) / S(A) * 100% [op] T%    (VD: < 80% A nằm trong B => NG)
     - SPILLOVER_PX:      S(A \ B) [op] T px²               (VD: A tràn ngoài B > 150 px² => NG)
     - SPILLOVER_PCT:     S(A \ B) / S(A) * 100% [op] T%    (VD: > 15% A tràn ngoài B => NG)
     - OVERLAP_AREA_PX:   S(A ∩ B) [op] (T hoặc S(B)/k)     (VD: S(A ∩ B) >= S(B) / 2 => NG)
     - AREA_RATIO_PCT:    S(A) / S(B) * 100% [op] T%        (VD: diện tích lỗi A > 10% phôi B => NG)
     - MASK_IOU_PCT:      S(A ∩ B) / S(A ∪ B) * 100% [op] T%
  3. Vùng ROI chuyên biệt cho Mask (INSPECTION, EXCLUSION Trong/Ngoài, PRESENCE, HIGHLIGHT)
     với kiểm tra giao cắt chính xác Mask ∩ ROI (MASK_ANY, MASK_PCT, MASK_ALL, CENTER)
     và bám nhãn Anchor (CENTER, BBOX, OFFSET).
"""

import math
from typing import List, Dict, Any, Tuple, Optional
import cv2
import numpy as np

from app_logger.app_logger import get_logger

_log = get_logger('module_3.seg_task_engine')

SEG_COLOR_OK = (0, 230, 60)
SEG_COLOR_NG = (255, 35, 50)
SEG_COLOR_EXCLUDED = (140, 140, 140)
SEG_COLOR_CYAN = (6, 182, 212)
SEG_COLOR_BLUE = (59, 130, 246)
SEG_COLOR_PURPLE = (168, 85, 247)
SEG_COLOR_YELLOW = (255, 220, 0)
SEG_COLOR_OVERLAP = (255, 200, 0)


# ==============================================================================
# 1. TOÁN HỌC ĐA GIÁC MASK & GIAO CẮT PIXEL CHÍNH XÁC (SIÊU NHANH TRÊN CROP CỤC BỘ)
# ==============================================================================

def compute_polygon_metrics(poly: np.ndarray, fallback_bbox: Tuple[float, float, float, float]) -> Dict[str, Any]:
    """
    Tính diện tích thực (px²), chu vi (px), tâm khối (cx, cy), fill_ratio (%) và circularity (0..1)
    từ contour đa giác N×2.
    """
    x1, y1, x2, y2 = fallback_bbox
    bw = max(1.0, abs(x2 - x1))
    bh = max(1.0, abs(y2 - y1))
    bbox_area = bw * bh

    if poly is None or len(poly) < 3:
        return {
            'mask_area': round(bbox_area, 1),
            'mask_perimeter': round(2.0 * (bw + bh), 1),
            'cx': round((x1 + x2) / 2.0, 1),
            'cy': round((y1 + y2) / 2.0, 1),
            'fill_ratio': 100.0,
            'circularity': 0.0,
        }

    pts = np.asarray(poly, dtype=np.float32).reshape((-1, 1, 2))
    area = float(cv2.contourArea(pts))
    perim = float(cv2.arcLength(pts, True))
    m = cv2.moments(pts)
    if abs(m['m00']) > 1e-6:
        cx = float(m['m10'] / m['m00'])
        cy = float(m['m01'] / m['m00'])
    else:
        cx = float(pts[:, 0, 0].mean())
        cy = float(pts[:, 0, 1].mean())

    fill_ratio = min(100.0, (area / max(1.0, bbox_area)) * 100.0)
    circularity = (4.0 * math.pi * area / (perim * perim)) if perim > 1e-3 else 0.0
    circularity = max(0.0, min(1.0, circularity))

    return {
        'mask_area': round(area, 1),
        'mask_perimeter': round(perim, 1),
        'cx': round(cx, 1),
        'cy': round(cy, 1),
        'fill_ratio': round(fill_ratio, 1),
        'circularity': round(circularity, 3),
    }


def _cand_to_poly_int(cand: Dict[str, Any]) -> np.ndarray:
    poly = cand.get('mask_poly')
    if poly is not None and len(poly) >= 3:
        return np.asarray(poly, dtype=np.int32).reshape((-1, 2))
    x1, y1 = int(cand.get('x1', 0)), int(cand.get('y1', 0))
    x2, y2 = int(cand.get('x2', 0)), int(cand.get('y2', 0))
    return np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]], dtype=np.int32)


def _rasterize_polys_in_crop(polys: List[np.ndarray], ox: int, oy: int, cw: int, ch: int) -> np.ndarray:
    mask = np.zeros((ch, cw), dtype=np.uint8)
    for p in polys:
        if p is not None and len(p) >= 3:
            shifted = (p - np.array([[ox, oy]], dtype=np.int32)).reshape((-1, 1, 2))
            cv2.fillPoly(mask, [shifted], 1)
    return mask


def compute_mask_group_intersection(
    cands_a: List[Dict[str, Any]],
    cands_b: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> Dict[str, Any]:
    """
    Tính chính xác từng pixel diện tích S(A), S(B), S(A ∩ B), S(A ∪ B), S(A \\ B)
    trên khung crop tối thiểu (siêu nhanh, hỗ trợ cả 1 đối tượng lẫn gộp nhiều đối tượng SUM_ALL).
    """
    polys_a = [_cand_to_poly_int(c) for c in cands_a]
    polys_b = [_cand_to_poly_int(c) for c in cands_b]

    all_pts = [p for p in (polys_a + polys_b) if len(p) >= 3]
    if not all_pts:
        return {
            'area_a': 0.0, 'area_b': 0.0, 'inter_area': 0.0,
            'union_area': 0.0, 'spill_area': 0.0, 'inter_contour': None,
            'crop_origin': (0, 0),
        }

    xs = np.concatenate([p[:, 0] for p in all_pts])
    ys = np.concatenate([p[:, 1] for p in all_pts])
    ox = max(0, int(np.min(xs)) - 1)
    oy = max(0, int(np.min(ys)) - 1)
    ex = min(img_w, int(np.max(xs)) + 2)
    ey = min(img_h, int(np.max(ys)) + 2)
    cw = max(1, ex - ox)
    ch = max(1, ey - oy)

    # Nếu crop quá lớn (> 1200px mỗi cạnh), downsample nhẹ để luôn đảm bảo < 2ms, vẫn giữ độ chính xác > 99.5%
    scale = 1.0
    max_side = max(cw, ch)
    if max_side > 1200:
        scale = 1200.0 / max_side
        sw, sh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
        scaled_a = [np.round((p - np.array([[ox, oy]])) * scale).astype(np.int32) for p in polys_a]
        scaled_b = [np.round((p - np.array([[ox, oy]])) * scale).astype(np.int32) for p in polys_b]
        mask_a = _rasterize_polys_in_crop(scaled_a, 0, 0, sw, sh)
        mask_b = _rasterize_polys_in_crop(scaled_b, 0, 0, sw, sh)
    else:
        mask_a = _rasterize_polys_in_crop(polys_a, ox, oy, cw, ch)
        mask_b = _rasterize_polys_in_crop(polys_b, ox, oy, cw, ch)

    inv_area_scale = 1.0 / (scale * scale)
    inter = cv2.bitwise_and(mask_a, mask_b)
    union = cv2.bitwise_or(mask_a, mask_b)

    area_a = float(np.count_nonzero(mask_a)) * inv_area_scale
    area_b = float(np.count_nonzero(mask_b)) * inv_area_scale
    inter_area = float(np.count_nonzero(inter)) * inv_area_scale
    union_area = float(np.count_nonzero(union)) * inv_area_scale
    spill_area = max(0.0, area_a - inter_area)

    inter_contours = []
    if inter_area > 1.0:
        cnts, _ = cv2.findContours(inter, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for cnt in cnts:
            if len(cnt) >= 3:
                c_pts = cnt.reshape((-1, 2)).astype(np.float32) / scale + np.array([[ox, oy]], dtype=np.float32)
                inter_contours.append(c_pts.astype(np.int32))

    return {
        'area_a': round(area_a, 1),
        'area_b': round(area_b, 1),
        'inter_area': round(inter_area, 1),
        'union_area': round(union_area, 1),
        'spill_area': round(spill_area, 1),
        'inter_contours': inter_contours,
    }


def compute_mask_roi_overlap_pct(cand: Dict[str, Any], rect_norm: List[float], img_w: int, img_h: int) -> float:
    """Tính tỷ lệ phần trăm (0..100%) diện tích Mask của đối tượng nằm bên trong hình chữ nhật ROI."""
    rx1 = int(round(min(rect_norm[0], rect_norm[2]) * img_w))
    ry1 = int(round(min(rect_norm[1], rect_norm[3]) * img_h))
    rx2 = int(round(max(rect_norm[0], rect_norm[2]) * img_w))
    ry2 = int(round(max(rect_norm[1], rect_norm[3]) * img_h))

    # Kiểm tra nhanh AABB không giao nhau -> 0%
    cx1, cy1, cx2, cy2 = int(cand.get('x1', 0)), int(cand.get('y1', 0)), int(cand.get('x2', 0)), int(cand.get('y2', 0))
    if cx2 < rx1 or cx1 > rx2 or cy2 < ry1 or cy1 > ry2:
        return 0.0

    roi_cand = {'x1': rx1, 'y1': ry1, 'x2': rx2, 'y2': ry2, 'mask_poly': None}
    stats = compute_mask_group_intersection([cand], [roi_cand], img_w, img_h)
    if stats['area_a'] <= 1e-3:
        return 0.0
    return round(min(100.0, (stats['inter_area'] / stats['area_a']) * 100.0), 2)


def is_seg_matching_zone(cand: Dict[str, Any], rect_norm: List[float], img_w: int, img_h: int, position_mode: str = 'MASK_ANY', min_overlap_pct: float = 10.0) -> bool:
    """
    Kiểm tra đối tượng Segmentation có khớp vùng ROI hay không:
      - 'CENTER': tâm khối (cx, cy) của Mask nằm trong ROI.
      - 'MASK_ANY': bất kỳ phần diện tích nào của Mask giao với ROI (> 0%).
      - 'MASK_PCT': tỷ lệ % diện tích Mask nằm trong ROI >= min_overlap_pct%.
      - 'MASK_ALL': toàn bộ Mask nằm trong ROI (>= 98%).
    """
    mode = str(position_mode or 'MASK_ANY').strip().upper()
    rx1, rx2 = min(rect_norm[0], rect_norm[2]), max(rect_norm[0], rect_norm[2])
    ry1, ry2 = min(rect_norm[1], rect_norm[3]), max(rect_norm[1], rect_norm[3])

    if mode == 'CENTER':
        cx = float(cand.get('cx', (cand.get('x1', 0) + cand.get('x2', 0)) / 2.0)) / max(1.0, float(img_w))
        cy = float(cand.get('cy', (cand.get('y1', 0) + cand.get('y2', 0)) / 2.0)) / max(1.0, float(img_h))
        return (rx1 <= cx <= rx2) and (ry1 <= cy <= ry2)

    pct = compute_mask_roi_overlap_pct(cand, rect_norm, img_w, img_h)
    if mode == 'MASK_ALL':
        return pct >= 98.0
    if mode == 'MASK_PCT':
        return pct >= max(0.1, float(min_overlap_pct or 10.0))
    return pct > 0.0


# ==============================================================================
# 2. PHÂN GIẢI ROI ĐỘNG CHO SEGMENTATION (CENTER / BBOX / OFFSET)
# ==============================================================================

def resolve_dynamic_seg_zones(
    zones: List[Dict[str, Any]],
    seg_candidates: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> List[Dict[str, Any]]:
    resolved = []
    max_w = max(1.0, float(img_w))
    max_h = max(1.0, float(img_h))

    for z in zones:
        orig_rect = z.get('rect', [0.1, 0.1, 0.5, 0.5])
        if not isinstance(orig_rect, (list, tuple)) or len(orig_rect) != 4:
            orig_rect = [0.1, 0.1, 0.5, 0.5]

        if not z.get('follow_label_enabled'):
            dz = dict(z)
            dz['is_dynamic'] = False
            dz['matched_anchor'] = True
            dz['rect'] = list(orig_rect)
            resolved.append(dz)
            continue

        anchor_lbl = str(z.get('anchor_label') or '').strip().lower()
        if not anchor_lbl:
            dz = dict(z)
            dz['is_dynamic'] = False
            dz['matched_anchor'] = True
            dz['rect'] = list(orig_rect)
            resolved.append(dz)
            continue

        anchors = [c for c in seg_candidates if str(c.get('label') or '').strip().lower() == anchor_lbl]
        if not anchors:
            unmatched = dict(z)
            unmatched['is_dynamic'] = True
            unmatched['matched_anchor'] = False
            unmatched['rect'] = [-1.0, -1.0, -1.0, -1.0]
            resolved.append(unmatched)
            continue

        fmode = str(z.get('follow_mode') or 'OFFSET').strip().upper()
        zw = abs(orig_rect[2] - orig_rect[0])
        zh = abs(orig_rect[3] - orig_rect[1])

        for anc in anchors:
            acx = float(anc.get('cx', (anc['x1'] + anc['x2']) / 2.0)) / max_w
            acy = float(anc.get('cy', (anc['y1'] + anc['y2']) / 2.0)) / max_h
            if fmode == 'BBOX':
                rx1 = max(0.0, min(anc['x1'], anc['x2']) / max_w)
                ry1 = max(0.0, min(anc['y1'], anc['y2']) / max_h)
                rx2 = min(1.0, max(anc['x1'], anc['x2']) / max_w)
                ry2 = min(1.0, max(anc['y1'], anc['y2']) / max_h)
            elif fmode == 'OFFSET':
                dx = float(z.get('offset_dx', 0.0) or 0.0)
                dy = float(z.get('offset_dy', 0.0) or 0.0)
                tcx = acx + dx
                tcy = acy + dy
                rx1 = max(0.0, min(1.0, tcx - zw / 2.0))
                ry1 = max(0.0, min(1.0, tcy - zh / 2.0))
                rx2 = max(0.0, min(1.0, tcx + zw / 2.0))
                ry2 = max(0.0, min(1.0, tcy + zh / 2.0))
            else:  # CENTER
                rx1 = max(0.0, acx - zw / 2.0)
                ry1 = max(0.0, acy - zh / 2.0)
                rx2 = min(1.0, acx + zw / 2.0)
                ry2 = min(1.0, acy + zh / 2.0)

            dz = dict(z)
            dz['is_dynamic'] = True
            dz['matched_anchor'] = True
            dz['rect'] = [round(rx1, 4), round(ry1, 4), round(rx2, 4), round(ry2, 4)]
            dz['anchor_center'] = [round(acx, 4), round(acy, 4)]
            resolved.append(dz)

    return resolved


# ==============================================================================
# 3. BỘ LỌC KHÔNG GIAN ROI MASK (TRƯỚC KHI ĐẾM BẢNG PARAMETERS)
# ==============================================================================

def _eval_count_op(count: int, op: str, target: int) -> bool:
    op_s = str(op or '<').strip()
    if op_s == '!=':
        return count != target
    if op_s == '>':
        return count > target
    if op_s == '<':
        return count < target
    if op_s == '>=':
        return count >= target
    if op_s == '<=':
        return count <= target
    return count < target


def is_label_managed_by_seg_presence(label: str, seg_tasks: List[Dict[str, Any]]) -> bool:
    lbl_low = str(label or '').strip().lower()
    if not lbl_low or not seg_tasks:
        return False
    for t in seg_tasks:
        if not t.get('enabled', True) or t.get('task_type') != 'SEG_INSPECTION':
            continue
        cfg = t.get('seg_rule') or {}
        for z in (cfg.get('roi_zones') or []):
            if not bool(z.get('rule_enabled', True)):
                continue
            if str(z.get('zone_type') or '').strip().upper() != 'PRESENCE':
                continue
            tgt = str(z.get('target_label') or 'ALL').strip().lower()
            if tgt in ('all', '', 'tất cả') or tgt == lbl_low:
                return True
    return False


def apply_seg_roi_spatial_filter(
    draw_candidates: List[Dict[str, Any]],
    seg_tasks: List[Dict[str, Any]],
    img_w: int,
    img_h: int,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    if not seg_tasks:
        return draw_candidates, [d['label'] for d in draw_candidates]

    ex_in, ex_out, insp = [], [], []
    for t in seg_tasks:
        if not t.get('enabled', True) or t.get('task_type') != 'SEG_INSPECTION':
            continue
        cfg = t.get('seg_rule') or {}
        raw_z = cfg.get('roi_zones') or []
        if not raw_z:
            continue
        for rz in resolve_dynamic_seg_zones(raw_z, draw_candidates, img_w, img_h):
            if not bool(rz.get('rule_enabled', True)) or not rz.get('matched_anchor', True):
                continue
            zt = str(rz.get('zone_type') or 'INSPECTION').strip().upper()
            if zt == 'EXCLUSION':
                if str(rz.get('exclusion_scope') or 'INSIDE').strip().upper() == 'OUTSIDE':
                    ex_out.append(rz)
                else:
                    ex_in.append(rz)
            elif zt == 'INSPECTION':
                insp.append(rz)

    if not ex_in and not ex_out and not insp:
        return draw_candidates, [d['label'] for d in draw_candidates]

    effective_names = []
    for d in draw_candidates:
        lbl = str(d.get('label') or '').strip()
        lbl_low = lbl.lower()

        if any(
            str(ez.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', lbl_low)
            and is_seg_matching_zone(d, ez['rect'], img_w, img_h, ez.get('position_mode', 'MASK_ANY'), ez.get('min_overlap_pct', 10.0))
            for ez in ex_in
        ):
            d['is_excluded'] = True
            d['color'] = SEG_COLOR_EXCLUDED
            continue

        match_out = [
            ez for ez in ex_out
            if str(ez.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', lbl_low)
        ]
        if match_out:
            inside_any = any(
                is_seg_matching_zone(d, ez['rect'], img_w, img_h, ez.get('position_mode', 'MASK_ANY'), ez.get('min_overlap_pct', 10.0))
                for ez in match_out
            )
            if not inside_any:
                d['is_excluded'] = True
                d['is_outside_roi'] = True
                d['color'] = SEG_COLOR_EXCLUDED
                continue

        match_in = [
            iz for iz in insp
            if str(iz.get('target_label') or 'ALL').strip().lower() in ('all', '', 'tất cả', lbl_low)
        ]
        if match_in:
            in_any = any(
                is_seg_matching_zone(d, iz['rect'], img_w, img_h, iz.get('position_mode', 'MASK_ANY'), iz.get('min_overlap_pct', 10.0))
                for iz in match_in
            )
            if not in_any:
                d['is_outside_roi'] = True
                d['color'] = SEG_COLOR_EXCLUDED
                continue

        d['is_roi_active'] = True
        effective_names.append(lbl)

    return draw_candidates, effective_names


# ==============================================================================
# 4. THỰC THI TOÀN BỘ TASK SEG_INSPECTION (AREA + RELATION/COVERAGE + MASK ROI)
# ==============================================================================

def _compare_val(lhs: float, op: str, rhs: float, min_v: float = 0.0, max_v: float = 0.0) -> bool:
    op_s = str(op or '>').strip().upper()
    if op_s == 'BETWEEN':
        return min(min_v, max_v) <= lhs <= max(min_v, max_v)
    if op_s == '>':
        return lhs > rhs
    if op_s == '>=':
        return lhs >= rhs
    if op_s == '<':
        return lhs < rhs
    if op_s == '<=':
        return lhs <= rhs
    if op_s in ('==', '='):
        return abs(lhs - rhs) <= 1e-3
    if op_s == '!=':
        return abs(lhs - rhs) > 1e-3
    return False


def _apply_math_op(val: float, math_op: str, operand: float) -> float:
    op = str(math_op or 'NONE').strip().upper()
    k = float(operand or 0.0)
    if op in ('/', 'DIV'):
        return (val / k) if abs(k) > 1e-9 else val
    if op in ('*', 'MUL'):
        return val * k
    if op in ('+', 'ADD'):
        return val + k
    if op in ('-', 'SUB'):
        return val - k
    return val


def _select_seg_group(cands: List[Dict[str, Any]], scope: str = 'LARGEST_AREA') -> List[Dict[str, Any]]:
    if not cands:
        return []
    sc = str(scope or 'LARGEST_AREA').strip().upper()
    if sc == 'SUM_ALL':
        return list(cands)
    if sc == 'BEST_CONF':
        return [max(cands, key=lambda c: float(c.get('conf', 0.0)))]
    if sc == 'SMALLEST_AREA':
        return [min(cands, key=lambda c: float(c.get('mask_area', 0.0)))]
    return [max(cands, key=lambda c: float(c.get('mask_area', 0.0)))]


def _draw_dashed_line_rgb(img: np.ndarray, p1: Tuple[int, int], p2: Tuple[int, int], color: Tuple[int, int, int], thickness: int = 2, dash: int = 10, gap: int = 6):
    x1, y1, x2, y2 = int(p1[0]), int(p1[1]), int(p2[0]), int(p2[1])
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 1.0:
        return
    dx, dy = (x2 - x1) / dist, (y2 - y1) / dist
    pos = 0.0
    while pos < dist:
        end = min(pos + dash, dist)
        cv2.line(img, (int(round(x1 + dx * pos)), int(round(y1 + dy * pos))),
                 (int(round(x1 + dx * end)), int(round(y1 + dy * end))), color, thickness, cv2.LINE_AA)
        pos += dash + gap


def _draw_dashed_rect_rgb(img: np.ndarray, x1: int, y1: int, x2: int, y2: int, color: Tuple[int, int, int], thickness: int = 2):
    _draw_dashed_line_rgb(img, (x1, y1), (x2, y1), color, thickness)
    _draw_dashed_line_rgb(img, (x2, y1), (x2, y2), color, thickness)
    _draw_dashed_line_rgb(img, (x2, y2), (x1, y2), color, thickness)
    _draw_dashed_line_rgb(img, (x1, y2), (x1, y1), color, thickness)


def evaluate_seg_tasks(
    image_rgb: np.ndarray,
    draw_candidates: List[Dict[str, Any]],
    seg_tasks: List[Dict[str, Any]],
    key_model: tuple = None,
    draw_overlay: bool = True,
) -> Tuple[np.ndarray, bool, List[Dict[str, Any]], List[Tuple[str, Any]]]:
    """
    Thực thi toàn bộ các Task loại SEG_INSPECTION:
      1. Area / Perimeter / Fill Ratio / Circularity Rules
      2. Area Compare (S(A) op S(B) / k), Coverage (A che phủ B %), Containment, Spillover, Overlap, IoU
      3. Mask ROI Zone Rules (MASK_ANY, MASK_PCT, MASK_ALL, CENTER)
    """
    if not seg_tasks:
        return image_rgb, True, [], []

    img_h, img_w = image_rgb.shape[:2]
    annotated = image_rgb.copy() if draw_overlay else image_rgb
    all_pass = True
    task_results = []
    plc_to_send = []
    ng_regs = set()

    ref_dim = (float(img_w) + float(img_h)) / 2.0
    scale = max(0.25, min(2.2, ref_dim / 1600.0))
    line_th = max(1, int(round(2.4 * scale)))
    font_scale = max(0.28, min(1.60, 0.85 * scale))
    font_th = 1 if font_scale < 0.62 else max(2, int(round(2.2 * scale)))
    text_pad = max(2, int(round(5.0 * scale)))
    placed_rects: List[Tuple[int, int, int, int]] = []

    def _draw_seg_text(text_str: str, ax: int, ay: int, color_rgb: Tuple[int, int, int], max_w_ratio: float = 0.68):
        import unicodedata
        s = str(text_str or '').replace('đ', 'd').replace('Đ', 'D').replace('°', 'deg').replace('²', '2')
        safe = ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c) and 32 <= ord(c) <= 126)
        if not safe:
            return
        fs, ft = font_scale, font_th
        (tw, th), bl = cv2.getTextSize(safe, cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        max_w = max(80, int(img_w * max_w_ratio) - text_pad * 2)
        if tw > max_w and tw > 0:
            fs = max(0.26, fs * (max_w / float(tw)))
            ft = 1 if fs < 0.62 else max(1, ft)
            (tw, th), bl = cv2.getTextSize(safe, cv2.FONT_HERSHEY_SIMPLEX, fs, ft)
        tx = max(text_pad + 2, min(int(ax), img_w - tw - text_pad - 2))
        ty = max(th + text_pad + 2, min(int(ay), img_h - bl - text_pad - 2))
        bh = th + bl + text_pad * 2 + 2

        def _mk(cy: int):
            return (tx - text_pad, cy - th - text_pad, tx + tw + text_pad, cy + bl + max(2, text_pad // 2))

        def _hit(r1, r2):
            return not (r1[2] <= r2[0] or r1[0] >= r2[2] or r1[3] <= r2[1] or r1[1] >= r2[3])

        rect = _mk(ty)
        if any(_hit(rect, pr) for pr in placed_rects):
            for k in range(1, 6):
                ok_pos = False
                for sign in (-1, 1):
                    cy = ty + sign * k * (bh + 3)
                    if cy - th - text_pad >= 2 and cy + bl + text_pad <= img_h - 2:
                        cr = _mk(cy)
                        if not any(_hit(cr, pr) for pr in placed_rects):
                            ty, rect, ok_pos = cy, cr, True
                            break
                if ok_pos:
                    break
        placed_rects.append(rect)
        cv2.rectangle(annotated, (max(0, rect[0]), max(0, rect[1])), (min(img_w - 1, rect[2]), min(img_h - 1, rect[3])), (20, 20, 30), -1)
        cv2.putText(annotated, safe, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, fs, color_rgb, ft, cv2.LINE_AA)

    active_cands = [d for d in draw_candidates if not d.get('is_excluded') and not d.get('is_outside_roi')]

    for task in seg_tasks:
        if not task.get('enabled', True) or task.get('task_type') != 'SEG_INSPECTION':
            continue

        task_name = str(task.get('task_name') or f"Seg_Task_{task.get('id', '')}")
        action_on_fail = str(task.get('action_on_fail') or 'NG').strip().upper()
        cfg = task.get('seg_rule') or {}

        area_rules = cfg.get('area_rules') or []
        relation_rules = cfg.get('relation_rules') or []
        roi_zones_raw = cfg.get('roi_zones') or []

        task_pass = True
        details = []
        hud_items = []

        def _fmt_limit(op_s: str, thr_v: float, mn_v: float, mx_v: float, u_s: str) -> str:
            if op_s in ('BETWEEN', 'OUTSIDE'):
                return f"[{op_s} {mn_v:g}..{mx_v:g}{u_s}]"
            return f"[{op_s}{thr_v:g}{u_s}]"

        # ------------------------------------------------------------------
        # PHẦN A: LUẬT DIỆN TÍCH / CHU VI / ĐỘ ĐẶC MASK (AREA RULES)
        # ------------------------------------------------------------------
        for ar in area_rules:
            if not ar.get('enabled', True):
                continue
            r_name = str(ar.get('name') or 'Area Rule')
            tgt_lbl = str(ar.get('target_label') or 'ALL').strip()
            tgt_low = tgt_lbl.lower()
            metric = str(ar.get('metric') or 'SINGLE_AREA').strip().upper()
            op = str(ar.get('operator') or '>').strip().upper()
            thresh = float(ar.get('threshold', 1000.0) or 0.0)
            min_v = float(ar.get('min_value', 0.0) or 0.0)
            max_v = float(ar.get('max_value', 1000.0) or 0.0)
            true_res = str(ar.get('condition_true_result') or 'NG').strip().upper()

            unit_map = {
                'TOTAL_AREA': 'px2',
                'MAX_AREA': 'px2',
                'MIN_AREA': 'px2',
                'SINGLE_AREA': 'px2',
                'TOTAL_PERIMETER': 'px',
                'SINGLE_PERIMETER': 'px',
                'FILL_RATIO': '%',
                'CIRCULARITY': '',
            }
            m_unit = unit_map.get(metric, 'px2')
            lim_str = _fmt_limit(op, thresh, min_v, max_v, m_unit)

            matched = [
                c for c in active_cands
                if tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low
            ]
            if not matched:
                # Nếu luật yêu cầu điều kiện đúng mới OK (VD: TOTAL_AREA >= 500 -> OK) mà không có object nào => NG
                zero_ng = False
                if true_res == 'OK':
                    cond_zero = _compare_val(0.0, op, thresh, min_v, max_v)
                    if not cond_zero:
                        zero_ng = True
                        task_pass = False
                        details.append(f"[Area NG] {r_name}: 0 obj {lim_str}")
                if not zero_ng:
                    details.append(f"[Area OK] {r_name}: 0 obj {lim_str}")
                hud_items.append({
                    'type': 'SEG_TASK',
                    'label': task_name,
                    'status': 'NG' if zero_ng else 'OK',
                    'is_ng': zero_ng,
                    'text': f"{task_name} | {r_name}: 0 obj {lim_str}",
                })
                continue

            if metric in ('TOTAL_AREA', 'TOTAL_PERIMETER', 'MAX_AREA', 'MIN_AREA'):
                if metric == 'TOTAL_AREA':
                    val = sum(float(c.get('mask_area', 0.0)) for c in matched)
                    unit = 'px2'
                elif metric == 'TOTAL_PERIMETER':
                    val = sum(float(c.get('mask_perimeter', 0.0)) for c in matched)
                    unit = 'px'
                elif metric == 'MAX_AREA':
                    val = max(float(c.get('mask_area', 0.0)) for c in matched)
                    unit = 'px2'
                else:
                    val = min(float(c.get('mask_area', 0.0)) for c in matched)
                    unit = 'px2'

                cond_hit = _compare_val(val, op, thresh, min_v, max_v)
                rule_ok = (not cond_hit) if true_res == 'NG' else cond_hit
                val_txt = f"{val:.0f}{unit}"
                if not rule_ok:
                    task_pass = False
                    for c in matched:
                        c['color'] = SEG_COLOR_NG
                        c['seg_ng'] = True
                    details.append(f"[Area NG] {r_name}: {metric}={val_txt} {lim_str}")
                else:
                    details.append(f"[Area OK] {r_name}: {metric}={val_txt} {lim_str}")
                hud_items.append({
                    'type': 'SEG_TASK',
                    'label': task_name,
                    'status': 'OK' if rule_ok else 'NG',
                    'is_ng': not rule_ok,
                    'text': f"{task_name} | {r_name}: {metric}={val_txt} {lim_str}",
                })
            else:
                ok_objs = []
                ng_objs = []
                for c in matched:
                    if metric == 'SINGLE_PERIMETER':
                        val, unit = float(c.get('mask_perimeter', 0.0)), 'px'
                        v_fmt = f"P={val:.0f}{unit}"
                    elif metric == 'FILL_RATIO':
                        val, unit = float(c.get('fill_ratio', 0.0)), '%'
                        v_fmt = f"Fill={val:.1f}{unit}"
                    elif metric == 'CIRCULARITY':
                        val, unit = float(c.get('circularity', 0.0)), ''
                        v_fmt = f"Circ={val:.2f}"
                    else:
                        val, unit = float(c.get('mask_area', 0.0)), 'px2'
                        v_fmt = f"S={val:.0f}{unit}"
                    cond_hit = _compare_val(val, op, thresh, min_v, max_v)
                    obj_ok = (not cond_hit) if true_res == 'NG' else cond_hit
                    if not obj_ok:
                        c['color'] = SEG_COLOR_NG
                        c['seg_ng'] = True
                        ng_objs.append(f"{c.get('label')}({v_fmt})")
                    else:
                        ok_objs.append(f"{c.get('label')}({v_fmt})")
                if ng_objs:
                    task_pass = False
                    shown_ng = ', '.join(ng_objs[:4]) + (f" +{len(ng_objs) - 4}" if len(ng_objs) > 4 else "")
                    details.append(f"[Area NG] {r_name}: {shown_ng} {lim_str}")
                    hud_items.append({
                        'type': 'SEG_TASK',
                        'label': task_name,
                        'status': 'NG',
                        'is_ng': True,
                        'text': f"{task_name} | {r_name}: {shown_ng} {lim_str}",
                    })
                else:
                    shown_ok = ', '.join(ok_objs[:4]) + (f" +{len(ok_objs) - 4}" if len(ok_objs) > 4 else "")
                    details.append(f"[Area OK] {r_name}: {shown_ok} {lim_str}")
                    hud_items.append({
                        'type': 'SEG_TASK',
                        'label': task_name,
                        'status': 'OK',
                        'is_ng': False,
                        'text': f"{task_name} | {r_name}: {shown_ok} {lim_str}",
                    })

        # ------------------------------------------------------------------
        # PHẦN B: TOÁN TỬ SO SÁNH DIỆN TÍCH & CHE PHỦ MASK (S(A) vs S(B) & A ∩ B)
        # ------------------------------------------------------------------
        for rr in relation_rules:
            if not rr.get('enabled', True):
                continue
            r_name = str(rr.get('name') or 'Mask Relation')
            mode = str(rr.get('relation_mode') or 'AREA_COMPARE').strip().upper()
            lbl_a = str(rr.get('label_a') or '').strip()
            lbl_b = str(rr.get('label_b') or '').strip()
            scope_a = str(rr.get('scope_a') or 'SUM_ALL').strip().upper()
            scope_b = str(rr.get('scope_b') or 'SUM_ALL').strip().upper()
            op = str(rr.get('operator') or '>=').strip().upper()
            math_op = str(rr.get('math_op') or 'NONE').strip().upper()
            math_val = float(rr.get('math_val', 1.0) or 1.0)
            thresh = float(rr.get('threshold', 50.0) or 0.0)
            min_v = float(rr.get('min_value', 0.0) or 0.0)
            max_v = float(rr.get('max_value', 100.0) or 0.0)
            true_res = str(rr.get('condition_true_result') or 'NG').strip().upper()

            raw_a = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl_a.lower()]
            raw_b = [c for c in active_cands if str(c.get('label') or '').strip().lower() == lbl_b.lower()]
            if not raw_a or not raw_b:
                miss_lbl = lbl_a if not raw_a else lbl_b
                hud_items.append({
                    'type': 'SEG_TASK',
                    'label': task_name,
                    'status': 'OK',
                    'is_ng': False,
                    'text': f"{task_name} | {r_name}: 0 '{miss_lbl}'",
                })
                continue

            grp_a = _select_seg_group(raw_a, scope_a)
            grp_b = _select_seg_group(raw_b, scope_b)
            stats = compute_mask_group_intersection(grp_a, grp_b, img_w, img_h)
            sa, sb = stats['area_a'], stats['area_b']
            inter_a, union_a, spill_a = stats['inter_area'], stats['union_area'], stats['spill_area']

            if mode == 'AREA_COMPARE':
                # VD: S(A) >= S(B) / 2 => NG
                rhs = _apply_math_op(sb, math_op, math_val)
                lhs = sa
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                math_txt = f"{math_op}{math_val:g}" if math_op != 'NONE' else ""
                meas_str = f"S({lbl_a})={sa:.0f} vs S({lbl_b}){math_txt}={rhs:.0f}px2 [{op}]"
            elif mode == 'COVERAGE_A_ON_B':
                # VD: A che phủ >= 50% (1/2) S(B) => NG
                cov_pct = (inter_a / sb * 100.0) if sb > 1e-3 else 0.0
                lhs, rhs = cov_pct, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"Cov({lbl_a}->{lbl_b})={cov_pct:.1f}% {_fmt_limit(op, thresh, min_v, max_v, '%')}"
            elif mode == 'CONTAINMENT_A_IN_B':
                cont_pct = (inter_a / sa * 100.0) if sa > 1e-3 else 0.0
                lhs, rhs = cont_pct, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"In({lbl_a} in {lbl_b})={cont_pct:.1f}% {_fmt_limit(op, thresh, min_v, max_v, '%')}"
            elif mode == 'SPILLOVER_PX':
                lhs, rhs = spill_a, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"Spill({lbl_a}\\{lbl_b})={spill_a:.0f}px2 {_fmt_limit(op, thresh, min_v, max_v, 'px2')}"
            elif mode == 'SPILLOVER_PCT':
                sp_pct = (spill_a / sa * 100.0) if sa > 1e-3 else 0.0
                lhs, rhs = sp_pct, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"Spill({lbl_a}\\{lbl_b})={sp_pct:.1f}% {_fmt_limit(op, thresh, min_v, max_v, '%')}"
            elif mode == 'OVERLAP_AREA_PX':
                # Hỗ trợ so sánh S(A ∩ B) với Hằng số HOẶC với S(B) / k (nếu math_op != NONE)
                rhs = _apply_math_op(sb, math_op, math_val) if math_op != 'NONE' else thresh
                lhs = inter_a
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"S({lbl_a}&{lbl_b})={inter_a:.0f} vs {rhs:.0f}px2 [{op}]"
            elif mode == 'AREA_RATIO_PCT':
                ratio_pct = (sa / sb * 100.0) if sb > 1e-3 else 0.0
                lhs, rhs = ratio_pct, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"S({lbl_a})/S({lbl_b})={ratio_pct:.1f}% {_fmt_limit(op, thresh, min_v, max_v, '%')}"
            elif mode == 'MASK_IOU_PCT':
                iou_pct = (inter_a / union_a * 100.0) if union_a > 1e-3 else 0.0
                lhs, rhs = iou_pct, thresh
                cond_hit = _compare_val(lhs, op, rhs, min_v, max_v)
                meas_str = f"IoU({lbl_a},{lbl_b})={iou_pct:.1f}% {_fmt_limit(op, thresh, min_v, max_v, '%')}"
            else:
                continue

            rule_ok = (not cond_hit) if true_res == 'NG' else cond_hit
            if not rule_ok:
                task_pass = False
                for c in grp_a:
                    c['color'] = SEG_COLOR_NG
                    c['seg_ng'] = True
                details.append(f"[Rel NG] {r_name}: {meas_str}")
            else:
                details.append(f"[Rel OK] {r_name}: {meas_str}")
            hud_items.append({
                'type': 'SEG_TASK',
                'label': task_name,
                'status': 'OK' if rule_ok else 'NG',
                'is_ng': not rule_ok,
                'text': f"{task_name} | {r_name}: {meas_str}",
            })

            if draw_overlay:
                clr = SEG_COLOR_OK if rule_ok else SEG_COLOR_NG
                # Tô viền vàng vùng giao cắt A ∩ B nếu có
                if stats['inter_contours'] and mode in ('COVERAGE_A_ON_B', 'CONTAINMENT_A_IN_B', 'OVERLAP_AREA_PX', 'MASK_IOU_PCT'):
                    for cnt in stats['inter_contours']:
                        cv2.polylines(annotated, [cnt.reshape((-1, 1, 2))], True, SEG_COLOR_OVERLAP, max(2, line_th), cv2.LINE_AA)
                ca = (int(grp_a[0].get('cx', 0)), int(grp_a[0].get('cy', 0)))
                cb = (int(grp_b[0].get('cx', 0)), int(grp_b[0].get('cy', 0)))
                _draw_dashed_line_rgb(annotated, ca, cb, SEG_COLOR_YELLOW, max(1, line_th - 1))
                mid = ((ca[0] + cb[0]) // 2, (ca[1] + cb[1]) // 2)
                _draw_seg_text(meas_str, mid[0] + 4, max(16, mid[1] - 4), clr)

        # ------------------------------------------------------------------
        # PHẦN C: VÙNG ROI CHUYÊN BIỆT CHO MASK (MASK ROI ZONE)
        # ------------------------------------------------------------------
        if roi_zones_raw:
            for z in resolve_dynamic_seg_zones(roi_zones_raw, draw_candidates, img_w, img_h):
                z_name = str(z.get('name') or 'Seg ROI')
                rule_en = bool(z.get('rule_enabled', True))
                z_type = str(z.get('zone_type') or 'INSPECTION').strip().upper()
                ex_scope = str(z.get('exclusion_scope') or 'INSIDE').strip().upper()
                tgt_lbl = str(z.get('target_label') or 'ALL').strip()
                tgt_low = tgt_lbl.lower()
                pos_mode = str(z.get('position_mode') or 'MASK_ANY').strip().upper()
                min_ov = float(z.get('min_overlap_pct', 10.0) or 10.0)
                rect = z.get('rect', [0, 0, 1, 1])

                if not z.get('matched_anchor', True) or rect[0] < 0:
                    if rule_en and z_type == 'PRESENCE':
                        if _eval_count_op(0, str(z.get('count_operator') or '<'), int(z.get('target_count', 1))):
                            task_pass = False
                            details.append(f"[ROI NG] {z_name}: thiếu nhãn định vị '{z.get('anchor_label')}'")
                            hud_items.append({
                                'type': 'SEG_TASK',
                                'label': task_name,
                                'status': 'NG',
                                'is_ng': True,
                                'text': f"{task_name} | ROI {z_name}: missing anchor '{z.get('anchor_label')}'",
                            })
                    continue

                zone_ok = True
                zone_tag = z_name
                if not rule_en:
                    z_color = SEG_COLOR_CYAN
                    zone_tag += " [HIGHLIGHT]"
                elif z_type == 'EXCLUSION':
                    z_color = SEG_COLOR_PURPLE if ex_scope == 'OUTSIDE' else SEG_COLOR_NG
                    zone_tag += " [MASK OUT]" if ex_scope == 'OUTSIDE' else " [MASK IN]"
                elif z_type == 'PRESENCE':
                    t_cnt = int(z.get('target_count', 1))
                    c_op = str(z.get('count_operator') or '<').strip()
                    matched_in = [
                        c for c in draw_candidates
                        if not c.get('is_excluded')
                        and (tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low)
                        and is_seg_matching_zone(c, rect, img_w, img_h, pos_mode, min_ov)
                    ]
                    cnt = len(matched_in)
                    if _eval_count_op(cnt, c_op, t_cnt):
                        zone_ok = False
                        task_pass = False
                        for c in matched_in:
                            if str(z.get('target_role') or 'OK_LABEL').upper() == 'NG_LABEL':
                                c['color'] = SEG_COLOR_NG
                        details.append(f"[ROI NG] {z_name}: {tgt_lbl}={cnt} ({c_op}{t_cnt})")
                    else:
                        details.append(f"[ROI OK] {z_name}: {tgt_lbl}={cnt}")
                    hud_items.append({
                        'type': 'SEG_TASK',
                        'label': task_name,
                        'status': 'OK' if zone_ok else 'NG',
                        'is_ng': not zone_ok,
                        'text': f"{task_name} | ROI {z_name}: {tgt_lbl} sl={cnt} (NG:{c_op}{t_cnt})",
                    })
                    z_color = SEG_COLOR_BLUE if zone_ok else SEG_COLOR_NG
                    zone_tag += f" [{cnt} {'OK' if zone_ok else 'NG'}]"
                else:  # INSPECTION
                    hits = [
                        c for c in active_cands
                        if (tgt_low in ('all', '', 'tất cả') or str(c.get('label') or '').strip().lower() == tgt_low)
                        and is_seg_matching_zone(c, rect, img_w, img_h, pos_mode, min_ov)
                    ]
                    if hits:
                        zone_ok = False
                        task_pass = False
                        for c in hits:
                            c['color'] = SEG_COLOR_NG
                        details.append(f"[ROI NG] {z_name}: phát hiện {len(hits)} lỗi")
                    else:
                        details.append(f"[ROI OK] {z_name}: 0 lỗi")
                    hud_items.append({
                        'type': 'SEG_TASK',
                        'label': task_name,
                        'status': 'OK' if zone_ok else 'NG',
                        'is_ng': not zone_ok,
                        'text': f"{task_name} | ROI {z_name}: {tgt_lbl} sl={len(hits)}",
                    })
                    z_color = SEG_COLOR_OK if zone_ok else SEG_COLOR_NG
                    zone_tag += f" [{'OK' if zone_ok else 'NG'}]"

                if draw_overlay:
                    x1 = int(round(min(rect[0], rect[2]) * img_w))
                    y1 = int(round(min(rect[1], rect[3]) * img_h))
                    x2 = int(round(max(rect[0], rect[2]) * img_w))
                    y2 = int(round(max(rect[1], rect[3]) * img_h))
                    if (not rule_en) or z_type == 'EXCLUSION':
                        _draw_dashed_rect_rgb(annotated, x1, y1, x2, y2, z_color, line_th)
                    else:
                        cv2.rectangle(annotated, (x1, y1), (x2, y2), z_color, line_th, cv2.LINE_AA)

                    if z.get('is_dynamic') and str(z.get('follow_mode') or '').upper() == 'OFFSET' and z.get('anchor_center'):
                        acx = int(round(z['anchor_center'][0] * img_w))
                        acy = int(round(z['anchor_center'][1] * img_h))
                        rcx, rcy = (x1 + x2) // 2, (y1 + y2) // 2
                        _draw_dashed_line_rgb(annotated, (acx, acy), (rcx, rcy), SEG_COLOR_YELLOW, max(1, line_th - 1))
                        cv2.circle(annotated, (acx, acy), max(3, int(4 * scale)), SEG_COLOR_YELLOW, -1, cv2.LINE_AA)

                    _draw_seg_text(zone_tag, x1, max(14, y1 - 6), z_color)

        effective_pass = task_pass if action_on_fail == 'NG' else True
        if not effective_pass:
            all_pass = False

        reg = str(task.get('assign_register') or '').strip()
        v_ok = task.get('value_ok', task.get('Value_OK', task.get('value_bit_on', 1)))
        v_ng = task.get('value_ng', task.get('Value_NG', task.get('value_bit_off', 0)))
        if reg and any(ch.isdigit() for ch in reg):
            if not task_pass:
                ng_regs.add(reg)
                # Loại bỏ mọi giá trị OK đã thêm trước đó cho cùng thanh ghi reg (NG LUÔN WIN)
                plc_to_send = [(r, v) for (r, v) in plc_to_send if r != reg]
                plc_to_send.append((reg, v_ng))
            elif reg not in ng_regs:
                plc_to_send.append((reg, v_ok))

        task_results.append({
            'task_id': task.get('id'),
            'task_name': task_name,
            'task_type': 'SEG_INSPECTION',
            'passed': task_pass,
            'effective_pass': effective_pass,
            'details': details,
            'hud_items': hud_items,
            'register': reg,
            'value_ok': v_ok,
            'value_ng': v_ng,
        })

    return annotated, all_pass, task_results, plc_to_send
