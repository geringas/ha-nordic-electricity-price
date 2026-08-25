"""Root conftest.

pytest requires `pytest_plugins` to be declared in a top-level conftest, so the
Home Assistant plugin is wired up here rather than in tests/integration/.

It is conditional on purpose: the price arithmetic in tests/test_api.py must
stay runnable without installing Home Assistant, so a contributor can check a
tariff fix in seconds. When Home Assistant is absent the integration tests are
skipped rather than erroring, and `pytest` still does something useful.
"""

try:
    import pytest_homeassistant_custom_component  # noqa: F401
except ImportError:  # pragma: no cover - depends on the environment
    collect_ignore_glob = ["tests/integration/*"]
else:
    pytest_plugins = "pytest_homeassistant_custom_component"
