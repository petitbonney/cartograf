import json

from cartograf import store


def test_deterministic_sorted_and_sets_become_lists():
    a = store.dumps({"b": [3, 1], "a": {"x": 1}, "s": {"z", "a"}})
    b = store.dumps({"s": {"a", "z"}, "a": {"x": 1}, "b": [3, 1]})
    assert a == b
    assert a.endswith("\n")
    assert list(json.loads(a)) == ["a", "b", "s"]
    assert json.loads(a)["s"] == ["a", "z"]


def test_versions_stay_strings_and_natives_stay_native():
    data = {"v": "3.10", "w": "1.0", "no": "no", "project_id": 123, "resolved": None, "behind": True}
    assert store.loads(store.dumps(data)) == data


def test_two_space_indent_unicode_kept():
    text = store.dumps({"a": {"b": "é"}})
    assert text == '{\n  "a": {\n    "b": "é"\n  }\n}\n'


def test_save_load_round_trip(tmp_path):
    data = {"meta": {"suffix": "-framework"}, "repos": {"g/r": {"project_id": 1, "v": "3.10"}}}
    p = tmp_path / "state.json"
    store.save(p, data)
    assert store.load(p) == data
    assert store.load(tmp_path / "missing.json") is None
    assert list(tmp_path.glob(".state*")) == []  # temp files cleaned up


def test_empty_file_is_empty_state():
    assert store.loads("  \n") == {}
