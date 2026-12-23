# -*- coding: utf-8 -*-
"""
Module: task_shot_scope_widget.py
Mục đích:
  1. TaskShotScopeWidget: Khối UI gọn gàng dùng chung cho Task Rule Calculator & ROI Zone:
       - ☑ Cấu hình Task ▶◀ Model (Mặc định): giữ nguyên hiện trạng 1 Model – 1 Shot (hoặc chạy mọi Shot).
       - ☐ Cấu hình Task ▶◀ Shot: khi tích chọn mới xổ ra hàng checkbox nhanh [Shot 1] [Shot 2] ... [Shot N]
         (tự lấy theo số lượng Shot tối đa của Camera).
     Hai checkbox được ràng buộc loại trừ lẫn nhau (QButtonGroup exclusive=True).
  2. CloneTaskToShotDialog: Hộp thoại gọn để "Nhân bản Task sang Shot khác" từ Task Workspace.
"""

from typing import Optional, Tuple, List
from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt

from module_3.task_calculator_db import (
    parse_apply_shots,
    normalize_apply_shots,
    get_cycle_shots_from_shotxmodel,
)


def resolve_camera_max_shots(cursor, camera_id, min_default: int = 4) -> int:
    """Đọc số lượng Shot tối đa cấu hình cho Camera từ SHOTXMODEL (an toàn với fallback)."""
    n_shots = 0
    if cursor is not None:
        try:
            n_shots = int(get_cycle_shots_from_shotxmodel(cursor, camera_id) or 0)
        except Exception:
            n_shots = 0
    return max(min_default, min(64, n_shots)) if n_shots > 0 else max(min_default, 4)


class TaskShotScopeWidget(QtWidgets.QWidget):
    """
    Khối tùy chọn phạm vi áp dụng của Task:
      - Option 1 (mặc định): Cấu hình Task ▶◀ Model  (apply_shots = "")
      - Option 2           : Cấu hình Task ▶◀ Shot   (apply_shots = "1,3" ...)
    """

    scope_changed = QtCore.pyqtSignal(str)

    def __init__(self, max_shots: int = 4, parent=None):
        super().__init__(parent)
        self._max_shots = max(1, min(64, int(max_shots or 4)))
        self._shot_checkboxes: List[QtWidgets.QCheckBox] = []
        self._build_ui()

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 2, 0, 2)
        root.setSpacing(6)

        # Hàng 1: 2 checkbox loại trừ nhau
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(14)

        self.chk_mode_model = QtWidgets.QCheckBox("Cấu hình Task - Model")
        self.chk_mode_model.setChecked(True)
        self.chk_mode_model.setStyleSheet("font-weight: 600; color: #0f172a;")
        self.chk_mode_model.setToolTip(
            "Chế độ mặc định (Model riêng — Shot riêng, hoặc áp dụng cho tất cả các Shot của Model này)."
        )

        self.chk_mode_shot = QtWidgets.QCheckBox("Cấu hình Task - Shot")
        self.chk_mode_shot.setChecked(False)
        self.chk_mode_shot.setStyleSheet("font-weight: 600; color: #0369a1;")
        self.chk_mode_shot.setToolTip(
            "Chỉ áp dụng Task này cho những Shot được tích chọn (dùng khi 1 Model dùng chung cho nhiều Shot)."
        )

        self._mode_group = QtWidgets.QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_group.addButton(self.chk_mode_model, 0)
        self._mode_group.addButton(self.chk_mode_shot, 1)

        mode_row.addWidget(self.chk_mode_model)
        mode_row.addWidget(self.chk_mode_shot)
        mode_row.addStretch()
        root.addLayout(mode_row)

        # Hàng 2: Container chứa hàng checkbox [Shot 1] [Shot 2] ... (ẩn mặc định khi ở chế độ Task ▶◀ Model)
        self._shots_frame = QtWidgets.QFrame(self)
        self._shots_frame.setStyleSheet(
            "QFrame { background-color: #f0f9ff; border: 1px solid #bae6fd; border-radius: 6px; }"
        )
        sf_lay = QtWidgets.QVBoxLayout(self._shots_frame)
        sf_lay.setContentsMargins(10, 6, 10, 6)
        sf_lay.setSpacing(6)

        top_bar = QtWidgets.QHBoxLayout()
        top_bar.setSpacing(8)
        lbl_hint = QtWidgets.QLabel("Chọn các Shot áp dụng cho Task này:")
        lbl_hint.setStyleSheet("color: #0369a1; font-size: 9pt; font-weight: 600; border: none; background: transparent;")
        top_bar.addWidget(lbl_hint)
        top_bar.addStretch()

        self.btn_add_shot = QtWidgets.QPushButton("+ Thêm Shot")
        self.btn_add_shot.setCursor(Qt.PointingHandCursor)
        self.btn_add_shot.setFixedHeight(22)
        self.btn_add_shot.setStyleSheet(
            "QPushButton { background: #ffffff; border: 1px solid #7dd3fc; border-radius: 4px; "
            "color: #0369a1; font-size: 8.5pt; font-weight: 600; padding: 1px 8px; }"
            "QPushButton:hover { background: #e0f2fe; }"
        )
        self.btn_add_shot.setToolTip("Mở rộng thêm ô Shot nếu cần chọn Shot lớn hơn số hiện tại")
        self.btn_add_shot.clicked.connect(self._on_add_one_shot)
        top_bar.addWidget(self.btn_add_shot)
        sf_lay.addLayout(top_bar)

        self._grid_host = QtWidgets.QWidget(self._shots_frame)
        self._grid_host.setStyleSheet("background: transparent; border: none;")
        self._grid_layout = QtWidgets.QGridLayout(self._grid_host)
        self._grid_layout.setContentsMargins(0, 0, 0, 0)
        self._grid_layout.setHorizontalSpacing(14)
        self._grid_layout.setVerticalSpacing(4)
        sf_lay.addWidget(self._grid_host)

        self._rebuild_shot_checkboxes(self._max_shots, selected=set())
        self._shots_frame.setVisible(False)
        root.addWidget(self._shots_frame)

        self.chk_mode_model.toggled.connect(self._on_mode_toggled)
        self.chk_mode_shot.toggled.connect(self._on_mode_toggled)

    def _rebuild_shot_checkboxes(self, count: int, selected: Optional[set] = None):
        if selected is None:
            selected = self.get_selected_shots_set()
        while self._grid_layout.count():
            item = self._grid_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._shot_checkboxes.clear()
        self._max_shots = max(1, min(64, int(count)))

        cols = 6
        for idx in range(1, self._max_shots + 1):
            cb = QtWidgets.QCheckBox(f"Shot {idx}", self._grid_host)
            cb.setProperty("shot_num", idx)
            cb.setChecked(idx in selected)
            cb.setStyleSheet("font-weight: 600; color: #1e293b; background: transparent;")
            cb.toggled.connect(self._emit_scope_changed)
            r = (idx - 1) // cols
            c = (idx - 1) % cols
            self._grid_layout.addWidget(cb, r, c, Qt.AlignLeft)
            self._shot_checkboxes.append(cb)

        self._grid_layout.setColumnStretch(cols, 1)

    def _on_add_one_shot(self):
        if self._max_shots >= 64:
            return
        sel = self.get_selected_shots_set()
        self._rebuild_shot_checkboxes(self._max_shots + 1, selected=sel)

    def _on_mode_toggled(self, _checked: bool):
        is_shot_mode = self.chk_mode_shot.isChecked()
        self._shots_frame.setVisible(is_shot_mode)
        self._emit_scope_changed()

    def _emit_scope_changed(self):
        self.scope_changed.emit(self.get_apply_shots())

    def set_max_shots(self, max_shots: int):
        new_max = max(1, min(64, int(max_shots or 4)))
        if new_max != self._max_shots:
            sel = self.get_selected_shots_set()
            target = max(new_max, max(sel) if sel else 0)
            self._rebuild_shot_checkboxes(target, selected=sel)

    def get_selected_shots_set(self) -> set:
        return {
            int(cb.property("shot_num"))
            for cb in self._shot_checkboxes
            if cb.isChecked()
        }

    def set_apply_shots(self, raw_shots) -> None:
        """Nạp giá trị `apply_shots` từ DB vào UI (rỗng -> Task ▶◀ Model; có shot -> Task ▶◀ Shot)."""
        shots = parse_apply_shots(raw_shots)
        if not shots:
            self.chk_mode_model.setChecked(True)
            self._shots_frame.setVisible(False)
            for cb in self._shot_checkboxes:
                cb.blockSignals(True)
                cb.setChecked(False)
                cb.blockSignals(False)
        else:
            max_need = max(self._max_shots, max(shots))
            if max_need > self._max_shots:
                self._rebuild_shot_checkboxes(max_need, selected=shots)
            else:
                for cb in self._shot_checkboxes:
                    cb.blockSignals(True)
                    cb.setChecked(int(cb.property("shot_num")) in shots)
                    cb.blockSignals(False)
            self.chk_mode_shot.setChecked(True)
            self._shots_frame.setVisible(True)

    def get_apply_shots(self) -> str:
        """Trả về chuỗi chuẩn hóa '' (Model) hoặc '1,3' (Shot)."""
        if self.chk_mode_model.isChecked():
            return ""
        return normalize_apply_shots(self.get_selected_shots_set())

    def validate_and_get_apply_shots(self, parent=None) -> Tuple[bool, str]:
        """Kiểm tra hợp lệ trước khi lưu: nếu chọn Task - Shot thì bắt buộc tích ít nhất 1 Shot."""
        if self.chk_mode_model.isChecked():
            return True, ""
        val = normalize_apply_shots(self.get_selected_shots_set())
        if not val:
            QtWidgets.QMessageBox.warning(
                parent or self,
                "Chưa chọn Shot áp dụng",
                "Bạn đang chọn chế độ 'Cấu hình Task - Shot' nhưng chưa tích chọn Shot nào!\n"
                "Vui lòng tích chọn ít nhất 1 Shot, hoặc chuyển về 'Cấu hình Task - Model'."
            )
            return False, ""
        return True, val


class CloneTaskToShotDialog(QtWidgets.QDialog):
    """Hộp thoại nhỏ cho phép nhân bản nhanh một Task sang Shot khác từ Task Workspace."""

    def __init__(self, original_name: str, max_shots: int = 4, current_apply_shots: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("🎯 Nhân Bản Task Sang Shot Khác")
        self.setMinimumWidth(460)
        self._original_name = str(original_name or "Task").strip()
        self._max_shots = max(4, int(max_shots or 4))
        self._current_shots = parse_apply_shots(current_apply_shots)
        self._user_edited_name = False
        self.result_name = ""
        self.result_apply_shots = ""

        self._build_ui()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)

        hdr = QtWidgets.QLabel(f"Nhân bản từ Task: <b>{self._original_name}</b>")
        hdr.setStyleSheet("color: #0f172a; font-size: 10.5pt;")
        lay.addWidget(hdr)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)
        self.line_new_name = QtWidgets.QLineEdit(f"{self._original_name} (Bản sao)")
        self.line_new_name.textEdited.connect(lambda _: setattr(self, "_user_edited_name", True))
        form.addRow("Tên Task mới:", self.line_new_name)
        lay.addLayout(form)

        # Gợi ý sẵn Shot kế tiếp chưa được chọn
        suggested_shot = 1
        for s in range(1, self._max_shots + 1):
            if s not in self._current_shots:
                suggested_shot = s
                break

        grp_scope = QtWidgets.QGroupBox("🎯 Phạm Vi Áp Dụng (Task - Model / Task - Shot)", self)
        grp_lay = QtWidgets.QVBoxLayout(grp_scope)
        grp_lay.setContentsMargins(10, 12, 10, 10)
        self.scope_widget = TaskShotScopeWidget(max_shots=self._max_shots, parent=grp_scope)
        self.scope_widget.set_apply_shots(str(suggested_shot))
        self.scope_widget.scope_changed.connect(self._update_suggested_name)
        grp_lay.addWidget(self.scope_widget)
        lay.addWidget(grp_scope)

        self._update_suggested_name(self.scope_widget.get_apply_shots())

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QtWidgets.QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_cancel)

        btn_ok = QtWidgets.QPushButton("📋 Nhân Bản Ngay")
        btn_ok.setStyleSheet(
            "QPushButton { background-color: #0284c7; color: #ffffff; font-weight: 700; "
            "border: none; border-radius: 5px; padding: 6px 16px; }"
            "QPushButton:hover { background-color: #0369a1; }"
        )
        btn_ok.clicked.connect(self._on_accept)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)

    def _update_suggested_name(self, apply_shots_str: str):
        if self._user_edited_name:
            return
        base = self._original_name
        if apply_shots_str:
            self.line_new_name.setText(f"{base} [Shot {apply_shots_str}]")
        else:
            self.line_new_name.setText(f"{base} (Bản sao)")

    def _on_accept(self):
        name = self.line_new_name.text().strip()
        if not name:
            QtWidgets.QMessageBox.warning(self, "Thiếu tên", "Vui lòng nhập Tên Task mới!")
            self.line_new_name.setFocus()
            return
        ok, shots_str = self.scope_widget.validate_and_get_apply_shots(parent=self)
        if not ok:
            return
        self.result_name = name
        self.result_apply_shots = shots_str
        self.accept()
