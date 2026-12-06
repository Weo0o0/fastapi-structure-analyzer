from typing import Annotated
from typing import Literal

from fastapi import Depends, Query


class Pagination:
    skip: int = Query(0)
    limit: int = Query(20)


def get_db():
    return None


def get_current_user():
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="로그인 필요")


def require_admin(user: Annotated[object, Depends(get_current_user)]):
    raise HTTPException(status_code=403, detail="관리자 필요")


PageDep = Annotated[Pagination, Depends()]
SessionDep = Annotated[object, Depends(get_db)]
TokenDep = Annotated[str | None, Depends()]
CurrentUserDep = Annotated[object, Depends(get_current_user)]
