from pydantic import BaseModel


class BookCreate(BaseModel):
    title: str
    isbn: str
    author_name: str


class BookOut(BaseModel):
    id: int
    title: str
    isbn: str
    author_name: str

    class Config:
        from_attributes = True
