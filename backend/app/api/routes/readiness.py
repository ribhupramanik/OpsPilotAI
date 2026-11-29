from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/ready")
def readiness(request: Request):
    raise NotImplementedError
