"""Tests for the ingestion orchestrator module.

Each orchestrator function is tested with mocked service classes
to verify correct wiring: lazy import, instantiation, call, and return type.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.ingestion.result import IngestionResponse


def test_obsidian_orchestrator_maps_one_private_adapter_outcome_to_canonical_response(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import importlib

    from src.config.sources import ObsidianVaultSource, SourcesConfig, use_sources_config
    from src.ingestion.obsidian_adapter import ObsidianAdapterOutcome, ObsidianDiagnostic
    from src.ingestion.orchestrator import ingest_obsidian_vault
    from src.ingestion.registry import configured_source_digest

    secret = "configured-source-key-secret-for-tests"
    source = ObsidianVaultSource(
        vault_id="personal",
        vault_path=str(tmp_path / "vault"),
        ingest_folder="Inbox",
        max_files=20,
    )
    settings_module = importlib.import_module("src.config.settings")
    monkeypatch.setattr(
        settings_module,
        "get_settings",
        lambda: SimpleNamespace(
            get_configured_source_key_secret=lambda: secret,
            get_obsidian_allowed_roots=lambda: (tmp_path,),
            obsidian_compatible_worker=True,
        ),
    )
    database_module = importlib.import_module("src.storage.database")
    session = MagicMock()
    database_context = MagicMock()
    database_context.__enter__.return_value = session
    database_context.__exit__.return_value = False
    monkeypatch.setattr(database_module, "get_db", lambda: database_context)
    outcome = ObsidianAdapterOutcome(
        configured_source_digest="a" * 64,
        source_outcome="partial",
        persisted=2,
        skipped=1,
        failed=1,
        content_ids=(11, 12),
        diagnostics=(ObsidianDiagnostic(code="invalid_frontmatter", path_digest="b" * 64),),
    )
    adapter_module = importlib.import_module("src.ingestion.obsidian_adapter")
    adapter = MagicMock(return_value=outcome)
    monkeypatch.setattr(adapter_module, "ingest_obsidian_vault", adapter)

    with use_sources_config(SourcesConfig(sources=[source])):
        response = ingest_obsidian_vault(max_items=5, force_reprocess=True)

    config = adapter.call_args.args[1]
    assert config.configured_source_digest == configured_source_digest(source, secret=secret)
    assert config.allowed_roots == (tmp_path,)
    assert config.compatible_worker is True
    assert config.scan_limits.max_files == 5
    assert config.scan_limits.max_entries == 10_000
    assert response.command == "ingest.obsidian-vault"
    assert response.source == "obsidian"
    assert response.status == "partial"
    assert response.items_ingested == 2
    assert response.items_skipped == 1
    assert response.items_failed == 1
    assert response.details["content_ids"] == [11, 12]
    assert response.errors[0].code == "invalid_frontmatter"


def _rss_response(n: int) -> IngestionResponse:
    """Helper: build a minimal canonical response for an RSS service mock."""
    return IngestionResponse(
        command="ingest.rss",
        source="rss",
        status="ok",
        items_ingested=n,
    )


class TestIngestGmail:
    """Post-round-4 (2026-05-08): orchestrator wraps the service's bare int into
    the canonical IngestionResponse envelope."""

    @patch("src.ingestion.gmail.GmailContentIngestionService")
    def test_returns_envelope(self, mock_cls):
        from src.ingestion.orchestrator import ingest_gmail

        mock_cls.return_value.ingest_content.return_value = 5
        result = ingest_gmail(query="label:test")
        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.gmail"
        assert result.source == "gmail"
        assert result.status == "ok"
        assert result.items_ingested == 5

    @patch("src.ingestion.gmail.GmailContentIngestionService")
    def test_passes_parameters(self, mock_cls):
        from src.ingestion.orchestrator import ingest_gmail

        mock_service = MagicMock()
        mock_service.ingest_content.return_value = 3
        mock_cls.return_value = mock_service
        after = datetime(2025, 1, 1, tzinfo=UTC)

        result = ingest_gmail(
            query="label:test", max_results=5, after_date=after, force_reprocess=True
        )

        mock_service.ingest_content.assert_called_once_with(
            query="label:test",
            max_results=5,
            before_date=None,
            after_date=after,
            force_reprocess=True,
            label="test",
        )
        assert result.items_ingested == 3
        assert result.source == "gmail"

    @patch("src.ingestion.gmail.GmailContentIngestionService")
    def test_every_label_is_fetched_and_one_failure_stops_no_other(self, mock_cls):
        from src.config.sources import GmailSource, SourcesConfig, use_sources_config
        from src.ingestion.orchestrator import ingest_gmail

        def ingest(*, query, max_results, **_kwargs):
            if query == "label:down":
                raise RuntimeError("no connection")
            return max_results

        mock_cls.return_value.ingest_content.side_effect = ingest
        queries = {"label:a": 5, "label:down": 6, "label:b": 7}
        sources = [GmailSource(query=q, max_results=n) for q, n in queries.items()]
        with use_sources_config(SourcesConfig(sources=sources)):
            result = ingest_gmail()
            assert ingest_gmail(query="label:b").items_ingested == 7
        assert (result.status, result.items_ingested) == ("partial", 12)
        assert [error.url for error in result.errors] == ["label:down"]
        with use_sources_config(SourcesConfig(sources=[sources[1]] * 2)):
            with pytest.raises(RuntimeError):
                ingest_gmail()

    @patch("src.ingestion.gmail.GmailContentIngestionService")
    def test_zero_count_still_ok_status(self, mock_cls):
        """Empty Gmail label returns ``items_ingested=0`` with status='ok' —
        the envelope invariants disallow status='error' without an error signal,
        so a no-op fetch must be 'ok' not 'error'."""
        from src.ingestion.orchestrator import ingest_gmail

        mock_cls.return_value.ingest_content.return_value = 0
        result = ingest_gmail()
        assert result.status == "ok"
        assert result.items_ingested == 0
        assert result.errors == []

    @patch(
        "src.ingestion.gmail.GmailContentIngestionService",
        side_effect=FileNotFoundError("Gmail OAuth token is not available. Run `aca auth gmail`."),
    )
    def test_missing_token_returns_oauth_unavailable_envelope(self, _mock_cls):
        from src.ingestion.orchestrator import ingest_gmail

        result = ingest_gmail()
        assert result.status == "error"
        assert result.items_ingested == 0
        assert result.errors[0].code == "oauth_unavailable"


class TestIngestRss:
    @patch("src.ingestion.rss.RSSContentIngestionService")
    def test_returns_ingestion_response(self, mock_cls):
        from src.ingestion.orchestrator import ingest_rss
        from src.ingestion.result import IngestionResponse

        mock_cls.return_value.ingest_content.return_value = _rss_response(10)
        result = ingest_rss()
        assert isinstance(result, IngestionResponse)
        assert result.items_ingested == 10
        assert result.command == "ingest.rss"
        assert result.status == "ok"

    @patch("src.ingestion.rss.RSSContentIngestionService")
    def test_on_result_callback_receives_ingestion_result(self, mock_cls):
        from src.ingestion.orchestrator import ingest_rss

        ingestion_result = _rss_response(7)
        mock_cls.return_value.ingest_content.return_value = ingestion_result

        callback = MagicMock()
        ingest_rss(on_result=callback)

        callback.assert_called_once_with(ingestion_result)

    @patch("src.ingestion.rss.RSSContentIngestionService")
    def test_on_result_not_called_when_none(self, mock_cls):
        from src.ingestion.orchestrator import ingest_rss

        mock_cls.return_value.ingest_content.return_value = _rss_response(3)
        # Should not raise when on_result is None (default)
        result = ingest_rss()
        assert result.items_ingested == 3

    @patch("src.ingestion.rss.RSSContentIngestionService")
    def test_passes_parameters(self, mock_cls):
        from src.ingestion.orchestrator import ingest_rss

        mock_service = MagicMock()
        mock_service.ingest_content.return_value = _rss_response(0)
        mock_cls.return_value = mock_service
        after = datetime(2025, 1, 1, tzinfo=UTC)

        ingest_rss(max_entries_per_feed=20, after_date=after, force_reprocess=True)

        mock_service.ingest_content.assert_called_once_with(
            max_entries_per_feed=20,
            after_date=after,
            force_reprocess=True,
        )


def _yt_response(command: str, source: str, n: int) -> IngestionResponse:
    return IngestionResponse(
        command=command,  # type: ignore[arg-type]
        source=source,  # type: ignore[arg-type]
        status="ok",
        items_ingested=n,
    )


def test_merge_youtube_envelopes_preserves_source_outcomes_and_omissions() -> None:
    from src.ingestion.orchestrator import _merge_youtube_envelopes

    first = _yt_response("ingest.youtube-playlist", "youtube-playlist", 2)
    first = first.model_copy(
        update={
            "source_outcomes": [
                {
                    "source_key": "src_0123456789abcdefabcd",
                    "status": "ok",
                    "items_ingested": 2,
                    "items_failed": 0,
                    "errors": [],
                    "warnings": [],
                    "errors_omitted": 0,
                    "warnings_omitted": 0,
                }
            ],
            "source_outcomes_omitted": 1,
        }
    )
    second = _yt_response("ingest.youtube-rss", "youtube-rss", 1)
    second = second.model_copy(
        update={
            "source_outcomes": [
                {
                    "source_key": "src_abcdef0123456789abcd",
                    "status": "ok",
                    "items_ingested": 1,
                    "items_failed": 0,
                    "errors": [],
                    "warnings": [],
                    "errors_omitted": 0,
                    "warnings_omitted": 0,
                }
            ],
            "source_outcomes_omitted": 2,
        }
    )

    merged = _merge_youtube_envelopes(
        command="ingest.youtube",
        source="youtube",
        parts=[first, second],
    )

    assert [outcome.source_key for outcome in merged.source_outcomes] == [
        "src_0123456789abcdefabcd",
        "src_abcdef0123456789abcd",
    ]
    assert merged.source_outcomes_omitted == 3


class TestIngestYoutube:
    """YouTube orchestrator tests.

    Service methods are now async and return IngestionResponse envelopes;
    orchestrator bridges via asyncio.run() and merges sub-envelopes via
    ``_merge_youtube_envelopes``. Mocks must use AsyncMock for awaitable
    methods AND return real IngestionResponse instances — returning ints
    masks production bugs where consumers treat the envelope like an int.
    """

    @patch("src.ingestion.youtube.YouTubeRSSIngestionService")
    @patch("src.ingestion.youtube.YouTubeContentIngestionService")
    def test_calls_all_three_methods_across_two_services(self, mock_content_cls, mock_rss_cls):
        from src.ingestion.orchestrator import ingest_youtube

        mock_content = MagicMock()
        mock_content.ingest_all_playlists = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 3)
        )
        mock_content.ingest_channels = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 2)
        )
        mock_content_cls.return_value = mock_content

        mock_rss = MagicMock()
        mock_rss.ingest_all_feeds = AsyncMock(
            return_value=_yt_response("ingest.youtube-rss", "youtube-rss", 1)
        )
        mock_rss_cls.return_value = mock_rss

        result = ingest_youtube()

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.youtube"
        assert result.source == "youtube"
        assert result.items_ingested == 6  # 3 + 2 + 1
        mock_content.ingest_all_playlists.assert_called_once()
        mock_content.ingest_channels.assert_called_once()
        mock_rss.ingest_all_feeds.assert_called_once()

    @patch("src.ingestion.youtube.YouTubeRSSIngestionService")
    @patch("src.ingestion.youtube.YouTubeContentIngestionService")
    def test_returns_ingestion_response(self, mock_content_cls, mock_rss_cls):
        from src.ingestion.orchestrator import ingest_youtube

        mock_content_cls.return_value.ingest_all_playlists = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_content_cls.return_value.ingest_channels = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_rss_cls.return_value.ingest_all_feeds = AsyncMock(
            return_value=_yt_response("ingest.youtube-rss", "youtube-rss", 0)
        )

        result = ingest_youtube()
        assert isinstance(result, IngestionResponse)
        assert result.items_ingested == 0
        assert result.command == "ingest.youtube"

    @patch("src.ingestion.youtube.YouTubeRSSIngestionService")
    @patch("src.ingestion.youtube.YouTubeContentIngestionService")
    def test_passes_use_oauth(self, mock_content_cls, mock_rss_cls):
        from src.ingestion.orchestrator import ingest_youtube

        mock_content_cls.return_value.ingest_all_playlists = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_content_cls.return_value.ingest_channels = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_rss_cls.return_value.ingest_all_feeds = AsyncMock(
            return_value=_yt_response("ingest.youtube-rss", "youtube-rss", 0)
        )

        ingest_youtube(use_oauth=False)

        mock_content_cls.assert_called_once_with(use_oauth=False)

    @patch("src.ingestion.youtube.YouTubeRSSIngestionService")
    @patch("src.ingestion.youtube.YouTubeContentIngestionService")
    def test_passes_parameters_to_all_calls(self, mock_content_cls, mock_rss_cls):
        from src.ingestion.orchestrator import ingest_youtube

        mock_content = MagicMock()
        mock_content.ingest_all_playlists = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_content.ingest_channels = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_content_cls.return_value = mock_content

        mock_rss = MagicMock()
        mock_rss.ingest_all_feeds = AsyncMock(
            return_value=_yt_response("ingest.youtube-rss", "youtube-rss", 0)
        )
        mock_rss_cls.return_value = mock_rss

        after = datetime(2025, 1, 1, tzinfo=UTC)
        ingest_youtube(max_videos=20, after_date=after, force_reprocess=True)

        mock_content.ingest_all_playlists.assert_called_once_with(
            max_videos_per_playlist=20,
            after_date=after,
            force_reprocess=True,
        )
        mock_content.ingest_channels.assert_called_once_with(
            max_videos_per_channel=20,
            after_date=after,
            force_reprocess=True,
        )
        mock_rss.ingest_all_feeds.assert_called_once_with(
            max_entries_per_feed=20,
            after_date=after,
            force_reprocess=True,
        )

    @patch("src.ingestion.youtube.YouTubeRSSIngestionService")
    @patch("src.ingestion.youtube.YouTubeContentIngestionService")
    def test_merges_errors_and_warnings_across_subenvelopes(self, mock_content_cls, mock_rss_cls):
        """Errors from the playlist and RSS sub-envelopes are concatenated.

        Without this preservation, a single failed feed inside the RSS
        sub-envelope would be invisible to the consumer of the combined
        ``ingest.youtube`` envelope, since the orchestrator merges counts
        before returning.
        """
        from src.ingestion.orchestrator import ingest_youtube
        from src.ingestion.result import IngestionError

        playlist_resp = IngestionResponse(
            command="ingest.youtube-playlist",
            source="youtube-playlist",
            status="partial",
            items_ingested=2,
            errors=[IngestionError(code="oauth_unavailable", message="private")],
        )
        rss_resp = IngestionResponse(
            command="ingest.youtube-rss",
            source="youtube-rss",
            status="partial",
            items_ingested=1,
            errors=[IngestionError(code="feed_ingest_error", message="500")],
        )
        # Inner playlist response (before merge with channels) needs to be
        # returnable from each service call separately.
        mock_content_cls.return_value.ingest_all_playlists = AsyncMock(return_value=playlist_resp)
        mock_content_cls.return_value.ingest_channels = AsyncMock(
            return_value=_yt_response("ingest.youtube-playlist", "youtube-playlist", 0)
        )
        mock_rss_cls.return_value.ingest_all_feeds = AsyncMock(return_value=rss_resp)

        result = ingest_youtube()

        assert result.command == "ingest.youtube"
        assert result.items_ingested == 3  # 2 + 0 + 1
        assert len(result.errors) == 2
        codes = {e.code for e in result.errors}
        assert codes == {"oauth_unavailable", "feed_ingest_error"}
        assert result.status == "partial"


def _podcast_response(n: int) -> IngestionResponse:
    """Helper: build a minimal canonical response for a Podcast service mock."""
    return IngestionResponse(
        command="ingest.podcast",
        source="podcast",
        status="ok",
        items_ingested=n,
    )


class TestIngestPodcast:
    @patch("src.ingestion.podcast.PodcastContentIngestionService")
    def test_returns_envelope(self, mock_cls):
        from src.ingestion.orchestrator import ingest_podcast

        mock_cls.return_value.ingest_all_feeds.return_value = _podcast_response(4)
        result = ingest_podcast()
        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.podcast"
        assert result.source == "podcast"
        assert result.items_ingested == 4
        assert result.status == "ok"

    @patch("src.ingestion.podcast.PodcastContentIngestionService")
    def test_passes_parameters(self, mock_cls):
        from src.ingestion.orchestrator import ingest_podcast

        mock_service = MagicMock()
        mock_service.ingest_all_feeds.return_value = _podcast_response(0)
        mock_cls.return_value = mock_service
        after = datetime(2025, 1, 1, tzinfo=UTC)

        ingest_podcast(max_entries_per_feed=5, after_date=after, force_reprocess=True)

        mock_service.ingest_all_feeds.assert_called_once_with(
            max_entries_per_feed=5,
            after_date=after,
            force_reprocess=True,
        )


def _substack_response(n: int) -> IngestionResponse:
    return IngestionResponse(
        command="ingest.substack",
        source="substack",
        status="ok",
        items_ingested=n,
    )


class TestIngestSubstack:
    @patch("src.ingestion.substack.SubstackContentIngestionService")
    def test_returns_ingestion_response(self, mock_cls):
        from src.ingestion.orchestrator import ingest_substack

        mock_cls.return_value.ingest_content.return_value = _substack_response(6)
        result = ingest_substack()
        assert isinstance(result, IngestionResponse)
        assert result.items_ingested == 6
        assert result.command == "ingest.substack"

    @patch("src.ingestion.substack.SubstackContentIngestionService")
    def test_calls_close_on_success(self, mock_cls):
        from src.ingestion.orchestrator import ingest_substack

        mock_service = MagicMock()
        mock_service.ingest_content.return_value = _substack_response(2)
        mock_cls.return_value = mock_service

        ingest_substack()

        mock_service.close.assert_called_once()

    @patch("src.ingestion.substack.SubstackContentIngestionService")
    def test_calls_close_on_exception(self, mock_cls):
        from src.ingestion.orchestrator import ingest_substack

        mock_service = MagicMock()
        mock_service.ingest_content.side_effect = RuntimeError("API error")
        mock_cls.return_value = mock_service

        with pytest.raises(RuntimeError, match="API error"):
            ingest_substack()

        mock_service.close.assert_called_once()

    @patch("src.ingestion.substack.SubstackContentIngestionService")
    def test_never_accepts_a_session_cookie_argument(self, mock_cls):
        from src.ingestion.orchestrator import ingest_substack

        mock_cls.return_value.ingest_content.return_value = _substack_response(0)

        with pytest.raises(TypeError):
            ingest_substack(session_cookie="test-cookie")  # type: ignore[call-arg]
        ingest_substack()

        mock_cls.assert_called_once_with()

    @patch("src.ingestion.substack.SubstackContentIngestionService")
    def test_passes_parameters(self, mock_cls):
        from src.ingestion.orchestrator import ingest_substack

        mock_service = MagicMock()
        mock_service.ingest_content.return_value = _substack_response(0)
        mock_cls.return_value = mock_service
        after = datetime(2025, 1, 1, tzinfo=UTC)

        ingest_substack(max_entries_per_source=15, after_date=after, force_reprocess=True)

        mock_service.ingest_content.assert_called_once_with(
            max_entries_per_source=15,
            after_date=after,
            force_reprocess=True,
        )


# ---------------------------------------------------------------------------
# Scholar variants — multi-source (ingest_scholar), single paper
# (ingest_scholar_paper), reference traversal (ingest_scholar_refs).
# Each test mocks at the service-class level (post-PR-#147 boundary):
# patches go on src.ingestion.scholar.* / src.services.reference_extractor.*.
# ---------------------------------------------------------------------------


def _scholar_search_result(
    *,
    ingested: int = 0,
    skipped_dup: int = 0,
    skipped_filter: int = 0,
    failed: int = 0,
):
    """Build a ScholarSearchResult-shaped mock for service-method returns."""
    from src.ingestion.scholar import ScholarSearchResult

    return ScholarSearchResult(
        source_name="test-source",
        query="test",
        papers_found=ingested + skipped_dup + skipped_filter + failed,
        papers_ingested=ingested,
        papers_skipped_duplicate=skipped_dup,
        papers_skipped_filter=skipped_filter,
        papers_failed=failed,
    )


class TestIngestScholar:
    @patch("src.ingestion.scholar.ScholarContentIngestionService")
    @patch("src.config.sources.load_sources_config")
    def test_returns_envelope_with_aggregated_counts(self, mock_load, mock_cls):
        from src.ingestion.orchestrator import ingest_scholar

        # Two enabled sources contributing to the aggregation.
        source_a = MagicMock(name="source_a", enabled=True)
        source_b = MagicMock(name="source_b", enabled=True)
        mock_load.return_value.get_scholar_sources.return_value = [source_a, source_b]

        mock_service = MagicMock()
        mock_service.ingest_from_search = AsyncMock(
            side_effect=[
                _scholar_search_result(ingested=4, skipped_dup=1, skipped_filter=2),
                _scholar_search_result(ingested=3, failed=1),
            ]
        )
        mock_service.close = AsyncMock()
        mock_cls.return_value = mock_service

        result = ingest_scholar()

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.scholar"
        assert result.source == "scholar"
        # 4 + 3 ingested; (1 dup + 2 filter) + 0 = 3 skipped; 0 + 1 failed
        assert result.items_ingested == 7
        assert result.items_skipped == 3
        assert result.items_failed == 1
        # Status is partial because items_ingested>0 and items_failed>0.
        assert result.status == "partial"
        mock_service.close.assert_awaited_once()

    @patch("src.ingestion.scholar.ScholarContentIngestionService")
    @patch("src.config.sources.load_sources_config")
    def test_source_exception_becomes_error_entry(self, mock_load, mock_cls):
        from src.ingestion.orchestrator import ingest_scholar

        bad = MagicMock(name="bad", enabled=True)
        bad.name = "bad-source"
        mock_load.return_value.get_scholar_sources.return_value = [bad]

        mock_service = MagicMock()
        mock_service.ingest_from_search = AsyncMock(side_effect=RuntimeError("boom"))
        mock_service.close = AsyncMock()
        mock_cls.return_value = mock_service

        result = ingest_scholar()

        assert result.status == "error"
        assert result.items_ingested == 0
        assert len(result.errors) == 1
        assert result.errors[0].code == "scholar_source_error"
        assert "boom" in result.errors[0].message

    @patch("src.config.sources.load_sources_config")
    def test_no_sources_returns_ok_envelope(self, mock_load):
        from src.ingestion.orchestrator import ingest_scholar

        mock_load.return_value.get_scholar_sources.return_value = []
        result = ingest_scholar()

        assert isinstance(result, IngestionResponse)
        assert result.status == "ok"
        assert result.items_ingested == 0


def _scholar_paper_result(
    *,
    paper_id: str | None = "p1",
    ingested: bool = True,
    already_exists: bool = False,
    refs_ingested: int = 0,
    error: str | None = None,
):
    from src.ingestion.scholar import ScholarPaperResult

    return ScholarPaperResult(
        identifier="DOI:10.1/x",
        paper_id=paper_id,
        ingested=ingested,
        already_exists=already_exists,
        refs_ingested=refs_ingested,
        error=error,
    )


class TestIngestScholarPaper:
    @patch("src.ingestion.scholar.ScholarContentIngestionService")
    def test_returns_envelope_with_details(self, mock_cls):
        from src.ingestion.orchestrator import ingest_scholar_paper

        mock_service = MagicMock()
        mock_service.ingest_paper = AsyncMock(
            return_value=_scholar_paper_result(ingested=True, refs_ingested=3)
        )
        mock_service.close = AsyncMock()
        mock_cls.return_value = mock_service

        result = ingest_scholar_paper(identifier="DOI:10.1/x", with_refs=True)

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.scholar-paper"
        assert result.source == "scholar_paper"
        # 1 (seed paper) + 3 (refs) = 4 total
        assert result.items_ingested == 4
        assert result.details["with_refs"] is True
        assert result.details["refs_ingested"] == 3
        assert result.details["paper_id"] == "p1"

    @patch("src.ingestion.scholar.ScholarContentIngestionService")
    def test_already_exists_classified_as_skipped(self, mock_cls):
        from src.ingestion.orchestrator import ingest_scholar_paper

        mock_service = MagicMock()
        mock_service.ingest_paper = AsyncMock(
            return_value=_scholar_paper_result(ingested=False, already_exists=True)
        )
        mock_service.close = AsyncMock()
        mock_cls.return_value = mock_service

        result = ingest_scholar_paper(identifier="DOI:10.1/x")

        assert result.items_ingested == 0
        assert result.items_skipped == 1
        assert result.status == "ok"

    @patch("src.ingestion.scholar.ScholarContentIngestionService")
    def test_error_field_populates_errors(self, mock_cls):
        from src.ingestion.orchestrator import ingest_scholar_paper

        mock_service = MagicMock()
        mock_service.ingest_paper = AsyncMock(
            return_value=_scholar_paper_result(ingested=False, error="Paper not found")
        )
        mock_service.close = AsyncMock()
        mock_cls.return_value = mock_service

        result = ingest_scholar_paper(identifier="DOI:10.1/x")

        assert result.status == "error"
        assert len(result.errors) == 1
        assert result.errors[0].code == "scholar_paper_error"


class TestIngestScholarRefs:
    # Orchestrator imports `ReferenceExtractor` from the back-compat shim at
    # src/ingestion/reference_extractor.py, which re-exports from
    # src/services/reference_extractor.py. The shim has its own module-level
    # binding established at import time, so patching the source module
    # doesn't reach the orchestrator's view of the symbol. Patch the shim.
    @patch("src.ingestion.reference_extractor.ReferenceExtractor")
    def test_returns_envelope_with_papers_ingested_in_details(self, mock_cls):
        """scholar-refs uses the reserved ``papers_ingested`` key in details
        per the result.py registry, even though items_ingested carries the
        same number — preserves the legacy CLI JSON consumer's expectations."""
        from src.ingestion.orchestrator import ingest_scholar_refs
        from src.services.reference_extractor import ReferenceExtractionResult

        mock_extractor = MagicMock()
        mock_extractor.ingest_extracted_references = AsyncMock(
            return_value=ReferenceExtractionResult(
                content_scanned=10,
                references_found=8,
                references_resolved=6,
                references_unresolved=2,
                papers_ingested=5,
                papers_skipped_duplicate=1,
            )
        )
        mock_extractor.close = AsyncMock()
        mock_cls.return_value = mock_extractor

        result = ingest_scholar_refs(dry_run=False)

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.scholar-refs"
        assert result.source == "scholar-refs"
        assert result.items_ingested == 5
        assert result.items_skipped == 1
        assert result.details["papers_ingested"] == 5
        assert result.details["content_scanned"] == 10
        assert result.details["references_found"] == 8
        assert result.details["dry_run"] is False


# ---------------------------------------------------------------------------
# arXiv variants — multi-source (ingest_arxiv) and single paper
# (ingest_arxiv_paper). Service methods here are sync, so plain MagicMock
# (no AsyncMock) suffices.
# ---------------------------------------------------------------------------


def _arxiv_ingestion_result(
    *,
    ingested: int = 0,
    updated: int = 0,
    enriched: int = 0,
    skipped_dup: int = 0,
    failed: int = 0,
    errors: list[str] | None = None,
):
    from src.ingestion.arxiv import ArxivIngestionResult

    return ArxivIngestionResult(
        source_name="test",
        query="test",
        papers_found=ingested + updated + enriched + skipped_dup + failed,
        papers_ingested=ingested,
        papers_updated_version=updated,
        papers_enriched_scholar=enriched,
        papers_skipped_duplicate=skipped_dup,
        papers_failed=failed,
        errors=errors or [],
    )


class TestIngestArxiv:
    @patch("src.ingestion.arxiv.ArxivContentIngestionService")
    @patch("src.config.sources.load_sources_config")
    def test_returns_envelope_aggregating_three_landed_categories(self, mock_load, mock_cls):
        """Ingested + updated_version + enriched_scholar all roll up into items_ingested,
        because each represents content that landed in (or refreshed) the DB.
        """
        from src.ingestion.orchestrator import ingest_arxiv

        s1 = MagicMock(enabled=True, max_entries=None, pdf_extraction=True)
        mock_load.return_value.get_arxiv_sources.return_value = [s1]

        mock_service = MagicMock()
        mock_service.ingest_from_search.return_value = _arxiv_ingestion_result(
            ingested=3, updated=1, enriched=2, skipped_dup=4, failed=0
        )
        mock_cls.return_value = mock_service

        result = ingest_arxiv()

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.arxiv"
        assert result.source == "arxiv"
        # 3 ingested + 1 updated + 2 enriched = 6 items_ingested
        assert result.items_ingested == 6
        assert result.items_skipped == 4
        assert result.status == "ok"

    @patch("src.ingestion.arxiv.ArxivContentIngestionService")
    @patch("src.config.sources.load_sources_config")
    def test_per_paper_errors_become_ingestion_errors(self, mock_load, mock_cls):
        from src.ingestion.orchestrator import ingest_arxiv

        s1 = MagicMock(enabled=True, max_entries=None, pdf_extraction=True)
        mock_load.return_value.get_arxiv_sources.return_value = [s1]

        mock_service = MagicMock()
        mock_service.ingest_from_search.return_value = _arxiv_ingestion_result(
            ingested=1, failed=2, errors=["2301.x: parse failed", "2301.y: HTTP 503"]
        )
        mock_cls.return_value = mock_service

        result = ingest_arxiv()

        # Status="partial": some items landed, some failed.
        assert result.status == "partial"
        assert result.items_ingested == 1
        assert result.items_failed == 2
        assert len(result.errors) == 2
        assert all(e.code == "arxiv_paper_error" for e in result.errors)

    @patch("src.ingestion.arxiv.ArxivContentIngestionService")
    @patch("src.config.sources.load_sources_config")
    def test_no_pdf_flips_pdf_extraction_on_all_sources(self, mock_load, mock_cls):
        from src.ingestion.orchestrator import ingest_arxiv

        s1 = MagicMock(enabled=True, max_entries=None, pdf_extraction=True)
        s2 = MagicMock(enabled=True, max_entries=None, pdf_extraction=True)
        mock_load.return_value.get_arxiv_sources.return_value = [s1, s2]

        mock_service = MagicMock()
        mock_service.ingest_from_search.return_value = _arxiv_ingestion_result(ingested=0)
        mock_cls.return_value = mock_service

        ingest_arxiv(no_pdf=True)

        assert s1.pdf_extraction is False
        assert s2.pdf_extraction is False


def _arxiv_paper_result(
    *,
    arxiv_id: str | None = "2301.12345",
    ingested: bool = True,
    already_exists: bool = False,
    version_updated: bool = False,
    error: str | None = None,
):
    from src.ingestion.arxiv import ArxivPaperResult

    return ArxivPaperResult(
        identifier="2301.12345",
        arxiv_id=arxiv_id,
        ingested=ingested,
        already_exists=already_exists,
        version_updated=version_updated,
        error=error,
    )


class TestIngestArxivPaperOrch:
    @patch("src.ingestion.arxiv.ArxivContentIngestionService")
    def test_returns_envelope_with_arxiv_id_in_details(self, mock_cls):
        from src.ingestion.orchestrator import ingest_arxiv_paper

        mock_service = MagicMock()
        mock_service.ingest_paper.return_value = _arxiv_paper_result(
            ingested=True, version_updated=True
        )
        mock_cls.return_value = mock_service

        result = ingest_arxiv_paper(identifier="2301.12345")

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.arxiv-paper"
        assert result.source == "arxiv_paper"
        assert result.items_ingested == 1
        assert result.details["arxiv_id"] == "2301.12345"
        assert result.details["version_updated"] is True

    @patch("src.ingestion.arxiv.ArxivContentIngestionService")
    def test_close_called_on_exception(self, mock_cls):
        from src.ingestion.orchestrator import ingest_arxiv_paper

        mock_service = MagicMock()
        mock_service.ingest_paper.side_effect = RuntimeError("API error")
        mock_cls.return_value = mock_service

        with pytest.raises(RuntimeError, match="API error"):
            ingest_arxiv_paper(identifier="2301.12345")

        mock_service.close.assert_called_once()


class TestIngestUrl:
    """Round-4 migration: URLIngestResult dataclass replaced with the canonical
    envelope. New URLs surface as ``items_ingested=1``; duplicates as
    ``items_skipped=1`` (a row already existed, nothing new landed). The
    ``details`` dict carries the legacy flat keys for consumers like the MCP
    wrapper that still emit a flat content_id/status/duplicate shape.
    """

    def _stub_db_session(self, existing=None):
        """Build a stub get_db() context manager.

        ``existing`` controls the duplicate-check query: pass an object with
        ``.id`` to simulate a row already in the DB; pass None for the
        fresh-URL path.
        """
        from contextlib import contextmanager

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing
        db.add = MagicMock()
        db.commit = MagicMock()

        # When the orchestrator calls db.refresh(content), assign the
        # newly-created Content an id so the envelope details carry it.
        def _refresh(content):
            content.id = 123

        db.refresh = MagicMock(side_effect=_refresh)

        @contextmanager
        def _get_db():
            yield db

        return _get_db, db

    def test_fresh_url_returns_items_ingested(self):
        from src.ingestion.orchestrator import ingest_url

        get_db, _ = self._stub_db_session(existing=None)

        with (
            patch("src.storage.database.get_db", get_db),
            patch("src.services.url_extractor.URLExtractor") as mock_extractor_cls,
        ):
            mock_extractor = MagicMock()
            mock_extractor.extract_content = AsyncMock(return_value=None)
            mock_extractor_cls.return_value = mock_extractor

            result = ingest_url(url="https://example.com/article")

        assert isinstance(result, IngestionResponse)
        assert result.command == "ingest.url"
        assert result.source == "url"
        assert result.status == "ok"
        assert result.items_ingested == 1
        assert result.items_skipped == 0
        assert result.details["content_id"] == 123
        assert result.details["status"] == "queued"
        assert result.details["duplicate"] is False
        assert result.details["url"] == "https://example.com/article"

    def test_duplicate_url_returns_items_skipped(self):
        from src.ingestion.orchestrator import ingest_url

        existing = MagicMock()
        existing.id = 99
        get_db, _ = self._stub_db_session(existing=existing)

        with patch("src.storage.database.get_db", get_db):
            result = ingest_url(url="https://example.com/already-saved")

        # Duplicate path returns early — no extractor call needed
        assert result.items_ingested == 0
        assert result.items_skipped == 1
        assert result.status == "ok"
        assert result.details["content_id"] == 99
        assert result.details["status"] == "exists"
        assert result.details["duplicate"] is True

    def test_extraction_failure_returns_partial_with_error(self):
        """Review finding #3: extraction failure after row commit.

        The Content row is committed BEFORE extraction runs; if extraction
        raises, the row exists in PENDING state in the DB. The envelope
        must reflect this as ``items_ingested=1`` (a row landed) plus an
        IngestionError, yielding ``status='partial'`` — NOT ``status='error'``
        with ``items_ingested=0``, which would misrepresent the DB state.
        """
        from src.ingestion.orchestrator import ingest_url

        get_db, _ = self._stub_db_session(existing=None)

        with (
            patch("src.storage.database.get_db", get_db),
            patch("src.services.url_extractor.URLExtractor") as mock_extractor_cls,
        ):
            mock_extractor = MagicMock()
            mock_extractor.extract_content = AsyncMock(side_effect=RuntimeError("network timeout"))
            mock_extractor_cls.return_value = mock_extractor

            result = ingest_url(url="https://example.com/network-fail")

        assert result.status == "partial"
        assert result.items_ingested == 1  # the row IS in the DB
        assert len(result.errors) == 1
        assert result.errors[0].code == "extraction_failed"
        assert "network timeout" in result.errors[0].message
        assert result.errors[0].url == "https://example.com/network-fail"
        # Details still describe the queued row so a re-run can pick it up
        assert result.details["content_id"] == 123
        assert result.details["status"] == "queued"
        assert result.details["duplicate"] is False


def _files_response_fixture(*, ingested: int, results, errors=None, items_failed: int = 0):
    """Helper for asserting the canonical files envelope shape."""
    return ingested, results, errors or [], items_failed


class TestIngestFiles:
    """Round-4 migration: per-file loop moved from CLI into orchestrator. Each
    failing file becomes an ``IngestionError`` entry with ``url=str(path)``;
    each successful file produces a ``details.results`` row used by the rich-mode
    summary table.
    """

    def test_all_files_succeed(self, tmp_path):
        from src.ingestion.orchestrator import ingest_files

        f1 = tmp_path / "a.md"
        f2 = tmp_path / "b.md"
        f1.write_text("aaa")
        f2.write_text("bbb")

        content1 = MagicMock(id=1, title="A")
        content2 = MagicMock(id=2, title="B")

        with patch("src.ingestion.files.FileContentIngestionService") as mock_svc_cls:
            svc = MagicMock()
            svc.ingest_file = AsyncMock(side_effect=[content1, content2])
            mock_svc_cls.return_value = svc

            result = ingest_files(paths=[f1, f2])

        assert result.command == "ingest.files"
        assert result.source == "files"
        assert result.status == "ok"
        assert result.items_ingested == 2
        assert result.items_failed == 0
        assert result.errors == []
        results_detail = result.details["results"]
        assert len(results_detail) == 2
        assert results_detail[0]["content_id"] == 1
        assert results_detail[1]["content_id"] == 2

    def test_missing_file_becomes_error_entry(self, tmp_path):
        """File-not-found surfaces as IngestionError(code='file_not_found')."""
        from src.ingestion.orchestrator import ingest_files

        missing = tmp_path / "absent.md"

        result = ingest_files(paths=[missing])

        assert result.status == "error"
        assert result.items_ingested == 0
        assert result.items_failed == 1
        assert len(result.errors) == 1
        assert result.errors[0].code == "file_not_found"
        assert str(missing) in result.errors[0].url

    def test_partial_status_when_one_succeeds_one_fails(self, tmp_path):
        """Status='partial' invariant: items_ingested>0 AND failure signal."""
        from src.ingestion.orchestrator import ingest_files

        good = tmp_path / "good.md"
        good.write_text("ok")
        missing = tmp_path / "missing.md"

        with patch("src.ingestion.files.FileContentIngestionService") as mock_svc_cls:
            svc = MagicMock()
            svc.ingest_file = AsyncMock(return_value=MagicMock(id=42, title="Good"))
            mock_svc_cls.return_value = svc

            result = ingest_files(paths=[good, missing])

        assert result.status == "partial"
        assert result.items_ingested == 1
        assert result.items_failed == 1
        assert len(result.errors) == 1
        assert result.errors[0].code == "file_not_found"

    def test_parse_error_becomes_file_ingest_error(self, tmp_path):
        """Service-raised exceptions surface as code='file_ingest_error'."""
        from src.ingestion.orchestrator import ingest_files

        f = tmp_path / "broken.md"
        f.write_text("...")

        with patch("src.ingestion.files.FileContentIngestionService") as mock_svc_cls:
            svc = MagicMock()
            svc.ingest_file = AsyncMock(side_effect=ValueError("unsupported format"))
            mock_svc_cls.return_value = svc

            result = ingest_files(paths=[f])

        assert result.status == "error"
        assert result.items_failed == 1
        assert result.errors[0].code == "file_ingest_error"
        assert "unsupported format" in result.errors[0].message
        assert result.errors[0].url == str(f)
