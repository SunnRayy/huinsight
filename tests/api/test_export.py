from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app


def test_download_ai_context():
    """GET /api/export/ai-context returns markdown file download, read through the request's
    read-only connection (get_db; BACKLOG B14), never a connection of its own."""
    mock_db = MagicMock()
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        with patch("src.api.routes.export.build_context") as mock_ctx, \
             patch("src.api.routes.export.MarkdownContextGenerator") as mock_gen_cls:
            mock_ctx.return_value.headers.return_value = {"X-Reporting-Currency": "CNY"}
            mock_gen_cls.return_value.generate.return_value = "# Fake Markdown Context"

            response = TestClient(app).get("/export/ai-context")

        assert response.status_code == 200
        assert response.headers["content-type"] == "text/markdown; charset=utf-8"
        assert "attachment; filename=Personal_Investment_Analysis_Context_" in response.headers["content-disposition"]
        assert response.text == "# Fake Markdown Context"
        assert mock_gen_cls.call_args.args[0] is mock_db
    finally:
        app.dependency_overrides.clear()
