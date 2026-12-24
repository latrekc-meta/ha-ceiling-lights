"""Ceiling Lights: room colour profiles for IKEA BILRESA scroll wheels."""

from __future__ import annotations

from ha_deploy_kit.ha import async_clear_restart_issue, async_register_restart_service
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, STORAGE_VERSION
from .runtime import CeilingLightsRuntime, storage_key

PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SELECT]

type CeilingLightsConfigEntry = ConfigEntry[CeilingLightsRuntime]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_register_restart_service(hass, DOMAIN, fixable=True)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: CeilingLightsConfigEntry) -> bool:
    runtime = CeilingLightsRuntime(hass, entry)
    await runtime.async_setup()
    entry.runtime_data = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    runtime.async_start()
    async_clear_restart_issue(hass, DOMAIN)
    return True


async def _async_entry_updated(hass: HomeAssistant, entry: CeilingLightsConfigEntry) -> None:
    """A room profile was added, changed or deleted.

    A deleted room first ends its effect (restoring the bulbs) and drops its
    stored state; then the entry reloads and every room resumes from storage.
    """
    await entry.runtime_data.async_release_removed()
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: CeilingLightsConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: CeilingLightsConfigEntry) -> None:
    for subentry_id in entry.subentries:
        await Store(hass, STORAGE_VERSION, storage_key(subentry_id)).async_remove()
