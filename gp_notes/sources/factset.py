"""FactSet document source.

Downloads GP letters / investor reports from a FactSet REST API. FactSet
exposes documents through several products, and which endpoint you use depends
on your entitlement, so the endpoints and response fields are configured in
settings.yaml rather than hard-coded here. docs/factset.md covers setup.

Two authentication methods are supported (both FactSet standards):

  api_key  HTTP Basic auth: username = your FactSet "USERNAME-SERIAL",
           password = the API key generated on developer.factset.com.
  oauth    OAuth 2.0 client credentials via FactSet's `fds.sdk.utils`
           (pip install fds.sdk.utils). Point `oauth_config_file` at the JSON
           config downloaded from the FactSet Developer Portal.

Shape of the expected configuration (see config/settings.example.yaml):

    source:
      type: factset
      factset:
        base_url: https://api.factset.com
        auth: {method: api_key, username: ${FACTSET_USERNAME}, api_key: ${FACTSET_API_KEY}}
        search:
          method: GET
          path: /<product>/<version>/<search-endpoint>
          params: {...}              # {since} / {until} placeholders are filled in
          results_path: data         # where the list of documents sits in the JSON
          pagination: {type: offset, offset_param: _paginationOffset,
                       limit_param: _paginationLimit, page_size: 100}
        fields:                      # dotted paths inside one result item
          id: documentId
          title: headline
          filename: fileName
          date: documentDate
          fund_name: entityName
          download_url: url          # use this OR download.path
        download:
          path: /<product>/<version>/<download-endpoint>/{id}
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from gp_notes.sources.base import DocumentSource, SourceDocument, safe_filename


class FactSetConfigError(ValueError):
    """Raised when the factset section of settings.yaml is incomplete."""


def _dig(obj: Any, path: str | None) -> Any:
    """Read a dotted path ("data.items.0.url") from nested dicts/lists."""
    if not path:
        return None
    for part in str(path).split("."):
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def _fill(template: Any, values: dict) -> Any:
    """Substitute {since}/{until}/{id}/... in strings, recursively; drop empty params."""
    if isinstance(template, str):
        try:
            return template.format(**values)
        except (KeyError, IndexError):
            return template
    if isinstance(template, dict):
        out = {k: _fill(v, values) for k, v in template.items()}
        return {k: v for k, v in out.items() if v not in ("", None)}
    if isinstance(template, list):
        return [_fill(v, values) for v in template]
    return template


def _to_iso_date(value: Any) -> str | None:
    if not value:
        return None
    s = str(value)
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date().isoformat()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


class _OAuthAuth(requests.auth.AuthBase):
    """Bearer-token auth backed by fds.sdk.utils (refreshes tokens itself)."""

    def __init__(self, config_file: str):
        try:
            from fds.sdk.utils.authentication import ConfidentialClient
        except ImportError as e:
            raise FactSetConfigError(
                "OAuth needs FactSet's helper library: pip install fds.sdk.utils"
            ) from e
        if not config_file or not Path(config_file).exists():
            raise FactSetConfigError(f"factset.auth.oauth_config_file not found: {config_file!r}")
        self._client = ConfidentialClient(config_file)

    def __call__(self, r):
        r.headers["Authorization"] = f"Bearer {self._client.get_access_token()}"
        return r


class FactSetSource(DocumentSource):
    name = "factset"

    def __init__(self, pdf_dir: Path, settings: dict, mirror=None):
        super().__init__(pdf_dir, mirror)
        self.cfg = settings or {}
        self.base_url = (self.cfg.get("base_url") or "https://api.factset.com").rstrip("/")
        self.search = self.cfg.get("search") or {}
        self.fields = self.cfg.get("fields") or {}
        self.download = self.cfg.get("download") or {}
        self.filters = self.cfg.get("filters") or {}
        self.timeout = float(self.cfg.get("timeout_seconds", 60))
        self._validate()
        self.session = self._build_session()

    # ── setup ────────────────────────────────────────────────────────────────
    def _validate(self) -> None:
        if not self.search.get("path"):
            raise FactSetConfigError("source.factset.search.path is required (see docs/factset.md)")
        if not self.fields.get("id"):
            raise FactSetConfigError("source.factset.fields.id is required (see docs/factset.md)")
        if not (self.fields.get("download_url") or self.download.get("path")):
            raise FactSetConfigError(
                "Set either source.factset.fields.download_url or source.factset.download.path"
            )

    def _build_session(self) -> requests.Session:
        auth_cfg = self.cfg.get("auth") or {}
        method = (auth_cfg.get("method") or "api_key").lower()
        session = requests.Session()
        if method == "api_key":
            user, key = auth_cfg.get("username"), auth_cfg.get("api_key")
            if not user or not key:
                raise FactSetConfigError(
                    "factset.auth.username (USERNAME-SERIAL) and factset.auth.api_key are required "
                    "for api_key auth — set FACTSET_USERNAME / FACTSET_API_KEY in .env"
                )
            session.auth = (user, key)
        elif method == "oauth":
            session.auth = _OAuthAuth(auth_cfg.get("oauth_config_file", ""))
        else:
            raise FactSetConfigError(f"Unknown factset.auth.method {method!r} (api_key | oauth)")

        retry = Retry(total=5, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504),
                      allowed_methods=("GET", "POST"), respect_retry_after_header=True)
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.headers.update({"Accept": "application/json",
                                "User-Agent": "gp-notes-extractor"})
        if self.cfg.get("proxy"):
            session.proxies.update({"https": self.cfg["proxy"], "http": self.cfg["proxy"]})
        return session

    def _url(self, path_or_url: str) -> str:
        if path_or_url.startswith("http"):
            return path_or_url
        return f"{self.base_url}/{path_or_url.lstrip('/')}"

    # ── API calls ────────────────────────────────────────────────────────────
    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
        if resp.status_code in (401, 403):
            raise PermissionError(
                f"FactSet returned {resp.status_code} for {url}. Check credentials and that "
                f"your account is entitled to this API. Body: {resp.text[:300]}"
            )
        resp.raise_for_status()
        return resp

    def test_connection(self) -> dict:
        """Run one search page and report what came back (used by `gp-notes check`)."""
        docs = self.list_documents(max_pages=1)
        return {"ok": True, "documents_on_first_page": len(docs),
                "sample": [d.filename for d in docs[:5]]}

    def list_documents(self, since: str | None = None, until: str | None = None,
                       max_pages: int | None = None) -> list[SourceDocument]:
        values = {"since": since or self.search.get("default_since", ""),
                  "until": until or date.today().isoformat()}
        method = (self.search.get("method") or "GET").upper()
        url = self._url(self.search["path"])
        params = _fill(self.search.get("params") or {}, values)
        body = _fill(self.search.get("body"), values) if self.search.get("body") else None

        pag = self.search.get("pagination") or {}
        page_size = int(pag.get("page_size", 100))
        offset, pages, docs = 0, 0, []
        while True:
            page_params = dict(params)
            page_body = dict(body) if isinstance(body, dict) else body
            if pag.get("type") == "offset":
                target = page_body if (method == "POST" and pag.get("in_body")) else page_params
                target[pag.get("offset_param", "_paginationOffset")] = offset
                target[pag.get("limit_param", "_paginationLimit")] = page_size

            resp = self._request(method, url, params=page_params,
                                 json=page_body if method == "POST" else None)
            payload = resp.json()
            items = _dig(payload, self.search.get("results_path")) if self.search.get("results_path") else payload
            items = items or []
            docs.extend(d for d in (self._to_document(it) for it in items) if d)

            pages += 1
            if max_pages and pages >= max_pages:
                break
            if pag.get("type") == "offset" and len(items) == page_size:
                offset += page_size
                continue
            next_url = _dig(payload, pag.get("next_path")) if pag.get("type") == "next_link" else None
            if next_url:
                url, params, body = self._url(next_url), {}, None
                continue
            break

        print(f"FactSet: {len(docs)} document(s) matched")
        return docs

    def _to_document(self, item: dict) -> SourceDocument | None:
        doc_id = _dig(item, self.fields.get("id"))
        if doc_id in (None, ""):
            return None
        title = _dig(item, self.fields.get("title"))
        if not self._passes_filters(item, title):
            return None
        raw_name = _dig(item, self.fields.get("filename")) or title or str(doc_id)
        return SourceDocument(
            doc_id=str(doc_id),
            filename=safe_filename(str(raw_name), fallback=str(doc_id)),
            title=title,
            fund_name=_dig(item, self.fields.get("fund_name")),
            manager=_dig(item, self.fields.get("manager")),
            report_date=_to_iso_date(_dig(item, self.fields.get("date"))),
            source=self.name,
            metadata={"download_url": _dig(item, self.fields.get("download_url")), "raw": item},
        )

    def _passes_filters(self, item: dict, title: str | None) -> bool:
        """Optional client-side filters: title keywords and field equality."""
        text = (title or "").lower()
        include = [k.lower() for k in self.filters.get("title_contains_any", [])]
        exclude = [k.lower() for k in self.filters.get("title_excludes_any", [])]
        if include and not any(k in text for k in include):
            return False
        if any(k in text for k in exclude):
            return False
        for path, expected in (self.filters.get("field_equals") or {}).items():
            allowed = expected if isinstance(expected, list) else [expected]
            if _dig(item, path) not in allowed:
                return False
        return True

    def _download(self, doc: SourceDocument, dest: Path) -> None:
        url = doc.metadata.get("download_url")
        if not url:
            url = _fill(self.download["path"], {"id": doc.doc_id, **(doc.metadata.get("raw") or {})})
        resp = self._request((self.download.get("method") or "GET").upper(), self._url(url),
                             params=self.download.get("params"),
                             headers={"Accept": "application/pdf, */*"}, stream=True)
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1 << 16):
                f.write(chunk)
        with open(dest, "rb") as f:
            if f.read(5) != b"%PDF-":
                dest.unlink(missing_ok=True)
                raise ValueError(
                    f"FactSet download for {doc.doc_id} did not return a PDF "
                    f"(content-type {resp.headers.get('Content-Type')!r}). "
                    f"Check source.factset.download settings."
                )
