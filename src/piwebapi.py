from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import requests
import urllib3

from src.models import PIWriteResult


def _auth(username: str, password: str):
    if username or password:
        return (username, password)
    return None


@dataclass(slots=True)
class PIWebAPIClient:
    base_url: str
    verify_ssl: bool = False
    timeout_seconds: int = 30
    username: str = ""
    password: str = ""
    pi_server: str = ""
    point_path_template: str = r"\\{pi_server}\{point_name}"

    def _session(self) -> requests.Session:
        if not self.verify_ssl:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        s = requests.Session()
        s.headers.update({"Content-Type": "application/json", "Accept": "application/json"})
        auth = _auth(self.username, self.password)
        if auth:
            s.auth = auth
        return s

    def resolve_point_webid(self, point_name: str) -> str:
        path = self.point_path_template.format(pi_server=self.pi_server, point_name=point_name)
        url = f"{self.base_url.rstrip('/')}/points"
        params = {"path": path}
        with self._session() as s:
            resp = s.get(url, params=params, timeout=self.timeout_seconds, verify=self.verify_ssl)
            resp.raise_for_status()
            data = resp.json()
            webid = data.get("WebId")
            if not webid:
                raise ValueError(f"PI Web API did not return WebId for {point_name}")
            return webid

    def write_value(self, webid: str, value: Any, timestamp: str | None = None, units: str | None = None) -> PIWriteResult:
        url = f"{self.base_url.rstrip('/')}/streams/{webid}/value"
        body: dict[str, Any] = {
            "Value": value,
            "Timestamp": timestamp or datetime.now(timezone.utc).isoformat(),
            "Good": True,
        }
        if units:
            body["UnitsAbbreviation"] = units

        with self._session() as s:
            resp = s.post(url, json=body, timeout=self.timeout_seconds, verify=self.verify_ssl)
            if 200 <= resp.status_code < 300:
                return PIWriteResult(tag=webid, success=True, message="written")
            return PIWriteResult(tag=webid, success=False, message=f"{resp.status_code}: {resp.text[:500]}")

    def write_point(self, point_name: str, value: Any, timestamp: str | None = None) -> PIWriteResult:
        webid = self.resolve_point_webid(point_name)
        result = self.write_value(webid, value=value, timestamp=timestamp)
        result.tag = point_name
        return result
