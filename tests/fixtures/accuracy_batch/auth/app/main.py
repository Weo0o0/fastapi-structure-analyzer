from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI

from app.deps import (
    AccountRepo,
    get_current_user,
    get_optional_user,
    get_repository,
    get_session_user,
    get_user_checked,
    get_user_from_header,
    user_authorizer,
)

app = FastAPI()
router = APIRouter()


@router.get("/accounts")
async def list_accounts(repo: AccountRepo = Depends(get_repository(repo_type=AccountRepo))):
    return []


@router.get("/accounts/{id}")
async def get_account(id: int, repo: AccountRepo = Depends(get_repository(repo_type=AccountRepo))):
    return {}


@router.patch("/accounts/{id}")
async def update_account(id: int, repo: AccountRepo = Depends(get_repository(repo_type=AccountRepo))):
    return {}


@router.get("/me")
def me(user: Annotated[dict, Depends(get_current_user)]):
    return user


@router.get("/keyed")
def keyed(key: str = Depends(get_user_from_header)):
    return key


@router.get("/checked")
def checked(user=Depends(get_user_checked)):
    return {}


@router.get("/feed")
def feed(user=Depends(user_authorizer())):
    return []


@router.get("/articles")
def articles(user=Depends(user_authorizer(required=False))):
    return []


@router.get("/optional")
def optional(user=Depends(get_optional_user)):
    return {}


@router.get("/session-user")
def session_user(user=Depends(get_session_user)):
    return {}


@router.post("/login")
def login():
    return {}


app.include_router(router)
