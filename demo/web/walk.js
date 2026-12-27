const elem = (id) => document.getElementById(id);
const canvas = elem("campus");
const ctx = canvas.getContext("2d");
const viewport = { x: 325720, y: 4693440, zoom: 1 };
const labels = new Map([[29634503, "Lamont Library"], [29725638, "Widener Library"], [29633581, "Houghton Library"]]);
const buildingIds = { lamont: 29634503, widener: 29725638, houghton: 29633581 };
const statusLabels = {
  BUILDING_CLOSED: "Library closed", ENTRANCE_UNAVAILABLE: "Entrance access unverified",
  SERVICE_CLOSED: "Poetry Room closed", SERVICE_ACCESS_UNCONFIRMED: "Poetry Room access unconfirmed",
  NO_LEGAL_ROUTE: "No reachable entrance", SCHEDULE_UNAVAILABLE: "Schedule unavailable",
  ENTRANCE_SCOPE_UNCERTAIN: "Check which entrance is restricted",
  GATE_CLOSED: "Gate closed", ALREADY_INSIDE_YARD: "Selected point is inside the Yard",
  NOTICE_STATE_UNAVAILABLE: "Access history unavailable",
  NOTICE_REFRESH_PENDING: "Checking access notices",
  UNKNOWN_ENTRANCE: "Entrance location unverified", UNKNOWN_CONNECTION: "Entrance connection unverified",
  UNKNOWN_START: "Choose a mapped walking path",
  UNVERIFIED_CLOSURE_BOUNDARY: "Closure boundary unverified", GATE_ACCESS_UNCERTAIN: "Check Yard access",
  UNVERIFIED_CROSSWALK_ACCESS: "Crossing access unconfirmed",
  START_IN_RESTRICTED_AREA: "Check local directions", ARRIVAL_AFTER_CLOSE: "Closed at estimated arrival",
  RESTRICTION_DURING_WALK: "Closure during estimated walk",
  AVOIDANCE_UNAVAILABLE: "Sidewalk preference unavailable"
};
let features = [], point = null, result = null, previous = null, active = false;
let request = 0, drag, notice = "", width = 0, height = 0, sourceState;
let sourceCheckOffline = false;
let statusTimer, checkingStatus = false;
let routeCheckTimer, routeCheck, waitingForRouteRecheck = false, rerouteReference = null;
let streetDetour = null;
let plannedEntrance = null;
let preferredYardGate = null;
let jfkViewCenter, riverCoverage, eastRiverFocus, quincyFocus, hksFocus;
let nearbyPermits = [];
let avoidedWalkway = null;
const PERMIT_ADDRESS_DISTANCE_M = 12;
const ROUTE_CONTACT_GRACE_MS = 12000;
const noticeTime = (value) => new Date(value).toLocaleString([], {
  month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "America/New_York"
});

const currentBuilding = () => elem("destination").value;
const currentVisitService = () => currentBuilding() === "lamont"
  ? elem("lamont-visit").value || undefined : undefined;
const yardDestination = () => currentBuilding() === "yard_entry" || currentBuilding().endsWith("_gate");
const scale = () => Math.min(width / 438, height / 375) * viewport.zoom;
const pixel = ([x, y]) => [width / 2 + (x - viewport.x) * scale(), height / 2 - (y - viewport.y) * scale()];
const world = (x, y) => [viewport.x + (x - width / 2) / scale(), viewport.y - (y - height / 2) / scale()];

const doorViews = {
  selected: { label: "On your route", color: "#923f2a" },
  approach: { label: "Your route reaches the approach", color: "#923f2a" },
  reference: { label: "Mapped location · check access and route", color: "#50677b" },
  restricted: { label: "Entrance affected by an access notice", color: "#923f2a" },
  closed: { label: "Library closed", color: "#923f2a" },
  unconfirmed: { label: "Access information unconfirmed", color: "#62675b" },
  steps: { label: "Mapped steps · excluded by your preference", color: "#62675b" },
  unverifiedSteps: { label: "Step-free use unverified", color: "#62675b" },
  identity: { label: "Requires Harvard ID for routing", color: "#62675b" }
};

function entranceLocations() {
  return sourceState?.entrance_options?.[currentBuilding()] ?? [];
}

function doorView(entrance) {
  if (entrance.status === "ENTRANCE_RESTRICTED") return "restricted";
  if (entrance.status === "LIBRARY_CLOSED") return "closed";
  if (sourceCheckOffline || entrance.status === "ACCESS_UNCONFIRMED") return "unconfirmed";
  if (result?.status === "ROUTE" && result.building === currentBuilding() && result.door.node === entrance.node) {
    return result.arrival_scope === "entrance_approach" ? "approach" : "selected";
  }
  if (entrance.mapped_steps && elem("step-free").checked) return "steps";
  if (entrance.step_free_unverified && elem("step-free").checked) return "unverifiedSteps";
  const woodberryApproach = currentVisitService() === "woodberry" && entrance.node === 1735 &&
    sourceState?.woodberry?.policy_confirmed && sourceState.woodberry.schedule === "SCHEDULED_OPEN";
  if (entrance.harvard_id && elem("identity").value !== "harvard_id" && !woodberryApproach) return "identity";
  return "reference";
}

function line(points, color, lineWidth, dash = [], fill = null) {
  if (points.length < 2) return;
  ctx.beginPath();
  const [x, y] = pixel(points[0]);
  ctx.moveTo(x, y);
  for (const p of points.slice(1)) ctx.lineTo(...pixel(p));
  ctx.strokeStyle = color;
  ctx.lineWidth = lineWidth;
  ctx.setLineDash(dash);
  if (fill) { ctx.closePath(); ctx.fillStyle = fill; ctx.fill(); }
  ctx.stroke();
  ctx.setLineDash([]);
}

function marker(p, fill, radius) {
  ctx.beginPath();
  ctx.arc(...pixel(p), radius, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.strokeStyle = "#fffdf6";
  ctx.lineWidth = 2.5;
  ctx.fill();
  ctx.stroke();
}

function drawEntrances() {
  for (const entrance of entranceLocations()) {
    const state = doorView(entrance);
    const selected = state === "selected" || state === "approach";
    const point = selected ? result.route.at(-1) : entrance.point;
    const [x, y] = pixel(point);
    if (!selected) marker(point, doorViews[state].color, 4.5);
    ctx.save();
    if (state === "restricted" || state === "closed") {
      ctx.beginPath();
      ctx.moveTo(x - 2, y - 2); ctx.lineTo(x + 2, y + 2);
      ctx.moveTo(x + 2, y - 2); ctx.lineTo(x - 2, y + 2);
      ctx.strokeStyle = "#fffdf6";
      ctx.lineWidth = 1.4;
      ctx.stroke();
    }
    const role = state === "approach" ? "approach" : "entrance";
    const alert = { restricted: " · restricted", closed: " · closed" }[state] || "";
    const text = `${entrance.map_label} ${role}${alert}`;
    ctx.font = `${selected ? "bold " : ""}11px Georgia`;
    ctx.textAlign = x > width - ctx.measureText(text).width - 28 ? "right" : "left";
    const labelX = x + (ctx.textAlign === "right" ? -8 : 8);
    const labelY = y - (currentBuilding() === "lamont" && entrance.map_label === "Automatic" ? 19 : 5);
    ctx.textBaseline = "bottom";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#fffdf6";
    ctx.lineWidth = 3;
    ctx.strokeText(text, labelX, labelY);
    ctx.fillStyle = doorViews[state].color;
    ctx.fillText(text, labelX, labelY);
    ctx.restore();
  }
}

function draw() {
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#edf0e1";
  ctx.fillRect(0, 0, width, height);
  for (const [, type, points] of features) {
    if (type === "green") line(points, "#bfccab", .8, [], "#dce5c9");
  }
  for (const [, type, points] of features) {
    if (type === "building" || type === "green") continue;
    if (type === "boundary") {
      line(points, "#7a816b", .9, [2, 3]);
      continue;
    }
    if (type === "campus_approach") {
      line(points, "#9aab95", 1.35);
      continue;
    }
    const foot = ["footway", "steps", "pedestrian", "path"].includes(type);
    line(points, foot ? (type === "steps" ? "#9c8f73" : "#b4bfa9") : "#fffcf1",
      foot ? 1.2 : 5, type === "steps" ? [2, 2] : []);
  }
  for (const [id, type, points, name, center] of features) {
    if (type !== "building") continue;
    const selected = id === buildingIds[currentBuilding()];
    line(points, selected ? "#c2846e" : "#d1c6ac", .8, [], selected ? "#ead0bd" : "#e5dcc7");
  }
  for (const [id, type, , , center] of features) {
    if (type === "building" && center && labels.has(id)) {
      const [x, y] = pixel(center);
      const selected = id === buildingIds[currentBuilding()];
      ctx.font = selected ? "bold 13px Georgia" : "12px Georgia";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.strokeStyle = "#fffdf6";
      ctx.lineWidth = 2.5;
      ctx.strokeText(labels.get(id), x, y-3);
      ctx.fillStyle = "#414a3d";
      ctx.fillText(labels.get(id), x, y-3);
    }
  }
  for (const area of sourceState?.candidate_areas || []) {
    line(area.coordinates, "#9c452e", 1.75, [4, 3], "#bd624944");
  }
  if (sourceState?.plaza_construction) {
    line(sourceState.plaza_construction.outline, "#9a691e", 1.65, [3, 3]);
  }
  if (riverCoverage) {
    line(riverCoverage.coordinates, "#fffdf6", 5);
    line(riverCoverage.coordinates, "#556a80", 3, [3, 4]);
  }
  for (const restriction of sourceState?.restriction_lines || []) {
    line(restriction.coordinates, "#fffdf6", 6);
    line(restriction.coordinates, "#a54834", 3.8, [5, 3]);
  }
  const hksAccess = sourceState?.hks_access;
  if (currentBuilding() === "hks_wexner_courtyard" && hksAccess?.assessment === "PUBLISHED_RESTRICTION") {
    for (const closure of hksAccess.restrictions) {
      marker(closure.point, "#923f2a", 5);
      const [x, y] = pixel(closure.point);
      ctx.font = "bold 11px Georgia";
      ctx.textAlign = "left";
      ctx.strokeStyle = "#fffdf6";
      ctx.lineWidth = 2.5;
      const title = `${closure.label} · published closure`;
      ctx.strokeText(title, x + 7, y - 6);
      ctx.fillStyle = "#923f2a";
      ctx.fillText(title, x + 7, y - 6);
    }
  }
  const avoidedScope = sourceState?.walkway_choices?.[avoidedWalkway];
  if (avoidedScope) {
    for (const segment of avoidedScope.segments) line(segment, "#aa6b22", 3, [3, 4]);
  }
  if (yardDestination() && sourceState?.yard_access) {
    const selected = currentBuilding() === "yard_entry"
      ? {"Morgan Gate": "Widener", "Solomon Gate": "Solomon", "Wadsworth Gate": "Wadsworth",
         "Johnston Gate": "Johnston"}[result?.gate_selection?.gate]
      : ({"morgan_gate": "Widener", "wadsworth_gate": "Wadsworth", "johnston_gate": "Johnston"}[currentBuilding()] ?? "Solomon");
    for (const gate of sourceState.yard_access.entry_markers || []) {
      marker(gate.xy, gate.name === selected ? "#a25f2c" : "#596a7c", 4.5);
      const [x, y] = pixel(gate.xy);
      const label = (gate.name === "Widener" ? "Morgan" : gate.name) + " Gate";
      ctx.font = "11px Georgia";
      ctx.textAlign = "left";
      ctx.strokeStyle = "#fffdf6";
      ctx.lineWidth = 2.5;
      ctx.strokeText(label, x+7, y-6);
      ctx.fillStyle = "#414a3d";
      ctx.fillText(label, x+7, y-6);
    }
    for (const restriction of sourceState.yard_access.entry_restrictions || []) {
      marker(restriction.xy, "#a54834", 4.5);
      const [x, y] = pixel(restriction.xy);
      ctx.font = "bold 11px Georgia";
      ctx.textAlign = "left";
      ctx.strokeStyle = "#fffdf6";
      ctx.lineWidth = 2.5;
      ctx.strokeText(`${restriction.name} · entry restricted`, x+7, y+13);
      ctx.fillStyle = "#923f2a";
      ctx.fillText(`${restriction.name} · entry restricted`, x+7, y+13);
    }
  }
  if (previous?.length) line(previous, "#78867a", 2.5, [5, 5]);
  if (result?.route?.length) {
    line(result.route, "#fffdf6", 8);
    line(result.route, "#00705d", 4.8);
    marker(result.route.at(-1), result.hks_access ? "#00705d" : "#923f2a", 7);
  }
  for (const permit of nearbyPermits) marker(permit.xy, "#aa6b22", permit.near_unmapped_pin ? 10 : 5);
  if (result?.entrance_reference?.point && !entranceLocations().length) {
    marker(result.entrance_reference.point, "#923f2a", 6);
  }
  drawEntrances();
  if (point) marker(result?.start || point, "#206bbc", 7);
  elem("scale").textContent = "50 m";
  elem("scale").style.borderBottom = "2px solid #405449";
  elem("scale").style.width = `${50 * scale()}px`;
}

function resize() {
  const rect = canvas.getBoundingClientRect();
  width = rect.width;
  height = rect.height;
  canvas.width = width * devicePixelRatio;
  canvas.height = height * devicePixelRatio;
  ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
  draw();
}
function zoom(factor) {
  viewport.zoom = Math.min(5, Math.max(.55, viewport.zoom * factor));
  draw();
}
new ResizeObserver(resize).observe(canvas);

canvas.addEventListener("pointerdown", (ev) => {
  drag = { x: ev.clientX, y: ev.clientY, startX: viewport.x, startY: viewport.y };
  canvas.setPointerCapture(ev.pointerId);
});
canvas.addEventListener("pointermove", (ev) => {
  if (!drag) return;
  const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
  if (Math.hypot(dx, dy) < 4) return;
  drag.moved = true;
  viewport.x = drag.startX - dx / scale();
  viewport.y = drag.startY + dy / scale();
  draw();
});
canvas.addEventListener("pointerup", (ev) => {
  if (!drag) return;
  if (!drag.moved) {
    const bounds = canvas.getBoundingClientRect();
    point = world(ev.clientX - bounds.left, ev.clientY - bounds.top);
    previous = null;
    result = null;
    elem("navigate").disabled = false;
    if (active) plan(false);
    else showStatus("Position selected", "Start directions to check the route to your chosen door.");
  }
  drag = null;
  draw();
});
canvas.addEventListener("pointercancel", () => { drag = null; });
canvas.addEventListener("wheel", (ev) => { ev.preventDefault(); zoom(ev.deltaY < 0 ? 1.15 : 1 / 1.15); }, { passive: false });
canvas.addEventListener("keydown", (ev) => {
  if (ev.key === "+" || ev.key === "=") zoom(1.2);
  if (ev.key === "-") zoom(1/1.2);
  if (ev.key === "Enter") {
    point = [viewport.x, viewport.y];
    elem("navigate").disabled = false;
    result = null;
    if (active) plan(false);
    else showStatus("Position selected", "Start directions to check your route.");
  }
  if (ev.key.startsWith("Arrow")) {
    ev.preventDefault();
    if (ev.key === "ArrowLeft") viewport.x -= 20 / scale();
    if (ev.key === "ArrowRight") viewport.x += 20 / scale();
    if (ev.key === "ArrowDown") viewport.y -= 20 / scale();
    if (ev.key === "ArrowUp") viewport.y += 20 / scale();
  }
  draw();
});
elem("zoom-in").onclick = () => zoom(1.25);
elem("zoom-out").onclick = () => zoom(.8);
elem("jfk-map").onclick = () => {
  if (!jfkViewCenter) return;
  [viewport.x, viewport.y] = jfkViewCenter;
  viewport.zoom = 1;
  elem("map-area").textContent = "JFK RIVERFRONT";
  draw();
};
elem("river-coverage-map").onclick = () => {
  const coords = eastRiverFocus ?? riverCoverage?.coordinates;
  if (!coords) return;
  focusRoute(coords, 85);
  if (eastRiverFocus) [viewport.x, viewport.y] = coords[Math.floor(coords.length / 2)];
  elem("map-area").textContent = "MEMORIAL DRIVE";
  draw();
};
elem("quincy-map").onclick = () => {
  if (!quincyFocus) return;
  focusRoute(quincyFocus, 120);
  elem("map-area").textContent = "QUINCY STREET";
  draw();
};
elem("hks-map").onclick = () => {
  if (!hksFocus) return;
  focusRoute(hksFocus, 62);
  elem("map-area").textContent = "HARVARD KENNEDY SCHOOL";
  draw();
};
function focusRoute(route, padding = 32) {
  const xs = route.map(point => point[0]), ys = route.map(point => point[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const units = Math.min(width / (maxX - minX + padding), height / (maxY - minY + padding));
  viewport.x = (minX + maxX) / 2;
  viewport.y = (minY + maxY) / 2;
  viewport.zoom = Math.min(5, units / Math.min(width / 438, height / 375));
}
elem("fit").onclick = () => {
  if (result?.hks_street_join && hksFocus) focusRoute([...result.route, ...hksFocus], 62);
  else if (result?.route?.length > 1) focusRoute(result.route, result.jfk_approach ? 86 : 32);
  else Object.assign(viewport, { x: 325720, y: 4693440, zoom: 1 });
  elem("map-area").textContent = result?.hks_access ? "HARVARD KENNEDY SCHOOL"
    : result?.quincy_approach ? "QUINCY TO HARVARD"
    : result?.church_approach ? "CHURCH TO HARVARD"
    : result?.jfk_approach ? "JFK TO HARVARD" : "HARVARD YARD";
  draw();
};

function showStatus(title, message) {
  const strong = document.createElement("strong");
  strong.textContent = title;
  const p = document.createElement("p");
  p.textContent = message;
  elem("route-summary").replaceChildren(strong, p);
  showPlazaConstruction();
}

function showPlazaConstruction() {
  const plaza = sourceState?.plaza_construction;
  const relation = result?.plaza_context;
  elem("plaza-construction").hidden = !plaza || !relation;
  if (!plaza || !relation) return;
  elem("plaza-source").href = plaza.source;
  const weekFormat = new Intl.DateTimeFormat([], {month: "short", day: "numeric", timeZone: "UTC"});
  elem("plaza-work-week").textContent = plaza.state === "WORK_LISTED" && !sourceCheckOffline
    ? `Published work for the week of ${weekFormat.format(new Date(plaza.week_of))} · ${plaza.activities.join(", ")}. Checked ${noticeTime(plaza.checked_at)} Eastern.`
    : "Current work dates unconfirmed.";
  elem("plaza-route-note").textContent = relation === "ROUTE_NEAR_MAPPED_WORKSITE" && result.mapped_plaza_distance_m > 0.001
    ? "This route stays outside the mapped fence. Follow posted walking signs."
    : "The dashed outline is a mapped fence reference. Follow current walking signs.";
}
function showRouteNotices(events) {
  const names = { "widener:door:main": "Widener north entrance",
                  "widener:door:mass_ave": "Widener Massachusetts Avenue entrance",
                  "lamont:door:automatic": "Lamont Quincy Street automatic door",
                  "lamont:door:standard": "Lamont Quincy Street standard door",
                  "lamont:sidewalk": "Lamont Quincy Street approach",
                  "crosswalks:crosswalk": "Brattle Street crosswalks",
                  "morgan_gate:gate": "Morgan Gate", "morgan_gate:sidewalk": "Walkway at Morgan Gate",
                  "solomon_gate:gate": "Solomon Gate", "solomon_gate:sidewalk": "Walkway at Solomon Gate",
                  "wadsworth_gate:gate": "Wadsworth Gate", "wadsworth_gate:sidewalk": "Walkway at Wadsworth Gate",
                  "johnston_gate:gate": "Johnston Gate", "johnston_gate:sidewalk": "Walkway at Johnston Gate" };
  for (const item of events) {
    const p = document.createElement("p"), a = document.createElement("a");
    a.href = item.source; a.target = "_blank"; a.rel = "noopener";
    const subject = names[item.key] ?? (item.scope === "reviewed_footway" ? item.target : null);
    a.textContent = [subject, item.reason].filter(Boolean).join(" · ") || "Official access notice";
    p.append(a);
    if (item.phase === "schedule_review") {
      p.append(" · Published schedule changed · crossing access unconfirmed");
    } else if (item.window_note) {
      p.append(" · " + item.window_note);
    } else {
      if (item.start) p.append(" · from " + noticeTime(item.start) + " Eastern");
      if (item.end) p.append(" · until " + noticeTime(item.end) + " Eastern");
    }
    if (item.phase === "stale_pending_release") p.append(" · Reopening pending a source check");
    if (item.provenance === "historical_replay") p.append(" · Historical schedule replay");
    if (item.provenance === "controlled_trial") p.append(" · Controlled test event");
    elem("route-summary").append(p);
  }
}
function nativeRouteArcs(route) {
  return new Set(route.native_arc_ids ?? (route.network_source ? [] : route.arc_ids ?? []));
}
function affectedCrossingNotices(doc, originalArcs) {
  return (doc.source_status?.restriction_lines ?? [])
    .filter(line => (line.native_arc_ids ?? []).some(arc => originalArcs.has(arc)))
    .flatMap(line => line.notices ?? []);
}
function currentStreetDetourNotices(doc, old, modified) {
  const originalArcs = modified ? nativeRouteArcs(old) : streetDetour?.originalArcs;
  if (!originalArcs?.size) return [];
  const noticeId = item => JSON.stringify([item.source, item.key]);
  const matchesDetour = item => modified || streetDetour.noticeIds.has(noticeId(item));
  const activeNotices = affectedCrossingNotices(doc, originalArcs).filter(matchesDetour);
  const matching = [...activeNotices, ...(doc.planned_avoidance ?? []).filter(matchesDetour)];
  // Keep the displaced geometry through a scheduled-to-active update that leaves the detour in place.
  streetDetour = matching.length ? {originalArcs, noticeIds: new Set(matching.map(noticeId))} : null;
  return activeNotices;
}
function routeChangeNotices(doc, old) {
  const usedGates = new Set((old.gate_names ?? []).map(gate => (
    { "Morgan Gate": "morgan_gate", "Solomon Gate": "solomon_gate", "Wadsworth Gate": "wadsworth_gate",
      "Johnston Gate": "johnston_gate" }
  )[gate]));
  const gateNotices = [...(doc.source_status?.events ?? []), ...(doc.source_status?.pending_gates ?? [])]
    .filter(item => usedGates.has(item.target) && ["gate", "sidewalk"].includes(item.scope));
  const accessNotices = (doc.events ?? []).filter(item => item.target === doc.building ||
    item.target === "theatre" || item.scope === "yard_entry");
  return [...accessNotices, ...gateNotices];
}
function showRegionalAdvisory(advisory) {
  elem("eliot-advisory").hidden = !advisory;
  if (!advisory) return;
  const published = advisory.status === "PUBLISHED_CLOSURE";
  elem("eliot-advisory").dataset.status = advisory.status;
  elem("eliot-status").textContent = {
    PUBLISHED_CLOSURE: "MassDOT reports the north sidewalk and Cambridge-side pedestrian tunnel closed for the DCR Memorial Drive Greenway project.",
    STALE: "The most recent MassDOT advisory is out of date. Check the agency notice for current access.",
    UNAVAILABLE: "The MassDOT source could not be reached. Current access is unknown.",
    CONNECTION_LOST: "The navigation service could not refresh this advisory. Current access is unknown.",
    REVIEW_REQUIRED: "The MassDOT source has changed and its current travel impacts need review.",
    TIMING_UNCERTAIN: "The published end month cannot confirm current access. Check the latest agency notice.",
    CHECKING: "Checking the MassDOT travel advisory."
  }[advisory.status];
  const month = advisory.end_month && new Date(`${advisory.end_month}-02T12:00:00Z`).toLocaleDateString("en-US", {month: "long", year: "numeric", timeZone: "UTC"});
  const timeText = [];
  if (month) timeText.push(`Agency end estimate · ${month}.`);
  if (advisory.checked_at) timeText.push(`Checked ${noticeTime(advisory.checked_at)} ET.`);
  if (!published && advisory.last_verified_at) timeText.push(`Last readable ${noticeTime(advisory.last_verified_at)} ET.`);
  elem("eliot-timing").textContent = timeText.join(" ");
  elem("eliot-source").href = advisory.source;
  elem("eliot-detour").href = advisory.official_detour;
  elem("eliot-guidance").textContent = published
    ? "The official map marks the pedestrian detour in green. Follow local signs. Eliot Bridge is outside campus routing coverage."
    : "Outside campus routing coverage. Check the latest MassDOT notice and follow local signs.";

  const map = elem("eliot-map"), pen = map.getContext("2d");
  const project = ([lon, lat]) => [125 + (lon + 71.1336357) * 218000, 258 - (lat - 42.3713584) * 295000];
  pen.clearRect(0, 0, map.width, map.height);
  pen.font = "23px Georgia";
  pen.fillStyle = "#4c6863";
  pen.fillText("Charles River", 81, 116);
  pen.font = "600 20px Trebuchet MS";
  pen.fillText("Boston", 429, 34);
  pen.fillText("Cambridge", 33, 283);
  pen.fillText("↑ N", 21, 35);
  const styles = {
    south_sidewalk_context: ["#617b71", []],
    north_sidewalk: [published ? "#923f2a" : "#617b71", published ? [] : [6, 6]],
    tunnel_core_candidate: ["#845d88", [6, 6]]
  };
  for (const feature of advisory.map_features) {
    const [color, dash] = styles[feature.kind];
    const [start, ...points] = feature.lonlat.map(project);
    pen.beginPath();
    pen.moveTo(...start);
    for (const point of points) pen.lineTo(...point);
    pen.lineWidth = 8;
    pen.strokeStyle = color;
    pen.setLineDash(dash);
    pen.stroke();
  }
  pen.setLineDash([]);
}

function showHouseAdvisory(advisory) {
  const panel = elem("eliot-house-advisory");
  panel.hidden = !advisory;
  if (!advisory) return;
  panel.dataset.status = advisory.status;
  elem("eliot-house-status").textContent = {
    PUBLISHER_GUIDANCE: "For the Eliot House renovation, Harvard's notice directs people from the north sidewalk of Memorial Drive to the river-side sidewalk. Verify current access and follow signs. This detour is outside routing coverage.",
    STALE: "This source check is out of date. Verify current access on the Harvard notice or at the site.",
    UNAVAILABLE: "The Harvard source could not be checked. Current access is unknown.",
    CONNECTION_LOST: "The navigation service could not refresh the Harvard notice. Current access is unknown.",
    REVIEW_REQUIRED: "The Harvard notice needs review before its guidance can be shown.",
    CHECKING: "Checking the Harvard construction notice."
  }[advisory.status];
  const timing = [];
  if (advisory.published_on) timing.push("Notice published June 4, 2025.");
  if (advisory.checked_at) timing.push(`Source checked ${noticeTime(advisory.checked_at)} ET.`);
  elem("eliot-house-timing").textContent = timing.join(" ");
  elem("eliot-house-source").href = advisory.source;
  elem("eliot-house-diagram").href = advisory.official_diagram;
}

function showSources(state) {
  if (state !== sourceState) sourceCheckOffline = false;
  sourceState = state;
  elem("lamont-purpose").hidden = currentBuilding() !== "lamont" || (!state.woodberry && !currentVisitService());
  showPlazaConstruction();
  showEntranceOptions();
  showRegionalAdvisory(state.regional_advisory);
  showHouseAdvisory(state.eliot_house_advisory);
  showSidewalkPermits(state.sidewalk_permits);
  showWalkwayPreference(state);
  const room = currentVisitService() === "woodberry" ? state.woodberry : null;
  const schedule = room?.schedule ?? state.schedule[currentBuilding()];
  const calendarTarget = room ? "the Poetry Room" : "this library";
  elem("schedule-status").textContent = {
    SCHEDULED_OPEN: `Calendar lists ${calendarTarget} as open.`,
    SCHEDULED_CLOSED: `Calendar lists ${calendarTarget} as closed.`,
    UNKNOWN: room ? "The Poetry Room hours are unconfirmed for this date." : "Current library schedule unknown."
  }[schedule] || "Library calendars apply to building destinations.";
  if (!room && schedule === "SCHEDULED_CLOSED" && state.calendar_next_open_at?.[currentBuilding()]) {
    elem("schedule-status").append(` Next posted opening ${noticeTime(state.calendar_next_open_at[currentBuilding()])} Eastern.`);
  }
  if (state.notice_state_unavailable) {
    elem("schedule-status").textContent = "Saved access notices could not be checked.";
  } else if (state.route_checked_while_pending || (state.notice_refresh_pending &&
             state.revision === result?.source_status?.revision && result.source_status.route_checked_while_pending)) {
    elem("schedule-status").textContent = "Route checked while the Brattle crosswalk notice is still loading.";
  } else if (state.notice_refresh_pending) {
    if (state.calendar_closure_preview && schedule === "SCHEDULED_CLOSED") {
      elem("schedule-status").append(" Other access checks are still running.");
    } else {
      elem("schedule-status").textContent = "Waiting for current access notices.";
    }
  }
  if (state.publisher_archive_warning) {
    elem("schedule-status").append(" A publisher response could not be retained for audit.");
  }
  const gateStatus = elem("gate-status");
  const yard = state.yard_access;
  const dexter = yard?.entry_restrictions?.find(restriction => restriction.id === "dexter_gate");
  elem("dexter-entry").hidden = !dexter;
  if (dexter) elem("dexter-status").textContent =
    `Dexter Gate is outside the posted winter entry list through ${noticeTime(dexter.end)} Eastern.`;
  gateStatus.hidden = !yard;
  gateStatus.replaceChildren();
  if (yard) {
    const link = document.createElement("a");
    link.href = yard.source;
    link.textContent = "Posted Yard entry";
    link.target = "_blank";
    link.rel = "noopener";
    const publicLink = document.createElement("a");
    publicLink.href = yard.public_source;
    publicLink.textContent = "Public Yard access notice";
    publicLink.target = "_blank";
    publicLink.rel = "noopener";
    const mapped = yard.mapped_connections?.length
      ? ` Mapped crossings · ${yard.mapped_connections.join(", ")}.` : "";
    const gateSource = yard.gate_source_check;
    const gates = gateSource?.status === "REVIEW_REQUIRED" ? "" : ` · ${yard.entry_gates.join(", ")}`;
    gateStatus.append(link, gates, `. Reviewed ${yard.reviewed_date}. `, publicLink, ".", mapped);
    if (gateSource?.status === "PUBLISHED_GATES_MATCH") {
      gateStatus.append(` The current Harvard gate bulletin matched at ${noticeTime(gateSource.observed_at)} Eastern.`);
    } else if (gateSource?.status === "REVIEW_REQUIRED") {
      gateStatus.append(" The current Harvard gate bulletin needs review before Yard entry can be routed.");
    }
    const visit = yard.public_source_check;
    if (visit?.status === "PUBLISHED_DATES_MATCH") {
      gateStatus.append(` Harvard Visit dates matched at ${noticeTime(visit.observed_at)} Eastern.`);
    } else if (visit?.status === "REVIEW_REQUIRED") {
      gateStatus.append(" The latest readable Harvard Visit notice needs review before public Yard entry can be routed.");
    }
  }
  const sourceEntries = state.sources.map((row) => {
    const li = document.createElement("li"), a = document.createElement("a");
    a.href = row.url;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = {
      D01: "Library hours", E05: "Yard access", E06: "City crosswalk work", E08: "Harvard event notice",
      V01: "Harvard Visit public entry dates",
      E01: "Harvard police notice", "operator-copy": "Official notice supplied locally",
      DPW_INDEX: "Cambridge public works updates", TRANSPORT_INDEX: "Cambridge transport updates",
      HUPD_INDEX: "Harvard police updates", LIBRARY_INDEX: "Harvard Library announcements"
    }[row.id] || row.title || "Discovered official notice";
    const access = {FETCHED: "checked", UNAVAILABLE: "unavailable",
      "OPERATOR_COPY": "observed", UNRESOLVED_UPDATE: "update needs review",
      PARTIAL_UPDATE: "new notices checked; earlier restrictions retained",
      CROSSWALK_REVIEW_REQUIRED: "crossing schedule changed; current crossing status unconfirmed",
      RECOVERED_NOTICE: "saved observation", OUTDATED_ATTEMPT: "older response ignored"}[row.status];
    li.append(a, ` · ${access} ${new Date(row.checked_at).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"})}`);
    if (row.crosswalk_schedule_review && row.status !== "CROSSWALK_REVIEW_REQUIRED") {
      li.append(" · A dated crossing schedule needs review.");
    }
    const history = row.id === "E01" && currentBuilding() === "lamont" ? state.lamont_access_history : null;
    if (history) li.append(` · Historical report. Lamont reopened ${noticeTime(history.reopened_at)} Eastern.`);
    if (row.id === "E08" && state.celebration_history) {
      li.append(` · Historical event · ${state.celebration_history.event_date}.`);
    }
    return li;
  });
  if (state.sidewalk_permits) {
    const li = document.createElement("li"), a = document.createElement("a");
    a.href = state.sidewalk_permits.source;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = "Cambridge sidewalk permits";
    const check = state.sidewalk_permits.checked_at;
    const observed = {FETCHED: "checked", UNAVAILABLE: "unavailable", STALE: "out of date"};
    li.append(a, ` · ${observed[state.sidewalk_permits.status] || "checking"}${check ? ` ${noticeTime(check)}` : ""}`);
    sourceEntries.push(li);
  }
  if (state.weekly_minutes) {
    const report = state.weekly_minutes;
    const li = document.createElement("li"), link = document.createElement("a");
    link.href = report.report_url || report.source;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = "Cambridge construction minutes";
    li.append(link);
    if (report.status === "PARSED") {
      const date = new Date(`${report.meeting_date}T12:00:00Z`).toLocaleDateString([], {timeZone:"UTC"});
      li.append(` · ${date}${report.archived ? " · archived report" : " · review required"}.`);
      if (report.no_public_row_work?.length) li.append(" Harvard reported no public right-of-way work for that meeting.");
      if (report.pedestrian_candidate_count) li.append(` ${report.pedestrian_candidate_count} pedestrian notices need review.`);
    } else {
      const status = {CHECKING: "checking", UNAVAILABLE: "unavailable", REVIEW_REQUIRED: "PDF needs review"};
      li.append(` · ${status[report.status] || "status unknown"}.`);
    }
    if (report.checked_at) li.append(` Checked ${noticeTime(report.checked_at)} Eastern.`);
    sourceEntries.push(li);
  }
  elem("sources").replaceChildren(...sourceEntries);
}

function routeSidewalkArcs() {
  return new Set(result?.native_arc_ids ?? (result?.network_source ? [] : result?.arc_ids ?? []));
}

function permitMatchesWalkway(permit, choice) {
  return permit.id === choice.permit_id && permit.walkway_scope === choice.id && permit.lane_recorded !== "Yes";
}

function showWalkwayPreference(state) {
  const choices = state?.walkway_choices ?? {};
  const selected = choices[avoidedWalkway];
  const streetArcs = routeSidewalkArcs();
  const offered = selected ? [] : Object.values(choices).filter(choice => choice.native_arc_ids.some(id => streetArcs.has(id)) &&
    state.sidewalk_permits?.permits.some(permit => permitMatchesWalkway(permit, choice)));
  const pick = elem("walkway-scope");
  const options = [...pick.options].map(option => option.value);
  if (JSON.stringify(options) !== JSON.stringify(offered.map(choice => choice.id))) {
    pick.replaceChildren(...offered.map(choice => new Option(choice.label, choice.id)));
  }
  pick.hidden = offered.length < 2;
  elem("walkway-option").hidden = !selected && offered.length === 0;
  elem("walkway-preference").textContent = selected ? `Your route preference avoids the ${selected.label}.`
    : offered.length === 1 ? `A city permit covers the ${offered[0].label}. You can request an alternative.`
    : "You can request an alternative to a sidewalk covered by a city permit.";
  elem("toggle-walkway").textContent = selected ? "Stop avoiding this sidewalk" : "Avoid this sidewalk";
}

elem("toggle-walkway").addEventListener("click", () => {
  avoidedWalkway = avoidedWalkway ? null : elem("walkway-scope").value || null;
  showWalkwayPreference(sourceState);
  if (active && point) plan(true);
});

function showSidewalkPermits(view) {
  const walk = result?.status === "ROUTE" ? result.route : [];
  const unmappedPin = result?.status === "UNKNOWN_START" ? point : null;
  function nearWalk([x, y]) {
    let start = walk[0];
    for (const end of walk.slice(1)) {
      const dx = end[0] - start[0], dy = end[1] - start[1];
      const lengthSquared = dx * dx + dy * dy;
      const fraction = lengthSquared ? Math.min(1, Math.max(0, ((x - start[0]) * dx + (y - start[1]) * dy) / lengthSquared)) : 0;
      if (Math.hypot(x - start[0] - fraction * dx, y - start[1] - fraction * dy) <= PERMIT_ADDRESS_DISTANCE_M) return true;
      start = end;
    }
    return false;
  }
  const streetArcs = routeSidewalkArcs();
  const walkwayChoices = sourceState?.walkway_choices ?? {};
  const hasStreetArcIdentity = Array.isArray(result?.native_arc_ids) ||
    (!result?.network_source && Array.isArray(result?.arc_ids));
  const matches = (view?.permits ?? []).flatMap(permit => {
    if (unmappedPin) {
      const [x, y] = permit.xy;
      return Math.hypot(x - unmappedPin[0], y - unmappedPin[1]) <= PERMIT_ADDRESS_DISTANCE_M
        ? [{...permit, near_unmapped_pin: true}] : [];
    }
    const scope = walkwayChoices[permit.walkway_scope];
    if (scope && hasStreetArcIdentity) {
      return scope.native_arc_ids.some(id => streetArcs.has(id)) ? [{...permit, matched_walkway: scope.label}] : [];
    }
    return nearWalk(permit.xy) ? [permit] : [];
  });
  if (JSON.stringify(nearbyPermits) === JSON.stringify(matches)) return;
  nearbyPermits = matches;
  elem("sidewalk-permit-alert").hidden = matches.length === 0;
  elem("sidewalk-permit-title").textContent = unmappedPin
    ? "City work permits near your pin" : "City work permits near this walk";
  const dates = new Intl.DateTimeFormat(undefined, {month: "short", day: "numeric", year: "numeric", timeZone: "UTC"});
  elem("sidewalk-permit-addresses").replaceChildren(...matches.map(permit => {
    const li = document.createElement("li"), a = document.createElement("a");
    a.href = view.source;
    a.target = "_blank";
    a.rel = "noopener";
    a.textContent = permit.address;
    const activity = permit.kind === "Daily Closure" ? "daily closure permit" : "closure permit";
    li.append(a, ` · ${activity}, valid through ${dates.format(new Date(permit.end_date))}.`);
    if (permit.matched_walkway) li.append(` Your route uses the reviewed ${permit.matched_walkway}.`);
    if (permit.matched_walkway && permit.work_reason) li.append(` Work listed: ${permit.work_reason}.`);
    if (permit.standard_daily_hours) {
      const hours = document.createElement("a");
      hours.href = view.daily_rule;
      hours.target = "_blank";
      hours.rel = "noopener";
      hours.textContent = "standard hours";
      li.append(permit.within_standard_hours ? " Within " : " Outside ", hours, " (weekdays, 7 AM–6 PM). ");
    }
    if (permit.lane_recorded === "Yes") li.append(" Permit records a pedestrian lane.");
    const scope = walkwayChoices[permit.walkway_scope];
    if (permit.matched_walkway && scope?.project_source) {
      const project = document.createElement("a");
      project.href = scope.project_source;
      project.target = "_blank";
      project.rel = "noopener";
      project.textContent = "Harvard’s separate Memorial Drive detour notice";
      li.append(` Permit scope: ${scope.label}. `, project, ".");
    }
    return li;
  }));
  draw();
}
function showEntranceOptions() {
  const locations = entranceLocations();
  elem("entrance-options").hidden = !locations.length;
  elem("entrance-list").replaceChildren(...locations.map(entrance => {
    const state = doorView(entrance);
    const row = document.createElement("li");
    row.dataset.state = state;
    const source = document.createElement("a");
    source.href = entrance.source;
    source.target = "_blank";
    source.rel = "noopener";
    source.textContent = entrance.label;
    const detail = document.createElement("span");
    detail.textContent = doorViews[state].label;
    if (sourceCheckOffline && (state === "closed" || state === "restricted")) detail.append(" · last check");
    if (!sourceCheckOffline && entrance.upcoming && state !== "closed" && state !== "restricted") {
      detail.append(` · restriction from ${noticeTime(entrance.upcoming.start)} Eastern`);
    }
    row.append(source, detail);
    return row;
  }));
}

function showArrival(route) {
  showEntranceOptions();
  const box = elem("arrival");
  box.hidden = true;
  box.replaceChildren();
  const entrance = route?.door || route?.entrance_reference;
  if (!entrance) return;
  const heading = document.createElement("strong");
  heading.textContent = route.door ? entrance.label : `Entrance reference · ${entrance.label}`;
  const help = document.createElement("p");
  const tail = route.route?.slice(-2) || [];
  if (tail.length === 2) {
    const angle = (Math.atan2(tail[1][0] - tail[0][0], tail[1][1] - tail[0][1]) * 180 / Math.PI + 360) % 360;
    const compass = ["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest"];
    const access = route.stairs_on_route || route.yard_connector?.stairs_required ? "Mapped steps on route."
      : route.step_free_unverified ? "Step-free access on this approach remains unverified."
      : route.jfk_approach?.east_river ? "Step-free access on the eastern approach remains unverified." : "No mapped steps on route.";
    help.textContent = `Final approach heads ${compass[Math.round(angle / 45) % 8]}. ${access}`;
    if (route.arrival_scope === "entrance_approach") {
      help.append(` The mapped path stops ${route.door_gap_m.toFixed(1)} m from the door. Check the last step on site.`);
    }
  }
  if (entrance.source) {
    const source = document.createElement("a");
    source.href = entrance.source;
    source.target = "_blank";
    source.rel = "noopener";
    source.textContent = "Harvard entrance information";
    help.append(tail.length === 2 ? " " : "", source);
  }
  box.append(heading, help);
  if (route.visit_service?.id === "woodberry") {
    const checkIn = document.createElement("p");
    checkIn.textContent = "At Lamont security, say you are visiting the Poetry Room. Visitors must show photo ID. ";
    const policy = document.createElement("a");
    policy.href = route.visit_service.source;
    policy.rel = "noopener";
    policy.target = "_blank";
    policy.textContent = "Woodberry visitor instructions";
    checkIn.append(policy);
    box.append(checkIn);
  }
  if (entrance.photo_source) appendEntrancePhoto(box, entrance);
  if (entrance.photo_detail) {
    const detail = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = entrance.photo_detail.label;
    detail.append(summary);
    appendEntrancePhoto(detail, entrance.photo_detail);
    box.append(detail);
  }
  box.hidden = false;
}

function appendEntrancePhoto(container, photo) {
  if (photo.photo_url) {
    const img = document.createElement("img");
    img.src = photo.photo_url;
    img.alt = photo.photo_caption || photo.label;
    img.referrerPolicy = "no-referrer";
    img.width = 330;
    img.addEventListener("error", () => img.remove());
    container.append(img);
  }
  if (photo.photo_caption) {
    const caption = document.createElement("p");
    caption.textContent = photo.photo_caption;
    container.append(caption);
  }
  const source = document.createElement("a");
  source.href = photo.photo_source;
  source.target = "_blank";
  source.rel = "noopener";
  source.textContent = photo.photo_credit || "Open entrance photo";
  container.append(source);
  if (photo.photo_license) {
    const license = document.createElement("a");
    license.href = photo.photo_license;
    license.target = "_blank";
    license.rel = "noopener";
    license.textContent = photo.photo_license_label || "Photo license";
    container.append(" · ", license);
  }
}
function walkingSteps(doc) {
  const records = [];
  const points = doc?.route || [];
  let distance = 0, direction = null;
  for (let i = 1; i < points.length; i++) {
    const dx = points[i][0] - points[i-1][0], dy = points[i][1] - points[i-1][1];
    const segment = Math.hypot(dx, dy);
    if (segment < .1) continue;
    const heading = Math.atan2(dx,dy) * 180 / Math.PI;
    if (direction !== null && distance >= 6 && segment >= 2) {
      const turn = (heading - direction + 540) % 360 - 180;
      if (Math.abs(turn) >= 50) {
        const next = Math.abs(turn) > 150 ? "follow the path as it turns back" : (turn > 0 ? "turn right" : "turn left");
        records.push(`Walk about ${Math.round(distance)} m, then ${next}.`);
        distance = 0;
      }
    }
    direction = heading;
    distance += segment;
  }
  if (distance >= .1) {
    const arrival = doc.arrival_scope === "yard_threshold" ? "Yard-side threshold" : (
      doc.arrival_scope === "entrance_approach" ? "entrance approach" : "entrance"
    );
    records.push(`Walk about ${Math.max(1,Math.round(distance))} m to the ${arrival}.`);
  }
  elem("walking-steps").hidden = !records.length;
  elem("steps").replaceChildren(...records.map((step) => {
    const li = document.createElement("li");
    li.textContent = step;
    return li;
  }));
}
function clearRouteChecks() {
  clearTimeout(routeCheckTimer);
  routeCheck = null;
}
function pauseRoute(route, title, message) {
  if (result !== route) return;
  clearRouteChecks();
  rerouteReference = route;
  result = null;
  previous = null;
  waitingForRouteRecheck = true;
  showSidewalkPermits(null);
  showWalkwayPreference(sourceState);
  showStatus(title, message);
  showArrival(null);
  walkingSteps(null);
  draw();
}
function validEvaluation(view) {
  return typeof view?.revision === "string" && view.revision.length > 0 &&
    Number.isFinite(Date.parse(view.evaluated_at));
}
function checkRouteExpiry() {
  clearTimeout(routeCheckTimer);
  if (!routeCheck || routeCheck.route !== result) return;
  const { route, confirmed, planned, publishedWindow } = routeCheck;
  const monotonicNow = performance.now(), wallNow = Date.now();
  const elapsed = ({ monotonic, wall }) => Math.max(monotonicNow - monotonic, wallNow - wall);
  const legal = publishedWindow - elapsed(planned);
  const connected = ROUTE_CONTACT_GRACE_MS - elapsed(confirmed);
  const remaining = Math.min(legal, connected);
  if (remaining > 0) {
    routeCheckTimer = setTimeout(checkRouteExpiry, remaining);
    return;
  }
  if (legal <= 0) {
    pauseRoute(route, "Route needs recheck",
      "A published access window may now affect this walk. Update your location if you have moved.");
  } else {
    pauseRoute(route, "Directions paused",
      "The navigation service has not confirmed this route recently. Directions will resume after a fresh check.");
  }
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) checkRouteExpiry();
});
window.addEventListener("pageshow", checkRouteExpiry);
function sameRouteRevision(previous, current, building) {
  const oldScope = previous?.route_revisions?.[building], newScope = current?.route_revisions?.[building];
  if (oldScope && newScope && (building === "hks_wexner_courtyard" ||
      (!previous.notice_refresh_pending && !current.notice_refresh_pending))) {
    return oldScope === newScope;
  }
  return previous?.revision === current?.revision;
}
async function plan(changed) {
  const id = ++request;
    const targetBuilding = currentBuilding();
    const visitService = currentVisitService();
    const targetScope = visitService || targetBuilding;
    if (plannedEntrance?.building !== targetBuilding) plannedEntrance = null;
  waitingForRouteRecheck = false;
  const old = result ?? (changed ? rerouteReference : null);
  rerouteReference = changed && old?.status === "ROUTE" ? old : null;
  if (!changed) streetDetour = null;
  clearRouteChecks();
  result = null;
  previous = null;
  showSidewalkPermits(null);
  showWalkwayPreference(sourceState);
  draw();
  showArrival(null);
  walkingSteps(null);
  if (!changed) showStatus("Checking route", "Consulting the latest available calendar and access information.");
  try {
    const started = {monotonic: performance.now(), wall: Date.now()};
    const sourceAtRequest = sourceState;
    const res = await fetch("/walk/plan", {
      method: "POST", headers: {"Content-Type": "application/json"}, signal: AbortSignal.timeout(8000),
      body: JSON.stringify({
        x: point[0], y: point[1], building: targetBuilding,
        visit_service: visitService,
        identity: elem("identity").value, step_free: elem("step-free").checked,
        preferred_door: plannedEntrance?.door ?? null, preferred_yard_gate: preferredYardGate, avoid_walkway: avoidedWalkway
      })
    });
    if (!res.ok) throw new Error("Route evaluation unavailable");
    const doc = await res.json();
    if (id !== request) return;
    if (doc.status === "ROUTE" && (!validEvaluation(doc.source_status) ||
      (doc.revalidate_at != null && !Number.isFinite(Date.parse(doc.revalidate_at))))) {
      throw new Error("Route evaluation response is incomplete");
    }
    const planSourceTime = Date.parse(doc.source_status?.evaluated_at);
    const latestSourceTime = Date.parse(sourceState?.evaluated_at);
    const olderSource = planSourceTime < latestSourceTime ||
      (planSourceTime === latestSourceTime && sourceState !== sourceAtRequest);
    if (olderSource && !sameRouteRevision(doc.source_status, sourceState, targetScope)) {
      waitingForRouteRecheck = true;
      showStatus("Route needs recheck", "Newer access information was received while this route was being checked.");
      return;
    }
    rerouteReference = null;
    result = doc;
    waitingForRouteRecheck = doc.status === "NOTICE_REFRESH_PENDING" && targetBuilding === "yard_entry" &&
      doc.source_status?.route_scope_trial_enabled === true;
    if (doc.source_status && !olderSource) showSources(doc.source_status);
    if (doc.status === "ROUTE") {
      const publishedWindow = doc.revalidate_at == null ? Infinity : Date.parse(doc.revalidate_at) - planSourceTime;
      routeCheck = {route: doc, planned: started, confirmed: started, publishedWindow};
      checkRouteExpiry();
      if (result !== doc) return;
      plannedEntrance = { building: targetBuilding, door: doc.door.node };
      const switched = old?.status === "ROUTE" && old.door.node !== doc.door.node;
      if ((doc.arrival_scope === "yard_threshold" || doc.jfk_approach)
          && (old?.status !== "ROUTE" || switched) && doc.route.length > 1) {
        if (doc.hks_street_join && hksFocus) focusRoute([...doc.route, ...hksFocus], 62);
        else if (doc.hks_access && hksFocus) focusRoute(hksFocus, 62);
        else focusRoute(doc.route, doc.jfk_approach ? 86 : 32);
      }
      const gateChanged = JSON.stringify(old?.gate_names ?? []) !== JSON.stringify(doc.gate_names ?? []);
      const modified = changed && old?.status === "ROUTE" && (
        switched || gateChanged || old.network_source !== doc.network_source ||
        JSON.stringify(old.native_arc_ids) !== JSON.stringify(doc.native_arc_ids) ||
        JSON.stringify(old.arc_ids) !== JSON.stringify(doc.arc_ids)
      );
      previous = modified ? old.route : null;
      const delta = modified ? Math.round(doc.distance_m - old.distance_m) : 0;
      const seconds = Math.round(delta / 1.2);
      const signed = n => n > 0 ? `+${n}` : String(n);
      notice = modified ? `${switched ? "Entrance changed" : gateChanged ? "Yard gate changed" : "Route updated"} · ${signed(delta)} m, about ${signed(seconds)} s.` : "";
      const minutes = Math.max(1, Math.round(doc.distance_m / 72));
      const hours = doc.arrival_hours_uncertain ? " Check opening hours at arrival." : "";
      const yardReason = doc.jfk_approach?.east_river && !doc.gate_selection?.policy_restriction && doc.gate_names?.length
        ? `Mapped route to ${doc.gate_names.join(" and ")}.` : doc.reason;
      const destination = doc.arrival_scope === "hks_exterior_door" ? doc.reason : doc.arrival_scope === "yard_threshold" ? yardReason : (
        doc.arrival_scope === "entrance_approach" ? "Route ends at the entrance approach." : "Route ends outside the selected door."
      );
      const gate = doc.arrival_scope !== "yard_threshold" && doc.gate_names?.length
        ? ` Via ${doc.gate_names.join(" and ")}.` : "";
      const jfk = doc.jfk_approach?.east_river
        ? " Eastern river approach on mapped sidewalks. Check signs for current access. Step-free access unverified."
        : doc.jfk_approach ? " Mapped inland JFK approach. Check sidewalk conditions on site. Step-free access unverified." : "";
      if (doc.jfk_approach) elem("map-area").textContent = "JFK TO HARVARD";
      if (doc.quincy_approach) elem("map-area").textContent = "QUINCY TO HARVARD";
      if (doc.church_approach) elem("map-area").textContent = "CHURCH TO HARVARD";
      if (doc.arrival_scope === "hks_exterior_door") elem("map-area").textContent = "HARVARD KENNEDY SCHOOL";
      const forecast = doc.planned_avoidance?.length ? " This route avoids a planned restriction during your estimated walk." : "";
      const indoor = doc.yard_entry_scope === "ROUTE_STAYS_INSIDE_YARD" ? " This walk stays inside the Yard." : "";
      showStatus(`${Math.round(doc.distance_m)} m · about ${minutes} min`,
        `${notice} ${destination}${gate}${hours}${jfk}${forecast}${indoor}`.trim());
      if (doc.hks_access?.policy_url) {
        const policy = document.createElement("a");
        policy.href = doc.hks_access.policy_url;
        policy.rel = "noopener";
        policy.target = "_blank";
        policy.textContent = "HKS building access policy";
        elem("route-summary").append(policy);
      }
      const routeNotices = [...(doc.planned_avoidance ?? []), ...(doc.gate_avoidance ?? []),
        ...currentStreetDetourNotices(doc, old, modified),
        ...(modified ? routeChangeNotices(doc, old) : [])];
      showRouteNotices([...new Map(routeNotices.map(item => [JSON.stringify(item), item])).values()]);
      showArrival(doc);
      walkingSteps(doc);
    } else {
      previous = null;
      streetDetour = null;
      const nextOpening = doc.next_opening_local ? ` Next posted opening ${noticeTime(doc.next_opening_local)} Eastern.` : "";
      const hoursAtArrival = doc.calendar_closed_at && doc.arrival_estimate_local
        ? ` Posted closing ${noticeTime(doc.calendar_closed_at)} Eastern · estimated arrival ${noticeTime(doc.arrival_estimate_local)} Eastern.` : "";
      showStatus(doc.coverage_notice ? "River-side connection unverified" : statusLabels[doc.status] || "Route unavailable",
                 `${doc.reason || "Check your selected location."}${nextOpening}${hoursAtArrival}`);
      if (doc.coverage_notice?.source) {
        const link = document.createElement("a");
        link.href = doc.coverage_notice.source;
        link.textContent = "Harvard construction notice";
        link.target = "_blank";
        link.rel = "noopener";
        elem("route-summary").append(link);
      }
      showArrival(doc);
      const blocking = old?.status === "ROUTE" ?
        [...routeChangeNotices(doc, old), ...affectedCrossingNotices(doc, nativeRouteArcs(old))] : [];
      showRouteNotices([...new Map([...(doc.events ?? []), ...blocking].map(item => [JSON.stringify(item), item])).values()]);
    }
    draw();
  } catch {
    if (id !== request) return;
    waitingForRouteRecheck = true;
    showStatus("Unable to refresh route", "Directions will be checked again when the navigation server responds.");
  }
}
elem("settings").addEventListener("submit", (ev) => {
  ev.preventDefault();
  if (!point) return;
  active = true;
  plan(false);
  queueStatus(2000);
});
elem("settings").addEventListener("change", () => {
  if (currentBuilding() !== "yard_entry") preferredYardGate = null;
  if (sourceState) showSources(sourceState);
  if (active) plan(false);
  draw();
});
elem("dexter-alternate").addEventListener("click", () => {
  elem("destination").value = "yard_entry";
  preferredYardGate = "dexter_gate";
  if (sourceState) showSources(sourceState);
  if (point) {
    active = true;
    plan(false);
    queueStatus(2000);
  } else {
    showStatus("Choose your starting point", "Tap the outside sidewalk on the map to find a verified Yard entrance.");
    draw();
  }
});
async function checkStatus() {
  if (checkingStatus) return;
  checkingStatus = true;
  try {
    checkRouteExpiry();
    const started = {monotonic: performance.now(), wall: Date.now()};
    const routeAtStart = result;
    const response = await fetch("/walk/status", {signal: AbortSignal.timeout(4000)});
    if (!response.ok) throw new Error("Source evaluation unavailable");
    const state = await response.json();
    if (!validEvaluation(state)) throw new Error("Source evaluation response is incomplete");
    if (Date.parse(state.evaluated_at) < Date.parse(sourceState?.evaluated_at)) return;
    checkRouteExpiry();
    const routeSource = result?.source_status;
    const prior = routeSource?.revision != null ? routeSource : sourceState;
    const changed = prior?.revision != null && !sameRouteRevision(prior, state, currentVisitService() || currentBuilding());
    const previewClosesDestination = (view) => Boolean(view?.calendar_closure_preview &&
      view.schedule[currentBuilding()] === "SCHEDULED_CLOSED");
    const previewChanged = previewClosesDestination(state) !== previewClosesDestination(result?.source_status);
    showSources(state);
    const deadlineReached = result?.status === "ROUTE" && result.revalidate_at &&
      Date.parse(state.evaluated_at) >= Date.parse(result.revalidate_at);
    if ((changed || previewChanged || deadlineReached || waitingForRouteRecheck) && active && point) {
      await plan(true);
    } else if (routeCheck && routeAtStart === result && routeCheck.route === result && !changed &&
      started.monotonic > routeCheck.confirmed.monotonic) {
      routeCheck.confirmed = started;
      checkRouteExpiry();
    }
  } catch {
    elem("schedule-status").textContent = "The source check could not be refreshed.";
    sourceCheckOffline = true;
    showPlazaConstruction();
    showEntranceOptions();
    draw();
    if (sourceState?.regional_advisory) {
      showRegionalAdvisory({...sourceState.regional_advisory, status: "CONNECTION_LOST"});
    }
    if (sourceState?.eliot_house_advisory) {
      showHouseAdvisory({...sourceState.eliot_house_advisory, status: "CONNECTION_LOST"});
    }
  } finally {
    checkingStatus = false;
  }
}
try {
  const response = await fetch("/walk/map");
  const map = await response.json();
  features = map.features;
  jfkViewCenter = map.jfk_view_center;
  riverCoverage = map.river_coverage;
  eastRiverFocus = map.east_river_focus;
  quincyFocus = map.quincy_focus;
  hksFocus = map.hks_focus;
  elem("jfk-map").hidden = !jfkViewCenter;
  elem("river-coverage-map").hidden = !riverCoverage && !eastRiverFocus;
  elem("quincy-map").hidden = !quincyFocus;
  elem("hks-map").hidden = !hksFocus;
  elem("hks-destination").hidden = elem("hks-destination").disabled = !hksFocus;
  if (eastRiverFocus) elem("river-coverage-map").textContent = "Choose a river-side start";
  elem("river-coverage-key").hidden = !riverCoverage;
  draw();
} catch {
  showStatus("Map unavailable", "Check the local navigation server.");
}
function queueStatus(delay) {
  clearTimeout(statusTimer);
  statusTimer = setTimeout(async () => {
    await checkStatus();
    queueStatus(active ? 2000 : 14000);
  }, delay);
}
queueStatus(0);
