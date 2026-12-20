"""Usage with Python 3.9+: python tools/translate_districts.py exported/data.js docs/data.js"""
import argparse
import json
from pathlib import Path

ENGLISH = {
    "دوما": "Duma", "زملكا": "Zamalka", "سقبا": "Saqba", "القابون": "Qaboun",
    "مسرابا": "Mesraba", "مديرا": "Madyara", "جوبر": "Jobar",
    "جسرين": "Jisreen", "عربين": "Irbin",
}

def translate(source, destination):
    raw = source.read_text(encoding="utf-8-sig")
    label, _, exported = raw.partition("=")
    if label.strip() != "window.JOBAR_DATA":
        raise ValueError("Expected an export from export_map_data.py")
    data = json.loads(exported.strip().removesuffix(";"))
    for district in data["districts"]:
        name = district["name"]
        district["name"] = ENGLISH.get(name, name)
    if sorted(a["name"] for a in data["districts"]) != sorted(ENGLISH.values()):
        raise ValueError("Unexpected district list")
    destination.write_text("window.JOBAR_DATA = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("destination", type=Path)
    args = ap.parse_args()
    translate(args.source, args.destination)
