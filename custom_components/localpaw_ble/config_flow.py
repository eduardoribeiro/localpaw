"""One click to add: the integration has nothing to configure."""
from __future__ import annotations

from homeassistant.config_entries import ConfigFlow

DOMAIN = "localpaw_ble"


class LocalPawBleConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="LocalPaw Bluetooth", data={})
