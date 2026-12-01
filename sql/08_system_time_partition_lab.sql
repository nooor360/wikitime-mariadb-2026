-- =============================================================
-- WikiTime / Area 3: Partitioning System-Versioned History
-- Target version: MariaDB 11.8.10 (verify on the student's Mac).
-- =============================================================
-- Question:
-- Can MariaDB store superseded versions separately from the
-- current version, and can its optimizer avoid reading history
-- when asking only for the current state?
--
-- Safety: This script only creates and updates the independent
-- wiki_partition_lab table. It never changes or deletes rows in
-- the real Wikipedia tables or any earlier WikiTime experiments.
-- It is safe to rerun: each run creates a fresh UUID.
-- =============================================================

USE wikitime;
SET time_zone = '+00:00';

-- One partition stores historical rows; one stores current rows.
-- This uses MariaDB's default timestamp-based system versioning.
CREATE TABLE IF NOT EXISTS wiki_partition_lab (
    run_id CHAR(36) NOT NULL,
    recorded_value VARCHAR(100) NOT NULL,
    INDEX idx_partition_run (run_id)
) ENGINE=InnoDB
WITH SYSTEM VERSIONING
PARTITION BY SYSTEM_TIME (
    PARTITION p_history HISTORY,
    PARTITION p_current CURRENT
);

-- Check MariaDB's actual table definition.
SHOW CREATE TABLE wiki_partition_lab;

-- Give this particular experiment a unique identifier.
SET @partition_run_id = UUID();
SELECT @partition_run_id AS partition_experiment_run_id;

-- First version of one logical record.
INSERT INTO wiki_partition_lab (run_id, recorded_value)
VALUES (@partition_run_id, 'Original statement');

-- Two independent, committed updates create two old versions.
UPDATE wiki_partition_lab
SET recorded_value = 'First correction'
WHERE run_id = @partition_run_id;

UPDATE wiki_partition_lab
SET recorded_value = 'Second correction'
WHERE run_id = @partition_run_id;

-- Current view: one visible row for this run.
SELECT
    'CURRENT' AS perspective,
    run_id,
    recorded_value
FROM wiki_partition_lab
WHERE run_id = @partition_run_id;

-- Complete system-time view: two historical and one current row.
SELECT
    recorded_value,
    ROW_START AS system_from,
    ROW_END AS system_to
FROM wiki_partition_lab FOR SYSTEM_TIME ALL
WHERE run_id = @partition_run_id
ORDER BY ROW_START;

-- Inspect the partitions. The TABLE_ROWS field is an InnoDB
-- estimate, not a reliable exact count on small tables.
SELECT
    PARTITION_NAME,
    PARTITION_METHOD,
    TABLE_ROWS AS estimated_rows,
    DATA_LENGTH AS allocated_data_bytes
FROM information_schema.PARTITIONS
WHERE TABLE_SCHEMA = 'wikitime'
  AND TABLE_NAME = 'wiki_partition_lab'
ORDER BY PARTITION_ORDINAL_POSITION;

-- EXPLAIN PARTITIONS shows which partition(s) the optimizer reads.
-- For a current-only query, we expect the current partition.
EXPLAIN PARTITIONS
SELECT recorded_value
FROM wiki_partition_lab
WHERE run_id = @partition_run_id;

-- For the complete version history, both partitions are relevant.
EXPLAIN PARTITIONS
SELECT recorded_value
FROM wiki_partition_lab FOR SYSTEM_TIME ALL
WHERE run_id = @partition_run_id;

-- Exact logical verification, independent of partition estimates.
SELECT
    @partition_run_id AS partition_experiment_run_id,
    (SELECT COUNT(*)
     FROM wiki_partition_lab
     WHERE run_id = @partition_run_id) AS current_rows,
    (SELECT COUNT(*)
     FROM wiki_partition_lab FOR SYSTEM_TIME ALL
     WHERE run_id = @partition_run_id) AS all_versions,
    CASE
        WHEN (SELECT COUNT(*)
              FROM wiki_partition_lab
              WHERE run_id = @partition_run_id) = 1
         AND (SELECT COUNT(*)
              FROM wiki_partition_lab FOR SYSTEM_TIME ALL
              WHERE run_id = @partition_run_id) = 3
         AND (SELECT COUNT(*)
              FROM information_schema.PARTITIONS
              WHERE TABLE_SCHEMA = 'wikitime'
                AND TABLE_NAME = 'wiki_partition_lab'
                AND PARTITION_NAME IN ('p_history', 'p_current')) = 2
        THEN 'PASS'
        ELSE 'CHECK RESULTS'
    END AS partition_lab_verification;

-- Limitations to discuss in the README:
-- 1. Partitioning does not eliminate the cost of retaining history.
-- 2. InnoDB partition row counts and sizes can be estimates.
-- 3. PARTITION BY SYSTEM_TIME is not available for MariaDB's
--    transaction-ID-based (transaction-precise) system versioning.
-- 4. We demonstrate partition selection; we have not benchmarked
--    query execution speed here.
