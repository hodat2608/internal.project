# -*- coding: utf-8 -*-
"""
Shared Compact Inspection HUD Renderer (Phương án 2 + Show/Hide/NG-Only).

Mục tiêu:
  1. Dùng chung cho cả 4 engine (HBB v5, HBB v8, OBB, Segmentation) và màn hình live `main_core.py`
     mà không làm thay đổi logic phán định OK/NG hay cấu trúc trả về 5-tuple của bất kỳ engine nào.
  2. Chống phình to HUD trên ảnh nhỏ / nhiều Task:
     - Nhóm các nhãn đơn OK (`label - sl: N`) thành lưới đa cột (2-3 cột/dòng), giảm 50-65% chiều cao HUD.
     - Ưu tiên hiển thị toàn bộ mục [NG] lên trên cùng trước, sau đó đến Task [OK], rồi lưới nhãn [OK].
     - Khống chế chiều cao tối đa theo tỷ lệ chiều cao ảnh (tránh che mất sản phẩm), gom phần OK dư thành `... (+N more OK)`.
     - Tự co font và cắt gọn theo chiều rộng ảnh, khử dấu tiếng Việt về ASCII để OpenCV `cv2.putText` không lỗi `???`.
  3. Hỗ trợ 3 chế độ hiển thị:
     - "Show HUD"           : Hiển thị đầy đủ (đa cột gọn + giới hạn chiều cao).
     - "Show HUD (ONLY NG)" : Chỉ hiển thị Header thống kê + các mục [NG] (cực gọn khi toàn bộ OK).
     - "Hide HUD"           : Không vẽ HUD lên ảnh hiển thị live (ảnh sản phẩm + khung box/mask sạch).
"""

import re
import unicodedata
import cv2
import numpy as np

COLOR_OK = (34, 197, 94)    # Emerald Green (RGB)
COLOR_NG = (239, 68, 68)    # Rose Red (RGB)

HUD_MODE_SHOW = "Show HUD"
HUD_MODE_HIDE = "Hide HUD"
HUD_MODE_NG_ONLY = "Show HUD (ONLY NG)"

_VALID_HUD_MODES = {
    "show hud": HUD_MODE_SHOW,
    "hide hud": HUD_MODE_HIDE,
    "show hud (only ng)": HUD_MODE_NG_ONLY,
    "only ng": HUD_MODE_NG_ONLY,
    "show hud (ng only)": HUD_MODE_NG_ONLY,
    "ng only": HUD_MODE_NG_ONLY,
}

_SINGLE_LABEL_PATTERN = re.compile(r"^(.+?)\s*-\s*sl:\s*(\d+)\s*$", re.IGNORECASE)


def normalize_hud_mode(mode) -> str:
    """Chuẩn hóa chuỗi chế độ hiển thị HUD về 1 trong 3 giá trị chuẩn."""
    if not mode:
        return HUD_MODE_SHOW
    key = str(mode).strip().lower()
    return _VALID_HUD_MODES.get(key, HUD_MODE_SHOW)


def to_ascii_hud(text: str) -> str:
    """Chuyển chuỗi tiếng Việt / ký tự Unicode sang ASCII an toàn cho OpenCV cv2.putText."""
    if not text:
        return ""
    s = str(text)
    replacements = {
        "Đ": "D", "đ": "d",
        "≥": ">=", "≤": "<=", "≠": "!=",
        "×": "x", "²": "2", "°": "deg",
        "–": "-", "—": "-", "•": "-",
        "→": "->", "←": "<-", "±": "+/-",
    }
    for src, dst in replacements.items():
        if src in s:
            s = s.replace(src, dst)
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.encode("ascii", "ignore").decode("ascii")


def _parse_hud_items(fail_labels) -> tuple:
    """
    Chuẩn hóa danh sách fail_labels (hỗ trợ cả dict chuẩn mới và string cũ)
    thành (ng_items, ok_task_items, ok_label_items, ng_count, ok_count).
    """
    ng_items = []
    ok_task_items = []
    ok_label_items = []
    ng_count = 0
    ok_count = 0

    if not fail_labels:
        return ng_items, ok_task_items, ok_label_items, 0, 0

    for item in fail_labels:
        item_type = ""
        compact_label = ""
        if isinstance(item, dict):
            is_ng = bool(item.get("is_ng", item.get("status") == "NG"))
            status_str = "NG" if is_ng else "OK"
            item_type = str(item.get("type") or "").upper()
            raw_text = item.get("text")
            if raw_text:
                clean_text = to_ascii_hud(raw_text).strip()
            else:
                lbl = to_ascii_hud(item.get("label", "")).strip()
                cnt = item.get("count", 0)
                clean_text = f"{lbl} - sl: {cnt}"
            if item_type == "LABEL" and item.get("label") is not None:
                lbl_s = to_ascii_hud(item.get("label", "")).strip()
                cnt_s = item.get("count")
                if cnt_s is not None:
                    compact_label = f"{lbl_s}: {cnt_s}"
        else:
            lbl_str = to_ascii_hud(item).strip()
            upper_s = lbl_str.upper()
            is_ng = ("*" in upper_s) or upper_s.startswith("NG") or ("(VI PHAM)" in upper_s)
            clean_text = lbl_str
            while clean_text.startswith("*") or clean_text.startswith(" "):
                clean_text = clean_text.lstrip("*").strip()
            if clean_text.upper().startswith("NG : ") or clean_text.upper().startswith("NG:"):
                clean_text = clean_text.split(":", 1)[1].strip()
            elif clean_text.upper().startswith("OK : ") or clean_text.upper().startswith("OK:"):
                clean_text = clean_text.split(":", 1)[1].strip()
            status_str = "NG" if is_ng else "OK"

        if not compact_label:
            m = _SINGLE_LABEL_PATTERN.match(clean_text)
            if m:
                compact_label = f"{m.group(1).strip()}: {m.group(2)}"
                if not item_type:
                    item_type = "LABEL"

        entry = {
            "status": status_str,
            "is_ng": is_ng,
            "type": item_type,
            "text": clean_text,
            "compact_text": compact_label or clean_text,
        }

        if is_ng:
            ng_count += 1
            ng_items.append(entry)
        else:
            ok_count += 1
            is_short_label = (
                item_type == "LABEL"
                and len(entry["compact_text"]) <= 28
                and not clean_text.startswith("Task:")
                and not clean_text.startswith("[")
            )
            if is_short_label:
                ok_label_items.append(entry)
            else:
                ok_task_items.append(entry)

    ng_items.sort(key=lambda x: x["text"])
    ok_task_items.sort(key=lambda x: x["text"])
    ok_label_items.sort(key=lambda x: x["compact_text"])
    return ng_items, ok_task_items, ok_label_items, ng_count, ok_count


def _truncate_text_to_width(text: str, prefix: str, font, font_scale: float, thickness: int, max_w: int) -> str:
    """Cắt ngắn văn bản kèm '...' nếu độ rộng vượt quá max_w."""
    (tw_full, _), _ = cv2.getTextSize(prefix + text, font, font_scale, thickness)
    if tw_full <= max_w:
        return text
    if max_w <= 20:
        return text[:6]
    txt = text
    while len(txt) > 8:
        txt = txt[:-2]
        (tw_try, _), _ = cv2.getTextSize(prefix + txt + "...", font, font_scale, thickness)
        if tw_try <= max_w:
            return txt + "..."
    return txt + "..."


def _wrap_text_to_width(
    text: str,
    font,
    font_scale: float,
    thickness: int,
    max_w: int,
    max_lines: int = 4,
) -> list:
    """
    Tự động xuống dòng thông minh cho nội dung Task dài vượt quá chiều rộng HUD (max_w).
    - Nếu vừa 1 dòng -> trả về [text] (giữ nguyên hiển thị gọn như cũ).
    - Nếu vượt quá max_w -> ưu tiên ngắt tại khoảng trắng; nếu dòng hiện tại quá ngắn (VD chỉ có "Task:")
      mà từ tiếp theo rất dài (tên Task nối bằng '_') thì tách từ tại '_' để không lãng phí cả dòng đầu.
    - Giới hạn tối đa max_lines dòng để không làm phình quá mức HUD; chỉ cắt '...' ở dòng cuối nếu vẫn dư.
    """
    if not text:
        return [""]
    (tw_full, _), _ = cv2.getTextSize(text, font, font_scale, thickness)
    if tw_full <= max_w:
        return [text]
    if max_w <= 24:
        return [text[:8]]

    def _text_w(s: str) -> int:
        return cv2.getTextSize(s, font, font_scale, thickness)[0][0]

    def _split_token_for_width(tok: str, avail_w: int) -> tuple:
        """Tách phần đầu dài nhất của tok vừa avail_w (ưu tiên tại '_', '-', '/', ':', ',', '|')."""
        if avail_w <= 24 or _text_w(tok) <= avail_w:
            return tok, ""
        cut = 0
        best_sep = -1
        for i in range(1, len(tok) + 1):
            if _text_w(tok[:i]) <= avail_w:
                cut = i
                if tok[i - 1] in ("_", "-", "/", ":", ",", "|"):
                    best_sep = i
            else:
                break
        use_cut = best_sep if best_sep >= max(4, cut // 2) else cut
        if use_cut <= 0:
            return "", tok
        return tok[:use_cut], tok[use_cut:]

    def _split_oversized_token(tok: str) -> list:
        """Tách 1 token không khoảng trắng dài hơn max_w theo dấu phân tách hoặc theo ký tự."""
        pieces = []
        rem = tok
        while rem:
            if _text_w(rem) <= max_w:
                pieces.append(rem)
                break
            head, tail = _split_token_for_width(rem, max_w)
            if not head:
                pieces.append(rem[:1])
                rem = rem[1:]
            else:
                pieces.append(head)
                rem = tail
        return pieces

    # Chuẩn hóa token theo khoảng trắng, đồng thời mở rộng token đơn quá rộng
    raw_words = text.split(" ")
    tokens = []
    for w in raw_words:
        if not w:
            continue
        if _text_w(w) <= max_w:
            tokens.append(w)
        else:
            tokens.extend(_split_oversized_token(w))

    lines = []
    curr = ""
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        candidate = f"{curr} {tok}" if curr else tok
        if _text_w(candidate) <= max_w:
            curr = candidate
            idx += 1
        else:
            # Nếu dòng hiện tại quá ngắn (< 35% max_w, VD chỉ có "Task:") và từ tiếp theo rất dài (> 60% max_w),
            # tách bớt phần đầu của từ (tại '_' / '-') ghép lên dòng hiện tại để tránh 1 dòng trống trải.
            if curr and _text_w(curr) < int(max_w * 0.35) and _text_w(tok) > int(max_w * 0.60):
                prefix_w = _text_w(curr + " ")
                avail = max_w - prefix_w
                head, tail = _split_token_for_width(tok, avail)
                if head and tail and len(head) >= 4:
                    lines.append(f"{curr} {head}")
                    curr = ""
                    tokens[idx] = tail
                    if len(lines) >= max_lines - 1:
                        rest = " ".join(tokens[idx:])
                        lines.append(_truncate_text_to_width(rest, "", font, font_scale, thickness, max_w))
                        return lines
                    continue

            if curr:
                lines.append(curr)
                curr = ""
                if len(lines) >= max_lines - 1:
                    rest = " ".join(tokens[idx:])
                    lines.append(_truncate_text_to_width(rest, "", font, font_scale, thickness, max_w))
                    return lines
            else:
                lines.append(_truncate_text_to_width(tok, "", font, font_scale, thickness, max_w))
                idx += 1
                if len(lines) >= max_lines:
                    return lines

    if curr:
        lines.append(curr)

    return lines[:max_lines] if lines else [text]


def render_compact_inspection_hud(
    image_rgb: np.ndarray,
    draw_list: list,
    fail_labels=None,
    title_text: str = "INSPECTION HUD",
    hud_mode: str = HUD_MODE_SHOW,
    max_height_ratio: float = 0.38,
    copy_image: bool = False,
) -> np.ndarray:
    """
    Vẽ bảng INSPECTION HUD gọn nhẹ đa cột lên ảnh RGB (bottom-left card).

    Args:
        image_rgb        : Ảnh RGB (numpy HxWx3 uint8) đã vẽ box/OBB/mask/task overlay.
        draw_list        : Danh sách object phát hiện được (dùng đếm `Objects: N`).
        fail_labels      : Danh sách kết quả nhãn & task (dict hoặc str).
        title_text       : Tiêu đề HUD (VD: "INSPECTION HUD (HBB)", "... (OBB)", "... (SEG)").
        hud_mode         : "Show HUD" | "Show HUD (ONLY NG)" | "Hide HUD".
        max_height_ratio : Tỷ lệ chiều cao tối đa của HUD cho phần OK (mặc định 38% chiều cao ảnh;
                           mục NG luôn được ưu tiên tối đa lên đến 56% để không bao giờ mất lỗi).
        copy_image       : True nếu cần sao chép ảnh trước khi vẽ (giữ nguyên buffer nguồn).
    """
    if image_rgb is None or getattr(image_rgb, "size", 0) == 0:
        return image_rgb

    mode = normalize_hud_mode(hud_mode)
    if mode == HUD_MODE_HIDE:
        return image_rgb.copy() if copy_image else image_rgb

    if not fail_labels and not draw_list:
        return image_rgb.copy() if copy_image else image_rgb

    out = image_rgb.copy() if copy_image else image_rgb
    img_h, img_w = out.shape[:2]
    if img_h < 80 or img_w < 120:
        return out

    # Scale gọn, hài hòa trên cả ảnh nhỏ (708x708) lẫn ảnh lớn (1540x1660+)
    hud_scale = max(0.45, min(1.45, min(img_w, img_h) / 1150.0))
    font = cv2.FONT_HERSHEY_SIMPLEX

    font_scale_title = max(0.48, min(1.05, hud_scale * 0.78))
    font_scale_body = max(0.38, min(0.82, hud_scale * 0.56))
    thick_title = max(1, int(round(hud_scale * 2.0)))
    thick_body = max(1, int(round(hud_scale * 1.4)))
    thick_tag = thick_body + 1 if font_scale_body >= 0.48 else thick_body

    pad = max(8, int(round(12 * hud_scale)))
    line_spacing = max(5, int(round(7 * hud_scale)))
    col_gap = max(12, int(round(16 * hud_scale)))
    tag_gap = max(4, int(round(6 * hud_scale)))

    ng_items, ok_task_items, ok_label_items, ng_count, ok_count = _parse_hud_items(fail_labels)
    is_overall_ng = ng_count > 0
    overall_status_text = "NG" if is_overall_ng else "OK"
    overall_color = COLOR_NG if is_overall_ng else COLOR_OK

    clean_title = to_ascii_hud(title_text or "INSPECTION HUD")
    if mode == HUD_MODE_NG_ONLY:
        clean_title = f"{clean_title} [ONLY NG]"
    status_badge_text = f" STATUS: {overall_status_text} "

    max_allowed_w = max(160, img_w - pad * 2)
    max_body_w = max(120, max_allowed_w - pad * 2)

    (tw_title, th_title), _ = cv2.getTextSize(clean_title, font, font_scale_title, thick_title)
    (tw_badge, th_badge), _ = cv2.getTextSize(status_badge_text, font, font_scale_title, thick_title)
    if (tw_title + pad * 2 + tw_badge) > max_body_w and font_scale_title > 0.42:
        r_title = max(0.62, max_body_w / float(tw_title + pad * 2 + tw_badge))
        font_scale_title = max(0.42, font_scale_title * r_title)
        thick_title = max(1, int(round(font_scale_title * 2.2)))
        (tw_title, th_title), _ = cv2.getTextSize(clean_title, font, font_scale_title, thick_title)
        (tw_badge, th_badge), _ = cv2.getTextSize(status_badge_text, font, font_scale_title, thick_title)

    header_w = tw_title + pad * 2 + tw_badge
    header_h = max(th_title, th_badge)

    det_count = len(draw_list) if draw_list else 0
    if mode == HUD_MODE_NG_ONLY and ng_count == 0:
        stats_text = f"Objects: {det_count}  |  Passed: {ok_count}  |  Failed: 0  (All OK)"
    else:
        stats_text = f"Objects: {det_count}  |  Passed: {ok_count}  |  Failed: {ng_count}"
    (tw_stats, th_stats), _ = cv2.getTextSize(stats_text, font, font_scale_body, thick_body)
    if tw_stats > max_body_w:
        stats_text = _truncate_text_to_width(stats_text, "", font, font_scale_body, thick_body, max_body_w)
        (tw_stats, th_stats), _ = cv2.getTextSize(stats_text, font, font_scale_body, thick_body)

    # ── Xây dựng các dòng hiển thị theo chế độ (Single-row & Multi-column grid) ──
    # Mỗi row là dict:
    #   {'kind': 'single', 'item': {...}, 'height': int, 'width': int, 'is_ng': bool}
    #   {'kind': 'grid',   'cells': [item,...], 'col_w': int, 'height': int, 'width': int, 'is_ng': False}
    #   {'kind': 'more',   'text': str, 'height': int, 'width': int, 'is_ng': False}
    (tw_tag_ng, th_tag_ng), _ = cv2.getTextSize("[NG]", font, font_scale_body, thick_tag)
    (tw_tag_ok, th_tag_ok), _ = cv2.getTextSize("[OK]", font, font_scale_body, thick_tag)
    tag_box_w = max(tw_tag_ng, tw_tag_ok)

    max_single_text_w = max(60, max_body_w - tag_box_w - tag_gap)
    sub_line_gap = max(3, line_spacing - 2)

    def _build_single_row(entry: dict) -> dict:
        wrapped = _wrap_text_to_width(
            entry["text"],
            font,
            font_scale_body,
            thick_body,
            max_single_text_w,
            max_lines=4,
        )
        max_line_w = 0
        single_line_h = th_tag_ok
        for ln in wrapped:
            (tw_l, th_l), _ = cv2.getTextSize(ln, font, font_scale_body, thick_body)
            if tw_l > max_line_w:
                max_line_w = tw_l
            if th_l > single_line_h:
                single_line_h = th_l
        total_h = len(wrapped) * single_line_h + max(0, len(wrapped) - 1) * sub_line_gap
        return {
            "kind": "single",
            "status": entry["status"],
            "is_ng": entry["is_ng"],
            "text": wrapped[0],
            "lines": wrapped,
            "line_h": single_line_h,
            "sub_gap": sub_line_gap,
            "width": tag_box_w + tag_gap + max_line_w,
            "height": total_h,
        }

    planned_rows = []
    # 1. Luôn đưa các mục NG lên đầu
    for e in ng_items:
        planned_rows.append(_build_single_row(e))

    # 2. Nếu không phải NG-Only thì bổ sung Task OK (full-width) + Nhãn đơn OK (đa cột 2-3 cột)
    if mode != HUD_MODE_NG_ONLY:
        for e in ok_task_items:
            planned_rows.append(_build_single_row(e))

        if ok_label_items:
            # Đo độ rộng thực tế của ô nhãn đơn để tự quyết định số cột tối ưu (3 -> 2 -> 1)
            cell_widths = []
            cell_max_h = th_tag_ok
            for e in ok_label_items:
                (tw_c, th_c), _ = cv2.getTextSize(e["compact_text"], font, font_scale_body, thick_body)
                cell_widths.append(tag_box_w + tag_gap + tw_c)
                if th_c > cell_max_h:
                    cell_max_h = th_c

            natural_col_w = max(cell_widths) if cell_widths else 100
            num_cols = 1
            for candidate_cols in (3, 2):
                if len(ok_label_items) >= candidate_cols:
                    needed_w = candidate_cols * natural_col_w + (candidate_cols - 1) * col_gap
                    if needed_w <= max_body_w:
                        num_cols = candidate_cols
                        break

            # Nếu vẫn chưa vừa 2 cột do 1 nhãn hơi dài nhưng ảnh đủ rộng, thử ép 2 cột gọn (truncate nhẹ ô dài)
            if num_cols == 1 and len(ok_label_items) >= 4 and max_body_w >= 340:
                num_cols = 2
                col_w = (max_body_w - col_gap) // 2
            elif num_cols > 1:
                col_w = min(natural_col_w, (max_body_w - (num_cols - 1) * col_gap) // num_cols)
            else:
                col_w = max_body_w

            max_cell_text_w = max(40, col_w - tag_box_w - tag_gap)
            for start_idx in range(0, len(ok_label_items), num_cols):
                chunk = ok_label_items[start_idx : start_idx + num_cols]
                cells = []
                for e in chunk:
                    c_txt = _truncate_text_to_width(
                        e["compact_text"], "", font, font_scale_body, thick_body, max_cell_text_w
                    )
                    cells.append({
                        "status": e["status"],
                        "is_ng": False,
                        "text": c_txt,
                    })
                row_w = len(cells) * col_w + max(0, len(cells) - 1) * col_gap
                planned_rows.append({
                    "kind": "grid",
                    "cells": cells,
                    "col_w": col_w,
                    "num_cols": num_cols,
                    "width": min(max_body_w, row_w),
                    "height": cell_max_h,
                    "is_ng": False,
                })

    # ── Khống chế chiều cao tối đa HUD (ưu tiên NG tuyệt đối, gom OK dư thành +K more OK) ──
    clamped_ratio = max(0.22, min(0.65, float(max_height_ratio)))
    max_ok_hud_h = max(130, int(img_h * clamped_ratio))
    max_ng_hud_h = max(max_ok_hud_h, int(img_h * 0.56))
    hard_max_h = max(120, img_h - pad * 2)
    max_ok_hud_h = min(max_ok_hud_h, hard_max_h)
    max_ng_hud_h = min(max_ng_hud_h, hard_max_h)

    sep_h = (line_spacing + 4) if planned_rows else 0
    base_h = pad * 2 + header_h + (line_spacing + 4) + line_spacing + th_stats + sep_h + pad

    visible_rows = []
    acc_h = base_h
    total_rows = len(planned_rows)

    def _count_items_in_rows(rows_slice: list) -> tuple:
        ok_rem = 0
        ng_rem = 0
        for rr in rows_slice:
            if rr["kind"] == "grid":
                ok_rem += len(rr["cells"])
            elif rr.get("is_ng"):
                ng_rem += 1
            else:
                ok_rem += 1
        return ng_rem, ok_rem

    for idx, r in enumerate(planned_rows):
        step_h = r["height"] + line_spacing
        limit_h = max_ng_hud_h if r.get("is_ng") else max_ok_hud_h
        has_more_after = (idx + 1) < total_rows
        reserve_h = (step_h + th_tag_ok + line_spacing) if has_more_after else step_h

        if (acc_h + reserve_h) > limit_h:
            ng_rem, ok_rem = _count_items_in_rows(planned_rows[idx:])
            if ng_rem > 0 and ok_rem > 0:
                more_txt = f"... (+{ng_rem} NG, +{ok_rem} OK hidden)"
            elif ng_rem > 0:
                more_txt = f"... (+{ng_rem} more NG)"
            else:
                more_txt = f"... (+{ok_rem} more OK)"
            (tw_m, th_m), _ = cv2.getTextSize(more_txt, font, font_scale_body, thick_body)
            visible_rows.append({
                "kind": "more",
                "text": more_txt,
                "width": tw_m,
                "height": th_m,
                "is_ng": False,
            })
            acc_h += th_m + line_spacing
            break

        visible_rows.append(r)
        acc_h += step_h

    max_row_w = max((r["width"] for r in visible_rows), default=0)
    hud_w = min(max_allowed_w, max(header_w, tw_stats, max_row_w) + pad * 2)
    hud_h = min(hard_max_h, acc_h)

    hud_x1 = pad
    hud_y2 = img_h - pad
    hud_y1 = max(pad, hud_y2 - hud_h)
    hud_x2 = min(img_w - pad, hud_x1 + hud_w)

    if hud_y2 <= hud_y1 or hud_x2 <= hud_x1:
        return out

    # Nền card tối bán trong suốt (chỉ blend trong ROI HUD -> siêu nhanh)
    roi = out[hud_y1:hud_y2, hud_x1:hud_x2]
    roi_overlay = np.full_like(roi, (18, 22, 30))
    cv2.addWeighted(roi_overlay, 0.78, roi, 0.22, 0, roi)
    out[hud_y1:hud_y2, hud_x1:hud_x2] = roi

    # Viền ngoài màu trạng thái tổng (Xanh OK / Đỏ NG)
    cv2.rectangle(out, (hud_x1, hud_y1), (hud_x2, hud_y2), overall_color, max(2, int(round(hud_scale * 2))))

    curr_y = hud_y1 + pad + th_title

    # 1. Tiêu đề + Badge STATUS: OK/NG
    cv2.putText(out, clean_title, (hud_x1 + pad, curr_y), font, font_scale_title, (255, 255, 255), thick_title, cv2.LINE_AA)
    badge_x1 = max(hud_x1 + pad + tw_title + 6, hud_x2 - pad - tw_badge)
    badge_y1 = max(hud_y1 + 2, curr_y - th_badge - 2)
    badge_y2 = min(hud_y2 - 2, curr_y + 4)
    cv2.rectangle(out, (badge_x1, badge_y1), (min(hud_x2 - 2, badge_x1 + tw_badge), badge_y2), overall_color, -1)
    cv2.putText(out, status_badge_text, (badge_x1, curr_y), font, font_scale_title, (0, 0, 0), thick_title, cv2.LINE_AA)

    # Đường phân cách 1
    curr_y += line_spacing + 4
    cv2.line(out, (hud_x1 + pad, curr_y), (hud_x2 - pad, curr_y), (80, 90, 110), max(1, int(round(hud_scale))))

    # 2. Dòng thống kê
    curr_y += line_spacing + th_stats
    cv2.putText(out, stats_text, (hud_x1 + pad, curr_y), font, font_scale_body, (200, 220, 240), thick_body, cv2.LINE_AA)

    # 3. Các dòng chi tiết (NG / Task OK / Grid nhãn đơn OK)
    if visible_rows:
        curr_y += line_spacing + 4
        cv2.line(out, (hud_x1 + pad, curr_y), (hud_x2 - pad, curr_y), (50, 60, 80), max(1, int(round(hud_scale))))

        for r in visible_rows:
            kind = r["kind"]
            if kind == "more":
                curr_y += line_spacing + r["height"]
                if curr_y > hud_y2 - 4:
                    break
                cv2.putText(out, r["text"], (hud_x1 + pad, curr_y), font, font_scale_body, (160, 185, 210), thick_body, cv2.LINE_AA)
            elif kind == "single":
                lines_to_draw = r.get("lines") or [r["text"]]
                ln_h = r.get("line_h", r["height"])
                s_gap = r.get("sub_gap", sub_line_gap)
                tag_text = f"[{r['status']}]"
                tag_color = COLOR_NG if r["is_ng"] else COLOR_OK
                text_x = hud_x1 + pad + tag_box_w + tag_gap
                text_color = (255, 220, 220) if r["is_ng"] else (230, 235, 240)

                for li, ln_txt in enumerate(lines_to_draw):
                    curr_y += (line_spacing if li == 0 else s_gap) + ln_h
                    if curr_y > hud_y2 - 4:
                        break
                    if li == 0:
                        cv2.putText(out, tag_text, (hud_x1 + pad, curr_y), font, font_scale_body, tag_color, thick_tag, cv2.LINE_AA)
                    cv2.putText(out, ln_txt, (text_x, curr_y), font, font_scale_body, text_color, thick_body, cv2.LINE_AA)
            elif kind == "grid":
                curr_y += line_spacing + r["height"]
                if curr_y > hud_y2 - 4:
                    break
                col_w = r["col_w"]
                for col_i, cell in enumerate(r["cells"]):
                    cell_x = hud_x1 + pad + col_i * (col_w + col_gap)
                    if cell_x >= hud_x2 - pad:
                        break
                    tag_text = f"[{cell['status']}]"
                    cv2.putText(out, tag_text, (cell_x, curr_y), font, font_scale_body, COLOR_OK, thick_tag, cv2.LINE_AA)
                    text_x = cell_x + tag_box_w + tag_gap
                    cv2.putText(out, cell["text"], (text_x, curr_y), font, font_scale_body, (230, 235, 240), thick_body, cv2.LINE_AA)

    return out
