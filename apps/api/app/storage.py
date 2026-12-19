"""The private bucket that holds the files. Only the API and worker hold the key to it.

The browser gets links that work for one file and stop working by themselves.
"""

import logging
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

import httpx

from app.reading.prepare import EXTENSIONS, MAX_BYTES

log = logging.getLogger("spendpilot.storage")

BUCKET = "receipts"
VIEW_SECONDS = 300


class StorageError(Exception):
    """Storage could not be reached or refused us. Safe to log."""


class FileMissing(StorageError):
    """Nothing was uploaded at that place."""


class Storage:
    def __init__(self, supabase_url: str, secret_key: str, link_base: str | None = None) -> None:
        self._base = f"{supabase_url.rstrip('/')}/storage/v1"
        # Links handed to the browser start here. The API itself always talks to _base.
        self._links = link_base.rstrip("/") if link_base else self._base
        self._client = httpx.Client(
            base_url=self._base,
            headers={"apikey": secret_key, "Authorization": f"Bearer {secret_key}"},
            timeout=30,
        )

    def close(self) -> None:
        self._client.close()

    def upload_link(self, path: str) -> str:
        """A link the browser can send one file to. Supabase ends it after two hours."""
        body = self._json("POST", f"/object/upload/sign/{BUCKET}/{quote(path)}", {})
        return f"{self._links}{body['url']}"

    def view_links(self, paths: Sequence[str]) -> list[str]:
        """Links that show files for five minutes, in the same order."""
        body = self._json(
            "POST", f"/object/sign/{BUCKET}", {"expiresIn": VIEW_SECONDS, "paths": list(paths)}
        )
        links = {item["path"]: item.get("signedURL") for item in body}
        if not all(links.get(path) for path in paths):
            raise FileMissing("a file to show is missing")
        return [f"{self._links}{links[path]}" for path in paths]

    def download(self, path: str) -> bytes:
        """The file's content. Stops reading once it is over the size limit."""
        try:
            with self._client.stream("GET", f"/object/{BUCKET}/{quote(path)}") as response:
                if response.status_code in (400, 404):
                    raise FileMissing("no such file")
                self._check(response)
                content = bytearray()
                for chunk in response.iter_bytes():
                    content += chunk
                    if len(content) > MAX_BYTES:
                        break
                return bytes(content)
        except httpx.HTTPError as error:
            raise StorageError(type(error).__name__) from None

    def save(self, path: str, content: bytes, content_type: str) -> None:
        """Safe to repeat: a second save replaces the first."""
        self._send(
            "POST",
            f"/object/{BUCKET}/{quote(path)}",
            content=content,
            headers={"Content-Type": content_type, "x-upsert": "true"},
        )

    def delete(self, paths: Sequence[str]) -> None:
        """Remove files nobody will use. Failing to is untidy, not an error for the person."""
        try:
            self._send("DELETE", f"/object/{BUCKET}", json={"prefixes": list(paths)})
        except StorageError as error:
            log.warning("Could not delete an unused file: %s", error)

    def make_bucket(self) -> str:
        """Create the private bucket, or put its limits back if it exists."""
        limits = {
            "public": False,
            "file_size_limit": MAX_BYTES,
            "allowed_mime_types": list(EXTENSIONS),
        }
        exists = any(bucket["id"] == BUCKET for bucket in self._json("GET", "/bucket", None))
        if exists:
            self._json("PUT", f"/bucket/{BUCKET}", {"id": BUCKET, "name": BUCKET, **limits})
            return "checked"
        self._json("POST", "/bucket", {"id": BUCKET, "name": BUCKET, **limits})
        return "created"

    def bucket_is_private(self) -> bool:
        body = self._json("GET", f"/bucket/{BUCKET}", None)
        return body.get("public") is False

    def _json(self, method: str, path: str, body: Any) -> Any:  # noqa: ANN401
        return self._send(method, path, json=body).json()

    def _send(self, method: str, path: str, **options: Any) -> httpx.Response:  # noqa: ANN401
        try:
            response = self._client.request(method, path, **options)
        except httpx.HTTPError as error:
            raise StorageError(type(error).__name__) from None
        self._check(response)
        return response

    @staticmethod
    def _check(response: httpx.Response) -> None:
        if response.status_code >= 400:
            raise StorageError(f"storage answered {response.status_code}")
