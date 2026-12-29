"""Areas added to an approved theme list, as proposals the reader edits and approves."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from src.models.topic import ThemeGroup, Topic, TopicStatus, theme_name_key
from src.services.theme_list import ThemeListService

# Area, group, theme and its definition
AREAS: dict[str, dict[str, dict[str, str]]] = {
    "Data & Knowledge": {
        "Knowledge Representation": {
            "Ontologies": "Formal models of the concepts of a field and how they relate.",
            "Knowledge graphs": "Building and using graphs of entities and their relations.",
            "Semantic layers": "Shared business definitions between data and the tools or agents that use it.",
            "Taxonomies and metadata standards": "Controlled vocabularies, schemas and standards that describe data.",
        },
        "Data Storage": {
            "Lakehouses and table formats": "Open table formats such as Iceberg and Delta, and platforms built on them.",
            "Databases": "Relational, analytical, document and graph databases.",
            "Vector databases": "Storing and searching embeddings.",
        },
        "Data Engineering": {
            "Data pipelines": "Moving and transforming data, including orchestration and ETL.",
            "Streaming data": "Processing events as they arrive.",
            "Data quality": "Testing, monitoring and contracts that keep data correct.",
        },
        "Data Management": {
            "Data governance": "Ownership, access, privacy and policies for data.",
            "Data catalogs": "Finding and documenting data, including lineage.",
            "Data products": "Data built and run as a product, including data mesh.",
            "Data strategy": "How organizations invest in data and get value from it.",
        },
    },
    "Tech Industry": {
        "Companies & Markets": {
            "Big Tech strategy": "Strategy and competition of the large technology companies.",
            "Startups and venture capital": "Founding, funding and acquisitions of technology companies.",
            "Tech earnings and valuations": "Financial results and market value of technology companies.",
            "Tech workforce": "Hiring, layoffs and working conditions in technology companies.",
        },
        "Platforms & Products": {
            "Social media": "Social networks, their products, policies and effects.",
            "Consumer devices": "Phones, wearables, computers and other hardware for consumers.",
            "Creator economy": "Earning money with content on online platforms.",
        },
        "Policy & Society": {
            "Tech regulation and antitrust": "Laws, court cases and regulators that affect technology companies.",
            "Online privacy": "How companies and governments collect and use personal data.",
        },
    },
    "Media & Telecom": {
        "Streaming & Entertainment": {
            "Streaming services": "Strategy, prices, bundles and subscribers of video streaming.",
            "Content production and rights": "Making, licensing and paying for films, series and other content.",
            "Sports media rights": "Buying, selling and showing live sports.",
        },
        "Media Business": {
            "Advertising and ad tech": "Advertising markets, connected TV advertising and measurement.",
            "Media mergers": "Mergers, spin-offs and restructuring of media companies.",
            "News and publishing": "Business models of news organizations and publishers.",
        },
        "Networks": {
            "Broadband": "Cable, fiber and fixed wireless internet access.",
            "Mobile networks": "Mobile operators, 5G and 6G, and bundles with broadband.",
        },
    },
}


@dataclass
class Added:
    themes: list[str] = field(default_factory=list)
    known: list[str] = field(default_factory=list)  # Names that lead to a theme already


def propose_areas(db: Session) -> Added:
    """Add what is missing. Names in use stay where they are, retired ones included."""
    service = ThemeListService(db)
    result = Added()
    # Retiring a theme frees its name, but it must not come back
    retired = {
        theme_name_key(topic.name)
        for topic in db.query(Topic.name).filter(
            Topic.on_theme_list.is_(True), Topic.status == TopicStatus.ARCHIVED
        )
    }
    for area_name, groups in AREAS.items():
        for group_name, themes in groups.items():
            missing = {}
            for name, definition in themes.items():
                if theme_name_key(name) in retired or service.owner_of(name):
                    result.known.append(name)
                else:
                    missing[name] = definition
            if not missing:
                continue
            area = _group(service, area_name, None)
            group = _group(service, group_name, area.id)
            for name, definition in missing.items():
                service.create_theme(
                    name, definition=definition, group_id=group.id, status=TopicStatus.PROPOSED
                )
                result.themes.append(name)
    return result


def _group(service: ThemeListService, name: str, area_id: int | None) -> ThemeGroup:
    for group in service.db.query(ThemeGroup).filter(
        ThemeGroup.area_id.is_not_distinct_from(area_id)
    ):
        if theme_name_key(group.name) == theme_name_key(name):
            return group
    return service.create_group(name, area_id)
