from datetime import datetime
from homeassistant.components.sensor import SensorEntity,SensorDeviceClass
from homeassistant.helpers.dispatcher import async_dispatcher_connect
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([SyncSensor(entry.runtime_data),StatusSensor(entry.runtime_data)])
class Base(SensorEntity):
    _attr_should_poll=False
    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass,self.runtime.signal,self.async_write_ha_state))
class SyncSensor(Base):
    _attr_device_class=SensorDeviceClass.TIMESTAMP
    _attr_name='K12Net Last Sync'
    def __init__(self,runtime): self.runtime=runtime; self._attr_unique_id=runtime.entry.entry_id+'_sync'
    @property
    def native_value(self):
        value=self.runtime.data['last_sync']; return datetime.fromisoformat(value) if value else None
class StatusSensor(Base):
    @property
    def extra_state_attributes(self):
        return {**self.runtime.stats,
                'read_pending':len(self.runtime.data.get('read_queue',{})),
                'read_confirmed_total':len(self.runtime.data.get('read_confirmed',{}))}
    _attr_name='K12Net Sync Status'
    def __init__(self,runtime): self.runtime=runtime; self._attr_unique_id=runtime.entry.entry_id+'_status'
    @property
    def native_value(self): return self.runtime.error or ('ok' if self.runtime.data['initialized'] else 'initializing')
