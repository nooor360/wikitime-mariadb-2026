-- Read-only tutorial: run after bootstrap, in the same SQL session.
USE wikitime;
SET time_zone = '+00:00';
SELECT label, valid_from, valid_to FROM wiki_portion_lab
WHERE case_id = 1 ORDER BY valid_from;
SELECT label, valid_from, valid_to, ROW_START, ROW_END
FROM wiki_portion_lab FOR SYSTEM_TIME ALL
WHERE case_id = 1 ORDER BY ROW_START, valid_from;
SELECT MIN(ROW_START) INTO @before_correction
FROM wiki_portion_lab FOR SYSTEM_TIME ALL WHERE case_id = 1;
SELECT MAX(ROW_START) INTO @after_correction
FROM wiki_portion_lab WHERE case_id = 1;
SELECT label FROM wiki_portion_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @before_correction
WHERE case_id = 1 AND valid_from <= '2020-04-01'
AND valid_to > '2020-04-01';
SELECT label FROM wiki_portion_lab
FOR SYSTEM_TIME AS OF TIMESTAMP @after_correction
WHERE case_id = 1 AND valid_from <= '2020-04-01'
AND valid_to > '2020-04-01';
