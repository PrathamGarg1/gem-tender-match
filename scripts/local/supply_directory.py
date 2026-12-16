"""Build local suggestions from the GeM Browse All Categories CSV and active Services list.
Usage: python3 scripts/local/supply_directory.py products.csv services.json
"""

import csv
import json
import sys
import unicodedata
from pathlib import Path


def names(values):
    seen = {}
    for value in values:
        name = " ".join(unicodedata.normalize("NFC", value).split())
        if not 2 <= len(name) <= 200:
            raise ValueError("Unexpected label length in GeM export")
        seen.setdefault(name.casefold(), name)
    return sorted(seen.values(), key=str.casefold)


def main():
    with Path(sys.argv[1]).open(encoding="utf-8-sig") as f:
        goods = names(r["Name"] for r in csv.DictReader(f))
    feed = json.loads(Path(sys.argv[2]).read_text())["result"]["list"]
    services = names(r["display_name"] for r in feed if r["status"] == "active")
    if not goods or not services:
        raise ValueError("Empty directory")
    dest = (
        Path(__file__).resolve().parents[2] / "apps/mobile/assets/supply/directory.json"
    )
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(
        json.dumps({"goods": goods, "services": services}, ensure_ascii=False, indent=1)
        + "\n"
    )
    print(len(goods), len(services), len({s.casefold() for s in goods + services}))


if __name__ == "__main__":
    main()
