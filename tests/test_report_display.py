from project_sandbox_tui.report_display import report_table


def test_report_table_includes_nested_values_and_empty_containers() -> None:
    report = {
        "outcome": "success",
        "checks": [{"name": "tests", "outcome": "passed"}],
        "state": {"a/b": [False, None, {}, []]},
    }
    table = report_table(report)
    assert "result report\nfield" in table
    for value in (
        "/outcome",
        '"success"',
        "/checks/0/name",
        '"tests"',
        "/checks/0/outcome",
        '"passed"',
        "/state/a~1b/0",
        "false",
        "/state/a~1b/1",
        "null",
        "/state/a~1b/2",
        "{}",
        "/state/a~1b/3",
        "[]",
    ):
        assert value in table


def test_report_table_escapes_control_characters_and_keeps_long_keys() -> None:
    table = report_table({"a\n" + "x" * 40: "line one\nline two\x1b"})
    assert r"\n" in table
    assert r"\u001b" in table
    assert "x" * 40 in table
    assert "\x1b" not in table
