"""Database calls from the game host's event loop.

The game host is one long-lived process, not a web request, so Django never gets a
chance to throw away a broken database connection (a Postgres restart, a dropped
network link, an idle timeout). Without this, every later query fails on the dead
connection, and the host stops starting and saving games until someone restarts it.
"""
from asgiref.sync import sync_to_async
from django.db import connections


def heal_connections() -> None:
    """Close connections that failed and no longer answer, so the next query reconnects."""
    for conn in connections.all(initialized_only=True):
        if conn.connection is None or not conn.errors_occurred or conn.in_atomic_block:
            continue
        if conn.is_usable():
            conn.errors_occurred = False
        else:
            conn.close()


def db(fn):
    """``sync_to_async(fn)`` that first heals broken connections (in the ORM's thread)."""
    def call(*args, **kwargs):
        heal_connections()
        return fn(*args, **kwargs)

    call.__name__ = getattr(fn, "__name__", "db_call")
    return sync_to_async(call)
