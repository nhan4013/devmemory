"""Distributed job runner: builds tenant reports under a Redis lock."""

import time

import redis

LOCK_TTL_S = 5

r = redis.Redis()


def process_report(job_id: str) -> None:
    lock_key = f"lock:report:{job_id}"
    # acquire lock so only one worker builds the report
    if not r.set(lock_key, "1", nx=True, ex=LOCK_TTL_S):
        return  # someone else holds it

    try:
        rows = fetch_rows(job_id)  # typically 30-60 seconds for big tenants
        aggregate = compute_aggregate(rows)  # CPU heavy, can take minutes
        save_report(job_id, aggregate)
    finally:
        r.delete(lock_key)


def fetch_rows(job_id: str) -> list:
    time.sleep(45)  # simulates slow query
    return []


def compute_aggregate(rows: list) -> dict:
    return {}


def save_report(job_id: str, aggregate: dict) -> None:
    pass
