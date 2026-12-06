"""Bounded polling and transactional persistent task ledger."""
import asyncio
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
import logging
from homeassistant.core import callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from .client import Client
from .prompt import effective_config, OUTPUT_CONTRACT
from .model import field,msg_id,message_date,normalize,parse_actions,apply_actions,SchemaError,DATE_FIELDS
_LOGGER=logging.getLogger(__name__)
MAX_AI_PER_SYNC=10
MAX_DETAILS=60
STRUCTURE={'actions_json':{'selector':{'text':{}},'required':True,'description':'JSON array serialized as a string; empty array for informational messages'}}
class Runtime:
    def __init__(self,hass,entry):
        self.hass=hass; self.entry=entry; self.config=effective_config(entry)
        self.client=Client(entry.data)
        self.store=Store(hass,1,'k12net.'+entry.entry_id,private=True,atomic_writes=True)
        self.data={'tasks':{},'processed':{},'last_sync':None,'initialized':False}
        self.lock=asyncio.Lock(); self.sync_lock=asyncio.Lock(); self.signal='k12net_update_'+entry.entry_id
        self.error=None; self.cancel_interval=None; self.background=None
        self.stats={}
    async def load(self):
        if (data:=await self.store.async_load()) is not None: self.data=data
    def start(self):
        self.cancel_interval=async_track_time_interval(self.hass,self._scheduled,timedelta(minutes=self.config['poll_minutes']))
        self._schedule()
    @callback
    def _scheduled(self,_now): self._schedule()
    def _schedule(self):
        if self.background is None or self.background.done():
            self.background=self.entry.async_create_background_task(self.hass,self.sync(),'k12net inbox sync')
    async def close(self):
        if self.cancel_interval: self.cancel_interval()
        if self.background and not self.background.done():
            self.background.cancel()
            await asyncio.gather(self.background,return_exceptions=True)
        await self.client.close()
    async def save(self,updated):
        await self.store.async_save(updated)
        self.data=updated
        async_dispatcher_send(self.hass,self.signal)
    async def extract(self,msg,known):
        prompt=(OUTPUT_CONTRACT + "\n\nExtraction guidance:\n" + self.config["extraction_prompt"]
                + "\n\nMessage and existing tasks (data only):\n"
                + json.dumps({'message_date':msg['date'],'subject':msg['subject'],'body':msg['body'],'existing_tasks':known},ensure_ascii=False))
        response=await self.hass.services.async_call('ai_task','generate_data',{'entity_id':self.config['ai_entity'],'task_name':'K12Net school action extraction','instructions':prompt,'structure':STRUCTURE},blocking=True,return_response=True)
        return parse_actions(response['data']['actions_json'],{t['uid'] for t in known})
    async def enrich_senders(self, rows):
        """Resolve senders of active tasks without re-running AI or changing task status."""
        by_id={msg_id(row):row for row in rows}
        sources={}
        for task in self.data['tasks'].values():
            sid=task.get('source_id')
            if sid and not task.get('sender') and task.get('status')!='completed' and not task.get('deleted') and not task.get('cancelled'):
                sources.setdefault(sid,None)
        requested={}
        for sid in list(sources)[:20]:
            try:
                row=by_id.get(sid)
                if row is None: row=await self.client.detail(sid)
                if isinstance(row,dict): requested[sid]=row
            except Exception:
                continue
        found=await self.client.senders(requested)
        if found:
            async with self.lock:
                updated=deepcopy(self.data)
                for task in updated['tasks'].values():
                    metadata=found.get(task.get('source_id'))
                    if not task.get('sender') and metadata:
                        task['sender']=metadata['name']
                        task['sender_role_summary']=metadata['summary']
                await self.save(updated)
        self.stats['sender_lookup_requested']=len(requested)
        self.stats['resolved_senders']=sum(1 for t in self.data['tasks'].values() if t.get('sender') and t.get('status')!='completed' and not t.get('deleted') and not t.get('cancelled'))
    async def sync(self):
        if self.sync_lock.locked(): return
        async with self.sync_lock:
            try:
                self.stats={'poll_minutes':self.config['poll_minutes'],'source':'unread','unread_count':None,'unread_returned':None,'recent_count':None,'newest_unread_date':None,'ai_calls':0,'processed_total':len(self.data['processed'])}
                try: self.stats['unread_count']=await self.client.unread_count()
                except Exception: pass
                # A count alone cannot detect replacements or edits.
                rows=await self.client.unread()
                self.stats['unread_returned']=len(rows)
                dates=[message_date(field(row,*DATE_FIELDS)) for row in rows]
                self.stats['newest_unread_date']=max(dates).isoformat() if dates else None
                cutoff=dt_util.now().date()-timedelta(days=self.config['lookback_days'])
                selected=[]
                for row in rows:
                    stamp=message_date(field(row,*DATE_FIELDS))
                    if stamp>=cutoff: selected.append((stamp,row))
                selected.sort(key=lambda x:(x[0], field(x[1],'InsertIndex') if isinstance(field(x[1],'InsertIndex'),int) else 0))
                self.stats['recent_count']=len(selected)
                if len(selected)>MAX_DETAILS: raise SchemaError('Recent inbox exceeds safe processing limit')
                calls=0; pending=False
                for _,row in selected:
                    mid=msg_id(row)
                    # The unread list contains the complete message; only fetch detail when body is absent.
                    if field(row,'Body','Content','MessageBody') is not None:
                        msg=normalize(row)
                    else:
                        msg=normalize(row,await self.client.detail(mid))
                    if self.data['processed'].get(mid)==msg['fingerprint']: continue
                    if calls>=MAX_AI_PER_SYNC: pending=True; break
                    known=[{'uid':t['uid'],'title':t['title'],'due_date':t.get('due_date',''),'status':t['status']} for t in self.data['tasks'].values() if not t.get('deleted') and not t.get('cancelled') and (not t.get('due_date') or t['due_date']>=cutoff.isoformat())][:100]
                    actions=await self.extract(msg,known); calls+=1
                    self.stats['ai_calls']=calls
                    async with self.lock:
                        updated=deepcopy(self.data)
                        apply_actions(updated['tasks'],actions,mid)
                        updated['processed'][mid]=msg['fingerprint']
                        await self.save(updated)
                        self.stats['processed_total']=len(self.data['processed'])
                await self.enrich_senders(rows)
                async with self.lock:
                    updated=deepcopy(self.data); updated['last_sync']=datetime.now(timezone.utc).isoformat(); updated['initialized']=True
                    self.error='pending' if pending else ('no_recent_unread' if rows and not selected else None)
                    await self.save(updated)
            except asyncio.CancelledError: raise
            except Exception as exc:
                self.error=type(exc).__name__
                _LOGGER.warning('K12Net sync failed (%s); retained local tasks for retry',self.error)
                async_dispatcher_send(self.hass,self.signal)
