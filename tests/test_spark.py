import pytest

from cartograf.analyze import analyze
from cartograf.pom_parser import parse_pom
from cartograf.spark import is_signal, is_spark, scala_version
from conftest import make_state, pom

SPARK_CORE = "org.apache.spark:spark-core_2.12"
SPARK_SQL = "org.apache.spark:spark-sql_2.12"
DATA_PARENT = "com.acme.data:data-parent"


def data_framework(v: str, spark_v: str) -> dict:
    parent = f"{DATA_PARENT}:{v}"
    return {
        "pom.xml": pom("data-parent", g="com.acme.data", v=v, packaging="pom", modules=("core", "spark"),
                       props={"spark.version": spark_v},
                       dm=(f"{SPARK_CORE}:${{spark.version}}", f"{SPARK_SQL}:${{spark.version}}")),
        "core/pom.xml": pom("data-core", parent=parent),
        "spark/pom.xml": pom("data-spark", parent=parent,
                             deps=(f"{SPARK_CORE}::provided", SPARK_SQL, "com.acme.data:data-core:${project.version}")),
    }


@pytest.fixture(scope="module")
def result():
    state = make_state({
        "grp/data-framework": {"main": data_framework("2.0.0", "3.5.1")},
        "grp/svc-direct": {"main": {"pom.xml": pom("d", g="s", v="1",
                                                   deps=("org.apache.spark:spark-sql_2.13:3.5.0:provided",))}},
        "grp/svc-via-fw": {"main": {"pom.xml": pom("v", g="s", v="1", deps=("com.acme.data:data-spark:2.0.0",))}},
        "grp/svc-core-only": {"main": {"pom.xml": pom("c", g="s", v="1", deps=("com.acme.data:data-core:2.0.0",))}},
        "grp/svc-old-fw": {"main": {"pom.xml": pom("o", g="s", v="1", deps=("com.acme.data:data-spark:1.0.0",))}},
        "grp/svc-missing-fw": {"main": {"pom.xml": pom("m", g="s", v="1", deps=("com.acme.data:data-spark:0.9.0",))}},
        "grp/svc-override": {"main": {"pom.xml": pom("ov", g="s", v="1", dm=(f"{SPARK_CORE}:3.4.0",),
                                                     deps=("com.acme.data:data-spark:2.0.0",))}},
        "grp/svc-fw-parent": {"main": {"pom.xml": pom("fp", g="s", v="1", parent=f"{DATA_PARENT}:2.0.0",
                                                      deps=(SPARK_CORE,))}},
        "grp/svc-old-parent": {"main": {"pom.xml": pom("op", g="s", v="1", parent=f"{DATA_PARENT}:0.8.0",
                                                       deps=("org.apache.commons:commons-lang3:3.14.0",))}},
        "grp/corp-parent": {"main": {"pom.xml": pom("corp", g="com.acme", v="7", packaging="pom",
                                                    deps=(f"{SPARK_CORE}:3.2.0",))}},
        "grp/svc-corp-child": {"main": {"pom.xml": pom("cc", g="s", v="1", parent="com.acme:corp:7")}},
        "grp/svc-signal": {"main": {"pom.xml": pom("sg", g="s", v="1", deps=("io.delta:delta-core_2.12:2.4.0",))}},
        "grp/svc-modules": {"main": {
            "pom.xml": pom("mod-root", g="s.m", v="1", packaging="pom", modules=("lib", "app")),
            "lib/pom.xml": pom("lib", parent="s.m:mod-root:1", deps=(f"{SPARK_CORE}:3.5.1",)),
            "app/pom.xml": pom("app", parent="s.m:mod-root:1", deps=("s.m:lib:1",)),
        }},
        "grp/svc-branchy": {
            "main": {"pom.xml": pom("b", g="s", v="1", deps=(f"{SPARK_CORE}:3.3.2",))},
            "feature/spark35": {"pom.xml": pom("b", g="s", v="1", deps=(f"{SPARK_CORE}:3.5.1",))},
        },
        "grp/svc-unresolved": {"main": {"pom.xml": pom("u", g="s", v="1", deps=(f"{SPARK_CORE}:${{nope}}",))}},
        "grp/web-app": {"main": None},
    })
    # framework release 1.0.0, read at its tag
    state["repos"]["grp/data-framework"]["tags"] = {
        "v1.0.0": {"sha": "t100", "maven": True,
                   "poms": [parse_pom(x, p) for p, x in sorted(data_framework("1.0.0", "3.3.2").items())]},
    }
    return analyze(state)


def repo(result, path):
    return result["repos"][path]["spark"]


def branch(result, path, b="main"):
    return result["repos"][path]["branches"][b]["spark"]


def review(result, type_, **match):
    return [i for i in result["review"] if i["type"] == type_ and all(i.get(k) == v for k, v in match.items())]


def test_helpers():
    assert is_spark("org.apache.spark", "spark-core_2.12")
    assert not is_spark("org.apache.spark", "other")
    assert not is_spark("com.acme", "spark-core_2.12")
    assert scala_version("spark-sql_2.13") == "2.13"
    assert scala_version("spark-sql") is None
    assert is_signal("io.delta", "delta-core_2.12")
    assert is_signal("com.datastax.spark", "spark-cassandra-connector_2.12")
    assert not is_signal("org.apache.spark", "spark-core_2.12")
    assert not is_signal("org.apache.commons", "commons-lang3")


def test_direct(result):
    s = repo(result, "grp/svc-direct")
    assert s["uses"] == "yes" and s["via"] == ["direct"]
    assert s["version"] == "3.5.0" and s["version_status"] == "resolved"
    assert s["scala"] == ["2.13"]
    assert branch(result, "grp/svc-direct")["scopes"] == ["provided"]


def test_via_framework_dependency(result):
    s = repo(result, "grp/svc-via-fw")
    assert s["uses"] == "yes" and s["via"] == ["framework"]
    assert s["frameworks"] == ["grp/data-framework"]
    assert s["version"] == "3.5.1" and s["version_status"] == "transitive"
    u = branch(result, "grp/svc-via-fw")["usages"][0]
    assert u["through"] == "com.acme.data:data-spark:2.0.0 (grp/data-framework)"
    assert u["scope"] == "provided"


def test_framework_module_without_spark(result):
    assert repo(result, "grp/svc-core-only") == {"uses": "no"}


def test_old_framework_version_read_from_tag(result):
    s = repo(result, "grp/svc-old-fw")
    assert s["version"] == "3.3.2" and s["version_status"] == "transitive"


def test_framework_version_not_in_crawl_is_not_guessed(result):
    s = repo(result, "grp/svc-missing-fw")
    assert s["uses"] == "yes" and s["version"] is None and s["version_status"] == "unresolved"
    [item] = review(result, "spark_version_unresolved", repo="grp/svc-missing-fw")
    assert "data-spark:0.9.0 is not in the crawl" in item["detail"]
    fw = result["frameworks"]["grp/data-framework"]
    assert "0.9.0" in fw["versions_not_in_crawl"]
    assert "0.8.0" in fw["versions_not_in_crawl"]  # from svc-old-parent's parent
    assert review(result, "framework_version_not_in_crawl", framework="grp/data-framework")


def test_own_management_overrides_framework(result):
    bs = branch(result, "grp/svc-override")
    core = next(u for u in bs["usages"] if u["artifact"] == SPARK_CORE)
    sql = next(u for u in bs["usages"] if u["artifact"] == SPARK_SQL)
    assert core["resolved"] == "3.4.0" and core["status"] == "managed"
    assert sql["resolved"] == "3.5.1"
    assert bs["version_status"] == "conflict" and bs["version"] is None
    assert review(result, "spark_version_conflict", repo="grp/svc-override")[0]["versions"] == ["3.4.0", "3.5.1"]


def test_framework_parent_manages_direct_dependency(result):
    s = repo(result, "grp/svc-fw-parent")
    assert s["via"] == ["direct"] and s["version"] == "3.5.1" and s["version_status"] == "managed"


def test_inherited_from_non_framework_parent(result):
    s = repo(result, "grp/svc-corp-child")
    assert s["via"] == ["parent"] and s["version"] == "3.2.0"
    assert repo(result, "grp/corp-parent")["via"] == ["direct"]


def test_signal_only(result):
    s = repo(result, "grp/svc-signal")
    assert s["uses"] == "no" and s["signals"] == ["io.delta:delta-core_2.12"]
    assert review(result, "spark_signal", repo="grp/svc-signal")


def test_module_dependency_in_same_repo(result):
    bs = branch(result, "grp/svc-modules")
    assert {u["pom"] for u in bs["usages"]} == {"lib/pom.xml", "app/pom.xml"}
    assert bs["via"] == ["direct"] and bs["version"] == "3.5.1"


def test_branches(result):
    s = repo(result, "grp/svc-branchy")
    assert s["branch"] == "main" and s["version"] == "3.3.2"
    assert s["versions"] == {"feature/spark35": ["3.5.1"], "main": ["3.3.2"]}
    assert review(result, "spark_branch_disagreement", repo="grp/svc-branchy")


def test_unresolved_and_non_maven(result):
    assert repo(result, "grp/svc-unresolved")["version_status"] == "unresolved"
    assert "nope" in review(result, "spark_version_unresolved", repo="grp/svc-unresolved")[0]["detail"]
    assert repo(result, "grp/web-app") == {"uses": "no"}


def test_framework_spark_versions_and_counts(result):
    fw = result["frameworks"]["grp/data-framework"]
    assert fw["spark_versions"] == {"1.0.0": ["3.3.2"], "2.0.0": ["3.5.1"]}
    assert "com.acme.data:data-spark" in fw["artifacts"]
    assert repo(result, "grp/data-framework")["uses"] == "yes"
    c = result["meta"]["counts"]
    assert c["spark"] == 12 and c["spark_unknown"] == 0


def test_tag_poms_are_not_usages(result):
    # the tag's poms resolve versions but are not analyzed as a branch
    assert set(result["repos"]["grp/data-framework"]["branches"]) == {"main"}


def test_abandoned_default_branch_uses_newest_spark_branch():
    # main was left behind without Spark; work goes on in branches that are never merged back.
    state = make_state({"grp/svc-forked": {
        "main": {"pom.xml": pom("f", g="s", v="1")},
        "dev-2024": {"pom.xml": pom("f", g="s", v="1", deps=(f"{SPARK_CORE}:3.3.2",))},
        "dev-2025": {"pom.xml": pom("f", g="s", v="1", deps=(f"{SPARK_CORE}:3.5.1",))},
        "a-docs": {"pom.xml": pom("f", g="s", v="1", deps=(f"{SPARK_CORE}:3.4.0",))},
    }})
    dates = {"main": "2022-01-01T00:00:00Z", "dev-2024": "2024-06-01T00:00:00Z",
             "dev-2025": "2025-06-01T00:00:00Z", "a-docs": "2023-01-01T00:00:00Z"}
    for name, b in state["repos"]["grp/svc-forked"]["branches"].items():
        b["committed_at"] = dates[name]
    result = analyze(state)
    s = repo(result, "grp/svc-forked")
    assert s["uses"] == "yes" and s["branch"] == "dev-2025" and s["version"] == "3.5.1"
    assert set(s["versions"]) == {"dev-2024", "dev-2025", "a-docs"}
    # main has no Spark: only main and the newest branch are compared, so no disagreement
    assert not review(result, "spark_branch_disagreement", repo="grp/svc-forked")


def test_disagreement_compares_default_with_newest_branch_only():
    state = make_state({"grp/svc-three": {
        "main": {"pom.xml": pom("t", g="s", v="1", deps=(f"{SPARK_CORE}:3.3.2",))},
        "old": {"pom.xml": pom("t", g="s", v="1", deps=(f"{SPARK_CORE}:3.1.1",))},
        "new": {"pom.xml": pom("t", g="s", v="1", deps=(f"{SPARK_CORE}:3.5.1",))},
    }})
    branches = state["repos"]["grp/svc-three"]["branches"]
    branches["old"]["committed_at"] = "2023-01-01T00:00:00Z"
    branches["new"]["committed_at"] = "2026-01-01T00:00:00Z"
    [item] = review(analyze(state), "spark_branch_disagreement", repo="grp/svc-three")
    assert item["versions"] == {"main": ["3.3.2"], "new": ["3.5.1"]}
