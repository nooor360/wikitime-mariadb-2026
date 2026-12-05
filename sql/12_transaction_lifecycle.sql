-- WikiTime: isolated system-versioned transaction lifecycle experiment.
-- Run with mariadb --abort-source-on-error. No application tables are modified.
-- A failed run intentionally leaves its scratch table for inspection.
-- A successful run drops only the scratch table created below.
-- Reference: https://mariadb.com/docs/server/reference/sql-structure/temporal-tables/system-versioned-tables

USE wikitimeportionresearch;
SET SESSION time_zone = '+00:00';
SET SESSION autocommit = 1;
SELECT VERSION() AS server_version, DATABASE() AS research_schema,
       UTC_TIMESTAMP(6) AS recorded_utc,
       @@SESSION.system_versioning_asof AS session_asof;
SELECT COUNT(*) INTO @articles_before FROM wikitime.wiki_articles;
SELECT COUNT(*) INTO @revisions_before FROM wikitime.wiki_revisions;
DELIMITER //
BEGIN NOT ATOMIC
    IF @@SESSION.system_versioning_asof <> 'DEFAULT'
       OR @articles_before <> 6 OR @revisions_before <> 72 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Unexpected starting state';
    END IF;
END//
DELIMITER ;

-- No IF NOT EXISTS: a pre-existing table must never be reused or dropped.
CREATE TABLE wt_lifecycle_probe_20261205 (
    case_id INT NOT NULL PRIMARY KEY,
    label VARCHAR(32) NOT NULL
) ENGINE=InnoDB WITH SYSTEM VERSIONING;
SHOW CREATE TABLE wt_lifecycle_probe_20261205;

SET @before_insert = UTC_TIMESTAMP(6);
DO SLEEP(0.05);
START TRANSACTION;
INSERT INTO wt_lifecycle_probe_20261205 VALUES (1, 'Original');
COMMIT;
SELECT ROW_START INTO @insert_at FROM wt_lifecycle_probe_20261205 WHERE case_id=1;
SELECT COUNT(*), MAX(label) INTO @c, @label FROM wt_lifecycle_probe_20261205;
SELECT COUNT(*) INTO @a FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL;
SELECT 'insert' AS stage, @c AS current_rows, @a AS all_versions, @label AS current_label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@c=1 AND @a=1 AND (@label <=> 'Original')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Insert assertion failed';
    END IF;
END//
DELIMITER ;

DO SLEEP(0.05);
START TRANSACTION;
UPDATE wt_lifecycle_probe_20261205 SET label='Updated' WHERE case_id=1;
COMMIT;
SELECT ROW_START INTO @update_at FROM wt_lifecycle_probe_20261205 WHERE case_id=1;
SELECT COUNT(*), MAX(label) INTO @c, @label FROM wt_lifecycle_probe_20261205;
SELECT COUNT(*) INTO @a FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL;
SELECT 'committed_update' AS stage, @c AS current_rows, @a AS all_versions, @label AS current_label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@c=1 AND @a=2 AND (@label <=> 'Updated')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Committed update assertion failed';
    END IF;
END//
DELIMITER ;

DO SLEEP(0.05);
START TRANSACTION;
UPDATE wt_lifecycle_probe_20261205 SET label='RolledBack' WHERE case_id=1;
SELECT label INTO @inside FROM wt_lifecycle_probe_20261205 WHERE case_id=1;
SET @rollback_view = UTC_TIMESTAMP(6);
ROLLBACK;
SELECT COUNT(*), MAX(label) INTO @c, @label FROM wt_lifecycle_probe_20261205;
SELECT COUNT(*), COALESCE(SUM(label='RolledBack'),0) INTO @a, @aborted
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL;
SELECT 'rollback' AS stage, @inside AS value_inside_transaction,
       @c AS current_rows, @a AS all_versions, @label AS current_label,
       @aborted AS aborted_versions;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@c=1 AND @a=2 AND (@label <=> 'Updated')
            AND (@inside <=> 'RolledBack') AND @aborted=0) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Rollback assertion failed';
    END IF;
END//
DELIMITER ;

DO SLEEP(0.05);
START TRANSACTION;
DELETE FROM wt_lifecycle_probe_20261205 WHERE case_id=1;
COMMIT;
SELECT COUNT(*) INTO @c FROM wt_lifecycle_probe_20261205;
SELECT COUNT(*), MAX(ROW_END) INTO @a, @delete_at
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL;
SELECT 'committed_delete' AS stage, @c AS current_rows, @a AS all_versions;
SELECT COUNT(*), MAX(label) INTO @found, @recovered
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @update_at WHERE case_id=1;
SELECT 'historical_retrieval' AS stage, @found AS matching_rows, @recovered AS recovered_label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@c=0 AND @a=2 AND @found=1 AND (@recovered <=> 'Updated')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Delete or historical retrieval assertion failed';
    END IF;
END//
DELIMITER ;

DO SLEEP(0.05);
SET @deleted_view = UTC_TIMESTAMP(6);
DO SLEEP(0.05);
START TRANSACTION;
-- Reinsert the recovered value. This creates a new system-time version;
-- it does not rewrite the old history or erase the deletion gap.
INSERT INTO wt_lifecycle_probe_20261205(case_id, label) VALUES (1, @recovered);
COMMIT;
SELECT ROW_START INTO @restore_at FROM wt_lifecycle_probe_20261205 WHERE case_id=1;
SELECT COUNT(*), MAX(label) INTO @c, @label FROM wt_lifecycle_probe_20261205;
SELECT COUNT(*), COALESCE(SUM(label='RolledBack'),0) INTO @a, @aborted
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL;
SELECT 'restore' AS stage, @c AS current_rows, @a AS all_versions, @label AS current_label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@c=1 AND @a=3 AND (@label <=> 'Updated') AND @aborted=0) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Restore assertion failed';
    END IF;
    IF NOT (@before_insert < @insert_at AND @insert_at < @update_at
            AND @update_at < @rollback_view AND @rollback_view < @delete_at
            AND @delete_at < @deleted_view AND @deleted_view < @restore_at) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Timestamp ordering assertion failed';
    END IF;
END//
DELIMITER ;

SELECT case_id, label, ROW_START, ROW_END
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME ALL ORDER BY ROW_START;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @before_insert
WHERE case_id=1;
SELECT 'before_insert' AS viewpoint, @before_insert AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=0 AND (@v <=> NULL)) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'before_insert assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @insert_at
WHERE case_id=1;
SELECT 'insert_boundary' AS viewpoint, @insert_at AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=1 AND (@v <=> 'Original')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'insert_boundary assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @update_at
WHERE case_id=1;
SELECT 'update_boundary' AS viewpoint, @update_at AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=1 AND (@v <=> 'Updated')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'update_boundary assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @rollback_view
WHERE case_id=1;
SELECT 'rolled_back_view' AS viewpoint, @rollback_view AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=1 AND (@v <=> 'Updated')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'rolled_back_view assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @delete_at
WHERE case_id=1;
SELECT 'delete_boundary' AS viewpoint, @delete_at AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=0 AND (@v <=> NULL)) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'delete_boundary assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @deleted_view
WHERE case_id=1;
SELECT 'deleted_gap' AS viewpoint, @deleted_view AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=0 AND (@v <=> NULL)) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'deleted_gap assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*), MAX(label) INTO @n, @v
FROM wt_lifecycle_probe_20261205 FOR SYSTEM_TIME AS OF TIMESTAMP @restore_at
WHERE case_id=1;
SELECT 'restore_boundary' AS viewpoint, @restore_at AS system_time_utc, @n AS matching_rows, @v AS label;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@n=1 AND (@v <=> 'Updated')) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'restore_boundary assertion failed';
    END IF;
END//
DELIMITER ;

SELECT COUNT(*) INTO @articles_after FROM wikitime.wiki_articles;
SELECT COUNT(*) INTO @revisions_after FROM wikitime.wiki_revisions;
SELECT @articles_before AS articles_before, @articles_after AS articles_after,
       @revisions_before AS revisions_before, @revisions_after AS revisions_after;
DELIMITER //
BEGIN NOT ATOMIC
    IF NOT (@articles_before=@articles_after AND @revisions_before=@revisions_after) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'Source counts changed';
    END IF;
END//
DELIMITER ;

DROP TABLE wt_lifecycle_probe_20261205;
SELECT 'PASS: lifecycle, rollback, recovery and seven AS OF checks; scratch table removed' AS result;
