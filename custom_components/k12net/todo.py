"""Native todo entity; explicit completion schedules a K12Net read receipt."""
from copy import deepcopy
from datetime import date, datetime
from homeassistant.components.todo import TodoItem,TodoItemStatus,TodoListEntity,TodoListEntityFeature
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.exceptions import HomeAssistantError
from homeassistant.core import callback
from .sender import with_sender, without_sender
from .read_state import queue_completion
async def async_setup_entry(hass,entry,async_add_entities):
    async_add_entities([SchoolTodo(entry.runtime_data)])
class SchoolTodo(TodoListEntity):
    _attr_should_poll=False
    _attr_supported_features=TodoListEntityFeature.UPDATE_TODO_ITEM|TodoListEntityFeature.DELETE_TODO_ITEM|TodoListEntityFeature.SET_DUE_DATE_ON_ITEM|TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    def __init__(self,runtime):
        self.runtime=runtime; self._attr_name=runtime.config['list_name']; self._attr_unique_id=runtime.entry.entry_id+'_todo'
        self.refresh(False)
    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass,self.runtime.signal,self.refresh))
        self.refresh()
    @callback
    def refresh(self,write=True):
        tasks=[t for t in self.runtime.data['tasks'].values() if not t.get('deleted') and not t.get('cancelled')]
        tasks.sort(key=lambda t:(t['status']=='completed',t.get('due_date') or '9999-12-31',t['title']))
        self._attr_todo_items=[TodoItem(uid=t['uid'],summary=t['title'],description=with_sender(t['description'],t.get('sender','')),status=TodoItemStatus(t['status']),due=date.fromisoformat(t['due_date']) if t.get('due_date') else None) for t in tasks]
        if write: self.async_write_ha_state()
    async def async_update_todo_item(self,item):
        async with self.runtime.lock:
            updated=deepcopy(self.runtime.data); task=updated['tasks'].get(item.uid)
            if not task or task.get('deleted') or task.get('cancelled'): raise HomeAssistantError('School task not found')
            previous=task['status']
            if item.status is not None:
                try:
                    task['status']=TodoItemStatus(item.status).value
                except (ValueError, TypeError):
                    raise HomeAssistantError('Invalid school task status') from None
            if item.summary is not None: task['title']=item.summary
            task['description']=without_sender(item.description,task.get('sender',''))
            task['due_date']=(item.due.date() if isinstance(item.due,datetime) else item.due).isoformat() if isinstance(item.due,date) else ''
            queued=queue_completion(updated,task.get('source_id'),previous,task['status'])
            await self.runtime.save(updated)
        if queued: self.runtime._schedule()
    async def async_delete_todo_items(self,uids):
        async with self.runtime.lock:
            updated=deepcopy(self.runtime.data)
            for uid in uids:
                if uid in updated['tasks']: updated['tasks'][uid]['deleted']=True
            await self.runtime.save(updated)
