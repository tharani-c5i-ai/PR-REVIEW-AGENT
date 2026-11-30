# Architecture

## Layers (dependencies point inward only)
    api  ->  domain
    api  ->  infra
    infra -> domain
    domain -> (nothing in this repo)

- `app/domain` is pure business logic: no I/O, no database, no framework, no imports from `app.infra` or `app.api`.
- `app/infra` adapts external systems (SQLite, files, processes). All SQL lives in `app/infra/db.py`.
- `app/api` holds HTTP handlers. It never imports the database driver directly.

## Business rules (implement exactly)
- An order holds at most **50** items (inclusive: the 50th item is allowed, the 51st is rejected).
- Bulk discount by line quantity: **10% at 20 or more** (inclusive), **15% at 100 or more** (inclusive), otherwise 0%.
- Discount percent must be between 0 and 100 inclusive.

## Invoice notes
Invoice records follow the same layering rules as orders: handlers in `app/api`, SQL in `app/infra/db.py`.
