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
    và các framework (PyTorch, TensorRT, ONNX) cũng như các task
    ('Bounding Box', 'Segmentation', 'Rotation Box', 'Pose Estimation').
    Tương thích ngược với các tên cũ trong CSDL ('Yolo V5', 'Yolo V8', 'Normal Box', 'Rotation').
    """

    SOURCE_V5 = 'Yolo V5 Engine'
    SOURCE_ULTRALYTICS = 'Ultralytics Engine'

    TASK_BBOX = 'Bounding Box'
    TASK_SEG = 'Segmentation'
    TASK_ROTATION = 'Rotation Box'
    TASK_POSE = 'Pose Estimation'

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
            'bounding box': YoloFactory.TASK_BBOX,
            'normal box': YoloFactory.TASK_BBOX,
            'bbox': YoloFactory.TASK_BBOX,
            'detect': YoloFactory.TASK_BBOX,
            'segmentation': YoloFactory.TASK_SEG,
            'seg': YoloFactory.TASK_SEG,
            'rotation box': YoloFactory.TASK_ROTATION,
            'rotation': YoloFactory.TASK_ROTATION,
            'obb': YoloFactory.TASK_ROTATION,
            'pose estimation': YoloFactory.TASK_POSE,
            'pose': YoloFactory.TASK_POSE,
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
        from _source.v8.v8 import v8s
        task = YoloFactory.normalize_task(task)
        if task == YoloFactory.TASK_BBOX:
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
            # Sẽ add mã xử lý sau
            pass
            
        elif task == YoloFactory.TASK_ROTATION:
            # Sẽ add mã xử lý sau
            pass
            
        elif task == YoloFactory.TASK_POSE:
            # Sẽ add mã xử lý sau
            pass

    @staticmethod
    def _load_v5(task: str, model_runtime: str, weight_path: str, device: str, result: dict, imgsz: int = 640, conf: float = 0.25):
        from _source.v5.v5 import v5s
        task = YoloFactory.normalize_task(task)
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
            # Sẽ add mã xử lý sau
            pass


