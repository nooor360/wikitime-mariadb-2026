#!/usr/bin/env python3
"""Collect public revision metadata, independently of WikiTime's pinned fixture."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = 'https://en.wikipedia.org/w/api.php'
AGENT = 'WikiTimeUniversityResearch/1.0 (https://github.com/nooor360/wikitime-mariadb-2026)'
TITLES = ['MariaDB', 'Herman Hollerith', 'Relational database', 'SQL', 'IBM', 'Bremen']
CUTOFF = '2026-11-30T00:00:00Z'  # exclusive, as in the pinned snapshot
LAST_SECOND = '2026-11-29T23:59:59Z'


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('wb') as f:
        f.write(gzip.compress(json.dumps(data, ensure_ascii=False,
                                        separators=(',', ':')).encode(), mtime=0))
    temp.replace(path)


def load(path):
    with gzip.open(path, 'rt', encoding='utf-8') as f:
        return json.load(f)


def retry_wait(value, fallback):
    if value:
        try:
            return max(fallback, float(value))
        except ValueError:
            try:
                return max(fallback, (parsedate_to_datetime(value) -
                                      datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError):
                pass
    return fallback


def request(params):
    url = API + '?' + urlencode(dict(action='query', format='json',
                                    formatversion=2, maxlag=5, **params))
    for attempt in range(6):
        delay = min(120, 5 * 2 ** attempt)
        time.sleep(1)
        try:
            req = Request(url, headers={'User-Agent': AGENT, 'Accept-Encoding': 'gzip'})
            with urlopen(req, timeout=60) as response:
                body = response.read()
                if response.headers.get('Content-Encoding') == 'gzip':
                    body = gzip.decompress(body)
                retry_after = response.headers.get('Retry-After')
            data = json.loads(body)
            if 'error' not in data:
                return data
            if data['error'].get('code') not in ('maxlag', 'ratelimited', 'readonly'):
                raise RuntimeError(f"API error: {data['error']}")
            delay = retry_wait(retry_after, delay)
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504):
                raise
            delay = retry_wait(exc.headers.get('Retry-After'), delay)
        except (URLError, TimeoutError, json.JSONDecodeError):
            pass
        if attempt < 5:
            print(f'Temporary API/network error; retrying after {delay:.0f}s', flush=True)
            time.sleep(delay)
    raise RuntimeError('API unavailable after retries. Rerun the same command to resume.')


def collect(state, checkpoint, cap, fetch=request):
    for title in TITLES:
        entry = state['articles'].setdefault(title, {'status': 'pending', 'revisions': [],
                                                     'continuation': {}})
        if entry['status'] in ('complete', 'capped'):
            continue
        seen = {r['revid'] for r in entry['revisions']}
        while len(entry['revisions']) < cap:
            params = {'prop': 'revisions', 'rvprop': 'ids|timestamp|size',
                      'rvdir': 'newer', 'rvend': LAST_SECOND,
                      'rvlimit': min(500, cap - len(entry['revisions']))}
            if 'pageid' in entry:
                params['pageids'] = entry['pageid']
            else:
                params['titles'] = title
            params.update(entry['continuation'])
            result = fetch(params)
            pages = result['query']['pages']
            if len(pages) != 1 or pages[0].get('missing') or 'pageid' not in pages[0]:
                raise RuntimeError(f'Page unavailable: {title}')
            page = pages[0]
            if entry.get('pageid', page['pageid']) != page['pageid']:
                raise RuntimeError(f'Page identity changed: {title}')
            entry['pageid'] = page['pageid']
            entry['resolved_title'] = page['title']
            old_token = entry['continuation']
            for row in page.get('revisions', []):
                rid, stamp = row['revid'], row['timestamp']
                if rid in seen:
                    raise RuntimeError(f'Duplicate revision {rid}')
                if not stamp < CUTOFF:
                    raise RuntimeError(f'Revision beyond cutoff: {rid}')
                if entry['revisions'] and stamp < entry['revisions'][-1]['timestamp']:
                    raise RuntimeError(f'Nonmonotonic revision order: {rid}')
                seen.add(rid)
                entry['revisions'].append({k: row[k] for k in
                                           ('revid', 'parentid', 'timestamp', 'size') if k in row})
            entry['continuation'] = result.get('continue', {})
            if not entry['continuation']:
                entry['status'] = 'complete'
            elif len(entry['revisions']) >= cap:
                entry['status'] = 'capped'
            elif entry['continuation'] == old_token:
                raise RuntimeError('API continuation did not advance')
            save(checkpoint, state)
            print(f"{title}: {len(entry['revisions']):,} revisions ({entry['status']})", flush=True)
            if entry['status'] != 'pending':
                break
    return state


def validate(state):
    seen = set()
    years = Counter()
    if set(state['articles']) != set(TITLES):
        raise ValueError('Missing articles')
    pageids = set()
    for title, entry in state['articles'].items():
        rows = entry['revisions']
        if not rows or entry['status'] not in ('complete', 'capped'):
            raise ValueError(f'Incomplete collection: {title}')
        if entry['pageid'] in pageids:
            raise ValueError('Duplicate page identity')
        pageids.add(entry['pageid'])
        prev = ''
        for row in rows:
            stamp = row['timestamp']
            datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ')
            if row['revid'] in seen or not prev <= stamp < CUTOFF:
                raise ValueError(f'Duplicate or unordered revision: {row}')
            seen.add(row['revid'])
            years[stamp[:4]] += 1
            prev = stamp
        print(f"{title}: {len(rows):,} | {rows[0]['timestamp'][:10]} to "
              f"{rows[-1]['timestamp'][:10]} | {entry['status']}")
    print(f'TOTAL: {len(seen):,} unique revisions; {len(pageids)} pages')
    print('YEAR COUNTS:', json.dumps(dict(sorted(years.items()))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--max-per-article', type=int, default=20000)
    args = parser.parse_args()
    if not 1 <= args.max_per_article <= 20000:
        parser.error('max-per-article must be 1..20000')
    out = args.output.expanduser()
    checkpoint = out.with_name(out.name + '.checkpoint.gz')
    if out.exists():
        print('Existing final dataset; validating without API requests.')
        state = load(out)
        if state['max_per_article'] != args.max_per_article:
            raise ValueError('Use a new output path for a different cap')
    else:
        state = load(checkpoint) if checkpoint.exists() else {
            'source': API, 'cutoff_exclusive': CUTOFF, 'max_per_article': args.max_per_article,
            'selection': 'oldest accessible revisions first, metadata only',
            'started_utc': now(), 'articles': {}}
        if state['max_per_article'] != args.max_per_article or state['cutoff_exclusive'] != CUTOFF:
            raise ValueError('Checkpoint configuration mismatch; use original arguments')
        collect(state, checkpoint, args.max_per_article)
        state['finished_utc'] = now()
        save(out, state)
    validate(state)
    print('SHA256:', hashlib.sha256(out.read_bytes()).hexdigest())
    print('PASS: Extended revision metadata saved to', out)
    if checkpoint.exists():
        checkpoint.unlink()


if __name__ == '__main__':
    main()
