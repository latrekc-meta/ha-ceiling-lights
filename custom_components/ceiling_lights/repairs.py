"""Delegate the user-confirmed restart Repairs flow to ha-deploy-kit."""

from __future__ import annotations

from typing import Any

from ha_deploy_kit.ha import async_create_restart_fix_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None = None
) -> RepairsFlow | None:
    """Opening the issue shows a form; submitting it confirms the restart."""
    return async_create_restart_fix_flow(hass, issue_id, data)
