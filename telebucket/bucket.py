# telebucket/bucket.py (Final Corrected Version)

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Union

from aiosqlite import IntegrityError
from pydantic import BaseModel, Field

# --- aiogram Imports ---
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, MessageId, Update # 'Update' is the key import
from .utils import retry_on_rate_limit

# --- Local Imports ---
from .db import DatabaseManager
from .exceptions import FileNotFoundInBucketError, DuplicateKeyError

logger = logging.getLogger(__name__)


class FileObject(BaseModel):
    """A Pydantic model representing a file stored in TeleBucket."""
    id: int = Field(..., description="The unique ID of the file in the local database.")
    message_id: int = Field(..., description="The Telegram message ID where the file is stored.")
    file_id: str = Field(..., description="The Telegram file_id, used for downloading.")
    filename: Optional[str] = Field(None, description="The original filename, if available.")
    caption: Optional[str] = Field(None, description="The caption attached to the file message.")
    file_type: str = Field(..., description="The type of file (e.g., 'document', 'photo').")
    timestamp: datetime = Field(..., description="The UTC timestamp when the file was indexed.")


class TeleBucket:
    """Represents and manages a single storage bucket (Telegram Channel + SQLite DB)."""
    def __init__(self, bot: Bot, channel_id: Union[int, str], db_manager: DatabaseManager):
        self.bot = bot
        self._channel_id = int(channel_id)
        self._db = db_manager
        self.dp = Dispatcher()
        self._register_handlers()
        logger.info(f"TeleBucket instance created for channel {self._channel_id}")

    def _register_handlers(self):
        # Media handlers
        common_media_filter = (F.document | F.photo | F.video | F.audio)
        self.dp.channel_post.register(self._handle_new_media, F.chat.id == self._channel_id, common_media_filter)
        self.dp.message.register(self._handle_new_media, F.chat.id == self._channel_id, common_media_filter)
        logger.info(f"Registered media handlers for channel {self._channel_id}")

        # FIX: The robust way to handle ANY update type. We'll filter inside the handler.
        self.dp.update.register(self._handle_raw_update)
        logger.info(f"Registered raw update handler for deleted posts and errors.")

    # --- Internal Handlers ---
    async def _handle_new_media(self, message: Message):
        file_obj, file_type, filename = None, None, None
        if message.document:
            file_obj, file_type, filename = message.document, 'document', message.document.file_name
        elif message.photo:
            file_obj, file_type = message.photo[-1], 'photo'
        elif message.video:
            file_obj, file_type, filename = message.video, 'video', message.video.file_name
        elif message.audio:
            file_obj, file_type, filename = message.audio, 'audio', message.audio.file_name

        if file_obj:
            logger.debug(f"New media received in channel {self._channel_id}: message_id={message.message_id}")
            await self._db.add_file(
                message_id=message.message_id, file_id=file_obj.file_id,
                file_unique_id=file_obj.file_unique_id, file_type=file_type,
                filename=filename, caption=message.caption
            )

    async def _handle_raw_update(self, update: Update):
        # This one handler will now process all non-media events.
        if update.deleted_channel_posts:
            # Check if the deleted post is from our channel
            if update.deleted_channel_posts[0].chat.id == self._channel_id:
                deleted_messages: List[MessageId] = update.deleted_channel_posts
                for message in deleted_messages:
                    message_id = message.message_id
                    logger.debug(f"Received delete event for message_id={message_id}")
                    file_deleted = await self._db.delete_file_by_message_id(message_id)
                    data_deleted = await self._db.delete_data_by_message_id(message_id)
                    if file_deleted:
                        logger.info(f"Self-healed index for deleted file (message {message_id}).")
                    if data_deleted:
                        logger.info(f"Self-healed index for deleted data (message {message_id}).")

    # --- Public API Methods ---
    async def find_files(self, query: str = "", limit: int = 20) -> List[FileObject]:
        db_rows = await self._db.find_files(query, limit)
        return [FileObject(**dict(row)) for row in db_rows]

    async def download_file(self, file_ref: Union[int, str], destination: Union[str, Path]):
        logger.info(f"Attempting to download file_ref='{file_ref}' to '{destination}'")
        file_record = await self._db.get_file_by_ref(file_ref)
        if not file_record:
            raise FileNotFoundInBucketError(f"File with reference '{file_ref}' not found in the local index.")

        file_id, filename, message_id = file_record["file_id"], file_record["filename"], file_record["message_id"]
        dest_path = Path(destination)
        if dest_path.is_dir():
            if not filename:
                raise ValueError("Destination is a directory but file has no name. Provide a full file path.")
            final_path = dest_path / filename
        else:
            final_path = dest_path
            final_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            await self.bot.download(file=file_id, destination=str(final_path))
            logger.info(f"Successfully downloaded file to {final_path}")
        except TelegramBadRequest as e:
            if "file is inaccessible" in e.message or "FILE_ID_INVALID" in e.message:
                logger.warning(f"File no longer on Telegram. Deleting stale record (message_id={message_id}).")
                await self._db.delete_file_by_message_id(message_id)
                raise FileNotFoundInBucketError(f"File with reference '{file_ref}' is gone from Telegram.") from e
            raise e

    @retry_on_rate_limit()
    async def delete_file(self, db_id: int) -> bool:
        logger.info(f"Attempting to delete file with db_id={db_id}")
        file_record = await self._db.get_file_by_ref(db_id)
        if not file_record:
            raise FileNotFoundInBucketError(f"File with db_id '{db_id}' not found.")
        try:
            success = await self.bot.delete_message(chat_id=self._channel_id, message_id=file_record["message_id"])
            if success:
                logger.info(f"Successfully deleted message {file_record['message_id']} from Telegram.")
                await self._db.delete_file_by_message_id(file_record["message_id"])
                return True
            return False
        except Exception as e:
            logger.error(f"Error deleting message {file_record['message_id']}: {e}")
            return False

    @retry_on_rate_limit()
    async def set_data(self, key: str, value: Union[str, dict, list]) -> int:
        logger.info(f"Setting data for key='{key}'")
        try:
            json_value = json.dumps(value)
            message_text = f"#telebucket_key={key}\n#DONOTDELETE"
            message = await self.bot.send_message(self._channel_id, message_text)
            return await self._db.add_data(key, json_value, message.message_id)
        except IntegrityError as e:
            raise DuplicateKeyError(f"The key '{key}' already exists.") from e
        except TypeError as e:
            raise TypeError("The provided value is not JSON serializable.") from e

    async def get_data(self, key: str) -> Optional[Union[str, dict, list]]:
        logger.debug(f"Getting data for key='{key}'")
        record = await self._db.get_data_by_key(key)
        if record:
            return json.loads(record['value'])
        return None