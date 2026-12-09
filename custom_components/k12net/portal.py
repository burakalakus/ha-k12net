"""Pure validation of gateway-discovered student/parent portals."""
import re
from urllib.parse import urlsplit
from uuid import UUID
from .model import field, plain, records

def portal_choices(payload):
    """Only accept trusted HTTPS K12Net school UI origins."""
    choices={}
    for row in records(payload):
        try:
            raw_id=field(row,'ID')
            if not isinstance(raw_id,str): continue
            portal_id=str(UUID(raw_id))
            if portal_id!=raw_id.lower(): continue
            url=urlsplit(field(row,'Path') or '')
            if (url.scheme!='https' or url.username is not None or url.password is not None
                or url.port is not None or url.query or url.fragment
                or url.path.rstrip('/').casefold()!='/spts.web'):
                continue
            host=re.fullmatch(r'([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\.k12net\.com',url.hostname or '')
            if not host: continue
            icon=str(field(row,'IconUrl') or '').rsplit('/',1)[-1].casefold()
            title=plain(field(row,'Title','Description'))[:120]
            label=title.casefold()
            if not (icon=='student128.png' or icon.startswith('parent')
                    or 'öğrenci' in label or 'veli' in label
                    or 'student' in label or 'parent' in label):
                continue
            subdomain=host.group(1)
            key=portal_id+'@'+subdomain
            choices[key]={'portal_id':portal_id,'portal_subdomain':subdomain,
                          'label':(title or 'Student / parent portal')+' — '+subdomain+' ('+portal_id[:8]+')'}
        except (ValueError,TypeError,AttributeError):
            continue
    return choices

def account_identity(data):
    return (data['portal_subdomain'].strip().casefold(),
            data['portal_id'].strip('{}').casefold(),
            data['username'].strip().casefold())
