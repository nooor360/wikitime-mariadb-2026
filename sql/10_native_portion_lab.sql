-- Synthetic data only. Execute as a schema administrator on existing
-- restricted installations; fresh bootstrap uses its setup account.
-- Re-running this script does not add another version to a completed case.
USE wikitime;
SET time_zone = '+00:00';
CREATE TABLE IF NOT EXISTS wiki_portion_lab (
    case_id INT NOT NULL,
    label VARCHAR(40) NOT NULL,
    valid_from DATE NOT NULL,
    valid_to DATE NOT NULL,
    PERIOD FOR validity (valid_from, valid_to),
    PRIMARY KEY (case_id, valid_from)
) ENGINE=InnoDB WITH SYSTEM VERSIONING;

INSERT INTO wiki_portion_lab (case_id, label, valid_from, valid_to)
SELECT 1, 'Original', '2020-01-01', '2020-07-01'
WHERE NOT EXISTS (SELECT 1 FROM wiki_portion_lab WHERE case_id = 1);

SELECT SLEEP(0.05);
UPDATE wiki_portion_lab FOR PORTION OF validity
FROM '2020-03-01' TO '2020-05-01'
SET label = 'Corrected'
WHERE case_id = 1 AND label = 'Original'
  AND valid_from = '2020-01-01' AND valid_to = '2020-07-01';
