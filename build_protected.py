# -*- coding: utf-8 -*-
"""
Script: build_protected.py
Mục đích: Quy trình tự động bảo vệ mã nguồn và đóng gói cho MBC Vision Inspector:
    Bước 1: Sao chép dự án sang thư mục tạm (build_staging/) — KHÔNG làm thay đổi mã nguồn gốc.
    Bước 2: Quét AST toàn bộ mã nguồn để tự động thu thập hiddenimports (tránh lỗi ModuleNotFoundError
            vì PyInstaller không thể đọc lệnh import bên trong file nhị phân .pyd).
    Bước 3: Dùng Cython biên dịch toàn bộ các module lõi (.py) sang mã máy Windows x64 (.pyd),
            sau đó xóa sạch file .py và file trung gian .c trong build_staging/.
    Bước 4: Sinh file .spec bảo mật (CHỈ copy tài nguyên ảnh/icon/ui/dll/yaml/pt vào datas,
            TUYỆT ĐỐI KHÔNG copy file .py vào thư mục _internal/, bật optimize=2).
    Bước 5: Gọi PyInstaller đóng gói ra thư mục dist_protected/VisionProInspector/ sẵn sàng
            để nén bằng Inno Setup.

Cách sử dụng:
    1. Xem trước danh sách file sẽ biên dịch (không build, chỉ kiểm tra):
       python build_protected.py --dry-run

    2. Chỉ chạy bước Cythonize để kiểm tra kết quả .pyd trong build_staging/:
       python build_protected.py --cython-only

    3. Chạy trọn gói (Cythonize -> .pyd -> PyInstaller):
       python build_protected.py

    4. Chạy song song nhiều luồng CPU để biên dịch nhanh hơn:
       python build_protected.py --jobs 4

    5. Chế độ vá nóng nhanh (Hot-patch) — CHỈ biên dịch 1 hoặc vài file .py vừa sửa ra .pyd
       kèm script apply_patch.bat tự backup & chép đè vào máy dây chuyền (không cần build lại cả app):
       python build_protected.py --patch module_3/main_core.py
       python build_protected.py --patch module_3/main_core.py module_6/keyence/initial.py --jobs 2

Yêu cầu trên máy build (máy khách cài đặt KHÔNG cần):
    - pip install cython setuptools pyinstaller
    - Microsoft C++ Build Tools (Desktop development with C++)
"""

import argparse
import ast
from datetime import datetime
import hashlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Set, Tuple


# ==============================================================================
# 1. CẤU HÌNH PHẠM VI BẢO VỆ MÃ NGUỒN
# ==============================================================================
PROJECT_ROOT = Path(__file__).resolve().parent
STAGING_DIR = PROJECT_ROOT / "build_staging"
PATCH_STAGING_DIR = PROJECT_ROOT / "build_patch_tmp"
PATCHES_OUT_DIR = PROJECT_ROOT / "patches_out"
OUTPUT_DIST_DIR = PROJECT_ROOT / "dist_protected"
OUTPUT_WORK_DIR = PROJECT_ROOT / "build_protected_work"
DEFAULT_INSTALL_DIR = r"C:\Program Files\MBC Vision Inspector"
APP_NAME = "VisionProInspector"
ENTRY_SCRIPT = Path("module_2") / "run.py"
APP_ICON = Path("module_3") / "assert" / "icon" / "artificial-intelligence.ico"

# Các thư mục gốc cần đưa vào build_staging (bỏ qua git, dist cũ, logs, backup...)
INCLUDE_TOP_DIRS = [
    "module_1",
    "module_2",
    "module_3",
    "module_4",
    "module_5",
    "module_6",
    "Administrator",
    "_source",
    "app_logger",
    "app_utils",
    "workspace_weights",
]

# Các thư mục / tên bị loại bỏ khi sao chép sang staging
COPY_IGNORE_NAMES = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".vscode",
    "backup",
    "backup2",
    "backup3",
    "runs",
    ".github",
    "tests",
    "test",
}

# Các thư mục chứa mã nguồn nghiệp vụ độc quyền cần Cythonize sang .pyd
# (Đường dẫn tương đối so với PROJECT_ROOT)
CYTHON_TARGET_DIRS = [
    "module_1",
    "module_2",
    "module_3",
    "module_4/basler_pylon",
    "module_4/hik_vision",
    "module_4/hik_vision/core",
    "module_5",
    "module_6/keyence",
    "module_6/mitsubishi",
    "module_6/omron",
    "Administrator",
    "Administrator/database",
    "app_logger",
    "app_utils",
    "_source/training",
]

# Các file đơn lẻ cụ thể cần Cythonize (trong thư mục có chứa thư viện mã nguồn mở lớn như ultralytics/yolov5)
CYTHON_TARGET_FILES = [
    "_source/v8/v8.py",
    "_source/v5/v5.py",
]

# Các file KHÔNG Cythonize (giữ làm entry-point hoặc file __init__.py rỗng để nhận diện package)
CYTHON_EXCLUDE_FILES = {
    "module_2/run.py",                      # Entry-point khởi chạy của PyInstaller
    "module_6/keyence/test_local_ip.py",    # File test
    "module_3/test_code.py",                # File test
    "_source/training/detect_model_tk_backup.py",
}

# Các thư mục con thuộc thư viện bên thứ 3 (KHÔNG Cythonize vì không phải mã nguồn độc quyền)
VENDOR_SUBDIRS = {
    "module_4/basler_pylon/pypylon_basler",
    "module_4/hik_vision/MVS",
    "module_4/hik_vision/pyuic5",
    "module_6/mitsubishi/pymcprotocol",
    "module_6/omron/omronfins",
    "_source/v8/ultralytics",
    "_source/v5/models",
    "_source/v5/utils",
    "_source/v5/data",
    "_source/yolov5",
}

# Đuôi file tài nguyên tĩnh được phép copy vào thư mục _internal (TUYỆT ĐỐI KHÔNG có .py / .c / .pyc)
ASSET_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".svg", ".ico",
    ".ui", ".qss", ".css", ".ttf", ".otf", ".woff", ".woff2",
    ".dll", ".so", ".lib",
    ".yaml", ".yml", ".json", ".xml", ".cfg", ".ini", ".txt",
    ".pt", ".pth", ".onnx", ".engine", ".weights",
}

# Thư mục đặc biệt của YOLOv5 cần giữ mã mở hubconf/models nếu dự án vẫn gọi torch.hub.load(..., source='local')
# (LƯU Ý: File nghiệp vụ độc quyền _source/v5/v5.py VẪN được Cythonize sang .pyd và xóa .py!)
KEEP_V5_HUB_LOCAL_FILES = True


# ==============================================================================
# 2. HÀM TIỆN ÍCH
# ==============================================================================
def norm_rel(path: Path, base: Path) -> str:
    return path.relative_to(base).as_posix()


def is_inside_any(rel_posix: str, prefixes: Set[str]) -> bool:
    for pfx in prefixes:
        p = pfx.rstrip("/")
        if rel_posix == p or rel_posix.startswith(p + "/"):
            return True
    return False


def check_environment(python_exe: str, require_pyinstaller: bool = True) -> Tuple[bool, List[str]]:
    """Kiểm tra sẵn sàng Cython, Setuptools, (và PyInstaller nếu build full) trên máy build."""
    issues = []
    checks = [("Cython", "Cython"), ("setuptools", "setuptools")]
    if require_pyinstaller:
        checks.append(("PyInstaller", "PyInstaller"))

    for pkg, mod in checks:
        res = subprocess.run(
            [python_exe, "-c", f"import {mod}; print(getattr({mod}, '__version__', 'ok'))"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if res.returncode != 0:
            issues.append(f"Thiếu thư viện '{pkg}' (cài bằng: {python_exe} -m pip install {pkg.lower()})")
        else:
            print(f"  [OK] {pkg}: {res.stdout.strip()}")

    # Kiểm tra nhanh trình biên dịch C/C++ MSVC (cl.exe hoặc vswhere)
    vswhere = Path(r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe")
    has_cl = shutil.which("cl.exe") is not None
    if not has_cl and not vswhere.exists():
        issues.append(
            "Chưa thấy Microsoft C++ Build Tools (cl.exe / Visual Studio Installer). "
            "Cython cần 'Desktop development with C++' để biên dịch ra .pyd."
        )
    else:
        print("  [OK] Trình biên dịch C/C++ (MSVC): Sẵn sàng")

    return (len(issues) == 0), issues


def get_python_abi_info(python_exe: str) -> Tuple[str, str]:
    """Lấy phiên bản Python và hậu tố .pyd thực tế (VD: '3.12.11', '.cp312-win_amd64.pyd')."""
    res = subprocess.run(
        [
            python_exe,
            "-c",
            "import sys, sysconfig; print(sys.version.split()[0]); print(sysconfig.get_config_var('EXT_SUFFIX') or '.pyd')",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if res.returncode == 0:
        lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        if len(lines) >= 2:
            return lines[0], lines[1]
    return "unknown", ".pyd"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_patch_targets(raw_paths: List[str]) -> List[Path]:
    """Chuẩn hóa và xác thực danh sách tệp .py cần vá nóng (--patch)."""
    resolved: List[Path] = []
    seen: Set[str] = set()
    errors: List[str] = []

    for raw in raw_paths:
        p = Path(raw)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        else:
            p = p.resolve()

        try:
            rel_posix = norm_rel(p, PROJECT_ROOT)
        except ValueError:
            errors.append(f"Tệp nằm ngoài thư mục dự án: {raw}")
            continue

        if not p.is_file():
            errors.append(f"Không tìm thấy tệp: {raw}")
            continue
        if p.suffix.lower() != ".py":
            errors.append(f"Chỉ hỗ trợ vá nóng tệp .py (nhận được: {rel_posix})")
            continue
        if p.name == "__init__.py":
            errors.append(f"Không cần Cythonize tệp __init__.py: {rel_posix}")
            continue
        if rel_posix == "module_2/run.py":
            errors.append(
                "module_2/run.py là entry-point nằm bên trong file VisionProInspector.exe, "
                "không thể vá nóng bằng .pyd — cần chạy build trọn gói."
            )
            continue
        if not p.stem.isidentifier():
            errors.append(f"Tên tệp không hợp lệ để biên dịch thành module Python (.pyd): {rel_posix}")
            continue

        if rel_posix not in seen:
            seen.add(rel_posix)
            resolved.append(p)

    if errors:
        msg = "\n".join(f"  - {e}" for e in errors)
        raise ValueError(f"Danh sách tệp --patch không hợp lệ:\n{msg}")

    return resolved


def collect_cython_targets(base_dir: Path) -> List[Path]:
    """Thu thập danh sách các tệp .py nghiệp vụ sẽ biên dịch sang .pyd."""
    targets: List[Path] = []
    seen: Set[str] = set()

    # 1. File cụ thể
    for rel_str in CYTHON_TARGET_FILES:
        p = base_dir / rel_str
        if p.is_file():
            key = norm_rel(p, base_dir)
            if key not in seen and key not in CYTHON_EXCLUDE_FILES:
                seen.add(key)
                targets.append(p)

    # 2. Các thư mục mục tiêu (chỉ lấy trực tiếp trong thư mục đó, không tràn vào vendor subdir)
    for dir_rel in CYTHON_TARGET_DIRS:
        d = base_dir / dir_rel
        if not d.is_dir():
            continue
        for py_file in sorted(d.glob("*.py")):
            if py_file.name == "__init__.py":
                continue
            if not py_file.stem.isidentifier():
                # Bỏ qua file đặt tên có dấu cách/ký tự đặc biệt (VD: "mirror_test copy.py") vì Cython/Python không thể tạo module hợp lệ
                continue
            key = norm_rel(py_file, base_dir)
            if key in CYTHON_EXCLUDE_FILES or is_inside_any(key, VENDOR_SUBDIRS):
                continue
            if key not in seen:
                seen.add(key)
                targets.append(py_file)

    return sorted(targets, key=lambda p: norm_rel(p, base_dir))


def extract_hidden_imports_from_ast(staging_dir: Path, cython_files: List[Path]) -> List[str]:
    """
    Quét AST của toàn bộ file .py trước khi Cythonize để thu thập danh sách hiddenimports.
    Giúp PyInstaller đóng gói đủ mọi thư viện mà các file .pyd gọi bên trong.
    """
    imports: Set[str] = set()

    # 1. Đưa tất cả module nội bộ được Cythonize vào hiddenimports
    for py_file in cython_files:
        rel = norm_rel(py_file, staging_dir)
        mod_name = rel[:-3].replace("/", ".")
        imports.add(mod_name)
        # Thêm cả package cha
        parts = mod_name.split(".")
        for i in range(1, len(parts)):
            imports.add(".".join(parts[:i]))

    # 2. Quét lệnh import / from ... import bên trong từng file .py
    for py_file in cython_files:
        try:
            source = py_file.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(source, filename=str(py_file))
        except Exception:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name:
                        imports.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    imports.add(node.module)
                    for alias in node.names:
                        if alias.name and alias.name != "*":
                            # Có thể là submodule (PyInstaller tự bỏ qua nếu là tên hàm/lớp)
                            candidate = f"{node.module}.{alias.name}"
                            candidate_path = staging_dir / (candidate.replace(".", "/") + ".py")
                            candidate_pkg = staging_dir / candidate.replace(".", "/")
                            if candidate_path.is_file() or candidate_pkg.is_dir():
                                imports.add(candidate)

    # 3. Các hiddenimports quan trọng của hệ sinh thái PyQt5 / PyTorch / PLC / Camera
    essential_hidden = {
        "PyQt5.QtCore",
        "PyQt5.QtGui",
        "PyQt5.QtWidgets",
        "PyQt5.QtSvg",
        "PyQt5.sip",
        "cv2",
        "numpy",
        "pandas",
        "PIL",
        "PIL.Image",
        "torch",
        "torchvision",
        "ultralytics",
        "mysql.connector",
        "pypylon",
        "pypylon.pylon",
        "serial",
        "psutil",
        "wmi",
        "win32com",
        "win32com.client",
    }
    imports.update(essential_hidden)
    return sorted(imports)


def collect_safe_datas(staging_dir: Path) -> List[Tuple[str, str]]:
    """
    Thu thập danh sách datas SẠCH cho PyInstaller:
    - CHỈ bao gồm các tài nguyên tĩnh (ASSET_EXTENSIONS): .png, .ico, .ui, .dll, .yaml, .pt...
    - TUYỆT ĐỐI loại bỏ mọi file .py nghiệp vụ để thư mục _internal không bao giờ lộ mã nguồn!
    """
    datas: List[Tuple[str, str]] = []

    for top_name in INCLUDE_TOP_DIRS:
        top_dir = staging_dir / top_name
        if not top_dir.is_dir():
            continue

        for root, dirs, files in os.walk(top_dir):
            # Bỏ qua các thư mục rác
            dirs[:] = [d for d in dirs if d not in COPY_IGNORE_NAMES]
            root_path = Path(root)
            rel_dir = norm_rel(root_path, staging_dir)

            for fname in files:
                fpath = root_path / fname
                rel_file = norm_rel(fpath, staging_dir)
                ext = fpath.suffix.lower()

                # Giữ lại file mã mở YOLOv5 tối thiểu nếu dùng torch.hub.load(..., source='local')
                if KEEP_V5_HUB_LOCAL_FILES and ext == ".py":
                    if rel_file == "_source/v5/hubconf.py" or is_inside_any(rel_file, {"_source/v5/models", "_source/v5/utils"}):
                        datas.append((str(fpath), rel_dir))
                        continue

                # Không bao giờ đưa file .py, .pyc, .c vào datas
                if ext in (".py", ".pyc", ".pyo", ".c", ".spec"):
                    continue

                # Chỉ đưa tài nguyên hợp lệ vào datas
                if ext in ASSET_EXTENSIONS:
                    datas.append((str(fpath), rel_dir))

    return datas


# ==============================================================================
# 3. CÁC BƯỚC CHÍNH CỦA QUY TRÌNH BUILD
# ==============================================================================
def step_1_prepare_staging(dry_run: bool = False) -> Path:
    """Sao chép mã nguồn dự án sang thư mục tạm build_staging/ (không đụng file gốc)."""
    print(f"\n[BƯỚC 1/5] Chuẩn bị thư mục build tạm: {STAGING_DIR}")
    if dry_run:
        print("  (dry-run) Bỏ qua thao tác copy tệp.")
        return PROJECT_ROOT

    if STAGING_DIR.exists():
        shutil.rmtree(STAGING_DIR)
    STAGING_DIR.mkdir(parents=True, exist_ok=True)

    def _ignore(dirpath, names):
        return [n for n in names if n in COPY_IGNORE_NAMES or n.endswith(".pyc")]

    for top_name in INCLUDE_TOP_DIRS:
        src = PROJECT_ROOT / top_name
        dst = STAGING_DIR / top_name
        if src.is_dir():
            shutil.copytree(src, dst, ignore=_ignore)
            print(f"  + Copied {top_name}/")

    # Đảm bảo mọi thư mục package đều có __init__.py để Python import được .pyd
    for dir_rel in CYTHON_TARGET_DIRS + ["_source", "_source/v8", "_source/v5", "module_4", "module_6"]:
        pkg_dir = STAGING_DIR / dir_rel
        if pkg_dir.is_dir():
            init_file = pkg_dir / "__init__.py"
            if not init_file.exists():
                init_file.write_text("# -*- coding: utf-8 -*-\n", encoding="utf-8")

    return STAGING_DIR


def step_3_cythonize_files(
    staging_dir: Path,
    cython_files: List[Path],
    python_exe: str,
    jobs: int = 1,
    strict: bool = False,
) -> Tuple[List[str], List[Tuple[str, str]]]:
    """
    Biên dịch từng file .py trong staging_dir sang file nhị phân .pyd bằng Cython.
    Sau khi biên dịch thành công, xóa ngay file .py gốc và file trung gian .c trong staging_dir.
    """
    print(f"\n[BƯỚC 3/5] Biên dịch Cython ({len(cython_files)} tệp .py -> .pyd, jobs={jobs})...")

    # Tạo helper setup script tạm trong staging_dir để biên dịch từng module an toàn
    helper_script = staging_dir / "_cython_compile_one.py"
    helper_script.write_text(
        """# -*- coding: utf-8 -*-
import os, sys
from setuptools import setup, Extension
from Cython.Build import cythonize

mod_name = sys.argv[1]
py_rel = sys.argv[2]
build_temp = sys.argv[3]
sys.argv = [sys.argv[0], "build_ext", "--inplace", "--build-temp", build_temp]

ext = Extension(
    name=mod_name,
    sources=[py_rel],
)
setup(
    name=mod_name,
    ext_modules=cythonize(
        [ext],
        compiler_directives={
            "language_level": "3",
            "always_allow_keywords": True,
            "binding": True,          # BẮT BUỘC cho PyQt5 signal/slot & inspect
            "embedsignature": False,  # Ẩn chữ ký hàm khỏi binary
            "annotation_typing": False,  # Tránh lỗi Cython với type-hint nâng cao
        },
        quiet=True,
    ),
)
""",
        encoding="utf-8",
    )

    compiled_ok: List[str] = []
    failed_list: List[Tuple[str, str]] = []

    def _compile_single(py_path: Path) -> Tuple[str, bool, str]:
        rel_posix = norm_rel(py_path, staging_dir)
        mod_name = rel_posix[:-3].replace("/", ".")
        # Dùng thư mục build-temp riêng theo từng module để chạy song song (--jobs N) không bị xung đột file lock trên Windows
        safe_temp = f"build/_tmp_{mod_name.replace('.', '_')}"
        cmd = [python_exe, str(helper_script), mod_name, rel_posix, safe_temp]
        proc = subprocess.run(
            cmd,
            cwd=str(staging_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode == 0:
            # Kiểm tra tệp .pyd đã sinh ra đúng vị trí
            pyd_matches = list(py_path.parent.glob(f"{py_path.stem}*.pyd"))
            if pyd_matches:
                # Xóa mã nguồn .py và file trung gian .c trong thư mục staging
                try:
                    py_path.unlink()
                except Exception:
                    pass
                c_file = py_path.with_suffix(".c")
                if c_file.exists():
                    try:
                        c_file.unlink()
                    except Exception:
                        pass
                return rel_posix, True, pyd_matches[0].name
            return rel_posix, False, "Biên dịch thoát mã 0 nhưng không thấy tệp .pyd"
        else:
            err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
            return rel_posix, False, " | ".join(err_tail)

    from concurrent.futures import ThreadPoolExecutor, as_completed

    t0 = time.perf_counter()
    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(_compile_single, p) for p in cython_files]
            for idx, fut in enumerate(as_completed(futs), 1):
                rel_posix, ok, detail = fut.result()
                if ok:
                    compiled_ok.append(rel_posix)
                    print(f"  [{idx:02d}/{len(cython_files)}] [OK]   {rel_posix} -> {detail}")
                else:
                    failed_list.append((rel_posix, detail))
                    print(f"  [{idx:02d}/{len(cython_files)}] [FAIL] {rel_posix} :: {detail}")
    else:
        for idx, py_path in enumerate(cython_files, 1):
            rel_posix, ok, detail = _compile_single(py_path)
            if ok:
                compiled_ok.append(rel_posix)
                print(f"  [{idx:02d}/{len(cython_files)}] [OK]   {rel_posix} -> {detail}")
            else:
                failed_list.append((rel_posix, detail))
                print(f"  [{idx:02d}/{len(cython_files)}] [FAIL] {rel_posix} :: {detail}")

    # Xóa file helper & thư mục build tạm của setuptools trong staging
    try:
        helper_script.unlink()
    except Exception:
        pass
    st_build = staging_dir / "build"
    if st_build.exists():
        shutil.rmtree(st_build, ignore_errors=True)

    elapsed = time.perf_counter() - t0
    print(f"  => Hoàn tất Cythonize trong {elapsed:.1f}s: {len(compiled_ok)} thành công, {len(failed_list)} lỗi.")

    if failed_list and strict:
        raise RuntimeError(f"Chế độ --strict: Có {len(failed_list)} tệp lỗi Cythonize, dừng build.")

    return compiled_ok, failed_list


def step_4_generate_protected_spec(
    staging_dir: Path,
    hidden_imports: List[str],
    safe_datas: List[Tuple[str, str]],
) -> Path:
    """Sinh file VisionProInspector_protected.spec sạch, không copy bất kỳ .py nào vào _internal."""
    print(f"\n[BƯỚC 4/5] Sinh file PyInstaller .spec bảo mật (datas={len(safe_datas)} tài nguyên, hiddenimports={len(hidden_imports)})...")

    spec_path = staging_dir / f"{APP_NAME}_protected.spec"
    entry_abs = str((staging_dir / ENTRY_SCRIPT).resolve())
    icon_abs = str((staging_dir / APP_ICON).resolve())
    pathex_list = [
        str(staging_dir.resolve()),
        str((staging_dir / "module_4" / "hik_vision").resolve()),
        str((staging_dir / "module_4" / "basler_pylon").resolve()),
        str((staging_dir / "_source" / "training").resolve()),
        str((staging_dir / "_source" / "v8" / "ultralytics").resolve()),
    ]

    spec_content = f"""# -*- mode: python ; coding: utf-8 -*-
# Tự động sinh bởi build_protected.py — KHÔNG copy mã nguồn .py vào _internal!
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas = {safe_datas!r}
binaries = []
hiddenimports = {hidden_imports!r}

datas += copy_metadata('torch')
datas += copy_metadata('torchvision')

for _pkg in ('mysql', 'pypylon'):
    try:
        _ret = collect_all(_pkg)
        datas += _ret[0]
        binaries += _ret[1]
        hiddenimports += _ret[2]
    except Exception:
        pass

a = Analysis(
    [{entry_abs!r}],
    pathex={pathex_list!r},
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=['tkinter', 'pytest'],
    noarchive=False,
    optimize=2,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name={APP_NAME!r},
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[{icon_abs!r}],
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name={APP_NAME!r},
)
"""
    spec_path.write_text(spec_content, encoding="utf-8")
    print(f"  + Đã tạo: {spec_path}")
    return spec_path


def step_5_run_pyinstaller(spec_path: Path, python_exe: str) -> Path:
    """Chạy PyInstaller với file .spec bảo mật và kiểm tra hậu kiểm thư mục _internal."""
    print(f"\n[BƯỚC 5/5] Chạy PyInstaller đóng gói -> {OUTPUT_DIST_DIR / APP_NAME} ...")
    if OUTPUT_DIST_DIR.exists():
        shutil.rmtree(OUTPUT_DIST_DIR, ignore_errors=True)
    if OUTPUT_WORK_DIR.exists():
        shutil.rmtree(OUTPUT_WORK_DIR, ignore_errors=True)

    cmd = [
        python_exe, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath", str(OUTPUT_DIST_DIR),
        "--workpath", str(OUTPUT_WORK_DIR),
        str(spec_path),
    ]
    proc = subprocess.run(cmd, cwd=str(spec_path.parent))
    if proc.returncode != 0:
        raise RuntimeError(f"PyInstaller thất bại với mã thoát {proc.returncode}")

    final_dir = OUTPUT_DIST_DIR / APP_NAME
    internal_dir = final_dir / "_internal"

    # Hậu kiểm bảo mật: Kiểm tra xem có sót file .py nghiệp vụ nào trong _internal không
    leaked_py = []
    if internal_dir.is_dir():
        for top in ["module_1", "module_2", "module_3", "module_4", "module_5", "module_6", "Administrator", "app_logger", "app_utils", "_source"]:
            sub = internal_dir / top
            if sub.is_dir():
                for f in sub.rglob("*.py"):
                    if f.name == "__init__.py":
                        continue
                    rel_f = norm_rel(f, internal_dir)
                    # Bỏ qua thư viện mã mở (vendor) và file YOLOv5 hubconf/models/utils nếu bật KEEP_V5_HUB_LOCAL_FILES
                    if is_inside_any(rel_f, VENDOR_SUBDIRS):
                        continue
                    if KEEP_V5_HUB_LOCAL_FILES and rel_f == "_source/v5/hubconf.py":
                        continue
                    leaked_py.append(rel_f)

    print("\n" + "=" * 72)
    print(f"ĐÓNG GÓI HOÀN TẤT: {final_dir}")
    if leaked_py:
        print(f"[CẢNH BÁO] Phát hiện {len(leaked_py)} file .py còn sót trong _internal:")
        for lp in leaked_py[:20]:
            print(f"  - {lp}")
    else:
        print("[BẢO MẬT OK] Không có bất kỳ file .py nghiệp vụ nào lộ trong _internal!")
    print("Bạn có thể trỏ Inno Setup vào thư mục này để tạo bộ cài đặt .exe.")
    print("=" * 72)
    return final_dir


def _build_apply_patch_bat(default_install_dir: str, patch_id: str, rel_pyd_list: List[str]) -> str:
    """Sinh script apply_patch.bat 1-click trên máy dây chuyền: tự kiểm tra app, xin UAC, backup cũ và chép đè .pyd."""
    backup_cmds = []
    copy_cmds = []
    for rel_pyd in rel_pyd_list:
        win_rel = rel_pyd.replace("/", "\\")
        win_parent = str(Path(win_rel).parent)
        if win_parent == ".":
            dst_dir = r"%TARGET_DIR%\_internal"
            bak_dir = r"%BACKUP_DIR%"
        else:
            dst_dir = rf"%TARGET_DIR%\_internal\{win_parent}"
            bak_dir = rf"%BACKUP_DIR%\{win_parent}"
        backup_cmds.append(
            f'if exist "%TARGET_DIR%\\_internal\\{win_rel}" (\n'
            f'    if not exist "{bak_dir}" mkdir "{bak_dir}"\n'
            f'    copy /Y "%TARGET_DIR%\\_internal\\{win_rel}" "{bak_dir}\\" >nul\n'
            f')'
        )
        copy_cmds.append(
            f'if not exist "{dst_dir}" mkdir "{dst_dir}"\n'
            f'copy /Y "%PATCH_ROOT%\\_internal\\{win_rel}" "%TARGET_DIR%\\_internal\\{win_rel}" >nul\n'
            f'if errorlevel 1 (\n'
            f'    echo [LOI] Khong the ghi de: {win_rel}\n'
            f'    set "COPY_ERR=1"\n'
            f') else (\n'
            f'    echo [OK]  Cap nhat: _internal\\{win_rel}\n'
            f')'
        )

    backup_block = "\n".join(backup_cmds)
    copy_block = "\n".join(copy_cmds)

    return f"""@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

set "PATCH_ID={patch_id}"
set "DEFAULT_DIR={default_install_dir}"
set "TARGET_DIR=%~1"
if "%TARGET_DIR%"=="" set "TARGET_DIR=%DEFAULT_DIR%"

:: Tu dong xin quyen Administrator (UAC) de ghi vao Program Files
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Dang yeu cau quyen Administrator...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '\"%TARGET_DIR%\"' -Verb RunAs"
    exit /b
)

set "PATCH_ROOT=%~dp0"
if "%PATCH_ROOT:~-1%"=="\\" set "PATCH_ROOT=%PATCH_ROOT:~0,-1%"

echo ========================================================================
echo   MBC VISION INSPECTOR - HOT PATCH DEPLOYER (%PATCH_ID%)
echo ========================================================================
echo Thu muc cai dat: %TARGET_DIR%
echo.

if not exist "%TARGET_DIR%\\_internal" (
    echo [CANH BAO] Khong tim thay thu muc _internal tai:
    echo   %TARGET_DIR%
    set /p "TARGET_DIR=Nhap duong dan thu muc cai dat chua VisionProInspector.exe: "
)

if not exist "%TARGET_DIR%\\_internal" (
    echo [LOI] Khong tim thay "%TARGET_DIR%\\_internal". Huy cap nhat.
    pause
    exit /b 1
)

:: Kiem tra xem phan mem co dang chay khong (tranh loi file .pyd bi khoa)
tasklist /FI "IMAGENAME eq {APP_NAME}.exe" 2>nul | find /I "{APP_NAME}.exe" >nul
if %errorlevel%==0 (
    echo [CANH BAO] Phan mem {APP_NAME}.exe dang chay!
    echo Vui long dong hoan toan {APP_NAME}.exe truoc khi chay ban va, sau do chay lai file nay.
    pause
    exit /b 1
)

set "BACKUP_DIR=%TARGET_DIR%\\_patch_backups\\%PATCH_ID%"
echo [1/2] Sao luu file .pyd cu vao: %BACKUP_DIR%
{backup_block}

echo [2/2] Dang chep de file .pyd moi...
set "COPY_ERR=0"
{copy_block}

echo.
if "%COPY_ERR%"=="0" (
    echo ========================================================================
    echo [HOAN TAT] Da cap nhat ban va %PATCH_ID% thanh cong!
    echo Ban co the mo lai phan mem {APP_NAME}.exe de kiem tra.
    echo (File cu duoc luu du phong tai: %BACKUP_DIR%)
    echo ========================================================================
) else (
    echo [LOI] Co loi khi chep mot so tep. Kiem tra lai quyen ghi hoac tat phan mem dang chay.
)
pause
exit /b %COPY_ERR%
"""


def run_hot_patch_mode(
    raw_paths: List[str],
    python_exe: str,
    jobs: int = 1,
    dry_run: bool = False,
    install_dir: str = DEFAULT_INSTALL_DIR,
    keep_temp: bool = False,
) -> Path:
    """
    Chế độ vá nóng Hướng 1 (--patch):
    CHỈ biên dịch các tệp .py vừa sửa sang .pyd (mất ~2-5 giây) và đóng gói thành thư mục
    patches_out/patch_YYYYMMDD_HHMMSS/ sẵn sàng mang sang máy dây chuyền chạy 1-click apply_patch.bat.
    """
    py_ver, ext_suffix = get_python_abi_info(python_exe)
    targets = resolve_patch_targets(raw_paths)

    print(f"\n[CHẾ ĐỘ VÁ NÓNG — HOT PATCH .PYD]")
    print(f"  Python ABI  : Python {py_ver} ({ext_suffix})")
    print(f"  Số file vá  : {len(targets)}")
    for idx, src_path in enumerate(targets, 1):
        rel_py = norm_rel(src_path, PROJECT_ROOT)
        expected_pyd = norm_rel(src_path.with_name(src_path.stem + ext_suffix), PROJECT_ROOT)
        print(f"    {idx:02d}. {rel_py}  -->  _internal/{expected_pyd}")

    if dry_run:
        print("\n[DRY-RUN VÁ NÓNG HOÀN TẤT] Chưa biên dịch hay ghi tệp nào.")
        print(f"Lưu ý: Máy build bản vá PHẢI dùng cùng phiên bản Python ({py_ver}) với bản build gốc!")
        return PATCHES_OUT_DIR

    # Chuẩn bị thư mục tạm build_patch_tmp chỉ chứa đúng các tệp cần vá
    if PATCH_STAGING_DIR.exists():
        shutil.rmtree(PATCH_STAGING_DIR, ignore_errors=True)
    PATCH_STAGING_DIR.mkdir(parents=True, exist_ok=True)

    staged_targets: List[Path] = []
    for src_path in targets:
        rel_path = src_path.relative_to(PROJECT_ROOT)
        dst_path = PATCH_STAGING_DIR / rel_path
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dst_path)
        staged_targets.append(dst_path)

        # Tạo __init__.py rỗng ở các thư mục cha để Cython nhận đúng package name
        cur = dst_path.parent
        while cur != PATCH_STAGING_DIR and cur != cur.parent:
            init_f = cur / "__init__.py"
            if not init_f.exists():
                init_f.write_text("# -*- coding: utf-8 -*-\n", encoding="utf-8")
            cur = cur.parent

    # Biên dịch Cython chỉ các tệp được chọn (strict=True)
    step_3_cythonize_files(
        staging_dir=PATCH_STAGING_DIR,
        cython_files=staged_targets,
        python_exe=python_exe,
        jobs=max(1, jobs),
        strict=True,
    )

    # Gom các file .pyd kết quả ra patches_out/patch_YYYYMMDD_HHMMSS/_internal/...
    patch_id = f"patch_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    patch_dir = PATCHES_OUT_DIR / patch_id
    patch_internal = patch_dir / "_internal"
    patch_internal.mkdir(parents=True, exist_ok=True)

    rel_pyd_list: List[str] = []
    manifest_lines = [
        f"MBC VISION INSPECTOR — HOT PATCH MANIFEST",
        f"Patch ID        : {patch_id}",
        f"Created At      : {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Build Python    : {py_ver} ({python_exe})",
        f"ABI Suffix      : {ext_suffix}",
        f"Target Install  : {install_dir}",
        "",
        "LUU Y QUAN TRONG:",
        f"  1. Ban va nay CHI tuong thich voi ban cai dat duoc build bang Python {'.'.join(py_ver.split('.')[:2])}.",
        f"  2. Dong hoan toan {APP_NAME}.exe truoc khi chay apply_patch.bat.",
        "  3. Chay double-click file apply_patch.bat (hoac copy thu muc _internal de vao thu muc cai dat).",
        "",
        "DANH SACH FILE .PYD TRONG BAN VA:",
    ]

    for staged_py in staged_targets:
        pyd_matches = list(staged_py.parent.glob(f"{staged_py.stem}*.pyd"))
        if not pyd_matches:
            raise RuntimeError(f"Không tìm thấy tệp .pyd đầu ra cho {staged_py}")
        pyd_src = pyd_matches[0]
        rel_pyd = norm_rel(pyd_src, PATCH_STAGING_DIR)
        pyd_dst = patch_internal / rel_pyd
        pyd_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pyd_src, pyd_dst)
        rel_pyd_list.append(rel_pyd)
        digest = sha256_file(pyd_dst)
        size_kb = pyd_dst.stat().st_size / 1024.0
        manifest_lines.append(f"  - _internal/{rel_pyd}  ({size_kb:.1f} KB | SHA256: {digest[:16]}...)")

    (patch_dir / "PATCH_INFO.txt").write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    (patch_dir / "apply_patch.bat").write_text(
        _build_apply_patch_bat(install_dir, patch_id, rel_pyd_list),
        encoding="utf-8",
    )

    if not keep_temp and PATCH_STAGING_DIR.exists():
        shutil.rmtree(PATCH_STAGING_DIR, ignore_errors=True)

    print("\n" + "=" * 72)
    print(f"TẠO GÓI VÁ NÓNG THÀNH CÔNG: {patch_dir}")
    print(f"  - Gồm {len(rel_pyd_list)} file .pyd trong: {patch_internal}")
    print(f"  - Script triển khai 1-click : {patch_dir / 'apply_patch.bat'}")
    print(f"  - Thông tin phiên bản       : {patch_dir / 'PATCH_INFO.txt'}")
    print("Cách cập nhật máy dây chuyền: Copy thư mục patch này sang máy chuyền, đóng app, rồi chạy apply_patch.bat.")
    print("=" * 72)
    return patch_dir


# ==============================================================================
# 4. ENTRY POINT CLI
# ==============================================================================
def main():
    # Đảm bảo xuất log tiếng Việt không bị lỗi UnicodeEncodeError trên Windows CMD/PowerShell cũ
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if hasattr(sys.stderr, "reconfigure"):
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(
        description="Script tự động Cythonize (.pyd) + PyInstaller bảo vệ mã nguồn MBC Vision Inspector"
    )
    parser.add_argument("--dry-run", action="store_true", help="Chỉ kiểm tra môi trường và liệt kê file sẽ biên dịch, không build")
    parser.add_argument("--cython-only", action="store_true", help="Chỉ chạy Cythonize sang build_staging/, chưa chạy PyInstaller")
    parser.add_argument(
        "--patch",
        nargs="+",
        metavar="FILE.py",
        help="Chế độ vá nóng: CHỈ biên dịch 1 hoặc nhiều file .py vừa sửa ra gói .pyd + apply_patch.bat",
    )
    parser.add_argument(
        "--install-dir",
        type=str,
        default=DEFAULT_INSTALL_DIR,
        help=f"Đường dẫn cài đặt mặc định ghi vào apply_patch.bat (mặc định: {DEFAULT_INSTALL_DIR})",
    )
    parser.add_argument("--jobs", type=int, default=1, help="Số luồng biên dịch Cython song song (VD: --jobs 4)")
    parser.add_argument("--strict", action="store_true", help="Dừng ngay nếu có bất kỳ file .py nào lỗi khi biên dịch Cython")
    parser.add_argument("--no-clean", action="store_true", help="Giữ lại thư mục build tạm sau khi hoàn tất")
    parser.add_argument("--python", type=str, default=sys.executable, help="Đường dẫn python.exe của môi trường build")
    args = parser.parse_args()

    print("=" * 72)
    print("  MBC VISION INSPECTOR — PROTECTED BUILD PIPELINE (CYTHON + PYINSTALLER)")
    print("=" * 72)
    print(f"Python build : {args.python}")
    print(f"Project root : {PROJECT_ROOT}")

    need_pyinstaller = not bool(args.patch or args.cython_only)
    print("\n[KIỂM TRA MÔI TRƯỜNG]")
    env_ok, issues = check_environment(args.python, require_pyinstaller=need_pyinstaller)
    for msg in issues:
        print(f"  [!] {msg}")

    # Nhánh chế độ vá nóng nhanh (--patch)
    if args.patch:
        if not args.dry_run and not env_ok:
            print("\n[DỪNG] Môi trường build chưa đủ điều kiện. Hãy cài các mục [!] ở trên rồi chạy lại.")
            sys.exit(1)
        try:
            run_hot_patch_mode(
                raw_paths=args.patch,
                python_exe=args.python,
                jobs=max(1, args.jobs),
                dry_run=args.dry_run,
                install_dir=args.install_dir,
                keep_temp=args.no_clean,
            )
        except ValueError as e:
            print(f"\n[LỖI ĐẦU VÀO] {e}")
            sys.exit(1)
        return

    # Bước 1: Chuẩn bị staging (hoặc xem trực tiếp trên PROJECT_ROOT khi --dry-run)
    work_base = step_1_prepare_staging(dry_run=args.dry_run)

    # Bước 2: Thu thập file cần Cythonize & hiddenimports
    cython_files = collect_cython_targets(work_base)
    print(f"\n[BƯỚC 2/5] Quét AST & lập danh sách bảo vệ...")
    print(f"  + Tổng số file .py độc quyền sẽ biên dịch sang .pyd: {len(cython_files)}")

    if args.dry_run:
        for idx, p in enumerate(cython_files, 1):
            print(f"    {idx:02d}. {norm_rel(p, work_base)}")
        safe_datas = collect_safe_datas(work_base)
        hidden = extract_hidden_imports_from_ast(work_base, cython_files)
        print(f"  + Tổng số tài nguyên sạch (datas, 0 file .py nghiệp vụ): {len(safe_datas)}")
        print(f"  + Tổng số hiddenimports tự động quét từ AST: {len(hidden)}")
        print("\n[DRY-RUN HOÀN TẤT] Chưa có tệp nào bị tạo hay chỉnh sửa.")
        if not env_ok:
            print("Vui lòng cài đủ công cụ báo [!] ở trên trước khi chạy build thật.")
        return

    if not env_ok:
        print("\n[DỪNG] Môi trường build chưa đủ điều kiện. Hãy cài các mục [!] ở trên rồi chạy lại.")
        sys.exit(1)

    hidden_imports = extract_hidden_imports_from_ast(work_base, cython_files)
    print(f"  + Đã tự động trích xuất {len(hidden_imports)} hiddenimports từ AST.")

    # Bước 3: Biên dịch Cython (.py -> .pyd) và xóa .py trong staging
    step_3_cythonize_files(
        staging_dir=work_base,
        cython_files=cython_files,
        python_exe=args.python,
        jobs=max(1, args.jobs),
        strict=args.strict,
    )

    if args.cython_only:
        print(f"\n[CYTHON-ONLY HOÀN TẤT] Bạn có thể kiểm tra các tệp .pyd trong: {work_base}")
        return

    # Bước 4: Thu thập datas sạch & sinh file .spec
    safe_datas = collect_safe_datas(work_base)
    spec_path = step_4_generate_protected_spec(work_base, hidden_imports, safe_datas)

    # Bước 5: Chạy PyInstaller đóng gói
    step_5_run_pyinstaller(spec_path, args.python)

    if not args.no_clean and STAGING_DIR.exists():
        print(f"\n[DỌN DẸP] Đang xóa thư mục tạm {STAGING_DIR}...")
        shutil.rmtree(STAGING_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
