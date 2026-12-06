"""Synthetic regression fixtures for the completion/read-receipt rules."""
import importlib.util
from pathlib import Path
import sys
import types
import unittest

# Import pure helpers without requiring a running Home Assistant instance.
root=Path(__file__).resolve().parents[1]/'custom_components'/'k12net'
pkg=types.ModuleType('k12net')
pkg.__path__=[str(root)]
sys.modules['k12net']=pkg
from k12net.read_state import eligible, queue_completion

SOURCE='{00000000-0000-0000-0000-000000000001}'
FP='synthetic-message-fingerprint'

class ReadStateTests(unittest.TestCase):
    def setUp(self):
        self.data={'tasks':{'a':{'source_id':SOURCE,'status':'needs_action'},
                            'b':{'source_id':SOURCE,'status':'needs_action'}},
                   'processed':{SOURCE:FP},'read_queue':{}}
    def complete(self,uid):
        task=self.data['tasks'][uid]
        old=task['status']
        task['status']='completed'
        return queue_completion(self.data,SOURCE,old,task['status'])
    def test_only_last_completion_queues(self):
        self.assertFalse(self.complete('a'))
        self.assertTrue(self.complete('b'))
        self.assertEqual(self.data['read_queue'],{SOURCE:FP})
    def test_reopening_removes_pending(self):
        self.complete('a');self.complete('b')
        self.data['tasks']['a']['status']='needs_action'
        queue_completion(self.data,SOURCE,'completed','needs_action')
        self.assertFalse(self.data['read_queue'])
    def test_changed_message_is_ineligible(self):
        self.complete('a');self.complete('b')
        self.data['processed'][SOURCE]='new'
        self.assertFalse(eligible(self.data,SOURCE,FP))
    def test_deleted_pending_sibling_is_not_completion(self):
        self.data['tasks']['b']['deleted']=True
        self.assertFalse(self.complete('a'))
    def test_cancelled_sibling_does_not_require_completion(self):
        self.data['tasks']['b']['cancelled']=True
        self.assertTrue(self.complete('a'))
    def test_no_retroactive_queue(self):
        self.data['tasks']['a']['status']='completed'
        self.data['tasks']['b']['status']='completed'
        self.assertFalse(queue_completion(self.data,SOURCE,'completed','completed'))
    def test_missing_source_or_fingerprint(self):
        self.data['processed']={}
        self.complete('a')
        self.assertFalse(self.complete('b'))
        self.assertFalse(queue_completion(self.data,None,'needs_action','completed'))
if __name__=='__main__':unittest.main()
