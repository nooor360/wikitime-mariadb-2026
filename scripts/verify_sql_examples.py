"""Execute the four documented read-only SQL examples using Docker Compose."""

import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = (
    '03_historical_queries.sql',
    '09_temporal_limitations_readonly.sql',
    '11_native_portion_queries.sql',
    '13_system_time_ranges.sql',
)


def main():
    load_dotenv(ROOT / '.env')
    password = os.getenv('WIKITIME_DB_PASSWORD', '')
    if not password or '\n' in password or '\r' in password:
        raise SystemExit('A nonempty single-line loader password is required.')
    # The first stdin line is the password; the remaining input is SQL.
    # No credential appears in command arguments or normal output.
    command = [
        'docker', 'compose', 'exec', '-T', 'db', 'sh', '-c',
        'IFS= read -r MYSQL_PWD && test -n "$MYSQL_PWD" || exit 1; '
        'export MYSQL_PWD; exec mariadb --protocol=TCP -h 127.0.0.1 '
        '-u wikitime_loader --batch --abort-source-on-error wikitime',
    ]
    for name in EXAMPLES:
        print(f'Verifying sql/{name}', flush=True)
        sql = (ROOT / 'sql' / name).read_bytes()
        result = subprocess.run(
            command, cwd=ROOT, input=password.encode('utf-8') + b'\n' + sql + b'\n',
            stdout=subprocess.PIPE,
        )
        output = result.stdout.decode('utf-8', errors='replace')
        print(output, end='', flush=True)
        result.check_returncode()
        if any('CHECK RESULTS' == field for line in output.splitlines()
               for field in line.split('\t')):
            raise SystemExit(f'SQL verification returned CHECK RESULTS: {name}')
    print('PASS: All four documented SQL examples executed.')


if __name__ == '__main__':
    main()
