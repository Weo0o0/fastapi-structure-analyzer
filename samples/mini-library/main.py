"""미니 도서관 API 진입점."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import books, auth
from app.database import engine, Base
from app.logging_config import install_logging

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Mini Library API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(books.router)

install_logging(app)
