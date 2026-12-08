# telebucket/manager.py

import asyncio
import logging
from typing import Dict

from aiogram import Bot
from aiogram.exceptions import TelegramUnauthorizedError

from .bucket import TeleBucket
from .db import DatabaseManager

# We will create this file in the next steps
# from .exceptions import BucketInitializationError

logger = logging.getLogger(__name__)


class TeleBucketManager:
    """
    The main controller for TeleBucket.
    Manages the lifecycle of multiple, named buckets concurrently.
    """

    def __init__(self, config: Dict):
        """
        Initializes the manager with a configuration for multiple buckets.

        Args:
            config: A dictionary where keys are bucket names and values are
                    dicts containing 'token', 'channel_id', and 'db_path'.
        """
        self._config = config
        self._bots: Dict[str, Bot] = {}
        self._db_managers: Dict[str, DatabaseManager] = {}
        self._buckets: Dict[str, TeleBucket] = {}
        self._poller_tasks: Dict[str, asyncio.Task] = {}

    async def _check_permissions(self, name: str, bot: Bot):
        """Helper to verify a single bot's token and permissions."""
        try:
            bot_user = await bot.get_me()
            logger.info(f"Bucket '{name}': Successfully authenticated as bot: {bot_user.full_name} (@{bot_user.username})")
        except TelegramUnauthorizedError as e:
            logger.error(f"Bucket '{name}': Bot token is invalid or expired.")
            # Later, this will raise our custom BucketInitializationError
            raise ValueError(f"Authentication failed for bucket '{name}'") from e

    async def __aenter__(self):
        """
        Sets up all resources for all configured buckets concurrently.
        """
        logger.info(f"TeleBucketManager starting with {len(self._config)} bucket(s)...")

        # Create all bot and DB instances first
        for name, settings in self._config.items():
            self._bots[name] = Bot(token=settings['token'])
            self._db_managers[name] = DatabaseManager(settings['db_path'])

        # Concurrently initialize all databases and check permissions
        init_tasks = [
            db.initialize() for db in self._db_managers.values()
        ]
        permission_tasks = [
            self._check_permissions(name, bot) for name, bot in self._bots.items()
        ]
        await asyncio.gather(*init_tasks, *permission_tasks)

        # Now, create TeleBucket instances and start their pollers
        for name, settings in self._config.items():
            bot = self._bots[name]
            db_manager = self._db_managers[name]
            channel_id = settings['channel_id']

            bucket = TeleBucket(bot=bot, channel_id=channel_id, db_manager=db_manager)
            self._buckets[name] = bucket

            self._poller_tasks[name] = asyncio.create_task(
                bucket.dp.start_polling(bot)
            )

        logger.info("All buckets started successfully. Bots are now polling for updates.")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """
        Cleans up all resources for all buckets concurrently.
        """
        logger.info("TeleBucketManager is stopping all buckets...")

        # Gracefully stop all polling dispatchers
        for bucket in self._buckets.values():
            await bucket.dp.stop_polling()

        # Cancel all running poller tasks
        for task in self._poller_tasks.values():
            task.cancel()

        # Wait for all tasks to be cancelled, all bot sessions to close,
        # and all database connections to close, concurrently.
        await asyncio.gather(
            *self._poller_tasks.values(),
            *[bot.session.close() for bot in self._bots.values()],
            *[db.close() for db in self._db_managers.values()],
            return_exceptions=True  # Prevents one failure from stopping others
        )

        logger.info("Manager stopped successfully. All resources released.")

    def get_bucket(self, name: str) -> TeleBucket:
        """
        Returns an active TeleBucket instance by its configured name.

        Args:
            name: The unique name of the bucket as defined in the config.

        Raises:
            KeyError: If the bucket name is not found.
        """
        if name not in self._buckets:
            raise KeyError(f"Bucket with name '{name}' not found. Available buckets: {list(self._buckets.keys())}")
        return self._buckets[name]