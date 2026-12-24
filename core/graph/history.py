"""Append safe, chronological stage evidence without changing resume snapshots."""
from researcher.storage import FileStore
import logging
import math
import re
from datetime import datetime,timezone
from time import perf_counter_ns
from uuid import uuid4

PRIVATE=re.compile(r'password|secret|token$|api.?key|credentials?|authorization|cookie|mongo_url|signature|thinking|profile_config|^_|\bdsn\b',re.I)


def safe(value):
    if isinstance(value,dict):
        if value.get('type') in ('thinking','redacted_thinking'):return None
        return {str(k):safe(v) for k,v in value.items() if not PRIVATE.search(str(k))}
    if isinstance(value,(tuple,list)):return [safe(v) for v in value]
    if isinstance(value,str):
        value=re.sub(r'(?i)(?:mongodb(?:\+srv)?|postgres(?:ql)?|redis)://[^\s]+','[private URI]',value)
        value=re.sub(r'(?i)(bearer\s+|(?:api[_-]?key|password|token|secret)\s*[:=]\s*)[^\s&,]+',r'\1[hidden]',value)
        return re.sub(r'\b(?:sk-|dapi)[A-Za-z0-9_-]{18,}','[hidden]',value)
    if isinstance(value, float) and not math.isfinite(value):return None
    if value is None or isinstance(value,(int,float,bool)):return value
    return str(value) if isinstance(value,datetime) else '[unsupported value]'


def record(folder,step,state,delta=None,error=None):
    try:
        folder=folder/'history'
        folder.mkdir(exist_ok=True,parents=True)
        date=datetime.now(timezone.utc)
        dest=folder/(date.strftime('%Y%m%dT%H%M%S%f')+f'-{perf_counter_ns():020d}-'+uuid4().hex+'.json')
        snapshot=safe({k:v for k,v in state.items() if k not in ('profile','config')})
        payload=dict(stage=step,date=date.isoformat(),state=snapshot,error=error,
                     writes=sorted(k for k in (delta or {}) if k in snapshot))
        FileStore.snapshot(dest, payload)
    except Exception:
        logging.getLogger(__name__).warning('Could not capture step history for %s',step)
