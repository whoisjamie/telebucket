# telebucket/__init__.py

"""
TeleBucket: A resilient file and data store using Telegram channels.
"""

# Expose the main entry point and the public data model.
# This defines the public API of the library.
from .manager import TeleBucketManager
from .bucket import FileObject

from .exceptions import (
    TeleBucketError,
    BucketInitializationError,
    FileNotFoundInBucketError,
    DuplicateKeyError
)