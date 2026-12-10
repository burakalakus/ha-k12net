"""Pure normalization and validation; no credentials, no network."""
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
import hashlib
import html
from html.parser import HTMLParser
import json
import re
import unicodedata
class SchemaError(ValueError): pass
class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]; self.hidden=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'): self.hidden += 1
        if tag in ('p','br','div','li','tr'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script','style') and self.hidden: self.hidden -= 1
        if tag in ('p','div','li','tr'): self.parts.append('\n')
    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)
def plain(value):
    if not isinstance(value,str): return ''
    parser=_Text(); parser.feed(value); parser.close()
    return re.sub(r'\s+', ' ', html.unescape(''.join(parser.parts))).strip()
def field(obj,*names):
    if not isinstance(obj,dict): return None
    lower={str(k).casefold():v for k,v in obj.items()}
    return next((lower[n.casefold()] for n in names if n.casefold() in lower and lower[n.casefold()] is not None),None)
def records(payload):
    if isinstance(payload,list) and all(isinstance(x,dict) for x in payload): return payload
    if isinstance(payload,dict):
        for key in ('Data','Items','Results','Records','Rows','Messages','Result','Value'):
            val=field(payload,key)
            if isinstance(val,(list,dict)):
                try: return records(val)
                except SchemaError: pass
    raise SchemaError('Unrecognized inbox collection')
def msg_id(row):
    value=field(row,'MessageID','MessageId','ID','MessageNotificationID')
    if not isinstance(value,(str,int)) or isinstance(value,bool) or not str(value).strip():
        raise SchemaError('Missing message identifier')
    return str(value).strip()
def message_date(value):
    if not isinstance(value,str): raise SchemaError('Missing message date')
    value=value.strip(); tz=ZoneInfo('Europe/Istanbul')
    match=re.fullmatch(r'/Date\((-?\d+)(?:[+-]\d{4})?\)/',value)
    if match: return datetime.fromtimestamp(int(match.group(1))/1000, timezone.utc).astimezone(tz).date()
    try:
        d=datetime.fromisoformat(value.replace('Z','+00:00'))
        return (d.astimezone(tz) if d.tzinfo else d).date()
    except ValueError: pass
    months={'oca':'01','şub':'02','mar':'03','nis':'04','may':'05','haz':'06','tem':'07','ağu':'08','eyl':'09','eki':'10','kas':'11','ara':'12'}
    m=re.match(r'^(\d{1,2})\s+(\S+)\s+(\d{4})',value)
    if m and m[2].lower()[:3] in months:
        return date.fromisoformat(f'{m[3]}-{months[m[2].lower()[:3]]}-{int(m[1]):02}')
    for fmt in ('%d.%m.%Y %H:%M:%S','%d.%m.%Y','%d/%m/%Y'):
        try: return datetime.strptime(value,fmt).date()
        except ValueError: pass
    raise SchemaError('Unrecognized message date')
DATE_FIELDS=('SentDate','SendDate','SentOn','Date','CreatedAt','CreatedDate','DateCreated','MessageDate','SentAt','CreationDate','CreateDate','DateSent','SendingDate','TimeStamp')
def normalize(row, detail=None):
    data=dict(row)
    if isinstance(detail,dict):
        nested=field(detail,'Data','Result','Message')
        if isinstance(nested,dict): detail=nested
        data.update(detail)
    elif detail is not None: raise SchemaError('Unexpected message detail')
    mid=msg_id(row)
    stamp=message_date(field(data,*DATE_FIELDS))
    subject=plain(field(data,'Subject','Title','MessageSubject'))
    body=next((text for name in ('Body','Content','MessageBody','MessageContent','MessageText','Text','HTMLBody','HtmlContent','Description','Message')
               if (text:=plain(field(data,name)))), '')
    if not body: raise SchemaError('Missing message body')
    if len(body)>20000: raise SchemaError('Message too long for automatic processing')
    content={'date':stamp.isoformat(),'subject':subject[:500],'body':body}
    fingerprint=hashlib.sha256(json.dumps(content,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'id':mid,**content,'fingerprint':fingerprint}
def task_key(title,due):
    value=unicodedata.normalize('NFKC',title).casefold()
    value=' '.join(re.findall(r'\w+',value))
    return hashlib.sha256((value+'|'+(due or '')).encode()).hexdigest()[:32]
def parse_actions(raw, known_ids):
    if not isinstance(raw,str): raise SchemaError('Expected JSON text from AI')
    data=json.loads(raw)
    if not isinstance(data,list) or len(data)>10: raise SchemaError('Invalid action list')
    out=[]
    for a in data:
        if not isinstance(a,dict) or set(a)!={'operation','target_uid','title','description','due_date'}: raise SchemaError('Invalid task fields')
        op=a['operation']; uid=a['target_uid']; title=a['title']; desc=a['description']; due=a['due_date']
        if op not in ('create','update','cancel') or not all(isinstance(x,str) for x in (uid,title,desc,due)): raise SchemaError('Invalid action types')
        if op=='create' and uid: raise SchemaError('New task has a target')
        if op!='create' and uid not in known_ids: raise SchemaError('Unrecognized task target')
        if op!='cancel' and (not title.strip() or len(title)>180 or len(desc)>600): raise SchemaError('Invalid task text')
        if due:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',due): raise SchemaError('Invalid due date format')
            date.fromisoformat(due)
        out.append({'operation':op,'target_uid':uid,'title':title.strip(),'description':desc.strip(),'due_date':due})
    return out
def apply_actions(tasks,actions,source_id):
    for a in actions:
        op=a['operation']; uid=a['target_uid'] or task_key(a['title'],a['due_date'])
        prior=tasks.get(uid)
        if op=='cancel':
            if prior and prior.get('status')!='completed': prior['cancelled']=True
            continue
        if prior and (prior.get('deleted') or prior.get('cancelled') or prior.get('status')=='completed'): continue
        if op=='create' and prior: continue
        tasks[uid]={'uid':uid,'title':a['title'],'description':a['description'],'due_date':a['due_date'],'status':'needs_action','source_id':source_id}
    return tasks
