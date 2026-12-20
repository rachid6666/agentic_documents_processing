"""Run the RQ worker with the same backend configuration as the API."""

from redis import Redis
from rq import Worker

from agentic_doc_correction.settings import Settings


def main() -> None:
    settings = Settings.from_environment()
    Worker(["document-correction"], connection=Redis.from_url(settings.redis_url)).work()


if __name__ == "__main__":
    main()
