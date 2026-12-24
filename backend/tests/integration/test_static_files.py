import pytest
from httpx import ASGITransport, AsyncClient

import app.main as main


@pytest.mark.asyncio
async def test_spa_route_serves_only_files_inside_the_static_folder(
    test_config, tmp_path, monkeypatch,
):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("index")
    (static / "app.js").write_text("js")
    (tmp_path / "outside.txt").write_text("outside")
    monkeypatch.setattr(main, "__file__", str(tmp_path / "main.py"))

    transport = ASGITransport(app=main.create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/app.js")).text == "js"
        assert (await client.get("/%2e%2e/outside.txt")).text == "index"
