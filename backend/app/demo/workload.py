import argparse
import json
from collections import Counter
from http.client import HTTPConnection, HTTPException
from time import sleep


def request_order(order_id: int) -> int | None:
    connection = HTTPConnection(
        "demo-api",
        8000,
        timeout=3,
    )

    try:
        connection.request(
            "GET",
            f"/orders/{order_id}",
        )

        response = connection.getresponse()
        response.read()

        return response.status

    except (OSError, HTTPException):
        return None

    finally:
        connection.close()


def run_workload(
    request_count: int = 60,
    interval: float = 0.25,
) -> dict[str, int | dict[int, int]]:
    if not 1 <= request_count <= 10000:
        raise ValueError(
            "Request count must be between 1 and 10000",
        )

    if not 0.1 <= interval <= 60:
        raise ValueError(
            "Interval must be between 0.1 and 60 seconds",
        )

    status_codes: Counter[int] = Counter()
    transport_errors = 0
    order_ids = (1001, 1002)

    for index in range(request_count):
        order_id = order_ids[index % len(order_ids)]

        status = request_order(order_id)

        if status is None:
            transport_errors += 1
        else:
            status_codes[status] += 1

        if index + 1 < request_count:
            sleep(interval)

    return {
        "requests": request_count,
        "status_codes": dict(status_codes),
        "transport_errors": transport_errors,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Generate controlled OpsPilotAI demo traffic",
    )

    parser.add_argument(
        "--requests",
        type=int,
        default=60,
    )

    parser.add_argument(
        "--interval",
        type=float,
        default=0.25,
    )

    arguments = parser.parse_args(argv)

    try:
        result = run_workload(
            request_count=arguments.requests,
            interval=arguments.interval,
        )

    except ValueError as error:
        parser.error(str(error))

    print(json.dumps(result, sort_keys=True))
