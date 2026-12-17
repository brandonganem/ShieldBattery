"""Fetch a Windows installer privately, with a bounded HTTPS download."""

from __future__ import annotations

import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


MAX_INSTALLER_SIZE = 512 * 1024 * 1024


def validate_url(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None:
        raise ValueError("installer URL must use HTTPS and contain no credentials")


class HttpsRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_installer(path: Path) -> None:
    if path.suffix.lower() != ".exe" or not path.is_file():
        raise ValueError(f"expected an existing .exe installer: {path}")
    with path.open("rb") as file:
        if file.read(2) != b"MZ":
            raise ValueError(f"missing Windows MZ header: {path}")


def download(url: str, path: Path) -> None:
    validate_url(url)
    opener = urllib.request.build_opener(HttpsRedirectHandler())
    with opener.open(url, timeout=60) as response, path.open("xb") as file:
        expected = response.headers.get("Content-Length")
        if expected and int(expected) > MAX_INSTALLER_SIZE:
            raise ValueError("installer exceeds size limit")
        size = 0
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_INSTALLER_SIZE:
                raise ValueError("installer exceeds size limit")
            file.write(chunk)
        if expected and size != int(expected):
            raise ValueError("incomplete installer download")
    validate_installer(path)
