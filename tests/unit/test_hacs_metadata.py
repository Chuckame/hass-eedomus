"""Guard for the metadata Home Assistant and HACS read at install time.

hassfest does not run in CI, so this pins the schema rules that matter:
the required keys are present, no unknown key creeps in, and the manifest
keys follow the hassfest order.
"""

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

# Keys of the hassfest custom integration manifest schema.
MANIFEST_KNOWN_KEYS = {
    "after_dependencies",
    "bluetooth",
    "codeowners",
    "config_flow",
    "dependencies",
    "dhcp",
    "disabled",
    "documentation",
    "domain",
    "homekit",
    "import_executor",
    "integration_type",
    "iot_class",
    "issue_tracker",
    "loggers",
    "mqtt",
    "name",
    "quality_scale",
    "requirements",
    "single_config_entry",
    "ssdp",
    "usb",
    "version",
    "zeroconf",
}
MANIFEST_REQUIRED_KEYS = {
    "codeowners",
    "config_flow",
    "dependencies",
    "documentation",
    "domain",
    "integration_type",
    "iot_class",
    "issue_tracker",
    "name",
    "requirements",
    "version",
}

# Keys of the HACS manifest (hacs.json) schema.
HACS_KNOWN_KEYS = {
    "content_in_root",
    "country",
    "filename",
    "hacs",
    "hide_default_branch",
    "homeassistant",
    "name",
    "persistent_directory",
    "render_readme",
    "zip_release",
}
HACS_REQUIRED_KEYS = {"homeassistant", "name"}


def _load(relative_path):
    return json.loads((REPO_ROOT / relative_path).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("relative_path", "required", "known"),
    [
        (
            "custom_components/eedomus/manifest.json",
            MANIFEST_REQUIRED_KEYS,
            MANIFEST_KNOWN_KEYS,
        ),
        ("hacs.json", HACS_REQUIRED_KEYS, HACS_KNOWN_KEYS),
    ],
)
def test_metadata_keys(relative_path, required, known):
    """Every required key is present and no unknown key is declared."""
    keys = set(_load(relative_path))
    assert not required - keys, "missing keys"
    assert not keys - known, "unknown keys"


def test_manifest_keys_follow_the_hassfest_order():
    """hassfest wants domain, name, then the rest alphabetically."""
    keys = list(_load("custom_components/eedomus/manifest.json"))
    assert keys == ["domain", "name", *sorted(set(keys) - {"domain", "name"})]
