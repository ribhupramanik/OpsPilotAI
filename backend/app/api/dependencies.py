from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session


def get_database_session(request: Request) -> Iterator[Session]:
    raise NotImplementedError
