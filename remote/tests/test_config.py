import json
import logging
import tempfile
import unittest
from pathlib import Path

from mijia_mcp_http.config import (
    DEFAULT_JWT_LEEWAY,
    DEFAULT_MAX_SESSIONS,
    DEFAULT_SESSION_IDLE,
    MijiaHttpConfig,
)
from mijia_mcp_http.gateway import create_gateway
from mijia_mcp_http.logging_utils import SafeLogFormatter
from mijia_mcp_http.private_state import create_private_json_once


def fixture():
    return {
        "issuer": "https://fixture.cloudflareaccess.com",
        "audience": "fixture-audience",
        "email": "user@fixture.invalid",
        "public_host": "mijia-mcp.fixture.invalid",
        "port": 3001,
        "mijia_socket": "/fixture/mijia/run/broker.sock",
    }


class ConfigTests(unittest.TestCase):
    def test_strict_config_loads_mijia_socket_and_session_defaults(self):
        config = MijiaHttpConfig.from_mapping(fixture())
        self.assertEqual(config.mijia_socket, Path("/fixture/mijia/run/broker.sock"))
        self.assertEqual(config.session_idle, DEFAULT_SESSION_IDLE)
        self.assertIsNone(config.session_lifetime)
        self.assertEqual(config.max_sessions, DEFAULT_MAX_SESSIONS)
        self.assertEqual(config.jwt_leeway, DEFAULT_JWT_LEEWAY)

    def test_session_and_jwt_lifetime_options_are_validated(self):
        configured = MijiaHttpConfig.from_mapping(fixture() | {
            "session_idle": 14_400, "session_lifetime": 86_400,
            "max_sessions": 8, "jwt_leeway": 30,
        })
        self.assertEqual(configured.session_idle, 14_400.0)
        self.assertEqual(configured.max_sessions, 8)
        for change in (
            {"session_idle": 0}, {"max_sessions": 0}, {"jwt_leeway": 301},
            {"unexpected": True},
            {"mijia_socket": "relative/socket"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                MijiaHttpConfig.from_mapping(fixture() | change)

    def test_config_must_be_private_and_not_symlinked(self):
        with tempfile.TemporaryDirectory(prefix="mijia-mcp-config-") as root:
            path = Path(root) / "config.json"
            path.write_text(json.dumps(fixture()), encoding="utf-8")
            path.chmod(0o600)
            self.assertEqual(MijiaHttpConfig.load(path).port, 3001)
            path.chmod(0o644)
            with self.assertRaises(PermissionError):
                MijiaHttpConfig.load(path)

    def test_create_gateway_accepts_defaults(self):
        class Verifier:
            async def verify(self, token):
                return None

        import contextlib

        @contextlib.asynccontextmanager
        async def session_factory():
            yield object()

        create_gateway(
            Verifier(), session_factory,
            allowed_hosts=("127.0.0.1:3001",), allowed_origins=(),
        )

    def test_logging_withholds_credentials(self):
        formatter = SafeLogFormatter()
        record = logging.LogRecord(
            "mijia_mcp_http.routing", logging.ERROR, __file__, 1,
            "%s backend request failed: %s", ("fixture-token", "private-detail"), None,
        )
        result = formatter.format(record)
        self.assertNotIn("fixture-token", result)
        self.assertNotIn("private-detail", result)

    def test_config_creation_is_exclusive_and_private(self):
        with tempfile.TemporaryDirectory(prefix="mijia-mcp-config-") as root:
            path = Path(root) / "config.json"
            create_private_json_once(path, fixture())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                create_private_json_once(path, fixture() | {"port": 3002})