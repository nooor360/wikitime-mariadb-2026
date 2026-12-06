"""
WikiTime: Interactive Wikipedia Time Machine

Explore Wikipedia revision history using MariaDB's
application-time periods and system-versioned tables.
"""

import os
import re
from html import escape
from difflib import unified_diff

from datetime import date, datetime, time, timedelta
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
    page_icon=":material/history:",
    layout="wide",
    initial_sidebar_state="expanded",
)


# --------------------------------------------------
# Wikipedia text presentation
# --------------------------------------------------


def readable_wikitext(content):
    """Extract text without embedded media or category declarations."""
    parsed = mwparserfromhell.parse(content)
    for link in reversed(parsed.filter_wikilinks()):
        namespace, colon, _ = str(link.title).strip().partition(":")
        if colon and namespace.casefold() in {"file", "image", "category"}:
            parsed.remove(link)
    return parsed.strip_code().strip()


def readable_edit_summary(comment):
    """Display a wiki edit summary without link or section syntax."""
    if not comment:
        return "None"
    summary = mwparserfromhell.parse(comment).strip_code().strip()
    section = re.match(r"^/\*\s*(.*?)\s*\*/\s*(.*)$", summary, re.S)
    if section:
        name, detail = (part.strip() for part in section.groups())
        summary = f"{name} — {detail}" if detail else name
    return summary or "None"


# --------------------------------------------------
# Database connection
# --------------------------------------------------

def execute_query(sql, parameters=()):
    """Execute a parameterized read query."""

    connection = pymysql.connect(
        host="127.0.0.1",
        port=int(os.getenv("WIKITIME_DB_PORT", "3307")),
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
# Controlled bitemporal correction experiment
# --------------------------------------------------

LAB_AS_OF_SQL = """
SELECT
    lab_id,
    source_revision_id,
    imported_editor,
    valid_from,
    valid_to
FROM wiki_correction_lab
FOR SYSTEM_TIME AS OF TIMESTAMP %s
WHERE lab_id = 1
  AND valid_from <= %s
  AND valid_to > %s
"""


def get_lab_versions():
    """Read both stored beliefs without changing the lab data."""

    return execute_query(
        """
        SELECT
            lab_id,
            source_revision_id,
            imported_editor,
            valid_from,
            valid_to,
            ROW_START AS system_from,
            ROW_END AS system_to
        FROM wiki_correction_lab FOR SYSTEM_TIME ALL
        WHERE lab_id = 1
        ORDER BY ROW_START
        """
    )


def get_lab_at_time(system_time, wikipedia_time):
    """Ask what MariaDB knew then about a Wikipedia date."""

    return execute_query(
        LAB_AS_OF_SQL,
        (system_time, wikipedia_time, wikipedia_time),
    )


def get_original_editor(revision_id):
    """Read the unchanged original Wikipedia attribution."""

    return execute_query(
        """
        SELECT editor_name
        FROM wiki_revisions
        WHERE revision_id = %s
        """,
        (revision_id,),
    )


# --------------------------------------------------
# Workspace styling and permanent navigation
# --------------------------------------------------

st.markdown(
    """
    <style>
      /* WikiTime's compact, cool-charcoal workspace. */
      [data-testid="stAppViewContainer"], [data-testid="stMain"], .stApp {
        background: #181c1f;
      }
      [data-testid="stHeader"] { background: #181c1f; }
      [data-testid="stSidebar"], [data-testid="stSidebarContent"] {
        background: #202529;
      }
      .block-container, [data-testid="stMainBlockContainer"] {
        max-width: 1160px;
        padding-top: 2.8rem;
        padding-bottom: 2.5rem;
      }
      [data-testid="stSidebarUserContent"] {
        padding-top: 1.6rem;
        padding-bottom: 1.25rem;
      }
      /* Keep Streamlit's normal spacing outside the navigation group. */
      .st-key-wt_nav[data-testid="stVerticalBlock"],
      .st-key-wt_nav [data-testid="stVerticalBlock"] {
        gap: 0.35rem;
      }
      [data-testid="stMain"] h1 {
        font-size: 1.85rem;
        line-height: 1.25;
        padding: 0.35rem 0 0.55rem;
      }
      [data-testid="stMain"] h2 { font-size: 1.4rem; line-height: 1.4; padding: 0.45rem 0 0.35rem; }
      [data-testid="stMain"] h3 { font-size: 1.25rem; line-height: 1.4; padding: 0.4rem 0 0.3rem; }
      [data-testid="stMain"] h4 { font-size: 1.1rem; line-height: 1.4; padding: 0.35rem 0 0.25rem; }
      [data-testid="stSidebar"] h1 {
        font-size: 1.65rem;
        line-height: 1.2;
        padding: 0.25rem 0 0.4rem;
      }
      [data-testid="stSidebar"] hr { margin: 0.5rem 0; border-color: #3a4348; }
      [data-testid="stSidebar"] [data-testid="stButton"] button {
        display: flex;
        justify-content: flex-start !important;
        align-items: center;
        text-align: left !important;
        min-height: 2.4rem;
        padding: 0.42rem 0.65rem;
        border-radius: 0.5rem;
        border: 1px solid transparent;
        background: transparent;
        box-shadow: none;
      }
      /* Streamlit nests icon and label in a flex wrapper in some releases. */
      [data-testid="stSidebar"] [data-testid="stButton"] button > div,
      [data-testid="stSidebar"] [data-testid="stButton"] button [data-testid="stMarkdownContainer"] {
        justify-content: flex-start !important;
        text-align: left !important;
      }
      [data-testid="stSidebar"] [data-testid="stButton"] button > div {
        width: 100%;
      }
      [data-testid="stSidebar"] [data-testid="stButton"] button p {
        font-size: 0.95rem;
        font-weight: 500;
        text-align: left !important;
      }
      [data-testid="stSidebar"] [data-testid="stButton"] button[kind="primary"] {
        background: #244043;
        border-color: #36585b;
        color: #a4e0e0;
      }
      [data-testid="stSidebar"] [data-testid="stButton"] button[kind="secondary"]:hover {
        background: #2a3338;
      }
      .wt-section-label {
        font-size: 0.73rem;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: #b6c1c6;
        margin: 0;
        padding: 0.15rem 0;
        line-height: 1.5;
      }
      .wt-dataset { font-size: 0.95rem; line-height: 1.75; color: #c1cbd0; }
      .wt-dataset strong { font-size: 1.15rem; color: #f0f3f4; }
      .st-key-wt_search_panel {
        background: #22292d;
        border: 1px solid #374249;
        border-radius: 0.7rem;
        padding: 1rem;
      }
      .st-key-wt_search_panel [data-baseweb="select"] > div,
      .st-key-wt_search_panel [data-baseweb="input"] {
        background: #2b3338;
      }
      .wt-revision {
        border: 1px solid #394349;
        border-radius: 0.7rem;
        background: #1c2226;
        padding: 1rem 1.15rem;
        margin-bottom: 0.25rem;
        color: #e9edef;
        overflow-wrap: anywhere;
      }
      .wt-revision .wt-status { color: #88d0d0; font-size: 0.9rem; font-weight: 600; }
      .wt-revision .wt-title { font-size: 1.4rem; font-weight: 650; margin: 0.3rem 0; }
      .wt-revision .wt-meta { font-size: 0.95rem; color: #c6cfd3; line-height: 1.55; }
      .wt-revision .wt-valid { border-top: 1px solid #38434a; margin-top: 0.6rem; padding-top: 0.6rem; }
      .wt-revision .wt-label { color: #b4c1c8; font-size: 0.85rem; }
      .wt-revision .wt-value { font-size: 0.95rem; margin-top: 0.15rem; }
      @media (max-width: 640px) {
        .block-container, [data-testid="stMainBlockContainer"] {
          padding-left: 1rem; padding-right: 1rem;
        }
      }
    </style>
    """,
    unsafe_allow_html=True,
)

PAGES = {
    "Article": ":material/article:",
    "Timeline": ":material/timeline:",
    "Compare revisions": ":material/difference:",
    "System History": ":material/storage:",
    "SQL Explained": ":material/code:",
    "Correction Lab": ":material/compare_arrows:",
}

if "workspace_page" not in st.session_state:
    st.session_state.workspace_page = "Article"


def navigate(page):
    """Keep navigation independent of the article lookup."""
    st.session_state.workspace_page = page


with st.sidebar:
    st.title("WikiTime", icon=":material/history:")
    st.caption("Bitemporal Wikipedia explorer · MariaDB")
    st.divider()
    st.markdown(
        '<div class="wt-section-label">Workspace</div>',
        unsafe_allow_html=True,
    )
    with st.container(key="wt_nav"):
        for page_name, page_icon in PAGES.items():
            st.button(
                page_name,
                icon=page_icon,
                key=f"nav_{page_name}",
                type=("primary" if st.session_state.workspace_page == page_name
                      else "secondary"),
                width="stretch",
                on_click=navigate,
                args=(page_name,),
            )


page = st.session_state.workspace_page

# Check configuration before connecting.
if not os.getenv("WIKITIME_DB_PASSWORD"):
    st.error("Missing WIKITIME_DB_PASSWORD in your private .env file.")
    st.stop()

try:
    articles = get_articles()
except pymysql.MySQLError as error:
    st.error(f"Database connection failed: {error}")
    st.info("Check Docker Desktop and your WikiTime loader credentials.")
    st.stop()

if not articles:
    st.warning("No Wikipedia articles found. Run the WikiTime bootstrap first.")
    st.stop()

with st.sidebar:
    st.divider()
    st.markdown(
        '<div class="wt-section-label">Dataset</div>'
        '<div class="wt-dataset">'
        f'<strong>{len(articles)} articles</strong><br>'
        f"{sum(item['revision_count'] for item in articles)} historical revisions"
        '</div>',
        unsafe_allow_html=True,
    )
    st.caption("Pinned Wikipedia snapshot · all times UTC")


# --------------------------------------------------
# Shared article controls (not displayed in the Correction Lab)
# --------------------------------------------------

article_titles = [article["title"] for article in articles]
if st.session_state.get("saved_article") not in article_titles:
    st.session_state.saved_article = (
        "MariaDB" if "MariaDB" in article_titles else article_titles[0]
    )

if page != "Correction Lab":
    page_titles = {
        "Article": "Explore history",
        "Timeline": "Revision timeline",
        "Compare revisions": "Compare revisions",
        "System History": "System history",
        "SQL Explained": "SQL explained",
    }
    st.title(page_titles[page], icon=PAGES[page])
    st.write({
        "Article": "Choose an article and a point in its Wikipedia history.",
        "Timeline": "Browse the imported edits and their Wikipedia validity intervals.",
        "Compare revisions": "Compare two saved Wikipedia revisions using their original UTC edit times.",
        "System History": "Inspect when MariaDB recorded the selected Wikipedia revision.",
        "SQL Explained": "See the query that selects a revision by Wikipedia validity time.",
    }[page])

    with st.container(key="wt_search_panel"):
        selected_title = st.selectbox(
            "Wikipedia article",
            article_titles,
            index=article_titles.index(st.session_state.saved_article),
            key="workspace_article_input",
        )
        st.session_state.saved_article = selected_title
        article = next(item for item in articles if item["title"] == selected_title)
        article_id = article["article_id"]
        earliest_date = article["first_revision"].date()
        latest_date = (article["coverage_end"] - timedelta(microseconds=1)).date()

        # Timeline and comparison have their own article-wide controls.
        if page not in ("Timeline", "Compare revisions"):
            saved_date = st.session_state.get("saved_date", latest_date)
            if not earliest_date <= saved_date <= latest_date:
                saved_date = latest_date
            # A change in the article's range must not leave the date widget
            # with a value that is invalid for the newly selected article.
            if not earliest_date <= st.session_state.get(
                "workspace_date_input", saved_date
            ) <= latest_date:
                # Let the widget initialize from the valid default instead
                # of supplying both a default and a session-state value.
                del st.session_state["workspace_date_input"]
            date_col, time_col = st.columns(2)
            with date_col:
                selected_date = st.date_input(
                    "Date (UTC)", value=saved_date,
                    min_value=earliest_date, max_value=latest_date,
                    key="workspace_date_input",
                )
            with time_col:
                selected_clock_time = st.time_input(
                    "Time (UTC)",
                    value=st.session_state.get("saved_clock", time(12, 0)),
                    key="workspace_clock_input",
                )
            st.session_state.saved_date = selected_date
            st.session_state.saved_clock = selected_clock_time
            selected_datetime = datetime.combine(selected_date, selected_clock_time)

        st.caption(
            f"Snapshot coverage: {article['first_revision']} to "
            f"{article['coverage_end']} UTC (end exclusive)."
        )

    if page not in ("Timeline", "Compare revisions"):
        try:
            revision = get_revision_at_time(article_id, selected_datetime)
        except pymysql.MySQLError as error:
            st.error(f"Revision query failed: {error}")
            st.stop()

        if page == "Article" or page == "System History":
            if revision is None:
                st.warning(
                    "No revision matches this date and time. Choose another "
                    "time within the coverage, or open Timeline or Correction Lab."
                )
            else:
                # Escape database strings before using them in a styled HTML card.
                title_text = escape(str(selected_title))
                revision_text = escape(str(revision["revision_id"]))
                editor_text = escape(str(revision["editor_name"] or "Unknown"))
                valid_start = escape(str(revision["valid_from"]))
                valid_end = escape(str(revision["valid_to"]))
                st.markdown(
                    '<div class="wt-revision">'
                    '<div class="wt-status">&#10003; Revision found</div>'
                    f'<div class="wt-title">{title_text}</div>'
                    f'<div class="wt-meta">Revision #{revision_text}<br>'
                    f'Edited by <strong>{editor_text}</strong></div>'
                    '<div class="wt-valid">'
                    '<div class="wt-label">Wikipedia validity period (UTC)</div>'
                    f'<div class="wt-value">{valid_start} &rarr; '
                    f'{valid_end} (end exclusive)</div></div></div>',
                    unsafe_allow_html=True,
                )


# --------------------------------------------------
# TAB 1: Historical article
# --------------------------------------------------

if page == "Article":

    if revision is not None:
        st.subheader("Historical article", icon=":material/article:")
        st.link_button(
            "View original revision on Wikipedia",
            (
                "https://en.wikipedia.org/w/index.php?oldid="
                f"{revision['revision_id']}"
            ),
        )

        st.markdown(f"**{selected_title} · preview**")

        readable_text = readable_wikitext(revision["content"])

        if readable_text.strip():

            # Stop on sentence punctuation instead of cutting mid-sentence.
            preview_length = min(1200, len(readable_text))
            preview_end = preview_length
            if preview_length < len(readable_text):
                sentence_ends = list(
                    re.finditer(r"[.!?](?=\s|$)", readable_text[:preview_length])
                )
                if sentence_ends:
                    preview_end = sentence_ends[-1].end()
                else:
                    # If the first sentence is long, look a little farther.
                    next_sentence = re.search(
                        r"[.!?](?=\s|$)",
                        readable_text[preview_length:preview_length + 400],
                    )
                    if next_sentence:
                        preview_end = preview_length + next_sentence.end()
                    else:
                        # Long uninterrupted text has no reliable sentence break.
                        word_end = readable_text.rfind(" ", 0, preview_length)
                        if word_end > 0:
                            preview_end = word_end

            preview = readable_text[:preview_end].rstrip()

            st.markdown(preview)

            if len(readable_text) > preview_end:
                with st.expander("Read more of this historical article"):
                    st.markdown(readable_text[preview_end:25000].lstrip())
                    if len(readable_text) > 25000:
                        st.caption(
                            "Showing the first 25,000 characters in total. "
                            "Open the Wikipedia revision for the rest."
                        )

        else:

            st.info(
                "No readable text could be extracted."
            )

        st.caption(
            "Simplified text extracted from saved Wikipedia markup. Embedded media, "
            "category declarations and templates are omitted; table formatting "
            "and other markup may remain. The original wikitext is available below."
        )

        with st.expander("Complete article text and downloads"):
            st.text(readable_text or "No readable text could be extracted.")
            st.download_button(
                "Download complete saved wikitext",
                revision["content"],
                file_name=f"wikipedia-{revision['revision_id']}.wiki.txt",
                mime="text/plain",
                key="article_download_wikitext",
            )
            st.download_button(
                "Download complete readable text",
                readable_text,
                file_name=f"wikipedia-{revision['revision_id']}.txt",
                mime="text/plain",
                key="article_download_readable",
            )
            st.caption(
                "Saved Wikipedia content retains its applicable licence. "
                "Use the original revision link for source history and attribution."
            )

        with st.expander("Original wikitext (first 10,000 characters)"):

            st.code(
                revision["content"][:10000],
                language="text",
            )


# --------------------------------------------------
# TAB 2: Wikipedia revision timeline
# --------------------------------------------------

elif page == "Timeline":

    try:
        history = get_revisions(article_id)
    except pymysql.MySQLError as error:
        st.error(f"Timeline query failed: {error}")
        st.stop()

    st.subheader("Wikipedia revision timeline", icon=":material/timeline:")

    st.write(f"{article['revision_count']} revisions · newest first. Scroll within the table for older edits or use its full-screen control for all columns.")

    st.dataframe(
        history,
        hide_index=True,
        width="stretch",
    )

    st.caption("The `valid_from` and `valid_to` columns are Wikipedia validity times (UTC).")


# --------------------------------------------------
# Historical revision comparison
# --------------------------------------------------

elif page == "Compare revisions":

    try:
        history = get_revisions(article_id)
    except pymysql.MySQLError as error:
        st.error(f"Revision list query failed: {error}")
        st.stop()

    if not history:
        st.info("No saved revisions are available for this article.")
    else:
        ordered = sorted(history, key=lambda row: row["valid_from"])
        by_id = {row["revision_id"]: row for row in ordered}
        revision_ids = list(by_id)

        def revision_option(revision_id):
            row = by_id[revision_id]
            return f"{row['valid_from']} UTC · #{revision_id}"

        earlier_col, later_col = st.columns(2)
        with earlier_col:
            earlier_id = st.selectbox(
                "Earlier revision (UTC)", revision_ids, index=0,
                format_func=revision_option, key=f"compare_earlier_{article_id}",
            )
        with later_col:
            later_id = st.selectbox(
                "Later revision (UTC)", revision_ids, index=len(revision_ids) - 1,
                format_func=revision_option, key=f"compare_later_{article_id}",
            )

        if by_id[earlier_id]["valid_from"] > by_id[later_id]["valid_from"]:
            st.warning("Choose an earlier revision that does not follow the later revision.")
        else:
            try:
                earlier = get_revision_at_time(article_id, by_id[earlier_id]["valid_from"])
                later = get_revision_at_time(article_id, by_id[later_id]["valid_from"])
            except pymysql.MySQLError as error:
                st.error(f"Comparison query failed: {error}")
                st.stop()

            if (earlier is None or later is None
                    or earlier["revision_id"] != earlier_id
                    or later["revision_id"] != later_id):
                st.warning("A selected revision no longer matches its saved validity time.")
            else:
                st.subheader("Revision metadata")
                left, right = st.columns(2)
                for column, heading, row in (
                    (left, "Earlier", earlier), (right, "Later", later),
                ):
                    with column:
                        st.markdown(f"**{heading} · Revision #{row['revision_id']}**")
                        st.text(f"Editor: {row['editor_name'] or 'Unknown'}")
                        st.text(f"Valid from: {row['valid_from']} UTC")
                        st.text(f"Valid to: {row['valid_to']} UTC (exclusive)")
                        summary = readable_edit_summary(row["edit_comment"])
                        st.text(f"Edit summary: {summary}")
                        st.link_button(
                            f"Open {heading.lower()} Wikipedia revision",
                            f"https://en.wikipedia.org/w/index.php?oldid={row['revision_id']}",
                        )
                        st.download_button(
                            f"Download {heading.lower()} wikitext",
                            row["content"],
                            file_name=f"wikipedia-{row['revision_id']}.wiki.txt",
                            mime="text/plain", key=f"compare_download_{heading}",
                        )

                st.subheader("Article changes")
                mode = st.radio(
                    "Comparison format", ["Readable text", "Original wikitext"],
                    horizontal=True, key="compare_format",
                )
                old_text, new_text = earlier["content"], later["content"]
                if mode == "Readable text":
                    old_text = readable_wikitext(old_text)
                    new_text = readable_wikitext(new_text)

                changes = list(unified_diff(
                    old_text.splitlines(), new_text.splitlines(),
                    fromfile=f"revision-{earlier_id}", tofile=f"revision-{later_id}",
                    lineterm="", n=3,
                ))
                if not changes:
                    st.info("No line-level differences in the selected comparison format.")
                else:
                    diff_text = "\n".join(changes) + "\n"
                    added = sum(line.startswith("+") for line in changes[2:])
                    removed = sum(line.startswith("-") for line in changes[2:])
                    added_col, removed_col = st.columns(2)
                    added_col.metric("Added lines", added, border=True)
                    removed_col.metric("Removed lines", removed, border=True)
                    st.caption("Lines beginning with + were added; lines beginning with − were removed.")
                    preview = "\n".join(changes[:250])[:30000]
                    st.code(preview, language="diff", wrap_lines=True, height=480)
                    if len(changes) > 250 or len(diff_text) > 30001:
                        st.caption("Preview limited to 250 lines / 30,000 characters. Download the full diff below.")
                    st.download_button(
                        "Download complete comparison", diff_text,
                        file_name=f"wikipedia-{earlier_id}-{later_id}.diff",
                        mime="text/plain", key="compare_download_diff",
                    )
                st.caption(
                    "The comparison uses two pinned source revisions selected by application time. "
                    "It is not a comparison of MariaDB import timestamps. Readable text omits "
                    "embedded media, category declarations and templates; it does not reproduce "
                    "the Wikipedia page layout. Line-based differences ignore line-ending-only changes. "
                    "Wikipedia content retains its applicable licence; the revision links identify its sources."
                )
                with st.expander("Inspect the temporal lookup SQL"):
                    st.code(AS_OF_SQL, language="sql")
                    st.text(f"Earlier UTC: {by_id[earlier_id]['valid_from']}")
                    st.text(f"Later UTC: {by_id[later_id]['valid_from']}")


# --------------------------------------------------
# TAB 3: MariaDB system history
# --------------------------------------------------

elif page == "System History":

    st.subheader("MariaDB system history", icon=":material/storage:")

    if revision is None:
        st.info("Select a time with a matching revision to inspect its system history.")
    else:
        try:
            system_history = get_system_history(revision["revision_id"])
        except pymysql.MySQLError as error:
            st.error(f"System-history query failed: {error}")
            st.stop()

        st.write("When MariaDB recorded or superseded the selected revision.")

        st.dataframe(
            [dict(row, **{
                key: row[key].strftime("%Y-%m-%d %H:%M:%S.%f")
                for key in ("database_recorded_at", "database_superseded_at")
                if isinstance(row.get(key), datetime)
            }) for row in system_history],
            hide_index=True,
            width="stretch",
        )

        st.caption(
            "Database system time starts when the revision was imported, "
            "not when the Wikipedia edit occurred. "
            "The year 2106 is MariaDB's marker for an active version, "
            "not a future Wikipedia edit."
        )

        if len(system_history) == 1:

            st.caption(
                "This source revision has one recorded version. "
                "The synthetic lab below demonstrates multiple recorded versions."
            )

    st.divider()
    st.subheader("Native interval correction — synthetic data")
    st.caption(
        "This experiment is independent of the selected Wikipedia revision. "
        "It does not modify the source data."
    )
    portion_sql = """SELECT label, valid_from, valid_to,
       ROW_START AS system_from, ROW_END AS system_to
FROM wiki_portion_lab FOR SYSTEM_TIME ALL
WHERE case_id = 1 ORDER BY system_from, valid_from"""
    try:
        versions = execute_query(portion_sql)
        current = execute_query(
            "SELECT label, valid_from, valid_to, ROW_START AS system_from "
            "FROM wiki_portion_lab WHERE case_id = 1 ORDER BY valid_from"
        )
        if not versions or not current:
            st.info("Run the bootstrap to prepare the synthetic interval lab.")
        else:
            earlier = min(row["system_from"] for row in versions)
            later = max(row["system_from"] for row in current)
            left, right = st.columns(2)
            left.metric("Current validity intervals", len(current))
            right.metric("All recorded versions", len(versions))
            st.dataframe([
                {key: value.isoformat() if hasattr(value, "isoformat") else value
                 for key, value in row.items()} for row in versions
            ], hide_index=True, width="stretch")
            day = st.date_input(
                "Synthetic application date", value=date(2020, 4, 1),
                min_value=date(2019, 12, 31), max_value=date(2020, 7, 1),
                key="portion_valid_date",
            )
            lookup = """SELECT label FROM wiki_portion_lab
FOR SYSTEM_TIME AS OF TIMESTAMP %s
WHERE case_id = 1 AND valid_from <= %s AND valid_to > %s"""
            left, right = st.columns(2)
            for panel, title, checkpoint in (
                (left, "Before interval correction", earlier),
                (right, "After interval correction", later),
            ):
                rows = execute_query(lookup, (checkpoint, day, day))
                panel.markdown(f"**{title}**")
                panel.write(rows[0]["label"] if len(rows) == 1 else
                            "No matching interval" if not rows else "Overlapping intervals")
                panel.caption(f"System viewpoint (UTC): {checkpoint}")
            st.code("""UPDATE wiki_portion_lab FOR PORTION OF validity
FROM '2020-03-01' TO '2020-05-01'
SET label = 'Corrected' WHERE case_id = 1;""", language="sql")
            with st.expander("SQL for both system-time viewpoints"):
                st.code(lookup, language="sql")
    except pymysql.MySQLError as error:
        st.error(f"Native interval lab query failed: {error}")


# --------------------------------------------------
# TAB 4: SQL explanation
# --------------------------------------------------

elif page == "SQL Explained":

    st.subheader("Revision lookup query")
    if revision is None:
        st.info("The query returned no matching revision for these parameters.")
    else:
        st.write(f"Matched revision #{revision['revision_id']}.")

    st.code(
        AS_OF_SQL,
        language="sql",
    )

    st.write("**Current query parameters**")

    st.write(
        {
            "article_id": article_id,
            "selected_time_utc": str(selected_datetime),
        }
    )

    st.caption(
        "The start is inclusive (`valid_from <= time`); "
        "the end is exclusive (`valid_to > time`)."
    )


# --------------------------------------------------
# TAB 5: Controlled bitemporal correction
# --------------------------------------------------

elif page == "Correction Lab":

    st.title("Correction Lab", icon=":material/compare_arrows:")

    st.write(
        "Compare what MariaDB recorded **before and after a simulated "
        "import correction** at the same Wikipedia validity time."
    )

    try:
        lab_versions = get_lab_versions()

    except pymysql.MySQLError as error:
        st.warning(
            "The bitemporal lab is not ready yet. "
            "First run `sql/04_bitemporal_correction_lab.sql`, "
            "then `sql/05_bitemporal_correction_results.sql`."
        )
        st.caption(f"Database response: {error}")

    else:
        before_version = next(
            (
                item for item in lab_versions
                if "SIMULATED IMPORT ERROR"
                in item["imported_editor"]
            ),
            None,
        )

        after_version = next(
            (
                item for item in reversed(lab_versions)
                if "SIMULATED IMPORT ERROR"
                not in item["imported_editor"]
            ),
            None,
        )

        if before_version is None or after_version is None:
            st.warning(
                "Both the incorrect and corrected versions "
                "are needed to compare system-time viewpoints. "
                "Run the two lab SQL files in order."
            )

            if lab_versions:
                st.dataframe(lab_versions, hide_index=True)

        else:
            st.caption(
                f"Fixed demonstration: Wikipedia revision "
                f"#{before_version['source_revision_id']} (MariaDB article), "
                "independent of the article workspace. The simulated typo "
                "is in a separate table; the original source is unchanged."
            )

            st.markdown("#### Choose a Wikipedia validity time")

            st.write(
                "This lab has its own date and time. "
                "Try Nov 20, 2026 at 12:00 for the correction, "
                "or Nov 16 for a no-match case."
            )

            example_wikipedia_time = datetime(2026, 11, 20, 12)

            if not (
                before_version["valid_from"]
                <= example_wikipedia_time
                < before_version["valid_to"]
            ):
                example_wikipedia_time = (
                    before_version["valid_from"]
                    + (
                        before_version["valid_to"]
                        - before_version["valid_from"]
                    ) / 2
                )

            wikipedia_date_column, wikipedia_time_column = (
                st.columns(2)
            )

            with wikipedia_date_column:
                lab_wikipedia_date = st.date_input(
                    "Wikipedia validity date (UTC)",
                    value=st.session_state.get("saved_lab_date", example_wikipedia_time.date()),
                    key="lab_wikipedia_date",
                )

            with wikipedia_time_column:
                lab_wikipedia_clock = st.time_input(
                    "Wikipedia validity time (UTC)",
                    value=st.session_state.get("saved_lab_clock", example_wikipedia_time.time()),
                    key="lab_wikipedia_clock",
                )

            st.session_state.saved_lab_date = lab_wikipedia_date
            st.session_state.saved_lab_clock = lab_wikipedia_clock

            lab_wikipedia_time = datetime.combine(
                lab_wikipedia_date,
                lab_wikipedia_clock,
            )

            st.markdown("#### Before and after")

            # A timestamp inside each system-version interval,
            # derived from actual database history on this machine.
            before_system_time = (
                before_version["system_from"]
                + timedelta(microseconds=1)
            )

            after_system_time = (
                after_version["system_from"]
                + timedelta(microseconds=1)
            )

            try:
                before_rows = get_lab_at_time(
                    before_system_time,
                    lab_wikipedia_time,
                )

                after_rows = get_lab_at_time(
                    after_system_time,
                    lab_wikipedia_time,
                )

                original_rows = get_original_editor(
                    before_version["source_revision_id"]
                )

            except pymysql.MySQLError as error:
                st.error(f"Bitemporal query failed: {error}")

            else:
                left, right = st.columns(2)

                with left:
                    with st.container(border=True):
                        st.markdown("**Before the correction**")
                        if before_rows:
                            # Remove the explanatory suffix for display only.
                            # The table below retains the exact stored value.
                            editor = before_rows[0]["imported_editor"]
                            st.markdown(
                                f"### {editor.removesuffix(' (SIMULATED IMPORT ERROR)')}"
                            )
                            st.markdown(
                                ":orange[:material/error_outline: "
                                "Simulated import error]"
                            )
                        else:
                            st.warning(
                                "This lab revision was not valid "
                                "at the selected Wikipedia time."
                            )
                        st.caption(f"System time (UTC): {before_system_time}")

                with right:
                    with st.container(border=True):
                        st.markdown("**After the correction**")
                        if after_rows:
                            st.markdown(f"### {after_rows[0]['imported_editor']}")
                            st.markdown(
                                ":green[:material/check_circle: Corrected record]"
                            )
                        else:
                            st.warning(
                                "This lab revision was not valid "
                                "at the selected Wikipedia time."
                            )
                        st.caption(f"System time (UTC): {after_system_time}")

                if before_rows and after_rows:
                    st.markdown(
                        "**Result:** Same Wikipedia validity period; "
                        "different recorded editor names."
                    )
                else:
                    st.markdown(
                        "**Boundary case:** The lab revision does not match "
                        "the selected Wikipedia validity time."
                    )

                if original_rows:
                    st.caption(
                        "Actual Wikipedia editor for revision "
                        f"#{before_version['source_revision_id']}: "
                        f"{original_rows[0]['editor_name']}. "
                        "The source record remains unchanged."
                    )

                st.markdown("#### Stored system versions")

                # Preserve the microseconds for display only. The original
                # datetime values above remain unchanged for temporal queries.
                display_versions = []
                for lab_version in lab_versions:
                    display_version = dict(lab_version)
                    for column_name in ("system_from", "system_to"):
                        timestamp = display_version.get(column_name)
                        if isinstance(timestamp, datetime):
                            display_version[column_name] = timestamp.strftime(
                                "%Y-%m-%d %H:%M:%S.%f"
                            )
                    display_versions.append(display_version)

                st.dataframe(
                    display_versions,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "imported_editor": st.column_config.TextColumn(
                            "imported_editor", width=300
                        ),
                        "system_from": st.column_config.TextColumn(
                            "system_from", width=240
                        ),
                        "system_to": st.column_config.TextColumn(
                            "system_to", width=240
                        ),
                    },
                )
                st.caption(
                    "Scroll horizontally or use the table's full-screen "
                    "control to see all columns."
                )
                with st.expander("Exact system-time intervals (UTC)"):
                    for row in display_versions:
                        st.write(row["imported_editor"])
                        st.code(
                            f"Start: {row['system_from']}\n"
                            f"End:   {row['system_to']}",
                            language="text",
                        )

                st.caption(
                    "The far-future `system_to` value on "
                    "the last row is MariaDB's marker "
                    "for the currently active version, "
                    "not a future Wikipedia edit."
                )

                with st.expander("Inspect the SQL for each viewpoint"):
                    perspective = st.radio(
                        "MariaDB system-time viewpoint",
                        ("Before correction", "After correction"),
                        horizontal=True,
                        key="lab_perspective",
                    )

                    inspection_time = (
                        before_system_time
                        if perspective == "Before correction"
                        else after_system_time
                    )

                    system_as_text = inspection_time.strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    )

                    wikipedia_as_text = lab_wikipedia_time.strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    )

                    st.code(
                        "SELECT imported_editor, valid_from, valid_to\n"
                        "FROM wiki_correction_lab\n"
                        "FOR SYSTEM_TIME AS OF TIMESTAMP "
                        f"'{system_as_text}'\n"
                        "WHERE lab_id = 1\n"
                        f"  AND valid_from <= '{wikipedia_as_text}'\n"
                        f"  AND valid_to > '{wikipedia_as_text}';",
                        language="sql",
                    )

                    st.caption(
                        "In a MariaDB client connected to this same database, "
                        "set the session time zone to UTC before running this query."
                    )

                with st.expander("Reproduce this experiment"):
                    st.markdown(
                        "Run `sql/04_bitemporal_correction_lab.sql` "
                        "to seed the simulated mistake, then "
                        "`sql/05_bitemporal_correction_results.sql` "
                        "to correct it. Both system-time versions are "
                        "saved without changing Wikipedia source data."
                    )
