// Real maps (OneMap base map from the Singapore Land Authority, drawn with Leaflet, which is stored in
// static/vendor so the app does not depend on another website for it). The map pictures (tiles) need
// internet: when Leaflet is missing, the phone is offline, or the tiles do not load, the caller's
// onFail() puts the drawn map back, so check-in never depends on the map.
//
// OneMap's terms: the OneMap logo and this attribution must stay on every map.
// Docs: https://www.onemap.gov.sg/docs/maps/ (no token is needed for the tiles).
window.SaksiMap = (function () {
  const TILES = "https://www.onemap.gov.sg/maps/tiles/Default/{z}/{x}/{y}.png";
  const ATTR = '<img src="https://www.onemap.gov.sg/web-assets/images/logo/om_logo.png" style="height:20px;width:20px;vertical-align:middle" alt="">&nbsp;'
    + '<a href="https://www.onemap.gov.sg/" target="_blank" rel="noopener noreferrer">OneMap</a>&nbsp;&copy;&nbsp;contributors&nbsp;&#124;&nbsp;'
    + '<a href="https://www.sla.gov.sg/" target="_blank" rel="noopener noreferrer">Singapore Land Authority</a>';
  const LOTS = "https://www.onemap.gov.sg/maps/tiles/LandLot/{z}/{x}/{y}.png"; // land lots, laid over the street map
  const SG = [[1.13, 103.55], [1.50, 104.10]]; // OneMap covers Singapore only
  const COLOR = { in: "#0B6B50", out: "#B3261E", wait: "#7C8884", site: "#2F4BE0" };
  // Tiles failed to load recently: draw the Saksi map straight away for a short while instead of waiting again.
  // Not for the rest of the visit: one slow moment (an in-app browser, weak signal) used to leave every later
  // screen on the drawn picture.
  let failedAt = 0;
  const RETRY_MS = 20000;
  const maps = new Map(); // element id -> Leaflet map, so a repaint removes the old one first

  const usable = () => !!window.L && Date.now() - failedAt > RETRY_MS && navigator.onLine !== false;
  const num = (x) => typeof x === "number" && isFinite(x);
  const hasPoint = (p) => !!p && num(p.lat) && num(p.lng);

  // The site's circle or boundary, and its bounds (worked out here: a circle's own getBounds()
  // needs the map to have a view first).
  function siteShape(site, color) {
    const style = { color, weight: 2, fillColor: color, fillOpacity: 0.12, dashArray: "6 5", interactive: false };
    if (Array.isArray(site.boundary) && site.boundary.length >= 3) {
      return { layer: L.polygon(site.boundary, style), bounds: L.latLngBounds(site.boundary) };
    }
    const r = site.radius_m || 300;
    return { layer: L.circle([site.lat, site.lng], { ...style, radius: r }), bounds: L.latLng(site.lat, site.lng).toBounds(r * 2) };
  }
  const pointBounds = (p) => L.latLngBounds([p, p]);

  function dot(latlng, color) {
    return L.circleMarker(latlng, { radius: 7, color: "#fff", weight: 2.5, fillColor: color, fillOpacity: 1, interactive: false });
  }

  // A new Leaflet map in element `id`, or null when a real map can't be shown.
  function base(id, onFail) {
    const el = document.getElementById(id);
    if (!el || !usable()) return null;
    maps.get(id)?.remove();
    const map = L.map(el, { zoomControl: false, attributionControl: true, maxBounds: SG, maxBoundsViscosity: 1,
      minZoom: 11, maxZoom: 19, tap: false });
    map.attributionControl.setPrefix(false);
    maps.set(id, map);
    let loaded = 0, errors = 0, gaveUp = false;
    const giveUp = () => {
      if (gaveUp || loaded || maps.get(id) !== map) return; // already loading, or replaced by a repaint
      gaveUp = true; failedAt = Date.now();
      map.remove(); maps.delete(id);
      onFail?.();
    };
    L.tileLayer(TILES, { detectRetina: true, maxZoom: 19, minZoom: 11, attribution: ATTR })
      .on("tileload", () => { loaded++; })
      .on("tileerror", () => { if (++errors >= 8) giveUp(); }) // many failures and not one tile: blocked
      .addTo(map);
    setTimeout(giveUp, 12000); // nothing loaded in 12 s: a slow or blocked network
    // The map's box may get its size only after the screen is laid out: without this Leaflet asks for no tiles.
    [0, 250, 1000].forEach((ms) => setTimeout(() => { if (maps.get(id) === map) map.invalidateSize(); }, ms));
    return map;
  }

  // Check-in / check-out screen. state: "checking" | "in" | "out" | "err".
  // site {lat, lng, radius_m, boundary}; me {lat, lng, accuracy} or null.
  function checkin(id, opts) {
    try { return drawCheckin(id, opts); } catch (e) { console.error("[saksi] map", e); drop(id); return null; }
  }
  function drawCheckin(id, { site, me, state, onFail }) {
    const haveSite = hasPoint(site), haveMe = hasPoint(me);
    const map = base(id, onFail);
    if (!map) return null;
    if (!haveSite && !haveMe) { map.fitBounds(SG); return map; } // no site set and no location yet: all of Singapore
    const color = state === "in" ? COLOR.in : state === "out" ? COLOR.out : COLOR.wait;
    const fit = [];
    if (haveSite) {
      const shape = siteShape(site, color);
      shape.layer.addTo(map);
      fit.push(shape.bounds);
    }
    if (haveMe) {
      const p = [me.lat, me.lng];
      if (num(me.accuracy) && me.accuracy > 0) {
        L.circle(p, { radius: Math.min(me.accuracy, 500), color: "#2563EB", weight: 0, fillColor: "#2563EB", fillOpacity: 0.12, interactive: false }).addTo(map);
      }
      if (state === "out" && haveSite) {
        L.polyline([[site.lat, site.lng], p], { color: COLOR.out, weight: 2, dashArray: "5 6", interactive: false }).addTo(map);
      }
      dot(p, "#2563EB").addTo(map);
      fit.push(pointBounds(p));
    }
    const bounds = fit.reduce((a, b) => a.extend(b), L.latLngBounds(fit[0].getSouthWest(), fit[0].getNorthEast()));
    // Padding at the bottom keeps the shape clear of the sheet that overlaps the map's lower edge.
    map.fitBounds(bounds, { paddingTopLeft: [24, 64], paddingBottomRight: [24, 40], maxZoom: 17 });
    return map;
  }

  // Manager's Live screen: the site and a pin for each worker on shift, at the approximate place
  // team.js works out (never a worker's exact position). people: [{lat, lng, initials, label, away}],
  // initials and label already HTML-escaped.
  function live(id, opts) {
    try { return drawLive(id, opts); } catch (e) { console.error("[saksi] map", e); drop(id); return null; }
  }
  function drawLive(id, { site, people, onFail }) {
    const pts = people.filter(hasPoint);
    if (!hasPoint(site) && !pts.length) return null;
    const map = base(id, onFail);
    if (!map) return null;
    let bounds = null;
    const add = (b) => { bounds = bounds ? bounds.extend(b) : L.latLngBounds(b.getSouthWest(), b.getNorthEast()); };
    if (hasPoint(site)) { const shape = siteShape(site, COLOR.in); shape.layer.addTo(map); add(shape.bounds); }
    pts.forEach((w) => {
      const icon = L.divIcon({ className: "sk-pin" + (w.away ? " away" : ""), html: `<b>${w.initials}</b><span>${w.label}</span>`, iconSize: [26, 26], iconAnchor: [13, 13] });
      L.marker([w.lat, w.lng], { icon, interactive: false, keyboard: false }).addTo(map);
      add(pointBounds([w.lat, w.lng]));
    });
    map.fitBounds(bounds, { padding: [36, 36], maxZoom: 17 });
    return map;
  }

  // Manager's Work sites screen: OneMap's street map with its land-lot map laid over it (lot lines and
  // lot numbers, as on OneMap's Land Query), and each site outlined in blue. Pins for workers sent there
  // for the day sit at the site's centre (where they are is not known here). sites: [{id, name, lat, lng,
  // radius_m, boundary, pins: [label]}], name and labels already HTML-escaped.
  // Returns { show(siteId) } to zoom to one site (null: fit them all), or null when there is no map.
  function sites(id, opts) {
    try { return drawSites(id, opts); } catch (e) { console.error("[saksi] map", e); drop(id); return null; }
  }
  function drawSites(id, { sites: list, focus, onFail }) {
    const all = list.filter(hasPoint);
    if (!all.length) return null;
    const map = base(id, onFail);
    if (!map) return null;
    L.tileLayer(LOTS, { detectRetina: true, maxZoom: 19, minZoom: 11, opacity: 0.45 }).addTo(map);
    const each = new Map();
    let every = null;
    all.forEach((s) => {
      const shape = siteShape(s, COLOR.site);
      shape.layer.setStyle({ dashArray: null, weight: 3, fillOpacity: 0.18 });
      shape.layer.addTo(map);
      L.marker([shape.bounds.getNorth(), s.lng], { icon: L.divIcon({ className: "sk-site", html: `<span>${s.name}</span>`, iconSize: [0, 0] }),
        interactive: false, keyboard: false }).addTo(map);
      (s.pins || []).forEach((label, i) => {
        const icon = L.divIcon({ className: "sk-pin day", html: `<b></b><span>${label}</span>`, iconSize: [16, 16], iconAnchor: [8, 8 - i * 22] });
        L.marker([s.lat, s.lng], { icon, interactive: false, keyboard: false }).addTo(map);
      });
      each.set(String(s.id), shape.bounds);
      every = every ? every.extend(shape.bounds) : L.latLngBounds(shape.bounds.getSouthWest(), shape.bounds.getNorthEast());
    });
    const show = (siteId) => {
      const b = (siteId != null && each.get(String(siteId))) || every;
      map.fitBounds(b, { paddingTopLeft: [36, 50], paddingBottomRight: [36, 30], maxZoom: 18 }); // top: room for the name
    };
    show(focus ?? null);
    return { show };
  }

  // Add / edit a work site: the same OneMap street + land-lot map. Tapping the map calls onTap(lat, lng)
  // (the caller moves the centre, or adds a corner); draw(state, how) redraws the circle or boundary.
  // how: "fit" frames the site, "tap" zooms in on a first rough tap, anything else keeps the view.
  // Returns { draw } or null when there is no map.
  function editor(id, opts) {
    try { return makeEditor(id, opts); } catch (e) { console.error("[saksi] map", e); drop(id); return null; }
  }
  function makeEditor(id, { onTap, onFail }) {
    const map = base(id, onFail);
    if (!map) return null;
    L.tileLayer(LOTS, { detectRetina: true, maxZoom: 19, minZoom: 11, opacity: 0.45 }).addTo(map);
    map.setView([1.3521, 103.8198], 11); // all of Singapore until there is a site
    const layer = L.layerGroup().addTo(map);
    map.on("click", (e) => onTap(+e.latlng.lat.toFixed(6), +e.latlng.lng.toFixed(6)));
    const style = { color: COLOR.site, weight: 3, fillColor: COLOR.site, fillOpacity: 0.18, interactive: false };
    function draw({ lat, lng, radius_m, shape, boundary, name }, how) {
      layer.clearLayers();
      const have = num(lat) && num(lng);
      let bounds = null;
      if (shape === "polygon") {
        if (boundary.length >= 3) L.polygon(boundary, style).addTo(layer);
        else if (boundary.length === 2) L.polyline(boundary, style).addTo(layer);
        boundary.forEach((p) => dot(p, COLOR.site).setRadius(5).addTo(layer));
        if (boundary.length) bounds = L.latLngBounds(boundary);
      } else if (have) {
        L.circle([lat, lng], { ...style, radius: radius_m }).addTo(layer);
        dot([lat, lng], COLOR.site).addTo(layer);
        bounds = L.latLng(lat, lng).toBounds(radius_m * 2);
      }
      if (bounds && name) {
        L.marker([bounds.getNorth(), bounds.getCenter().lng], { icon: L.divIcon({ className: "sk-site", html: `<span>${name}</span>`, iconSize: [0, 0] }),
          interactive: false, keyboard: false }).addTo(layer);
      }
      if (!bounds) return;
      if (how === "fit") map.fitBounds(bounds, { paddingTopLeft: [30, 46], paddingBottomRight: [30, 24], maxZoom: 18 });
      else if (how === "tap" && map.getZoom() < 15) map.setView(bounds.getCenter(), 16);
      else if (!map.getBounds().contains(bounds)) map.fitBounds(bounds, { paddingTopLeft: [30, 46], paddingBottomRight: [30, 24], maxZoom: map.getZoom() });
    }
    // "Use my location": move the map to where the manager stands and mark it (a polygon with no corners
    // yet has nothing else to zoom to, so draw() alone did nothing in "Draw boundary").
    const here = L.layerGroup().addTo(map);
    function goTo(lat, lng) {
      here.clearLayers();
      dot([lat, lng], "#1F6FA8").addTo(here);
      map.setView([lat, lng], Math.max(map.getZoom(), 17));
    }
    return { draw, goTo };
  }

  function drop(id) { maps.get(id)?.remove(); maps.delete(id); }

  // Remove any map still drawn (called when the screen changes).
  function clear() { maps.forEach((m) => m.remove()); maps.clear(); }

  return { usable, checkin, live, sites, editor, clear };
})();
