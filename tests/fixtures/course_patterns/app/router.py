from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from fastapi import status

from app.dependencies import CurrentUserDep, PageDep, SessionDep
from app import services as item_service

FORBIDDEN_OR_NOT_FOUND = {403: {"description": "권한 없음"}, 404: {"description": "없음"}}
router = APIRouter()


@router.post("/auth/signup", status_code=status.HTTP_201_CREATED, responses={409: {"description": "이미 있음"}})
def signup(db: SessionDep):
    db.refresh(db)


@router.post("/auth/token")
def token():
    raise HTTPException(status_code=401, detail="잘못된 토큰")


@router.post("/auth/refresh")
def refresh(body: str):
    return body


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: str):
    return None


@router.get("/me")
def me(user: CurrentUserDep, db: SessionDep, request: Request, tasks: BackgroundTasks):
    return user


@router.get("/items")
def items(page: PageDep, mode: Literal["all", "mine"] = Query("all")):
    return page


@router.post("/items", status_code=status.HTTP_201_CREATED, responses={**FORBIDDEN_OR_NOT_FOUND, 409: {"description": "중복 ISBN"}})
def create_item(user: CurrentUserDep):
    return item_service.create_item()


@router.patch("/items/{item_id}", responses={**FORBIDDEN_OR_NOT_FOUND})
def update_item(item_id: int, user: CurrentUserDep):
    item_service.check_can_modify()


@router.get("/owned/{item_id}")
def owned_item(item_id: int):
    item_service.check_owner()


@router.get("/health")
def health():
    return JSONResponse(status_code=503, content={})
