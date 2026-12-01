from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from catalog_sync.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
NOW = ["--now", "2026-11-30T12:00:00Z"]


@pytest.fixture(autouse=True)
def _no_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CATALOG_SYNC_DATABASE_URL", raising=False)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLES, tmp_path / "ex")
    return tmp_path / "ex"


def run(argv: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = main([*NOW, *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_demo_preview_explains_every_decision(
    work: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run(
        ["preview", str(work / "feed_2026-11-30.csv"), "--shop", str(work / "shop.json")], capsys
    )
    assert code == 0
    assert "Summary: 3 accepted, 6 rejected, 1 unchanged" in out
    for reason in (
        "duplicate_superseded",
        "duplicate_conflict",
        "unknown_sku",
        "stale_update",
        "invalid_row",
    ):
        assert reason in out
    shop = json.loads((work / "shop.json").read_text())
    assert shop["items"]["MUG-BLUE"]["quantity"] == 40  # preview did not write


def test_apply_then_reapply_is_idempotent(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    common = [str(work / "feed_2026-11-30.csv"), "--shop", str(work / "shop.json")]
    state = ["--state", str(work / "state.json")]
    assert run(["apply", *common, *state], capsys)[0] == 0
    after_first = (work / "shop.json").read_text()
    code, out, _ = run(["apply", *common, *state], capsys)
    assert code == 0 and out.startswith("SKIPPED")
    assert (work / "shop.json").read_text() == after_first
    code, out, _ = run(["history", *state], capsys)
    assert out.count("applied ") == 1 and "skipped_duplicate" in out


def test_json_output_is_parseable(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        ["preview", str(work / "feed_2026-11-30.csv"), "--shop", str(work / "shop.json"), "--json"],
        capsys,
    )
    assert code == 0
    assert json.loads(out)["summary"]["accepted"] >= 1


def test_bad_header_exits_2_with_message(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err = run(
        ["apply", str(work / "feed_bad_header.csv"), "--shop", str(work / "shop.json")], capsys
    )
    assert code == 2 and out == ""
    assert "missing required column(s): sku, quantity, updated_at" in err


def test_missing_feed_file_exits_2(work: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(
        ["preview", str(work / "nope.csv"), "--shop", str(work / "shop.json")], capsys
    )
    assert code == 2 and "error:" in err


def test_state_and_database_url_together_are_refused(work: Path) -> None:
    with pytest.raises(SystemExit):
        main(
            [
                "history",
                "--state",
                str(work / "s.json"),
                "--database-url",
                "postgresql://your_user_here@localhost/your_database_here",
            ]
        )


def test_same_feed_is_applied_to_a_second_shop_with_the_same_state(
    work: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression: idempotency used to be global to the history store, not per shop."""
    shop_b = work / "shop_b.json"
    shutil.copy(work / "shop.json", shop_b)
    feed = str(work / "feed_2026-11-30.csv")
    state = ["--state", str(work / "state.json")]
    assert run(["apply", feed, "--shop", str(work / "shop.json"), *state], capsys)[0] == 0
    code, out, _ = run(["apply", feed, "--shop", str(shop_b), *state], capsys)
    assert code == 0 and not out.startswith("SKIPPED")
    assert json.loads(shop_b.read_text())["items"]["MUG-BLUE"]["quantity"] == 33
    # the same shop is still protected
    code, out, _ = run(["apply", feed, "--shop", str(shop_b), *state], capsys)
    assert out.startswith("SKIPPED")


def test_explicit_shop_id_survives_moving_the_shop_file(
    work: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    feed = str(work / "feed_2026-11-30.csv")
    state = ["--state", str(work / "state.json"), "--shop-id", "main-store"]
    assert run(["apply", feed, "--shop", str(work / "shop.json"), *state], capsys)[0] == 0
    moved = work / "moved.json"
    shutil.copy(work / "shop.json", moved)
    code, out, _ = run(["apply", feed, "--shop", str(moved), *state], capsys)
    assert code == 0 and out.startswith("SKIPPED")


def test_unreachable_database_exits_2_without_a_traceback(
    work: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression: psycopg errors used to escape as a raw traceback."""
    pytest.importorskip("psycopg")
    code, out, err = run(
        ["history", "--database-url", "postgresql://u:secret-pw@127.0.0.1:1/db"], capsys
    )
    assert code == 2 and out == ""
    assert err.startswith("error:") and "secret-pw" not in err and "Traceback" not in err
