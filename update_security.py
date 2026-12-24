"""Verification of offline Poryadok client releases (no in-band trust bootstrap).

A local, administrator-distributed RSA public key authenticates a manifest that
binds the entire executable SHA-256, architecture and release version.
Windows uses CNG (available since Vista); Linux development uses OpenSSL CLI.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

PUBLIC_KEY_FILENAME = "update_public_key.pem"
MAX_EXE_BYTES = 50 * 1024 * 1024 - 16 * 1024  # reserve room for signed ZIP metadata
MAX_MANIFEST_BYTES = 8192
MAX_SIGNATURE_BYTES = 1024
MEMBERS = {"PoryadokClient.exe": MAX_EXE_BYTES, "manifest.json": MAX_MANIFEST_BYTES,
           "manifest.sig": MAX_SIGNATURE_BYTES}


def version_tuple(version: str) -> tuple:
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){1,3}", version):
        raise ValueError("Некорректная версия обновления")
    parts = tuple(map(int, version.split(".")))
    if max(parts) > 65535:
        raise ValueError("Некорректная версия обновления")
    return parts + (0,) * (4 - len(parts))


def check_pe(raw: bytes, arch: str) -> None:
    if arch not in ("x86", "x64") or not 1024 <= len(raw) <= MAX_EXE_BYTES or raw[:2] != b"MZ":
        raise ValueError("Ожидается исполняемый файл Windows допустимого размера")
    pe = struct.unpack_from("<I", raw, 0x3c)[0]
    if pe < 64 or pe + 26 > len(raw) or raw[pe:pe + 4] != b"PE\0\0":
        raise ValueError("Некорректный заголовок PE")
    machine, sections, _, _, _, optional_size, characteristics = struct.unpack_from("<HHIIIHH", raw, pe + 4)
    magic = struct.unpack_from("<H", raw, pe + 24)[0]
    expected = (0x14c, 0x10b) if arch == "x86" else (0x8664, 0x20b)
    if (machine, magic) != expected or not characteristics & 2 or characteristics & 0x2000:
        raise ValueError("Файл не является EXE указанной разрядности")
    if not 1 <= sections <= 96 or optional_size < (96 if arch == "x86" else 112) or pe + 24 + optional_size + 40 * sections > len(raw):
        raise ValueError("Некорректная структура PE")


def make_manifest(raw: bytes, arch: str, version: str, notes: str = "") -> bytes:
    check_pe(raw, arch)
    version_tuple(version)
    if not isinstance(notes, str) or len(notes) > 500:
        raise ValueError("Описание обновления превышает 500 символов")
    data = {"format": 1, "product": "PoryadokClient", "arch": arch, "version": version,
            "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw), "notes": notes}
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _verify_windows(key: bytes, manifest: bytes, signature: bytes) -> bool:
    """Use native Windows CryptoAPI/CNG to verify RSA PKCS#1 v1.5 SHA-256.

    CryptDecodeObjectEx(X509_PUBLIC_KEY_INFO), CryptImportPublicKeyInfoEx2,
    BCryptVerifySignature. The key is trusted locally, not from the package.
    """
    from ctypes import wintypes as w
    crypt = ctypes.WinDLL("crypt32.dll", use_last_error=True)
    bcrypt = ctypes.WinDLL("bcrypt.dll")
    ptr = ctypes.c_void_p
    dword_p = ctypes.POINTER(w.DWORD)
    der = base64.b64decode(b"".join(key.strip().splitlines()[1:-1]), validate=True)
    crypt.CryptDecodeObjectEx.argtypes = [w.DWORD, ptr, ptr, w.DWORD, w.DWORD, ptr, ptr, dword_p]
    crypt.CryptDecodeObjectEx.restype = w.BOOL
    crypt.CryptImportPublicKeyInfoEx2.argtypes = [w.DWORD, ptr, w.DWORD, ptr, ctypes.POINTER(ptr)]
    crypt.CryptImportPublicKeyInfoEx2.restype = w.BOOL
    bcrypt.BCryptGetProperty.argtypes = [ptr, w.LPCWSTR, ptr, w.ULONG, dword_p, w.ULONG]
    bcrypt.BCryptGetProperty.restype = w.LONG
    bcrypt.BCryptVerifySignature.argtypes = [ptr, ptr, ptr, w.ULONG, ptr, w.ULONG, w.ULONG]
    bcrypt.BCryptVerifySignature.restype = w.LONG
    bcrypt.BCryptDestroyKey.argtypes = [ptr]
    bcrypt.BCryptDestroyKey.restype = w.LONG
    data = ctypes.create_string_buffer(der)
    size = w.DWORD()
    if not crypt.CryptDecodeObjectEx(1, ptr(8), data, len(der), 0, None, None, ctypes.byref(size)):
        return False
    decoded = ctypes.create_string_buffer(size.value)
    if not crypt.CryptDecodeObjectEx(1, ptr(8), data, len(der), 0, None, decoded, ctypes.byref(size)):
        return False
    handle = ptr()
    if not crypt.CryptImportPublicKeyInfoEx2(1, decoded, 0, None, ctypes.byref(handle)):
        return False
    try:
        bits = w.DWORD()
        copied = w.DWORD()
        if bcrypt.BCryptGetProperty(handle, "KeyLength", ctypes.byref(bits), ctypes.sizeof(bits), ctypes.byref(copied), 0) != 0:
            return False
        if not 2048 <= bits.value <= 8192 or len(signature) != (bits.value + 7) // 8:
            return False
        class Padding(ctypes.Structure):
            _fields_ = [("pszAlgId", w.LPCWSTR)]
        padding = Padding("SHA256")
        digest = hashlib.sha256(manifest).digest()
        return bcrypt.BCryptVerifySignature(handle, ctypes.byref(padding), ctypes.create_string_buffer(digest),
                                            len(digest), ctypes.create_string_buffer(signature), len(signature), 2) == 0
    finally:
        bcrypt.BCryptDestroyKey(handle)


def _verify_openssl(key: bytes, manifest: bytes, signature: bytes) -> bool:
    # Non-Windows development/server fallback. Never execute the downloaded file.
    with tempfile.TemporaryDirectory() as tmp:
        pub, sig = (os.path.join(tmp, name) for name in ("public.pem", "signature.bin"))
        for path, data in ((pub, key), (sig, signature)):
            with open(path, "wb") as out:
                out.write(data)
        details = subprocess.run(["openssl", "rsa", "-pubin", "-in", pub, "-text", "-noout"],
                                 capture_output=True, timeout=5, check=False)
        match = re.search(rb"Public-Key: \(([0-9]+) bit\)", details.stdout)
        if details.returncode or not match or not 2048 <= int(match.group(1)) <= 8192:
            return False
        result = subprocess.run(["openssl", "dgst", "-sha256", "-verify", pub, "-signature", sig,
                                 "-sigopt", "rsa_padding_mode:pkcs1"], input=manifest, capture_output=True,
                                timeout=5, check=False)
        return result.returncode == 0


def verify_signature(public_key_path: str, manifest: bytes, signature: bytes) -> None:
    if not 0 < len(manifest) <= MAX_MANIFEST_BYTES or not 256 <= len(signature) <= MAX_SIGNATURE_BYTES:
        raise ValueError("Некорректный подписанный манифест")
    try:
        with open(public_key_path, "rb") as src:
            key = src.read(8193).strip()
    except OSError as exc:
        raise ValueError("Обновления отключены: установите доверенный update_public_key.pem локально") from exc
    if len(key) > 8192 or not key.startswith(b"-----BEGIN PUBLIC KEY-----\n") and not key.startswith(b"-----BEGIN PUBLIC KEY-----\r\n") or not key.endswith(b"-----END PUBLIC KEY-----"):
        raise ValueError("Некорректный локальный открытый ключ обновлений")
    try:
        valid = (_verify_windows if sys.platform == "win32" else _verify_openssl)(key, manifest, signature)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Проверка подписи обновления недоступна") from exc
    if not valid:
        raise ValueError("Подпись обновления недействительна или издатель не доверен")


def verify_manifest(manifest: bytes, signature: bytes, public_key_path: str, arch: str) -> dict:
    verify_signature(public_key_path, manifest, signature)
    try:
        data = json.loads(manifest.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Некорректный манифест обновления") from exc
    if not isinstance(data, dict) or set(data) != {"format", "product", "arch", "version", "sha256", "size", "notes"}:
        raise ValueError("Некорректные поля манифеста обновления")
    if type(data["format"]) is not int or data["format"] != 1 or data["product"] != "PoryadokClient" or data["arch"] != arch or arch not in ("x86", "x64"):
        raise ValueError("Манифест предназначен для другого продукта или разрядности")
    version_tuple(data["version"])
    if not isinstance(data["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"]) or type(data["size"]) is not int or not 1024 <= data["size"] <= MAX_EXE_BYTES or not isinstance(data["notes"], str) or len(data["notes"]) > 500:
        raise ValueError("Некорректные поля манифеста обновления")
    return data


def verify_payload(raw: bytes, data: dict) -> None:
    if len(raw) != data["size"] or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), data["sha256"]):
        raise ValueError("Контрольная сумма SHA-256 или размер обновления не совпали с подписанным манифестом")
    check_pe(raw, data["arch"])


def signed_fields(manifest: bytes, signature: bytes) -> dict:
    return {"signed_manifest": base64.b64encode(manifest).decode("ascii"),
            "signature": base64.b64encode(signature).decode("ascii")}


def verify_info(info: dict, public_key_path: str, arch: str) -> dict:
    try:
        manifest = info["signed_manifest"]
        sig = info["signature"]
        if not isinstance(manifest, str) or not isinstance(sig, str) or len(manifest) > 2 * MAX_MANIFEST_BYTES or len(sig) > 2 * MAX_SIGNATURE_BYTES:
            raise ValueError("Некорректный подписанный манифест")
        data = verify_manifest(base64.b64decode(manifest, validate=True), base64.b64decode(sig, validate=True), public_key_path, arch)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Недоверенные сведения об обновлении: " + str(exc)) from exc
    if any(info.get(k) != data[k] for k in ("version", "sha256", "size")):
        raise ValueError("Сведения сервера не совпадают с подписанным манифестом")
    return data


def unpack_release(package: bytes, public_key_path: str, arch: str, version: str) -> tuple:
    if len(package) > 50 * 1024 * 1024:
        raise ValueError("Пакет обновления превышает лимит 50 МБ")
    try:
        with zipfile.ZipFile(io.BytesIO(package)) as zf:
            entries = zf.infolist()
            if len(entries) != len(MEMBERS) or {e.filename for e in entries} != set(MEMBERS):
                raise ValueError("Пакет должен содержать только EXE, manifest.json и manifest.sig")
            if any(e.file_size > MEMBERS[e.filename] or e.flag_bits & 1 for e in entries):
                raise ValueError("Недопустимый размер или шифрование файла в пакете обновления")
            manifest, sig = zf.read("manifest.json"), zf.read("manifest.sig")
            data = verify_manifest(manifest, sig, public_key_path, arch)
            if version_tuple(data["version"]) != version_tuple(version):
                raise ValueError("Версия не совпадает с подписанным манифестом")
            raw = zf.read("PoryadokClient.exe")
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError("Ожидается корректный подписанный ZIP обновления") from exc
    verify_payload(raw, data)
    return raw, data, signed_fields(manifest, sig)


def replace_executable(path: str, verified_payload: bytes, launch) -> None:
    """Install already-verified bytes, preserving prior EXE if replacement/launch fails.

    Launch returning is not a health check, so retain `.old` for manual rollback.
    Caller must not pass bytes that have not completed verify_payload.
    """
    new_path = path + ".new"
    old_path = path + ".old"
    try:
        with open(new_path, "wb") as out:
            out.write(verified_payload)
            out.flush()
            os.fsync(out.fileno())
        os.replace(path, old_path)
        try:
            os.replace(new_path, path)
            launch(path)
        except Exception:
            os.replace(old_path, path)
            raise
    finally:
        try:
            os.remove(new_path)
        except FileNotFoundError:
            pass
