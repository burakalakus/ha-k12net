import sys
import types
from pathlib import Path
import unittest

pkg=types.ModuleType('k12net')
pkg.__path__=[str(Path(__file__).resolve().parents[1]/'custom_components'/'k12net')]
sys.modules['k12net']=pkg
from k12net.portal import portal_choices, account_identity

ID='00000000-0000-0000-0000-000000000001'

def portal(**kw):
    return dict({'ID':ID,'Path':'https://example.k12net.com/SPTS.Web/',
                 'Title':'Student portal','IconUrl':'CDN/image/student128.png'},**kw)

class PortalTests(unittest.TestCase):
    def test_discovery(self):
        choice=next(iter(portal_choices([portal()]).values()))
        self.assertEqual(choice['portal_id'],ID)
        self.assertEqual(choice['portal_subdomain'],'example')
    def test_parent(self):
        self.assertEqual(len(portal_choices([portal(Title='Veli Portalı',IconUrl='CDN/image/parent128.png')])),1)
    def test_staff_excluded(self):
        self.assertFalse(portal_choices([portal(Title='Staff',IconUrl='staff128.png')]))
    def test_untrusted_path(self):
        for path in ('http://example.k12net.com/SPTS.Web/','https://example.k12net.com.evil.test/SPTS.Web/',
                     'https://example.k12net.com@evil.test/SPTS.Web/','https://evil.test/SPTS.Web/',
                     'https://example.k12net.com:444/SPTS.Web/','https://example.k12net.com/other/'):
            self.assertFalse(portal_choices([portal(Path=path)]))
    def test_multiple(self):
        self.assertEqual(len(portal_choices([portal(),portal(ID='00000000-0000-0000-0000-000000000002')])),2)
    def test_invalid_id(self):
        self.assertFalse(portal_choices([portal(ID='bad')]))
    def test_identity(self):
        self.assertEqual(account_identity({'portal_subdomain':'Example','portal_id':'{'+ID+'}','username':'User'}),('example',ID,'user'))
if __name__=='__main__': unittest.main()
