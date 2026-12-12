"""On-demand and periodic state synchronization for Hisense appliances."""

import logging
from datetime import datetime, timedelta
from typing import Any

from aiohttp import ClientError
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .aihome import AIHomeAuthError, _HiSenseDevice
from .const import DOMAIN
from .profiles import AC, EXPERIMENTAL, LAUNDRY, POLL_GROUPS, TV

_LOGGER = logging.getLogger(__name__)


class HisenseDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """One device per coordinator, with authentication shared across the account."""

    def __init__(self, hass, client: _HiSenseDevice, device_type=AC, entry=None):
        self.client = client
        self.device_type = device_type
        self.last_success_time: datetime | None = None
        self._cancel_readback = None
        self._unloaded = False
        self._cycle_running = False
        key, default = POLL_GROUPS[device_type]
        options = entry.options if entry else {}
        interval = options.get(key, default)
        self.experimental = options.get(EXPERIMENTAL, False)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{client.device_id}",
            update_interval=timedelta(seconds=interval) if interval else None,
        )
        self.last_update_success = False
        if entry:
            entry.async_on_unload(self._unload)

    @property
    def tv_power_off_only(self):
        # The E3S Pro+ field report confirms only explicit power-off.
        return self.device_type == TV and (
            self.client.model == "E3S Pro+"
            or "e3spro+" in self.client.device_name.casefold().replace(" ", "")
        )

    @property
    def remote_enabled(self):
        return self.device_type == TV and self.experimental and not self.tv_power_off_only

    def async_start_reauth(self):
        self.config_entry.async_start_reauth(self.hass)

    async def _async_update_data(self):
        try:
            status = await self.client.check_status()
        except AIHomeAuthError:
            raise ConfigEntryAuthFailed("Sign in to AIHome again") from None
        except (ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed("Unable to read AIHome device state") from err
        if not status:
            raise UpdateFailed(f"No state reported for Hisense {self.device_type}")

        if self.device_type == AC:
            try:
                status = await self.client.get_energy() or status
            except (ClientError, TimeoutError, ValueError):
                _LOGGER.debug("Optional energy data unavailable")
        if self.device_type in LAUNDRY:
            self._track_cycle(status)
        self.last_success_time = dt_util.utcnow()
        return status

    def _track_cycle(self, status):
        """Ignore startup snapshots, repeated completion and cancelled cycles."""
        state = status.get("machine_state")
        if state == "complete" and self._cycle_running and not status.get("fault"):
            appliance = "washer" if self.device_type == "洗衣机" else "dryer"
            self.hass.bus.async_fire(
                f"hisense_{appliance}_complete",
                {"device_id": self.client.device_id, "program": status.get("program")},
            )
        if state == "running" and not status.get("fault"):
            self._cycle_running = True
        elif state in ("complete", "off", "standby") or status.get("fault"):
            self._cycle_running = False

    @callback
    def async_start_refresh(self):
        """Entry-managed tasks are cancelled automatically on unload."""
        self.config_entry.async_create_background_task(
            self.hass, self.async_refresh(), f"{self.name} refresh"
        )

    @callback
    def _unload(self):
        self._unloaded = True
        self._cancel_pending_readback()

    @callback
    def _cancel_pending_readback(self):
        if self._cancel_readback is not None:
            self._cancel_readback()
            self._cancel_readback = None

    def async_update_from_client(self):
        """Read promptly, then verify outstanding commands after their grace period."""
        if self._unloaded:
            return
        self.async_set_updated_data(self.client.get_status())
        self._cancel_pending_readback()

        self._cancel_readback = async_call_later(self.hass, 1, self._readback)

    async def _readback(self, _now):
        self._cancel_readback = None
        await self.async_refresh()
        if self._unloaded or self._cancel_readback is not None:
            return
        delay = self.client.pending_delay
        if delay is not None and delay > 0:
            self._cancel_readback = async_call_later(self.hass, delay + 0.1, self._readback)
