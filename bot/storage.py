"""List of subscribers in a small online database (Upstash Redis, free plan).

The bot on Vercel adds and removes people, bot/send_daily.py on GitHub reads the list.
Chat ids are personal data, so they are never stored in the public repository.

Needs UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN.
"""
import os

import requests

KEY = "subscribers"


def configured() -> bool:
    return bool(os.getenv("UPSTASH_REDIS_REST_URL") and os.getenv("UPSTASH_REDIS_REST_TOKEN"))


def command(*parts):
    """Run one Redis command, e.g. command("SADD", "subscribers", 123)."""
    r = requests.post(os.environ["UPSTASH_REDIS_REST_URL"].strip(),
                      headers={"Authorization": f"Bearer {os.environ['UPSTASH_REDIS_REST_TOKEN'].strip()}"},
                      json=[str(p) for p in parts], timeout=(5, 10))
    r.raise_for_status()
    return r.json()["result"]


def add(chat_id) -> None:
    command("SADD", KEY, chat_id)


def remove(chat_id) -> None:
    command("SREM", KEY, chat_id)


def is_subscribed(chat_id) -> bool:
    return command("SISMEMBER", KEY, chat_id) == 1


def everyone() -> list[str]:
    return sorted(command("SMEMBERS", KEY))
