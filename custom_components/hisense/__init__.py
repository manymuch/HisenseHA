import asyncio
import logging

import aiohttp
from homeassistant import config_entries, core
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .aihome import AIHomeAccount
from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN, ROOM_CONTROLLER_TYPE
from .coordinator import HisenseDataUpdateCoordinator
from .profiles import AC, CLIMATE_TYPES, HEAT_PUMP, UNKNOWN
from .pyhisenseapi import DEVICE_CLIENTS, HiSenseLogin, HiSenseRoomController

_LOGGER = logging.getLogger(__name__)
PLATFORMS = (
    "climate",
    "switch",
    "button",
    "number",
    "sensor",
    "binary_sensor",
    "select",
    "water_heater",
    "media_player",
    "remote",
)
_ACCOUNTS = f"{DOMAIN}_accounts"


async def _async_restore_room_controller_names(
    hass: core.HomeAssistant,
    entry: config_entries.ConfigEntry,
    pending: dict[str, HiSenseRoomController],
) -> None:
    """Backfill old nicknames without delaying entry setup."""
    homes = {
        client.home_id: client
        for client in pending.values()
        if client.access_token and client.customer_id
    }
    devices_by_home = {}
    for home_id, client in homes.items():
        try:
            async with asyncio.timeout(5):
                discovered = await HiSenseLogin(client.session).get_all_devices(
                    client.access_token, home_id, client.refresh_token, client.customer_id
                )
        except (aiohttp.ClientError, TimeoutError, ValueError):
            continue
        if discovered:
            devices_by_home[home_id] = discovered

    if not devices_by_home:
        return

    registry = dr.async_get(hass)
    devices = entry.data["devices"]
    updated_devices = []
    for device in devices:
        device_id = device["device_id"]
        if device_id in pending and "nickname" not in device:
            cloud_device_id = device.get("cloud_device_id") or device_id
            info = devices_by_home.get(device.get("home_id"), {}).get(cloud_device_id, {})
            if "nickname" in info:
                device = {
                    **device,
                    "nickname": info["nickname"],
                    "device_name": info["device_name"],
                    "label": info["label"],
                }
                if nickname := info["nickname"]:
                    pending[device_id].device_name = nickname
                    if registered := registry.async_get_device(identifiers={(DOMAIN, device_id)}):
                        registry.async_update_device(registered.id, name=nickname)
        updated_devices.append(device)

    if updated_devices != devices:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "devices": updated_devices}
        )


def _account_for_entry(hass, entry):
    """Share sign-in across devices and homes, including legacy token-only entries."""
    info = entry.data["devices"][0]
    key = str(info.get("customer_id") or entry.entry_id)
    accounts = hass.data.setdefault(_ACCOUNTS, {})
    username = entry.data.get(CONF_USERNAME, "")
    password = entry.data.get(CONF_PASSWORD, "")
    if not username or not password:
        entry.async_start_reauth(hass)
    if key not in accounts:
        accounts[key] = AIHomeAccount(
            async_get_clientsession(hass),
            username,
            password,
            info.get("access_token"),
            info.get("refresh_token"),
            info.get("customer_id"),
        )
    account = accounts[key]
    if username and password and (account.rejected or not account.password):
        account.username, account.password = username, password
        account.access_token = info.get("access_token")
        account.refresh_token = info.get("refresh_token")
        account.rejected = False

    def save_tokens(access_token, refresh_token, customer_id):
        devices = [
            {
                **device,
                "access_token": access_token,
                "refresh_token": refresh_token,
                "customer_id": customer_id,
            }
            for device in entry.data["devices"]
        ]
        hass.config_entries.async_update_entry(entry, data={**entry.data, "devices": devices})

    def unsubscribe():
        account.listeners.discard(save_tokens)
        if not account.listeners:
            accounts.pop(key, None)

    account.listeners.add(save_tokens)
    entry.async_on_unload(unsubscribe)
    return account


def _friendly_name(info, device_type):
    name = info.get("device_name")
    kind = info.get("device_type_name")
    if device_type == ROOM_CONTROLLER_TYPE:
        return name or ROOM_CONTROLLER_TYPE
    if device_type in (HEAT_PUMP, UNKNOWN):
        return info.get("label") or name or kind or device_type
    if kind and name and name != kind:
        return f"{kind}_{name}"
    return kind or name or info["device_id"]


async def async_setup_entry(hass: core.HomeAssistant, entry: config_entries.ConfigEntry):
    # Token rotation and per-device limit changes also update the entry.
    # Only a change to the options requires rebuilding the entities.
    current_options = entry.options

    async def reload_options(hass, updated):
        if current_options != updated.options:
            await hass.config_entries.async_reload(updated.entry_id)

    entry.async_on_unload(entry.add_update_listener(reload_options))
    if entry.data.get("region") == "EU":
        from .eu import setup_entry

        return await setup_entry(hass, entry)

    account = _account_for_entry(hass, entry)
    coordinators = {}
    pending_names = {}
    for info in entry.data["devices"]:
        device_id = info["device_id"]
        device_type = info.get("device_type", AC)
        client_class = DEVICE_CLIENTS.get(device_type)
        if client_class is None:
            _LOGGER.warning("Skipping unrecognized Hisense device type")
            continue
        client = client_class(
            wifi_id=info.get("wifi_id", ""),
            device_id=device_id,
            cloud_device_id=info.get("cloud_device_id"),
            refresh_token=account.refresh_token,
            session=account.session,
            account=account,
            device_name=_friendly_name(info, device_type),
            entity_name=info.get("device_code") or device_id,
            model=info.get("model"),
            home_id=info.get("home_id", ""),
            partner_id=info.get("partner_id", "1001"),
        )
        if device_type in CLIMATE_TYPES:
            limits = info.get("climate_limits")
            if limits:
                client.climate_min_temp, client.climate_max_temp = limits
                client.custom_limits = True
        if device_type == ROOM_CONTROLLER_TYPE and client.home_id and "nickname" not in info:
            pending_names[device_id] = client
        coordinator = HisenseDataUpdateCoordinator(hass, client, device_type, entry)
        client.on_auth_failure = coordinator.async_start_reauth
        coordinators[device_id] = coordinator

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinators
    for coordinator in coordinators.values():
        coordinator.async_start_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if pending_names:
        entry.async_create_background_task(
            hass,
            _async_restore_room_controller_names(hass, entry, pending_names),
            "Hisense room controller nickname backfill",
        )
    return True


async def async_unload_entry(hass: core.HomeAssistant, entry: config_entries.ConfigEntry):
    platforms = PLATFORMS
    if entry.data.get("region") == "EU":
        from .eu import PLATFORMS as eu_platforms

        platforms = eu_platforms
    if not await hass.config_entries.async_unload_platforms(entry, platforms):
        return False
    hass.data[DOMAIN].pop(entry.entry_id, None)
    return True
