"""Strict, private configuration for the remote Mi Home HTTP MCP server."""

import math
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .private_state import open_private_json

DEFAULT_SESSION_IDLE = 28_800.0  # 8 hours without in-flight HTTP
DEFAULT_MAX_SESSIONS = 12
DEFAULT_JWT_LEEWAY = 60.0


@dataclass(frozen=True)
class MijiaHttpConfig:
    issuer: str
    audience: str
    email: str
    public_host: str
    port: int
    mijia_socket: Path
    session_idle: float
    session_lifetime: float | None
    max_sessions: int
    jwt_leeway: float

    @classmethod
    def load(cls, path: Path) -> "MijiaHttpConfig":
        if not path.is_absolute():
            raise ValueError("The configuration path must be absolute.")
        with open_private_json(path, maximum=16384) as (value, _fd, _directory):
            return cls.from_mapping(value)

    @classmethod
    def from_mapping(cls, value: dict) -> "MijiaHttpConfig":
        required = {
            "issuer", "audience", "email", "public_host", "port", "mijia_socket",
        }
        optional = {
            "session_idle", "session_lifetime", "max_sessions", "jwt_leeway",
        }
        if not isinstance(value, dict) or not required.issubset(value) or set(value) - required - optional:
            raise ValueError("The configuration has missing or unexpected fields.")

        def nonempty(name: str, maximum: int = 1024) -> str:
            text = value[name]
            if (
                not isinstance(text, str) or not text or len(text) > maximum
                or text != text.strip() or any(ord(char) < 32 or ord(char) == 127 for char in text)
            ):
                raise ValueError(f"{name} must be a non-empty configuration string.")
            return text

        def directory(name: str) -> Path:
            result = Path(nonempty(name))
            if not result.is_absolute() or ".." in result.parts or result == Path(result.anchor):
                raise ValueError(f"{name} must be an absolute non-root path without parent traversal.")
            return result

        issuer = nonempty("issuer", 255)
        parsed_issuer = urlsplit(issuer)
        if (
            parsed_issuer.scheme != "https" or not parsed_issuer.hostname
            or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.cloudflareaccess\.com",
                parsed_issuer.hostname,
            )
            or parsed_issuer.netloc != parsed_issuer.hostname
            or parsed_issuer.path not in ("", "/") or parsed_issuer.query or parsed_issuer.fragment
        ):
            raise ValueError("issuer must be a Cloudflare Access team origin.")
        audience = nonempty("audience", 256)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", audience):
            raise ValueError("audience must be a Cloudflare Access application audience.")
        email = nonempty("email", 254)
        if email != email.lower() or not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
            raise ValueError("email must be the lower-case authorized email address.")
        public_host = nonempty("public_host", 253)
        if (
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", public_host)
            or "." not in public_host or ".." in public_host
        ):
            raise ValueError("public_host must be a lower-case public DNS hostname.")
        port = value["port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be a valid TCP port.")

        def positive_duration(name: str, raw, *, allow_none: bool = False) -> float | None:
            if raw is None:
                if allow_none:
                    return None
                raise ValueError(f"{name} must be a positive duration in seconds.")
            if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw <= 0:
                raise ValueError(f"{name} must be a positive duration in seconds.")
            return float(raw)

        session_idle = positive_duration(
            "session_idle", value.get("session_idle", DEFAULT_SESSION_IDLE),
        )
        session_lifetime = positive_duration(
            "session_lifetime", value["session_lifetime"] if "session_lifetime" in value else None,
            allow_none=True,
        )
        max_sessions = value.get("max_sessions", DEFAULT_MAX_SESSIONS)
        if isinstance(max_sessions, bool) or not isinstance(max_sessions, int) or max_sessions < 1:
            raise ValueError("max_sessions must be a positive integer.")
        jwt_leeway = value.get("jwt_leeway", DEFAULT_JWT_LEEWAY)
        if (
            isinstance(jwt_leeway, bool) or not isinstance(jwt_leeway, (int, float))
            or not math.isfinite(jwt_leeway) or jwt_leeway < 0 or jwt_leeway > 300
        ):
            raise ValueError("jwt_leeway must be a non-negative duration of at most 300 seconds.")

        return cls(
            issuer=issuer.rstrip("/"), audience=audience, email=email, public_host=public_host,
            port=port, mijia_socket=directory("mijia_socket"),
            session_idle=session_idle, session_lifetime=session_lifetime,
            max_sessions=max_sessions, jwt_leeway=float(jwt_leeway),
        )