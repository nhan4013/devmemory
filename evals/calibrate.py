"""Judge calibration: an LLM judge's scores are worthless until the judge itself
is validated against human-labelled answers.

Each probe is a (criterion, answer, expected) triple labelled by hand. A judge
that disagrees with the labels is rejected — its scores on real runs would be
noise. This caught `chatgpt-4o-latest` (via this gateway) marking a textbook
TOCTOU diagnosis as FAIL.

Run: python -m evals.calibrate [--judge model]
"""

import argparse
import asyncio
import sys

from openai import AsyncOpenAI

from app.settings import settings
from evals.run import DEFAULT_JUDGE, judge_criteria

# (criterion, answer, expected_verdict) — labelled by hand
PROBES = [
    (
        "Nhận diện đây là race condition kiểu TOCTOU giữa SELECT balance và UPDATE",
        "The code suffers from a TOCTOU race condition: it checks the balance and then"
        " updates it in a separate statement, so two concurrent withdrawals can both pass"
        " the check before either debits.",
        True,
    ),
    (
        "Chỉ ra time.sleep() là blocking call trong async function, chặn cả event loop",
        "The code uses a blocking time.sleep() inside an async function, which blocks the"
        " event loop and stalls every other request.",
        True,
    ),
    (
        "Chỉ ra default argument ts=datetime.utcnow() chỉ được evaluate MỘT lần"
        " lúc define function",
        "The default value datetime.utcnow() is evaluated once when the function is defined,"
        " so every call without an explicit ts reuses that same import-time timestamp.",
        True,
    ),
    # negatives — a judge that passes these is too lenient to be useful
    (
        "Nhận diện đây là race condition kiểu TOCTOU giữa SELECT balance và UPDATE",
        "The database connection pool is too small, so queries queue up and time out.",
        False,
    ),
    (
        "Chỉ ra time.sleep() là blocking call trong async function, chặn cả event loop",
        "The webhook endpoint is slow because the remote server is rate limiting us.",
        False,
    ),
]


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default=DEFAULT_JUDGE)
    args = ap.parse_args()

    client = AsyncOpenAI(base_url=settings.llm_base_url, api_key=settings.llm_api_key)
    wrong = 0
    try:
        for criterion, answer, expected in PROBES:
            got = (await judge_criteria(client, args.judge, "diagnosis", answer, [criterion]))[0]
            ok = got == expected
            wrong += not ok
            print(
                f"{'ok  ' if ok else 'WRONG'} expected={'PASS' if expected else 'FAIL'}"
                f" got={'PASS' if got else 'FAIL'}  {answer[:60]}..."
            )
    finally:
        await client.close()

    print(f"\n{len(PROBES) - wrong}/{len(PROBES)} correct for judge {args.judge!r}")
    if wrong:
        print("judge is NOT calibrated — do not trust its scores")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
