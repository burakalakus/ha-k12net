from homeassistant.components.button import ButtonEntity
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([Refresh(entry.runtime_data)])
class Refresh(ButtonEntity):
    _attr_name='K12Net Refresh'
    def __init__(self,runtime): self.runtime=runtime; self._attr_unique_id=runtime.entry.entry_id+'_refresh'
    async def async_press(self): self.runtime._schedule()
