"""Cached read-only search over the atomically published configuration catalog."""
import json, threading
from pathlib import Path
from .search import search_catalog
PATH=Path(__file__).resolve().parents[1]/'public/data/configurations.json'
_lock=threading.Lock();_state={}

def search(query):
    stat=PATH.stat();key=(stat.st_mtime_ns,stat.st_size)
    with _lock:
        if _state.get('key')!=key:
            _state['catalog']=json.loads(PATH.read_text());_state['key']=key
        catalog=_state['catalog']
    return search_catalog(catalog,query)
