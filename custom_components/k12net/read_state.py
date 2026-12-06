"""Persistent, conservative read-receipt queue for explicitly completed tasks."""
from .sender import guid_key

def all_done(data, source):
    tasks=[task for task in data['tasks'].values()
           if task.get('source_id')==source and not task.get('cancelled')]
    return bool(tasks) and all(task.get('status')=='completed' for task in tasks)

def eligible(data, source, fingerprint):
    return bool(guid_key(source) and fingerprint
                and data['processed'].get(source)==fingerprint
                and all_done(data, source))

def queue_completion(data, source, previous, current):
    if not source:
        return False
    queue=data.setdefault('read_queue', {})
    if current!='completed':
        queue.pop(source,None)
        return False
    if previous=='completed':
        return False
    fingerprint=data['processed'].get(source)
    if eligible(data,source,fingerprint):
        queue[source]=fingerprint
        return True
    return False
