import pytest


def test_me_with_token(client, auth_headers):
    r = client.get("/auth/me", headers=auth_headers)
    assert r.status_code == 200 and r.json() == {"username": "dev@example.com"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer abc"}])
def test_me_without_valid_token_returns_401(client, headers):
    assert client.get("/auth/me", headers=headers).status_code == 401
