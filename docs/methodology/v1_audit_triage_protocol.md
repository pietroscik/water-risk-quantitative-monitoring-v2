# Protocollo e Registro di Audit e Triage `v1 → v2`

Questo documento registra l'audit effettivo in sola lettura del repository congelato **`v1`** (`https://github.com/pietroscik/water-risk-quantitative-monitoring.git`) e classifica ogni componente rispetto all'architettura **`v2`** (`water-risk-quantitative-monitoring-v2`).

> **Principio cardine:** nessuna riga di codice, configurazione o dataset di `v1` entra in `v2` per copia automatica. Il repository `v1` resta congelato e inviolato. Ogni componente classificato `SALVAGE` o `REFACTOR` può entrare in `v2` solo nella fase di competenza, superando i gate e i contratti di integrità v2.

---

## 1. Stato dell'audit `v1`

- **Repository `v1` ispezionato:** `https://github.com/pietroscik/water-risk-quantitative-monitoring.git` (clone in sola lettura, nessuna modifica effettuata su `v1`).
- **Perimetro ispezionato:** tutti i 28 moduli Python in `water_risk/`, `config.yaml`, `pyproject.toml`, `.github/workflows/pytest.yml`, `data/national/DATA_PROVENANCE.json`, `data/external/`, `docs/model-risk-provenance.md`, `output_national/`, `tests/`, `notebooks/`.
- **Sintesi diagnostica del v1:** `v1` mostra cura crescente verso la tracciabilità delle run (es. `verify_integrity.py`, `run_manifest.py`, `provenance.py`, doppio hash pre/post esecuzione) e contiene parser utili per schemi ufficiali reali (`OMI`, `Catasto 2025`, `ISTAT ASIA SDMX`). Tuttavia la sua pipeline dati ed esecutiva viola sistematicamente i principi v2:
  1. dati sintetici integrati nel package di produzione (`data.py`, `benchmark.py`) ed eseguiti di default dalla CLI;
  2. fallback silenziosi sui missing (`-1 → 0.0` in ISPRA, `-9999 → 0.0` in Aqueduct, `fillna(0.0)`, `450_000 EUR/UL`, media OMI provinciale/nazionale silenziosa);
  3. raccordo geografico riduttivo basato solo sul centroide comunale (`ST_Intersects(centroid_4326, aq.geom)`) + fallback `nearest-basin` fino a `0.25°` e scarto silenzioso di ~380 comuni (`WHERE n_imprese_tot > 0`, 7.516 comuni su ~7.896);
  4. errori reali di codifica geografica in `exposure_calibration.py` (`COD_PROV_TO_SIGLA` con sigle errate come `068→CB`, `070→IS`, `071→CB`, `078→PZ`, `108→SS`; `NUTS3_TO_ISTAT` con codici duplicati `066` e `082`);
  5. confusione semantica ed epistemica: `figures.py` etichetta `drr_score` come *"rischio alluvione"* (è *Drought Risk*) e `gtd_score` come *"rischio totale"* (è *Groundwater Table Decline*); `glm_pricing.py` stima un GLM Tweedie sull'`aal_eur` simulato (non su sinistri osservati); `loss_engine.py`, `aal.py`, `montecarlo.py`, `scenarios.py` costruiscono perdite nazionali (`VaR 99,5% = 37,5 Mld EUR`) senza serie storiche di danni osservati.

---

## 2. Categorie di classificazione

| Esito | Significato | Azione ammessa in v2 |
|---|---|---|
| `SALVAGE` | Componente concettualmente pulito e riutilizzabile quasi invariato | Porting selettivo nella fase competente, con test unitari e allineamento ai contratti v2 |
| `REFACTOR` | Logica o conoscenza di dominio/schema utile, ma accoppiata a fallback silenziosi, bug o struttura v1 | Riscrittura pulita nel modulo v2 corrispondente eliminando ogni fallback silenzioso e bug |
| `QUARANTINE` | Componente statistico/attuariale ben costruito ma prematuro rispetto allo stato empirico attuale | Congelato in v1; riesaminabile **solo** dopo il superamento dei Gate di Fase 3–4 |
| `DROP` | Generatori sintetici in produzione, proxy arbitrari non calibrati, dataset derivati contaminati da fallback silenziosi | Escluso definitivamente da v2 |

---

## 3. Registro completo di Audit e Triage `v1 → v2`

### 3.1 Moduli Python (`water_risk/`)

| Componente `v1` | Ruolo in `v1` | Criticità riscontrate | Classificazione | Destinazione `v2` | Gate richiesto |
|---|---|---|---|---|---|
| `water_risk/verify_integrity.py` | Verifica SHA-256 dataset/config/output, commit git, record runtime/storici | Accoppiato rigidamente a `output_national/` e `config.yaml` v1; pattern di controllo doppio hash pre/post molto solido | `REFACTOR` | `src/water_risk/validation/` | Fase 1–2 |
| `water_risk/run_manifest.py` | Manifest canonico e record runtime immutabili (`execution_id`, `working_tree_clean`, `promotion_blocked`) | Contiene `CANONICAL_RUN_CODE_COMMIT` hardcoded, accoppiato a KPI Monte Carlo v1 | `REFACTOR` | `src/water_risk/reporting/` | Fase 1–2 |
| `water_risk/provenance.py` | Generazione matrice provenance parametri (`config.yaml` → CSV/MD) | Tassonomia epistemica incompleta e testi hardcoded legati al modello v1 | `REFACTOR` | `src/water_risk/reporting/` | Fase 2–3 |
| `water_risk/fetch_real_data.py` | Download HTTP controllato (`download_checked`, blocco pagine HTML errore), `sha256_of`, conversione Overpass JSON → GeoJSON | Accoppiato a `PILOT_DISTRICTS` v1 e OSM Overpass; manca schema manifest v2 completo | `REFACTOR` | `src/water_risk/acquisition/` | Fase 1 |
| `water_risk/exposure_calibration.py` | Parser OMI (`QI_20261`), Catasto 2025 (`Tabelle2025.zip`), ISTAT ASIA SDMX (`ASIAULP_1/2`) + calcolo esposizione | **Bug critici** in `COD_PROV_TO_SIGLA` e duplicati in `NUTS3_TO_ISTAT`; fallback silenziosi (`450k`, medie OMI, `fillna(0)`); formula arbitraria `0.4 + 0.6 * omi_ratio` e `1 + 0.1 * catasto_d`. I soli parser di formato CSV/SDMX sono preziosi | `REFACTOR` *(solo parser)* / `DROP` *(formule & tabelle province hardcoded)* | `src/water_risk/ingestion/` (parser) + `src/water_risk/exposure/` | Fase 2–3 |
| `water_risk/spatial_etl.py` | Spatial join DuckDB su area pilota (OSM × ISPRA P1/P2/P3 nette × Aqueduct × EMS) | Buona logica per quote mutualmente esclusive P3/P2/P1, ma join su centroide per Aqueduct, `fillna(0)`, proxy hardcoded `2500 EUR/m2`, `soil_beta=0.25`, `vulnerabilita=1.0` | `REFACTOR` *(solo logica quote nette P3/P2/P1)* | `src/water_risk/geography/` | Fase 2 |
| `water_risk/national_etl.py` | Costruzione `italy_municipal_water_risk.parquet` (ISPRA + ISTAT + Aqueduct) | Coercizione silenziosa `-1 → 0.0` e `-9999 → 0.0`; join centroide + fallback `nearest-basin` `0.25°`; drop silenzioso comuni con `n_imprese_tot == 0`; proxy `450k/UL` e `12 m3/kEUR` | `DROP` *(sostituire da zero con crosswalk multi-variabile v2)* | `src/water_risk/geography/` + `ingestion/` | Fase 2 |
| `water_risk/pilots.py` | Definizione distretti pilota (`emilia_romagna`, `campania`) e metadati fonti | Bbox rettangolari approssimativi al posto di confini ufficiali Distretto/Regione; mescola fonti e config in codice Python | `REFACTOR` *(in `config/geography.yaml` e `config/sources.yaml`)* | `config/` | Fase 0–1 |
| `water_risk/settings.py` | Loader YAML per `config.yaml` | Minimalista; privo di validazione schema e governance | `REFACTOR` | `src/water_risk/contracts.py` | Fase 0 |
| `water_risk/config.py` | Costanti Python duplicate rispetto a `config.yaml` (pesi scoring, `DEPTH_MATRIX_M`, JRC, parametri MC) | Duplicazione pericolosa tra `config.py` e `config.yaml` (rischio drift silenzioso); assunzioni mischiate a curve JRC | `DROP` *(curve JRC solo come dato versionato `MODELLED_INDICATOR` in Fase 3)* | `config/` | Fase 3 |
| `water_risk/damage.py` | Interpolazione lineare curve depth-damage JRC (Huizinga et al. 2017) | Fallback silenzioso a `DEFAULT_ASSET_CLASS = "industrial"` per classi sconosciute; manca marcatura epistemica (`MODELLED_INDICATOR`) | `SALVAGE` *(previa rimozione fallback silenzioso e tagging epistemico)* | `src/water_risk/vulnerability/` | Fase 3 |
| `water_risk/validation_mc.py` | Intervalli di confidenza del VaR via statistiche d'ordine binomiali (`var995_order_statistic_ci`) ed ES esatto (`es_tail`) | Funzioni statistiche matematicamente corrette; il runner `run_mc_stability` è però legato al parquet e al MC v1 | `QUARANTINE` *(utility statistiche recuperabili in Fase 5–6)* | `src/water_risk/validation/` | Fase 5–6 |
| `water_risk/aal.py` | Integrazione a trapezi curva EP e perdite per scenario (`P3/P2/P1`) | Basato su `DEPTH_MATRIX_M` e `TR_CODA=1000` interamente assunti, non su tiranti o perdite osservate | `QUARANTINE` *(solo integrazione numerica EP riutilizzabile dopo Fase 4)* | `src/water_risk/losses/` | Fase 4–5 |
| `water_risk/montecarlo.py` | Copula Student-t gerarchica / Gaussiana CRN, convergenza e sensitivity | Parametri di dipendenza (`rho_macro=0.15`, `rho_basin=0.75`, `df_t=5`) totalmente non stimati empiricamente; `factorize_basins` fa `fillna(-1)` | `QUARANTINE` | `src/water_risk/dependence/` + `aggregation/` | Fase 4–5 |
| `water_risk/euler.py` | Allocazione di Euler two-pass CRN sul TVaR 99,5% | Implementazione numerica pulita (two-pass memory-safe), ma dipendente dal MC non calibrato | `QUARANTINE` | `src/water_risk/aggregation/` | Fase 5 |
| `water_risk/ppp.py` | Risk layering PPP (Impresa / Cat XL / Backstop Stato) e trigger parametrico | Soglie fisse in EUR (`2/15 Mld`) applicate a perdite non calibrate empiricamente | `QUARANTINE` | `src/water_risk/aggregation/` | Fase 5 |
| `water_risk/scenarios.py` | Stress test non stazionario + regime switching SPI (`lambda_freq`, `spi_shift`, `soil_beta`) | Parametrizzazione stilizzata non estratta da dati CMIP6/EURO-CORDEX né calibrata su serie storiche | `QUARANTINE` | `src/water_risk/aggregation/` | Fase 5 |
| `water_risk/model_risk_decomposition.py` | Tabella unificata spread relativo del VaR tra dimensioni di incertezza | Concetto metodologico utile, ma con `BASELINE_VAR995_EUR = 37.50e9` hardcoded e legato ai CSV v1 | `QUARANTINE` | `src/water_risk/reporting/` | Fase 6 |
| `water_risk/bayesian.py` | Aggiornamento Beta-Binomiale AEP con osservazioni SAR/EMS | `prior_strength=10.0` assunto; `fillna(0)` su eventi e `fillna(10)` sugli anni; forza mapping discreto su `ISPRA_H_SCORES` | `QUARANTINE` | `src/water_risk/hazards/` | Fase 3–4 |
| `water_risk/exposure_sensitivity.py` | Sensitivity su valore unitario `450k` e CV log-normale | Accoppiato al MC v1 e alla derivazione inversa `asset_value_eur / 450k` | `QUARANTINE` | `src/water_risk/validation/` | Fase 5–6 |
| `water_risk/scoring.py` | Score composito non compensativo (`0.55*H + 0.45*C`, floor `0.80`) | Mescola pericolosità acuta, stress cronico e vulnerabilità in un punteggio adimensionale arbitrario `[0, 5]` con `fillna(0.0)` | `DROP` | — | — |
| `water_risk/loss_engine.py` | Shock stock + flusso Business Interruption (`DOWNTIME_DAYS_PER_SCORE=2.0`, `DAILY_MARGIN_FRAC=0.0008`, `ALT_WATER_COST=2.5`) | Formula interamente arbitraria e non calibrata; somma `loss_stock_p1_eur + loss_flow_eur` mescolando perdita da evento estremo `P1` e perdita annua attesa BI | `DROP` | — | — |
| `water_risk/glm_pricing.py` | GLM Tweedie + Two-Part Hurdle su `aal_eur` | Stima un modello di pricing su `aal_eur` deterministico generato dal modello stesso (non su sinistri osservati); bug chiave duplicata `"n_active"` | `DROP` | — | — |
| `water_risk/data.py` | Generatore di portafoglio sintetico (`60` asset) dentro il package di produzione | Viola la Regola 1 (codice sintetico dentro `src/` di produzione) | `DROP` | — *(solo piccole fixture isolate in `data/synthetic/` per test)* | — |
| `water_risk/benchmark.py` | Generatore sintetico `800` asset su 15 bacini con coordinate/valori casuali | Viola la Regola 1 (generatore sintetico nel package principale) | `DROP` | — | — |
| `water_risk/cli.py` | Orchestratore monolitico end-to-end | Esegue di default dati sintetici, lancia scoring + AAL + MC + Euler + stress + PPP in blocco senza alcun gate di validazione per driver | `DROP` | — *(nuova CLI modulare per fase in v2)* | — |
| `water_risk/figures.py` | Generazione 5 figure del paper (`300 DPI`) | **Errore semantico grave** nelle etichette: `drr_score` descritto come *"rischio alluvione"* (è siccità) e `gtd_score` come *"rischio totale"* (è declino falde); accoppiato ai CSV v1 | `DROP` *(salvare solo scelta palette Okabe-Ito in Fase 6)* | `src/water_risk/reporting/` | Fase 6 |
| `water_risk/__init__.py` | Esportazione piatta di costanti e funzioni MC v1 | Espone costanti hardcoded e modelli non validati come API pubblica | `DROP` | — | — |

### 3.2 Dati, configurazioni, CI, test e documentazione in `v1`

| Artefatto `v1` | Classificazione | Motivazione |
|---|---|---|
| `data/external/asia_istat_api_2024_183_285_DF_DICA_ASIAULP_1.csv` & `_2.csv` | `SALVAGE` *(come riferimento di schema in Fase 1; ri-acquisire via API SDMX con manifest v2)* | File ufficiali ISTAT ASIA 2024 reali con SHA-256 registrato; in v2 vanno acquisiti in `data/raw/` tramite downloader riproducibile con manifest completo |
| `data/external/Tabelle2025.zip` | `SALVAGE` *(fonte ufficiale aggiuntiva da censire per Fase 1)* | Statistiche Catastali 2025 ufficiali AdE; utile integrazione per l'esposizione economica (non presente tra le 19 fonti iniziali) |
| `data/external/QI_20261_VALORI_slim.csv` | `QUARANTINE` | Estratto derivato (`slim`) dal file raw `QI_20261_VALORI.csv` (non in repo); in v2 occorre partire dal raw originale con trasformazione documentata `raw → intermediate` |
| `data/national/italy_municipal_water_risk.parquet` | `DROP` | Contaminato da fallback silenziosi (`-1→0`, `-9999→0`, nearest-basin, 7.516 comuni, `450k/UL`) |
| `config.yaml` | `DROP` | Mescola parametri di scoring, tiranti proxy, MC, scenari climatici e stock capitale in un unico file non validato |
| `.github/workflows/pytest.yml` | `REFACTOR` | Buona struttura a due job (`test` + `test-geo` con dipendenze geospaziali complete), da adattare ai Phase Gate v2 senza smoke-test sintetici della CLI |
| `tests/test_provenance.py`, `tests/test_overpass_conversion.py` | `REFACTOR` | Pattern di test utili per integrità manifest e parser Overpass |
| Restanti `tests/` (`test_montecarlo.py`, `test_glm_pricing.py`, `test_scoring.py`, ecc.) | `QUARANTINE` / `DROP` | Legati ai moduli quarantinati o scartati di `v1` |
| `output_national/*`, `docs/working_paper.*`, `docs/RELEASE_v1.0.0.md`, `notebooks/*` | `QUARANTINE` *(archivio storico in `v1`)* | Documentazione e output della versione congelata `v1`; non importare in `v2` |
