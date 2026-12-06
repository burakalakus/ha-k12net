"""Conservative local-only sender resolution."""
import re
from .model import field, plain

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
    return (description or "") + ("\n\nGönderen: " + sender if sender else "")

def without_sender(description, sender):
    value = description or ""
    suffix = "\n\nGönderen: " + sender if sender else ""
    return value[:-len(suffix)] if suffix and value.endswith(suffix) else value
