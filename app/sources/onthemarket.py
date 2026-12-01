import json, re
from .. import http
from .base import Source, blank, strip_html, parse_price, slugify

BASE = "https://www.onthemarket.com"

def _listing_url(p):
    """Build a property URL from any of the keys OnTheMarket has used on cards.
    Promoted ads in the result list have no details-url; those are skipped by the caller."""
    for k in ("details-url", "detailsUrl", "details_url", "property-link", "propertyLink", "property-url", "url"):
        v = p.get(k)
        if isinstance(v, str) and v.strip():
            v = v.strip()
            return v if v.startswith("http") else BASE + (v if v.startswith("/") else "/" + v)
    return None


def _state(html_):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html_, re.S)
    if not m: raise RuntimeError("OnTheMarket: __NEXT_DATA__ not found (layout changed?)")
    return json.loads(m.group(1))["props"]["pageProps"]["initialReduxState"]

class OnTheMarket(Source):
    type = "onthemarket"

    def search(self, criteria, poll):
        out, seen = [], set()
        maxp = max(1, min(int(poll.get("max_pages_per_search") or 3), 15))
        for name in criteria["search_locations"]:
            total = None
            for page in range(1, maxp + 1):
                params = {"radius": "3.0", "min-bedrooms": criteria["bedrooms_min"],
                          "min-price": int(criteria["price_min"] * 0.9), "max-price": int(criteria["price_stretch_max"]),
                          "sort-field": "update_date", "page": page}
                try:
                    r = http.get(f"{BASE}/for-sale/property/{slugify(name)}/", params=params)
                except http.Blocked:
                    raise
                except RuntimeError as e:
                    if "HTTP 404" in str(e): break
                    raise
                res = _state(r.text)["results"]
                lst = res.get("list", [])
                if total is None:
                    try: total = int(res.get("totalResults") or 0) or None
                    except Exception: total = None
                got = 0
                for p in lst:
                    got += 1
                    try:
                        rec = self._summary(p)
                    except Exception as e:
                        self.warnings.append(f"skipped a result ({type(e).__name__}: {e})")
                        continue
                    if not rec: continue
                    if rec["source_id"] in seen: continue
                    seen.add(rec["source_id"]); out.append(rec)
                # the page size is 30 (the old "< 25 means the last page" cut some locations short): stop at the reported total or an empty page
                if not lst or (total and page * 30 >= total) or (not total and len(lst) < 20): break
            if total and total > maxp * 30: self.warnings.append(f"{name}: {total} results, read the newest {maxp * 30}")
        return out

    def _summary(self, p):
        if not p or p.get("ad?"):
            return None
        pid = p.get("id")
        href = _listing_url(p)
        if pid is None or not href:
            return None
        l = blank("onthemarket", pid, href)
        loc = p.get("location") or {}
        l.update(title=p.get("property-title", ""), address=p.get("address", ""), lat=loc.get("lat"), lon=loc.get("lon"),
                 price=parse_price(p.get("price")), price_text=" ".join(x for x in [p.get("price-qualifier"), p.get("price")] if x),
                 bedrooms=p.get("bedrooms"), bathrooms=p.get("bathrooms"), property_type=p.get("humanised-property-type", ""),
                 features=p.get("features", []), images=[i["default"] for i in p.get("images", [])[:3]],
                 agent=(p.get("agent") or {}).get("name", ""), status_text=p.get("main-label", "") if p.get("main-label") not in ("Spotlight Property", None) else "")
        for f in p.get("features", []):
            if f.lower().startswith("tenure:"): l["tenure"] = f.split(":", 1)[1].strip().lower()
        return l

    def fetch_detail(self, l):
        r = http.get(l["url"])
        p = _state(r.text)["property"]
        l["description"] = strip_html(p.get("description", "")) or l["description"]
        l["features"] = [f["feature"] for f in p.get("features", [])] or l["features"]
        l["images"] = [i.get("largeUrl") or i.get("url") for i in p.get("images", [])] or l["images"]
        l["floorplans"] = [f.get("largeUrl") or f.get("original") for f in p.get("floorplans", []) if f.get("largeUrl") or f.get("original")]
        l["floorplans"] += [f if isinstance(f, str) else f.get("url") for f in p.get("externalFloorplans", [])]
        loc = p.get("location") or {}
        if loc.get("lat"): l["lat"], l["lon"] = loc["lat"], loc["lon"]
        for k in p.get("keyInfo", []):
            if k.get("title") == "Tenure" and k.get("value"): l["tenure"] = k["value"].lower()
            if k.get("title") == "Council tax" and k.get("value"): l["extra"]["council_tax"] = k["value"]
        l["extra"]["epc"] = (p.get("epc") or {}).get("rating")
        l["extra"]["agent_phone"] = (p.get("agent") or {}).get("telephone")
        if p.get("station"): l["extra"]["otm_stations"] = p["station"]
        l["detail_done"] = True
        return l
