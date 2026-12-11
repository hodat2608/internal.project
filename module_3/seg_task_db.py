# -*- coding: utf-8 -*-
"""
Module: seg_task_db.py
Mục đích: Tầng lưu trữ MySQL độc lập cho Task Card 5 — Segmentation Inspector Studio (SEG_INSPECTION).
Hoàn toàn tách biệt với 3 task Bounding Box cũ và task OBB (không chỉnh sửa bảng/logic cũ).
"""

import json
from typing import Optional, Dict, Any
from app_logger.app_logger import get_logger
from module_3.task_calculator_db import (
    _db_lock,
    ensure_connection_alive,
    get_active_cursor,
    safe_commit,
    safe_rollback,
    ensure_task_calculator_tables,
)

_log = get_logger('module_3.seg_task_db')

SQL_CREATE_TASK_SEG_RULES = """
CREATE TABLE IF NOT EXISTS task_seg_rules (
    id INT AUTO_INCREMENT PRIMARY KEY,
    task_id INT NOT NULL UNIQUE,
    config_json LONGTEXT NOT NULL,
    description TEXT,
    FOREIGN KEY (task_id) REFERENCES task_calculator(id) ON DELETE CASCADE
)
"""

_ensured_seg_dbs = set()


def default_seg_rule_data() -> Dict[str, Any]:
    return {
        'overlay_alpha': 0.35,
        'draw_contour': True,
        'draw_bbox': False,
        'area_rules': [],
        'relation_rules': [],
        'roi_zones': [],
        'description': '',
    }


def ensure_seg_task_table(cursor, connection) -> bool:
    """Đảm bảo bảng task_seg_rules tồn tại (an toàn đa luồng)."""
    if not cursor or not connection:
        return False
    ensure_task_calculator_tables(cursor, connection)
    with _db_lock:
        try:
            ensure_connection_alive(cursor)
            cur = get_active_cursor(cursor)
            db_name = None
            try:
                cur.execute("SELECT DATABASE()")
                row = cur.fetchone()
                if row and row[0]:
                    db_name = str(row[0]).strip().lower()
            except Exception:
                db_name = None

            if db_name and db_name in _ensured_seg_dbs:
                return True

            cur.execute(SQL_CREATE_TASK_SEG_RULES)
            safe_commit(connection)
            if db_name:
                _ensured_seg_dbs.add(db_name)
            return True
        except Exception as e:
            _log.error("Lỗi tạo bảng task_seg_rules: %s", e)
            safe_rollback(connection)
            return False


def get_seg_rule(cursor, task_id: int) -> Optional[Dict[str, Any]]:
    """Lấy cấu hình Segmentation Inspector của 1 task từ bảng task_seg_rules."""
    if not cursor or not task_id:
        return None
    with _db_lock:
        cur = get_active_cursor(cursor)
        for attempt in range(2):
            try:
                cur.execute(
                    "SELECT id, task_id, config_json, description FROM task_seg_rules WHERE task_id = %s LIMIT 1",
                    (task_id,),
                )
                r = cur.fetchone()
                if not r:
                    return default_seg_rule_data()
                raw_json = r[2] or '{}'
                try:
                    cfg = json.loads(raw_json) if isinstance(raw_json, str) else dict(raw_json)
                except Exception:
                    cfg = {}
                if not isinstance(cfg, dict):
                    cfg = {}
                res = default_seg_rule_data()
                res.update(cfg)
                res['id'] = r[0]
                res['task_id'] = r[1]
                if r[3] is not None and not res.get('description'):
                    res['description'] = str(r[3])
                return res
            except Exception as e:
                if attempt == 0:
                    raw_c = ensure_connection_alive(cursor)
                    if raw_c and hasattr(raw_c, 'cursor'):
                        try:
                            cur = raw_c.cursor()
                        except Exception:
                            pass
                    continue
                _log.debug("get_seg_rule(task_id=%s) fallback: %s", task_id, e)
                return default_seg_rule_data()
    return default_seg_rule_data()


def save_seg_task_and_rule(
    cursor,
    connection,
    task_data: Dict[str, Any],
    rule_data: Dict[str, Any],
) -> Optional[int]:
    """Lưu hoặc cập nhật 1 Task loại SEG_INSPECTION cùng toàn bộ cấu hình JSON của nó."""
    if not cursor or not connection:
        return None
    ensure_seg_task_table(cursor, connection)

    with _db_lock:
        ensure_connection_alive(cursor)
        cur = get_active_cursor(cursor)
        try:
            task_id = task_data.get('id')

            c_raw = task_data.get('camera_id', 1)
            c_str = str(c_raw).lower().replace('camera-', '').replace('built-in-', '').strip()
            camera_id = int(c_str) if c_str.isdigit() else 1

            m_raw = task_data.get('model_id', 1)
            m_str = str(m_raw).lower().replace('model-', '').replace('model', '').strip()
            model_id = int(m_str) if m_str.isdigit() else 1

            task_name = str(task_data.get('task_name') or f'Seg_Inspector_Model_{model_id}').strip()
            logic_mode = str(task_data.get('logic_mode') or 'ALL_PASS').strip()
            action_on_fail = str(task_data.get('action_on_fail') or 'NG').strip()
            enabled = 1 if task_data.get('enabled', True) else 0
            assign_register = str(task_data.get('assign_register') or '').strip()
            val_state = int(task_data.get('value_state', task_data.get('Value_State', 1)))
            val_ok = int(task_data.get('value_bit_on', task_data.get('value_ok', task_data.get('Value_OK', 1))))
            val_ng = int(task_data.get('value_bit_off', task_data.get('value_ng', task_data.get('Value_NG', 0))))

            if task_id:
                cur.execute(
                    """
                    UPDATE task_calculator
                    SET task_name=%s, task_type='SEG_INSPECTION', logic_mode=%s, action_on_fail=%s,
                        enabled=%s, assign_register=%s, value_state=%s, value_bit_on=%s, value_bit_off=%s,
                        model_id=%s
                    WHERE id=%s
                    """,
                    (
                        task_name, logic_mode, action_on_fail, enabled,
                        assign_register, val_state, val_ok, val_ng, model_id, task_id,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO task_calculator
                        (camera_id, model_id, task_name, task_type, logic_mode, action_on_fail,
                         enabled, assign_register, value_state, value_bit_on, value_bit_off)
                    VALUES (%s, %s, %s, 'SEG_INSPECTION', %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        camera_id, model_id, task_name, logic_mode, action_on_fail,
                        enabled, assign_register, val_state, val_ok, val_ng,
                    ),
                )
                task_id = cur.lastrowid

            payload = default_seg_rule_data()
            if isinstance(rule_data, dict):
                payload['overlay_alpha'] = max(0.0, min(0.9, float(rule_data.get('overlay_alpha', 0.35))))
                payload['draw_contour'] = bool(rule_data.get('draw_contour', True))
                payload['draw_bbox'] = bool(rule_data.get('draw_bbox', False))
                payload['area_rules'] = list(rule_data.get('area_rules') or [])
                payload['relation_rules'] = list(rule_data.get('relation_rules') or [])
                payload['roi_zones'] = list(rule_data.get('roi_zones') or [])
                payload['description'] = str(rule_data.get('description') or '')

            cfg_json = json.dumps(payload, ensure_ascii=False)
            desc = payload['description']

            cur.execute("SELECT id FROM task_seg_rules WHERE task_id = %s", (task_id,))
            existing = cur.fetchone()
            if existing:
                cur.execute(
                    "UPDATE task_seg_rules SET config_json=%s, description=%s WHERE task_id=%s",
                    (cfg_json, desc, task_id),
                )
            else:
                cur.execute(
                    "INSERT INTO task_seg_rules (task_id, config_json, description) VALUES (%s, %s, %s)",
                    (task_id, cfg_json, desc),
                )

            safe_commit(connection)
            return int(task_id)
        except Exception as e:
            _log.error("Lỗi save_seg_task_and_rule: %s", e)
            safe_rollback(connection)
            return None
