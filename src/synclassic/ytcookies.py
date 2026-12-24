"""Cookies from the browser chosen for YouTube sign-in, ready for yt-dlp.

yt-dlp reads the Chromium-family browsers and Safari itself, but not Helium: it is Chromium-based
with a cookie folder and a keychain key of its own ("Helium Storage Key"), so those cookies are
deciphered here and handed to yt-dlp as a cookie file.
"""

from __future__ import annotations

import hashlib
import pathlib
import shutil
import sqlite3
import subprocess
import tempfile

HELIUM_DIR = pathlib.Path.home() / "Library" / "Application Support" / "net.imput.helium"
HELIUM_KEYCHAIN_ITEM = "Helium Storage Key"
_WINDOWS_EPOCH_OFFSET = 11644473600  # seconds between 1601-01-01 (Chrome's clock) and 1970-01-01


class CookiesUnavailable(RuntimeError):
    """The chosen browser's cookies can't be read (not installed, never opened, key not allowed)."""


def cookie_options(browser: str, folder: pathlib.Path) -> dict:
    """yt-dlp options for the chosen browser: its own reader for most, a cookie file for Helium.
    `folder` is where that file goes and must outlive the yt-dlp run; an empty dict means no cookies.
    Raises CookiesUnavailable for a Helium that can't be read."""
    if not browser:
        return {}
    if browser == "helium":
        path = folder / "helium-cookies.txt"
        write_netscape(helium_cookies(), path)
        return {"cookiefile": str(path)}
    return {"cookiesfrombrowser": (browser,)}


def helium_cookies(directory: pathlib.Path | None = None) -> list[tuple]:
    """Helium's cookies as (host, name, value, path, expires_utc, secure, http_only)."""
    home = directory or HELIUM_DIR
    databases = sorted(home.glob("*/Cookies"), key=lambda path: path.stat().st_mtime)
    if not databases:
        raise CookiesUnavailable(f"Helium's cookies weren't found in {home}")
    password = _keychain_password(HELIUM_KEYCHAIN_ITEM)
    with tempfile.TemporaryDirectory(prefix="synclassic-") as tmp:  # Helium may have the file open
        copy = pathlib.Path(tmp) / "Cookies"
        shutil.copy(databases[-1], copy)
        try:
            connection = sqlite3.connect(copy)
            meta = int(connection.execute("SELECT value FROM meta WHERE key = 'version'").fetchone()[0])
            rows = connection.execute(
                "SELECT host_key, name, value, encrypted_value, path, expires_utc, is_secure, is_httponly "
                "FROM cookies").fetchall()
            connection.close()
        except sqlite3.Error as error:
            raise CookiesUnavailable(f"Couldn't read Helium's cookies: {error}") from error
    key = _derive_key(password)
    cookies = []
    for host, name, value, encrypted, path, expires, secure, http_only in rows:
        if encrypted:
            value = _decrypt(encrypted, key, meta)
            if value is None:
                continue  # a cookie this key can't open: leave it out
        if value:
            cookies.append((host, name, value, path or "/", expires or 0, bool(secure), bool(http_only)))
    return cookies


def _keychain_password(item: str) -> str:
    try:
        result = subprocess.run(["security", "find-generic-password", "-w", "-s", item],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as error:
        raise CookiesUnavailable(f"Couldn't read {item} from the keychain: {error}") from error
    if result.returncode != 0 or not result.stdout.strip():
        raise CookiesUnavailable(f"Couldn't read {item} from the keychain (allow access when macOS asks)")
    return result.stdout.strip()


def _derive_key(password: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha1", password.encode(), b"saltysalt", 1003, 16)  # Chromium's way on macOS


def _decrypt(encrypted: bytes, key: bytes, meta_version: int) -> str | None:
    from yt_dlp.aes import aes_cbc_decrypt_bytes, unpad_pkcs7

    if encrypted[:3] != b"v10":  # old unencrypted data
        return encrypted.decode("utf-8", "ignore")
    try:
        plain = unpad_pkcs7(aes_cbc_decrypt_bytes(encrypted[3:], key, b" " * 16))
    except Exception:
        return None
    if meta_version >= 24:  # newer Chromium puts a SHA-256 of the host in front of the value
        plain = plain[32:]
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError:
        return None


def write_netscape(cookies: list[tuple], path: pathlib.Path) -> None:
    """Write cookies in the Netscape format yt-dlp reads (as a cookie file only it can reach)."""
    lines = ["# Netscape HTTP Cookie File", "# Written for Synclassic's YouTube sign-in; safe to delete."]
    for host, name, value, cookie_path, expires, secure, http_only in cookies:
        if not value:
            continue
        written = expires / 1_000_000 - _WINDOWS_EPOCH_OFFSET if expires else 0
        lines.append("\t".join([
            ("#HttpOnly_" if http_only else "") + host, "TRUE" if host.startswith(".") else "FALSE",
            cookie_path, "TRUE" if secure else "FALSE", str(max(int(written), 0)), name, value,
        ]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
