# Connecting your holdings database

The pipeline matches every company it finds in a GP letter against your list of
known holdings, so each output row carries **your** fund and holding ids. That
list comes from one SQL query.

## The contract

Your query must return these columns (alias them in SQL, or map them with `holdings.columns`):

| Column | Meaning | Example |
|---|---|---|
| `ASSET_GUID` | Unique id of the **fund** | `F-000123` |
| `ASSET` | Fund name, as close to the GP's legal name as you have | `Example Capital Partners IV, L.P.` |
| `HOLDING_GUID` | Unique id of the **company position in that fund** | `P-998877` |
| `HOLDING` | Portfolio company name | `Acme Software, Inc.` |
| `VALUATION_DATE` | Quarter-end of the position | `2026-06-30` |

Optional:

| Column | Effect |
|---|---|
| `SOURCE_TABLE` | Book / client label; defaults to `client.name` |
| `ENTITY_GUID` | Your company id across funds; carried into the output |

One row per fund × company × valuation date. Returning history is fine and even
useful: the matcher snaps each extracted date to the nearest valuation date you hold.

### What the fields drive

- **`ASSET` names** decide which funds a PDF is about. Filenames and FactSet
  fund tags are matched against them. A filename containing
  `Example Capital Partners` resolves to every fund whose name starts with
  `Example`. Acronyms (`ECP IV`) are derived from the names automatically, and
  Claude resolves the remaining cases from the fund list.
- **`HOLDING` names** are matched fuzzily and, when that fails, by Claude, which
  recognizes rebrands, subsidiaries and DBA names. A cleaner name gives a better match.
- Scope the query to the funds you want processed. Fewer, relevant funds give
  faster and more accurate matching.

## Configuration

```yaml
holdings:
  type: sql
  sql:
    url: ${HOLDINGS_DB_URL}
    query: |
      SELECT f.fund_id        AS ASSET_GUID,
             f.fund_name      AS ASSET,
             p.position_id    AS HOLDING_GUID,
             c.company_name   AS HOLDING,
             p.as_of_date     AS VALUATION_DATE,
             c.company_id     AS ENTITY_GUID
      FROM portfolio.positions p
      JOIN portfolio.funds f     ON f.fund_id = p.fund_id
      JOIN portfolio.companies c ON c.company_id = p.company_id
      WHERE p.as_of_date >= '2023-01-01'
        AND f.strategy IN ('Buyout', 'Growth')
```

The query runs once per process (once per CLI run, or once at web-app startup).

### Connection URLs

The URL is a standard SQLAlchemy URL. Install the matching driver in the same virtualenv:

| Database | URL | Driver |
|---|---|---|
| SQL Server | `mssql+pyodbc://user:pass@host/db?driver=ODBC+Driver+18+for+SQL+Server` | `pip install pyodbc` (+ the Microsoft ODBC driver) |
| PostgreSQL | `postgresql+psycopg://user:pass@host:5432/db` | `pip install "psycopg[binary]"` |
| Snowflake | `snowflake://user:pass@account/db/schema?warehouse=WH&role=ROLE` | `pip install snowflake-sqlalchemy` |
| Oracle | `oracle+oracledb://user:pass@host:1521/?service_name=SVC` | `pip install oracledb` |
| MySQL | `mysql+pymysql://user:pass@host/db` | `pip install pymysql` |

URL-encode special characters in passwords (`@` becomes `%40`). Driver-specific
options (for example Windows integrated auth or SSL) go in `holdings.sql.connect_args`.

A read-only service account is enough.

### Column mapping instead of aliases

```yaml
holdings:
  type: sql
  sql:
    url: ${HOLDINGS_DB_URL}
    query: SELECT * FROM reporting.v_fund_holdings
  columns:
    FUND_ID: ASSET_GUID
    FUND_NAME: ASSET
    POSITION_ID: HOLDING_GUID
    COMPANY: HOLDING
    AS_OF: VALUATION_DATE
```

### CSV for trials

```yaml
holdings:
  type: csv
  csv:
    path: data/holdings.csv      # or .xlsx
```

## Verify

```bash
gp-notes check
# [ok] holdings: 48,210 rows, 112 funds, 3,904 holdings
```

A missing column is reported by name, together with the columns your query actually returned.

## Writing results back

Results can go to a table in the same database (or another one). See `output.database` in
[configuration.md](configuration.md). That needs write permission on the target schema.

## Other backends

Subclass `gp_notes.holdings.base.HoldingsRepository`, implement `_fetch()` to
return a DataFrame, and register it in `gp_notes/holdings/__init__.py`.
Validation and renaming are inherited.
