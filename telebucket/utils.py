# telebucket/utils.py

import asyncio
import logging
from functools import wraps
from aiogram.exceptions import TelegramRetryAfter

logger = logging.getLogger(__name__)

def retry_on_rate_limit(max_retries: int = 3):
    """
    A decorator that catches Telegram's rate limit exceptions and retries
    the function after the specified delay.

    Args:
        max_retries (int): The maximum number of times to retry before giving up.
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    # Attempt to call the original async function
                    return await func(*args, **kwargs)
                except TelegramRetryAfter as e:
                    # This is the specific exception aiogram throws for rate limits.
                    last_exception = e
                    sleep_duration = e.retry_after
                    logger.warning(
                        f"Rate limit hit on call to '{func.__name__}'. "
                        f"Waiting for {sleep_duration:.2f} seconds before retry ({attempt + 1}/{max_retries})."
                    )
                    await asyncio.sleep(sleep_duration)
                except Exception as e:
                    # If any other exception occurs, we don't retry.
                    raise e

            # If all retries failed, we raise the last caught exception.
            raise last_exception
        return wrapper
    return decorator