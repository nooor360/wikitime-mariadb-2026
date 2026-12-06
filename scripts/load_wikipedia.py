"""
WikiTime: Wikipedia Revision Importer

Imports real Wikipedia revisions into MariaDB.

Application time represents Wikipedia's historical timeline.
System time represents MariaDB's own record history.
"""

import getpass
import json
import os

from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pymysql
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent

DATA_FILE = PROJECT_ROOT / "data" / "wiki_snapshot.json"
load_dotenv(PROJECT_ROOT / ".env")


def parse_timestamp(value):
    """Convert a Wikipedia UTC timestamp to a datetime."""

    parsed = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if parsed.utcoffset() is None:
        raise ValueError("Wikipedia timestamp must include a timezone")

    return parsed.astimezone(timezone.utc).replace(
        tzinfo=None
    )


def load_dataset():
    """Read the previously downloaded Wikipedia dataset."""

    with DATA_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def main():

    dataset = load_dataset()

    cutoff = parse_timestamp(dataset["cutoff_utc"])

    print("WikiTime Wikipedia Importer")
    print("---------------------------")

    # Interactive use remains supported. Automated setup can use the
    # same private .env file as the Streamlit app and integration tests.
    password = os.getenv("WIKITIME_DB_PASSWORD") or getpass.getpass(
        "Enter your WikiTime loader password: "
    )

    connection = pymysql.connect(
        host="127.0.0.1",
        port=int(os.getenv("WIKITIME_DB_PORT", "3307")),
        user="wikitime_loader",
        password=password,
        database="wikitime",
        charset="utf8mb4",
        autocommit=False,
    )

    inserted = 0
    already_present = 0
    zero_length = 0

    try:
        with connection.cursor() as cursor:

            cursor.execute(
                "SET time_zone = '+00:00'"
            )

            for article in dataset["articles"]:

                article_id = int(article["article_id"])
                title = article["title"]

                source_url = (
                    "https://en.wikipedia.org/wiki/"
                    + quote(
                        title.replace(" ", "_"),
                        safe="()_",
                    )
                )

                cursor.execute(
                    """
                    INSERT INTO wiki_articles
                        (article_id, title, source_url)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        title = VALUES(title),
                        source_url = VALUES(source_url)
                    """,
                    (article_id, title, source_url),
                )

                revisions = sorted(
                    article["revisions"],
                    key=lambda revision: (
                        parse_timestamp(
                            revision["timestamp"]
                        ),
                        int(revision["revision_id"]),
                    ),
                )

                print(f"\nImporting: {title}")

                for index, revision in enumerate(revisions):

                    valid_from = parse_timestamp(
                        revision["timestamp"]
                    )

                    if index + 1 < len(revisions):

                        valid_to = min(
                            parse_timestamp(
                                revisions[index + 1]["timestamp"]
                            ),
                            cutoff,
                        )

                    else:
                        valid_to = cutoff

                    # Skip zero-length and out-of-snapshot periods.
                    if valid_from >= valid_to:
                        zero_length += 1
                        continue

                    revision_id = int(
                        revision["revision_id"]
                    )

                    values = (
                        article_id,
                        revision.get("editor_name"),
                        revision.get("edit_comment"),
                        revision["content"],
                        valid_from,
                        valid_to,
                    )

                    cursor.execute(
                        """
                        SELECT
                            article_id,
                            editor_name,
                            edit_comment,
                            content,
                            valid_from,
                            valid_to
                        FROM wiki_revisions
                        WHERE revision_id = %s
                        """,
                        (revision_id,),
                    )

                    existing = cursor.fetchone()

                    if existing is not None:

                        if existing != values:
                            raise ValueError(
                                "Existing revision differs "
                                f"from imported data: {revision_id}"
                            )

                        already_present += 1
                        continue

                    cursor.execute(
                        """
                        INSERT INTO wiki_revisions (
                            revision_id,
                            article_id,
                            editor_name,
                            edit_comment,
                            content,
                            valid_from,
                            valid_to
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s
                        )
                        """,
                        (revision_id, *values),
                    )

                    inserted += 1

        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()

    print("\nImport complete!")
    print(f"New revisions: {inserted}")
    print(f"Already present: {already_present}")
    print(f"Zero-length periods skipped: {zero_length}")


if __name__ == "__main__":
    main()
