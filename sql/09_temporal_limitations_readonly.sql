-- ============================================================
-- WikiTime: Temporal Timestamp Trap and Boundary Verification
-- Area 3: System-versioned tables: history for free
-- Tested target: MariaDB 11.8.10
-- ============================================================
--
-- READ-ONLY EXPERIMENT: no INSERT, UPDATE, DELETE, DROP, or ALTER.
-- Only session settings, session variables, and SELECT statements.
--
-- Run after scripts/bootstrap_wikitime.py has completed.
-- It is safe to run on either the original or the isolated database.
--
-- Research questions:
-- 1. Why is Wikipedia's edit time not MariaDB's system time?
-- 2. What happens when FOR SYSTEM_TIME AS OF uses a Wikipedia date?
-- 3. What do inclusive-start / exclusive-end intervals mean?
-- 4. Can a system-time query still retrieve a corrected typo?
-- ============================================================

USE wikitime;
SET time_zone = '+00:00';


-- ------------------------------------------------------------
-- 1. Two clocks: historic Wikipedia edits were imported later.
--
-- The source valid_from dates describe Wikipedia history.
-- ROW_START describes when MariaDB recorded those imported rows.
-- Run-specific ROW_START values will differ between databases.
-- ------------------------------------------------------------

SELECT
    COUNT(*) AS imported_system_versions,
    MIN(valid_from) AS earliest_wikipedia_edit_utc,
    MAX(valid_from) AS latest_wikipedia_edit_utc,
    MIN(ROW_START) AS first_database_recorded_utc,
    CASE
        WHEN COUNT(*) = 72
         AND MIN(ROW_START) > MAX(valid_from)
        THEN 'PASS'
        ELSE 'CHECK RESULTS'
    END AS two_clocks_verification
FROM wiki_revisions
FOR SYSTEM_TIME ALL;


-- ------------------------------------------------------------
-- 2. Historical timestamp trap.
--
-- Revision 1386178565 was valid on Wikipedia at noon UTC on
-- 2026-11-20. The current imported row has that valid-time range.
-- However, our MariaDB instance did not exist at that earlier
-- SYSTEM time. FOR SYSTEM_TIME AS OF that old date yields zero.
-- ------------------------------------------------------------

SELECT
    'WIKIPEDIA VALID TIME' AS interpretation,
    COUNT(*) AS matching_rows
FROM wiki_revisions
WHERE revision_id = 1386178565
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';

SELECT
    'MARIADB SYSTEM TIME' AS interpretation,
    COUNT(*) AS matching_rows
FROM wiki_revisions
FOR SYSTEM_TIME AS OF TIMESTAMP '2026-11-20 12:00:00'
WHERE revision_id = 1386178565;

SELECT
    (SELECT COUNT(*)
     FROM wiki_revisions
     WHERE revision_id = 1386178565
       AND valid_from <= '2026-11-20 12:00:00'
       AND valid_to > '2026-11-20 12:00:00')
        AS wikipedia_valid_time_rows,
    (SELECT COUNT(*)
     FROM wiki_revisions
     FOR SYSTEM_TIME AS OF TIMESTAMP '2026-11-20 12:00:00'
     WHERE revision_id = 1386178565)
        AS mistaken_system_time_rows;


-- ------------------------------------------------------------
-- 3. Application-time boundary experiment.
--
-- The valid_from endpoint is inclusive; valid_to is exclusive.
-- We derive real endpoints from the saved source revision.
-- ------------------------------------------------------------

SET @wiki_start = (
    SELECT valid_from
    FROM wiki_revisions
    WHERE revision_id = 1386178565
);

SET @wiki_end = (
    SELECT valid_to
    FROM wiki_revisions
    WHERE revision_id = 1386178565
);

SELECT
    @wiki_start AS wikipedia_valid_from_utc,
    @wiki_end AS wikipedia_valid_to_exclusive_utc;

SELECT
    (SELECT COUNT(*)
     FROM wiki_revisions
     WHERE revision_id = 1386178565
       AND valid_from <= DATE_SUB(@wiki_start, INTERVAL 1 MICROSECOND)
       AND valid_to > DATE_SUB(@wiki_start, INTERVAL 1 MICROSECOND))
        AS one_microsecond_before_start,
    (SELECT COUNT(*)
     FROM wiki_revisions
     WHERE revision_id = 1386178565
       AND valid_from <= @wiki_start
       AND valid_to > @wiki_start)
        AS exactly_at_start,
    (SELECT COUNT(*)
     FROM wiki_revisions
     WHERE revision_id = 1386178565
       AND valid_from <= DATE_SUB(@wiki_end, INTERVAL 1 MICROSECOND)
       AND valid_to > DATE_SUB(@wiki_end, INTERVAL 1 MICROSECOND))
        AS one_microsecond_before_end,
    (SELECT COUNT(*)
     FROM wiki_revisions
     WHERE revision_id = 1386178565
       AND valid_from <= @wiki_end
       AND valid_to > @wiki_end)
        AS exactly_at_end;


-- ------------------------------------------------------------
-- 4. System-time correction experiment, using dynamic clocks.
--
-- Each query asks what the database believed about the SAME
-- Wikipedia-valid instant (2026-11-20 12:00:00 UTC).
-- The system-time checkpoints are derived from the local history.
-- ------------------------------------------------------------

SET @before_correction = (
    SELECT DATE_ADD(ROW_START, INTERVAL 1 MICROSECOND)
    FROM wiki_correction_lab
    FOR SYSTEM_TIME ALL
    WHERE lab_id = 1
      AND imported_editor = 'GreenC bto (SIMULATED IMPORT ERROR)'
    ORDER BY ROW_START
    LIMIT 1
);

SET @after_correction = (
    SELECT DATE_ADD(ROW_START, INTERVAL 1 MICROSECOND)
    FROM wiki_correction_lab
    FOR SYSTEM_TIME ALL
    WHERE lab_id = 1
      AND imported_editor = 'GreenC bot'
    ORDER BY ROW_START DESC
    LIMIT 1
);

SELECT
    @before_correction AS before_system_checkpoint_utc,
    @after_correction AS after_system_checkpoint_utc;

SELECT
    'BEFORE CORRECTION' AS viewpoint,
    imported_editor,
    valid_from,
    valid_to
FROM wiki_correction_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @before_correction
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';

SELECT
    'AFTER CORRECTION' AS viewpoint,
    imported_editor,
    valid_from,
    valid_to
FROM wiki_correction_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @after_correction
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';


-- ------------------------------------------------------------
-- 5. Final read-only verification.
--
-- Versioned history must contain exactly the typo and correction,
-- with identical Wikipedia-valid intervals. The ordinary source
-- record must still be correct.
-- ------------------------------------------------------------

SELECT
    COUNT(*) AS recorded_lab_versions,
    COUNT(DISTINCT imported_editor) AS distinct_recorded_editors,
    MIN(valid_from) = MAX(valid_from) AS same_valid_from,
    MIN(valid_to) = MAX(valid_to) AS same_valid_to,
    CASE
        WHEN COUNT(*) = 2
         AND COUNT(DISTINCT imported_editor) = 2
         AND MIN(valid_from) = MAX(valid_from)
         AND MIN(valid_to) = MAX(valid_to)
         AND @before_correction IS NOT NULL
         AND @after_correction IS NOT NULL
        THEN 'PASS'
        ELSE 'CHECK RESULTS'
    END AS correction_history_verification
FROM wiki_correction_lab
FOR SYSTEM_TIME ALL
WHERE lab_id = 1;

SELECT
    editor_name AS unchanged_real_wikipedia_editor
FROM wiki_revisions
WHERE revision_id = 1386178565;

-- Expected key observations on a freshly bootstrapped database:
--   Section 1: PASS (72 versions; MariaDB import after edits).
--   Section 2: valid-time 1 row; mistaken system-time 0 rows.
--   Section 3: 0, 1, 1, 0 across the four validity boundaries.
--   Section 4: incorrect editor before; correct editor after.
--   Section 5: PASS, original Wikipedia editor = GreenC bot.
