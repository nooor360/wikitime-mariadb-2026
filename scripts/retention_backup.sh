#!/usr/bin/env bash
# Run INSIDE the WikiTime MariaDB container, with an interactive terminal.
# Only three newly created research schemas and their synthetic rows are modified.
set -euo pipefail
umask 077
work=$(mktemp -d /tmp/wt-backup.XXXXXXXX)
suffix=${work##*.}
[[ $suffix =~ ^[a-zA-Z0-9]+$ ]] || exit 1
src="wt_backup_${suffix}_src"
plain="wt_backup_${suffix}_plain"
full="wt_backup_${suffix}_full"
created=()
cnf="$work/client.cnf"
cleanup() {
    local rc=$? db
    trap - EXIT
    for db in "${created[@]}"; do
        if ! mariadb --defaults-file="$cnf" --batch -e "DROP DATABASE \`$db\`" >/dev/null; then
            printf 'ERROR: cleanup failed for %s\n' "$db" >&2
            rc=1
        fi
    done
    rm -rf -- "$work"
    if (( rc == 0 )); then
        echo 'PASS: All three synthetic research schemas and temporary dumps removed.'
    else
        echo 'FAIL: experiment or cleanup failed; no application schema was targeted.' >&2
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
read -r -s -p 'MariaDB root password: ' pw
printf '\n'
pw=${pw//\\/\\\\}
pw=${pw//\"/\\\"}
printf '[client]\nuser=root\nprotocol=socket\npassword="%s"\n' "$pw" > "$cnf"
unset pw
q() {
    mariadb --defaults-file="$cnf" --batch --skip-column-names --raw \
        --database="$1" -e "SET SESSION time_zone='+00:00'; $2"
}
expect() {
    local label=$1 expected=$2 actual=$3
    if [[ "$actual" != "$expected" ]]; then
        printf 'FAIL: %s\nexpected: %s\nactual: %s\n' "$label" "$expected" "$actual" >&2
        exit 1
    fi
    printf 'PASS: %s = %s\n' "$label" "$actual"
}
counts() {
    q "$1" 'SELECT (SELECT COUNT(*) FROM history_demo), (SELECT COUNT(*) FROM history_demo FOR SYSTEM_TIME ALL);'
}
versions() {
    q "$1" 'SELECT case_id,label,ROW_START,ROW_END FROM history_demo FOR SYSTEM_TIME ALL ORDER BY case_id,ROW_START,ROW_END;'
}
view() {
    q "$1" "SELECT COALESCE(GROUP_CONCAT(label ORDER BY case_id),'NONE') FROM history_demo FOR SYSTEM_TIME AS OF TIMESTAMP '$2';"
}
source_counts() {
    q wikitime 'SELECT (SELECT COUNT(*) FROM wiki_articles),(SELECT COUNT(*) FROM wiki_revisions);'
}
create_schema() {
    # No IF NOT EXISTS: a collision aborts and cannot claim an existing schema.
    q information_schema "CREATE DATABASE \`$1\`;"
    created+=("$1")
}
restore_dump() {
    local db=$1 file=$2
    # The dump is generated from one synthetic table, without --databases.
    mariadb --defaults-file="$cnf" --database="$db" --init-command="SET SESSION time_zone='+00:00', SESSION system_versioning_insert_history=1" < "$file"
}

printf 'Server / UTC / secure_timestamp / session AS OF:\n'
q information_schema 'SELECT VERSION(),UTC_TIMESTAMP(6),@@secure_timestamp,@@SESSION.system_versioning_asof;'
mariadb-dump --version
expect 'session system_versioning_asof' 'DEFAULT' "$(q information_schema 'SELECT @@SESSION.system_versioning_asof;')"
before=$(source_counts)
expect 'pinned source counts before' $'6\t72' "$before"
for db in "$src" "$plain" "$full"; do create_schema "$db"; done
q "$src" "CREATE TABLE history_demo (case_id INT NOT NULL PRIMARY KEY, label VARCHAR(32) NOT NULL) ENGINE=InnoDB WITH SYSTEM VERSIONING;
INSERT INTO history_demo VALUES (1,'Original');
DO SLEEP(0.10);
UPDATE history_demo SET label='Intermediate' WHERE case_id=1;
DO SLEEP(0.10);
UPDATE history_demo SET label='Current' WHERE case_id=1;"
expect 'source current/all versions' $'1\t3' "$(counts "$src")"
original=$(versions "$src")
printf 'Source versions (id, label, ROW_START, ROW_END):\n%s\n' "$original"
old=$(q "$src" "SELECT ROW_START FROM history_demo FOR SYSTEM_TIME ALL WHERE label='Original';")
mid=$(q "$src" "SELECT ROW_START FROM history_demo FOR SYSTEM_TIME ALL WHERE label='Intermediate';")
now=$(q "$src" "SELECT ROW_START FROM history_demo WHERE label='Current';")
# A bounded cutoff strictly between the two historical end timestamps.
cutoff=$(q "$src" "SELECT DATE_FORMAT(DATE_ADD(CAST('$mid' AS DATETIME(6)), INTERVAL 1 MICROSECOND),'%Y-%m-%d %H:%i:%s.%f');")
expect 'cutoff strictly between historical ends' 1 "$(q "$src" "SELECT ('$mid' < '$cutoff' AND '$cutoff' < '$now');")"
expect 'source AS OF original' Original "$(view "$src" "$old")"
expect 'source AS OF intermediate' Intermediate "$(view "$src" "$mid")"
expect 'source AS OF current' Current "$(view "$src" "$now")"

# Both backups have identical options except the history flag.
dump=(mariadb-dump --defaults-file="$cnf" --single-transaction --skip-add-drop-table --skip-add-locks --skip-disable-keys)
"${dump[@]}" "$src" history_demo > "$work/current.sql"
"${dump[@]}" --dump-history "$src" history_demo > "$work/history.sql"
printf 'Dump byte counts (default / history):\n'
wc -c "$work/current.sql" "$work/history.sql" | sed "s|$work/||g"
printf 'Dump SHA-256 (default / history):\n'
(cd "$work" && sha256sum current.sql history.sql)
restore_dump "$plain" "$work/current.sql"
expect 'default restore current/all versions' $'1\t1' "$(counts "$plain")"
expect 'default restore current label' Current "$(q "$plain" 'SELECT label FROM history_demo;')"
expect 'default restore old AS OF' NONE "$(view "$plain" "$old")"
printf 'Default restored versions:\n%s\n' "$(versions "$plain")"

printf 'Retention cutoff (UTC): %s\n' "$cutoff"
q "$src" "DELETE HISTORY FROM history_demo BEFORE SYSTEM_TIME TIMESTAMP '$cutoff';"
expect 'after selective purge current/all versions' $'1\t2' "$(counts "$src")"
expect 'purged old AS OF' NONE "$(view "$src" "$old")"
expect 'retained middle AS OF' Intermediate "$(view "$src" "$mid")"
expect 'retained current AS OF' Current "$(view "$src" "$now")"
printf 'After selective purge:\n%s\n' "$(versions "$src")"
q "$src" 'DELETE HISTORY FROM history_demo;'
expect 'after full history purge current/all versions' $'1\t1' "$(counts "$src")"
expect 'purged middle AS OF' NONE "$(view "$src" "$mid")"
expect 'current after full history purge' Current "$(q "$src" 'SELECT label FROM history_demo;')"

# Restore the pre-purge history-aware backup into a new, empty schema.
restore_dump "$full" "$work/history.sql"
expect 'history restore current/all versions' $'1\t3' "$(counts "$full")"
restored=$(versions "$full")
printf 'History-aware restored versions:\n%s\n' "$restored"
if [[ "$restored" != "$original" ]]; then
    echo 'FAIL: original and restored row labels or exact system timestamps differ.' >&2
    exit 1
fi
echo 'PASS: All three row versions and exact system timestamps match the original.'
expect 'history restore original AS OF' Original "$(view "$full" "$old")"
expect 'history restore intermediate AS OF' Intermediate "$(view "$full" "$mid")"
expect 'history restore current AS OF' Current "$(view "$full" "$now")"
expect 'pinned source counts after' "$before" "$(source_counts)"
echo 'PASS: Retention and historical logical backup/restore assertions.'
