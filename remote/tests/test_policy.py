import unittest

import mcp.types as types

from mijia_mcp_http.policy import MIJIA_ALLOWED, tools_for


def object_schema():
    return {
        "type": "object", "properties": {}, "required": [],
        "additionalProperties": False,
    }


class PolicyTests(unittest.TestCase):
    def test_remote_whitelist_excludes_login_and_admin_tools(self):
        backends = [
            types.Tool(name="ping", inputSchema=object_schema()),
            types.Tool(name="prepare_login", inputSchema=object_schema()),
            types.Tool(name="clear_saved_login", inputSchema=object_schema()),
            types.Tool(name="get_service_status", inputSchema=object_schema()),
            types.Tool(name="turn_on_device", inputSchema=object_schema()),
        ]
        tools, routes = tools_for(backends)
        names = {tool.name for tool in tools}
        self.assertIn("mijia_ping", names)
        self.assertIn("mijia_turn_on_device", names)
        self.assertNotIn("mijia_prepare_login", names)
        self.assertNotIn("mijia_clear_saved_login", names)
        self.assertNotIn("mijia_get_service_status", names)
        self.assertEqual(routes["mijia_ping"], ("mijia", "ping"))

    def test_allowed_set_matches_device_tools(self):
        self.assertIn("control_device", MIJIA_ALLOWED)
        self.assertNotIn("prepare_login", MIJIA_ALLOWED)