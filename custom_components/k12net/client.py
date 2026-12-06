"""Read-only cookie-based K12Net client."""
import asyncio
import re
from urllib.parse import quote
import aiohttp
from .const import APP_ID,HAPP_ID
from .model import SchemaError,records,msg_id,field
from .sender import GUID, display_sender, name_from_payload
class AuthenticationError(Exception): pass
class ApiError(Exception): pass
class Client:
    def __init__(self,data):
        self.data=data
        for k in ('auth_subdomain','portal_subdomain'):
            if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',data[k]): raise ValueError('Invalid K12 subdomain')
        self.auth=f"https://{data['auth_subdomain']}.k12net.com/GWCore.Web/api/"
        self.portal=f"https://{data['portal_subdomain']}.k12net.com/SPCore.Web/api/"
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
    async def _login(self):
        self.session.cookie_jar.clear(); self._logged=False
        await self._request('POST',self.auth+'Login/Validate',{'UserName':self.data['username'],'Password':self.data['password'],'CreatePersistentCookie':False})
        if not any(c.key in ('.K12NETAUTH','.AspNetCore..K12NETAUTH') for c in self.session.cookie_jar): raise AuthenticationError('No authentication cookie returned')
        await self._request('POST',self.auth+'Portals/SetPortal',self.data['portal_id'])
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
        items=records(await self.api('POST','Messages/Unread'))
        for row in items: msg_id(row)
        return items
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

    async def sender(self,row):
        display=display_sender(row)
        if display: return display
        sid=field(row,'SenderID')
        if not isinstance(sid,str) or not GUID.fullmatch(sid): return ''
        if sid in self._sender_cache: return self._sender_cache[sid]
        try:
            value=await self.api('GET','Personal/GetNames/'+quote(sid,safe=''))
            name=name_from_payload(value)
        except Exception:
            return ''
        if name: self._sender_cache[sid]=name
        return name
