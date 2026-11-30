from redis import Redis

from app.core.redis import create_redis_client
from app.core.redis_config import RedisSettings


def test_redis_client_configuration():
    password = "redis@test:/#%password"

    settings = RedisSettings(
        host="redis",
        port=6380,
        password=password,
        _env_file=None,
    )

    client = create_redis_client(settings)

    try:
        assert isinstance(client, Redis)

        options = client.connection_pool.connection_kwargs

        assert options["host"] == "redis"
        assert options["port"] == 6380
        assert options["password"] == password
        assert options["db"] == 0
        assert options["decode_responses"] is True
        assert options["socket_connect_timeout"] == 2
        assert options["socket_timeout"] == 2
        assert options["health_check_interval"] == 30
        assert options["protocol"] == 2

        assert client.connection_pool.max_connections == 10

    finally:
        client.close()


def test_redis_clients_have_independent_connection_pools():
    settings = RedisSettings(
        password="test-password",
        _env_file=None,
    )

    first = create_redis_client(settings)
    second = create_redis_client(settings)

    try:
        assert first is not second

        assert first.connection_pool is not second.connection_pool

    finally:
        first.close()
        second.close()
