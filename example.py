import asyncio
import os

from telebucket.manager import TeleBucketManager


async def main():
    config = {
        "demo": {
            "token": os.environ["TELEBUCKET_BOT_TOKEN"],
            "channel_id": int(os.environ["TELEBUCKET_CHANNEL_ID"]),
            "db_path": "demo.db",
        }
    }
    async with TeleBucketManager(config) as manager:
        bucket = manager.get_bucket("demo")
        for entry in await bucket.find_files(limit=5):
            print(entry)


if __name__ == "__main__":
    asyncio.run(main())
