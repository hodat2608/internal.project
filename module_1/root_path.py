import sys
import os

def resource_path(relative_path):
    """ Lấy đường dẫn tuyệt đối cho tài nguyên, hoạt động cả trên VS Code và PyInstaller """
    try:
        # Khi chạy bằng file exe (PyInstaller)
        base_path = sys._MEIPASS
    except Exception:
        # Khi chạy trên VS Code
        base_path = os.path.abspath(".")
    
    return os.path.join(base_path, relative_path)


def get_app_data_dir():
    """
    Trả về thư mục AppData bền vững cho ứng dụng (không cần quyền Administrator,
    không bị xóa khi đóng file exe hay khi cập nhật ứng dụng).
    """
    app_data = os.environ.get('LOCALAPPDATA') or os.environ.get('APPDATA') or os.path.expanduser('~')
    base_dir = os.path.join(app_data, 'MBC_Vision_Inspector')
    os.makedirs(base_dir, exist_ok=True)
    return base_dir


def get_mysql_config_path(for_writing=False):
    """
    Lấy đường dẫn file mysql_config.log trong AppData của người dùng:
    - for_writing=True: Trả về đường dẫn trong AppData để ghi dữ liệu vĩnh viễn.
    - for_writing=False: Nếu file trong AppData chưa có, tự động copy file mẫu từ bundle sang.
    """
    config_dir = get_app_data_dir()
    config_file = os.path.join(config_dir, 'mysql_config.log')

    if for_writing:
        return config_file

    if os.path.exists(config_file):
        return config_file

    # Nếu chưa tồn tại trong AppData, copy từ file mẫu trong bundle
    bundled_file = resource_path("module_2/mysql_config.log")
    if os.path.exists(bundled_file):
        try:
            import shutil
            shutil.copy2(bundled_file, config_file)
            return config_file
        except Exception:
            return bundled_file

    return config_file


_MYSQL_CFG_DPAPI_PREFIX = "ENC:DPAPI:"
_MYSQL_CFG_V1_PREFIX = "ENC:V1:"
_MYSQL_CFG_ENTROPY = b"MBC_Vision_Inspector::MySQLCfg::v1"
_MYSQL_CFG_V1_KEY = b"MBC_Vision_Inspector::MySQLCfg::Key::2026"


def is_mysql_password_protected(stored_value) -> bool:
    if not isinstance(stored_value, str):
        return False
    return stored_value.startswith(_MYSQL_CFG_DPAPI_PREFIX) or stored_value.startswith(_MYSQL_CFG_V1_PREFIX)


def _v1_keystream(nonce: bytes, length: int) -> bytes:
    import hashlib
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(_MYSQL_CFG_V1_KEY + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def _dpapi_protect(raw_bytes: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    ent_buf = ctypes.create_string_buffer(_MYSQL_CFG_ENTROPY, len(_MYSQL_CFG_ENTROPY))
    blob_in = DATA_BLOB(len(raw_bytes), in_buf)
    blob_ent = DATA_BLOB(len(_MYSQL_CFG_ENTROPY), ent_buf)
    blob_out = DATA_BLOB()

    # CRYPTPROTECT_UI_FORBIDDEN (0x01) | CRYPTPROTECT_LOCAL_MACHINE (0x04)
    flags = 0x01 | 0x04
    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "MBC_MySQL_CFG",
        ctypes.byref(blob_ent),
        None,
        None,
        flags,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(enc_bytes: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    ent_buf = ctypes.create_string_buffer(_MYSQL_CFG_ENTROPY, len(_MYSQL_CFG_ENTROPY))
    blob_in = DATA_BLOB(len(enc_bytes), in_buf)
    blob_ent = DATA_BLOB(len(_MYSQL_CFG_ENTROPY), ent_buf)
    blob_out = DATA_BLOB()

    flags = 0x01  # CRYPTPROTECT_UI_FORBIDDEN
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        ctypes.byref(blob_ent),
        None,
        None,
        flags,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect_mysql_password(plain_password, portable: bool = False) -> str:
    """
    Mã hóa mật khẩu MySQL trước khi ghi xuống mysql_config.log:
    - Mặc định trên Windows: dùng Windows DPAPI (ENC:DPAPI:...), chỉ giải mã được trên chính máy đó.
    - Dự phòng / portable=True: dùng mã hóa dòng SHA-256 + HMAC-SHA256 (ENC:V1:...).
    """
    import base64
    import hashlib
    import hmac

    plain = "" if plain_password is None else str(plain_password)
    if is_mysql_password_protected(plain):
        return plain

    raw = plain.encode("utf-8")
    if not portable and os.name == "nt":
        try:
            enc = _dpapi_protect(raw)
            return _MYSQL_CFG_DPAPI_PREFIX + base64.b64encode(enc).decode("ascii")
        except Exception:
            pass

    nonce = os.urandom(16)
    ks = _v1_keystream(nonce, len(raw))
    ct = bytes(a ^ b for a, b in zip(raw, ks))
    tag = hmac.new(_MYSQL_CFG_V1_KEY, nonce + ct, hashlib.sha256).digest()[:16]
    return _MYSQL_CFG_V1_PREFIX + base64.b64encode(nonce + tag + ct).decode("ascii")


def unprotect_mysql_password(stored_value) -> str:
    """
    Giải mã mật khẩu MySQL đọc từ mysql_config.log.
    Tương thích ngược 100%: nếu giá trị là plain-text cũ chưa mã hóa thì trả nguyên bản.
    """
    import base64
    import hashlib
    import hmac

    if stored_value is None:
        return ""
    val = str(stored_value)

    if val.startswith(_MYSQL_CFG_DPAPI_PREFIX):
        try:
            enc = base64.b64decode(val[len(_MYSQL_CFG_DPAPI_PREFIX):].encode("ascii"))
            return _dpapi_unprotect(enc).decode("utf-8")
        except Exception:
            return ""

    if val.startswith(_MYSQL_CFG_V1_PREFIX):
        try:
            blob = base64.b64decode(val[len(_MYSQL_CFG_V1_PREFIX):].encode("ascii"))
            if len(blob) < 32:
                return ""
            nonce, tag, ct = blob[:16], blob[16:32], blob[32:]
            expected = hmac.new(_MYSQL_CFG_V1_KEY, nonce + ct, hashlib.sha256).digest()[:16]
            if not hmac.compare_digest(tag, expected):
                return ""
            ks = _v1_keystream(nonce, len(ct))
            return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")
        except Exception:
            return ""

    return val


_TRIGGER_SYNCED = False


def get_trigger_simulation_dir():
    r"""
    Trả về thư mục lưu trữ file mô phỏng PLC trigger_{register}.txt bền vững
    trong AppData/Local/MBC_Vision_Inspector/module_3/
    (Không bị Access Denied khi cài trong C:\Program Files, không cần quyền Administrator).
    Tự động sao chép các file trigger mẫu có sẵn từ bundle sang nếu chưa có.
    """
    global _TRIGGER_SYNCED
    base_dir = get_app_data_dir()
    sim_dir = os.path.join(base_dir, 'module_3')
    os.makedirs(sim_dir, exist_ok=True)
    if not _TRIGGER_SYNCED:
        _TRIGGER_SYNCED = True
        sync_all_bundled_trigger_files()
    return sim_dir


def sync_all_bundled_trigger_files():
    """
    Tự động đồng bộ toàn bộ các file trigger_*.txt và trigger.txt mẫu từ bundle
    sang AppData/Local/MBC_Vision_Inspector/module_3/ nếu bên AppData chưa có.
    """
    try:
        base_dir = get_app_data_dir()
        sim_dir = os.path.join(base_dir, 'module_3')
        os.makedirs(sim_dir, exist_ok=True)
        bundled_dir = resource_path("module_3")
        if os.path.exists(bundled_dir) and os.path.isdir(bundled_dir):
            import shutil
            for fname in os.listdir(bundled_dir):
                if fname.lower().startswith("trigger") and fname.lower().endswith(".txt"):
                    dest_file = os.path.join(sim_dir, fname)
                    if not os.path.exists(dest_file):
                        src_file = os.path.join(bundled_dir, fname)
                        try:
                            shutil.copy2(src_file, dest_file)
                        except Exception:
                            pass
    except Exception:
        pass


def get_trigger_file_path(register: str = "", for_writing: bool = False, auto_create: bool = True) -> str:
    """
    Lấy đường dẫn file trigger_{register}.txt trong AppData:
    - for_writing=True: Trả về đường dẫn trong AppData để ghi dữ liệu.
    - for_writing=False: Nếu file trong AppData chưa có:
        1. Tìm file mẫu từ bundle để copy sang AppData.
        2. Nếu cả AppData và bundle đều chưa có và auto_create=True, tự động tạo file mới
           với giá trị mặc định là 0 (ví dụ: 'DM1999 = 0').
    """
    reg_clean = str(register).strip().replace(" ", "") if register else ""
    if reg_clean.lower().startswith("trigger_"):
        reg_clean = reg_clean[8:]
    if reg_clean.lower().endswith(".txt"):
        reg_clean = reg_clean[:-4]

    file_name = f"trigger_{reg_clean}.txt" if reg_clean else "trigger.txt"
    sim_dir = get_trigger_simulation_dir()
    target_file = os.path.join(sim_dir, file_name)

    if for_writing:
        os.makedirs(os.path.dirname(target_file), exist_ok=True)
        return target_file

    if os.path.exists(target_file):
        return target_file

    # 1. Nếu chưa có trong AppData, kiểm tra xem có file mẫu trong bundle không
    bundled_file = resource_path(os.path.join("module_3", file_name))
    if os.path.exists(bundled_file):
        try:
            import shutil
            shutil.copy2(bundled_file, target_file)
            return target_file
        except Exception:
            return bundled_file

    # 2. Nếu cả AppData và bundle đều chưa có, tự động tạo file mới để tránh lỗi không tìm thấy
    if auto_create:
        try:
            os.makedirs(os.path.dirname(target_file), exist_ok=True)
            with open(target_file, 'w', encoding='utf-8') as f:
                if reg_clean:
                    f.write(f"{reg_clean} = 0\n")
                else:
                    f.write("0\n")
            return target_file
        except Exception:
            pass

    return target_file



# ─────────────────────────────────────────────────────────────────────────────
# Bộ nạp ưu tiên mã nguồn ngoài ổ đĩa (External Code Hot-Patching)
# Khi chạy file đóng gói (.exe), cơ chế này phát hiện các file .py được sửa đổi
# bên ngoài ổ đĩa (ví dụ: _internal/ hoặc internal/) và nạp trực tiếp chúng thay
# vì sử dụng mã bytecode PYZ đóng băng bên trong file .exe.
# ─────────────────────────────────────────────────────────────────────────────
def _setup_external_code_override():
    if not getattr(sys, 'frozen', False):
        return

    import importlib.abc
    import importlib.machinery
    import importlib.util

    PROJECT_MODULES = {
        'module_1', 'module_2', 'module_3', 'module_4',
        'module_5', 'module_6', 'Administrator', 'app_logger', 'app_utils'
    }

    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    potential_dirs = [
        os.path.join(exe_dir, '_internal'),
        os.path.join(exe_dir, 'internal'),
        exe_dir,
    ]
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass and meipass not in potential_dirs:
        potential_dirs.append(meipass)

    valid_dirs = [os.path.abspath(d) for d in potential_dirs if os.path.isdir(d)]

    # Cập nhật sys.path
    for d in reversed(valid_dirs):
        if d not in sys.path:
            sys.path.insert(0, d)

    class ProjectDiskOverrideFinder(importlib.abc.MetaPathFinder):
        def __init__(self, search_dirs):
            self.search_dirs = search_dirs

        def find_spec(self, fullname, path=None, target=None):
            parts = fullname.split('.')
            if parts[0] not in PROJECT_MODULES:
                return None

            for search_dir in self.search_dirs:
                # 1. Module file: search_dir/module_3/main_core.py
                py_file = os.path.join(search_dir, *parts) + '.py'
                if os.path.isfile(py_file):
                    loader = importlib.machinery.SourceFileLoader(fullname, py_file)
                    return importlib.util.spec_from_file_location(fullname, py_file, loader=loader)

                # 2. Package file: search_dir/Administrator/__init__.py
                init_file = os.path.join(search_dir, *parts, '__init__.py')
                if os.path.isfile(init_file):
                    pkg_dir = os.path.join(search_dir, *parts)
                    loader = importlib.machinery.SourceFileLoader(fullname, init_file)
                    return importlib.util.spec_from_file_location(
                        fullname, init_file, loader=loader, submodule_search_locations=[pkg_dir]
                    )

                # 3. Namespace package: search_dir/module_3/
                pkg_dir = os.path.join(search_dir, *parts)
                if os.path.isdir(pkg_dir):
                    return importlib.util.spec_from_file_location(
                        fullname, None, submodule_search_locations=[pkg_dir]
                    )

            return None

    # Chèn vào đầu sys.meta_path để đứng TRƯỚC PyiFrozenImporter
    sys.meta_path.insert(0, ProjectDiskOverrideFinder(valid_dirs))

