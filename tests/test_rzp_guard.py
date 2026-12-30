from zr_cz.config import Settings
from zr_cz.sources.rzp import RzpAdapter, RzpNotConfigured


def test_rzp_disabled_by_default():
    adapter = RzpAdapter(Settings())
    assert "RZP_ENABLED is false" in adapter.readiness_errors()


def test_rzp_never_claims_ready_without_schema_validation():
    settings = Settings(
        rzp_enabled=True,
        rzp_base_url="https://example.gov.cz",
        rzp_search_path="/search",
        rzp_activity_code="test",
        rzp_schema_verified=False,
    )
    assert RzpAdapter(settings).readiness_errors()
    try:
        list(RzpAdapter(settings).search_individuals(limit=5))
    except RzpNotConfigured:
        pass
    else:
        raise AssertionError("Must fail closed")
