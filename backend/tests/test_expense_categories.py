"""Toda a categoria que o prompt de leitura de faturas propõe tem de existir na lista do ecrã."""
import re
from pathlib import Path

import expenses


def test_prompt_categories_are_selectable():
    source = Path(expenses.__file__).read_text(encoding="utf-8")
    offered = re.search(r'"category": "uma de: ([^"]+)"', source).group(1)
    assert set(c.strip() for c in offered.split(",")) <= set(expenses.CATEGORIES)
