/**
 * Shared editorial UI utilities: es-BO formatting, base-path fetching,
 * accessible sortable tables (Invoker Commands + double-sort guard + moveBefore),
 * drag-safe native <dialog> light-dismiss fallback, and keyboard tablists.
 */

const INT_FMT = new Intl.NumberFormat("es-BO", { maximumFractionDigits: 0 });
const DEC_FMT = new Intl.NumberFormat("es-BO", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const MONEY_FMT = new Intl.NumberFormat("es-BO", { minimumFractionDigits: 0, maximumFractionDigits: 1 });
const COLLATOR = new Intl.Collator("es-BO", { numeric: true, sensitivity: "base" });

export function normalizeBasePath(rawBase) {
  const cleaned = String(rawBase || "/").trim() || "/";
  const withLead = cleaned.startsWith("/") ? cleaned : `/${cleaned}`;
  return withLead.endsWith("/") ? withLead : `${withLead}/`;
}

export function getBasePath() {
  return normalizeBasePath(document.body?.dataset?.base || "/");
}

export async function fetchJson(relativePath) {
  const url = `${getBasePath()}${relativePath}`;
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`No se pudo cargar ${relativePath} (${resp.status})`);
  }
  return resp.json();
}

export async function fetchText(relativePath) {
  const url = `${getBasePath()}${relativePath}`;
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`No se pudo cargar ${relativePath} (${resp.status})`);
  }
  return resp.text();
}

function toFiniteNumber(value) {
  if (value === null || value === undefined || typeof value === "boolean") return null;
  if (typeof value === "string" && value.trim() === "") return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

export function fmtInt(value) {
  const num = toFiniteNumber(value);
  if (num === null) return "—";
  return INT_FMT.format(num);
}

export function fmtBob(value) {
  const num = toFiniteNumber(value);
  if (num === null) return "—";
  return `${MONEY_FMT.format(num)} BOB`;
}

export function fmtPct(value, signed = false) {
  const num = toFiniteNumber(value);
  if (num === null) return "—";
  const prefix = signed && num > 0 ? "+" : "";
  return `${prefix}${DEC_FMT.format(num)} %`;
}

export function normalizeText(value) {
  return String(value || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

/**
 * Drag-safe light-dismiss fallback for browsers without native <dialog closedby="any">.
 * On browsers supporting HTMLDialogElement.prototype.closedBy (e.g. Chrome 134+), exits early.
 */
export function attachDialogLightDismiss(dialog) {
  if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;

  let startedOutside = false;

  const isOutside = (event) => {
    const rect = dialog.getBoundingClientRect();
    return (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    );
  };

  dialog.addEventListener("pointerdown", (event) => {
    startedOutside = event.target === dialog && isOutside(event);
  });

  dialog.addEventListener("pointerup", (event) => {
    if (startedOutside && event.target === dialog && isOutside(event)) {
      dialog.close();
    }
    startedOutside = false;
  });
}

/**
 * Wire accessible sortable table using Invoker Commands (commandfor / command="--sort")
 * with strict feature-detection guard to prevent double-sorting in Chrome 135+,
 * in-place DOM reordering (moveBefore -> appendChild fallback), and status announcements.
 */
export function initSortableTable(table, statusElement = null) {
  if (!table || !table.tHead || !table.tBodies.length) return;

  let announcer = statusElement || table._sortAnnouncer;
  if (!announcer) {
    announcer = document.createElement("p");
    announcer.className = "visually-hidden";
    announcer.setAttribute("role", "status");
    table.insertAdjacentElement("afterend", announcer);
  }
  table._sortAnnouncer = announcer;

  function sortByButton(button) {
    const th = button.closest("th");
    if (!th) return;
    const headerCells = Array.from(th.parentElement.children);
    const colIndex = headerCells.indexOf(th);
    if (colIndex < 0) return;

    const current = th.getAttribute("aria-sort");
    const nextDir = current === "ascending" ? "descending" : "ascending";

    for (const cell of headerCells) {
      if (cell !== th) cell.removeAttribute("aria-sort");
    }
    th.setAttribute("aria-sort", nextDir);

    const dataType = th.dataset.type || "text";
    const tbody = table.tBodies[0];
    const rows = Array.from(tbody.rows);
    const mult = nextDir === "ascending" ? 1 : -1;

    rows.sort((rowA, rowB) => {
      const cellA = rowA.cells[colIndex];
      const cellB = rowB.cells[colIndex];
      const rawA = String(cellA?.dataset?.value ?? cellA?.textContent ?? "").trim();
      const rawB = String(cellB?.dataset?.value ?? cellB?.textContent ?? "").trim();

      if (dataType === "number") {
        const numA = rawA === "" || rawA === "—" ? Number.NEGATIVE_INFINITY : Number(rawA);
        const numB = rawB === "" || rawB === "—" ? Number.NEGATIVE_INFINITY : Number(rawB);
        const safeA = Number.isFinite(numA) ? numA : Number.NEGATIVE_INFINITY;
        const safeB = Number.isFinite(numB) ? numB : Number.NEGATIVE_INFINITY;
        if (safeA === safeB) return 0;
        return safeA < safeB ? -1 * mult : 1 * mult;
      }

      return COLLATOR.compare(rawA, rawB) * mult;
    });

    for (const row of rows) {
      if (typeof tbody.moveBefore === "function") {
        tbody.moveBefore(row, null);
      } else {
        tbody.appendChild(row);
      }
    }

    const label = button.textContent?.trim() || "columna";
    table._sortAnnouncer.textContent = `Tabla ordenada por ${label} en orden ${
      nextDir === "ascending" ? "ascendente" : "descendente"
    }.`;
  }

  if (table.dataset.sortCommandWired !== "true") {
    table.dataset.sortCommandWired = "true";
    table.addEventListener("command", (event) => {
      if (event.command === "--sort" && event.source) {
        sortByButton(event.source);
      }
    });
  }

  // Feature-detect Invoker Commands so supporting browsers never double-sort
  if (!("commandForElement" in HTMLButtonElement.prototype)) {
    for (const button of table.tHead.querySelectorAll('button[command="--sort"]')) {
      if (button.dataset.sortClickWired === "true") continue;
      button.dataset.sortClickWired = "true";
      button.addEventListener("click", () => sortByButton(button));
    }
  }
}

export function clearTableSort(table) {
  if (!table?.tHead) return;
  for (const th of table.tHead.querySelectorAll("th[aria-sort]")) {
    th.removeAttribute("aria-sort");
  }
}

/**
 * Accessible horizontal tablist controller with roving keyboard navigation
 * (ArrowLeft, ArrowRight, Home, End).
 */
export function initTablist(tablistEl, onSelect) {
  if (!tablistEl) return;
  const tabs = Array.from(tablistEl.querySelectorAll('[role="tab"]'));
  if (!tabs.length) return;

  function activate(tab, moveFocus = false) {
    for (const candidate of tabs) {
      const selected = candidate === tab;
      candidate.setAttribute("aria-selected", selected ? "true" : "false");
      candidate.tabIndex = selected ? 0 : -1;
    }
    if (moveFocus) tab.focus();
    onSelect(tab.dataset.tab || tab.id, tab);
  }

  tabs.forEach((tab, idx) => {
    tab.tabIndex = tab.getAttribute("aria-selected") === "true" ? 0 : -1;
    tab.addEventListener("click", () => activate(tab, false));
    tab.addEventListener("keydown", (event) => {
      if (event.key === "ArrowRight") {
        event.preventDefault();
        activate(tabs[(idx + 1) % tabs.length], true);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        activate(tabs[(idx - 1 + tabs.length) % tabs.length], true);
      } else if (event.key === "Home") {
        event.preventDefault();
        activate(tabs[0], true);
      } else if (event.key === "End") {
        event.preventDefault();
        activate(tabs[tabs.length - 1], true);
      }
    });
  });
}

/**
 * RFC-4180 CSV parser for clean client-side preview on /datos/.
 */
export function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = "";
  let inQuotes = false;

  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (inQuotes) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i++;
        } else {
          inQuotes = false;
        }
      } else {
        field += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n") {
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else if (ch !== "\r") {
      field += ch;
    }
  }
  if (field.length > 0 || row.length > 0) {
    row.push(field);
    rows.push(row);
  }

  if (!rows.length) return { headers: [], records: [] };
  const headers = rows[0];
  const records = rows
    .slice(1)
    .filter((r) => r.some((cell) => cell !== ""))
    .map((r) => {
      const obj = {};
      headers.forEach((h, idx) => {
        obj[h] = r[idx] ?? "";
      });
      return obj;
    });
  return { headers, records };
}

export function createSortableHeader(tableId, columns) {
  const thead = document.createElement("thead");
  const tr = document.createElement("tr");
  for (const col of columns) {
    const th = document.createElement("th");
    th.scope = "col";
    th.dataset.type = col.type || "text";
    if (col.align === "num" || col.type === "number") {
      th.className = "num";
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.setAttribute("commandfor", tableId);
    btn.setAttribute("command", "--sort");
    btn.setAttribute("aria-description", "Ordenable");

    const labelSpan = document.createElement("span");
    labelSpan.textContent = col.label;

    const iconSpan = document.createElement("span");
    iconSpan.className = "sort-icon";
    iconSpan.setAttribute("aria-hidden", "true");

    btn.append(labelSpan, iconSpan);
    th.append(btn);
    tr.append(th);
  }
  thead.append(tr);
  return thead;
}
