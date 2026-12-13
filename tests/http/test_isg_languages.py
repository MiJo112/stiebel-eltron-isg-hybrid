"""Every value is found in every ISG UI language, at the same row as in German.

The fixture holds the table headings and row labels of two installations as
the ISG shows them in each of its UI languages. Tables and rows are in the same
order in every language, so the German row of a value tells where it is in the
other languages.
"""

from html import escape
import json
from pathlib import Path

import pytest

from custom_components.stiebel_eltron_isg.http.isg_labels import DE, SUPPORTED_LANGUAGES
from custom_components.stiebel_eltron_isg.http.isg_values import (
    ALL_DESCRIPTIONS,
    parse_tables,
)

FIXTURE = Path(__file__).parent / "fixtures" / "isg_labels_by_language.json"
PLANTS = {
    key: value
    for key, value in json.loads(FIXTURE.read_text(encoding="utf-8")).items()
    if not key.startswith("_")
}
# The ISG shows the same label on two rows here, so neither row can be told
# apart: (plant, language, key).
AMBIGUOUS_ON_THE_ISG = {
    ("air_injection", "POLSKI", "superheat_ze_target"),
    ("air_injection", "POLSKI", "superheat_ze_actual"),
}
LOCATED = [
    description for description in ALL_DESCRIPTIONS if description.value_fn is None
]


def _render(tables: list) -> str:
    """Render the tables of one page, each row valued with its position."""
    html = []
    for table_index, (heading, rows) in enumerate(tables):
        cells = "".join(
            f'<tr><td class="key">{escape(label)}</td>'
            f'<td class="value">{table_index}.{row_index}</td></tr>'
            for row_index, label in enumerate(rows)
        )
        html.append(f"<table><tr><th>{escape(heading)}</th></tr>{cells}</table>")
    return f"<html><body>{''.join(html)}</body></html>"


def _pages(plant: str, language: str) -> dict:
    return {
        page: parse_tables(_render(tables))
        for page, tables in PLANTS[plant][language].items()
    }


@pytest.mark.parametrize("plant", sorted(PLANTS))
@pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
def test_values_found_at_the_german_row(plant: str, language: str) -> None:
    """Each value of the German pages is read from the same row in every language."""
    german = _pages(plant, DE)
    translated = _pages(plant, language)
    found = 0
    for description in LOCATED:
        expected = description.find_raw(description.key, german, DE)
        if expected is None or (plant, language, description.key) in (
            AMBIGUOUS_ON_THE_ISG
        ):
            continue
        found += 1
        actual = description.find_raw(description.key, translated, language)
        assert actual == expected, (description.key, language, actual, expected)
    assert found > 30


def test_every_language_was_captured() -> None:
    """The fixture covers each language the integration knows."""
    for plant in PLANTS.values():
        assert set(plant) == set(SUPPORTED_LANGUAGES)
