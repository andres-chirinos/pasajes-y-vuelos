/**
 * Shared @observablehq/plot chart builders styled for the flat editorial palette.
 * Ensures accessible role="img" + aria-label, responsive SVG sizing, and zero
 * Observable Plot scale/ordinal warning icons.
 */

import * as Plot from "@observablehq/plot";

export const PALETTE = {
  accent: "#1D4E6E",
  ochre: "#C27D2C",
  danger: "#B84A39",
  muted: "#5A626A",
  faint: "#848C94",
  border: "#E4E2DC",
  ink: "#1C2126",
};

function mountPlot(container, chart, ariaLabel) {
  chart.setAttribute("role", "img");
  chart.setAttribute("aria-label", ariaLabel);
  chart.style.width = "100%";
  chart.style.height = "auto";
  container.replaceChildren(chart);
}

/**
 * Stacked horizontal bar chart of observed frequencies by corridor & mode.
 */
export function renderCorridorsChart(container, corredores) {
  const rows = [];
  for (const item of corredores) {
    rows.push({ corridor: item.corredor, modo: "Aéreo", frecuencias: item.aereo });
    rows.push({ corridor: item.corredor, modo: "Terrestre", frecuencias: item.terrestre });
  }
  const order = corredores.map((c) => c.corredor);

  const chart = Plot.plot({
    width: 620,
    height: 250,
    marginLeft: 126,
    marginRight: 28,
    marginTop: 18,
    marginBottom: 38,
    style: {
      background: "transparent",
      color: PALETTE.ink,
      fontSize: "12px",
      fontFamily: "Inter, system-ui, sans-serif",
    },
    x: { label: "Frecuencias observadas", grid: true, tickFormat: "d" },
    y: { label: null, domain: order },
    color: {
      legend: false,
      domain: ["Aéreo", "Terrestre"],
      range: [PALETTE.accent, PALETTE.ochre],
    },
    marks: [
      Plot.barX(rows, {
        x: "frecuencias",
        y: "corridor",
        fill: "modo",
        rx: 2,
        title: (d) => `${d.corridor} · ${d.modo}: ${d.frecuencias} frecuencias`,
      }),
      Plot.ruleX([0], { stroke: PALETTE.border }),
    ],
  });

  mountPlot(
    container,
    chart,
    "Gráfico de barras horizontales de frecuencias aéreas y terrestres observadas por corredor"
  );
}

/**
 * Horizontal comparison chart of observed median fare vs official reference ceiling.
 */
export function renderTariffGapChart(container, rows, mode) {
  const items = rows
    .filter((r) => r.tarifa_mediana_bob != null && (mode === "aereo" ? r.tmr_dua_bob != null : r.banda_max_bob != null))
    .slice(0, 14)
    .map((r) => {
      const label =
        mode === "aereo"
          ? `${r.origen_iata}–${r.destino_iata} (${r.es_escala ? "Escala" : "Directo"})`
          : `${r.origen}–${r.destino} (${r.categoria})`;
      const techo = mode === "aereo" ? r.tmr_dua_bob : r.banda_max_bob;
      const excede = r.tarifa_mediana_bob > techo;
      return {
        label,
        mediana: r.tarifa_mediana_bob,
        techo,
        estado: excede ? "Sobre techo" : "En techo",
      };
    });

  if (!items.length) {
    container.textContent = "Sin registros tarifarios comparables para este filtro.";
    return;
  }

  const domainY = items.map((d) => d.label);
  const maxVal = Math.max(...items.map((d) => Math.max(d.mediana, d.techo))) * 1.1;

  const chart = Plot.plot({
    width: 680,
    height: Math.max(260, items.length * 26 + 64),
    marginLeft: mode === "aereo" ? 132 : 184,
    marginRight: 28,
    marginTop: 14,
    marginBottom: 40,
    style: {
      background: "transparent",
      color: PALETTE.ink,
      fontSize: "11.5px",
      fontFamily: "Inter, system-ui, sans-serif",
    },
    x: { label: "Tarifa en bolivianos (BOB)", domain: [0, maxVal], grid: true },
    y: { label: null, domain: domainY },
    color: {
      legend: false,
      domain: ["En techo", "Sobre techo"],
      range: [PALETTE.accent, PALETTE.danger],
    },
    marks: [
      Plot.link(items, {
        x1: "techo",
        x2: "mediana",
        y1: "label",
        y2: "label",
        stroke: PALETTE.border,
        strokeWidth: 2,
      }),
      Plot.dot(items, {
        x: "techo",
        y: "label",
        fill: "#FFFFFF",
        stroke: PALETTE.ink,
        strokeWidth: 1.5,
        r: 4,
        title: (d) => `${d.label} · Techo oficial: ${d.techo} BOB`,
      }),
      Plot.dot(items, {
        x: "mediana",
        y: "label",
        fill: "estado",
        r: 4.5,
        title: (d) => `${d.label} · Mediana observada: ${d.mediana} BOB (Techo: ${d.techo} BOB)`,
      }),
      Plot.ruleX([0], { stroke: PALETTE.border }),
    ],
  });

  mountPlot(
    container,
    chart,
    mode === "aereo"
      ? "Comparación de tarifa mediana aérea observada frente al techo DGAC y NAABOL"
      : "Comparación de tarifa mediana terrestre observada frente al techo máximo ATT"
  );
}

/**
 * Horizontal bar chart of NAABOL FIDS operational statuses.
 */
export function renderFlightStatusesChart(container, estados) {
  const reported = estados.filter((e) => e.estado !== "Sin reporte");
  const rows = reported.length ? reported : estados;
  const domainY = rows.map((d) => d.estado);

  const chart = Plot.plot({
    width: 600,
    height: Math.max(210, rows.length * 32 + 56),
    marginLeft: 112,
    marginRight: 36,
    marginTop: 12,
    marginBottom: 38,
    style: {
      background: "transparent",
      color: PALETTE.ink,
      fontSize: "12px",
      fontFamily: "Inter, system-ui, sans-serif",
    },
    x: { label: "Operaciones con estado informado", grid: true, tickFormat: "d" },
    y: { label: null, domain: domainY },
    color: {
      legend: false,
      domain: ["Puntual", "Incidencia", "Informativo", "Ausente"],
      range: [PALETTE.accent, PALETTE.danger, PALETTE.ochre, PALETTE.muted],
    },
    marks: [
      Plot.barX(rows, {
        x: "cantidad",
        y: "estado",
        fill: "grupo",
        rx: 2,
        title: (d) => `${d.estado}: ${d.cantidad} operaciones`,
      }),
      Plot.text(rows, {
        x: "cantidad",
        y: "estado",
        text: (d) => String(d.cantidad),
        dx: 6,
        textAnchor: "start",
        fill: PALETTE.ink,
        fontSize: 11,
      }),
      Plot.ruleX([0], { stroke: PALETTE.border }),
    ],
  });

  mountPlot(
    container,
    chart,
    "Distribución de estados operativos reportados en tableros de aeropuertos NAABOL"
  );
}
