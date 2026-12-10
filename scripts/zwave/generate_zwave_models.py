#!/usr/bin/env python3
"""Generate custom_components/eedomus/zwave_models.json.

The table names a Z-Wave module (manufacturer, label, description) from its
identifiers. It is derived from the device database of Z-Wave JS
(https://github.com/zwave-js/zwave-js, MIT licence), which is published in the
npm package @zwave-js/config. The database itself is not committed.

To update the table, in an empty directory outside of the repository:

1. Download the tarball of the package: its address ("dist.tarball"), its
   checksum ("dist.integrity") and the commit it was built from ("gitHead") are
   in https://registry.npmjs.org/@zwave-js/config/latest. Check the checksum.
2. Extract it. It is only data: never install the package nor run its code.
3. Run this script from the repository, with an isolated Python (-I):

    python3 -I scripts/zwave/generate_zwave_models.py \
        /path/to/package/config/devices \
        custom_components/eedomus/zwave_models.json \
        --version 15.34.0 --commit 790e22390602fdd887f4a4a3d9f3aab8b0821345

4. Compare the licence of that commit with zwave_models.LICENSE.

The output only depends on the content of the database and on the arguments.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SOURCE = "https://github.com/zwave-js/zwave-js (packages/config/config/devices)"
LICENSE = "MIT License, Copyright (c) 2018-2024 AlCalzone (see zwave_models.LICENSE)"

_STRING = r'"(?:\\.|[^"\\])*"'
# A string is matched first, so that what it contains is left alone
_COMMENT = re.compile(rf"({_STRING})|//[^\n]*|/\*.*?\*/", re.DOTALL)
_TRAILING_COMMA = re.compile(rf"({_STRING})|,(?=\s*[}}\]])")
_HEX_ID = re.compile(r"0x[0-9a-fA-F]{4}")
# The only condition that can be evaluated without knowing the firmware
_ID_CONDITION = re.compile(r"(productType|productId) === (0x[0-9a-fA-F]{4})")


def parse_jsonc(text: str) -> Any:
    """Parse JSON with comments and trailing commas."""
    for pattern in (_COMMENT, _TRAILING_COMMA):
        text = pattern.sub(lambda match: match[1] or "", text)
    return json.loads(text)


def parse_id(value: Any) -> int:
    """Return an identifier written "0x010f" as a number."""
    if not isinstance(value, str) or not _HEX_ID.fullmatch(value):
        raise ValueError(f"not an identifier: {value!r}")
    return int(value, 16)


def parse_firmware(value: Any) -> tuple[int, ...]:
    """Return a firmware version "1.10" as a comparable tuple."""
    return tuple(int(part) for part in str(value).split("."))


def resolve_text(value: Any, ids: dict[str, int]) -> str:
    """Return a text of the database, whose conditions are resolved if any.

    A text is a string, or a list of {"$if": condition, "value": string} that
    may end with an unconditional string. A condition on the firmware cannot be
    evaluated: it is skipped.
    """
    for choice in value if isinstance(value, list) else [value]:
        if isinstance(choice, dict):
            condition = _ID_CONDITION.fullmatch(choice.get("$if", ""))
            if not condition or ids[condition[1]] != int(condition[2], 16):
                continue
            choice = choice.get("value")
        if not isinstance(choice, str):
            raise ValueError(f"not a text: {choice!r}")
        # Some texts contain stray control characters
        text = " ".join(choice.split())
        return "".join(char for char in text if char.isprintable())
    return ""


def read_device_file(path: Path) -> list[tuple[tuple[int, int, int], tuple, tuple]]:
    """Return the (identifiers, rank, model) of the modules of one file.

    Several files may describe the same identifiers, each for a range of
    firmware versions: the one with the highest rank is kept, i.e. the one
    covering the latest firmware.
    """
    content = parse_jsonc(path.read_text(encoding="utf-8"))
    manufacturer_id = parse_id(content["manufacturerId"])
    firmware = content["firmwareVersion"]
    rank = (
        parse_firmware(firmware["max"]),
        parse_firmware(firmware["min"]),
        content.get("preferred") is True,
    )
    modules = []
    for device in content["devices"]:
        ids = {key: parse_id(device[key]) for key in ("productType", "productId")}
        model = tuple(
            resolve_text(content[key], ids)
            for key in ("manufacturer", "label", "description")
        )
        key = (manufacturer_id, ids["productType"], ids["productId"])
        modules.append((key, rank, model))
    return modules


def read_database(
    devices_dir: Path,
) -> tuple[dict[tuple[int, int, int], tuple[str, str, str]], list[str]]:
    """Return the model of every module, and the errors met."""
    best: dict[tuple[int, int, int], tuple[tuple, tuple]] = {}
    errors = []
    # The files are sorted: the first one wins between equal ranks
    for path in sorted(devices_dir.glob("0x*/*.json"), key=lambda p: p.as_posix()):
        if path.is_symlink():
            errors.append(f"{path}: symbolic link")
            continue
        try:
            modules = read_device_file(path)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            errors.append(f"{path}: {type(err).__name__}: {err}")
            continue
        for key, rank, model in modules:
            if key not in best or rank > best[key][0]:
                best[key] = (rank, model)
    return {key: model for key, (_, model) in best.items()}, errors


def build_table(
    models: dict[tuple[int, int, int], tuple[str, str, str]],
    version: str,
    commit: str,
) -> dict[str, Any]:
    """Return the content of the JSON file.

    "ids" gives, for a manufacturer id, a product type and a product id (decimal
    numbers, as the eedomus API does), a position in "models", whose items are
    [position in "manufacturers", label, description].
    """
    distinct = sorted(set(models.values()))
    manufacturers = sorted({model[0] for model in distinct})
    position = {model: index for index, model in enumerate(distinct)}
    ids: dict[str, dict[str, dict[str, int]]] = {}
    for (manufacturer_id, type_id, product_id), model in sorted(models.items()):
        types = ids.setdefault(str(manufacturer_id), {})
        types.setdefault(str(type_id), {})[str(product_id)] = position[model]
    return {
        "source": SOURCE,
        "version": version,
        "commit": commit,
        "license": LICENSE,
        "manufacturers": manufacturers,
        "models": [
            [manufacturers.index(manufacturer), label, description]
            for manufacturer, label, description in distinct
        ],
        "ids": ids,
    }


def dump_table(table: dict[str, Any]) -> str:
    """Serialize the table: compact, but one item per line to be diffed."""

    def compact(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

    blocks = []
    for key, value in table.items():
        if isinstance(value, list):
            text = "[\n" + ",\n".join(compact(item) for item in value) + "\n]"
        elif isinstance(value, dict):
            lines = (f"{compact(k)}:{compact(v)}" for k, v in value.items())
            text = "{\n" + ",\n".join(lines) + "\n}"
        else:
            text = compact(value)
        blocks.append(f"{compact(key)}:{text}")
    return "{\n" + ",\n".join(blocks) + "\n}\n"


def main() -> int:
    """Generate the table."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("devices_dir", type=Path, help="config/devices directory")
    parser.add_argument("output", type=Path, help="JSON file to write")
    parser.add_argument("--version", required=True, help="version of the package")
    parser.add_argument("--commit", required=True, help="commit of the package")
    args = parser.parse_args()

    models, errors = read_database(args.devices_dir)
    for error in errors:
        print(error, file=sys.stderr)
    if errors or not models:
        print(f"{len(errors)} errors, {len(models)} modules", file=sys.stderr)
        return 1
    table = build_table(models, args.version, args.commit)
    args.output.write_text(dump_table(table), encoding="utf-8")
    print(
        f"{len(models)} modules, {len(table['models'])} models, "
        f"{len(table['manufacturers'])} manufacturers, "
        f"{args.output.stat().st_size} bytes"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
