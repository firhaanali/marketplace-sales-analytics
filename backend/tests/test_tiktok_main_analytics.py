import asyncio
from unittest.mock import AsyncMock, MagicMock

from api.tiktok_oauth import _app_conf
from services.tiktok_client import TikTokClient
from services.tiktok_analytics import _shop_id_analytics


def test_analytics_uses_main_credentials_and_token_namespace():
    assert TikTokClient._kredensial("analytics") == TikTokClient._kredensial("main")
    assert _app_conf("analytics") == _app_conf("main")
    db = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = "main-shop"
    db.execute = AsyncMock(return_value=result)
    assert asyncio.run(_shop_id_analytics(db)) == "main-shop"
    query = db.execute.call_args.args[0]
    assert "tiktok" in query.compile().params.values()
    assert "tiktok_analytics" not in query.compile().params.values()
