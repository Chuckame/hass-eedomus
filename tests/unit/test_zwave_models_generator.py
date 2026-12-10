"""Generator of the Z-Wave table (scripts/zwave/generate_zwave_models.py)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "zwave"
    / "generate_zwave_models.py"
)
spec = importlib.util.spec_from_file_location("generate_zwave_models", SCRIPT)
generator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generator)

# A device file in the dialect of the database, with invented content
DEVICE_FILE = r"""// Comment before anything
{
	"manufacturer": "Fake // Corp", // a comment after a string that looks like one
	"manufacturerId": "0x7ff0",
	"label": "FK-\"1\"",
	/* a comment
	   on several lines, with "quotes" */
	"description": "Double switch, ]",
	"devices": [
		{
			"productType": "0x0200",
			"productId": "0x100a",
		},
		// { "productType": "0x0000", "productId": "0x0000" },
	],
	"firmwareVersion": { "min": "0.0", "max": "255.255" },
}
"""


def device_file(label, *, firmware=("0.0", "255.255"), **fields) -> str:
    """Return the content of a device file."""
    content = {
        "manufacturer": "Fake Corp",
        "manufacturerId": "0x7ff0",
        "label": label,
        "description": "Switch",
        "devices": [{"productType": "0x0001", "productId": "0x0002"}],
        "firmwareVersion": dict(zip(("min", "max"), firmware)),
    }
    return json.dumps(content | fields)


def write(devices_dir: Path, **files: str) -> Path:
    """Write device files of a manufacturer."""
    directory = devices_dir / "0x7ff0"
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (directory / f"{name}.json").write_text(content, encoding="utf-8")
    return devices_dir


def test_jsonc():
    assert generator.parse_jsonc(DEVICE_FILE)["manufacturer"] == "Fake // Corp"
    assert generator.parse_jsonc('["a, ]", /* x */ "/* y */", ]') == ["a, ]", "/* y */"]
    with pytest.raises(ValueError):
        generator.parse_jsonc("{1}")


def test_read_database(tmp_path):
    write(tmp_path, fk1=DEVICE_FILE)
    # Templates are not devices
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "master.json").write_text("{}")

    models, errors = generator.read_database(tmp_path)

    assert models == {
        (0x7FF0, 0x0200, 0x100A): ("Fake // Corp", 'FK-"1"', "Double switch, ]")
    }
    assert errors == []


@pytest.mark.parametrize(
    ("files", "label"),
    [
        # The latest firmware wins, compared as numbers
        ({"a": ("OLD", ("0.0", "9.9")), "b": ("NEW", ("9.10", "10.0"))}, "NEW"),
        ({"a": ("NEW", ("9.10", "10.0")), "b": ("OLD", ("0.0", "9.9"))}, "NEW"),
        # Then the narrowest range, then the name of the file
        ({"a": ("WIDE", ("0.0", "9.0")), "b": ("NARROW", ("3.0", "9.0"))}, "NARROW"),
        ({"b": ("B", ("0.0", "9.0")), "a": ("A", ("0.0", "9.0"))}, "A"),
    ],
)
def test_several_files_for_a_module(tmp_path, files, label):
    write(
        tmp_path,
        **{
            name: device_file(text, firmware=firmware)
            for name, (text, firmware) in files.items()
        },
    )
    models, _ = generator.read_database(tmp_path)
    assert models == {(0x7FF0, 1, 2): ("Fake Corp", label, "Switch")}


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ([{"$if": "productId === 0x0002", "value": "TWO"}, "OTHER"], "TWO"),
        ([{"$if": "productId === 0x0003", "value": "THREE"}, "OTHER"], "OTHER"),
        ([{"$if": "firmwareVersion >= 1.2", "value": "FW"}, "OTHER"], "OTHER"),
        ([{"$if": "firmwareVersion >= 1.2", "value": "FW"}], ""),
        ("  Stray\tspaces\u0084 \n", "Stray spaces"),
    ],
)
def test_texts(tmp_path, label, expected):
    models, errors = generator.read_database(
        write(tmp_path, fk1=device_file(label)),
    )
    assert errors == []
    assert models[(0x7FF0, 1, 2)][1] == expected


@pytest.mark.parametrize(
    "content",
    [
        "not JSON",
        "[]",
        "{}",
        device_file(12),
        device_file("FK", manufacturerId="32752"),
        device_file("FK", devices=[{"productType": "0x0001"}]),
        device_file("FK", firmwareVersion={"min": "0.0", "max": "x"}),
    ],
)
def test_unexpected_content_is_reported(tmp_path, content):
    models, errors = generator.read_database(write(tmp_path, bad=content))
    assert models == {}
    assert len(errors) == 1
    assert "bad.json" in errors[0]


def test_main(tmp_path, monkeypatch):
    devices = write(
        tmp_path / "devices",
        fk1=DEVICE_FILE,
        # Two products of the same model share their texts
        fk2=device_file(
            "FK2",
            manufacturer="Another é",
            devices=[
                {"productType": "0x0001", "productId": product_id}
                for product_id in ("0x0010", "0x0002")
            ],
        ),
    )
    outputs = []
    for name in ("first.json", "second.json"):
        output = tmp_path / name
        arguments = [str(devices), str(output), "--version", "1.2.3", "--commit", "abc"]
        monkeypatch.setattr(sys, "argv", ["generate", *arguments])
        assert generator.main() == 0
        outputs.append(output.read_bytes())

    assert outputs[0] == outputs[1]
    table = json.loads(outputs[0])
    assert table["version"] == "1.2.3"
    assert table["commit"] == "abc"
    assert "Copyright (c) 2018-2024 AlCalzone" in table["license"]
    assert table["manufacturers"] == ["Another é", "Fake // Corp"]
    assert table["models"] == [
        [0, "FK2", "Switch"],
        [1, 'FK-"1"', "Double switch, ]"],
    ]
    assert table["ids"] == {"32752": {"1": {"2": 0, "16": 0}, "512": {"4106": 1}}}


def test_main_writes_nothing_on_errors(tmp_path, monkeypatch):
    devices = write(tmp_path / "devices", good=DEVICE_FILE, bad="not JSON")
    output = tmp_path / "out.json"
    arguments = [str(devices), str(output), "--version", "1", "--commit", "abc"]
    monkeypatch.setattr(sys, "argv", ["generate", *arguments])
    assert generator.main() == 1
    assert not output.exists()
