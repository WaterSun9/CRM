# Offline check of export_tables.py paging (2026-12-06, the 6 Dec activity_log failure). No network.
# Run: python3 scripts/backup/test_export_tables.py
import sys, uuid, random, json, urllib.parse
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import export_tables as et
random.seed(7)

def make_server(n, insert_at_request=None, inserts=0, delete_at_request=None, deletes=0, has_id=True):
    table = [{'id': str(uuid.UUID(int=random.getrandbits(128))), 'msg': f'r{i}'} for i in range(n)]
    state = {'calls': 0}
    def request(url, key, extra=None):
        extra = extra or {}
        state['calls'] += 1
        if insert_at_request and state['calls'] == insert_at_request:
            for i in range(inserts): table.append({'id': str(uuid.UUID(int=random.getrandbits(128))), 'msg': f'new{i}'})
        if delete_at_request and state['calls'] == delete_at_request:
            for _ in range(deletes): table.pop(random.randrange(len(table)))
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        rows = list(table)
        if not has_id and ('order' in q and q['order'].startswith('id')): return 400, {}, b'{"code":"42703"}'
        if 'id' in q and q['id'].startswith('gt.'):
            if not has_id: return 400, {}, b'{}'
            rows = [r for r in rows if r['id'] > q['id'][3:]]
        if q.get('order', '').startswith('id'): rows.sort(key=lambda r: r['id'])
        if 'limit' in q: page = rows[:int(q['limit'])]
        else:
            a, b = map(int, extra.get('Range', '0-999').split('-')); page = rows[a:b + 1]
        return 206, {'Content-Range': f'0-{len(page)}/{len(table)}'}, json.dumps(page).encode()
    return request, table

ok = True
def check(name, cond, info=''):
    global ok
    print(('PASS ' if cond else 'FAIL ') + name, info); ok = ok and cond

# 1. The 6 Dec case: 74,067 rows, 2 written in the middle.
req, table = make_server(74067, insert_at_request=40, inserts=2); et.request = req
rows, start, end = et.export_table('http://x', 'k', 'activity_log', 'id.asc', 'id')
ids = [r['id'] for r in rows]
fail, warn = et.check_count('activity_log', len(rows), start, end)
check('6 Dec case: no duplicates', len(ids) == len(set(ids)), f'saved {len(rows)} start {start} end {end}')
check('6 Dec case: every row that existed at the start is saved', len(rows) >= 74067)
check('6 Dec case: passes with a warning, not a failure', fail is None and warn is not None, warn or '')

# 2. Old behaviour for comparison (offset paging), same situation.
random.seed(7); req, table = make_server(74067, insert_at_request=40, inserts=2); et.request = req
rows_old, s_old, _ = et.export_table('http://x', 'k', 'activity_log', 'id.asc', None)
print('     (offset paging, same case: saved', len(rows_old), 'rows, duplicates removed by the new de-dupe)')

# 3. Quiet table: exact match, no warning.
req, table = make_server(2500); et.request = req
rows, start, end = et.export_table('http://x', 'k', 't', 'id.asc', 'id')
check('quiet table: exact', et.check_count('t', len(rows), start, end) == (None, None) and len(rows) == 2500)

# 4. Rows really missing must still fail.
check('missing rows still fail', et.check_count('t', 2400, 2500, 2500)[0] is not None)

# 5. Rows deleted during the run: warning, not failure.
req, table = make_server(3000, delete_at_request=2, deletes=3); et.request = req
rows, start, end = et.export_table('http://x', 'k', 't', 'id.asc', 'id')
fail, warn = et.check_count('t', len(rows), start, end)
check('rows deleted meanwhile: no failure', fail is None, f'saved {len(rows)} start {start} end {end}')

# 6. Table with no id column: falls back to offset paging.
req, table = make_server(1500, has_id=False); et.request = req
rows, start, end = et.export_table('http://x', 'k', 'v_view', 'id.asc', 'id')
check('no id column: offset fallback saves all', len(rows) == 1500)

# 7. Small table (< 1 page): no extra count request needed.
req, table = make_server(10); et.request = req
rows, start, end = et.export_table('http://x', 'k', 'small', 'id.asc', 'id')
check('small table', len(rows) == 10 and start == end == 10)
print('ALL PASSED' if ok else 'SOME FAILED')
sys.exit(0 if ok else 1)
