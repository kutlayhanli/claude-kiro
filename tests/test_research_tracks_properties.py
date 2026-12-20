"""P-22: a Track value is accepted iff it is a known track or the line is absent (parser seam, no server)."""
from __future__ import annotations

from hypothesis import HealthCheck, given, settings, strategies as st

PROPERTIES = {"P-22": "test_tc77_p22_track_known_iff_listed"}

PURE = dict(max_examples=200, derandomize=True, database=None, deadline=None, suppress_health_check=list(HealthCheck))

KNOWN = ["test", "Test", "TEST", " test ", "test-only", "test (property)", "impl", "Impl", "impl "]
UNKNOWN = ["research", "Research", "docs", "implementation", "imp", "i mpl", "impl/test", "spike", "`impl`"]
ABSENT = None


def _case():
    known = st.sampled_from(KNOWN).map(lambda v: (v, True))
    unknown = st.sampled_from(UNKNOWN).map(lambda v: (v, False))
    absent = st.just((ABSENT, True))
    return st.one_of(known, unknown, absent)


def _text(num: int, raw) -> str:
    track = "" if raw is ABSENT else f"**Track:** {raw}\n"
    return f"## Tasks\n\n### Task {num}: Something\n**Status:** Not Started\n{track}**Description:** d\n\n"


@settings(**PURE)
@given(st.lists(_case(), min_size=1, max_size=4))
def test_tc77_p22_track_known_iff_listed(cases):
    from claude_kiro.hooks._shared.spec_parser import TrackError, classify_track, parse_tasks_text, validate_tracks

    text = "".join(_text(i + 1, raw) for i, (raw, _) in enumerate(cases))
    tasks = parse_tasks_text(text)
    assert len(tasks) == len(cases)
    bad = [(str(i + 1), raw.strip()) for i, (raw, ok) in enumerate(cases) if not ok]
    try:
        validate_tracks(tasks)
        raised = None
    except TrackError as exc:
        raised = exc
    if not bad:
        assert raised is None, cases
    else:
        assert raised is not None, cases
        message = str(raised)
        for num, value in bad:
            assert f"Task {num}" in message and value in message, (message, num, value)
    for (raw, ok), task in zip(cases, tasks):
        got = classify_track(raw.strip() if raw is not ABSENT else None)
        assert (got != "unknown") == ok, (raw, got)
        if ok:
            assert task.track in ("test", "impl")
            assert task.track == got, (raw, task.track, got)
        else:
            assert task.track == "unknown", (raw, task.track)
