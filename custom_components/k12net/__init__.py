from homeassistant.const import Platform
from .coordinator import Runtime
PLATFORMS=[Platform.TODO,Platform.SENSOR,Platform.BUTTON]

async def async_setup_entry(hass,entry):
    runtime=Runtime(hass,entry)
    try:
        await runtime.load()
        entry.runtime_data=runtime
        await hass.config_entries.async_forward_entry_setups(entry,PLATFORMS)
    except BaseException:
        await runtime.close()
        raise
    runtime.start()
    return True

async def async_unload_entry(hass,entry):
    if not await hass.config_entries.async_unload_platforms(entry,PLATFORMS): return False
    await entry.runtime_data.close()
    return True
