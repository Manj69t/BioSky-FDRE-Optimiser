"""Every dashboard page must render without an exception (catches layout/kwarg bugs)."""
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not (ROOT / "outputs" / "actual_execution.csv").exists(),
                    reason="needs generated outputs (run main.py)")
def test_every_dashboard_page_renders():
    at = st_testing.AppTest.from_file(str(ROOT / "dashboard" / "app.py"), default_timeout=180).run()
    assert not at.exception
    for page in at.sidebar.radio[0].options:
        at.sidebar.radio[0].set_value(page).run()
        assert not at.exception, f"{page}: {[e.value for e in at.exception]}"
