# Connecting FactSet

The FactSet connector (`gp_notes/sources/factset.py`) has two jobs:

1. **Search**: call a FactSet endpoint that lists documents, page through the
   results, and map each result to a `SourceDocument`.
2. **Download**: fetch each document's PDF into `data/pdfs/`.

FactSet delivers documents through more than one API product, and the endpoint
paths and response fields depend on what your firm is entitled to. The connector
therefore reads them from `settings.yaml` instead of hard-coding them. Ask your
FactSet account team which API serves your GP letters / investor reports (the
Documents Distributor family is the usual candidate), then fill in the fields below.

## 1. Credentials

FactSet supports two authentication methods, and the connector handles both.

**API key** (simplest)
1. On https://developer.factset.com, create an API key.
2. Put your `USERNAME-SERIAL` and the key in `.env`:
   ```
   FACTSET_USERNAME=MYFIRM-123456
   FACTSET_API_KEY=xxxxxxxx
   ```
3. In `settings.yaml`: `auth: {method: api_key, username: ${FACTSET_USERNAME}, api_key: ${FACTSET_API_KEY}}`

The key is sent as HTTP Basic authentication. FactSet API keys are often
restricted to listed IP addresses, so register the IP of the machine that runs
the pipeline.

**OAuth 2.0** (FactSet's recommended method)
1. In the Developer Portal, create an OAuth "Confidential Client" app and download its JSON config.
2. `pip install -e ".[factset-oauth]"` (installs `fds.sdk.utils`).
3. In `.env`: `FACTSET_OAUTH_CONFIG=/secure/path/app-config.json`
4. In `settings.yaml`: `auth: {method: oauth, oauth_config_file: ${FACTSET_OAUTH_CONFIG}}`

Tokens are requested and refreshed automatically.

## 2. Search endpoint

```yaml
search:
  method: GET                       # or POST
  path: /<product>/<version>/<search-path>
  params:                           # query-string parameters
    startDate: "{since}"            # filled from --since (or default_since)
    endDate: "{until}"              # filled from --until (default: today)
    # ...any filters the API supports: categories, entity ids, document types
  # body: {...}                     # for POST searches, with the same placeholders
  results_path: data                # where the list of documents sits in the JSON response
  default_since: "2026-01-01"
  pagination:
    type: offset                    # offset | next_link | none
    offset_param: _paginationOffset
    limit_param: _paginationLimit
    page_size: 100
```

- `results_path` is a dotted path. Use `data` for `{"data": [...]}` and
  `result.documents` for `{"result": {"documents": [...]}}`. Leave it empty if
  the response is a bare list.
- With `pagination.type: next_link`, set `next_path` to the dotted path of the
  next-page URL (for example `meta.pagination.next`).
- Empty parameters are dropped, so an unset `{since}` doesn't send `startDate=`.

## 3. Field mapping

Each search result is turned into a document using dotted paths into the result item:

```yaml
fields:
  id: documentId          # REQUIRED: unique document id
  title: headline
  filename: fileName      # used for the saved PDF; falls back to title, then id
  date: documentDate      # parsed as a date
  fund_name: entityName   # optional, but valuable (see below)
  manager: ""
  download_url: ""        # if each result carries its own download link
```

`fund_name` matters. When FactSet tags a document with the fund it covers, the
pipeline matches that name to your holdings database and scopes extraction to
that one fund, which is more reliable than inferring the fund from the filename.

## 4. Download

Either each search result carries a link (set `fields.download_url`) or the
download URL is built from a template:

```yaml
download:
  method: GET
  path: /<product>/<version>/<download-path>/{id}
```

`{id}` is the value of `fields.id`, and any top-level field of the raw result
can be used as a placeholder (e.g. `{fileName}`). The connector checks that the
response is actually a PDF and fails clearly if it gets an HTML or JSON error page.

## 5. Filters (optional)

```yaml
filters:
  title_contains_any: ["quarterly report", "investor letter", "annual report"]
  title_excludes_any: ["capital call", "distribution notice", "k-1"]
  field_equals: {documentType: ["INVESTOR_REPORT", "GP_LETTER"]}
```

Capital calls, distribution notices and tax documents have no portfolio
commentary. Filtering them out saves parsing and Claude costs.

## 6. Test it

```bash
gp-notes check                         # authenticates and reads one page of search results
gp-notes fetch --since 2026-07-01 --limit 3
gp-notes list
```

`check` prints how many documents the first page returned, with sample filenames.

## Network notes

- Outbound HTTPS to `api.factset.com` (and `auth.factset.com` for OAuth) must be allowed.
- Corporate proxy: set `factset.proxy: http://proxy:8080`.
- 429 and 5xx responses are retried 5 times with exponential backoff, honoring `Retry-After`.

## Adding another provider

Subclass `gp_notes.sources.base.DocumentSource`, implement `list_documents()`
and `_download()`, and register it in `gp_notes/sources/__init__.py`.
`local.py` (about 40 lines) is a good template.
