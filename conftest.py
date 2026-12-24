"""Top-level pytest config.

The Home Assistant plugin must be registered from the top-level conftest.
Framework tests live under tests/ha; pure core tests under tests/core do not
need a running Home Assistant.
"""

pytest_plugins = "pytest_homeassistant_custom_component"
