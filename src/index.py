from js import Response, fetch, Headers, URL, Object, Date
from pyodide.ffi import to_js
import json
import re
from datetime import datetime, timezone

_schema_init_attempted = False


def parse_issue_url(issue_url):
    """Parse GitHub issue URL to extract owner, repo, and issue number."""
    pattern = r'https?://github\.com/([^/]+)/([^/]+)/issues/(\d+)'
    match = re.match(pattern, issue_url)
    if match:
        return {
            'owner': match.group(1),
            'repo': match.group(2),
            'issue_number': int(match.group(3))
        }
    return None


def get_db(env):
    """Get D1 database binding from env."""
    for name in ['bid_tracker', 'DB']:
        if hasattr(env, name):
            return getattr(env, name)
    raise Exception("Database binding not found. Configure a D1 database in wrangler.toml.")


async def init_database_schema(env):
    """Initialize database schema (idempotent)."""
    global _schema_init_attempted
    if _schema_init_attempted:
        return
    _schema_init_attempted = True

    try:
        db = get_db(env)

        await db.prepare('''
            CREATE TABLE IF NOT EXISTS issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                github_url TEXT NOT NULL UNIQUE,
                repo_owner TEXT NOT NULL,
                repo_name TEXT NOT NULL,
                issue_number INTEGER NOT NULL,
                title TEXT,
                state TEXT DEFAULT 'open',
                highest_bid_bch REAL DEFAULT 0.0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''').run()

        await db.prepare('''
            CREATE TABLE IF NOT EXISTS bids (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                issue_id INTEGER NOT NULL,
                coder_github_username TEXT NOT NULL,
                amount_bch REAL NOT NULL,
                status TEXT DEFAULT 'pending',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (issue_id) REFERENCES issues(id)
            )
        ''').run()

        await db.prepare('''
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bid_id INTEGER NOT NULL,
                bch_address TEXT NOT NULL,
                tx_hash TEXT,
                amount_bch REAL NOT NULL,
                confirmed INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (bid_id) REFERENCES bids(id)
            )
        ''').run()

        await db.prepare('CREATE INDEX IF NOT EXISTS idx_issues_repo ON issues(repo_owner, repo_name)').run()
        await db.prepare('CREATE INDEX IF NOT EXISTS idx_bids_issue ON bids(issue_id)').run()
        await db.prepare('CREATE INDEX IF NOT EXISTS idx_bids_user ON bids(coder_github_username)').run()

    except Exception as e:
        print(f"Schema init: {str(e)}")


async def fetch_issue_title(owner, repo, issue_number):
    """Fetch issue title from GitHub API."""
    headers = {
        'User-Agent': 'BLT-Bid/1.0',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28'
    }
    url = f"https://api.github.com/repos/{owner}/{repo}/issues/{issue_number}"
    options = to_js({"method": "GET", "headers": headers}, dict_converter=Object.fromEntries)
    response = await fetch(url, options)

    if response.status != 200:
        return None

    data = (await response.json()).to_py()
    return data.get('title', '')


def json_response(data, status=200, cors_headers=None):
    """Create a JSON Response with CORS headers."""
    headers = {'Content-Type': 'application/json'}
    if cors_headers:
        headers.update(cors_headers)
    return Response.new(json.dumps(data), {'status': status, 'headers': headers})


async def handle_submit_bid(request, env, cors_headers):
    """POST /api/bid - Submit a bid on a GitHub issue."""
    try:
        data = (await request.json()).to_py()
        issue_url = data.get('issue_url', '').strip()
        username = data.get('github_username', '').strip()
        amount = data.get('amount_bch')

        if not issue_url or not username or not amount:
            return json_response({'error': 'issue_url, github_username, and amount_bch are required'}, 400, cors_headers)

        try:
            amount = float(amount)
        except (ValueError, TypeError):
            return json_response({'error': 'amount_bch must be a number'}, 400, cors_headers)

        if amount <= 0:
            return json_response({'error': 'amount_bch must be positive'}, 400, cors_headers)

        parsed = parse_issue_url(issue_url)
        if not parsed:
            return json_response({'error': 'Invalid GitHub issue URL. Expected: https://github.com/owner/repo/issues/123'}, 400, cors_headers)

        db = get_db(env)

        # Upsert the issue
        issue_result = await db.prepare(
            'SELECT id, highest_bid_bch FROM issues WHERE github_url = ?'
        ).bind(issue_url).first()

        if issue_result:
            issue_result = issue_result.to_py()
            issue_id = issue_result['id']
        else:
            title = await fetch_issue_title(parsed['owner'], parsed['repo'], parsed['issue_number'])
            await db.prepare('''
                INSERT INTO issues (github_url, repo_owner, repo_name, issue_number, title)
                VALUES (?, ?, ?, ?, ?)
            ''').bind(
                issue_url, parsed['owner'], parsed['repo'],
                parsed['issue_number'], title or ''
            ).run()

            new_issue = await db.prepare(
                'SELECT id FROM issues WHERE github_url = ?'
            ).bind(issue_url).first()
            new_issue = new_issue.to_py()
            issue_id = new_issue['id']

        # Insert the bid
        await db.prepare('''
            INSERT INTO bids (issue_id, coder_github_username, amount_bch)
            VALUES (?, ?, ?)
        ''').bind(issue_id, username, amount).run()

        # Update highest bid if this one is higher
        await db.prepare('''
            UPDATE issues SET highest_bid_bch = MAX(highest_bid_bch, ?),
                             updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''').bind(amount, issue_id).run()

        return json_response({
            'success': True,
            'issue_id': issue_id,
            'bid_amount': amount,
            'username': username
        }, 201, cors_headers)

    except Exception as e:
        return json_response({'error': str(e)}, 500, cors_headers)


async def handle_list_bids(env, issue_id, cors_headers):
    """GET /api/bids/:issue_id - List all bids for an issue."""
    try:
        db = get_db(env)

        issue = await db.prepare('SELECT * FROM issues WHERE id = ?').bind(int(issue_id)).first()
        if not issue:
            return json_response({'error': 'Issue not found'}, 404, cors_headers)
        issue = issue.to_py()

        bids_result = await db.prepare('''
            SELECT id, coder_github_username, amount_bch, status, created_at
            FROM bids WHERE issue_id = ?
            ORDER BY amount_bch DESC
        ''').bind(int(issue_id)).all()

        bids = bids_result.results.to_py() if hasattr(bids_result, 'results') else []

        return json_response({
            'issue': issue,
            'bids': bids,
            'total_bids': len(bids)
        }, 200, cors_headers)

    except Exception as e:
        return json_response({'error': str(e)}, 500, cors_headers)


async def handle_list_issues(env, cors_headers):
    """GET /api/issues - List all tracked issues with bid counts."""
    try:
        db = get_db(env)
        result = await db.prepare('''
            SELECT i.*, COUNT(b.id) as bid_count
            FROM issues i
            LEFT JOIN bids b ON b.issue_id = i.id
            WHERE i.state = 'open'
            GROUP BY i.id
            ORDER BY i.highest_bid_bch DESC
        ''').all()

        issues = result.results.to_py() if hasattr(result, 'results') else []
        return json_response({'issues': issues}, 200, cors_headers)

    except Exception as e:
        return json_response({'error': str(e)}, 500, cors_headers)


async def handle_badge(env, issue_id, cors_headers):
    """GET /api/badge/:issue_id - Dynamic SVG badge showing highest bid."""
    try:
        db = get_db(env)
        issue = await db.prepare(
            'SELECT highest_bid_bch, title FROM issues WHERE id = ?'
        ).bind(int(issue_id)).first()

        amount = 0
        if issue:
            issue = issue.to_py()
            amount = issue.get('highest_bid_bch', 0)
            label = f"{amount:.4f} BCH" if amount > 0 else "No bids"
        else:
            label = "Not tracked"

        label_text = "Bounty"
        label_width = len(label_text) * 7 + 10
        value_width = len(label) * 7 + 10
        total_width = label_width + value_width

        color = "#4c1" if amount and amount > 0 else "#999"

        svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{total_width}" height="20">
  <linearGradient id="b" x2="0" y2="100%">
    <stop offset="0" stop-color="#bbb" stop-opacity=".1"/>
    <stop offset="1" stop-opacity=".1"/>
  </linearGradient>
  <clipPath id="a">
    <rect width="{total_width}" height="20" rx="3" fill="#fff"/>
  </clipPath>
  <g clip-path="url(#a)">
    <rect width="{label_width}" height="20" fill="#555"/>
    <rect x="{label_width}" width="{value_width}" height="20" fill="{color}"/>
    <rect width="{total_width}" height="20" fill="url(#b)"/>
  </g>
  <g fill="#fff" text-anchor="middle" font-family="DejaVu Sans,Verdana,Geneva,sans-serif" font-size="11">
    <text x="{label_width / 2}" y="15" fill="#010101" fill-opacity=".3">{label_text}</text>
    <text x="{label_width / 2}" y="14">{label_text}</text>
    <text x="{label_width + value_width / 2}" y="15" fill="#010101" fill-opacity=".3">{label}</text>
    <text x="{label_width + value_width / 2}" y="14">{label}</text>
  </g>
</svg>'''

        return Response.new(svg, {
            'status': 200,
            'headers': {
                'Content-Type': 'image/svg+xml',
                'Cache-Control': 'no-cache, max-age=300',
                **cors_headers
            }
        })

    except Exception as e:
        svg = '<svg xmlns="http://www.w3.org/2000/svg" width="88" height="20"><rect width="88" height="20" rx="3" fill="#e05d44"/><text x="44" y="14" fill="#fff" text-anchor="middle" font-family="sans-serif" font-size="11">error</text></svg>'
        return Response.new(svg, {
            'status': 500,
            'headers': {'Content-Type': 'image/svg+xml', **cors_headers}
        })


async def handle_accept_bid(request, env, cors_headers):
    """POST /api/bid/accept - Accept a bid (repo owner action)."""
    try:
        data = (await request.json()).to_py()
        bid_id = data.get('bid_id')

        if not bid_id:
            return json_response({'error': 'bid_id is required'}, 400, cors_headers)

        db = get_db(env)

        bid = await db.prepare('SELECT * FROM bids WHERE id = ?').bind(int(bid_id)).first()
        if not bid:
            return json_response({'error': 'Bid not found'}, 404, cors_headers)
        bid = bid.to_py()

        if bid['status'] != 'pending':
            return json_response({'error': f"Bid already {bid['status']}"}, 400, cors_headers)

        # Mark bid as accepted
        await db.prepare(
            "UPDATE bids SET status = 'accepted' WHERE id = ?"
        ).bind(int(bid_id)).run()

        # Reject other pending bids for this issue
        await db.prepare('''
            UPDATE bids SET status = 'rejected'
            WHERE issue_id = ? AND id != ? AND status = 'pending'
        ''').bind(bid['issue_id'], int(bid_id)).run()

        # Generate a BCH address for payment (placeholder for Phase 2)
        bch_address = generate_bch_address()

        # Create transaction record
        await db.prepare('''
            INSERT INTO transactions (bid_id, bch_address, amount_bch)
            VALUES (?, ?, ?)
        ''').bind(int(bid_id), bch_address, bid['amount_bch']).run()

        return json_response({
            'success': True,
            'bid_id': bid_id,
            'bch_address': bch_address,
            'amount_bch': bid['amount_bch'],
            'message': f"Send {bid['amount_bch']} BCH to {bch_address} to fund this bounty"
        }, 200, cors_headers)

    except Exception as e:
        return json_response({'error': str(e)}, 500, cors_headers)


def generate_bch_address():
    """Generate a BCH address for escrow.

    TODO Phase 2: Implement HD wallet derivation using bitcash or
    integrate with a BCH payment processor API.
    """
    return "bitcoincash:placeholder_implement_in_phase2"


async def handle_status(env, cors_headers):
    """GET /api/status - Health check."""
    try:
        db = get_db(env)
        return json_response({
            'status': 'ok',
            'database_configured': True,
            'environment': getattr(env, 'ENVIRONMENT', 'unknown')
        }, 200, cors_headers)
    except Exception as e:
        return json_response({
            'status': 'error',
            'database_configured': False,
            'error': str(e)
        }, 500, cors_headers)


async def on_fetch(request, env):
    """Main request handler."""
    url = URL.new(request.url)
    path = url.pathname

    cors_headers = {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type',
    }

    if request.method == 'OPTIONS':
        return Response.new('', {'headers': cors_headers})

    if path == '/' or path == '/index.html':
        if hasattr(env, 'ASSETS'):
            return await env.ASSETS.fetch(request)
        return Response.new('BLT-Bid API is running', {'headers': {**cors_headers, 'Content-Type': 'text/html'}})

    if path.startswith('/api/'):
        await init_database_schema(env)

    if path == '/api/bid' and request.method == 'POST':
        return await handle_submit_bid(request, env, cors_headers)

    if path == '/api/bid/accept' and request.method == 'POST':
        return await handle_accept_bid(request, env, cors_headers)

    bids_match = re.match(r'^/api/bids/(\d+)$', path)
    if bids_match and request.method == 'GET':
        return await handle_list_bids(env, bids_match.group(1), cors_headers)

    badge_match = re.match(r'^/api/badge/(\d+)$', path)
    if badge_match and request.method == 'GET':
        return await handle_badge(env, badge_match.group(1), cors_headers)

    if path == '/api/issues' and request.method == 'GET':
        return await handle_list_issues(env, cors_headers)

    if path == '/api/status' and request.method == 'GET':
        return await handle_status(env, cors_headers)

    if hasattr(env, 'ASSETS'):
        return await env.ASSETS.fetch(request)

    return Response.new('Not Found', {'status': 404, 'headers': cors_headers})
