"""Regression tests for message-level failure isolation (no HA/network required)."""
import asyncio
from datetime import datetime, timezone
import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1] / 'custom_components' / 'k12net'
PACKAGE = '_k12net_sync_test'

def module(name, **attrs):
    value = types.ModuleType(name)
    value.__dict__.update(attrs)
    return value

# Use a unique package so other tests' synthetic k12net packages are unaffected.
stubs = {
    PACKAGE: module(PACKAGE, __path__=[str(ROOT)]),
    PACKAGE+'.client': module(PACKAGE+'.client', Client=object),
    PACKAGE+'.prompt': module(PACKAGE+'.prompt', effective_config=lambda e: {}, OUTPUT_CONTRACT=''),
    'homeassistant': module('homeassistant', __path__=[]),
    'homeassistant.core': module('homeassistant.core', callback=lambda fn: fn),
    'homeassistant.helpers': module('homeassistant.helpers', __path__=[]),
    'homeassistant.helpers.storage': module('homeassistant.helpers.storage', Store=object),
    'homeassistant.helpers.event': module('homeassistant.helpers.event', async_track_time_interval=lambda *a: None),
    'homeassistant.helpers.dispatcher': module('homeassistant.helpers.dispatcher', async_dispatcher_send=lambda *a: None),
    'homeassistant.util': module('homeassistant.util', __path__=[]),
    'homeassistant.util.dt': module('homeassistant.util.dt', now=lambda: datetime.now(timezone.utc)),
}
with patch.dict(sys.modules, stubs):
    coordinator = importlib.import_module(PACKAGE+'.coordinator')
    model = importlib.import_module(PACKAGE+'.model')

Runtime = coordinator.Runtime
SchemaError = model.SchemaError
DAY = datetime.now(timezone.utc).date().isoformat()
OLD_SYNC = '2026-01-01T00:00:00+00:00'
SOURCE = '00000000-0000-0000-0000-000000000001'

def row(mid, body='Synthetic task', **overrides):
    value = {'ID': mid, 'Date': DAY, 'Body': body}
    value.update(overrides)
    return value

def action(title):
    return [{'operation':'create','target_uid':'','title':title,
             'description':'','due_date':''}]

class SyncTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self, rows):
        r = Runtime.__new__(Runtime)
        r.config = {'poll_minutes':5,'lookback_days':7}
        r.data = {'tasks':{},'processed':{},'last_sync':OLD_SYNC,
                  'initialized':True,'read_queue':{},'read_confirmed':{},
                  'processed_prompt':{},'decisions':{}}
        r.lock = asyncio.Lock()
        r.sync_lock = asyncio.Lock()
        r.prompt_revision = 'test'
        r.hass = None
        r.signal = 'test'
        r.error = None
        r.stats = {}
        r.client = types.SimpleNamespace(
            unread=AsyncMock(return_value=rows),
            unread_count=AsyncMock(return_value=len(rows)),
            detail=AsyncMock(return_value={}),
            mark_read=AsyncMock(return_value=set()),
        )
        r.enrich_senders = AsyncMock()
        r.extract = AsyncMock(side_effect=lambda msg, known: action(msg['id']))
        async def save(updated):
            r.data = updated
        r.save = save
        return r

    async def test_missing_body_does_not_block_later_message_and_retries(self):
        r = self.runtime([row('broken',''), row('good')])
        with self.assertLogs(coordinator._LOGGER, level='ERROR') as logs:
            await r.sync()
        self.assertIn('Missing message body', logs.output[0])
        self.assertEqual(r.error,'partial_error')
        self.assertEqual(r.data['last_sync'],OLD_SYNC)
        self.assertEqual(set(r.data['processed']),{'good'})
        self.assertEqual(r.stats['message_errors'],1)
        self.assertEqual(r.stats['last_message_error']['stage'],'normalize_message')
        self.assertEqual(r.stats['ai_calls'],1)
        r.client.detail.return_value = {'Content':'Recovered message'}
        await r.sync()
        self.assertIsNone(r.error)
        self.assertEqual(set(r.data['processed']),{'broken','good'})
        self.assertEqual(len(r.data['tasks']),2)
        self.assertEqual(r.stats['ai_calls'],1)
        self.assertNotEqual(r.data['last_sync'],OLD_SYNC)
        r.client.mark_read.assert_not_awaited()

    async def test_ai_schema_failure_isolated_and_counted(self):
        r = self.runtime([row('bad-ai'),row('good')])
        r.extract.side_effect = [SchemaError('Invalid task fields'),action('good')]
        with self.assertLogs(coordinator._LOGGER, level='ERROR'):
            await r.sync()
        self.assertEqual(r.stats['ai_calls'],2)
        self.assertEqual(r.stats['ai_successes'],1)
        self.assertEqual(r.stats['last_message_error']['stage'],'extract_actions')
        self.assertEqual(set(r.data['processed']),{'good'})
        self.assertEqual(r.error,'partial_error')

    async def test_ai_failure_counts_toward_budget_and_redacts_payload(self):
        r = self.runtime([row(str(i)) for i in range(12)])
        r.extract.side_effect = ValueError('PRIVATE MESSAGE CONTENT')
        with self.assertLogs(coordinator._LOGGER, level='ERROR') as logs:
            await r.sync()
        self.assertEqual(r.stats['ai_calls'],coordinator.MAX_AI_PER_SYNC)
        self.assertEqual(r.stats['ai_successes'],0)
        self.assertNotIn('PRIVATE MESSAGE CONTENT',' '.join(logs.output))
        self.assertFalse(r.data['processed'])

    async def test_bad_date_and_id_do_not_block_valid_rows(self):
        r = self.runtime([{'Date':DAY},row('bad-date',Date='invalid'),row('good')])
        with self.assertLogs(coordinator._LOGGER, level='ERROR'):
            await r.sync()
        self.assertEqual(r.stats['message_errors'],2)
        self.assertEqual(set(r.data['processed']),{'good'})
        self.assertEqual(r.error,'partial_error')

    async def test_invalid_row_cannot_confirm_missing_read_receipt(self):
        r = self.runtime([{'Date':DAY},row('good')])
        r.client.unread_count.return_value=1
        r.data['tasks']['done']={'uid':'done','title':'Done','status':'completed','source_id':SOURCE}
        r.data['processed'][SOURCE]='fingerprint'
        r.data['read_queue'][SOURCE]='fingerprint'
        with self.assertLogs(coordinator._LOGGER, level='ERROR'):
            await r.sync()
        self.assertEqual(r.data['read_queue'],{SOURCE:'fingerprint'})
        self.assertFalse(r.data['read_confirmed'])
        r.client.mark_read.assert_not_awaited()

    async def test_detail_endpoint_remains_authoritative_for_alias_only_row(self):
        r = self.runtime([])
        r.client.detail.return_value={'Body':'Full detail'}
        msg=await r.normalize_message({'ID':'source','Date':DAY,'Text':'Preview'})
        self.assertEqual(msg['body'],'Full detail')
        r.client.detail.assert_awaited_once_with('source')

    def test_empty_primary_field_does_not_hide_usable_alternate(self):
        msg=model.normalize(row('source','<p> </p>',Content='Usable text'))
        self.assertEqual(msg['body'],'Usable text')

if __name__=='__main__':
    unittest.main()
