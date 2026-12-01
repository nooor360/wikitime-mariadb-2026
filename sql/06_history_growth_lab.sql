-- =============================================================
-- WikiTime / Area 3: System-versioned history growth experiment
-- MariaDB 11.8.10; controlled synthetic data, not Wikipedia data
-- =============================================================
-- Research question:
-- When we update identical data in ordinary and system-versioned
-- InnoDB tables, how many historical row versions are retained?
--
-- Safety: only two isolated lab tables are created/modified.
-- wiki_articles, wiki_revisions and wiki_correction_lab are never
-- touched. The script does not DROP, TRUNCATE or DELETE anything.
--
-- A fresh UUID tags each run, so repeat runs do not overwrite
-- earlier experiment rows. InnoDB storage estimates at the end
-- cover *all* runs, while logical row counts use only this run.
-- =============================================================

USE wikitime;
SET time_zone = '+00:00';

-- The first table keeps historical versions automatically.
CREATE TABLE IF NOT EXISTS wiki_history_growth_lab (
    run_id CHAR(36) NOT NULL,
    item_id INT NOT NULL,
    payload MEDIUMTEXT NOT NULL,
    PRIMARY KEY (run_id, item_id)
) ENGINE=InnoDB WITH SYSTEM VERSIONING;

-- The control table has exactly the same user-defined columns,
-- but without WITH SYSTEM VERSIONING.
CREATE TABLE IF NOT EXISTS wiki_growth_control_lab (
    run_id CHAR(36) NOT NULL,
    item_id INT NOT NULL,
    payload MEDIUMTEXT NOT NULL,
    PRIMARY KEY (run_id, item_id)
) ENGINE=InnoDB;

-- Every execution uses a new run ID. Save this printed value.
SET @growth_run_id = UUID();
SELECT @growth_run_id AS experiment_run_id;

-- Generate 1,000 deterministic rows using three sets of 10 digits.
-- Each row starts with 1,000 ASCII A characters in both tables.
INSERT INTO wiki_history_growth_lab (run_id, item_id, payload)
SELECT
    @growth_run_id,
    units.d + 10 * tens.d + 100 * hundreds.d + 1,
    REPEAT('A', 1000)
FROM (
    SELECT 0 AS d UNION ALL SELECT 1 UNION ALL SELECT 2
    UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5
    UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
    UNION ALL SELECT 9
) AS units
CROSS JOIN (
    SELECT 0 AS d UNION ALL SELECT 1 UNION ALL SELECT 2
    UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5
    UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
    UNION ALL SELECT 9
) AS tens
CROSS JOIN (
    SELECT 0 AS d UNION ALL SELECT 1 UNION ALL SELECT 2
    UNION ALL SELECT 3 UNION ALL SELECT 4 UNION ALL SELECT 5
    UNION ALL SELECT 6 UNION ALL SELECT 7 UNION ALL SELECT 8
    UNION ALL SELECT 9
) AS hundreds;

-- Copy the identical initial rows to the ordinary control table.
INSERT INTO wiki_growth_control_lab (run_id, item_id, payload)
SELECT run_id, item_id, payload
FROM wiki_history_growth_lab
WHERE run_id = @growth_run_id;

-- Checkpoint 0: one current version per row in both tables.
SELECT '0 - after insert' AS phase,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     WHERE run_id = @growth_run_id) AS versioned_current,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     FOR SYSTEM_TIME ALL
     WHERE run_id = @growth_run_id) AS versioned_all_versions,
    (SELECT COUNT(*) FROM wiki_growth_control_lab
     WHERE run_id = @growth_run_id) AS control_current;

-- Round 1: update the same 1,000 rows in both tables.
UPDATE wiki_history_growth_lab
SET payload = CONCAT('revision 1: ', REPEAT('B', 1000))
WHERE run_id = @growth_run_id;

UPDATE wiki_growth_control_lab
SET payload = CONCAT('revision 1: ', REPEAT('B', 1000))
WHERE run_id = @growth_run_id;

SELECT '1 - after first update' AS phase,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     WHERE run_id = @growth_run_id) AS versioned_current,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     FOR SYSTEM_TIME ALL
     WHERE run_id = @growth_run_id) AS versioned_all_versions,
    (SELECT COUNT(*) FROM wiki_growth_control_lab
     WHERE run_id = @growth_run_id) AS control_current;

-- Round 2.
UPDATE wiki_history_growth_lab
SET payload = CONCAT('revision 2: ', REPEAT('C', 1000))
WHERE run_id = @growth_run_id;

UPDATE wiki_growth_control_lab
SET payload = CONCAT('revision 2: ', REPEAT('C', 1000))
WHERE run_id = @growth_run_id;

SELECT '2 - after second update' AS phase,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     WHERE run_id = @growth_run_id) AS versioned_current,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     FOR SYSTEM_TIME ALL
     WHERE run_id = @growth_run_id) AS versioned_all_versions,
    (SELECT COUNT(*) FROM wiki_growth_control_lab
     WHERE run_id = @growth_run_id) AS control_current;

-- Round 3.
UPDATE wiki_history_growth_lab
SET payload = CONCAT('revision 3: ', REPEAT('D', 1000))
WHERE run_id = @growth_run_id;

UPDATE wiki_growth_control_lab
SET payload = CONCAT('revision 3: ', REPEAT('D', 1000))
WHERE run_id = @growth_run_id;

SELECT '3 - after third update' AS phase,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     WHERE run_id = @growth_run_id) AS versioned_current,
    (SELECT COUNT(*) FROM wiki_history_growth_lab
     FOR SYSTEM_TIME ALL
     WHERE run_id = @growth_run_id) AS versioned_all_versions,
    (SELECT COUNT(*) FROM wiki_growth_control_lab
     WHERE run_id = @growth_run_id) AS control_current;

-- Exact logical verification for this run:
-- 1,000 current rows, 4,000 total versions, 1,000 control rows.
SELECT
    @growth_run_id AS experiment_run_id,
    CASE
        WHEN (SELECT COUNT(*) FROM wiki_history_growth_lab
              WHERE run_id = @growth_run_id) = 1000
         AND (SELECT COUNT(*) FROM wiki_history_growth_lab
              FOR SYSTEM_TIME ALL
              WHERE run_id = @growth_run_id) = 4000
         AND (SELECT COUNT(*) FROM wiki_growth_control_lab
              WHERE run_id = @growth_run_id) = 1000
        THEN 'PASS'
        ELSE 'CHECK RESULTS'
    END AS logical_history_verification;

-- Approximate physical-storage indicator (not exact payload size).
-- InnoDB allocates data/index pages, so TABLE_ROWS can be an
-- estimate and allocated bytes can include unused space.
-- If this script is rerun, this output includes previous runs.
SELECT
    TABLE_NAME AS table_name,
    TABLE_ROWS AS approximate_engine_rows,
    DATA_LENGTH AS allocated_data_bytes,
    INDEX_LENGTH AS allocated_index_bytes,
    DATA_LENGTH + INDEX_LENGTH AS allocated_total_bytes
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'wikitime'
  AND TABLE_NAME IN (
      'wiki_history_growth_lab',
      'wiki_growth_control_lab'
  )
ORDER BY TABLE_NAME;

-- Summarize actual changes using the versioned table's history.
SELECT
    item_id,
    LEFT(payload, 16) AS stored_value_prefix,
    ROW_START AS system_from,
    ROW_END AS system_to
FROM wiki_history_growth_lab FOR SYSTEM_TIME ALL
WHERE run_id = @growth_run_id
  AND item_id = 1
ORDER BY ROW_START;
