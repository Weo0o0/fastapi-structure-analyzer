from fastapi import APIRouter

router = APIRouter(prefix="/books")


@router.get("")
def list_books():
    return []
