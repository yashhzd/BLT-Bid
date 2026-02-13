-- BLT-Bid: BCH Bidding System for GitHub Issues
-- D1 Database Schema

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
);

CREATE TABLE IF NOT EXISTS bids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL,
    coder_github_username TEXT NOT NULL,
    amount_bch REAL NOT NULL,
    status TEXT DEFAULT 'pending',  -- pending, accepted, rejected, paid
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (issue_id) REFERENCES issues(id)
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bid_id INTEGER NOT NULL,
    bch_address TEXT NOT NULL,
    tx_hash TEXT,
    amount_bch REAL NOT NULL,
    confirmed INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (bid_id) REFERENCES bids(id)
);

CREATE INDEX IF NOT EXISTS idx_issues_repo ON issues(repo_owner, repo_name);
CREATE INDEX IF NOT EXISTS idx_issues_number ON issues(issue_number);
CREATE INDEX IF NOT EXISTS idx_bids_issue ON bids(issue_id);
CREATE INDEX IF NOT EXISTS idx_bids_user ON bids(coder_github_username);
CREATE INDEX IF NOT EXISTS idx_transactions_bid ON transactions(bid_id);
