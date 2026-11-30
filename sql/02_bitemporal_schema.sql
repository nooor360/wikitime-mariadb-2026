-- WikiTime: Bitemporal Wikipedia Database
-- MariaDB version: 11.8.10
--
-- Application time: When a Wikipedia revision was valid.
-- System time: When MariaDB stored or corrected that record.

CREATE DATABASE IF NOT EXISTS wikitime;

USE wikitime;

-- Table 1: Stores information about Wikipedia articles.

CREATE TABLE IF NOT EXISTS wiki_articles (

    article_id BIGINT NOT NULL PRIMARY KEY,

    title VARCHAR(255) NOT NULL,

    source_url VARCHAR(1000) NOT NULL

) ENGINE=InnoDB;


-- Table 2: Stores actual Wikipedia revision histories.
--
-- Wikipedia validity is represented by valid_from / valid_to.
-- MariaDB system versioning records subsequent database changes.

CREATE TABLE IF NOT EXISTS wiki_revisions (

    revision_id BIGINT NOT NULL PRIMARY KEY,

    article_id BIGINT NOT NULL,

    editor_name VARCHAR(255),

    edit_comment TEXT,

    content MEDIUMTEXT NOT NULL,

    valid_from DATETIME(6) NOT NULL,

    valid_to DATETIME(6) NOT NULL,

    PERIOD FOR wikipedia_validity (valid_from, valid_to),

    INDEX idx_article_validity (
        article_id,
        valid_from,
        valid_to
    )

) ENGINE=InnoDB WITH SYSTEM VERSIONING;