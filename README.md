# TeleBucket

An asynchronous Python library for indexing and retrieving files stored in Telegram channels. Each bucket combines a Telegram bot and channel with a local SQLite index. The library supports FTS5 search, file downloads, and a small key-value store.

## Run the example

Use Python 3.9 or newer with SQLite FTS5 support. Create a development Telegram bot and add it to a private test channel with the permissions needed for the operations you plan to use.

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

Set `TELEBUCKET_BOT_TOKEN` and `TELEBUCKET_CHANNEL_ID` in your shell, then run `python example.py`. The example lists up to five indexed files and creates a local `demo.db`.

Use `TeleBucketManager` as an async context manager. Pass each bucket's bot token, channel ID, and database path, then call `get_bucket(name)` to search or download files. Keep tokens and local indexes out of version control.
