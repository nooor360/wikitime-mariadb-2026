"""
WikiTime: Wikipedia Revision Downloader

Downloads real revision histories using the MediaWiki API.
The results are saved as JSON for reproducible database imports.
"""

import json
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


API_URL = "https://en.wikipedia.org/w/api.php"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_FILE = PROJECT_ROOT / "data" / "wiki_snapshot.json"

# Fixed cutoff: makes the historical selection reproducible.
CUTOFF = "2026-11-30T00:00:00Z"

REVISIONS_PER_ARTICLE = 12

ARTICLES = [
    "MariaDB",
    "Herman Hollerith",
    "Relational database",
    "SQL",
    "IBM",
    "Bremen",
]

USER_AGENT = (
    "WikiTimeStudentProject/0.1 "
    "(https://github.com/nooor360/wikitime-mariadb-2026; "
    "educational database project)"
)


def fetch_article(title):
    """Download historical revisions for one Wikipedia article."""

    parameters = {
        "action": "query",
        "prop": "revisions",
        "titles": title,
        "rvprop": "ids|timestamp|user|comment|content",
        "rvslots": "main",
        "rvlimit": REVISIONS_PER_ARTICLE,
        "rvdir": "older",
        "rvstart": CUTOFF,
        "redirects": "1",
        "formatversion": "2",
        "format": "json",
        "maxlag": "5",
    }

    url = API_URL + "?" + urlencode(parameters)

    request = Request(
        url,
        headers={"User-Agent": USER_AGENT},
    )

    with urlopen(request, timeout=45) as response:
        result = json.load(response)

    if "error" in result:
        raise RuntimeError(
            f"Wikipedia API error: {result['error']}"
        )

    page = result["query"]["pages"][0]

    if page.get("missing"):
        raise ValueError(f"Article not found: {title}")

    revisions = []

    for revision in page.get("revisions", []):
        content = (
            revision.get("slots", {})
            .get("main", {})
            .get("content")
        )

        if not isinstance(content, str):
            raise ValueError(
                f"Revision {revision.get('revid')} "
                "has unavailable content."
            )

        revisions.append({
            "revision_id": revision["revid"],
            "timestamp": revision["timestamp"],
            "editor_name": revision.get("user"),
            "edit_comment": revision.get("comment"),
            "content": content,
        })

    if not revisions:
        raise ValueError(
            f"No revisions returned for {title}"
        )

    return {
        "article_id": page["pageid"],
        "title": page["title"],
        "revisions": revisions,
    }


def main():
    print("Starting WikiTime Wikipedia download...\n")

    dataset = {
        "source": API_URL,
        "cutoff_utc": CUTOFF,
        "articles": [],
    }

    for title in ARTICLES:
        print(f"Downloading: {title}")

        article = fetch_article(title)

        dataset["articles"].append(article)

        print(
            f"  Retrieved {len(article['revisions'])} revisions."
        )

        time.sleep(0.5)

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with OUTPUT_FILE.open(
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            dataset,
            file,
            ensure_ascii=False,
            indent=2,
        )

    total_revisions = sum(
        len(article["revisions"])
        for article in dataset["articles"]
    )

    print("\nDownload complete!")
    print(f"Articles: {len(dataset['articles'])}")
    print(f"Revisions: {total_revisions}")
    print(f"Saved to: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()