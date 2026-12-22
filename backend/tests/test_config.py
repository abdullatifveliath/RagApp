from app.config import Settings


def test_hosted_postgres_urls_use_psycopg3():
    for url in ("postgresql://u:p@host/db?sslmode=require", "postgres://u:p@host/db"):
        assert Settings(database_url=url).database_url.startswith("postgresql+psycopg://u:p@")


def test_cors_origins_accept_comma_list_or_json(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.netlify.app/, http://localhost:3000")
    assert Settings().cors_origins == ["https://a.netlify.app", "http://localhost:3000"]
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:3000"]')
    assert Settings().cors_origins == ["http://localhost:3000"]
