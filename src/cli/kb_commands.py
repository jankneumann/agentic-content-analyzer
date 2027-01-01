"""CLI commands for the knowledge base.

Provides ``aca kb`` command group for compiling, listing, showing,
querying, and linting topics in the knowledge base.

Read commands (list, show, index, query) route through the HTTP API when
the active profile targets a remote backend, so they reflect production
data instead of the local DB. Under a local profile — or with an explicit
``--direct`` — they call the KnowledgeBaseService directly. Write/build
commands (compile, lint) remain direct-only and are refused under a remote
profile by ``guard_remote_backend``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any

import typer
from rich.console import Console
from rich.table import Table

from src.cli.output import (
    guard_remote_backend,
    is_direct_mode,
    is_json_mode,
    is_remote_backend,
    output_result,
)

if TYPE_CHECKING:
    from src.cli.api_client import ApiClient

app = typer.Typer(help="Knowledge base management.")


def _get_db() -> Any:
    """Open a synchronous DB session (returns the get_db context manager)."""
    from src.storage.database import get_db

    return get_db()


def _route_to_api() -> bool:
    """True when reads should go over HTTP to the remote backend.

    Under a remote profile the local DB is the wrong data source (split-brain),
    so read commands fetch from the prod API instead. An explicit ``--direct``
    opts back out — and is then refused by ``guard_remote_backend`` rather than
    silently hitting local data.
    """
    return is_remote_backend() and not is_direct_mode()


@contextmanager
def _api_client() -> Iterator[ApiClient]:
    """Yield an ApiClient and always close it."""
    from src.cli.api_client import get_api_client

    client = get_api_client()
    try:
        yield client
    finally:
        client.close()


# ---------------------------------------------------------------------------
# compile
# ---------------------------------------------------------------------------


@app.command("compile")
def compile_kb(
    full: Annotated[
        bool,
        typer.Option(
            "--full",
            help="Recompile all active topics regardless of last_compiled_at.",
        ),
    ] = False,
    topic: Annotated[
        str | None,
        typer.Option("--topic", "-t", help="Recompile a single topic by slug."),
    ] = None,
) -> None:
    """Compile the knowledge base from theme analyses, summaries, and content."""
    guard_remote_backend("kb compile")
    from src.services.knowledge_base import (
        KBCompileLockError,
        KnowledgeBaseService,
    )

    console = Console()

    async def _run() -> dict:
        with _get_db() as db:
            service = KnowledgeBaseService(db)
            if full:
                result = await service.compile_full()
            elif topic:
                result = await service.compile_topic(topic)
            else:
                result = await service.compile()
            return result.to_dict()

    try:
        summary = asyncio.run(_run())
    except KBCompileLockError as exc:
        if is_json_mode():
            output_result({"error": str(exc), "code": "compile_in_progress"}, success=False)
        else:
            console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(2) from exc
    except Exception as exc:
        if is_json_mode():
            output_result({"error": str(exc)}, success=False)
        else:
            console.print(f"[red]Compile failed:[/red] {exc}")
        raise typer.Exit(1) from exc

    if is_json_mode():
        output_result(summary)
        return

    console.print(
        f"[green]Compile complete:[/green] "
        f"found={summary['topics_found']} "
        f"compiled={summary['topics_compiled']} "
        f"skipped={summary['topics_skipped']} "
        f"failed={summary['topics_failed']}"
    )
    if summary["merge_candidates"]:
        console.print(f"[yellow]Merge candidates:[/yellow] {len(summary['merge_candidates'])}")


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


@app.command("list")
def list_topics(
    category: Annotated[
        str | None,
        typer.Option("--category", "-c", help="Filter by category."),
    ] = None,
    trend: Annotated[
        str | None,
        typer.Option("--trend", help="Filter by trend (emerging, growing, etc.)."),
    ] = None,
    status: Annotated[
        str | None,
        typer.Option("--status", help="Filter by status (active, draft, stale, archived)."),
    ] = None,
    limit: Annotated[
        int,
        typer.Option("--limit", "-n", help="Maximum number of topics to show."),
    ] = 50,
) -> None:
    """List topics in the knowledge base."""
    console = Console()

    if _route_to_api():
        with _api_client() as client:
            rows = client.kb_list_topics(category=category, trend=trend, status=status, limit=limit)
        topic_dicts = [
            {
                "slug": r.get("slug"),
                "name": r.get("name"),
                "category": r.get("category"),
                "trend": r.get("trend"),
                "status": r.get("status"),
                "mention_count": r.get("mention_count", 0),
                "relevance_score": r.get("relevance_score", 0.0),
                "article_version": None,
                "last_compiled_at": r.get("last_compiled_at"),
            }
            for r in rows
        ]
    else:
        guard_remote_backend("kb list")
        from src.models.topic import Topic, TopicStatus

        with _get_db() as db:
            query = db.query(Topic)
            # Default to ACTIVE topics unless --status is given
            if status:
                query = query.filter(Topic.status == status)
            else:
                query = query.filter(Topic.status == TopicStatus.ACTIVE)
            if category:
                query = query.filter(Topic.category == category)
            if trend:
                query = query.filter(Topic.trend == trend)

            topics = query.order_by(Topic.relevance_score.desc().nullslast()).limit(limit).all()

            topic_dicts = [
                {
                    "slug": t.slug,
                    "name": t.name,
                    "category": t.category,
                    "trend": t.trend,
                    "status": str(t.status),
                    "mention_count": t.mention_count,
                    "relevance_score": t.relevance_score,
                    "article_version": t.article_version,
                    "last_compiled_at": (
                        t.last_compiled_at.isoformat() if t.last_compiled_at else None
                    ),
                }
                for t in topics
            ]

    if is_json_mode():
        output_result({"topics": topic_dicts, "count": len(topic_dicts)})
        return

    if not topic_dicts:
        console.print("[yellow]No topics found.[/yellow]")
        return

    table = Table(title=f"Knowledge Base Topics ({len(topic_dicts)})")
    table.add_column("Slug", style="cyan")
    table.add_column("Name", style="white")
    table.add_column("Category")
    table.add_column("Trend")
    table.add_column("Status")
    table.add_column("Mentions", justify="right")
    table.add_column("Relevance", justify="right")

    for t in topic_dicts:
        table.add_row(
            t["slug"],
            t["name"],
            t["category"] or "",
            t["trend"] or "",
            t["status"],
            str(t["mention_count"]),
            f"{t['relevance_score']:.2f}",
        )

    console.print(table)


# ---------------------------------------------------------------------------
# show
# ---------------------------------------------------------------------------


@app.command("show")
def show_topic(
    slug: Annotated[str, typer.Argument(help="Topic slug.")],
) -> None:
    """Show a topic's compiled article and metadata."""
    console = Console()

    if _route_to_api():
        import httpx

        try:
            with _api_client() as client:
                topic_dict = client.kb_get_topic(slug)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                if is_json_mode():
                    output_result({"error": f"Topic not found: {slug}"}, success=False)
                else:
                    console.print(f"[red]Topic not found:[/red] {slug}")
                raise typer.Exit(1) from exc
            raise
    else:
        guard_remote_backend("kb show")
        from src.models.topic import Topic

        with _get_db() as db:
            topic = db.query(Topic).filter_by(slug=slug).first()
            if topic is None:
                if is_json_mode():
                    output_result({"error": f"Topic not found: {slug}"}, success=False)
                else:
                    console.print(f"[red]Topic not found:[/red] {slug}")
                raise typer.Exit(1)

            topic_dict = {
                "slug": topic.slug,
                "name": topic.name,
                "category": topic.category,
                "status": str(topic.status),
                "trend": topic.trend,
                "summary": topic.summary,
                "article_md": topic.article_md,
                "article_version": topic.article_version,
                "relevance_score": topic.relevance_score,
                "novelty_score": topic.novelty_score,
                "mention_count": topic.mention_count,
                "source_content_ids": topic.source_content_ids,
                "related_topic_ids": topic.related_topic_ids,
                "last_compiled_at": (
                    topic.last_compiled_at.isoformat() if topic.last_compiled_at else None
                ),
                "compilation_model": topic.compilation_model,
            }

    if is_json_mode():
        output_result(topic_dict)
        return

    console.print(f"\n[bold cyan]{topic_dict['name']}[/bold cyan]")
    console.print(f"  slug: {topic_dict['slug']}")
    console.print(f"  status: {topic_dict['status']}")
    console.print(f"  category: {topic_dict['category']}")
    console.print(f"  trend: {topic_dict['trend']}")
    console.print(f"  version: {topic_dict['article_version']}")
    console.print(
        f"  scores: relevance={topic_dict['relevance_score']:.2f}, "
        f"novelty={topic_dict['novelty_score']:.2f}, "
        f"mentions={topic_dict['mention_count']}"
    )
    console.print()
    if topic_dict["article_md"]:
        console.print(topic_dict["article_md"])
    else:
        console.print("[yellow](no compiled article yet)[/yellow]")


# ---------------------------------------------------------------------------
# index
# ---------------------------------------------------------------------------


@app.command("index")
def show_index(
    category: Annotated[
        str | None,
        typer.Option("--category", "-c", help="Show category-specific index."),
    ] = None,
) -> None:
    """Show the master KB index (or a category index)."""
    console = Console()

    index_type = f"category_{category}" if category else "master"

    if _route_to_api():
        with _api_client() as client:
            data = client.kb_index(category)
        content = data.get("content") or ""
        if not content:
            if is_json_mode():
                output_result(
                    {
                        "index_type": data.get("index_type", index_type),
                        "content": "",
                        "exists": False,
                    }
                )
            else:
                console.print(
                    f"[yellow]No index found for type:[/yellow] {data.get('index_type', index_type)}\n"
                    "Run [bold]aca kb compile[/bold] first."
                )
            return
        result = {
            "index_type": data.get("index_type", index_type),
            "content": content,
            "generated_at": data.get("generated_at"),
            "exists": True,
        }
    else:
        guard_remote_backend("kb index")
        from src.models.topic import KBIndex

        with _get_db() as db:
            index = db.query(KBIndex).filter_by(index_type=index_type).first()
            if index is None:
                if is_json_mode():
                    output_result({"index_type": index_type, "content": "", "exists": False})
                else:
                    console.print(
                        f"[yellow]No index found for type:[/yellow] {index_type}\n"
                        "Run [bold]aca kb compile[/bold] first."
                    )
                return

            result = {
                "index_type": index.index_type,
                "content": index.content,
                "generated_at": index.generated_at.isoformat(),
                "exists": True,
            }

    if is_json_mode():
        output_result(result)
    else:
        console.print(result["content"])


# ---------------------------------------------------------------------------
# query (Q&A)
# ---------------------------------------------------------------------------


@app.command("query")
def query_kb(
    question: Annotated[str, typer.Argument(help="Question to answer.")],
    file_back: Annotated[
        bool,
        typer.Option(
            "--file-back",
            help="File the answer as a TopicNote on each referenced topic.",
        ),
    ] = False,
) -> None:
    """Answer a question against the compiled KB."""
    console = Console()

    async def _run() -> dict:
        from src.services.kb_qa import KBQAService

        with _get_db() as db:
            service = KBQAService(db)
            return await service.query(question, file_back=file_back)

    try:
        if _route_to_api():
            with _api_client() as client:
                result = client.kb_query(question, file_back=file_back)
        else:
            guard_remote_backend("kb query")
            result = asyncio.run(_run())
    except typer.Exit:
        raise
    except Exception as exc:
        if is_json_mode():
            output_result({"error": str(exc)}, success=False)
        else:
            console.print(f"[red]Q&A failed:[/red] {exc}")
        raise typer.Exit(1) from exc

    if is_json_mode():
        output_result(result)
        return

    answer = result.get("answer") or ""
    if not answer:
        console.print(
            "[yellow]No relevant KB content for this question.[/yellow]\n"
            "Try [bold]aca search[/bold] to query raw content instead."
        )
        return

    console.print(f"\n[bold cyan]Answer:[/bold cyan]\n{answer}\n")
    refs = result.get("topics") or []
    if refs:
        console.print(f"[dim]Referenced topics:[/dim] {', '.join(refs)}")
    if result.get("truncated"):
        console.print("[dim](additional topics omitted from context)[/dim]")


# ---------------------------------------------------------------------------
# lint
# ---------------------------------------------------------------------------


@app.command("lint")
def lint_kb(
    fix: Annotated[
        bool,
        typer.Option(
            "--fix",
            help="Apply automatic fixes (e.g., mark stale topics as stale).",
        ),
    ] = False,
) -> None:
    """Run KB health checks and emit a markdown report."""
    guard_remote_backend("kb lint")
    from src.services.kb_health import KBHealthService

    console = Console()

    with _get_db() as db:
        service = KBHealthService(db)
        result = service.lint_fix() if fix else service.lint()

    if is_json_mode():
        output_result(result)
        return

    if "report_md" in result:
        console.print(result["report_md"])
    if fix and "fixed_count" in result:
        console.print(f"\n[green]Fixed:[/green] {result['fixed_count']} topics")


# ---------------------------------------------------------------------------
# propose-themes
# ---------------------------------------------------------------------------


@app.command("propose-themes")
def propose_themes(
    after: Annotated[
        datetime, typer.Option("--after", formats=["%Y-%m-%d"], help="First day of summaries.")
    ],
    before: Annotated[
        datetime, typer.Option("--before", formats=["%Y-%m-%d"], help="Day after the last one.")
    ],
    replace: Annotated[
        bool,
        typer.Option("--replace", help="Discard a proposed list, including your edits to it."),
    ] = False,
) -> None:
    """Propose a theme list from existing summaries, to edit and approve in the web app."""
    guard_remote_backend("kb propose-themes")
    from src.services.theme_proposal import ThemeProposalError, propose_theme_list

    try:
        result = asyncio.run(propose_theme_list(after, before, replace=replace))
    except ThemeProposalError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    if is_json_mode():
        output_result(result)
        return
    typer.echo(
        f"Proposed {result['themes']} themes in {result['groups']} groups and "
        f"{result['areas']} areas, from {result['names']} names."
    )
    typer.echo(
        f"Left out: {result['clusters_left_out']} clusters that fit no theme, "
        f"{result['rare_clusters_not_shown']} rare ones over the limit."
    )
    typer.echo("Edit and approve the list in the web app under Theme List.")


@app.command("propose-areas")
def propose_theme_areas() -> None:
    """Propose the areas Data & Knowledge, Tech Industry and Media & Telecom for your theme list."""
    guard_remote_backend("kb propose-areas")
    from src.services.theme_areas import propose_areas
    from src.storage.database import get_db

    with get_db() as db:
        added = propose_areas(db)
        db.commit()

    if is_json_mode():
        output_result({"proposed": added.themes, "already_listed": added.known})
        return
    typer.echo(
        f"Proposed {len(added.themes)} themes; {len(added.known)} names were in use already."
    )
    typer.echo("Edit and approve them in the web app under Theme List.")


# ---------------------------------------------------------------------------
# compare-models
# ---------------------------------------------------------------------------


@app.command("compare-models")
def compare_theme_models(
    model: Annotated[
        list[str] | None,
        typer.Option("--model", help="Only this model; can be repeated. Default: all candidates."),
    ] = None,
    apply: Annotated[
        bool, typer.Option("--apply", help="Store the thresholds and use the model it picks.")
    ] = False,
) -> None:
    """Compare the theme matching models with your answers under Theme Questions.

    Sends the summaries of the articles in question to every model it compares.
    """
    guard_remote_backend("kb compare-models")
    from src.services.theme_comparison import ThemeComparisonError, compare_models, report_lines

    try:
        result = asyncio.run(compare_models(model, apply=apply))
    except ThemeComparisonError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    if is_json_mode():
        output_result(result)
        return
    typer.echo("\n".join(report_lines(result)))


# ---------------------------------------------------------------------------
# export-links, compare-link-models
# ---------------------------------------------------------------------------


@app.command("export-links")
def export_links() -> None:
    """Write the articles under Link Questions as JSON, for scripts/weave_links.py.

    The output has their titles and summaries, but not your answers.
    """
    guard_remote_backend("kb export-links")
    from src.services.link_comparison import weave_input
    from src.services.theme_comparison import ThemeComparisonError

    try:
        with _get_db() as db:
            typer.echo(json.dumps(weave_input(db)))
    except ThemeComparisonError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc


@app.command("compare-link-models")
def compare_link_models_command(
    weave: Annotated[
        typer.FileText | None,
        typer.Option("--weave", help="Answers of scripts/weave_links.py; - reads them from stdin."),
    ] = None,
    model: Annotated[
        list[str] | None,
        typer.Option("--model", help="Only this model; can be repeated. Default: all candidates."),
    ] = None,
) -> None:
    """Compare the models that could find links between articles with your answers.

    Sends the summaries of the articles under Link Questions to every connected model it
    compares. Weave runs on its own, see scripts/weave_links.py. Changes nothing.
    """
    guard_remote_backend("kb compare-link-models")
    from src.services.link_comparison import compare_link_models, link_report_lines
    from src.services.theme_comparison import ThemeComparisonError

    try:
        result = asyncio.run(compare_link_models(model, json.load(weave) if weave else None))
    except ThemeComparisonError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc

    if is_json_mode():
        output_result(result)
        return
    typer.echo("\n".join(link_report_lines(result)))


# ---------------------------------------------------------------------------
# match-themes
# ---------------------------------------------------------------------------


@app.command("match-themes")
def match_themes(
    after: Annotated[
        datetime, typer.Option("--after", formats=["%Y-%m-%d"], help="First day of summaries.")
    ],
    before: Annotated[
        datetime, typer.Option("--before", formats=["%Y-%m-%d"], help="Day after the last one.")
    ],
) -> None:
    """Match the articles summarized in a period to your themes and show the result.

    New articles are matched after every summary run. This catches up on earlier ones;
    articles that are matched already are only shown.
    """
    guard_remote_backend("kb match-themes")
    from src.services.theme_matching import match_articles, overview, overview_lines

    done = asyncio.run(match_articles(after, before))
    with _get_db() as db:
        result = overview(db, after, before)
    if is_json_mode():
        output_result({"matched": done.matched, "failed": done.failed, **result})
        return
    typer.echo("\n".join(overview_lines(result)))
    typer.echo(f"\nMatched {done.matched} articles now, {done.failed} failed.")
    if done.error:
        typer.echo(f"One of the errors: {done.error}", err=True)


# ---------------------------------------------------------------------------
# news-report
# ---------------------------------------------------------------------------


@app.command("news-report")
def news_report(
    after: Annotated[
        datetime, typer.Option("--after", formats=["%Y-%m-%d"], help="First day of roundups.")
    ],
    before: Annotated[
        datetime, typer.Option("--before", formats=["%Y-%m-%d"], help="Day after the last one.")
    ],
    same_news: Annotated[
        float | None,
        typer.Option("--same-news", min=0, max=1, help="Similarity from which items are joined."),
    ] = None,
) -> None:
    """Show which news from roundups would be read in the original, as Markdown.

    Adds no articles. Opens up to 300 tracking links a day to see where they lead, which
    tells the newsletters that they were clicked.
    """
    guard_remote_backend("kb news-report")
    from src.services.news_ranking import SAME_NEWS
    from src.services.news_report import build_report, report_text

    cutoff = SAME_NEWS if same_news is None else same_news
    with _get_db() as db:
        report = asyncio.run(build_report(db, after, before, cutoff))
    text = report_text(report)
    if is_json_mode():
        output_result({"report": text})
        return
    typer.echo(text)
