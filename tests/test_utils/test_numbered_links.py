"""Links shown to a model by number."""

import pytest

from src.utils.numbered_links import address_of, number_links


def test_each_address_gets_one_number():
    text = (
        "![logo](https://a.example/logo.png) [One](https://a.example/x?id=1), see "
        'https://b.example/y. [Again](https://a.example/x?id=1 "title") '
        "[![pic](https://a.example/p.png)](https://c.example)"
    )
    assert number_links(text) == (
        ' [One](#1), see #2. [Again](#1 "title") [](#3)',
        ["https://a.example/x?id=1", "https://b.example/y", "https://c.example"],
    )


@pytest.mark.parametrize(
    ("number", "address"),
    [
        (1, "a"),
        ("#2", "b"),
        ("2", "b"),
        (0, None),
        (3, None),
        (-1, None),
        (None, None),
        ("https://made.up", None),
        ([1], None),
        (True, None),
    ],
)
def test_only_links_of_the_text_count(number, address):
    assert address_of(number, ["a", "b"]) == address
