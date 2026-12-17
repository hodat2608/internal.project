"""
Module: task_calculator_engine.py
Mục đích: Engine tính toán và phán định các Task quan hệ tọa độ, kích thước hình học và không gian đa nhãn.
Đặc tính:
1. Thuật toán Safe Evaluator (không dùng eval() nguy hiểm).
2. Xử lý đa chế độ quan hệ đối tượng (Instance Scope):
   - 1 vs 1: So sánh trực tiếp 1 đối tượng A với 1 đối tượng B (hoặc hằng số).
   - N vs 1 (ALL_A_IN_ONE_B): Mọi đối tượng mang nhãn A được kiểm tra với vật thể chứa B (VD: Tập hợp linh kiện trong khay chứa / Vùng giới hạn). Bất kỳ đối tượng A nào vi phạm/vượt ra ngoài biên thì Rule bị NG!
   - 1 vs N (ONE_A_IN_ANY_B): 1 đối tượng A kiểm tra với tập hợp nhiều vùng cấm/giới hạn B (VD: Chi tiết/sản phẩm đi vào bất kỳ vùng cấm nào thì NG).
   - N vs N (ALL_A_VS_ALL_B): Toàn bộ đối tượng A kiểm tra với toàn bộ đối tượng B.
3. Hỗ trợ toán tử không gian mở rộng: INSIDE (nằm trong), OUTSIDE (nằm ngoài), OVERLAP (giao/chạm).
4. Vẽ trực quan đường đo / mũi tên / delta / highlight các box vi phạm đỏ rực lên ảnh (xanh lá = OK, đỏ = NG vi phạm).
5. Xuất danh sách thanh ghi PLC cần kích hoạt khi có Task vi phạm NG.
"""

import unicodedata
import cv2
import numpy as np
import pandas as pd
from typing import List, Dict, Any, Tuple, Optional
from app_logger.app_logger import get_logger

_log = get_logger('module_3.task_calculator_engine')


def _to_ascii_hud(text: Any) -> str:
    """Chuẩn hóa chuỗi sang ASCII an toàn cho OpenCV cv2.putText (tránh lỗi font ???)."""
    s = str(text or '')
    s = s.replace('đ', 'd').replace('Đ', 'D')
    return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii').strip()


def _draw_dashed_line_cv(img, pt1, pt2, color, thickness: int = 1, dash_len: int = 8, gap_len: int = 6):
    """Vẽ đường nét đứt mảnh khử răng cưa nối từ pt1 đến pt2 trên ảnh OpenCV."""
    x1, y1 = int(pt1[0]), int(pt1[1])
    x2, y2 = int(pt2[0]), int(pt2[1])
    dist = float(np.hypot(x2 - x1, y2 - y1))
    if dist < 1.0:
        return
    dx = (x2 - x1) / dist
    dy = (y2 - y1) / dist
    step = max(2, dash_len + gap_len)
    curr = 0.0
    while curr < dist:
        end_d = min(dist, curr + dash_len)
        p_start = (int(round(x1 + curr * dx)), int(round(y1 + curr * dy)))
        p_end = (int(round(x1 + end_d * dx)), int(round(y1 + end_d * dy)))
        cv2.line(img, p_start, p_end, color, thickness, cv2.LINE_AA)
        curr += step


def _calc_overlay_style(img_w: int, img_h: int) -> Dict[str, Any]:
    """
    Tính toán tỷ lệ cỡ chữ & nét vẽ overlay tỷ lệ thuận với kích thước ảnh (chuẩn tham chiếu ~1600px).
    - Ảnh lớn (~1540x1660): ov_scale ≈ 1.00 → font_scale ≈ 0.90, thick = 2 (hài hòa, rõ nét).
    - Ảnh nhỏ (~708x708):   ov_scale ≈ 0.44 → font_scale ≈ 0.40, thick = 1 (gọn gàng, không che object).
    """
    ref_dim = (float(img_w) + float(img_h)) / 2.0
    ov_scale = max(0.25, min(2.2, ref_dim / 1600.0))
    font_scale = max(0.28, min(1.80, 0.90 * ov_scale))
    font_thick = 1 if font_scale < 0.62 else max(2, int(round(2.2 * ov_scale)))
    sub_font_scale = max(0.26, min(1.40, font_scale * 0.78))
    sub_font_thick = 1 if sub_font_scale < 0.62 else max(2, int(round(2.0 * ov_scale)))
    return {
        'scale': ov_scale,
        'font_scale': font_scale,
        'font_thick': font_thick,
        'sub_font_scale': sub_font_scale,
        'sub_font_thick': sub_font_thick,
        'main_thick': max(1, int(round(3.0 * ov_scale))),
        'guide_thick': 1,
        'dash_thick': max(1, int(round(1.5 * ov_scale))),
        'dash_len': max(4, int(round(8.0 * ov_scale))),
        'gap_len': max(3, int(round(6.0 * ov_scale))),
        'tick_len': max(4, int(round(9.0 * ov_scale))),
        'dot_radius': max(3, int(round(6.0 * ov_scale))),
        'pad': max(2, int(round(6.0 * ov_scale))),
    }


def _draw_fitted_overlay_label(
    img: np.ndarray,
    text: str,
    anchor_x: int,
    anchor_y: int,
    color: Tuple[int, int, int],
    font_scale: float,
    font_thick: int,
    pad: int = 4,
    bg_color: Optional[Tuple[int, int, int]] = (20, 20, 30),
    max_width_ratio: float = 0.68,
    placed_rects: Optional[List[Tuple[int, int, int, int]]] = None,
):
    """
    Vẽ text đo lường lên ảnh có:
      - Tự thu gọn font nếu chuỗi quá dài so với chiều rộng ảnh (tránh tràn / che kín object).
      - Tự kẹp tọa độ gọn trong khung ảnh.
      - Tự dịch lên/xuống nếu đè lên nhãn đo đã vẽ trước đó trên cùng frame.
    """
    safe_txt = _to_ascii_hud(text)
    if not safe_txt or img is None:
        return
    img_h, img_w = img.shape[:2]
    font = cv2.FONT_HERSHEY_SIMPLEX
    fit_scale = float(font_scale)
    fit_thick = int(font_thick)

    (tw, th), baseline = cv2.getTextSize(safe_txt, font, fit_scale, fit_thick)
    max_w = max(80, int(img_w * max_width_ratio) - pad * 2)
    if tw > max_w and tw > 0:
        fit_scale = max(0.26, fit_scale * (max_w / float(tw)))
        fit_thick = 1 if fit_scale < 0.62 else max(1, fit_thick)
        (tw, th), baseline = cv2.getTextSize(safe_txt, font, fit_scale, fit_thick)

    tx = max(pad + 2, min(int(anchor_x), img_w - tw - pad - 2))
    ty = max(th + pad + 2, min(int(anchor_y), img_h - baseline - pad - 2))

    box_h = th + baseline + pad * 2 + 2

    def _rect_at(cy: int) -> Tuple[int, int, int, int]:
        return (tx - pad, cy - th - pad, tx + tw + pad, cy + baseline + max(2, pad // 2))

    def _intersects(r1, r2) -> bool:
        return not (r1[2] <= r2[0] or r1[0] >= r2[2] or r1[3] <= r2[1] or r1[1] >= r2[3])

    rect = _rect_at(ty)
    if placed_rects is not None:
        if any(_intersects(rect, pr) for pr in placed_rects):
            step = box_h + 3
            for k in range(1, 6):
                found_free = False
                for sign in (-1, 1):
                    cand_y = ty + sign * k * step
                    if cand_y - th - pad >= 2 and cand_y + baseline + pad <= img_h - 2:
                        cand_r = _rect_at(cand_y)
                        if not any(_intersects(cand_r, pr) for pr in placed_rects):
                            ty = cand_y
                            rect = cand_r
                            found_free = True
                            break
                if found_free:
                    break
        placed_rects.append(rect)

    if bg_color is not None:
        cv2.rectangle(img, (max(0, rect[0]), max(0, rect[1])), (min(img_w - 1, rect[2]), min(img_h - 1, rect[3])), bg_color, -1)
    cv2.putText(img, safe_txt, (tx, ty), font, fit_scale, color, fit_thick, cv2.LINE_AA)


def _fmt_meas_val(val_px: float, unit: str = 'px', mm_per_px: float = 0.2645833, signed: bool = False) -> str:
    """Quy đổi giá trị đo từ đơn vị gốc Pixel (px) sang Millimeter (mm) khi hiển thị (chỉ phục vụ hiển thị)."""
    u = str(unit or 'px').strip().lower()
    if u == 'mm':
        scale = float(mm_per_px) if (mm_per_px and float(mm_per_px) > 0) else 0.2645833
        v_mm = float(val_px) * scale
        return f"{v_mm:+.2f}mm" if signed else f"{v_mm:.2f}mm"
    return f"{float(val_px):+.1f}px" if signed else f"{float(val_px):.1f}px"


def format_rule_hud_desc(r: Dict[str, Any]) -> str:
    """
    Định dạng chuỗi mô tả kết quả đo chi tiết cho 1 rule trong Task Rule Calculator
    để hiển thị lên INSPECTION HUD (dùng chung cho cả trạng thái OK lẫn NG, cho mọi toán tử).
    Hỗ trợ quy đổi hiển thị Pixel (px) → Millimeter (mm) dựa trên gốc Pixel.
    """
    reason = r.get('reason')
    if reason:
        return _to_ascii_hud(reason)

    lbl1 = _to_ascii_hud(r.get('label_1', ''))
    lbl2 = _to_ascii_hud(r.get('label_2', ''))
    op = str(r.get('operator') or '').upper().strip()
    p1 = _to_ascii_hud(r.get('param_1', ''))
    p2 = _to_ascii_hud(r.get('param_2', ''))
    scope = str(r.get('scope') or '1_VS_1').upper().strip()
    target_type = str(r.get('target_type') or 'LABEL').upper().strip()
    rule_pass = bool(r.get('pass', False))
    cond_matched = r.get('cond_matched')
    u = str(r.get('display_unit') or 'px').strip().lower()
    k_mm = float(r.get('mm_per_pixel') or 0.2645833)

    def _fv(v, signed=False):
        return _fmt_meas_val(float(v), u, k_mm, signed=signed)

    # 1. Các phạm vi đa đối tượng (N vs 1, 1 vs N, N vs N)
    if scope == 'ALL_A_IN_ONE_B':
        total = int(r.get('total_count', 0) or 0)
        viol = int(r.get('violating_count', 0) or 0)
        ok_cnt = max(0, total - viol)
        meas_vals = r.get('measured_vals') or []
        val_part = ""
        if meas_vals:
            val_part = f", val={_fv(min(meas_vals))}..{_fv(max(meas_vals))}" if len(meas_vals) > 1 else f", val={_fv(meas_vals[0])}"
        status_part = f"{ok_cnt}/{total} OK" if rule_pass else f"{viol}/{total} NG"
        return f"{lbl1} {op} {lbl2} ({status_part}{val_part})"

    if scope == 'ONE_A_IN_ANY_B':
        total = int(r.get('total_zones', 0) or 0)
        viol = len(r.get('violating_zones') or [])
        ok_cnt = max(0, total - viol)
        meas_vals = r.get('measured_vals') or []
        val_part = ""
        if meas_vals:
            val_part = f", val={_fv(min(meas_vals))}..{_fv(max(meas_vals))}" if len(meas_vals) > 1 else f", val={_fv(meas_vals[0])}"
        status_part = f"{ok_cnt}/{total} zones OK" if rule_pass else f"{viol}/{total} zones NG"
        return f"{lbl1} {op} {lbl2} ({status_part}{val_part})"

    if scope == 'ALL_A_VS_ALL_B':
        total = int(r.get('total_pairs', 0) or 0)
        viol = len(r.get('all_violating') or [])
        ok_cnt = max(0, total - viol)
        meas_vals = r.get('measured_vals') or []
        val_part = ""
        if meas_vals:
            val_part = f", val={_fv(min(meas_vals))}..{_fv(max(meas_vals))}" if len(meas_vals) > 1 else f", val={_fv(meas_vals[0])}"
        status_part = f"{ok_cnt}/{total} pairs OK" if rule_pass else f"{viol}/{total} pairs NG"
        return f"{lbl1} {op} {lbl2} ({status_part}{val_part})"

    # 2. Toán tử đo khoảng cách (DIST_, DIST_X_, DIST_Y_)
    if op.startswith('DIST_') or r.get('is_distance'):
        comp_op = op.replace('DIST_X_', '').replace('DIST_Y_', '').replace('DIST_', '')
        d_val = float(r.get('lhs_val', 0.0) or 0.0)
        thresh = float(r.get('rhs_val', 0.0) or 0.0)
        pfx = "DistX" if op.startswith('DIST_X_') else ("DistY" if op.startswith('DIST_Y_') else "Dist")
        pair_tag = f"{pfx}[{lbl1}.{p1}-{lbl2}.{p2}]" if lbl2 else f"{pfx}[{lbl1}.{p1}]"
        if comp_op.upper() == 'BETWEEN':
            min_v = float(r.get('min_value', 0.0) or 0.0)
            max_v = float(r.get('max_value', 0.0) or 0.0)
            return f"{pair_tag}: {_fv(d_val)} (Range {_fv(min_v)}..{_fv(max_v)})"
        if cond_matched is False:
            return f"{pair_tag}: {_fv(d_val)} (limit {comp_op} {_fv(thresh)})"
        return f"{pair_tag}: {_fv(d_val)} {comp_op} {_fv(thresh)}"

    # 3. Toán tử không gian (INSIDE / OUTSIDE / OVERLAP)
    if op in ('INSIDE', 'OUTSIDE', 'OVERLAP') or r.get('is_spatial'):
        state_str = "Matched" if cond_matched else "NotMatched"
        return f"{lbl1} {op} {lbl2} ({state_str})"

    # 4. Các toán tử số học tọa độ / kích thước (<, <=, >, >=, ==, !=, BETWEEN)
    v1 = r.get('lhs_val')
    v2 = r.get('rhs_val')
    if op == 'BETWEEN':
        min_v = float(r.get('min_value', 0.0) or 0.0)
        max_v = float(r.get('max_value', 0.0) or 0.0)
        if v1 is not None:
            return f"{lbl1}.{p1}: {_fv(v1)} (Range {_fv(min_v)}..{_fv(max_v)})"
        return f"{lbl1}.{p1} BETWEEN {_fv(min_v)}..{_fv(max_v)}"

    if target_type == 'CONSTANT' or not lbl2:
        if v1 is not None and v2 is not None:
            if cond_matched is False:
                return f"{lbl1}.{p1}: {_fv(v1)} (limit {op} {_fv(v2)})"
            return f"{lbl1}.{p1}: {_fv(v1)} {op} {_fv(v2)}"
        return f"{lbl1}.{p1} {op}"

    if v1 is not None and v2 is not None:
        if op in ('<', '<=', '>', '>=', '==', '!='):
            m_op = str(r.get('math_op') or 'NONE').strip()
            off_v = r.get('offset_val')
            rhs_base = r.get('rhs_base')
            if rhs_base is None:
                rhs_base = v2
            raw_dist = abs(float(v1) - float(rhs_base))

            if m_op in ('+', '-') and off_v is not None:
                off_abs = abs(float(off_v))
                rhs_expr = f"{lbl2}.{p2} {m_op} {_fv(off_abs)}"
                u_sfx = 'mm' if u == 'mm' else 'px'
                d_str = _fv(raw_dist)
                d_num = d_str[:-len(u_sfx)] if d_str.endswith(u_sfx) else d_str
                dist_note = f"[dist:{d_num}/{_fv(off_abs)}]"
            elif m_op in ('*', '/') and off_v is not None:
                rhs_expr = f"{lbl2}.{p2} {m_op} {float(off_v):g}"
                dist_note = f"[dist:{_fv(raw_dist)}]"
            else:
                rhs_expr = f"{lbl2}.{p2}"
                dist_note = f"[dist:{_fv(raw_dist)}]"

            return f"{lbl1}.{p1} {op} {rhs_expr} ({_fv(v1)} vs {_fv(v2)}) {dist_note}"
        return f"{lbl1}.{p1} {op} {lbl2}.{p2} ({_fv(v1)} vs {_fv(v2)})"
    return f"{lbl1}.{p1} {op} {lbl2}.{p2}"


def get_box_param(box: Dict[str, Any], param_name: str) -> float:
    """Trích xuất tham số tọa độ hoặc kích thước từ 1 Bounding Box."""
    xmin = float(box['xmin'])
    ymin = float(box['ymin'])
    xmax = float(box['xmax'])
    ymax = float(box['ymax'])
    
    param = param_name.upper().strip()
    if param in ('X_MIN', 'XMIN', 'LEFT'):
        return xmin
    elif param in ('X_MAX', 'XMAX', 'RIGHT'):
        return xmax
    elif param in ('Y_MIN', 'YMIN', 'TOP'):
        return ymin
    elif param in ('Y_MAX', 'YMAX', 'BOTTOM'):
        return ymax
    elif param in ('WIDTH', 'W'):
        return max(0.0, xmax - xmin)
    elif param in ('HEIGHT', 'H'):
        return max(0.0, ymax - ymin)
    elif param in ('CENTER_X', 'CX'):
        return (xmin + xmax) / 2.0
    elif param in ('CENTER_Y', 'CY'):
        return (ymin + ymax) / 2.0
    return 0.0


def get_param_point(box: Dict[str, Any], param_name: str) -> Tuple[int, int]:
    """Lấy điểm tọa độ (x, y) trên box để vẽ đường gióng/mũi tên trực quan."""
    xmin = int(box['xmin'])
    ymin = int(box['ymin'])
    xmax = int(box['xmax'])
    ymax = int(box['ymax'])
    cx = (xmin + xmax) // 2
    cy = (ymin + ymax) // 2

    param = param_name.upper().strip()
    if param in ('X_MIN', 'LEFT'):
        return (xmin, cy)
    elif param in ('X_MAX', 'RIGHT'):
        return (xmax, cy)
    elif param in ('Y_MIN', 'TOP'):
        return (cx, ymin)
    elif param in ('Y_MAX', 'BOTTOM'):
        return (cx, ymax)
    elif param in ('WIDTH', 'W'):
        return (cx, ymax)
    elif param in ('HEIGHT', 'H'):
        return (xmax, cy)
    else:  # Center / FULL_BOX
        return (cx, cy)


def select_best_box(boxes: List[Dict[str, Any]], strategy: str = 'BEST_CONF') -> Optional[Dict[str, Any]]:
    """Lựa chọn box mục tiêu từ danh sách các box cùng nhãn theo chiến lược."""
    if not boxes:
        return None
    strategy = (strategy or 'BEST_CONF').upper()
    if strategy == 'LEFTMOST':
        return min(boxes, key=lambda b: float(b['xmin']))
    elif strategy == 'RIGHTMOST':
        return max(boxes, key=lambda b: float(b['xmax']))
    elif strategy == 'TOPMOST':
        return min(boxes, key=lambda b: float(b['ymin']))
    elif strategy == 'BOTTOMMOST':
        return max(boxes, key=lambda b: float(b['ymax']))
    else:  # BEST_CONF
        return max(boxes, key=lambda b: float(b.get('confidence', 0.0)))


def parse_math_offset(offset_expr: str, ref_box: Optional[Dict[str, Any]]) -> float:
    """
    Phân tích và tính toán an toàn giá trị bù trừ / tỷ lệ mở rộng.
    Hỗ trợ:
    - Hằng số số học: "15.5", "10", "-5"
    - Biểu thức tỷ lệ theo box tham chiếu: "Width / 3", "Height * 0.5"
    """
    if not offset_expr or str(offset_expr).strip() == '':
        return 0.0
    expr = str(offset_expr).strip().lower()
    
    try:
        return float(expr)
    except ValueError:
        pass

    if ref_box is not None:
        w = max(0.0, float(ref_box['xmax']) - float(ref_box['xmin']))
        h = max(0.0, float(ref_box['ymax']) - float(ref_box['ymin']))
        cleaned = expr.replace('width', str(w)).replace('height', str(h)).replace('w', str(w)).replace('h', str(h))
        if all(c in '0123456789.+-*/() ' for c in cleaned):
            try:
                return float(eval(cleaned, {"__builtins__": None}, {}))
            except Exception:
                pass

    return 0.0


def compare_values(lhs: float, op: str, rhs: float, min_val: float = 0.0, max_val: float = 0.0) -> bool:
    """Thực hiện phép so sánh hai giá trị số học (hỗ trợ cả tiền tố DIST_, DIST_X_, DIST_Y_)."""
    op = (op or '<').strip()
    if op.startswith('DIST_X_'):
        op = op.replace('DIST_X_', '')
    elif op.startswith('DIST_Y_'):
        op = op.replace('DIST_Y_', '')
    elif op.startswith('DIST_'):
        op = op.replace('DIST_', '')
    if op == '<':
        return lhs < rhs
    elif op == '<=':
        return lhs <= rhs
    elif op == '>':
        return lhs > rhs
    elif op == '>=':
        return lhs >= rhs
    elif op in ('==', '='):
        return abs(lhs - rhs) < 1.0
    elif op == '!=':
        return abs(lhs - rhs) >= 1.0
    elif op.upper() == 'BETWEEN':
        return min_val <= lhs <= max_val
    return False


def is_box_inside(box_a: Dict[str, Any], box_b: Dict[str, Any], margin: float = 0.0) -> bool:
    """
    Kiểm tra Box A có nằm hoàn toàn bên trong Box B hay không (có xét bù trừ margin).
    margin > 0 cho phép A được vượt quá mép B 1 khoảng margin mà vẫn tính là bên trong.
    margin < 0 yêu cầu A phải lùi sâu vào trong B ít nhất |margin| pixel.
    """
    ax1, ay1, ax2, ay2 = float(box_a['xmin']), float(box_a['ymin']), float(box_a['xmax']), float(box_a['ymax'])
    bx1, by1, bx2, by2 = float(box_b['xmin']), float(box_b['ymin']), float(box_b['xmax']), float(box_b['ymax'])
    return (ax1 >= (bx1 - margin) and
            ay1 >= (by1 - margin) and
            ax2 <= (bx2 + margin) and
            ay2 <= (by2 + margin))


def is_box_outside(box_a: Dict[str, Any], box_b: Dict[str, Any], margin: float = 0.0) -> bool:
    """
    Kiểm tra Box A có hoàn toàn nằm ngoài Box B (không chạm/không giao nhau).
    """
    ax1, ay1, ax2, ay2 = float(box_a['xmin']), float(box_a['ymin']), float(box_a['xmax']), float(box_a['ymax'])
    bx1, by1, bx2, by2 = float(box_b['xmin']), float(box_b['ymin']), float(box_b['xmax']), float(box_b['ymax'])
    return (ax2 < (bx1 - margin) or
            ax1 > (bx2 + margin) or
            ay2 < (by1 - margin) or
            ay1 > (by2 + margin))


def is_box_overlapping(box_a: Dict[str, Any], box_b: Dict[str, Any], margin: float = 0.0) -> bool:
    """
    Kiểm tra Box A và Box B có giao nhau (hoặc chạm mép).
    """
    return not is_box_outside(box_a, box_b, margin)


def evaluate_single_pair(
    box_1: Dict[str, Any],
    box_2: Optional[Dict[str, Any]],
    rule: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Đánh giá điều kiện giữa 1 Box A và 1 Box B (hoặc hằng số) theo quy tắc rule.
    Trả về dict chứa:
    - cond_matched: bool (điều kiện so sánh có xảy ra không)
    - pass: bool (kết quả sau khi đối chiếu condition_true_result)
    - lhs_val, rhs_val, delta
    - is_spatial: bool
    """
    param_1 = rule.get('param_1', 'X_MIN')
    operator = (rule.get('operator') or '<').upper().strip()
    target_type = rule.get('target_type', 'LABEL')
    param_2 = rule.get('param_2', 'X_MIN')
    math_op = rule.get('math_op', 'NONE')
    math_operand_val = rule.get('math_operand_val', '0')
    min_val = float(rule.get('min_value', 0.0))
    max_val = float(rule.get('max_value', 0.0))
    condition_true_result = rule.get('condition_true_result', 'NG').upper()

    margin = parse_math_offset(math_operand_val, box_2) if math_op != 'NONE' else 0.0

    # 1. Các toán tử không gian (Spatial Operators)
    if operator in ('INSIDE', 'OUTSIDE', 'OVERLAP'):
        if box_2 is None:
            return {
                'cond_matched': False,
                'pass': False,
                'lhs_val': 0.0,
                'rhs_val': 0.0,
                'delta': 0.0,
                'is_spatial': True,
                'operator': operator,
                'reason': 'Missing target box for spatial comparison'
            }

        if operator == 'INSIDE':
            cond_matched = is_box_inside(box_1, box_2, margin)
        elif operator == 'OUTSIDE':
            cond_matched = is_box_outside(box_1, box_2, margin)
        else:  # OVERLAP
            cond_matched = is_box_overlapping(box_1, box_2, margin)

        if condition_true_result == 'NG':
            pair_pass = not cond_matched
        else:
            pair_pass = cond_matched

        return {
            'cond_matched': cond_matched,
            'pass': pair_pass,
            'lhs_val': 1.0 if cond_matched else 0.0,
            'rhs_val': 1.0,
            'delta': 0.0,
            'is_spatial': True,
            'operator': operator
        }

    # 1b. Toán tử đo khoảng cách giữa 2 cạnh bất kỳ (Edge Distance Comparison)
    elif operator.startswith('DIST_'):
        if box_2 is None:
            return {
                'cond_matched': False,
                'pass': False,
                'lhs_val': 0.0,
                'rhs_val': 0.0,
                'delta': 0.0,
                'is_spatial': False,
                'is_distance': True,
                'operator': operator,
                'reason': 'Missing target box for distance measurement'
            }

        pt1 = get_param_point(box_1, param_1)
        pt2 = get_param_point(box_2, param_2)

        if operator.startswith('DIST_X_'):
            dist_val = abs(float(pt1[0]) - float(pt2[0]))
            comp_op = operator.replace('DIST_X_', '')
        elif operator.startswith('DIST_Y_'):
            dist_val = abs(float(pt1[1]) - float(pt2[1]))
            comp_op = operator.replace('DIST_Y_', '')
        else:
            p1_u = (param_1 or '').upper()
            p2_u = (param_2 or '').upper()
            is_y1 = p1_u in ('Y_MIN', 'YMIN', 'TOP', 'Y_MAX', 'YMAX', 'BOTTOM')
            is_y2 = p2_u in ('Y_MIN', 'YMIN', 'TOP', 'Y_MAX', 'YMAX', 'BOTTOM')
            is_x1 = p1_u in ('X_MIN', 'XMIN', 'LEFT', 'X_MAX', 'XMAX', 'RIGHT')
            is_x2 = p2_u in ('X_MIN', 'XMIN', 'LEFT', 'X_MAX', 'XMAX', 'RIGHT')

            if is_y1 and is_y2:
                dist_val = abs(float(pt1[1]) - float(pt2[1]))
            elif is_x1 and is_x2:
                dist_val = abs(float(pt1[0]) - float(pt2[0]))
            else:
                dist_val = float(np.hypot(float(pt1[0]) - float(pt2[0]), float(pt1[1]) - float(pt2[1])))
            comp_op = operator.replace('DIST_', '')

        try:
            threshold = float(math_operand_val)
        except Exception:
            try:
                threshold = float(min_val)
            except Exception:
                threshold = 0.0

        cond_matched = compare_values(dist_val, comp_op, threshold, min_val, max_val)
        if condition_true_result == 'NG':
            pair_pass = not cond_matched
        else:
            pair_pass = cond_matched

        delta = dist_val - threshold
        return {
            'cond_matched': cond_matched,
            'pass': pair_pass,
            'lhs_val': dist_val,
            'rhs_val': threshold,
            'delta': delta,
            'is_spatial': False,
            'is_distance': True,
            'operator': operator,
            'pt1': pt1,
            'pt2': pt2
        }

    # 2. Các toán tử số học tọa độ / kích thước (<, <=, >, >=, ==, !=, BETWEEN)
    lhs_val = get_box_param(box_1, param_1)
    if target_type == 'LABEL' and box_2 is not None:
        rhs_base = get_box_param(box_2, param_2)
    else:
        try:
            rhs_base = float(min_val)
        except Exception:
            rhs_base = 0.0

    offset_num = 0.0
    if math_op != 'NONE':
        offset_num = parse_math_offset(math_operand_val, box_2)
        if math_op == '+':
            rhs_val = rhs_base + offset_num
        elif math_op == '-':
            rhs_val = rhs_base - offset_num
        elif math_op == '*':
            rhs_val = rhs_base * offset_num
        elif math_op == '/':
            rhs_val = rhs_base / offset_num if abs(offset_num) > 1e-6 else rhs_base
        else:
            rhs_val = rhs_base
    else:
        rhs_val = rhs_base

    cond_matched = compare_values(lhs_val, operator, rhs_val, min_val, max_val)
    if condition_true_result == 'NG':
        pair_pass = not cond_matched
    else:
        pair_pass = cond_matched

    delta = lhs_val - rhs_val
    return {
        'cond_matched': cond_matched,
        'pass': pair_pass,
        'lhs_val': lhs_val,
        'rhs_val': rhs_val,
        'rhs_base': rhs_base,
        'math_op': math_op,
        'offset_val': offset_num,
        'delta': delta,
        'is_spatial': False,
        'operator': operator
    }


def evaluate_task_calculator(
    image_bgr: Optional[np.ndarray],
    valid_detections: Any,
    tasks_config: List[Dict[str, Any]],
    draw_overlay: bool = True
) -> Tuple[Optional[np.ndarray], bool, List[Dict[str, Any]], List[Tuple[str, int]]]:
    """
    Hàm thực thi chính của Task Calculator Engine.
    Hỗ trợ đầy đủ các Scope: 1_VS_1, ALL_A_IN_ONE_B, ONE_A_IN_ANY_B, ALL_A_VS_ALL_B.
    """
    all_tasks_pass = True
    task_results = []
    plc_registers_to_send = []
    _ng_task_registers: set[str] = set()

    if not tasks_config:
        return image_bgr, True, [], []

    # Chuẩn hóa valid_detections thành List[dict]
    boxes_list: List[Dict[str, Any]] = []
    if isinstance(valid_detections, pd.DataFrame):
        for _, row in valid_detections.iterrows():
            boxes_list.append(row.to_dict())
    elif isinstance(valid_detections, (list, tuple)):
        for item in valid_detections:
            if isinstance(item, dict):
                boxes_list.append(item)
            elif hasattr(item, '__dict__'):
                boxes_list.append(item.__dict__)

    # Tạo bản sao ảnh nếu cần vẽ overlay
    result_img = image_bgr.copy() if (image_bgr is not None and draw_overlay) else image_bgr
    ov_style = _calc_overlay_style(result_img.shape[1], result_img.shape[0]) if (result_img is not None and draw_overlay) else None
    placed_label_rects: List[Tuple[int, int, int, int]] = []

    # Gom nhóm boxes theo tên nhãn
    boxes_by_label: Dict[str, List[Dict[str, Any]]] = {}
    for b in boxes_list:
        lbl = str(b.get('name') or b.get('label') or b.get('class') or '').strip()
        if lbl:
            boxes_by_label.setdefault(lbl, []).append(b)

    for task in tasks_config:
        if not task.get('enabled', True):
            continue
        
        task_id = task.get('id')
        task_name = task.get('task_name', f'Task-{task_id}')
        logic_mode = task.get('logic_mode', 'ALL_PASS')
        rules = task.get('rules') or []
        assign_reg = (task.get('assign_register') or '').strip()
        val_state = task.get('value_state', task.get('Value_State'))
        val_ok = task.get('value_ok', task.get('Value_OK', task.get('value_bit_on')))
        val_ng = task.get('value_ng', task.get('Value_NG', task.get('value_bit_off')))
        val_on = task.get('value_bit_on')
        task_unit = str(task.get('display_unit') or 'px').strip().lower()
        if task_unit not in ('px', 'mm'):
            task_unit = 'px'
        try:
            task_mm_per_px = float(task.get('mm_per_pixel', 0.2645833) or 0.2645833)
            if task_mm_per_px <= 0:
                task_mm_per_px = 0.2645833
        except (ValueError, TypeError):
            task_mm_per_px = 0.2645833
        show_overlay_text = bool(task.get('show_overlay_text', True))

        evaluated_rules = []

        for rule in rules:
            if not rule.get('enabled', True):
                continue

            lbl_1 = rule.get('label_1', '').strip()
            param_1 = rule.get('param_1', 'X_MIN')
            inst_strat_1 = rule.get('instance_select_1', 'BEST_CONF')
            inst_scope = (rule.get('instance_scope') or '1_VS_1').upper().strip()
            operator = (rule.get('operator') or '<').upper().strip()
            target_type = rule.get('target_type', 'LABEL')
            lbl_2 = rule.get('label_2', '').strip()
            param_2 = rule.get('param_2', 'X_MIN')
            inst_strat_2 = rule.get('instance_select_2', 'BEST_CONF')

            cand_1 = boxes_by_label.get(lbl_1, [])
            cand_2 = boxes_by_label.get(lbl_2, []) if target_type == 'LABEL' else []

            # ─────────────────────────────────────────────────────────────────
            # TRƯỜNG HỢP 1: N vs 1 (ALL_A_IN_ONE_B - TẬP HỢP ĐỐI TƯỢNG TRONG VÙNG CHỨA)
            # ─────────────────────────────────────────────────────────────────
            if inst_scope == 'ALL_A_IN_ONE_B':
                box_2 = select_best_box(cand_2, inst_strat_2)
                if box_2 is None:
                    evaluated_rules.append({
                        'rule_id': rule.get('id'),
                        'pass': False,
                        'scope': inst_scope,
                        'reason': f"Missing container label '{lbl_2}'",
                        'lhs_val': None, 'rhs_val': None
                    })
                    continue

                if not cand_1:
                    evaluated_rules.append({
                        'rule_id': rule.get('id'),
                        'pass': False,
                        'scope': inst_scope,
                        'reason': f"No object found for label '{lbl_1}'",
                        'lhs_val': None, 'rhs_val': None
                    })
                    continue

                violating_boxes = []
                passing_boxes = []
                measured_vals = []
                for b1 in cand_1:
                    res = evaluate_single_pair(b1, box_2, rule)
                    if not res.get('is_spatial') and res.get('lhs_val') is not None:
                        measured_vals.append(float(res['lhs_val']))
                    if not res['pass']:
                        violating_boxes.append((b1, res))
                    else:
                        passing_boxes.append((b1, res))

                rule_pass = (len(violating_boxes) == 0)
                evaluated_rules.append({
                    'rule_id': rule.get('id'),
                    'pass': rule_pass,
                    'scope': inst_scope,
                    'total_count': len(cand_1),
                    'violating_count': len(violating_boxes),
                    'violating_boxes': violating_boxes,
                    'measured_vals': measured_vals,
                    'container_box': box_2,
                    'label_1': lbl_1,
                    'label_2': lbl_2,
                    'param_1': param_1,
                    'param_2': param_2,
                    'operator': operator,
                    'display_unit': task_unit,
                    'mm_per_pixel': task_mm_per_px,
                })

                # Vẽ Overlay N vs 1 lên ảnh (tự co giãn cỡ chữ theo kích thước ảnh)
                if result_img is not None and draw_overlay and ov_style is not None:
                    st = ov_style
                    # 1. Vẽ Container B (Vùng quy chiếu B)
                    bx1, by1, bx2, by2 = int(box_2['xmin']), int(box_2['ymin']), int(box_2['xmax']), int(box_2['ymax'])
                    cv2.rectangle(result_img, (bx1, by1), (bx2, by2), (255, 165, 0), max(1, st['main_thick'] - 1), cv2.LINE_AA)
                    if show_overlay_text:
                        _draw_fitted_overlay_label(
                            result_img, f"CONTAINER B: {lbl_2}", bx1 + 4, max(by1 + 14, 14),
                            (255, 165, 0), st['sub_font_scale'], st['sub_font_thick'],
                            pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                        )

                    # 2. Vẽ các Box A hợp lệ (Xanh lá)
                    for b1, _ in passing_boxes:
                        x1, y1, x2, y2 = int(b1['xmin']), int(b1['ymin']), int(b1['xmax']), int(b1['ymax'])
                        cv2.rectangle(result_img, (x1, y1), (x2, y2), (0, 255, 0), 1, cv2.LINE_AA)
                        if show_overlay_text:
                            _draw_fitted_overlay_label(
                                result_img, f"{lbl_1} (OK)", x1, max(y1 - 4, 12),
                                (0, 255, 0), st['sub_font_scale'], 1,
                                pad=max(2, st['pad'] // 2), bg_color=None
                            )

                    # 3. Vẽ các Box A vi phạm (Đỏ đậm RGB + đường nối cảnh báo)
                    for b1, res in violating_boxes:
                        x1, y1, x2, y2 = int(b1['xmin']), int(b1['ymin']), int(b1['xmax']), int(b1['ymax'])
                        cv2.rectangle(result_img, (x1, y1), (x2, y2), (255, 35, 50), st['main_thick'], cv2.LINE_AA)
                        if show_overlay_text:
                            _draw_fitted_overlay_label(
                                result_img, f"NG: {lbl_1} ({operator})", x1, max(y1 - 6, 14),
                                (255, 35, 50), st['font_scale'], st['font_thick'],
                                pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                            )
                        cx_1 = (x1 + x2) // 2
                        cy_1 = (y1 + y2) // 2
                        cx_2 = (bx1 + bx2) // 2
                        cy_2 = (by1 + by2) // 2
                        cv2.line(result_img, (cx_1, cy_1), (cx_2, cy_2), (255, 220, 0), st['main_thick'], cv2.LINE_AA)

                    # Banner tóm tắt rule
                    if show_overlay_text:
                        summary_text = f"Rule[{rule.get('rule_name') or task_name}]: {len(violating_boxes)}/{len(cand_1)} violations ({'OK' if rule_pass else 'NG'})"
                        _draw_fitted_overlay_label(
                            result_img, summary_text, bx1, min(by2 + int(20 * st['scale']) + 6, result_img.shape[0] - 8),
                            (255, 35, 50) if not rule_pass else (0, 230, 60),
                            st['font_scale'], st['font_thick'],
                            pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                        )
                continue

            # ─────────────────────────────────────────────────────────────────
            # TRƯỜNG HỢP 2: 1 vs N (ONE_A_IN_ANY_B - ĐỐI TƯỢNG VS CÁC VÙNG GIỚI HẠN)
            # ─────────────────────────────────────────────────────────────────
            elif inst_scope == 'ONE_A_IN_ANY_B':
                box_1 = select_best_box(cand_1, inst_strat_1)
                if box_1 is None:
                    evaluated_rules.append({
                        'rule_id': rule.get('id'),
                        'pass': False,
                        'scope': inst_scope,
                        'reason': f"Missing object '{lbl_1}'",
                        'lhs_val': None, 'rhs_val': None
                    })
                    continue

                if not cand_2:
                    evaluated_rules.append({
                        'rule_id': rule.get('id'),
                        'pass': True,
                        'scope': inst_scope,
                        'reason': f"No zone found for '{lbl_2}'",
                        'lhs_val': None, 'rhs_val': None
                    })
                    continue

                violating_zones = []
                measured_vals = []
                for b2 in cand_2:
                    res = evaluate_single_pair(box_1, b2, rule)
                    if not res.get('is_spatial') and res.get('lhs_val') is not None:
                        measured_vals.append(float(res['lhs_val']))
                    if not res['pass']:
                        violating_zones.append((b2, res))

                rule_pass = (len(violating_zones) == 0)
                evaluated_rules.append({
                    'rule_id': rule.get('id'),
                    'pass': rule_pass,
                    'scope': inst_scope,
                    'item_box': box_1,
                    'violating_zones': violating_zones,
                    'measured_vals': measured_vals,
                    'total_zones': len(cand_2),
                    'label_1': lbl_1,
                    'label_2': lbl_2,
                    'param_1': param_1,
                    'param_2': param_2,
                    'operator': operator,
                    'display_unit': task_unit,
                    'mm_per_pixel': task_mm_per_px,
                })

                if result_img is not None and draw_overlay and ov_style is not None:
                    st = ov_style
                    x1, y1, x2, y2 = int(box_1['xmin']), int(box_1['ymin']), int(box_1['xmax']), int(box_1['ymax'])
                    color_1 = (255, 35, 50) if not rule_pass else (0, 230, 60)
                    cv2.rectangle(result_img, (x1, y1), (x2, y2), color_1, max(1, st['main_thick'] - 1) if rule_pass else st['main_thick'], cv2.LINE_AA)
                    if show_overlay_text:
                        _draw_fitted_overlay_label(
                            result_img, f"{lbl_1} ({'OK' if rule_pass else 'NG'})", x1, max(y1 - 6, 14),
                            color_1, st['font_scale'], st['font_thick'],
                            pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                        )

                    for b2 in cand_2:
                        bx1, by1, bx2, by2 = int(b2['xmin']), int(b2['ymin']), int(b2['xmax']), int(b2['ymax'])
                        is_violating_zone = any(b2 is vz[0] for vz in violating_zones)
                        zone_color = (255, 35, 50) if is_violating_zone else (255, 165, 0)
                        cv2.rectangle(result_img, (bx1, by1), (bx2, by2), zone_color, max(1, st['main_thick'] - 1) if is_violating_zone else 1, cv2.LINE_AA)
                        if show_overlay_text:
                            _draw_fitted_overlay_label(
                                result_img, f"ZONE: {lbl_2}", bx1, max(by1 - 4, 12),
                                zone_color, st['sub_font_scale'], 1,
                                pad=max(2, st['pad'] // 2), bg_color=None
                            )
                continue

            # ─────────────────────────────────────────────────────────────────
            # TRƯỜNG HỢP 3: N vs N (ALL_A_VS_ALL_B)
            # ─────────────────────────────────────────────────────────────────
            elif inst_scope == 'ALL_A_VS_ALL_B':
                if not cand_1 or not cand_2:
                    evaluated_rules.append({
                        'rule_id': rule.get('id'),
                        'pass': False,
                        'scope': inst_scope,
                        'reason': f"Missing label '{lbl_1}' or '{lbl_2}'",
                        'lhs_val': None, 'rhs_val': None
                    })
                    continue

                all_violating = []
                measured_vals = []
                for b1 in cand_1:
                    for b2 in cand_2:
                        res = evaluate_single_pair(b1, b2, rule)
                        if not res.get('is_spatial') and res.get('lhs_val') is not None:
                            measured_vals.append(float(res['lhs_val']))
                        if not res['pass']:
                            all_violating.append((b1, b2, res))

                rule_pass = (len(all_violating) == 0)
                evaluated_rules.append({
                    'rule_id': rule.get('id'),
                    'pass': rule_pass,
                    'scope': inst_scope,
                    'total_pairs': len(cand_1) * len(cand_2),
                    'all_violating': all_violating,
                    'measured_vals': measured_vals,
                    'label_1': lbl_1,
                    'label_2': lbl_2,
                    'param_1': param_1,
                    'param_2': param_2,
                    'operator': operator,
                    'display_unit': task_unit,
                    'mm_per_pixel': task_mm_per_px,
                })
                continue

            # ─────────────────────────────────────────────────────────────────
            # TRƯỜNG HỢP 4: 1 vs 1 TIÊU CHUẨN (1_VS_1)
            # ─────────────────────────────────────────────────────────────────
            box_1 = select_best_box(cand_1, inst_strat_1)
            box_2 = select_best_box(cand_2, inst_strat_2) if target_type == 'LABEL' else None

            if box_1 is None or (target_type == 'LABEL' and box_2 is None):
                rule_pass = False
                reason = f"Missing label '{lbl_1}' or '{lbl_2}'"
                evaluated_rules.append({
                    'rule_id': rule.get('id'),
                    'pass': rule_pass,
                    'scope': inst_scope,
                    'reason': reason,
                    'lhs_val': None,
                    'rhs_val': None
                })
                continue

            res = evaluate_single_pair(box_1, box_2, rule)
            rule_pass = res['pass']
            delta = res.get('delta', 0.0)

            evaluated_rules.append({
                'rule_id': rule.get('id'),
                'pass': rule_pass,
                'scope': inst_scope,
                'lhs_val': res.get('lhs_val'),
                'rhs_val': res.get('rhs_val'),
                'rhs_base': res.get('rhs_base'),
                'math_op': res.get('math_op', rule.get('math_op', 'NONE')),
                'offset_val': res.get('offset_val', 0.0),
                'delta': delta,
                'cond_matched': res.get('cond_matched'),
                'target_type': target_type,
                'min_value': rule.get('min_value', 0.0),
                'max_value': rule.get('max_value', 0.0),
                'box_1': box_1,
                'box_2': box_2,
                'param_1': param_1,
                'param_2': param_2,
                'label_1': lbl_1,
                'label_2': lbl_2,
                'operator': operator,
                'is_distance': res.get('is_distance', False),
                'is_spatial': res.get('is_spatial', False),
                'display_unit': task_unit,
                'mm_per_pixel': task_mm_per_px,
            })

            # Vẽ Overlay 1 vs 1 Lên Ảnh (tự động co giãn cỡ chữ & nét vẽ tỷ lệ thuận theo size ảnh)
            if result_img is not None and draw_overlay and box_1 is not None and ov_style is not None:
                st = ov_style
                main_thick = st['main_thick']
                guide_thick = st['guide_thick']
                dash_thick = st['dash_thick']
                tick_len = st['tick_len']
                dot_radius = st['dot_radius']
                ov_font_scale = st['font_scale']
                ov_font_thick = st['font_thick']

                draw_color = (255, 35, 50) if not rule_pass else (0, 230, 60)   # RGB: Đỏ khi NG / Xanh lá (Green) khi OK
                guide_color = (160, 160, 160)                                   # RGB: Xám mờ mảnh cho đường gióng vuông góc
                hyp_color = (255, 220, 0)                                       # RGB: Vàng tươi mảnh nét đứt cho cạnh huyền nối 2 điểm

                if res.get('is_spatial') and box_2 is not None:
                    # Toán tử không gian INSIDE / OUTSIDE / OVERLAP
                    bx1, by1, bx2, by2 = int(box_1['xmin']), int(box_1['ymin']), int(box_1['xmax']), int(box_1['ymax'])
                    cv2.rectangle(result_img, (bx1, by1), (bx2, by2), draw_color, main_thick, cv2.LINE_AA)
                    if show_overlay_text:
                        _draw_fitted_overlay_label(
                            result_img, f"{lbl_1} ({operator}: {'OK' if rule_pass else 'NG'})",
                            bx1, max(by1 - 6, 16), draw_color, ov_font_scale, ov_font_thick,
                            pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                        )

                    rx1, ry1, rx2, ry2 = int(box_2['xmin']), int(box_2['ymin']), int(box_2['xmax']), int(box_2['ymax'])
                    cv2.rectangle(result_img, (rx1, ry1), (rx2, ry2), (255, 165, 0), max(1, main_thick - 1), cv2.LINE_AA)
                    if show_overlay_text:
                        _draw_fitted_overlay_label(
                            result_img, f"{lbl_2}", rx1, max(ry1 - 6, 16),
                            (255, 165, 0), st['sub_font_scale'], st['sub_font_thick'],
                            pad=st['pad'], bg_color=(20, 20, 30), placed_rects=placed_label_rects
                        )
                elif box_2 is not None:
                    # Đo khoảng cách / tọa độ giữa 2 điểm
                    pt1 = res.get('pt1') or get_param_point(box_1, param_1)
                    pt2 = res.get('pt2') or get_param_point(box_2, param_2)

                    if res.get('is_distance'):
                        thresh = res.get('rhs_val', 0.0)
                        dist_v = res.get('lhs_val', 0.0)
                        d_str = _fmt_meas_val(dist_v, task_unit, task_mm_per_px)
                        t_str = _fmt_meas_val(thresh, task_unit, task_mm_per_px)
                        if operator.startswith('DIST_X_'):
                            comp_op = operator.replace('DIST_X_', '')
                            delta_str = f"DistX[{lbl_1}.{param_1}-{lbl_2}.{param_2}]: {d_str} {comp_op} {t_str} ({'OK' if rule_pass else 'NG'})"
                            y_line = int(pt1[1])
                            if abs(pt2[1] - y_line) > 2:
                                cv2.line(result_img, (pt2[0], y_line), pt2, guide_color, guide_thick, cv2.LINE_AA)
                            # Nét đứt màu vàng mảnh nối cạnh huyền giữa 2 điểm (đè lên đường xám nếu trùng trục)
                            _draw_dashed_line_cv(result_img, pt1, pt2, hyp_color, thickness=dash_thick, dash_len=st['dash_len'], gap_len=st['gap_len'])
                            cv2.line(result_img, (pt1[0], y_line), (pt2[0], y_line), draw_color, main_thick, cv2.LINE_AA)
                            cv2.line(result_img, (pt1[0], y_line - tick_len), (pt1[0], y_line + tick_len), draw_color, main_thick, cv2.LINE_AA)
                            cv2.line(result_img, (pt2[0], y_line - tick_len), (pt2[0], y_line + tick_len), draw_color, main_thick, cv2.LINE_AA)
                            mid_x = (pt1[0] + pt2[0]) // 2
                            mid_y = y_line
                        elif operator.startswith('DIST_Y_'):
                            comp_op = operator.replace('DIST_Y_', '')
                            delta_str = f"DistY[{lbl_1}.{param_1}-{lbl_2}.{param_2}]: {d_str} {comp_op} {t_str} ({'OK' if rule_pass else 'NG'})"
                            x_line = int(pt1[0])
                            if abs(pt2[0] - x_line) > 2:
                                cv2.line(result_img, (x_line, pt2[1]), pt2, guide_color, guide_thick, cv2.LINE_AA)
                            # Nét đứt màu vàng mảnh nối cạnh huyền giữa 2 điểm (đè lên đường xám nếu trùng trục)
                            _draw_dashed_line_cv(result_img, pt1, pt2, hyp_color, thickness=dash_thick, dash_len=st['dash_len'], gap_len=st['gap_len'])
                            cv2.line(result_img, (x_line, pt1[1]), (x_line, pt2[1]), draw_color, main_thick, cv2.LINE_AA)
                            cv2.line(result_img, (x_line - tick_len, pt1[1]), (x_line + tick_len, pt1[1]), draw_color, main_thick, cv2.LINE_AA)
                            cv2.line(result_img, (x_line - tick_len, pt2[1]), (x_line + tick_len, pt2[1]), draw_color, main_thick, cv2.LINE_AA)
                            mid_x = x_line
                            mid_y = (pt1[1] + pt2[1]) // 2
                        else:
                            comp_op = operator.replace('DIST_', '')
                            delta_str = f"Dist[{lbl_1}.{param_1}-{lbl_2}.{param_2}]: {d_str} {comp_op} {t_str} ({'OK' if rule_pass else 'NG'})"
                            cv2.line(result_img, pt1, pt2, draw_color, main_thick, cv2.LINE_AA)
                            mid_x = (pt1[0] + pt2[0]) // 2
                            mid_y = (pt1[1] + pt2[1]) // 2
                        cv2.circle(result_img, pt1, dot_radius, draw_color, -1, cv2.LINE_AA)
                        cv2.circle(result_img, pt2, dot_radius, draw_color, -1, cv2.LINE_AA)
                    else:
                        cv2.line(result_img, pt1, pt2, draw_color, main_thick, cv2.LINE_AA)
                        cv2.circle(result_img, pt1, dot_radius, draw_color, -1, cv2.LINE_AA)
                        cv2.circle(result_img, pt2, dot_radius, draw_color, -1, cv2.LINE_AA)
                        mid_x = (pt1[0] + pt2[0]) // 2
                        mid_y = (pt1[1] + pt2[1]) // 2
                        dl_str = _fmt_meas_val(delta, task_unit, task_mm_per_px, signed=True)
                        delta_str = f"Task[{task_name}] {dl_str} ({'OK' if rule_pass else 'NG'})"

                    if show_overlay_text:
                        _draw_fitted_overlay_label(
                            result_img, delta_str, mid_x, mid_y, draw_color,
                            ov_font_scale, ov_font_thick,
                            pad=st['pad'], bg_color=(20, 20, 30),
                            max_width_ratio=0.68, placed_rects=placed_label_rects
                        )

        # Đánh giá tổng kết quả của Task
        if not evaluated_rules:
            task_pass = True
        elif logic_mode == 'ALL_PASS':
            task_pass = all(r['pass'] for r in evaluated_rules)
        else:  # ANY_FAIL
            task_pass = not any(not r['pass'] for r in evaluated_rules)

        if not task_pass:
            all_tasks_pass = False
            if assign_reg:
                # Lấy value_ng (nếu có thì gửi, không có thì không gửi)
                v_ng = val_ng if val_ng is not None else val_on
                plc_val = None
                if v_ng is not None and str(v_ng).strip() != "" and str(v_ng).strip().lower() not in ('none', 'no value', 'null'):
                    try:
                        plc_val = int(v_ng)
                    except (ValueError, TypeError):
                        plc_val = v_ng

                # BẢO VỆ NG: Xóa bỏ mọi giá trị OK đã thêm trước đó cho thanh ghi này nếu có task trước đó OK dùng chung thanh ghi
                plc_registers_to_send = [(r, v) for r, v in plc_registers_to_send if str(r).strip() != assign_reg]
                if plc_val is not None:
                    plc_registers_to_send.append((assign_reg, plc_val))
                _ng_task_registers.add(assign_reg)
                _log.warning("Task '%s' (ID: %s) [NG] -> Trigger PLC Register %s = %s", task_name, task_id, assign_reg, plc_val)
        else:
            if assign_reg:
                plc_val = None
                if val_ok is not None and str(val_ok).strip() != "" and str(val_ok).strip().lower() not in ('none', 'no value', 'null'):
                    try:
                        plc_val = int(val_ok)
                    except (ValueError, TypeError):
                        plc_val = val_ok

                # BẢO VỆ NG: Chỉ thêm giá trị OK nếu thanh ghi này chưa từng bị NG bởi bất kỳ task nào trước đó
                if assign_reg not in _ng_task_registers:
                    if not any(str(r).strip() == assign_reg for r, _ in plc_registers_to_send):
                        if plc_val is not None:
                            plc_registers_to_send.append((assign_reg, plc_val))
                else:
                    _log.warning("Task '%s' (ID: %s) [OK] nhưng thanh ghi %s đã ghi nhận NG từ task khác -> Bảo vệ NG!", task_name, task_id, assign_reg)

        task_results.append({
            'task_id': task_id,
            'task_name': task_name,
            'pass': task_pass,
            'rules': evaluated_rules,
            'assign_register': assign_reg,
            'value_state': val_state,
            'Value_State': val_state,
            'value_ok': val_ok,
            'Value_OK': val_ok,
            'value_ng': val_ng,
            'Value_NG': val_ng,
            'value_bit_on': val_on
        })

    return result_img, all_tasks_pass, task_results, plc_registers_to_send
