# telebucket/exceptions.py

class TeleBucketError(Exception):
    """Base exception for all errors raised by the TeleBucket library."""
    pass

class BucketInitializationError(TeleBucketError):
    """Raised when a bucket fails to initialize, for example, due to an invalid token or missing permissions."""
    pass

class FileNotFoundInBucketError(TeleBucketError, FileNotFoundError):
    """
    Raised when a file reference (db_id or file_id) is not found in the local database index.
    Inherits from FileNotFoundError for broad compatibility.
    """
    pass

class DuplicateKeyError(TeleBucketError, ValueError):
    """Raised by set_data when trying to save a key that already exists."""
    pass