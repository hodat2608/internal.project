from pathlib import Path
import os
import sys

# Thêm đường dẫn chứa ultralytics vào sys.path để các file bên trong ultralytics gọi được nhau
_ultra_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '_source', 'v8', 'ultralytics'))
if _ultra_path not in sys.path:
    sys.path.insert(0, _ultra_path)

from ultralytics import YOLO
from module_1.root_path import resource_path
from app_logger.app_logger import get_logger

_log = get_logger('module_3.yolo_factory')

class YoloFactory:
    """
    Factory class để xử lý khởi tạo (load) các engine YOLO khác nhau
    ('Yolo V5 Engine', 'Ultralytics Engine' cho YOLOv8/v9/v10/v11/v12...)
    và các framework (PyTorch, TensorRT, ONNX) cũng như các task:
    ('Horizontal Bounding Box (HBB)', 'Oriented Bounding Box (OBB)',
     'Instance Segmentation', 'Pose Estimation', 'Image Classification').
    Tương thích ngược với các tên cũ trong CSDL ('Yolo V5', 'Yolo V8',
    'Normal Box', 'Bounding Box', 'Rotation', 'Rotation Box', 'Segmentation').
    """

    SOURCE_V5 = 'Yolo V5 Engine'
    SOURCE_ULTRALYTICS = 'Ultralytics Engine'

    TASK_BBOX = 'Horizontal Bounding Box (HBB)'
    TASK_ROTATION = 'Oriented Bounding Box (OBB)'
    TASK_SEG = 'Instance Segmentation'
    TASK_POSE = 'Pose Estimation'
    TASK_CLASSIFY = 'Image Classification'

    _UI_TASK_TO_PT_TASK = {
        TASK_BBOX: 'detect',
        TASK_ROTATION: 'obb',
        TASK_SEG: 'segment',
        TASK_POSE: 'pose',
        TASK_CLASSIFY: 'classify',
    }
    _PT_TASK_TO_UI_TASK = {
        'detect': TASK_BBOX,
        'obb': TASK_ROTATION,
        'segment': TASK_SEG,
        'pose': TASK_POSE,
        'classify': TASK_CLASSIFY,
    }

    @staticmethod
    def inspect_pt_task(weight_path: str):
        """
        Kiểm tra loại task thực tế ('detect', 'obb', 'segment', 'pose') bên trong file .pt
        trước khi nạp để cảnh báo người dùng nếu chọn nhầm Task Type trên giao diện.
        Trả về None nếu không đọc được hoặc file không tồn tại.
        """
        try:
            if not weight_path or not os.path.isfile(weight_path):
                return None
            import torch
            ckpt = torch.load(str(weight_path), map_location='cpu', weights_only=False)
            if not isinstance(ckpt, dict):
                return None
            train_args = ckpt.get('train_args')
            if isinstance(train_args, dict):
                t_val = str(train_args.get('task') or '').strip().lower()
                if t_val in ('detect', 'obb', 'segment', 'pose', 'classify'):
                    return t_val
            mdl = ckpt.get('ema') or ckpt.get('model')
            if mdl is not None:
                t_attr = str(getattr(mdl, 'task', '') or '').strip().lower()
                if t_attr in ('detect', 'obb', 'segment', 'pose', 'classify'):
                    return t_attr
                cls_name = type(mdl).__name__.lower()
                if 'obb' in cls_name:
                    return 'obb'
                if 'segment' in cls_name:
                    return 'segment'
                if 'pose' in cls_name:
                    return 'pose'
                if 'classify' in cls_name:
                    return 'classify'
                if 'detect' in cls_name:
                    return 'detect'
        except Exception as e:
            _log.debug(f"inspect_pt_task skipped for {weight_path}: {e}")
        return None

    @staticmethod
    def _validate_pt_task_match(weight_path: str, selected_ui_task: str) -> str:
        """
        Trả về chuỗi thông báo lỗi nếu file .pt không khớp với Task Type người dùng chọn.
        Trả về chuỗi rỗng '' nếu khớp hoặc không xác định được.
        """
        expected_pt_task = YoloFactory._UI_TASK_TO_PT_TASK.get(selected_ui_task)
        if not expected_pt_task:
            return ""
        actual_pt_task = YoloFactory.inspect_pt_task(weight_path)
        if actual_pt_task and actual_pt_task != expected_pt_task:
            actual_ui_name = YoloFactory._PT_TASK_TO_UI_TASK.get(actual_pt_task, actual_pt_task.upper())
            fname = os.path.basename(str(weight_path))
            return (
                f"Sai định dạng Task Type cho file weight '{fname}'!\n\n"
                f"• Định dạng thực tế trong file .pt: [{actual_ui_name}] (task='{actual_pt_task}')\n"
                f"• Task Type bạn đang chọn trên giao diện: [{selected_ui_task}]\n\n"
                f"👉 Vui lòng chọn lại 'Task Type' thành '{actual_ui_name}' rồi nhấn Load Model lại."
            )
        return ""

    @staticmethod
    def normalize_source(source: str) -> str:
        """Chuẩn hóa tên Architecture/Engine từ UI mới hoặc CSDL cũ về tên chuẩn hiện tại."""
        raw = (source or '').strip()
        if not raw:
            return raw
        key = ' '.join(raw.lower().split())
        alias = {
            'yolo v5 engine': YoloFactory.SOURCE_V5,
            'yolov5 engine': YoloFactory.SOURCE_V5,
            'yolo v5': YoloFactory.SOURCE_V5,
            'yolov5': YoloFactory.SOURCE_V5,
            'v5': YoloFactory.SOURCE_V5,
            'ultralytics engine': YoloFactory.SOURCE_ULTRALYTICS,
            'ultralytics': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v8': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov8': YoloFactory.SOURCE_ULTRALYTICS,
            'v8': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v9': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov9': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v10': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov10': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v11': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov11': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo11': YoloFactory.SOURCE_ULTRALYTICS,
            'v11': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v12': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov12': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo12': YoloFactory.SOURCE_ULTRALYTICS,
            'yolo v26': YoloFactory.SOURCE_ULTRALYTICS,
            'yolov26': YoloFactory.SOURCE_ULTRALYTICS,
        }
        return alias.get(key, raw)

    @staticmethod
    def normalize_task(task: str) -> str:
        """Chuẩn hóa tên Task Type từ UI mới hoặc CSDL cũ về tên chuẩn hiện tại."""
        raw = (task or '').strip()
        if not raw:
            return raw
        key = ' '.join(raw.lower().split())
        alias = {
            'horizontal bounding box (hbb)': YoloFactory.TASK_BBOX,
            'horizontal bounding box': YoloFactory.TASK_BBOX,
            'hbb': YoloFactory.TASK_BBOX,
            'bounding box': YoloFactory.TASK_BBOX,
            'normal box': YoloFactory.TASK_BBOX,
            'bbox': YoloFactory.TASK_BBOX,
            'detect': YoloFactory.TASK_BBOX,
            'oriented bounding box (obb)': YoloFactory.TASK_ROTATION,
            'oriented bounding box': YoloFactory.TASK_ROTATION,
            'rotation box (obb)': YoloFactory.TASK_ROTATION,
            'rotation box': YoloFactory.TASK_ROTATION,
            'rotation': YoloFactory.TASK_ROTATION,
            'obb': YoloFactory.TASK_ROTATION,
            'instance segmentation': YoloFactory.TASK_SEG,
            'segmentation': YoloFactory.TASK_SEG,
            'segment': YoloFactory.TASK_SEG,
            'seg': YoloFactory.TASK_SEG,
            'pose estimation': YoloFactory.TASK_POSE,
            'pose': YoloFactory.TASK_POSE,
            'image classification': YoloFactory.TASK_CLASSIFY,
            'classification': YoloFactory.TASK_CLASSIFY,
            'classify': YoloFactory.TASK_CLASSIFY,
            'cls': YoloFactory.TASK_CLASSIFY,
        }
        return alias.get(key, raw)
    
    @staticmethod
    def load_model(source: str, task: str, model_runtime: str, weight_path: str, device: str, imgsz: int = 640, conf: float = 0.25) -> dict:
        """
        Load model dựa trên các tham số cấu hình và tự động chạy detect ảnh đen (pre-detect warmup)
        theo đúng imgsz & conf trước khi trả model ra cho các tác vụ khác.
        Returns: 
            dict chứa 'model_loader', 'result_model', 'path_object', và trạng thái 'success'.
        """
        result = {
            "model_loader": None,
            "result_model": None,
            "path_object": None,
            "success": False,
            "error_msg": ""
        }
        
        try:
            source = YoloFactory.normalize_source(source)
            task = YoloFactory.normalize_task(task)
            model_runtime = (model_runtime or '').strip()
            _log.info(
                f"YoloFactory.load_model source={source!r} task={task!r} runtime={model_runtime!r} "
                f"weight={weight_path!r} device={device!r} imgsz={imgsz} conf={conf}"
            )

            if source == YoloFactory.SOURCE_ULTRALYTICS:
                YoloFactory._load_v8(task, model_runtime, weight_path, device, result, imgsz=imgsz, conf=conf)
                
            elif source == YoloFactory.SOURCE_V5:
                YoloFactory._load_v5(task, model_runtime, weight_path, device, result, imgsz=imgsz, conf=conf)
            
            else:
                result["error_msg"] = f"Nguồn model không được hỗ trợ: {source}"
                
        except Exception as e:
            result["error_msg"] = str(e)
            _log.error(f"Lỗi khi load model {source} - {task}: {e}")

        if not result["success"] and not result["error_msg"]:
            result["error_msg"] = (f"Chưa hỗ trợ/không khớp cấu hình: source={source!r}, "
                                   f"task={task!r}, runtime={model_runtime!r}")
            
        return result

    @staticmethod
    def _load_v8(task: str, model_runtime: str, weight_path: str, device: str, result: dict, imgsz: int = 640, conf: float = 0.25):
        task = YoloFactory.normalize_task(task)
        # Kiểm tra chéo định dạng file .pt so với Task Type người dùng chọn (tránh load nhầm hoặc fallback sai)
        if model_runtime == 'PyTorch':
            mismatch_err = YoloFactory._validate_pt_task_match(weight_path, task)
            if mismatch_err:
                result["error_msg"] = mismatch_err
                _log.warning(mismatch_err)
                return

        if task == YoloFactory.TASK_BBOX:
            from _source.v8.v8 import v8s
            if model_runtime == 'PyTorch':
                try:
                    result["path_object"] = Path(weight_path).parent
                    result["result_model"] = v8s(weight_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].model
                    result["success"] = True
                    _log.info("Load model Ultralytics Engine (Bounding Box / PyTorch) successfully from weight_path")
                except Exception as e:
                    _log.warning(f"Lỗi load Ultralytics Engine từ weight_path ({weight_path}), fallback về best.pt: {e}")
                    fallback_path = resource_path('module_3/best.pt')
                    result["path_object"] = Path(fallback_path).parent
                    result["result_model"] = v8s(fallback_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].model
                    result["success"] = True
                    _log.info("Load model Ultralytics Engine (Bounding Box / PyTorch) successfully from best.pt")
                
            elif model_runtime == 'TensorRT':
                # Sẽ add mã xử lý sau
                pass

            elif model_runtime == 'ONNX':
                # Sẽ add mã xử lý sau
                pass
                
        elif task == YoloFactory.TASK_SEG:
            from _source.v8.v8_seg import v8_seg
            if model_runtime == 'PyTorch':
                if not weight_path or not os.path.isfile(weight_path):
                    result["error_msg"] = f"Không tìm thấy file weight Segmentation (.pt): {weight_path}"
                    return
                try:
                    result["path_object"] = Path(weight_path).parent
                    result["result_model"] = v8_seg(weight_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].model
                    result["success"] = True
                    _log.info("Load model Ultralytics Engine (Segmentation / PyTorch) successfully from weight_path")
                except Exception as e:
                    result["error_msg"] = f"Lỗi nạp model Instance Segmentation từ '{os.path.basename(str(weight_path))}': {e}"
                    _log.error(result["error_msg"])
            elif model_runtime == 'TensorRT':
                result["error_msg"] = "Instance Segmentation hiện hỗ trợ PyTorch (.pt); TensorRT sẽ bổ sung sau."
            elif model_runtime == 'ONNX':
                result["error_msg"] = "Instance Segmentation hiện hỗ trợ PyTorch (.pt); ONNX sẽ bổ sung sau."
            
        elif task == YoloFactory.TASK_ROTATION:
            from _source.v8.v8_obb import v8_obb
            if model_runtime == 'PyTorch':
                if not weight_path or not os.path.isfile(weight_path):
                    result["error_msg"] = f"Không tìm thấy file weight Oriented Bounding Box (OBB) (.pt): {weight_path}"
                    return
                try:
                    result["path_object"] = Path(weight_path).parent
                    result["result_model"] = v8_obb(weight_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].model
                    result["success"] = True
                    _log.info("Load model Ultralytics Engine (Oriented Bounding Box (OBB) / PyTorch) successfully from weight_path")
                except Exception as e:
                    result["error_msg"] = f"Lỗi nạp model Oriented Bounding Box (OBB) từ '{os.path.basename(str(weight_path))}': {e}"
                    _log.error(result["error_msg"])
            elif model_runtime == 'TensorRT':
                result["error_msg"] = "Oriented Bounding Box (OBB) hiện hỗ trợ PyTorch (.pt); TensorRT sẽ bổ sung sau."
            elif model_runtime == 'ONNX':
                result["error_msg"] = "Oriented Bounding Box (OBB) hiện hỗ trợ PyTorch (.pt); ONNX sẽ bổ sung sau."
            
        elif task == YoloFactory.TASK_POSE:
            result["error_msg"] = "Pose Estimation sẽ được bổ sung trong phiên bản tiếp theo."

        elif task == YoloFactory.TASK_CLASSIFY:
            result["error_msg"] = "Image Classification sẽ được bổ sung trong phiên bản tiếp theo."

    @staticmethod
    def _load_v5(task: str, model_runtime: str, weight_path: str, device: str, result: dict, imgsz: int = 640, conf: float = 0.25):
        from _source.v5.v5 import v5s
        task = YoloFactory.normalize_task(task)
        if model_runtime == 'PyTorch':
            mismatch_err = YoloFactory._validate_pt_task_match(weight_path, task)
            if mismatch_err:
                result["error_msg"] = mismatch_err
                _log.warning(mismatch_err)
                return
        if task == YoloFactory.TASK_BBOX:
            if model_runtime == 'PyTorch':
                try:
                    result["path_object"] = Path(weight_path).parent
                    result["result_model"] = v5s(weight_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].source_model
                    result["success"] = True
                    _log.info("Load model Yolo V5 Engine (Bounding Box / PyTorch) successfully from weight_path")
                except Exception as e:
                    _log.warning(f"Lỗi load Yolo V5 Engine từ weight_path ({weight_path}), fallback về best.pt: {e}")
                    # Fallback
                    fallback_path = resource_path('module_3/best.pt')
                    result["path_object"] = Path(fallback_path).parent
                    result["result_model"] = v5s(fallback_path, device, imgsz=imgsz, conf=conf)
                    result["model_loader"] = result["result_model"].source_model
                    result["success"] = True
                    _log.info("Load model Yolo V5 Engine (Bounding Box / PyTorch) successfully from best.pt")
                    
            elif model_runtime == 'TensorRT':
                # Sẽ add mã xử lý sau
                pass

            elif model_runtime == 'ONNX':
                # Sẽ add mã xử lý sau
                pass
                
        elif task == YoloFactory.TASK_SEG:
            # Sẽ add mã xử lý sau
            pass
            
        elif task == YoloFactory.TASK_ROTATION:
            # Sẽ add mã xử lý sau
            pass
            
        elif task == YoloFactory.TASK_POSE:
            result["error_msg"] = "Pose Estimation sẽ được bổ sung trong phiên bản tiếp theo."

        elif task == YoloFactory.TASK_CLASSIFY:
            result["error_msg"] = "Image Classification sẽ được bổ sung trong phiên bản tiếp theo."


