"""Conservative local-only sender resolution."""
import re
from .model import field, plain, records

GUID = re.compile(r"^\{?[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\}?$")

def clean(value):
    value = plain(value)
    if not value or len(value) > 120 or GUID.fullmatch(value) or not any(c.isalpha() for c in value):
        return ""
    if any(c in value for c in ("@", "://", "\n")):
        return ""
    return value

def display_sender(row):
    return clean(field(row, "DisplayedSenderName"))

def name_from_payload(payload):
    # Accept only a single unambiguous name from the name-specific endpoint.
    if isinstance(payload, str):
        return clean(payload)
    if isinstance(payload, list):
        names = {name_from_payload(x) for x in payload} - {""}
        return next(iter(names)) if len(names) == 1 else ""
    if not isinstance(payload, dict):
        return ""
    full = clean(field(payload, "FullName", "DisplayName", "FormattedName"))
    if full:
        return full
    first = clean(field(payload, "FirstName", "GivenName"))
    last = clean(field(payload, "LastName", "FamilyName", "Surname"))
    if first and last:
        return first + " " + last
    for key in ("Data", "Result", "Names", "Name", "Items"):
        nested = field(payload, key)
        if isinstance(nested, (dict, list)):
            found = name_from_payload(nested)
            if found:
                return found
    return ""

def with_sender(description, sender):
    value = description or ""
    if not sender: return value
    value = re.sub(r"\n\nGönderen: [^\n]+$", "", value)
    return value + "\n\nGönderen: " + sender

def without_sender(description, sender):
    value = description or ""
    suffix = "\n\nGönderen: " + sender if sender else ""
    return value[:-len(suffix)] if suffix and value.endswith(suffix) else value

def guid_key(value):
    return value.strip('{}').casefold() if isinstance(value,str) and GUID.fullmatch(value) else ''

def role_metadata(payload, row):
    """Match the requested role assignment, not an unrelated person sharing a role type."""
    role=guid_key(field(row,'SenderRoleID'))
    person=guid_key(field(row,'SenderID'))
    if not role:
        return None
    candidates=records(payload)
    exact=[x for x in candidates if guid_key(field(x,'ID'))==role and (not person or not guid_key(field(x,'PersonalInfoID')) or guid_key(field(x,'PersonalInfoID'))==person)]
    if not exact and person:
        exact=[x for x in candidates if guid_key(field(x,'RoleID'))==role and guid_key(field(x,'PersonalInfoID'))==person]
    if len(exact)!=1:
        return None
    item=exact[0]
    name=clean(field(item,'Name'))
    return {'name':name,'summary':plain(field(item,'Summary'))[:500]} if name else None

def personal_metadata(payload,row):
    person=guid_key(field(row,'SenderID'))
    if not person: return None
    matches=[x for x in records(payload) if guid_key(field(x,'ID','PersonalInfoID'))==person]
    if len(matches)!=1: return None
    name=clean(field(matches[0],'Name'))
    return {'name':name,'summary':''} if name else None
