"""Bounded polling and transactional persistent task ledger."""
import asyncio
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
import hashlib
import logging
from homeassistant.core import callback
from homeassistant.helpers.storage import Store
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from .client import Client
from .prompt import effective_config, OUTPUT_CONTRACT
from .read_state import eligible
from .sender import guid_key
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
        self.data={'tasks':{},'processed':{},'last_sync':None,'initialized':False,'read_queue':{},'read_confirmed':{}}
        self.lock=asyncio.Lock(); self.sync_lock=asyncio.Lock(); self.signal='k12net_update_'+entry.entry_id
        self.error=None; self.cancel_interval=None; self.background=None
        self.stats={}
        self.prompt_revision=hashlib.sha256(self.config['extraction_prompt'].encode('utf-8')).hexdigest()
    async def load(self):
        if (data:=await self.store.async_load()) is not None: self.data=data
        self.data.setdefault('read_queue',{})
        self.data.setdefault('read_confirmed',{})
        self.data.setdefault('processed_prompt',{})
        self.data.setdefault('decisions',{})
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

    async def flush_reads(self, rows, unread_count):
        """Drain explicit completion receipts without repeating AI extraction."""
        queue=dict(list(self.data.get('read_queue',{}).items())[:20])
        if not queue:
            self.stats['read_sync_error']=None
            return rows,unread_count
        by_id={guid_key(msg_id(row)):row for row in rows}
        candidates={}
        acknowledged={}
        discard={}
        for source,fingerprint in queue.items():
            if not eligible(self.data,source,fingerprint):
                discard[source]=fingerprint
                continue
            row=by_id.get(guid_key(source))
            if row is None:
                # A missing row is only sufficient if the unread collection is complete.
                if unread_count is not None and unread_count==len(rows):
                    acknowledged[source]=fingerprint
                continue
            try:
                if field(row,'Body','Content','MessageBody') is None:
                    msg=normalize(row,await self.client.detail(msg_id(row)))
                else:
                    msg=normalize(row)
            except Exception:
                continue
            if msg['fingerprint']!=fingerprint:
                discard[source]=fingerprint
                continue
            if eligible(self.data,source,fingerprint) and self.data['read_queue'].get(source)==fingerprint:
                candidates[source]=fingerprint
        # Re-check local state just before dispatch; no lock is held during the remote call.
        candidates={source:fp for source,fp in candidates.items()
                    if eligible(self.data,source,fp) and self.data['read_queue'].get(source)==fp}
        affected=set()
        error=None
        if candidates:
            try:
                affected=await self.client.mark_read(list(candidates))
                for source,fp in candidates.items():
                    if guid_key(source) in affected: acknowledged[source]=fp
                if len(affected)<len(candidates): error='unconfirmed_response'
            except Exception as exc:
                error=type(exc).__name__
                _LOGGER.warning('K12Net read receipt failed (%s); retained for retry',error)
        async with self.lock:
            updated=deepcopy(self.data)
            for source,fp in discard.items():
                if updated['read_queue'].get(source)==fp:
                    updated['read_queue'].pop(source,None)
            for source,fp in acknowledged.items():
                if updated['read_queue'].get(source)==fp:
                    updated['read_queue'].pop(source,None)
                    updated['read_confirmed'][source]=fp
            if updated!=self.data: await self.save(updated)
        self.stats['read_sync_error']=error
        self.stats['read_acknowledged_this_sync']=len(acknowledged)
        if affected:
            rows=[row for row in rows if guid_key(msg_id(row)) not in affected]
            try: unread_count=await self.client.unread_count()
            except Exception: unread_count=None
        return rows,unread_count
    async def sync(self):
        if self.sync_lock.locked(): return
        async with self.sync_lock:
            try:
                self.stats={'poll_minutes':self.config['poll_minutes'],'source':'unread','unread_count':None,'unread_returned':None,'recent_count':None,'newest_unread_date':None,'ai_calls':0,'rechecked_unlinked':0,'tasks_created':0,'processed_total':len(self.data['processed'])}
                try: self.stats['unread_count']=await self.client.unread_count()
                except Exception: pass
                # A count alone cannot detect replacements or edits.
                rows=await self.client.unread()
                rows,self.stats['unread_count']=await self.flush_reads(rows,self.stats['unread_count'])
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
                    unchanged=self.data['processed'].get(mid)==msg['fingerprint']
                    # A changed prompt may recover previously skipped messages. Never
                    # re-evaluate unchanged messages already linked to any task/tombstone.
                    linked=any(t.get('source_id')==mid for t in self.data['tasks'].values())
                    replay=(unchanged and not linked
                            and mid not in self.data['read_confirmed']
                            and mid not in self.data['read_queue']
                            and self.data['processed_prompt'].get(mid)!=self.prompt_revision)
                    if unchanged and not replay: continue
                    if calls>=MAX_AI_PER_SYNC: pending=True; break
                    known=[{'uid':t['uid'],'title':t['title'],'due_date':t.get('due_date',''),'status':t['status']} for t in self.data['tasks'].values() if not t.get('deleted') and not t.get('cancelled') and (not t.get('due_date') or t['due_date']>=cutoff.isoformat())][:100]
                    actions=await self.extract(msg,known); calls+=1
                    self.stats['ai_calls']=calls
                    async with self.lock:
                        updated=deepcopy(self.data)
                        # Historical rechecks may discover missing tasks, but must
                        # not rewrite or cancel existing tasks based on an old message.
                        if replay:
                            actions=[a for a in actions if a['operation']=='create']
                            self.stats['rechecked_unlinked']+=1
                        before=set(updated['tasks'])
                        apply_actions(updated['tasks'],actions,mid)
                        created=len(set(updated['tasks'])-before)
                        self.stats['tasks_created']+=created
                        updated['processed'][mid]=msg['fingerprint']
                        updated['processed_prompt'][mid]=self.prompt_revision
                        updated['decisions'][mid]={'date':msg['date'],'evaluated_at':datetime.now(timezone.utc).isoformat(),'actions':len(actions),'created':created,'rechecked':replay}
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
