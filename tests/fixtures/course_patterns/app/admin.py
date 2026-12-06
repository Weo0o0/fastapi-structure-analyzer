from fastapi import APIRouter, Depends

from app.dependencies import require_admin

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


@router.get("")
def admin():
    return None
