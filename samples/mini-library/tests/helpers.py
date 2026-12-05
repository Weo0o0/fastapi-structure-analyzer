def create_book(client, **fields) -> dict:
    data = {"title": "테스트 도서", "isbn": "FAKE-isbn-0001", "author_name": "테스트 저자"} | fields
    r = client.post("/books", json=data)
    assert r.status_code == 201
    return r.json()
