"""The development estate's log reader gives each program's line the severity the program states in it."""

import re
from typing import Any

import yaml

from tests.chart.chart_render import render_fixture


#: Each program's format, and the severity its line gets.
SEVERITIES: dict[str, str | None] = {
    "2026-12-25 11:00:00,123 WARNING [lakehouse.x] [-] a service": "warn",
    '{"time":"2026-12-25T11:00:00Z","level":"ERROR","msg":"slog"}': "error",
    '{"ts": 1.5, "level": "debug", "msg": "spaced"}': "debug",
    'time="2026-12-25T11:00:00Z" level=info msg="logrus"': "info",
    'time=2026-12-25T11:00:00.000Z level=WARN msg="slog text"': "warn",
    "[7] 2026/12/25 11:00:00.000000 [ERR] the bus": "error",
    "2026-12-25 11:00:00.000 UTC [123] FATAL:  the database": "fatal",
    "2026-12-25T11:00:00.000Z [INFO]  core: the secret store": "info",
    "2026-12-25T11:00:00.000Z\twarn\tzap": "warn",
    "\x1b[90m2026-12-25T11:00:00Z\x1b[0m \x1b[33mWRN\x1b[0m zerolog in colour": "warn",
    "2026-12-25T11:00:00.000Z\t\x1b[34mINFO\x1b[0m\tzap in colour": "info",
    "E1225 11:00:00.862554       1 handler.go:304] klog": "error",
    "INFO:     a line that starts with its level": "info",
    "Stats collection is disabled.": None,
}


def _severity(line: str, parsers: list[dict[str, Any]]) -> str | None:
    """The severity `parsers` give `line`, applied in their order as the collector applies them."""
    level = severity = None
    for parser in parsers:
        applies = {None: True, "attributes.level == nil": level is None}[parser.get("if")]
        # ASCII, because the collector's Go expressions match no other digit, space or word character.
        if not applies or (found := re.search(parser["regex"], line, re.ASCII)) is None:
            continue
        level = found["level"]
        named = {word: name for name, words in parser["severity"]["mapping"].items() for word in ([words] if isinstance(words, str) else words)}
        severity = named.get(level.lower(), level.lower())
    return severity


def test_each_programs_line_gets_the_severity_it_states() -> None:
    """The real collector (contrib 0.167.0) answered these severities for these lines with this render's own reader."""
    rendered = render_fixture("observability", own_templates=True)
    [config] = [doc for doc in rendered if doc["kind"] == "ConfigMap" and doc["metadata"]["name"] == "otel-collector"]
    [text] = config["data"].values()
    operators = yaml.safe_load(text)["receivers"]["file_log"]["operators"]
    parsers = [operator for operator in operators if operator["type"] == "regex_parser"]

    assert {line: _severity(line, parsers) for line in SEVERITIES} == SEVERITIES
