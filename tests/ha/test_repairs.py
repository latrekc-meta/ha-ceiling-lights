"""The restart-required Repairs issue restarts only when the user submits it."""

from __future__ import annotations

from homeassistant.components.repairs import ConfirmRepairFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.ceiling_lights.const import DOMAIN
from custom_components.ceiling_lights.repairs import async_create_fix_flow
from tests.ha.common import setup_entry


async def test_deploy_raises_a_fixable_restart_issue(hass: HomeAssistant) -> None:
    await setup_entry(hass)

    await hass.services.async_call(DOMAIN, "raise_restart_issue", {}, blocking=True)

    issue = ir.async_get(hass).async_get_issue(DOMAIN, "restart_required")
    assert issue is not None
    assert issue.is_fixable is True


async def test_fix_flow_restarts_only_on_submit(hass: HomeAssistant) -> None:
    restarts = async_mock_service(hass, "homeassistant", "restart")
    flow = await async_create_fix_flow(hass, "restart_required", None)
    flow.hass = hass

    # Home Assistant seeds the first step with the issue ID; that is not a submit.
    result = await flow.async_step_init({"issue_id": "restart_required"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm_restart"
    assert restarts == []

    result = await flow.async_step_confirm_restart({})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(restarts) == 1


async def test_other_issues_never_restart(hass: HomeAssistant) -> None:
    for issue_id in ("channel_conflict_living", "wheel_missing_living"):
        flow = await async_create_fix_flow(hass, issue_id, None)
        assert type(flow) is ConfirmRepairFlow
