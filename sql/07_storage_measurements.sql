-- =============================================================
-- WikiTime / Area 3: Read-only history and storage measurements
-- Run AFTER sql/06_history_growth_lab.sql.
-- MariaDB 11.8.10, using a root connection for InnoDB metadata.
--
-- This file makes no changes to any table or data.
-- =============================================================

USE wikitime;
SET time_zone = '+00:00';

-- Check whether tables are stored in their own InnoDB files.
SHOW VARIABLES LIKE 'innodb_file_per_table';

-- Logical history counts, grouped by the unique experiment run.
-- The history-growth script creates a new run_id each time.
SELECT
    run_id,
    COUNT(DISTINCT item_id) AS distinct_items,
    COUNT(*) AS total_versions,
    COUNT(*) - COUNT(DISTINCT item_id) AS historical_versions
FROM wiki_history_growth_lab FOR SYSTEM_TIME ALL
GROUP BY run_id
ORDER BY run_id;

-- Control table retains only its current values.
SELECT
    run_id,
    COUNT(*) AS control_current_rows
FROM wiki_growth_control_lab
GROUP BY run_id
ORDER BY run_id;

-- Physical tablespace allocation: these are file-level measures,
-- not the exact number of bytes occupied by useful row payloads.
-- The PROCESS privilege is required for this Information Schema.
SELECT
    NAME AS tablespace,
    FILE_SIZE AS file_bytes,
    ALLOCATED_SIZE AS disk_allocated_bytes,
    ROUND(ALLOCATED_SIZE / 1024 / 1024, 3) AS disk_allocated_mib
FROM information_schema.INNODB_SYS_TABLESPACES
WHERE NAME IN (
    'wikitime/wiki_growth_control_lab',
    'wikitime/wiki_history_growth_lab'
)
ORDER BY NAME;

-- Difference in allocation across the entire two tables.
-- On repeat runs, both files include data from all previous runs.
SELECT
    versioned.ALLOCATED_SIZE AS versioned_allocated_bytes,
    control_table.ALLOCATED_SIZE AS control_allocated_bytes,
    versioned.ALLOCATED_SIZE - control_table.ALLOCATED_SIZE
        AS additional_allocated_bytes,
    ROUND(
        (versioned.ALLOCATED_SIZE - control_table.ALLOCATED_SIZE)
            / 1024 / 1024,
        3
    ) AS additional_allocated_mib
FROM information_schema.INNODB_SYS_TABLESPACES AS versioned
CROSS JOIN information_schema.INNODB_SYS_TABLESPACES AS control_table
WHERE versioned.NAME = 'wikitime/wiki_history_growth_lab'
  AND control_table.NAME = 'wikitime/wiki_growth_control_lab';

-- Illustrate why general TABLES statistics should not be treated
-- as exact file sizes for InnoDB (especially immediately after
-- large bulk updates).
SELECT
    TABLE_NAME,
    TABLE_ROWS AS estimated_rows,
    DATA_LENGTH,
    INDEX_LENGTH,
    DATA_LENGTH + INDEX_LENGTH AS reported_table_bytes
FROM information_schema.TABLES
WHERE TABLE_SCHEMA = 'wikitime'
  AND TABLE_NAME IN (
      'wiki_history_growth_lab',
      'wiki_growth_control_lab'
  )
ORDER BY TABLE_NAME;
