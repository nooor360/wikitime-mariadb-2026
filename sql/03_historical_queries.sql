-- WikiTime: Historical Wikipedia Queries
-- MariaDB 11.8.10
--
-- These examples use real Wikipedia revision data.
-- All historical timestamps are UTC.

USE wikitime;


-- EXAMPLE 1:
-- List the available revisions of the MariaDB article.

SELECT
    r.revision_id,
    r.valid_from,
    r.valid_to,
    r.editor_name
FROM wiki_revisions AS r
JOIN wiki_articles AS a
    ON r.article_id = a.article_id
WHERE a.title = 'MariaDB'
ORDER BY r.valid_from DESC;


-- EXAMPLE 2:
-- Which revision was valid on November 20, 2026?

SELECT
    a.title,
    r.revision_id,
    r.valid_from,
    r.valid_to,
    LEFT(r.content, 300) AS article_preview
FROM wiki_revisions AS r
JOIN wiki_articles AS a
    ON r.article_id = a.article_id
WHERE a.title = 'MariaDB'
  AND r.valid_from <= '2026-11-20 12:00:00'
  AND r.valid_to > '2026-11-20 12:00:00';


-- EXAMPLE 3:
-- Demonstrate the historical coverage limitation.
--
-- October 15 is before our earliest downloaded
-- MariaDB revision, so no matching revision exists.

SELECT COUNT(*) AS matching_revisions
FROM wiki_revisions AS r
JOIN wiki_articles AS a
    ON r.article_id = a.article_id
WHERE a.title = 'MariaDB'
  AND r.valid_from <= '2026-10-15 12:00:00'
  AND r.valid_to > '2026-10-15 12:00:00';


-- EXAMPLE 4:
-- Examine the two time dimensions.
--
-- valid_from / valid_to:
-- When this revision was valid on Wikipedia.
--
-- ROW_START / ROW_END:
-- When MariaDB stored or superseded the database row.

SELECT
    revision_id,
    valid_from,
    valid_to,
    ROW_START AS database_recorded_at,
    ROW_END AS database_superseded_at
FROM wiki_revisions FOR SYSTEM_TIME ALL
WHERE revision_id = 1386178565;