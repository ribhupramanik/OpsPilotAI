from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from app.core.redis_config import RedisSettings


def create_redis_client(settings: RedisSettings) -> Redis:
    return Redis(
        host=settings.host,
        port=settings.port,
        password=settings.password.get_secret_value(),
        db=0,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=2,
        max_connections=10,
        health_check_interval=30,
        retry=Retry(NoBackoff(), 0),
        protocol=2,
    )
