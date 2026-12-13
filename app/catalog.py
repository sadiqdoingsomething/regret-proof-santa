import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
_path = ROOT / "data" / "catalog.json"
_data = json.loads(_path.read_text(encoding="utf-8"))
CATALOG_VERSION = _data["catalog_version"]
CATALOG_NOTE = _data["note"]
ITEMS = _data["items"]
BY_ID = {i["id"]: i for i in ITEMS}
