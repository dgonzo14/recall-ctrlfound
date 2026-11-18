from pathlib import Path

import yaml


def test_api_host_binding_is_configurable_for_ec2() -> None:
    compose = yaml.safe_load(Path("compose.yaml").read_text())

    assert compose["services"]["api"]["ports"] == [
        "${API_HOST:-127.0.0.1}:${API_PORT:-8000}:8000"
    ]


def test_qdrant_remains_bound_to_loopback() -> None:
    compose = yaml.safe_load(Path("compose.yaml").read_text())

    assert compose["services"]["qdrant"]["ports"] == [
        "127.0.0.1:${QDRANT_PORT:-6333}:6333"
    ]
