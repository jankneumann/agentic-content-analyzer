"""Which news from roundups to read in the original."""

from datetime import date

import numpy as np

from src.services.news_ranking import Item, rank_days, suggest_websites


def item(topic, issue, day=1, address=None, title=None):
    """An item of the issue "Daily 1"; the same topic means the same text."""
    return Item(
        content_id=hash((issue, day)),
        publication=issue.split()[0],
        day=date(2026, 12, day),
        title=title or topic,
        address=address and f"https://{address}",
    ), topic


def rank(*entries, interest=None, **options):
    topics = sorted({topic for _, topic in entries})
    vectors = np.array([np.eye(len(topics))[topics.index(topic)] for _, topic in entries])
    return rank_days(
        [i for i, _ in entries],
        vectors,
        [(interest or {}).get(topic, 0) for _, topic in entries],
        options.pop("stored", {}),
        **options,
    )


def chosen(day):
    return [news.title for news in day.chosen]


def test_news_in_more_publications_comes_first():
    (day,), news = rank(
        item("once", "Daily", address="a.example/1"),
        item("fits", "Daily", address="a.example/2"),
        item("often", "Daily", address="a.example/3"),
        item("often", "Weekly", address="b.example/3"),  # Another report of it
        interest={"fits": 0.9},
        per_day=2,
    )
    assert chosen(day) == ["often", "fits"]
    assert (day.issues, day.items, day.news, day.repeated, day.candidates) == (2, 4, 3, 1, 3)
    assert len(news) == 3


def test_repeats_in_one_publication_count_once():
    (_, second), _ = rank(
        item("own", "Daily", day=1),
        item("own", "Daily", day=2, address="a.example/1"),
        item("other", "Weekly", day=2, address="b.example/1"),
        interest={"other": 0.5},
    )
    assert chosen(second) == ["other", "own"]


def test_one_issue_does_not_repeat_itself_but_one_link_is_one_article():
    _, news = rank(item("same", "Daily"), item("same", "Daily"))
    assert len(news) == 2
    _, news = rank(
        item("x", "Daily", address="a.example"), item("y", "Weekly", address="a.example")
    )
    assert len(news) == 1


def test_nothing_is_chosen_twice_or_when_stored():
    days, _ = rank(
        item("new", "Daily", day=1, address="a.example/new"),
        item("old", "Daily", day=1, address="a.example/old"),
        item("text only", "Daily", day=1),
        item("new", "Weekly", day=2, address="b.example/new"),
        stored={"https://a.example/old": 7},
    )
    assert [chosen(day) for day in days] == [["new"], []]
    assert (days[0].stored, days[0].without_link) == (1, 1)


def test_what_misses_the_cut_can_move_up_for_three_days():
    entries = [
        item("late", "Daily", day=1, address="a.example/late"),
        item("first", "Daily", day=1, address="a.example/first"),
        item("late", "Weekly", day=3, address="b.example/late"),
        item("today", "Weekly", day=3, address="b.example/today"),
    ]
    interest = {"first": 0.9, "today": 0.8}
    days, _ = rank(*entries, interest=interest, per_day=1)
    assert [chosen(day) for day in days] == [["first"], ["late"]]

    entries[2] = item("late", "Weekly", day=4, address="b.example/late")
    _, news = rank(*entries, interest=interest, per_day=1)
    assert len([n for n in news if n.title == "late"]) == 2


def test_a_day_shows_what_was_known_then():
    (first, _), (news,) = rank(
        item("m", "A", day=1, address="press.example/m", title="OpenAI ships a model"),
        item("m", "B", day=2, address="openai.com/m"),
    )
    (chosen_then,) = first.chosen
    assert (chosen_then.address, chosen_then.publications) == ("https://press.example/m", ["A"])
    assert (news.address, news.publications) == ("https://openai.com/m", ["A", "B"])


def test_the_site_the_news_is_about_is_read():
    _, (news,) = rank(
        item("m", "A", address="press.example/open-ai", title="OpenAI ships a model"),
        item("m", "B", address="press.example/open-ai"),
        item("m", "C", address="openai.com/index/model"),
        item("m", "D", address="x.com/openai/1"),
    )
    assert news.address == "https://openai.com/index/model"


def test_close_texts_show_how_they_were_judged():
    vectors = np.array([[1, 0], [0.8, 0.6]])
    items = [item("one", "Daily")[0], item("two", "Weekly")[0]]
    _, (one, two) = rank_days(items, vectors, [0, 0], {}, same_news=0.9)
    assert (round(two.closest[0], 2), two.closest[1]) == (0.8, one)
    _, (news,) = rank_days(items, vectors, [0, 0], {}, same_news=0.7)
    assert [(round(value, 2), i.title) for value, i in news.joined_at] == [(0.8, "two")]


def test_websites_to_consider():
    links = [
        item("a", "Daily", address="blog.example/1"),
        item("b", "Weekly", address="blog.example/2"),
        item("c", "Daily", address="once.example/1"),
        item("d", "Weekly", address="once.example/1"),
        item("e", "Daily", address="feeds.known.example/1"),
        item("f", "Weekly", address="feeds.known.example/2"),
        item("g", "Daily", address="github.com/1"),
        item("h", "Weekly", address="github.com/2"),
    ]
    (website,) = suggest_websites([i for i, _ in links], {"known.example"})
    assert (website.site, website.publications, website.articles) == (
        "blog.example",
        ["Daily", "Weekly"],
        2,
    )


def test_only_given_days_choose_and_earlier_choices_count():
    days, _ = rank(
        item("before", "Daily", day=1, address="a.example/1"),
        item("left over", "Daily", day=1, address="a.example/2"),
        item("before", "Weekly", day=2, address="b.example/1"),
        per_day={date(2026, 12, 2): 5},
        chosen_before={"https://a.example/1": date(2026, 12, 1)},
    )
    assert [chosen(day) for day in days] == [[], ["left over"]]


def test_left_over_news_is_chosen_on_a_day_without_roundups():
    days, _ = rank(
        item("first", "Daily", day=1, address="a.example/1"),
        item("left over", "Daily", day=1, address="a.example/2"),
        interest={"first": 0.9},
        per_day={date(2026, 12, 1): 1, date(2026, 12, 2): 1},
    )
    assert [chosen(day) for day in days] == [["first"], ["left over"]]
