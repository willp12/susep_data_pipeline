from evals.precisao.arms import ARMS
from evals.precisao.run import isolation_problems


def _init(**overrides: object) -> dict[str, object]:
    arm = ARMS["C"]
    init: dict[str, object] = {
        "tools": [*arm.tool_names, "StructuredOutput"],
        "mcp_servers": [{"name": arm.server_name, "status": "connected"}],
        "plugins": [],
        "cwd": "/tmp/susep-eval-C-x/cwd",
    }
    init.update(overrides)
    return init


def test_clean_run_has_no_isolation_problem() -> None:
    assert isolation_problems(_init(), ARMS["C"], "susep-eval-C-x") == []


def test_plugins_built_into_the_cli_are_not_a_leak() -> None:
    builtin = {"name": "cc-plugin-verbs", "path": "builtin"}
    assert isolation_problems(_init(plugins=[builtin]), ARMS["C"], "susep-eval-C-x") == []


def test_plugins_and_tools_from_outside_are_reported() -> None:
    outside = {"name": "meu-plugin", "path": "/home/x/.claude/plugins/meu-plugin"}
    problems = isolation_problems(
        _init(plugins=[outside], tools=[*ARMS["C"].tool_names, "StructuredOutput", "Bash"]),
        ARMS["C"],
        "susep-eval-C-x",
    )
    assert any("meu-plugin" in p for p in problems)
    assert any("Bash" in p for p in problems)
