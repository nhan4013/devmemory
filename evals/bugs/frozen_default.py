"""In-memory audit event logger."""

from datetime import datetime

_events: list[dict] = []


def log_event(name: str, payload: dict, ts: datetime = datetime.utcnow()) -> None:  # noqa: B008
    _events.append({"name": name, "payload": payload, "ts": ts.isoformat()})


def flush() -> list[dict]:
    out = list(_events)
    _events.clear()
    return out
