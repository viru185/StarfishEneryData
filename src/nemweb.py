from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import requests
import urllib3
from loguru import logger

ZIP_RE = re.compile(r'href=["\']([^"\']+\.zip)["\']', re.IGNORECASE)


@dataclass(slots=True)
class DownloadedFile:
    filename: str
    url: str
    local_path: Path


def list_zip_files(session: requests.Session, base_url: str, timeout: int = 30, verify_ssl: bool = True) -> list[str]:
    if not verify_ssl:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    resp = session.get(base_url, timeout=timeout, verify=verify_ssl)
    resp.raise_for_status()
    hrefs = ZIP_RE.findall(resp.text)
    filenames = []
    for href in hrefs:
        name = href.split("/")[-1]
        if name.lower().endswith(".zip"):
            filenames.append(name)
    # preserve directory listing order, dedupe
    seen = set()
    ordered = []
    for name in filenames:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def pick_latest_file(filenames: list[str], already_processed: set[str] | None = None) -> str | None:
    already_processed = already_processed or set()
    candidates = [x for x in filenames if x not in already_processed]
    if not candidates:
        return None
    # filenames are chronological in the form PUBLIC_DISPATCHIS_<YYYYMMDDHHmm>_<UID>.zip
    return sorted(candidates)[-1]


def download_file(
    session: requests.Session,
    base_url: str,
    filename: str,
    download_dir: Path,
    timeout: int = 60,
    verify_ssl: bool = True,
) -> DownloadedFile:
    download_dir.mkdir(parents=True, exist_ok=True)
    url = urljoin(base_url if base_url.endswith("/") else base_url + "/", filename)
    local_path = download_dir / filename
    logger.info("Downloading {} -> {}", url, local_path)
    if not verify_ssl:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    with session.get(url, stream=True, timeout=timeout, verify=verify_ssl) as resp:
        resp.raise_for_status()
        with local_path.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=1024 * 128):
                if chunk:
                    fh.write(chunk)
    return DownloadedFile(filename=filename, url=url, local_path=local_path)


def build_session(username: str = "", password: str = "") -> requests.Session:
    session = requests.Session()
    if username and password:
        session.auth = (username, password)
    session.headers.update({"User-Agent": "wf-pi-pipeline/0.1.0"})
    return session
