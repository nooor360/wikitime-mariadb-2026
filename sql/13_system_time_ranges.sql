-- Read-only system-time range tutorial. Run after WikiTime bootstrap.
-- The checkpoints come from the synthetic native interval lab, not
-- from Wikipedia edit timestamps or hard-coded installation dates.
USE wikitime;
SET time_zone = '+00:00';
SELECT VERSION() AS server_version,
       @@SESSION.system_versioning_asof AS session_asof;

SELECT MIN(ROW_START) INTO @before_correction
FROM wiki_portion_lab FOR SYSTEM_TIME ALL WHERE case_id = 1;
SELECT MAX(ROW_START) INTO @after_correction
FROM wiki_portion_lab WHERE case_id = 1;
SELECT @before_correction AS before_correction_utc,
       @after_correction AS after_correction_utc,
       @before_correction < @after_correction AS ordered_checkpoints;

-- AS OF is a point-in-time snapshot. Expected: one original interval.
SELECT 'AS OF before' AS query_type, label, valid_from, valid_to,
       ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME AS OF TIMESTAMP @before_correction
WHERE case_id = 1 ORDER BY ROW_START, valid_from;

-- A half-open system-time window excludes versions starting at its end.
-- Expected: the original full interval only.
SELECT 'FROM TO' AS query_type, label, valid_from, valid_to,
       ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME FROM @before_correction TO @after_correction
WHERE case_id = 1 ORDER BY ROW_START, valid_from;

-- A closed system-time window includes versions starting at its end.
-- Expected: the original interval and all three replacement intervals.
SELECT 'BETWEEN AND' AS query_type, label, valid_from, valid_to,
       ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME BETWEEN @before_correction AND @after_correction
WHERE case_id = 1 ORDER BY ROW_START, valid_from;

-- Combine each system-time window with a fixed application-time date.
-- Expected: Original for FROM TO; Original and Corrected for BETWEEN.
SELECT 'FROM TO, April 1' AS query_type, label, ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME FROM @before_correction TO @after_correction
WHERE case_id = 1 AND valid_from <= '2020-04-01' AND valid_to > '2020-04-01'
ORDER BY ROW_START;
SELECT 'BETWEEN, April 1' AS query_type, label, ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME BETWEEN @before_correction AND @after_correction
WHERE case_id = 1 AND valid_from <= '2020-04-01' AND valid_to > '2020-04-01'
ORDER BY ROW_START;

SELECT COUNT(*) INTO @half_open
FROM wiki_portion_lab FOR SYSTEM_TIME FROM @before_correction TO @after_correction
WHERE case_id = 1;
SELECT COUNT(*) INTO @closed
FROM wiki_portion_lab FOR SYSTEM_TIME BETWEEN @before_correction AND @after_correction
WHERE case_id = 1;
SELECT COUNT(*) INTO @current
FROM wiki_portion_lab WHERE case_id = 1;
SELECT COUNT(*) INTO @all_versions
FROM wiki_portion_lab FOR SYSTEM_TIME ALL WHERE case_id = 1;
SELECT @half_open AS half_open_rows, @closed AS closed_rows,
       @current AS current_rows, @all_versions AS all_versions,
       CASE WHEN @before_correction < @after_correction
             AND @half_open = 1 AND @closed = 4
             AND @current = 3 AND @all_versions = 4
            THEN 'PASS: system-time range boundary counts'
            ELSE 'CHECK RESULTS' END AS result;
