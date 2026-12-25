"""Dollars per request: the price table (prices.json) and pricing.usd()."""
import json
import os
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pricing  # noqa: E402

OUT = 1.0
ALL = {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
       "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000}


def _write(tmp_path, models, name="prices.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"updated": "2026-01-01", "source": "test", "models": models}))
    return p


@pytest.fixture
def prices_file(tmp_path):
    return _write(tmp_path, {"m-1": {"input": 1, "output": 2, "cache_write": 3, "cache_read": 4}})


@pytest.fixture
def prices_file2(tmp_path):
    return _write(tmp_path, {
        "cheap": {"input": 1 * OUT, "output": 1 * OUT, "cache_write": 1 * OUT, "cache_read": 1 * OUT},
        "dear": {"input": 10 * OUT, "output": 10 * OUT, "cache_write": 10 * OUT, "cache_read": 10 * OUT},
    })


def test_usd_counts_every_kind_of_token(prices_file):
    assert pricing.usd("claude-m-1-2026", ALL, path=prices_file) == pytest.approx(1 + 2 + 3 + 4)


def test_an_unknown_model_costs_the_most_expensive_price(prices_file2):
    assert pricing.usd("claude-new-thing", {"output_tokens": 1_000_000},
                       path=prices_file2) == pytest.approx(10 * OUT)


def test_a_missing_model_is_unknown_too(prices_file2):
    assert pricing.usd(None, {"input_tokens": 1_000_000}, path=prices_file2) == pytest.approx(10)


def test_unknown_takes_the_max_of_each_field_separately(tmp_path):
    p = _write(tmp_path, {"a": {"input": 9, "output": 1, "cache_write": 1, "cache_read": 1},
                          "b": {"input": 1, "output": 8, "cache_write": 1, "cache_read": 1}})
    assert pricing.usd("zzz", {"input_tokens": 1_000_000, "output_tokens": 1_000_000},
                       path=p) == pytest.approx(9 + 8)


def test_missing_usage_fields_count_as_zero(prices_file):
    assert pricing.usd("m-1", {}, path=prices_file) == 0
    assert pricing.usd("m-1", {"output_tokens": 500_000, "input_tokens": None},
                       path=prices_file) == pytest.approx(1.0)


def test_the_longest_matching_key_wins(tmp_path):
    p = _write(tmp_path, {"opus-4": {"input": 15, "output": 0, "cache_write": 0, "cache_read": 0},
                          "opus-4-5": {"input": 5, "output": 0, "cache_write": 0, "cache_read": 0}})
    u = {"input_tokens": 1_000_000}
    assert pricing.usd("claude-opus-4-5-20251101", u, path=p) == pytest.approx(5)
    assert pricing.usd("claude-opus-4-20250514", u, path=p) == pytest.approx(15)


def test_the_table_is_reloaded_when_the_file_changes(tmp_path):
    p = _write(tmp_path, {"m": {"input": 1, "output": 0, "cache_write": 0, "cache_read": 0}})
    u = {"input_tokens": 1_000_000}
    assert pricing.usd("m", u, path=p) == pytest.approx(1)
    _write(tmp_path, {"m": {"input": 2, "output": 0, "cache_write": 0, "cache_read": 0}})
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert pricing.usd("m", u, path=p) == pytest.approx(2)


def test_load_returns_the_whole_document(prices_file):
    doc = pricing.load(prices_file)
    assert doc["models"]["m-1"]["output"] == 2


def test_the_shipped_table_prices_the_models_claude_code_uses():
    for m in ("claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5",
              "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
              "claude-fable-5-2", "claude-opus-4-5-20251101"):
        assert pricing.usd(m, {"input_tokens": 1000}) > 0


def test_the_shipped_table_names_its_source_and_date():
    doc = pricing.load()
    assert doc["source"].startswith("https://")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc["updated"])
    for fam, row in doc["models"].items():
        for r in (row, row.get("above", row)):
            assert {"input", "output", "cache_write", "cache_read"} <= set(r), fam
            assert all(isinstance(r[k], (int, float)) and r[k] >= 0
                       for k in ("input", "output", "cache_write", "cache_read")), fam


# --- prompt-size tiers: a model row may carry "above": {"prompt_tokens": N, <prices>} ---
TIERED = {"input": 1, "output": 2, "cache_write": 3, "cache_read": 4,
          "above": {"prompt_tokens": 100_000, "input": 10, "output": 20,
                    "cache_write": 30, "cache_read": 40}}


def test_a_short_request_uses_the_low_tier(tmp_path):
    p = _write(tmp_path, {"t-1": TIERED})
    u = {"input_tokens": 50_000, "output_tokens": 10_000,
         "cache_creation_input_tokens": 20_000, "cache_read_input_tokens": 30_000}  # prompt = 100000, not over
    want = (50_000 * 1 + 10_000 * 2 + 20_000 * 3 + 30_000 * 4) / 1e6
    assert pricing.usd("claude-t-1", u, path=p) == pytest.approx(want)


def test_a_request_over_the_threshold_uses_the_high_tier_for_everything(tmp_path):
    p = _write(tmp_path, {"t-1": TIERED})
    u = {"input_tokens": 10, "output_tokens": 1_000,
         "cache_creation_input_tokens": 20_000, "cache_read_input_tokens": 80_000}  # prompt = 100010
    want = (10 * 10 + 1_000 * 20 + 20_000 * 30 + 80_000 * 40) / 1e6
    assert pricing.usd("claude-t-1", u, path=p) == pytest.approx(want)


def test_the_unknown_model_max_includes_the_tier_prices(tmp_path):
    p = _write(tmp_path, {"t-1": TIERED,
                          "o": {"input": 5, "output": 5, "cache_write": 5, "cache_read": 5}})
    assert pricing.usd("zzz", {"output_tokens": 1_000_000}, path=p) == pytest.approx(20)
    assert pricing.usd("zzz", {"cache_read_input_tokens": 1_000_000}, path=p) == pytest.approx(40)


def test_shipped_haiku_5_5_is_tiered_at_100k():
    row = pricing.load()["models"]["haiku-5-5"]
    assert row["input"] == 0.10 and row["output"] == 0.50
    assert row["above"]["prompt_tokens"] == 100_000
    assert row["above"]["input"] == 0.50 and row["above"]["output"] == 2.50
    short = pricing.usd("claude-haiku-5-5", {"input_tokens": 1_000_000 // 20 * 1})
    assert short == pytest.approx(0.05 * 0.10)


# --- the match must not stop at a shorter family when the id extends the version ---
def _shipped_max_out():
    return max(max(r["output"], r.get("above", r)["output"])
               for r in pricing.load()["models"].values())


@pytest.mark.parametrize("model", ["claude-sonnet-5-19", "claude-fable-5-19", "claude-opus-5-19",
                                   "claude-haiku-5-19", "claude-opus-4-9-20270101"])
def test_a_new_minor_version_of_a_known_family_is_unknown(model):
    assert pricing.usd(model, {"output_tokens": 1_000_000}) == pytest.approx(_shipped_max_out())


@pytest.mark.parametrize("model,out", [
    ("claude-opus-4-5-20251101", 25), ("claude-opus-4-5", 25), ("claude-opus-4-5@20251101", 25),
    ("claude-sonnet-5", 10), ("claude-sonnet-5-20260101", 10),
    ("claude-sonnet-5-5", 10), ("claude-sonnet-5-5[1m]", 10),
    ("claude-haiku-4-5", 5), ("claude-haiku-4-5-20251001", 5),
    ("claude-opus-4-20250514", 75), ("claude-opus-4-1-20250805", 75),
    ("claude-fable-5", 50), ("claude-fable-5-2", 40)])
def test_known_ids_get_their_own_row(model, out):
    assert pricing.usd(model, {"output_tokens": 1_000_000}) == pytest.approx(out)


def test_the_sonnet_5_5_1m_suffix_gets_the_sonnet_5_5_row_cache_read():
    assert pricing.usd("claude-sonnet-5-5[1m]", {"cache_read_input_tokens": 1_000_000}) == pytest.approx(0.10)


def test_an_empty_table_is_an_error_not_free(tmp_path):
    p = _write(tmp_path, {})
    with pytest.raises(ValueError):
        pricing.load(p)
    with pytest.raises(ValueError):
        pricing.usd("claude-opus-5-5", {"output_tokens": 1}, path=p)


# --- the stricter rule: first "-" segment after the key is a 1-2 digit number => version extends ---
def _table_with_a_dearer_max(tmp_path):
    z = {"input": 0, "cache_write": 0, "cache_read": 0}
    return _write(tmp_path, {"opus-4": {**z, "output": 75}, "opus-4-5": {**z, "output": 25},
                             "sonnet-5": {**z, "output": 10}, "sonnet-5-5": {**z, "output": 10},
                             "dear-1": {**z, "output": 500}})


@pytest.mark.parametrize("model", ["claude-opus-4-9-20270101", "claude-opus-4-9", "claude-opus-4-9[1m]",
                                   "claude-sonnet-5-6[1m]", "claude-sonnet-5-6", "claude-sonnet-5-6-20270101",
                                   "claude-sonnet-5-6@20270101"])
def test_a_version_extending_id_gets_the_max_whatever_follows(tmp_path, model):
    p = _table_with_a_dearer_max(tmp_path)
    assert pricing.usd(model, {"output_tokens": 1_000_000}, path=p) == pytest.approx(500)


@pytest.mark.parametrize("model,out", [
    ("claude-opus-4-5-20251101", 25), ("claude-opus-4-20250514", 75), ("claude-opus-4-latest", 75),
    ("claude-sonnet-5-5[1m]", 10), ("claude-sonnet-5-20260101", 10), ("claude-sonnet-5@20260101", 10)])
def test_a_date_or_a_word_after_the_key_still_matches(tmp_path, model, out):
    p = _table_with_a_dearer_max(tmp_path)
    assert pricing.usd(model, {"output_tokens": 1_000_000}, path=p) == pytest.approx(out)


@pytest.mark.parametrize("model,row", [
    ("claude-opus-5-6", (4, 20, 5, 0.20)), ("claude-fable-5-2", (8, 40, 10, 0.20)),
    ("claude-sonnet-5-6", (2, 10, 2.5, 0.10)), ("claude-haiku-5-5", (0.10, 0.50, 0.125, 0.01))])
def test_todays_models_have_their_own_price(model, row):
    """A model missing from the table is charged the dearest row: a guest's week then ends several times too early."""
    kinds = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    assert [round(pricing.usd(model, {k: 1000}) * 1000, 6) for k in kinds] == list(row)
