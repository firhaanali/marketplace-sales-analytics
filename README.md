# Marketplace Sales Analytics

Sales, profit, stock and promotion analytics for a fashion seller on **TikTok Shop, Shopee and Lazada**.

The app was built for, and runs in production at, a small Indonesian fashion business. This repository is a
cleaned snapshot for portfolio purposes: the shop's name, products, creators and data were replaced with a sample
shop ("Toko Contoh"), and the private history, operating notes and business figures are not included.

> The interface and most code comments are in Bahasa Indonesia, the language of its users.

## What it does

- **Order and settlement ETL.** Pulls orders, settlements, fees, returns and ad spend from the three marketplace
  APIs on a schedule (plus webhooks), and accepts the marketplaces' Excel exports as a manual fallback. Split items
  are allocated proportionally, and a cross-month settlement scan catches orders that settle after their month.
- **Profit you can bank on.** Gross profit is anchored to the settlement amount that actually reaches the bank,
  not rebuilt from listed price minus fees (that drifted by several percent on real data). Cost of goods comes from
  a dated HPP (COGS) history with SKU aliases per marketplace.
- **Warehouse stock as the source of truth.** An append-only ledger (stock counts, receipts, returns) plus sales
  read from orders gives physical and available stock; available stock can be mirrored to every channel, with an
  emergency brake and a shadow mode to compare against an existing tool before switching over.
- **Pricing and promotions with a break-even guard.** Flash sales, discounts, bundles and vouchers are suggested
  from real margins; nothing below break-even goes out automatically. Campaign templates from TikTok are filled
  with safe prices.
- **Writing back to the stores, safely.** Price, promotion, voucher and stock writes go through a preview, a
  short-lived signed confirmation token that carries the exact payload, then a read-back from the marketplace and
  an audit log entry.
- **Creators and affiliates.** Creator discovery and invitations, sample-request advice from the creator's track
  record and the product's payback, and commission rules.
- **Alerts that reach the owner.** Email and web push for things that need action (expiring connections, orders
  sold at a loss, vouchers about to end, pending platform campaign registrations), and a weekly diff of the
  marketplaces' own API catalogues so new endpoints are noticed.
- **Operations.** Order list and shipping labels, return handling with evidence, COD risk, fake-order flags.

## Architecture

```
Marketplace APIs ──┐                      ┌─> React (Vite, TypeScript, Tailwind, React Query)
Webhooks ──────────┼─> FastAPI (async) ───┤
Excel exports ─────┘     │                └─> Email (Resend) / Web Push
                         ├─ SQLAlchemy async + PostgreSQL (plain SQL migrations, idempotent)
                         └─ background schedulers (order sync, settlements, stock, promotions, alerts)
```

| Area | Stack |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy 2 (async, asyncpg), Pandas for file parsing |
| Database | PostgreSQL; numbered, idempotent SQL migrations with a small runner (`python -m db.migrate`) |
| Frontend | React 18, Vite, TypeScript, Tailwind CSS, TanStack React Query v5 |
| CI | GitHub Actions: ruff, pytest (767 tests), dependency audit, tsc, ESLint, frontend tests |
| Hosting it ran on | Railway (API), Vercel (web), Supabase (Postgres) |

A few engineering decisions worth a look:

- `backend/services/profit_fact.py`: the profit fact table is always rebuilt from all orders of a month and
  marketplace, never from a sync batch, so late or cross-month rows cannot drop a month's profit.
- `backend/services/stok_gudang.py`: sales are read from orders every time instead of being copied into the
  stock ledger, so a re-sync or a status change (shipped to cancelled) can never double-count.
- `backend/services/cache_tabel.py`: expensive reads are cached until Postgres' own write counters for the source
  tables change, which cut database egress without any writer having to invalidate a cache.
- `backend/services/write_token.py` and the `*_write.py` routers: the confirmation token is bound to the exact
  payload the preview showed (signed into the token, or held server-side), so what runs is what was reviewed.
- `backend/config/profil.py`: everything specific to one shop lives in a single profile file.

## Running it locally

Requirements: Python 3.11, Node 22+, PostgreSQL 15+.

```bash
# backend
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set DATABASE_URL and JWT_SECRET at minimum
python -m db.migrate --terapkan
uvicorn main:app --reload

# frontend
cd frontend
npm ci
cp .env.example .env
npm run dev
```

The migrations create the user `superadmin` with the password `ganti-sandi-ini`; change it right after the
first login (Manajemen Akun).

Without marketplace credentials you can still upload the marketplaces' order and settlement exports on the
Upload page. Live sync and writing back to the stores need your own developer apps on TikTok Shop Partner Center,
Shopee Open Platform and Lazada Open Platform (keys go in `backend/.env`).

Tests:

```bash
cd backend && python -m pytest
cd frontend && npx tsc --noEmit && npm run lint && npm test
```

## License

All rights reserved. The code is published for viewing and evaluation only; no license is granted to use, copy,
modify or distribute it. Contact the author for any other use.
