"""
WikiTime: Interactive Wikipedia Time Machine

Explore Wikipedia revision history using MariaDB's
application-time periods and system-versioned tables.
"""

import os

from datetime import datetime, time, timedelta
from pathlib import Path

import mwparserfromhell
import pymysql
import streamlit as st

from dotenv import load_dotenv


# --------------------------------------------------
# Configuration
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent

load_dotenv(PROJECT_ROOT / ".env")

st.set_page_config(
    page_title="WikiTime | Wikipedia Time Machine",
    page_icon="⏳",
    layout="wide",
)


# --------------------------------------------------
# Database connection
# --------------------------------------------------

def execute_query(sql, parameters=()):
    """Execute a parameterized read query."""

    connection = pymysql.connect(
        host="127.0.0.1",
        port=3307,
        user="wikitime_loader",
        password=os.getenv("WIKITIME_DB_PASSWORD"),
        database="wikitime",
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=8,
        read_timeout=20,
    )

    try:
        with connection.cursor() as cursor:

            cursor.execute(
                "SET time_zone = '+00:00'"
            )

            cursor.execute(sql, parameters)

            return cursor.fetchall()

    finally:
        connection.close()


# --------------------------------------------------
# Database queries
# --------------------------------------------------

@st.cache_data(ttl=30)
def get_articles():
    """Return articles and their historical coverage."""

    return execute_query(
        """
        SELECT
            a.article_id,
            a.title,
            COUNT(r.revision_id) AS revision_count,
            MIN(r.valid_from) AS first_revision,
            MAX(r.valid_to) AS coverage_end
        FROM wiki_articles AS a
        JOIN wiki_revisions AS r
            ON a.article_id = r.article_id
        GROUP BY
            a.article_id,
            a.title
        ORDER BY a.title
        """
    )


@st.cache_data(ttl=30)
def get_revisions(article_id):
    """Return the revision timeline of an article."""

    return execute_query(
        """
        SELECT
            revision_id,
            editor_name,
            edit_comment,
            valid_from,
            valid_to
        FROM wiki_revisions
        WHERE article_id = %s
        ORDER BY valid_from DESC
        """,
        (article_id,),
    )


AS_OF_SQL = """
SELECT
    revision_id,
    article_id,
    editor_name,
    edit_comment,
    content,
    valid_from,
    valid_to
FROM wiki_revisions
WHERE article_id = %s
  AND valid_from <= %s
  AND valid_to > %s
ORDER BY valid_from DESC
LIMIT 1
"""


def get_revision_at_time(article_id, selected_time):
    """Find the revision valid at the selected Wikipedia time."""

    rows = execute_query(
        AS_OF_SQL,
        (article_id, selected_time, selected_time),
    )

    return rows[0] if rows else None


def get_system_history(revision_id):
    """Return MariaDB's system versions of a revision."""

    return execute_query(
        """
        SELECT
            revision_id,
            editor_name,
            valid_from,
            valid_to,
            ROW_START AS database_recorded_at,
            ROW_END AS database_superseded_at
        FROM wiki_revisions FOR SYSTEM_TIME ALL
        WHERE revision_id = %s
        ORDER BY ROW_START
        """,
        (revision_id,),
    )


# --------------------------------------------------
# Interface styling
# --------------------------------------------------

st.markdown(
    """
    <style>
        .block-container {
            max-width: 1200px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }

        [data-testid="stMetric"] {
            padding: 18px;
            border-radius: 14px;
            border: 1px solid rgba(130, 150, 170, 0.25);
            background: rgba(100, 120, 150, 0.06);
        }
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------
# Main application
# --------------------------------------------------

st.title("⏳ WikiTime")

st.markdown(
    "**A Bitemporal Wikipedia Time Machine powered by MariaDB**"
)

st.caption(
    "Explore what Wikipedia said at a particular moment, "
    "and investigate when MariaDB recorded that information."
)

st.divider()


# Check configuration before connecting.

if not os.getenv("WIKITIME_DB_PASSWORD"):

    st.error(
        "Missing WIKITIME_DB_PASSWORD in your private .env file."
    )

    st.stop()


# Load available articles.

try:
    articles = get_articles()

except pymysql.MySQLError as error:

    st.error(f"Database connection failed: {error}")

    st.info(
        "Check that Docker Desktop is running and "
        "the WikiTime loader credentials are correct."
    )

    st.stop()


if not articles:

    st.warning(
        "No Wikipedia articles found. "
        "Run the Wikipedia importer first."
    )

    st.stop()


# --------------------------------------------------
# Article selection
# --------------------------------------------------

article_titles = [
    article["title"]
    for article in articles
]

default_index = (
    article_titles.index("MariaDB")
    if "MariaDB" in article_titles
    else 0
)

with st.sidebar:

    st.header("Explore History")

    selected_title = st.selectbox(
        "Wikipedia article",
        article_titles,
        index=default_index,
    )

    st.divider()

    st.caption(
        "All historical dates are interpreted as UTC."
    )

    st.info(
        "WikiTime uses real Wikipedia revision data "
        "stored in MariaDB."
    )


article = next(
    item
    for item in articles
    if item["title"] == selected_title
)

article_id = article["article_id"]

earliest_date = article["first_revision"].date()

latest_date = (
    article["coverage_end"]
    - timedelta(microseconds=1)
).date()


# --------------------------------------------------
# Project metrics
# --------------------------------------------------

metric1, metric2, metric3 = st.columns(3)

with metric1:
    st.metric(
        "Wikipedia articles",
        len(articles),
    )

with metric2:
    st.metric(
        "Total revisions",
        sum(
            item["revision_count"]
            for item in articles
        ),
    )

with metric3:
    st.metric(
        "Selected article revisions",
        article["revision_count"],
    )


st.divider()


# --------------------------------------------------
# Historical date selection
# --------------------------------------------------

st.subheader(f"Explore: {selected_title}")

date_column, time_column = st.columns(2)

with date_column:

    selected_date = st.date_input(
        "Historical date (UTC)",
        value=latest_date,
        min_value=earliest_date,
        max_value=latest_date,
    )

with time_column:

    selected_clock_time = st.time_input(
        "Historical time (UTC)",
        value=time(12, 0),
    )


selected_datetime = datetime.combine(
    selected_date,
    selected_clock_time,
)

st.caption(
    f"Available coverage: "
    f"{article['first_revision']} UTC "
    f"to {article['coverage_end']} UTC "
    "(end exclusive)"
)


# --------------------------------------------------
# Find the matching revision
# --------------------------------------------------

try:

    revision = get_revision_at_time(
        article_id,
        selected_datetime,
    )

    history = get_revisions(article_id)

except pymysql.MySQLError as error:

    st.error(f"Query failed: {error}")

    st.stop()


if revision is None:

    st.warning(
        "No revision is available at this exact time. "
        "Try another date or time within the "
        "downloaded historical coverage."
    )

    st.stop()


st.success(
    f"Historical revision #{revision['revision_id']} found!"
)


# --------------------------------------------------
# Tabs
# --------------------------------------------------

article_tab, timeline_tab, system_tab, sql_tab = st.tabs(
    [
        "📖 Historical Article",
        "🕒 Revision Timeline",
        "🗃️ Database History",
        "🧪 SQL Explorer",
    ]
)


# --------------------------------------------------
# TAB 1: Historical article
# --------------------------------------------------

with article_tab:

    st.subheader(selected_title)

    st.caption(
        f"Wikipedia revision: {revision['revision_id']}"
    )

    st.write(
        "**Valid from:**",
        revision["valid_from"],
        "UTC",
    )

    st.write(
        "**Valid until:**",
        revision["valid_to"],
        "UTC",
    )

    st.write(
        "**Wikipedia editor:**",
        revision["editor_name"] or "Unknown",
    )

    st.link_button(
        "View original revision on Wikipedia",
        (
            "https://en.wikipedia.org/w/index.php?oldid="
            f"{revision['revision_id']}"
        ),
    )

    st.divider()

    st.subheader("Article content")

    # Convert Wikipedia markup into readable plain text.
    parsed = mwparserfromhell.parse(
        revision["content"]
    )

    readable_text = parsed.strip_code()

    if readable_text.strip():

        st.markdown(
            readable_text[:25000]
        )

    else:

        st.info(
            "No readable text could be extracted."
        )

    st.caption(
        "This is a simplified text rendering of the "
        "historical wikitext. It is not a pixel-perfect "
        "reconstruction of Wikipedia's original page."
    )

    with st.expander("View original Wikipedia wikitext"):

        st.code(
            revision["content"][:10000],
            language="text",
        )


# --------------------------------------------------
# TAB 2: Wikipedia revision timeline
# --------------------------------------------------

with timeline_tab:

    st.subheader("Wikipedia Revision Timeline")

    st.write(
        "These are the revisions imported into MariaDB "
        "for the selected article."
    )

    st.dataframe(
        history,
        hide_index=True,
    )

    st.info(
        "The application-time period indicates when "
        "each Wikipedia revision was valid."
    )


# --------------------------------------------------
# TAB 3: MariaDB system history
# --------------------------------------------------

with system_tab:

    st.subheader("MariaDB System History")

    system_history = get_system_history(
        revision["revision_id"]
    )

    st.write(
        "This table shows when MariaDB recorded "
        "or superseded this revision."
    )

    st.dataframe(
        system_history,
        hide_index=True,
    )

    st.caption(
        "System time is different from Wikipedia edit time. "
        "Imported historical revisions receive system "
        "timestamps when they enter MariaDB."
    )

    if len(system_history) == 1:

        st.info(
            "This record has not yet been corrected "
            "inside MariaDB. We will demonstrate "
            "system-time changes in a controlled experiment."
        )


# --------------------------------------------------
# TAB 4: SQL explanation
# --------------------------------------------------

with sql_tab:

    st.subheader("How MariaDB Finds Historical Articles")

    st.write(
        "The application uses this parameterized SQL "
        "query to locate a revision valid at a "
        "particular Wikipedia date."
    )

    st.code(
        AS_OF_SQL,
        language="sql",
    )

    st.write("**Query parameters:**")

    st.write(
        {
            "article_id": article_id,
            "selected_time_utc": str(selected_datetime),
        }
    )

    st.info(
        "The conditions valid_from <= selected_time "
        "and valid_to > selected_time select the "
        "appropriate application-time interval."
    )