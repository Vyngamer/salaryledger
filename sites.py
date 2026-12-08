"""Work sites: is a check-in or check-out inside the site?

A worker's permanent site is in site_workers (set on the manager's "Work sites" screen). A day pass
(day_passes) lets a worker check in at another site of the same employer on one date only. Workers
who have no row in site_workers fall back to their own site / site_lat / site_lng columns and the
SITE_RADIUS_M setting, as before the sites table existed.
"""
import json
import math

import config


def distance_m(lat1, lng1, lat2, lng2):
    r = 6371000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _boundary(site):
    b = site.get("boundary")
    if isinstance(b, str):
        try:
            b = json.loads(b)
        except ValueError:
            b = None
    return b if isinstance(b, list) and len(b) >= 3 else None


def inside_polygon(lat, lng, boundary):
    """Ray casting over [[lat, lng], ...] corners (flat is fine at the size of a work site)."""
    inside = False
    j = len(boundary) - 1
    for i in range(len(boundary)):
        yi, xi = boundary[i]
        yj, xj = boundary[j]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def to_edge_m(lat, lng, site):
    """0 inside the site, else metres to its edge (circle) or nearest corner line (polygon)."""
    b = _boundary(site)
    if b:
        if inside_polygon(lat, lng, b):
            return 0
        k = 111320
        kx = k * math.cos(math.radians(lat))
        pts = [((p[1] - lng) * kx, (p[0] - lat) * k) for p in b]
        best = float("inf")
        for i, (ax, ay) in enumerate(pts):
            bx, by = pts[(i + 1) % len(pts)]
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1)))
            best = min(best, math.hypot(ax + t * dx, ay + t * dy))
        return round(best)
    d = distance_m(lat, lng, site["lat"], site["lng"])
    return max(0, round(d - (site.get("radius_m") or config.SITE_RADIUS_M)))


def site_out(conn, row, today=None):
    """A sites row as the team screens read it, with its permanent workers and current day passes."""
    s = dict(row)
    s["boundary"] = _boundary(s)
    s["workers"] = [r[0] for r in conn.execute(
        "SELECT worker_id FROM site_workers WHERE site_id=? ORDER BY worker_id", (s["id"],))]
    sql, args = "SELECT worker_id, date FROM day_passes WHERE site_id=?", [s["id"]]
    if today:
        sql += " AND date>=?"
        args.append(today)
    s["passes"] = [dict(r) for r in conn.execute(sql + " ORDER BY date, worker_id", args)]
    return s


def worker_site(conn, worker):
    """The worker's permanent site as a dict (id, name, lat, lng, radius_m, shape, boundary, address, lot, area),
    or None when no location is known."""
    row = conn.execute("SELECT s.* FROM site_workers sw JOIN sites s ON s.id=sw.site_id WHERE sw.worker_id=?",
                       (worker["id"],)).fetchone()
    if row is None and worker.get("employer") and worker.get("site"):
        row = conn.execute("SELECT * FROM sites WHERE org=? AND name=? ORDER BY id LIMIT 1",
                           (worker["employer"], worker["site"])).fetchone()
    if row is not None:
        s = dict(row)
        s["boundary"] = _boundary(s)
        return s
    if worker.get("site_lat") is None or worker.get("site_lng") is None:
        return None
    return {"id": None, "name": worker.get("site"), "address": None, "lot": None, "area": None, "lat": worker["site_lat"],
            "lng": worker["site_lng"], "shape": "circle", "radius_m": config.SITE_RADIUS_M, "boundary": None}


def day_pass_site(conn, worker_id, date):
    row = conn.execute("SELECT s.* FROM day_passes p JOIN sites s ON s.id=p.site_id "
                       "WHERE p.worker_id=? AND p.date=?", (worker_id, date)).fetchone()
    if row is None:
        return None
    s = dict(row)
    s["boundary"] = _boundary(s)  # a list, as worker_site gives it (the phone checks it too)
    return s


def check(conn, worker, lat, lng, date):
    """{"result": on_site | not_at_usual_site | unknown_site | no_location, "distance_m", "site", "day_pass"}.
    distance_m is from the permanent site's centre (0 for a polygon you are inside)."""
    if lat is None or lng is None:
        return {"result": "no_location"}
    home = worker_site(conn, worker)
    extra = day_pass_site(conn, worker["id"], date) if date else None
    if home is None and extra is None:
        return {"result": "unknown_site"}
    out = {"result": "not_at_usual_site", "site": (home or extra)["name"], "day_pass": None}
    if home is not None:
        out["distance_m"] = round(distance_m(lat, lng, home["lat"], home["lng"]))
        if to_edge_m(lat, lng, home) == 0:
            out["result"] = "on_site"
            return out
    if extra is not None and to_edge_m(lat, lng, extra) == 0:
        out.update(result="on_site", day_pass=extra["name"], site=extra["name"],
                   distance_m=round(distance_m(lat, lng, extra["lat"], extra["lng"])))
    return out
