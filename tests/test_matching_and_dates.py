"""Fund scoping, fund matching, holding matching and report-date detection (offline)."""

import pandas as pd
import pytest

from gp_notes.extraction.dates import date_from_body, date_from_text, report_date
from gp_notes.matching import holdings as holding_matcher
from gp_notes.matching.assets import AssetMatcher
from gp_notes.matching.funds import FundMatcher, normalize_fund_name
from gp_notes.matching.scope import FundScopeResolver
from gp_notes.sources.base import SourceDocument

HOLDINGS = pd.DataFrame([
    # ASSET_GUID, ASSET, HOLDING_GUID, HOLDING, VALUATION_DATE
    ("A4", "Example Capital Partners IV, L.P.", "H1", "Acme Software, Inc.", "2026-06-30"),
    ("A4", "Example Capital Partners IV, L.P.", "H2", "Bolt Logistics LLC", "2026-06-30"),
    ("A5", "Example Capital Partners V, L.P.", "H3", "Acme Software, Inc.", "2026-06-30"),
    ("S1", "Ares Senior Direct Lending Fund II", "H4", "Cobalt Health", "2026-06-30"),
], columns=["ASSET_GUID", "ASSET", "HOLDING_GUID", "HOLDING", "VALUATION_DATE"]).assign(SOURCE_TABLE="acme")


@pytest.fixture(autouse=True)
def _isolated_name_cache(tmp_path):
    holding_matcher.set_mapping_path(tmp_path / "name_mapping.json")
    yield
    holding_matcher.set_mapping_path(None)


@pytest.fixture
def fund_matcher(tmp_path):
    return FundMatcher(tmp_path / "fund_mapping.json")


def test_normalize_fund_name():
    assert normalize_fund_name("Example Capital Partners IV, L.P.") == "example capital partners iv"


def test_scope_from_filename_gp_name(fund_matcher):
    r = FundScopeResolver(HOLDINGS, fund_matcher=fund_matcher)
    scope = r.resolve(SourceDocument("1", "2026.06.30 Example Capital Partners Q2 Letter.pdf"))
    assert set(scope.holdings["ASSET_GUID"]) == {"A4", "A5"}
    assert scope.manager == "Example"


def test_scope_from_acronym_and_alias(fund_matcher):
    r = FundScopeResolver(HOLDINGS, fund_matcher=fund_matcher)
    assert r.resolve(SourceDocument("1", "QUARTERLY REPORT_ASDLF II.pdf")).manager.startswith("Ares")
    r2 = FundScopeResolver(HOLDINGS, aliases={"ACDLF": "Ares Senior Direct Lending Fund"},
                           fund_matcher=fund_matcher)
    assert r2.resolve(SourceDocument("1", "ACDLF II 2024.pdf")).manager == "Ares Senior Direct Lending Fund"


def test_scope_from_source_fund_name_pins_one_fund(fund_matcher):
    r = FundScopeResolver(HOLDINGS, fund_matcher=fund_matcher)
    scope = r.resolve(SourceDocument("1", "letter.pdf", fund_name="Example Capital Partners V"))
    assert scope.pinned_asset_guid == "A5"


def test_scope_unresolvable_returns_none(fund_matcher):
    assert FundScopeResolver(HOLDINGS, fund_matcher=fund_matcher).resolve(
        SourceDocument("1", "random memo.pdf")) is None


def test_fund_matcher_manager_shortcut_and_cache(fund_matcher):
    # "Fund II" inside an Ares report -> the one Ares fund whose name ends in "Fund II".
    guid = fund_matcher.match("Fund II", HOLDINGS, manager="Ares Senior Direct Lending")
    assert guid == "S1"
    assert fund_matcher.load_mapping()["Fund II"]["method"] == "manager_prefix"


def test_asset_matcher_scopes_holding_to_named_fund(fund_matcher):
    r = FundScopeResolver(HOLDINGS, fund_matcher=fund_matcher)
    scope = r.resolve(SourceDocument("1", "Example Capital Partners Q2 2026.pdf"))
    m = AssetMatcher(scope, fund_matcher, "Example Capital Partners Q2 2026.pdf", client="acme")

    row = m.match({"holding_name_extracted": "Acme Software", "fund_name_extracted": "Example Capital Partners V",
                   "valuation_date_extracted": "2026-06-30", "commentary": "Strong quarter."})
    assert (row["ASSET_GUID"], row["HOLDING_GUID"]) == ("A5", "H3")
    assert row["MATCH_TYPE"] != "no_match"

    # Named fund exists but does not hold the company: keep the fund, no holding.
    row = m.match({"holding_name_extracted": "Bolt Logistics", "fund_name_extracted": "Example Capital Partners V"})
    assert (row["ASSET_GUID"], row["HOLDING_GUID"], row["MATCH_TYPE"]) == ("A5", None, "no_match")


def test_dates():
    assert date_from_text("2026.06.30 Letter") == "2026-06-30"
    assert date_from_text("Investor Letter Q1 2026") == "2026-03-31"
    assert date_from_text("Report as of September 2025") == "2025-09-30"
    body = "As of December 31, 2025 ... December 31, 2025 ... 12/31/2025 ... March 31, 2025"
    assert date_from_body(body) == "2025-12-31"
    assert report_date("Letter 2026-Q1.pdf", body) == "2025-12-31"   # body beats filename
    assert report_date("Letter.pdf", "", "2026-07-15") == "2026-09-30"


def test_low_confidence_claude_match_is_rejected(monkeypatch):
    """Claude sometimes names its closest candidate with confidence 0.0 while saying it isn't a match."""
    import pandas as pd
    from types import SimpleNamespace
    from gp_notes.matching import holdings as hm

    holdings = pd.DataFrame({"HOLDING_GUID": ["G1"], "HOLDING": ["ANI Technologies Pvt. Ltd."]})
    replies = iter(['{"match": "ANI Technologies Pvt. Ltd.", "confidence": 0.0, "reasoning": "different company"}',
                    '{"match": "ANI Technologies Pvt. Ltd.", "confidence": 0.9, "reasoning": "Ola Cabs parent"}'])

    class FakeClient:
        def __init__(self, **kw):
            self.messages = SimpleNamespace(create=lambda **kw: SimpleNamespace(
                content=[SimpleNamespace(type="text", text=next(replies))]))

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setattr(hm.anthropic, "Anthropic", FakeClient)
    assert hm._claude_match("Wrogn Pvt Limited", holdings) is None
    assert hm._claude_match("Ola Cabs", holdings)["HOLDING_GUID"] == "G1"
