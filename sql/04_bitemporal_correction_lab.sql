-- ============================================================
-- WikiTime: Controlled Bitemporal Correction Experiment
-- Area 3: System-versioned tables: history for free
-- MariaDB 11.8.10
-- ============================================================
--
-- Research question:
-- What did our database believe about a historical Wikipedia
-- revision before and after correcting an import mistake?
--
-- IMPORTANT:
-- The mistake below is deliberately simulated.
-- The original Wikipedia revision and the main wiki_revisions
-- dataset are NOT modified.
--
-- This experiment uses a separate, system-versioned lab table.
-- ============================================================

USE wikitime;

SET time_zone = '+00:00';

-- STEP A: Create a separate bitemporal experiment table.

CREATE TABLE IF NOT EXISTS wiki_correction_lab (
    lab_id INT NOT NULL PRIMARY KEY,

    source_revision_id BIGINT NOT NULL,

    article_id BIGINT NOT NULL,

    imported_editor VARCHAR(255) NOT NULL,

    valid_from DATETIME(6) NOT NULL,

    valid_to DATETIME(6) NOT NULL,

    PERIOD FOR wikipedia_validity (valid_from, valid_to)

) ENGINE = InnoDB
WITH SYSTEM VERSIONING;


-- STEP B: Copy the historical dates from a real Wikipedia
-- revision, but deliberately simulate an incorrect editor name.
--
-- Revision 1386178565 was edited by GreenC bot.
--
-- The NOT EXISTS condition prevents accidental duplicate
-- insertion when the script is run again.

INSERT INTO wiki_correction_lab (
    lab_id,
    source_revision_id,
    article_id,
    imported_editor,
    valid_from,
    valid_to
)
SELECT
    1,
    r.revision_id,
    r.article_id,
    'GreenC bto (SIMULATED IMPORT ERROR)',
    r.valid_from,
    r.valid_to
FROM wiki_revisions AS r
WHERE r.revision_id = 1386178565
  AND NOT EXISTS (
      SELECT 1
      FROM wiki_correction_lab
      WHERE lab_id = 1
  );


-- STEP C: Show the genuine Wikipedia source record.

SELECT
    revision_id,
    editor_name AS actual_wikipedia_editor,
    valid_from,
    valid_to
FROM wiki_revisions
WHERE revision_id = 1386178565;


-- STEP D: Show what our simulated importer recorded.

SELECT
    lab_id,
    source_revision_id,
    imported_editor,
    valid_from,
    valid_to,
    ROW_START AS database_recorded_at,
    ROW_END AS database_superseded_at
FROM wiki_correction_lab
FOR SYSTEM_TIME ALL
WHERE lab_id = 1;


-- STEP E: Save a timestamp BEFORE the correction.
--
-- Keep this timestamp: we will use it in the next experiment
-- to query what MariaDB believed at this exact point in time.

SELECT NOW(6) AS checkpoint_before_correction;