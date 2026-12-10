"""RQ worker for JAM v3: warms the models, then serves the `jam_v3` queue in-process
(SimpleWorker: no fork per job, so the model stays loaded and CUDA stays usable).

Run: python -m app.jam_v3.worker
"""
from __future__ import annotations

import logging
import os

from redis import Redis
from rq import Queue
from rq.worker import SimpleWorker

from app.jam_v3.warmup import warm_models


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if os.getenv("JAM_V3_PREWARM", "1") != "0":
        warm_models()
    conn = Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379"))
    SimpleWorker([Queue("jam_v3", connection=conn)], connection=conn).work()


if __name__ == "__main__":
    main()
