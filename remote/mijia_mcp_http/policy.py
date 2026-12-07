"""Explicit remotely exposed Mi Home tool policy."""

import mcp.types as types

MIJIA_ALLOWED = frozenset({
    "ping", "get_home_overview", "list_homes", "list_devices", "get_device",
    "get_device_status", "get_device_capabilities", "get_consumable_items",
    "list_scenes", "refresh_devices", "control_by_intent", "control_device",
    "execute_scene", "set_brightness", "set_color_temperature", "set_cover_position",
    "set_fan_speed", "set_hvac_mode", "set_target_temperature", "turn_off_device",
    "turn_on_device",
})


def tools_for(
    mijia_tools: list[types.Tool],
) -> tuple[list[types.Tool], dict[str, tuple[str, str]]]:
    tools: list[types.Tool] = []
    routes: dict[str, tuple[str, str]] = {}
    for backend in mijia_tools:
        if backend.name not in MIJIA_ALLOWED:
            continue
        name = f"mijia_{backend.name}"
        if name in routes:
            raise ValueError("The backend advertised a duplicate tool.")
        tools.append(backend.model_copy(update={"name": name}))
        routes[name] = ("mijia", backend.name)
    return tools, routes