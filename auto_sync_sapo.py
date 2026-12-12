#!/usr/bin/env python3
"""
Havana Flagship Store - Sapo POS Auto-Sync & Multi-Branch Inventory (v3)
- Filters strictly: products created in year >= 2026 (and future years)
- Filters strictly: total available stock > 3 (i.e. >= 4)
- Exports full per-store/warehouse stock breakdown (`branch_stocks`)
- Reads SAPO_DOMAIN & SAPO_COOKIE strictly from environment variables
"""
import os
import re
import json
import time
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

VN_TZ = timezone(timedelta(hours=7))
BASE_DIR = Path(__file__).resolve().parent
DATA_OUT = BASE_DIR / "data" / "catalog.json"

SAPO_DOMAIN = os.getenv("SAPO_DOMAIN", "havanago.mysapogo.com").strip()
SAPO_COOKIE = os.getenv("SAPO_COOKIE", "").strip()
MIN_YEAR = int(os.getenv("MIN_YEAR", "2026"))
MIN_STOCK_GT = int(os.getenv("MIN_STOCK_GT", "3"))
NEW_DAYS_WINDOW = int(os.getenv("NEW_DAYS_WINDOW", "21"))

PREFIX_RULES = [
    ("ATH", "ao", "ao-thun"),
    ("LEN", "ao", "ao-len"),
    ("SAT", "set-dam", "set-bo"),
    ("SET", "set-dam", "set-bo"),
    ("DAM", "set-dam", "dam"),
    ("AD",  "ao-dai", "ao-dai"),
    ("AO",  "ao", "ao-kieu"),
    ("AK",  "ao", "ao-kieu"),
    ("QJ",  "quan-vay", "quan-jean"),
    ("AQ",  "quan-vay", "quan-kieu"),
    ("CV",  "quan-vay", "chan-vay"),
    ("PK",  "phu-kien", "phu-kien-khac"),
]
PREFIX_RULES.sort(key=lambda x: len(x[0]), reverse=True)


def sapo_get_json(path: str):
    if not SAPO_COOKIE:
        raise RuntimeError("Missing SAPO_COOKIE environment variable.")
    url = f"https://{SAPO_DOMAIN}{path}"
    req = urllib.request.Request(
        url,
        headers={
            "Cookie": SAPO_COOKIE,
            "Accept": "application/json",
            "User-Agent": "HavanaFlagshipSync/3.0",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_sapo_locations():
    """Fetch all active stores/warehouses from Sapo POS."""
    loc_map = {}
    try:
        payload = sapo_get_json("/admin/locations.json?limit=250")
        for loc in payload.get("locations", []):
            status = (loc.get("status") or "active").lower()
            if status in ("deleted", "inactive", "disabled"):
                continue
            lid = loc.get("id")
            name = (loc.get("label") or loc.get("name") or f"Chi nhánh #{lid}").strip()
            if lid is not None:
                loc_map[int(lid)] = name
    except Exception as exc:
        print(f"[WARN] Không lấy được /admin/locations.json ({exc}), sẽ tự đọc tên kho từ variants.")
    return loc_map


def fetch_sapo_products():
    all_products = []
    page = 1
    while True:
        payload = sapo_get_json(f"/admin/products.json?limit=250&page={page}")
        batch = payload.get("products", [])
        if not batch:
            break
        all_products.extend(batch)
        if len(batch) < 250:
            break
        page += 1
        time.sleep(0.3)
    return all_products


def extract_code(text: str) -> str:
    if not text:
        return ""
    m = re.search(r"\b([A-Z]{2,4}\d{2,5}[A-Z]?)\b", text.upper())
    return m.group(1) if m else ""


def route_niche(code: str, name: str):
    code_up = (code or "").upper()
    name_low = (name or "").lower()
    for prefix, niche, sub in PREFIX_RULES:
        if code_up.startswith(prefix):
            if niche == "ao-dai" and "quần" in name_low:
                return niche, "quan-ao-dai"
            if niche == "phu-kien":
                if any(k in name_low for k in ["giày", "dép", "sandal", "guốc", "bốt", "boot", "sục"]):
                    return niche, "giay-dep"
                if any(k in name_low for k in ["túi", "ví", "balo"]):
                    return niche, "tui-xach"
                return niche, "phu-kien-khac"
            return niche, sub
    return "khac", "khac"


def scan_local_media(folder_name: str, codes_desc):
    folder = BASE_DIR / folder_name
    media_map = {}
    if not folder.exists():
        return media_map
    files = sorted([p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")])
    for f in files:
        stem_up = f.stem.upper()
        for code in codes_desc:
            pattern = rf"(^|[^A-Z0-9]){re.escape(code)}([^A-Z0-9]|$)"
            if re.search(pattern, stem_up):
                media_map.setdefault(code, []).append(f"{folder_name}/{f.name}")
                break
    return media_map


def parse_created_dt(created_str: str):
    if not created_str:
        return None
    try:
        return datetime.fromisoformat(created_str.replace("Z", "+00:00")).astimezone(VN_TZ)
    except Exception:
        return None


def normalize_products(raw_products, loc_map):
    now = datetime.now(VN_TZ)
    items = []

    for p in raw_products:
        if p.get("status") not in (None, "active"):
            continue

        # 1. Filter: Only products created in MIN_YEAR (2026) and onwards
        created_dt = parse_created_dt(p.get("created_on") or p.get("created_at") or "")
        if not created_dt or created_dt.year < MIN_YEAR:
            continue

        name = (p.get("name") or "").strip()
        variants = p.get("variants") or []
        if not variants:
            continue

        code = extract_code(variants[0].get("sku") or "") or extract_code(name)
        if not code:
            continue

        branch_totals = {lid: 0 for lid in loc_map}
        variant_stock_map = {}
        total_stock = 0
        colors, sizes = [], []
        min_price, max_compare = None, 0

        for v in variants:
            invs = v.get("inventories") or []
            v_stock = 0
            v_branches = {}
            if invs:
                for inv in invs:
                    lid = inv.get("location_id")
                    avail = inv.get("available")
                    if avail is None:
                        avail = inv.get("on_hand", 0)
                    qty = max(0, int(float(avail or 0)))
                    v_stock += qty
                    if lid is not None:
                        lid_int = int(lid)
                        if lid_int not in loc_map:
                            loc_map[lid_int] = (inv.get("location_name") or f"Chi nhánh #{lid_int}").strip()
                        branch_totals[lid_int] = branch_totals.get(lid_int, 0) + qty
                        v_branches[lid_int] = v_branches.get(lid_int, 0) + qty
            else:
                v_stock = max(0, int(float(v.get("inventory_quantity") or 0)))

            if v_stock <= 0:
                continue

            total_stock += v_stock
            price = int(float(v.get("variant_retail_price") or v.get("price") or 0))
            compare = int(float(v.get("variant_import_price_compare") or v.get("compare_at_price") or 0))
            if price > 0 and (min_price is None or price < min_price):
                min_price = price
            if compare > max_compare:
                max_compare = compare

            v_color = ""
            v_size = ""
            for opt in ((v.get("opt1") or "").strip(), (v.get("opt2") or "").strip()):
                if not opt or opt.lower() == "default title":
                    continue
                if re.match(r"^(XXS|XS|S|M|L|XL|XXL|FREESIZE|FS|3[4-9]|4[0-2])$", opt.upper()):
                    if not v_size:
                        v_size = opt
                    if opt not in sizes:
                        sizes.append(opt)
                else:
                    if not v_color:
                        v_color = opt
                    if opt not in colors:
                        colors.append(opt)

            v_key = (v_color or "Mặc định", v_size or "Freesize")
            if v_key not in variant_stock_map:
                variant_stock_map[v_key] = {"stock": 0, "branches": {}}
            variant_stock_map[v_key]["stock"] += v_stock
            for lid_int, q in v_branches.items():
                variant_stock_map[v_key]["branches"][lid_int] = (
                    variant_stock_map[v_key]["branches"].get(lid_int, 0) + q
                )

        # 2. Filter: Strict total stock > MIN_STOCK_GT (default > 3)
        if not min_price or total_stock <= MIN_STOCK_GT:
            continue

        is_sale = max_compare > min_price
        is_new = (now - created_dt).days <= NEW_DAYS_WINDOW
        niche, sub_niche = route_niche(code, name)
        sapo_imgs = [img.get("full_path") for img in (p.get("images") or []) if img.get("full_path")]

        sorted_lids = sorted(loc_map.keys())
        branch_stocks = [
            {"id": lid, "name": loc_map[lid], "qty": branch_totals.get(lid, 0)}
            for lid in sorted_lids
        ]

        variant_list = [
            {
                "color": vc,
                "size": vs,
                "stock": vdata["stock"],
                "branch_stocks": [
                    {"id": lid, "name": loc_map[lid], "qty": vdata["branches"].get(lid, 0)}
                    for lid in sorted_lids
                ],
            }
            for (vc, vs), vdata in variant_stock_map.items()
        ]

        items.append({
            "code": code,
            "name": name,
            "niche": niche,
            "sub_niche": sub_niche,
            "created_on": created_dt.strftime("%Y-%m-%d"),
            "is_new": is_new,
            "is_sale": is_sale,
            "price": min_price,
            "compare_at_price": max_compare if is_sale else 0,
            "colors": colors or ["Mặc định"],
            "sizes": sizes or ["Freesize"],
            "stock": total_stock,
            "branch_stocks": branch_stocks,
            "variants": variant_list,
            "fabric": "",
            "video": "",
            "images": sapo_imgs,
            "size_chart": "",
        })

    # Sort newest first
    items.sort(key=lambda x: x.get("created_on", ""), reverse=True)

    codes_desc = sorted({it["code"] for it in items}, key=len, reverse=True)
    local_videos = scan_local_media("videos", codes_desc)
    local_images = scan_local_media("images", codes_desc)
    local_sizes = scan_local_media("sizes", codes_desc)

    for it in items:
        c = it["code"]
        if c in local_videos:
            it["video"] = local_videos[c][0]
        if c in local_images:
            it["images"] = local_images[c] + it["images"]
        if c in local_sizes:
            it["size_chart"] = local_sizes[c][0]

    return items


def main():
    loc_map = fetch_sapo_locations()
    raw = fetch_sapo_products()
    products = normalize_products(raw, loc_map)

    existing_store = {}
    if DATA_OUT.exists():
        try:
            existing_store = json.loads(DATA_OUT.read_text(encoding="utf-8")).get("store", {})
        except Exception:
            existing_store = {}

    out_payload = {
        "updated_at": datetime.now(VN_TZ).isoformat(timespec="seconds"),
        "sync_rules": {
            "min_year": MIN_YEAR,
            "min_stock_gt": MIN_STOCK_GT,
        },
        "locations": [
            {"id": lid, "name": loc_map[lid]} for lid in sorted(loc_map.keys())
        ],
        "store": existing_store or {
            "name": "HAVANA",
            "tagline": "Modern Feminine & Contemporary Ao Dai • Est. Da Nang",
            "address": "93–95 Hồ Phi Tích, Hòa Xuân, Đà Nẵng",
            "hours": "08:30 – 21:30 (T2 – CN)",
            "freeship_threshold": 299000,
            "zalo_phone": "0563229549",
        },
        "products": products,
    }

    DATA_OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA_OUT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(DATA_OUT)
    print(f"[OK] Synced {len(products)} products (year >= {MIN_YEAR}, stock > {MIN_STOCK_GT}, {len(loc_map)} branches) -> {DATA_OUT}")


if __name__ == "__main__":
    main()
