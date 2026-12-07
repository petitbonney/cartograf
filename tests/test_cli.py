import json

from cartograf import cli, store
from conftest import make_state, pom


def test_missing_token_fails_clearly(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("GITLAB_TOKEN", raising=False)
    rc = cli.main(["--suffix=-framework", "--groups", "g", "--url", "https://gitlab.test",
                   "--output", str(tmp_path / "out.json")])
    assert rc == 2
    assert "GITLAB_TOKEN" in caplog.text
    assert not (tmp_path / "out.json").exists()


def test_negative_extra_branches_is_refused(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("GITLAB_TOKEN", "t")
    rc = cli.main(["--suffix=-framework", "--groups", "g", "--url", "https://gitlab.test",
                   "--extra-branches", "-1", "--output", str(tmp_path / "out.json")])
    assert rc == 2
    assert "--extra-branches" in caplog.text


def test_analyze_only_from_stored_facts(tmp_path, capsys):
    state = make_state({
        "grp/x-framework": {"main": {"pom.xml": pom("x", g="x", v="3.10")}},
        "grp/app": {"main": {"pom.xml": pom("app", g="a", v="1",
                                            deps=("x:x:3.10", "org.apache.spark:spark-sql_2.12:3.5.1"))}},
        "grp/no-spark": {"main": {"pom.xml": pom("ns", g="n", v="1")}},
    })
    out = tmp_path / "cartography.json"
    store.save(out, state)
    assert cli.main(["--analyze-only", "--output", str(out)]) == 0
    text = out.read_text()
    data = json.loads(text)
    [lk] = data["repos"]["grp/app"]["branches"]["main"]["framework_links"]
    assert lk["resolved"] == "3.10" and isinstance(lk["resolved"], str)
    assert '"resolved": "3.10"' in text
    assert "grp/no-spark" not in data["repos"]  # Maven, no Spark: not kept
    printed = capsys.readouterr().out
    assert "linked" in printed and "1 Maven repos without Spark" in printed


def test_yaml_output_is_refused(tmp_path, caplog):
    assert cli.main(["--analyze-only", "--suffix=-f", "--output", str(tmp_path / "c.yaml")]) == 2
    assert "JSON only" in caplog.text


def test_analyze_only_needs_state(tmp_path):
    assert cli.main(["--analyze-only", "--suffix=-f", "--output", str(tmp_path / "none.json")]) == 2
