from __future__ import annotations

from tests.helpers import make_client, prepare


def test_spa_static_mount_and_api_fallback_isolation(settings):
    static = settings.static_dir
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<html><body>hub-spa</body></html>", encoding="utf-8")
    (static / "assets" / "app.js").write_text("console.log('hub')", encoding="utf-8")
    prepare(settings, seed=False)

    with make_client(settings) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "hub-spa" in root.text
        fallback = client.get("/accounts")
        assert fallback.status_code == 200
        assert "hub-spa" in fallback.text
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert "console.log" in asset.text
        api_404 = client.get("/api/v1/not-a-route")
        assert api_404.status_code == 404
        assert "hub-spa" not in api_404.text
        assert api_404.headers["content-type"].startswith("application/problem+json")
        health = client.get("/health/deep")
        assert health.status_code == 404
        assert "hub-spa" not in health.text


def test_missing_static_dir_does_not_break_startup(settings):
    prepare(settings, seed=False)
    with make_client(settings) as client:
        assert client.get("/").status_code == 404
        assert client.get("/health/live").status_code == 200
