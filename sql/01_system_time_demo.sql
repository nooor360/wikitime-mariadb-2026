USE wikitime;

CREATE TABLE article_demo (
    article_id INT PRIMARY KEY,
    title VARCHAR(100) NOT NULL,
    content TEXT NOT NULL
) WITH SYSTEM VERSIONING;

INSERT INTO article_demo (article_id, title, content)
VALUES (1, 'University History', 'The university opened in 2001.');

SELECT * FROM article_demo;

SELECT NOW(6) AS before_update;

UPDATE article_demo
SET content = 'The university opened in 2002.'
WHERE article_id = 1;

SELECT * FROM article_demo;

SELECT
    article_id,
    title,
    content,
    ROW_START,
    ROW_END
FROM article_demo
FOR SYSTEM_TIME ALL
ORDER BY ROW_START;