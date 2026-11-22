import ahocorasick
from rapidfuzz import process, fuzz
from app.telemetry import tracer
from app import database_sqlite
import json
import re

titles = {}

def load_titles():
    all_db_titles = database_sqlite.get_all_titles()
    for title in all_db_titles:
        # titles[title.lower()] = title
        titles[title["title"].lower()] = title["title"]

load_titles()

# Build exact matcher
automaton = ahocorasick.Automaton()

for alias, canonical in titles.items():
    automaton.add_word(alias, (alias, canonical))

automaton.make_automaton()




def extract_titles(query, min_title_length=3):
    with tracer.start_as_current_span("extract_titles") as span:
        span.set_attribute("query", query)
        query = query.lower()
        query = re.sub(r"[^\w\s]", " ", query)
        query = re.sub(r"\s+", " ", query).strip()

        matches = {}

        # Exact matching
        for end, (alias, canonical) in automaton.iter(query):
            start = end - len(alias) + 1

            # Check word boundaries
            if (
                (start == 0 or not query[start - 1].isalnum())
                and
                (end == len(query) - 1
                or not query[end + 1].isalnum())
            ):
                matches[canonical] = 1.0

        # Fuzzy matching as fallback
        if not matches:
            words = query.split()

            for size in range(1, 5):
                for i in range(len(words) - size + 1):
                    phrase = " ".join(words[i:i + size])

                    result = process.extractOne(
                        phrase,
                        titles.keys(),
                        scorer=fuzz.ratio,
                        score_cutoff=85
                    )

                    if result:
                        alias = result[0]
                        canonical = titles[alias]
                        matches[canonical] = (
                            result[1] / 100
                        )

        result = [
            {"title": title, "confidence": score}
            for title, score in matches.items() if len(title) >= min_title_length
        ]

        span.set_attribute("result", json.dumps(result))

    return result
