# Pasajes y Vuelos de Bolivia — Paquete ODKN v0.4 y Explorador «Movilidad»

Proyecto abierto e independiente de datos cívicos sobre movilidad aérea y terrestre interdepartamental en el Estado Plurinacional de Bolivia, sin afiliación gubernamental ni ministerial.

El repositorio publica únicamente **métricas directamente observadas** y verificables a partir de fuentes públicas y marcos regulatorios oficiales: frecuencias aéreas y terrestres, tarifas publicadas, brechas frente a las Tarifas Máximas de Referencia más DUA (TMR+DUA) de DGAC/NAABOL, brechas frente a las bandas tarifarias terrestres de la ATT, puntualidad y estados operativos FIDS de NAABOL, operadores activos y cobertura territorial en los nueve departamentos de Bolivia (`INE-DPA`).

- **Explorador editorial público («Movilidad»)**: <https://andres-chirinos.github.io/pasajes-y-vuelos/>
- **Paquete de conocimiento ODKN (`base_uri` canónica)**: <https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/>

---

## 1. Arquitectura en 4 capas

El proyecto separa estrictamente la ingeniería de datos y la capa semántica legible por máquina de la interfaz editorial pública:

```text
pasajes-y-vuelos/
├── pyproject.toml                   # Paquete Python gestionado con uv (>=3.11)
├── uv.lock                          # Lockfile determinista
├── dataset-metadata.json            # Metadatos Kaggle (sociest/transporte, CC0-1.0)
├── src/pasajes_y_vuelos/            # Capa 1: CLI, extract, transform, odkn, explorer, kaggle
├── scripts/                         # Wrappers ligeros de compatibilidad retroactiva
├── data/
│   ├── reference/                   # 4 catálogos regulatorios y territoriales oficiales (CSV UTF-8 LF)
│   └── processed/                   # Snapshot curado CSV + Parquet + reconciliation_report.json
├── knowledge/                       # Capa 2: Paquete ODKN v0.4 / OKF v0.3 (Planos 0, 1 y 2)
│   ├── index.md                     # Manifiesto OKF v0.3 (base_uri, TLP:CLEAR, status: draft)
│   ├── log.md                       # Historial cronológico (sin frontmatter)
│   ├── datasets/                    # 4 conjuntos + datapackage.yaml + *.schema.json + CSV
│   ├── classifications/             # 6 clasificaciones + datapackage.yaml + *.schema.json + CSV
│   ├── crosswalks/                  # 1 crosswalk XKOS a datos-bo/ine-dpa (con cuarentena 1:0)
│   ├── variables/                   # 12 variables Contract-First + variables/index.md (Schema Index)
│   ├── rules/                       # 4 reglas de cuarentena, normalización y evaluación tarifaria
│   ├── computations/                # 4 cómputos atestiguados en DuckDB
│   └── .odkn/{access,policy,drift}/ # Sidecars de Plano 2 (v0.4 access, v0.3 policy, drift)
├── dashboard/                       # Capa 3: Explorador editorial Astro 5 + Observable Plot «Movilidad»
│   ├── astro.config.mjs             # Compilación estática (SITE_URL, BASE_PATH, _assets)
│   ├── src/pages/                   # 5 rutas: Resumen, Territorio, Tarifas, Vuelos, Datos
│   ├── src/data/geo/                # GeoJSON offline de los 9 departamentos INE-DPA
│   └── tests/verify.mjs             # Verificación automatizada con Playwright (Chromium headless)
├── .github/workflows/               # Capa 4: Workflows CI/CD separados
│   ├── pipeline.yml                 # ETL cada 12h + validación estricta ODKN/OKF + Kaggle + commit
│   └── deploy-pages.yml             # Build Astro 5 + Playwright + co-publicación knowledge/ en Pages
└── tests/unit/                      # Pruebas unitarias y de contratos (pytest)
```

---

## 2. Fuentes oficiales, catálogos normativos y licencias

### Fuentes públicas observadas y marcos regulatorios

1. **NAABOL FIDS (`fids.naabol.gob.bo`)**: itinerarios y estados operativos en 14 aeropuertos activos de consulta FIDS más Puerto Suárez (`PSZ`), catalogados en `data/reference/aeropuertos_naabol.csv` (15 aeropuertos).
2. **DGAC / NAABOL — Tarifas Máximas de Referencia y DUA (`data/reference/tarifas_referencia_aereas.csv`)**: 44 rutas aéreas nacionales dirigidas con desglose oficial de TMR, Derecho de Uso de Aeropuerto (`dua_bob = 15.0`) y valor total del billete.
3. **ATT — Bandas Tarifarias Terrestres (`data/reference/bandas_tarifarias_terrestres.csv`)**: Resolución Administrativa Regulatoria **ATT-DJ-RAR-TR LP 32 2025** con 30 corredores interdepartamentales (bandas mínima y máxima para servicios Normal, Semicama y Cama; categorías no reguladas modeladas explícitamente como nulas).
4. **TodoPasaje (`tsag.transclicksolutions.com`)**: ofertas publicadas de pasajes aéreos y buses interdepartamentales consultadas con pausas corteses y reintentos controlados.
5. **INE-DPA (`datos-bo/ine-dpa`) y nodos de transporte (`data/reference/nodos_transporte.csv`)**: 9 códigos departamentales (`"01"`–`"09"`), 22 nodos de transporte aéreo y terrestre con coordenadas WGS84 y 4 corredores mutuamente excluyentes (`TRONCAL`, `SUR`, `NORTE`, `FRONTERA`).

### Trazabilidad y reconciliación (`data/processed/`)

Cada ejecución de reconciliación produce tablas CSV UTF-8 sin BOM (LF, RFC-4180) y espejos Parquet con paridad verificada, resúmenes SHA-256 deterministas y `data/processed/reconciliation_report.json` garantizando **cero descartes silenciosos** (`input_rows == mapped_rows + quarantined_rows`) mediante etiquetado explícito de cuarentena `1:0` (destinos internacionales, rutas vacías, operaciones dummy y multitramo).

### Licencias

- **Paquete de conocimiento ODKN (`knowledge/`)**: `CC-BY-4.0` (declarada en `knowledge/index.md` y en los manifiestos `datapackage.yaml`).
- **Distribución tabular en Kaggle (`sociest/transporte`)**: `CC0-1.0` (declarada en `dataset-metadata.json`).

---

## 3. Instalación local y comandos CLI (`uv`)

### Requisitos

- Python `>= 3.11` y [`uv`](https://docs.astral.sh/uv/)
- Node.js `22` y `npm` (solo para compilar y verificar `dashboard/`)

### Sincronización del entorno

```bash
# Desarrollo local (incluye pytest)
uv sync --frozen

# Entorno de producción / CI (sin dependencias dev)
uv sync --frozen --no-dev
```

### Subcomandos del CLI (`pasajes-y-vuelos`)

Todos los subcomandos pueden invocarse indistintamente con `uv run --no-sync python -m pasajes_y_vuelos <subcomando>` o con el script de consola `uv run --no-sync pasajes-y-vuelos <subcomando>`:

```bash
# 1. Extraer itinerarios FIDS de NAABOL (o respaldo Git con --fallback)
uv run --no-sync python -m pasajes_y_vuelos extract-fids --data-dir data

# 2. Extraer ofertas de pasajes aéreos y terrestres de TodoPasaje
uv run --no-sync python -m pasajes_y_vuelos extract-pasajes --data-dir data --days 3

# 3. Reconciliar, etiquetar cuarentena 1:0 y generar CSV + Parquet + reconciliation_report.json
uv run --no-sync python -m pasajes_y_vuelos reconcile --raw-dir data/raw --processed-dir data/processed --merge-existing

# 4. Sincronizar distribuciones, SHA-256, schema-index y perfiles de drift en knowledge/
uv run --no-sync python -m pasajes_y_vuelos sync-odkn --data-dir data --knowledge-dir knowledge --profile

# 5. Sincronización estrictamente read-only hacia dashboard/public/data/ (ejecutar desde la raíz)
uv run --no-sync python -m pasajes_y_vuelos sync-dashboard --data-dir data --knowledge-dir knowledge --output-dir dashboard/public/data

# 6. Publicar el directorio curado en Kaggle (sociest/transporte)
uv run --no-sync python -m pasajes_y_vuelos upload-kaggle --input-dir data/processed --kaggle-id sociest/transporte --version-message "Actualización manual"

# 7. Ejecutar el pipeline completo (extract -> reconcile -> sync-odkn; omitir Kaggle con --skip-kaggle)
uv run --no-sync pasajes-y-vuelos pipeline --merge-existing --skip-kaggle
```

### Wrappers de compatibilidad (`scripts/`)

Para mantener compatibilidad con flujos existentes, `scripts/` conserva wrappers ligeros que delegan en `pasajes_y_vuelos`: `scripts/fetch_fids_naabol.py`, `scripts/fetch_pasajes.py`, `scripts/upload_kaggle.py`, `scripts/build_dashboard_dataset.py` y `scripts/condense_data.py`.

### Credenciales de Kaggle (`sociest/transporte`)

El comando `upload-kaggle` utiliza preferentemente la variable de entorno `KAGGLE_API_TOKEN` (compatible con `kagglehub`) y mantiene respaldo heredado con el par `KAGGLE_USERNAME` + `KAGGLE_KEY` (así como tokens `KGAT_` en `KAGGLE_KEY`). Si no se dispone de credenciales en un entorno local o fork, utilice `--skip-kaggle` en `pipeline`.

### Pruebas unitarias

```bash
uv run --no-sync pytest tests/unit/ -v
```

---

## 4. Validación estricta ODKN v0.4 / OKF v0.3 (5 puertas)

El paquete `knowledge/` opera bajo `tlp_ceiling: TLP:CLEAR`, `status: draft` y metadatos `generated:` (sin entradas `verified[]` en contenido generado automáticamente). El índice de esquemas derivado de contratos vive en `knowledge/variables/index.md` y, por especificación OKF v0.3 (`W120`), **nunca debe crearse `knowledge/README.md`**.

Todas las puertas deben aprobar con **0 errores y 0 advertencias**:

```bash
# Puerta 4 (opcional antes de validar si se actualizaron datos): regenerar sidecars .odkn/drift/
uv run --no-sync odkn profile knowledge --strict --json

# Puerta 1: Validación estricta OKF v0.3 con validate.py fijado al commit inmutable de andres-chirinos/odkn
TMP_DIR=$(mktemp -d)
curl -fsSL \
  "https://raw.githubusercontent.com/andres-chirinos/odkn/a63cb2eff6d21aaf8b63097cb68f103c9e1c7167/skills/okf-generate/scripts/validate.py" \
  -o "$TMP_DIR/validate.py"
echo "7f92df7d6a2118a5b7e5c388aa97de48f6ad31b942abc9e2fc7d344830661f49  $TMP_DIR/validate.py" | sha256sum -c -
uv run --no-sync python "$TMP_DIR/validate.py" --strict knowledge

# Puerta 2: Validación estructural ODKN v0.4 + TLP + Plano 2 + Crosswalks (debe devolver [])
uv run --no-sync odkn validate knowledge --check-crosswalk --strict --json

# Puerta 2b: Invariantes XKOS de crosswalks (debe devolver [])
uv run --no-sync odkn check-crosswalk knowledge --strict --json

# Puerta 3: Consistencia del índice de columnas en knowledge/variables/index.md
uv run --no-sync odkn schema-index knowledge --check

# Puerta 5: Empaquetado portable fuera del árbol Git y verificación offline en nivel discovery
uv run --no-sync odkn pack knowledge -o "$TMP_DIR/pasajes-y-vuelos-knowledge.tar.gz"
uv run --no-sync odkn verify "$TMP_DIR/pasajes-y-vuelos-knowledge.tar.gz" --all --min-trust discovery --json
rm -rf "$TMP_DIR"
```

---

## 5. Explorador editorial «Movilidad» (`dashboard/`): compilación y verificación Playwright

El explorador público está construido con **Astro 5**, **Observable Plot**, fuentes autoalojadas (`Source Serif 4` e `Inter`) y mapa SVG 100 % offline de Bolivia, estructurado en 5 páginas de una sola palabra en español (`Resumen`, `Territorio`, `Tarifas`, `Vuelos` y `Datos`), sin jerga técnica visible ni solicitudes a CDNs externos.

> **Importante sobre el directorio de trabajo (CWD):** ejecute siempre `sync-dashboard` desde la **raíz del repositorio** (no desde `dashboard/`), porque sus rutas por defecto (`data`, `knowledge` y `dashboard/public/data`) son relativas a la raíz del proyecto.

```bash
# 1. Desde la raíz del repositorio: sincronizar vistas JSON y CSV limpios en dashboard/public/data/ (read-only)
uv run --no-sync python -m pasajes_y_vuelos sync-dashboard

# 2. Instalar dependencias Node.js en dashboard/
cd dashboard
npm ci

# 3. Desarrollo interactivo local
npm run dev

# 4. Compilación estática con la ruta base de GitHub Pages
ASTRO_TELEMETRY_DISABLED=1 SITE_URL=https://andres-chirinos.github.io BASE_PATH=/pasajes-y-vuelos/ npm run build

# 5. Verificación automatizada E2E con Playwright (5 rutas x 2 viewports + flujos interactivos)
npx playwright install --with-deps chromium
BASE_PATH=/pasajes-y-vuelos/ npm run verify
```

Si ya cuenta con Chromium/Chrome instalado localmente (por ejemplo `/usr/bin/google-chrome`), `dashboard/tests/verify.mjs` acepta la variable opcional `CHROME_PATH`:

```bash
BASE_PATH=/pasajes-y-vuelos/ CHROME_PATH=/usr/bin/google-chrome npm run verify
```

---

## 6. Workflows CI/CD separados y configuración de GitHub Pages

La automatización se divide en dos workflows independientes con permisos mínimos:

1. **`.github/workflows/pipeline.yml`** (`schedule: "0 */12 * * *"` y `workflow_dispatch`; permisos `contents: write`; concurrencia `pipeline-etl`):
   - Ejecuta `uv sync --frozen --no-dev` y `uv run --no-sync python -m pasajes_y_vuelos pipeline --merge-existing --skip-kaggle`.
   - Aplica todas las puertas estrictas ODKN v0.4 y OKF v0.3 (`odkn validate`, `odkn check-crosswalk`, `odkn schema-index --check`, `odkn pack` + `odkn verify` y `validate.py --strict`) antes de publicar.
   - Sube `data/processed` a Kaggle (`sociest/transporte`) únicamente si existen credenciales (`KAGGLE_API_TOKEN` o `KAGGLE_USERNAME`/`KAGGLE_KEY`), omitiendo el paso sin error en caso contrario.
   - Si la ejecución ocurre sobre `refs/heads/main` y existen cambios en `data/processed` o `knowledge`, realiza commit y `git push` únicamente sobre esas rutas curadas.
2. **`.github/workflows/deploy-pages.yml`** (`push` a `main`, `pull_request` a `main` y `workflow_dispatch`; permisos `contents: read`, `pages: write`, `id-token: write`; concurrencia `pages`):
   - Sincroniza `dashboard/public/data/` en modo lectura desde la raíz, instala Node 22 (`npm ci`), compila Astro 5 con `SITE_URL` y `BASE_PATH: /${{ github.event.repository.name }}/` y ejecuta la verificación Playwright (`npm run verify`) tanto en `main` como en Pull Requests.
   - Copia `knowledge/` a `dashboard/dist/knowledge` y garantiza `dashboard/dist/.nojekyll` para conservar `_assets/` y `knowledge/.odkn/`.
   - Despliega mediante `actions/configure-pages@v5`, `actions/upload-pages-artifact@v3` y `actions/deploy-pages@v4` (omitido en eventos `pull_request`).

### Configuración requerida en GitHub Pages (`build_type: workflow`)

Para activar la publicación oficial del explorador y del paquete ODKN:

1. Abra **Settings → Pages → Build and deployment → Source** en el repositorio de GitHub.
2. Seleccione **GitHub Actions** (`build_type: workflow`).

URLs resultantes tras el despliegue:

- Explorador editorial: `https://andres-chirinos.github.io/pasajes-y-vuelos/`
- Paquete ODKN: `https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/`

> **Nota anti-recursión de `GITHUB_TOKEN`:** por diseño de seguridad de GitHub Actions, los commits enviados a `main` por `pipeline.yml` usando el `GITHUB_TOKEN` integrado no disparan automáticamente el evento `on: push` de `deploy-pages.yml`. Para republicar inmediatamente tras una actualización programada de datos, ejecute `deploy-pages.yml` manualmente mediante `workflow_dispatch` (o en el siguiente push humano a `main`).

---

## 7. Registro de federación para `datos-bo/bundles.yaml`

Bloque listo para registrar el paquete `knowledge/` en el catálogo federado `datos-bo/bundles.yaml` (`schema_version: 1`). Sustituya `<PINNED_40_HEX_COMMIT_SHA>` por el SHA de 40 caracteres hexadecimales del commit en `main` tras fusionar los cambios:

```yaml
- id: pasajes-y-vuelos
  title: Pasajes Terrestres y Vuelos de Bolivia (NAABOL / ATT / DGAC / TodoPasaje)
  repo: https://github.com/andres-chirinos/pasajes-y-vuelos.git
  sha: "<PINNED_40_HEX_COMMIT_SHA>"
  subpath: knowledge
  status: active
  max_size_mb: 50
  attributions:
    - name: NAABOL / ATT / DGAC / TodoPasaje
      role: publisher
      uri: https://fids.naabol.gob.bo/
    - name: Andres Chirinos
      role: curator
      uri: https://github.com/andres-chirinos/pasajes-y-vuelos
  notes: >-
    Paquete ODKN v0.4 / OKF v0.3 (TLP:CLEAR) de vuelos (FIDS NAABOL), pasajes
    interdepartamentales (TodoPasaje) y referencias tarifarias oficiales (TMR+DUA
    DGAC/NAABOL y Bandas Tarifarias ATT-DJ-RAR-TR LP 32 2025), con clasificaciones,
    crosswalks XKOS a datos-bo/ine-dpa (incluyendo cuarentena explícita 1:0) y
    cómputos DuckDB sancionables
    (base_uri: https://andres-chirinos.github.io/pasajes-y-vuelos/knowledge/).
```
