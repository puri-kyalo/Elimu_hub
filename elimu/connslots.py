"""Caps simultaneous WebSocket connections per user. Counter lives in the Django cache: use Redis in production
so the limit holds across worker processes."""
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.cache import cache

TTL = 2 * 60 * 60  # safety net: a crashed worker's count expires instead of locking the user out forever


def _key(user_id):
    return f"ws-slots:{user_id}"


def _acquire(user_id):
    cache.add(_key(user_id), 0, TTL)
    try:
        n = cache.incr(_key(user_id))
    except ValueError:
        cache.set(_key(user_id), 1, TTL)
        n = 1
    if n > settings.WS_MAX_CONNECTIONS_PER_USER:
        cache.decr(_key(user_id))
        return False
    return True


def _release(user_id):
    try:
        if cache.decr(_key(user_id)) < 0:
            cache.set(_key(user_id), 0, TTL)
    except ValueError:
        pass


acquire_slot = sync_to_async(_acquire)
release_slot = sync_to_async(_release)
