from ._base import *  # noqa: F403
from ._base import _request_cache


def begin_request_cache():
    return _request_cache.set({})

def end_request_cache(token):
    _request_cache.reset(token)

def clear_request_cache():
    cache = _request_cache.get()
    if cache is not None:
        cache.clear()

def _cached_id_set(user, key, loader):
    if not user or not getattr(user, 'is_authenticated', False) or not getattr(user, 'pk', None):
        return set()
    cache = _request_cache.get()
    cache_key = (key, user.pk)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    value = loader()
    if cache is not None:
        cache[cache_key] = value
    return value

