"""Webhook delivery with retry/backoff."""

import time

import httpx


async def deliver_webhook(url: str, payload: dict, retries: int = 3) -> bool:
    async with httpx.AsyncClient() as client:
        for attempt in range(retries):
            try:
                resp = await client.post(url, json=payload, timeout=10)
                if resp.status_code < 500:
                    return True
            except httpx.TransportError:
                pass
            time.sleep(2**attempt)  # back off before retrying
    return False
