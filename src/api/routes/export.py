from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
import io
from datetime import datetime
from src.api.dependencies import get_db
from src.database.connector import DatabaseConnector
from src.services.context_generator import MarkdownContextGenerator
from src.services.money.reporting import ENVELOPE_PAIR, build_context, resolve_choice

router = APIRouter(prefix="/export", tags=["export"])

@router.get("/ai-context")
async def download_ai_context(currency: Optional[str] = Query(None),
                              db: DatabaseConnector = Depends(get_db)):
    """Generate and download Personal_Investment_Analysis_Context_*.md, in the served currency
    (text-outputs-currency.md T12): ``?currency=`` → profile → CNY; the headers state it.

    Read-only through ``get_db`` (BACKLOG B14): a download never holds the writer, and it no longer
    fails while a reader is open. The generator only reads."""
    ctx = build_context(db, resolve_choice(db, currency), usd_ready=True)
    ctx.today_rate(ENVELOPE_PAIR)
    content = MarkdownContextGenerator(db, ctx=ctx).generate()

    filename = f"Personal_Investment_Analysis_Context_{datetime.now().strftime('%Y%m%d')}.md"

    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="text/markdown",
        headers={"Content-Disposition": f"attachment; filename={filename}", **ctx.headers()}
    )
