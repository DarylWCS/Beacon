"""ct_batch entrypoint.

Boots the feed loader, scheduler, runner, and a FastAPI control plane on the
configured port. Blocks on uvicorn.
"""

import logging
import signal
import sys

import uvicorn

from api import build_app
from config import Config
from connection_client import ConnectionClient
from db import close_connector
from feed_loader import FeedLoader
from runner import FeedRunner
from scheduler import FeedScheduler


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("ct_batch")


def main() -> None:
    config = Config()
    loader = FeedLoader(config.ct_api_url, config.feed_refresh_interval_s)
    connection_client = ConnectionClient(config.ct_api_url, config.internal_token, config.feed_refresh_interval_s)
    runner = FeedRunner(config, connection_client)
    scheduler = FeedScheduler(loader, runner, config.feed_refresh_interval_s)

    def _shutdown(*_):
        logger.info("Shutting down ct_batch")
        scheduler.stop()
        close_connector()
        sys.exit(0)

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    scheduler.start()

    app = build_app(scheduler, config, connection_client)
    uvicorn.run(app, host=config.api_host, port=config.api_port, log_config=None)


if __name__ == "__main__":
    main()
