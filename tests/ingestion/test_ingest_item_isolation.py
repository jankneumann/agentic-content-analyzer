"""One item that cannot be stored must not take the others with it."""

from __future__ import annotations

import importlib
from contextlib import nullcontext
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.orm import Session

from src.ingestion.gmail import ContentData, GmailContentIngestionService
from src.models.chunk import DocumentChunk
from src.models.content import Content, ContentSource
from src.services import indexing


def _message(name: str, *, markdown: str = "Body", author: str = "a") -> ContentData:
    return ContentData(
        source_type=ContentSource.GMAIL,
        source_id=f"isolation-{name}",
        title=name,
        author=author,
        published_date=datetime(2026, 12, 10, tzinfo=UTC),
        markdown_content=markdown,
        content_hash=name,
        raw_content="",
        raw_format="html",
        parser_used="test",
    )


def _ingest(session: Session, messages: list[ContentData]):
    service = GmailContentIngestionService.__new__(GmailContentIngestionService)
    service.client = MagicMock()
    service.client.fetch_content.return_value = messages
    with patch("src.ingestion.gmail.get_db", lambda: nullcontext(session)):
        return service.ingest_content()


def _stored(session: Session) -> set[str]:
    rows = session.query(Content.title).filter(Content.source_id.like("isolation-%"))
    return {title for (title,) in rows}


def test_an_item_that_cannot_be_stored_keeps_the_ones_before_it(db_session: Session) -> None:
    # The author column holds 500 characters.
    response = _ingest(
        db_session, [_message("first"), _message("bad", author="x" * 501), _message("last")]
    )

    assert _stored(db_session) == {"first", "last"}
    assert response.items_ingested == 2
    assert response.items_failed == 1


def test_a_failed_index_write_keeps_the_item(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def write_unstorable_chunk(content: Content, db: Session) -> None:
        db.add(DocumentChunk(content_id=content.id, chunk_text="t", chunk_index=None))
        db.flush()

    monkeypatch.setattr(indexing, "_index_content_impl", write_unstorable_chunk)

    response = _ingest(db_session, [_message("first"), _message("second")])

    assert _stored(db_session) == {"first", "second"}
    assert response.items_failed == 0


def test_a_paragraph_styled_as_a_heading_is_indexed(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = MagicMock(side_effect=RuntimeError("no embeddings in this test"))
    monkeypatch.setattr("src.services.embedding.get_embedding_provider", provider)

    _ingest(db_session, [_message("long", markdown=f"## {'word ' * 200}\n\nBody text")])

    content = db_session.query(Content).filter_by(source_id="isolation-long").one()
    chunks = db_session.query(DocumentChunk).filter_by(content_id=content.id).all()
    assert chunks
    assert all(len(chunk.heading_text or "") <= 500 for chunk in chunks)


@pytest.mark.parametrize(
    ("module", "service_name"),
    [
        ("src.ingestion.blog_scraper", "BlogContentIngestionService"),
        ("src.ingestion.huggingface_papers", "HuggingFacePapersContentIngestionService"),
    ],
)
def test_scraped_items_are_stored_independently(
    db_session: Session, module: str, service_name: str
) -> None:
    service_class = getattr(importlib.import_module(module), service_name)
    service = service_class.__new__(service_class)
    items = [_message("first"), _message("bad", author="x" * 501), _message("last")]

    with patch(f"{module}.get_db", lambda: nullcontext(db_session)):
        stored, failures = service._persist_contents(items)

    assert _stored(db_session) == {"first", "last"}
    assert stored == 2
    assert len(failures) == 1
