from tests.helpers import create_book


def test_list_books_is_empty_at_start(client):
    r = client.get("/books")
    assert r.status_code == 200 and r.json() == []


def test_create_book(client):
    r = client.post("/books", json={"title": "t", "isbn": "FAKE-i1", "author_name": "a"})
    assert r.status_code == 201
    assert client.get("/books").json()[0]["title"] == "t"


def test_delete_book(client):
    book = create_book(client)
    assert client.delete(f"/books/{book['id']}").json() == {"ok": True}


def test_delete_missing_book_returns_404(client):
    assert client.delete("/books/999").status_code == 404
