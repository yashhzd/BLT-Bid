# BLT-Bid

BCH bounty bidding system for GitHub issues. Built as a Cloudflare Python Worker with D1 database, following the [BLT-Leaf](https://github.com/OWASP-BLT/BLT-Leaf) pattern.

Part of the [OWASP BLT](https://github.com/OWASP-BLT/BLT) ecosystem. See [Issue #2092](https://github.com/OWASP-BLT/BLT/issues/2092) for the full spec.

## How It Works

1. **Coders** submit bids on GitHub issues, specifying how much BCH they want for solving it
2. **Repo owners** accept a bid, which generates a BCH escrow address
3. Owner sends BCH to the escrow address
4. Coder submits a PR; on merge, funds are released
5. A **dynamic SVG badge** can be embedded in GitHub issues to show the current highest bid

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/bid` | Submit a bid on an issue |
| `POST` | `/api/bid/accept` | Accept a bid (repo owner) |
| `GET` | `/api/bids/:id` | List all bids for an issue |
| `GET` | `/api/badge/:id` | Dynamic SVG badge |
| `GET` | `/api/issues` | List all tracked issues |
| `GET` | `/api/status` | Health check |

### Submit a Bid

```bash
curl -X POST https://your-worker.dev/api/bid \
  -H 'Content-Type: application/json' \
  -d '{
    "issue_url": "https://github.com/OWASP-BLT/BLT/issues/2092",
    "github_username": "yourname",
    "amount_bch": 0.05
  }'
```

### Embed Badge in GitHub Issues

```markdown
![Bounty](https://your-worker.dev/api/badge/1)
```

## Development

```bash
npm install
npm run db:create    # Create D1 database
npm run db:init      # Initialize schema
npm run dev          # Start local dev server
```

## Architecture

- **Runtime**: Cloudflare Workers (Python via Pyodide)
- **Database**: Cloudflare D1 (SQLite)
- **Frontend**: Static HTML served from `/public`
- **Pattern**: Same as [BLT-Leaf](https://github.com/OWASP-BLT/BLT-Leaf)

## Roadmap

- [x] Phase 1: Core bidding flow (submit, list, accept bids)
- [x] Phase 1: Dynamic SVG badge endpoint
- [ ] Phase 2: BCH wallet integration (HD wallet derivation, address generation)
- [ ] Phase 2: BCH block explorer polling for payment confirmation
- [ ] Phase 3: BLT-Action webhook integration (auto-release on PR merge)
- [ ] Phase 3: GitHub issue state sync

## License

MIT
