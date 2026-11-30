-- ============================================================
-- WikiTime: Bitemporal Correction and Verification
-- Area 3: System-versioned tables: history for free
-- MariaDB 11.8.10
-- ============================================================
--
-- Run sql/04_bitemporal_correction_lab.sql before this file.
--
-- Research question:
-- What did MariaDB believe about the Wikipedia revision
-- valid on November 20, before and after an import correction?
--
-- This script works with timestamps generated on the machine
-- running the experiment. It does not require hardcoded dates
-- for MariaDB's system-time history.
--
-- The original wiki_revisions dataset is never modified.
-- ============================================================

USE wikitime;

SET time_zone = '+00:00';


-- ------------------------------------------------------------
-- 1. Correct the intentionally incorrect editor.
-- ------------------------------------------------------------

UPDATE wiki_correction_lab
SET imported_editor = 'GreenC bot'
WHERE lab_id = 1
  AND imported_editor = 'GreenC bto (SIMULATED IMPORT ERROR)';


-- ------------------------------------------------------------
-- 2. Display every system-time version.
-- ------------------------------------------------------------

SELECT
    lab_id,
    imported_editor,
    valid_from,
    valid_to,
    ROW_START AS system_from,
    ROW_END AS system_to
FROM wiki_correction_lab
FOR SYSTEM_TIME ALL
WHERE lab_id = 1
ORDER BY ROW_START;


-- ------------------------------------------------------------
-- 3. Automatically identify a timestamp when MariaDB still
--    believed the original incorrect information.
--
-- We select one microsecond after the initial ROW_START.
-- This avoids hardcoding a system timestamp from one machine.
-- ------------------------------------------------------------

SET @before_correction = (
    SELECT DATE_ADD(ROW_START, INTERVAL 1 MICROSECOND)
    FROM wiki_correction_lab
    FOR SYSTEM_TIME ALL
    WHERE lab_id = 1
      AND imported_editor =
          'GreenC bto (SIMULATED IMPORT ERROR)'
    ORDER BY ROW_START
    LIMIT 1
);

SELECT
    @before_correction AS reproducible_checkpoint;


-- ------------------------------------------------------------
-- 4. BITEMPORAL QUERY:
--    What did MariaDB believe BEFORE the correction about
--    the revision valid on November 20, 2026?
-- ------------------------------------------------------------

SELECT
    'BEFORE CORRECTION' AS perspective,
    lab_id,
    imported_editor,
    valid_from,
    valid_to
FROM wiki_correction_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @before_correction
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';


-- ------------------------------------------------------------
-- 5. CURRENT QUERY:
--    What does MariaDB believe NOW about that same revision?
-- ------------------------------------------------------------

SELECT
    'AFTER CORRECTION' AS perspective,
    lab_id,
    imported_editor,
    valid_from,
    valid_to
FROM wiki_correction_lab
WHERE lab_id = 1
  AND valid_from <= '2026-11-20 12:00:00'
  AND valid_to > '2026-11-20 12:00:00';


-- ------------------------------------------------------------
-- 6. Verify that two system-time versions are preserved.
-- ------------------------------------------------------------

SELECT
    COUNT(*) AS system_versions,
    CASE
        WHEN COUNT(*) = 2 THEN 'PASS'
        ELSE 'CHECK RESULTS'
    END AS verification
FROM wiki_correction_lab
FOR SYSTEM_TIME ALL
WHERE lab_id = 1;