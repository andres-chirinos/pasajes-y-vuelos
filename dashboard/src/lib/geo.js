/**
 * 100% offline-first Bolivia choropleth + airport/terminal connectivity arcs SVG renderer.
 * Statically imports local 9-department INE-DPA GeoJSON and rewinds RFC-7946 CCW rings
 * for spherical d3-geo projection. Zero external tiles or CDNs.
 */

import { geoMercator, geoPath } from "d3-geo";
import { scaleQuantize } from "d3-scale";
import boliviaRawGeo from "../data/geo/bolivia_departments.json" with { type: "json" };
import { fmtBob, fmtInt } from "./ui.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const CHOROPLETH_RAMP = ["#F2F5F7", "#D6E3EC", "#A3C2D6", "#5E8FAE", "#1D4E6E"];

function ringSignedArea(ring) {
  let area = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x1, y1] = ring[i];
    const [x2, y2] = ring[i + 1];
    area += x1 * y2 - x2 * y1;
  }
  return area / 2;
}

function rewindRings(rings) {
  return rings.map((ring, idx) => {
    const copy = ring.map((pt) => [pt[0], pt[1]]);
    const area = ringSignedArea(copy);
    // d3-geo spherical convention: exterior ring CW (area < 0), holes CCW (area > 0)
    if (idx === 0 && area > 0) copy.reverse();
    if (idx > 0 && area < 0) copy.reverse();
    return copy;
  });
}

export function rewindForD3Geo(geojson) {
  if (!geojson) return geojson;
  if (geojson.type === "FeatureCollection") {
    return {
      ...geojson,
      features: geojson.features.map((f) => rewindForD3Geo(f)),
    };
  }
  if (geojson.type === "Feature") {
    return {
      ...geojson,
      geometry: rewindForD3Geo(geojson.geometry),
    };
  }
  if (geojson.type === "Polygon") {
    return {
      ...geojson,
      coordinates: rewindRings(geojson.coordinates),
    };
  }
  if (geojson.type === "MultiPolygon") {
    return {
      ...geojson,
      coordinates: geojson.coordinates.map((poly) => rewindRings(poly)),
    };
  }
  return geojson;
}

const BOLIVIA_GEO = rewindForD3Geo(boliviaRawGeo);

function el(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, val] of Object.entries(attrs)) {
    if (val !== undefined && val !== null) {
      node.setAttribute(key, String(val));
    }
  }
  return node;
}

export function renderBoliviaMap(container, data, options = {}) {
  const mode = options.mode || "todos"; // "todos" | "aereo" | "terrestre"
  const selectedCode = options.selectedCode || null;
  const onSelectDept = options.onSelectDept || (() => {});

  const width = 560;
  const height = 560;
  const projection = geoMercator().fitExtent(
    [
      [22, 18],
      [width - 22, height - 18],
    ],
    BOLIVIA_GEO
  );
  const pathGen = geoPath(projection);

  const deptByCode = new Map(data.departamentos.map((d) => [d.codigo_ine, d]));
  const metricForDept = (d) => {
    if (!d) return 0;
    if (mode === "aereo") return d.frecuencias_aereo;
    if (mode === "terrestre") return d.frecuencias_terrestre;
    return d.frecuencias_total;
  };

  const maxDeptVal = Math.max(1, ...data.departamentos.map(metricForDept));
  const colorScale = scaleQuantize().domain([0, maxDeptVal]).range(CHOROPLETH_RAMP);

  const svg = el("svg", {
    class: "map-svg",
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "Mapa de Bolivia por departamento con arcos de conectividad aérea y terrestre",
  });

  // Layer 1: 9 INE-DPA department choropleth polygons
  const deptGroup = el("g", { class: "map-layer-depts" });
  for (const feature of BOLIVIA_GEO.features) {
    const props = feature.properties || {};
    const code = String(props.codigo_ine || "").padStart(2, "0");
    const info = deptByCode.get(code);
    const val = metricForDept(info);
    const deptName = info?.departamento || props.departamento || code;

    const path = el("path", {
      d: pathGen(feature) || "",
      fill: val > 0 ? colorScale(val) : "#F4F3EE",
      stroke: "#FFFFFF",
      "stroke-width": "1.2",
      class: `map-dept${selectedCode === code ? " is-selected" : ""}`,
      tabindex: "0",
      role: "button",
      "data-code": code,
      "aria-label": `${deptName}: ${fmtInt(val)} frecuencias observadas`,
    });

    const title = el("title");
    title.textContent = `${deptName} — ${fmtInt(val)} frecuencias (${mode === "todos" ? "total" : mode === "aereo" ? "aéreo" : "terrestre"})`;
    path.append(title);

    const handleActivate = (source = "click") => onSelectDept(code, source);
    path.addEventListener("click", () => handleActivate("click"));
    path.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        handleActivate("keyboard");
      }
    });

    deptGroup.append(path);
  }
  svg.append(deptGroup);

  // Layer 2: Directed connectivity arcs (solid slate-navy for air, dashed ochre for bus)
  const arcsGroup = el("g", { class: "map-layer-arcs" });
  const visibleArcs = (data.arcos || []).filter((arc) => {
    if (!arc || arc.origen_id === arc.destino_id) return false;
    if (mode === "aereo") return arc.modo === "aereo";
    if (mode === "terrestre") return arc.modo === "terrestre";
    return true;
  });

  const maxFreq = Math.max(1, ...visibleArcs.map((a) => Number(a.frecuencias) || 0));
  const activeNodeIds = new Set();
  let renderedArcsCount = 0;

  for (const arc of visibleArcs) {
    if (
      !Number.isFinite(arc.origen_lng) ||
      !Number.isFinite(arc.origen_lat) ||
      !Number.isFinite(arc.destino_lng) ||
      !Number.isFinite(arc.destino_lat)
    ) {
      continue;
    }
    const p1 = projection([arc.origen_lng, arc.origen_lat]);
    const p2 = projection([arc.destino_lng, arc.destino_lat]);
    if (
      !p1 ||
      !p2 ||
      !Number.isFinite(p1[0]) ||
      !Number.isFinite(p1[1]) ||
      !Number.isFinite(p2[0]) ||
      !Number.isFinite(p2[1])
    ) {
      continue;
    }

    const [x1, y1] = p1;
    const [x2, y2] = p2;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const dist = Math.hypot(dx, dy);
    if (!Number.isFinite(dist) || dist < 0.5) continue;

    // Slight perpendicular bend; offset direction differs by mode so dual routes remain readable
    const bendSign = arc.modo === "aereo" ? -1 : 1;
    const bend = Math.min(34, dist * 0.16) * bendSign;
    const cx = (x1 + x2) / 2 - (dy / dist) * bend;
    const cy = (y1 + y2) / 2 + (dx / dist) * bend;
    if (!Number.isFinite(cx) || !Number.isFinite(cy)) continue;

    const freq = Number.isFinite(arc.frecuencias) ? arc.frecuencias : 0;
    const strokeWidth = (1.1 + (freq / maxFreq) * 2.6).toFixed(2);
    const isAir = arc.modo === "aereo";

    const arcPath = el("path", {
      d: `M ${x1.toFixed(1)} ${y1.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`,
      fill: "none",
      stroke: isAir ? "#1D4E6E" : "#C27D2C",
      "stroke-width": strokeWidth,
      "stroke-opacity": "0.78",
      "stroke-linecap": "round",
      "stroke-dasharray": isAir ? null : "4 3",
      class: `map-arc map-arc--${arc.modo}`,
    });

    const title = el("title");
    title.textContent = `${arc.origen_nombre} — ${arc.destino_nombre} (${arc.modo_etiqueta}): ${fmtInt(
      arc.frecuencias
    )} frecuencias · Mediana ${fmtBob(arc.tarifa_mediana_bob)}`;
    arcPath.append(title);
    arcsGroup.append(arcPath);
    activeNodeIds.add(arc.origen_id);
    activeNodeIds.add(arc.destino_id);
    renderedArcsCount += 1;
  }
  svg.append(arcsGroup);

  // Layer 3: Airport & terminal nodes
  const nodesGroup = el("g", { class: "map-layer-nodes" });

  for (const node of data.nodos || []) {
    if (!node || !Number.isFinite(node.longitud) || !Number.isFinite(node.latitud)) continue;
    const pt = projection([node.longitud, node.latitud]);
    if (!pt || !Number.isFinite(pt[0]) || !Number.isFinite(pt[1])) continue;
    const isActive = activeNodeIds.has(node.id);
    const isAirport = node.tipo === "aeropuerto";

    const marker = isAirport
      ? el("circle", {
          cx: pt[0].toFixed(1),
          cy: pt[1].toFixed(1),
          r: isActive ? "4.3" : "2.7",
          fill: isActive ? "#1D4E6E" : "#FFFFFF",
          stroke: "#1C2126",
          "stroke-width": "1.1",
          class: "map-node",
        })
      : el("rect", {
          x: (pt[0] - (isActive ? 3.5 : 2.3)).toFixed(1),
          y: (pt[1] - (isActive ? 3.5 : 2.3)).toFixed(1),
          width: isActive ? "7" : "4.6",
          height: isActive ? "7" : "4.6",
          fill: isActive ? "#C27D2C" : "#FFFFFF",
          stroke: "#1C2126",
          "stroke-width": "1",
          class: "map-node",
        });

    const title = el("title");
    title.textContent = `${node.nombre}${node.iata ? ` (${node.iata})` : ""} · ${node.tipo_etiqueta} · ${node.departamento}`;
    marker.append(title);
    nodesGroup.append(marker);
  }
  svg.append(nodesGroup);

  // Layer 4: Clean department sigla labels with light halo
  const labelsGroup = el("g", { class: "map-layer-labels", "aria-hidden": "true" });
  for (const feature of BOLIVIA_GEO.features) {
    const props = feature.properties || {};
    const centroid = props.centroid;
    if (!Array.isArray(centroid) || centroid.length < 2) continue;
    const pt = projection(centroid);
    if (!pt || !Number.isFinite(pt[0]) || !Number.isFinite(pt[1])) continue;

    const text = el("text", {
      x: pt[0].toFixed(1),
      y: pt[1].toFixed(1),
      "text-anchor": "middle",
      "font-size": "10.5",
      "font-weight": "600",
      fill: "#1C2126",
      stroke: "#FAFAF8",
      "stroke-width": "3",
      "paint-order": "stroke",
      "pointer-events": "none",
    });
    text.textContent = props.sigla || "";
    labelsGroup.append(text);
  }
  svg.append(labelsGroup);

  container.replaceChildren(svg);
  return { visibleArcsCount: renderedArcsCount };
}
