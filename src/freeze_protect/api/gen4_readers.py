"""Authentication for the isolated Gen4 observation endpoint."""

import hashlib
import hmac
import json
import os
import re
import stat
from collections.abc import Callable
from pathlib import Path

from fastapi import HTTPException, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

OBSERVATION_PATH = "/api/v1/display/observation"

_INVENTORY_LIMIT = 16384
_TOKEN = re.compile(r"g4r_[0-9a-f]{64}")
_REQUEST_ID = re.compile(r"[0-9a-f]{16}")
_HEADERS = {
    "host",
    "connection",
    "accept",
    "accept-encoding",
    "user-agent",
    "cache-control",
    "x-gen4-token",
    "x-gen4-request",
}


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate inventory key")
        result[key] = value
    return result


def _open_local(path: str, flags: int) -> int:
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _matches_inventory(path: Path, candidate: str, reserved: tuple[str, ...]) -> bool:
    try:
        with open(path, "rb", opener=_open_local) as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return False
            data = source.read(_INVENTORY_LIMIT + 1)
        if len(data) > _INVENTORY_LIMIT:
            return False
        inventory = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (OSError, ValueError, RecursionError):
        return False
    if (
        not isinstance(inventory, dict)
        or inventory.keys() != {"version", "readers"}
        or type(inventory["version"]) is not int
        or inventory["version"] != 1
        or not isinstance(inventory["readers"], list)
    ):
        return False
    ids: set[str] = set()
    digests: set[str] = set()
    matched = False
    for reader in inventory["readers"]:
        if not isinstance(reader, dict) or reader.keys() != {"id", "sha256", "scopes"}:
            return False
        reader_id, digest = reader["id"], reader["sha256"]
        if (
            reader["scopes"] != ["status"]
            or not isinstance(reader_id, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", reader_id)
            or reader_id in ids
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or digest in digests
            or any(hmac.compare_digest(digest, other) for other in reserved)
        ):
            return False
        ids.add(reader_id)
        digests.add(digest)
        matched |= hmac.compare_digest(candidate, digest)
    return matched


def build_gen4_guard(
    path: Path | None, *other_tokens: str | None
) -> Callable[[Request], str]:
    reserved = tuple(hashlib.sha256(t.encode()).hexdigest() for t in other_tokens if t)

    def require_reader(request: Request) -> str:
        headers = request.headers
        tokens = headers.getlist("x-gen4-token")
        ids = headers.getlist("x-gen4-request")
        if (
            path is None
            or request.scope.get("http_version") != "1.0"
            or request.scope["query_string"]
            or len(headers) != len(set(headers))
            or any(name not in _HEADERS for name in headers)
            or headers.getlist("cache-control") != ["no-store"]
            or len(tokens) != 1
            or not _TOKEN.fullmatch(tokens[0])
            or len(ids) != 1
            or not _REQUEST_ID.fullmatch(ids[0])
            or not _matches_inventory(
                path, hashlib.sha256(tokens[0].encode()).hexdigest(), reserved
            )
        ):
            raise HTTPException(
                401, "Gen4 reader required", headers={"Cache-Control": "no-store"}
            )
        return ids[0]

    return require_reader


class Gen4ReaderBoundary:
    """Keep requests carrying Gen4 identity away from all legacy handlers."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] != OBSERVATION_PATH:
            for name, value in scope.get("headers", ()):
                key = name.lower()
                if key in (b"x-gen4-token", b"x-gen4-request") or (
                    key in (b"x-admin-token", b"x-display-token", b"x-weather-settings-token",
                            b"authorization")
                    and _TOKEN.fullmatch(value.decode("latin-1").split(" ")[-1])
                ):
                    response = JSONResponse(
                        {"detail": "Gen4 route required"}, status_code=401,
                        headers={"Cache-Control": "no-store"},
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)
