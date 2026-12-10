"""Cookie-based K12Net client; only explicit task completion may mark a message read."""
import asyncio
import re
from urllib.parse import quote
import aiohttp
from .const import APP_ID,HAPP_ID
from .model import SchemaError,records,msg_id,field
from .sender import guid_key, display_sender, role_metadata, personal_metadata
from .portal import portal_choices
class AuthenticationError(Exception): pass
class ApiError(Exception): pass
class MFARequired(AuthenticationError): pass
class PasswordChangeRequired(AuthenticationError): pass
class Client:
    def __init__(self,data):
        self.data=data
        auth=data.get('auth_subdomain','okul')
        portal=data.get('portal_subdomain')
        for value in (auth,portal):
            if value is not None and not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',value):
                raise ValueError('Invalid K12 subdomain')
        self.auth=f"https://{auth}.k12net.com/GWCore.Web/api/"
        self.portal=f"https://{portal}.k12net.com/SPCore.Web/api/" if portal else None
        self.session=aiohttp.ClientSession(headers={'AppID':APP_ID,'HAppID':HAPP_ID,'Content-Type':'application/json'},timeout=aiohttp.ClientTimeout(total=25))
        self._lock=asyncio.Lock()
        self._logged=False
        self._sender_cache={}
    async def close(self): await self.session.close()
    async def _request(self,method,url,body=None):
        kwargs={'allow_redirects':False}
        if method=='POST':
            import json
            kwargs['data']=json.dumps(body)
        async with self.session.request(method,url,**kwargs) as res:
            if res.status in (401,403,302,303,307,308): raise AuthenticationError('K12 session rejected')
            if res.status>=400: raise ApiError(f'K12 HTTP {res.status}')
            if res.status==204: return None
            try: return await res.json(content_type=None)
            except (ValueError,aiohttp.ContentTypeError): raise SchemaError('K12 response is not JSON') from None
    async def _authenticate(self):
        self.session.cookie_jar.clear(); self._logged=False
        await self._request('POST',self.auth+'Login/Validate',{'UserName':self.data['username'],'Password':self.data['password'],'CreatePersistentCookie':False})
        if not any(c.key in ('.K12NETAUTH','.AspNetCore..K12NETAUTH') for c in self.session.cookie_jar): raise AuthenticationError('No authentication cookie returned')
    async def discover_portals(self):
        async with self._lock:
            await self._authenticate()
            return portal_choices(await self._request('GET',self.auth+'Portals'))
    async def _login(self):
        await self._authenticate()
        if not self.portal or not self.data.get('portal_id'):
            raise SchemaError('Missing selected portal')
        result=await self._request('POST',self.auth+'Portals/SetPortal',self.data['portal_id'])
        if field(result,'IsMFARequired') is True:
            raise MFARequired('K12 MFA required')
        if field(result,'IsPasswordChangeRequired') is True:
            raise PasswordChangeRequired('K12 password change required')
        if field(result,'IsPortalSet') is False:
            raise AuthenticationError('K12 portal was not selected')
        self._logged=True
    async def api(self,method,path,body=None):
        async with self._lock:
            if not self._logged: await self._login()
            try: return await self._request(method,self.portal+path,body)
            except AuthenticationError:
                await self._login()
                return await self._request(method,self.portal+path,body)
    async def inbox(self):
        items=records(await self.api('POST','Messages/Inbox'))
        for row in items: msg_id(row)
        return items
    async def unread(self):
        # Validate individual IDs in the coordinator so one bad row cannot
        # block processing of otherwise valid unread messages.
        return records(await self.api('POST','Messages/Unread'))
    async def unread_count(self):
        value=await self.api('GET','Messages/UnreadCount')
        if isinstance(value,int) and not isinstance(value,bool) and value>=0: return value
        if isinstance(value,str) and value.isdecimal(): return int(value)
        if isinstance(value,dict):
            for k,v in value.items():
                if k.casefold() in ('count','unreadcount','data','result','value') and isinstance(v,int) and not isinstance(v,bool) and v>=0: return v
        return None
    async def detail(self,mid):
        return await self.api('GET','Messages/Message/'+quote(mid,safe=''))


    async def senders(self, rows):
        """Resolve message senders in batches using the portal's authorized APIs."""
        roles={}
        people={}
        result={}
        for mid,row in rows.items():
            role=field(row,'SenderRoleID')
            person=field(row,'SenderID')
            if guid_key(role): roles.setdefault(guid_key(role),role)
            elif guid_key(person): people.setdefault(guid_key(person),person)
            display=display_sender(row)
            if display: result[mid]={'name':display,'summary':''}
        role_payload=[]
        person_payload=[]
        if roles:
            try: role_payload=await self.api('POST','PersonRoleSummary/PersonRoleSummary',list(roles.values()))
            except Exception: pass
        if people:
            try: person_payload=await self.api('POST','Messages/PersonalInfos',list(people.values()))
            except Exception: pass
        for mid,row in rows.items():
            try:
                metadata=role_metadata(role_payload,row) if guid_key(field(row,'SenderRoleID')) else personal_metadata(person_payload,row)
                if metadata: result[mid]=metadata
            except (SchemaError,ValueError,TypeError): continue
        return result

    async def mark_read(self, message_ids):
        """Only use the read-state endpoint. Never delete or mark messages unread."""
        ids=list(dict.fromkeys(guid_key(mid) for mid in message_ids))
        if not ids or not all(ids) or len(ids)>20:
            raise ValueError('Invalid read-receipt IDs')
        payload=await self.api('POST','Messages/SetDismissed/false',
                               ['{'+mid+'}' for mid in ids])
        return {guid_key(field(row,'ID')) for row in records(payload)
                if guid_key(field(row,'ID')) in ids}
