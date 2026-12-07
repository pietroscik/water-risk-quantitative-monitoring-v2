# Dizionario Dati Canonico (Fase 0 — Revisione Audit 2)

Questo dizionario definisce gli schemi fondamentali condivisi da tutta la pipeline `v2`, allineati a `config/geography.yaml`, `config/model_config.yaml` e `src/water_risk/contracts.py`.

## 1. Chiavi geografiche canoniche (gerarchia amministrativa e idrografica separate)

Il modello geografico distingue rigorosamente **regione**, **distretto idrografico**, **bacino** e **sottobacino** senza mai usare etichette composite ambigue (es. una regione può appartenere a più distretti).

### 1.1 Gerarchia amministrativa (`ISTAT_2025`)
| Campo | Tipo | Descrizione | Esempio / Dominio |
|---|---|---|---|
| `geo_vintage` | `str` | Anno di riferimento ufficiale ISTAT dei confini amministrativi | `"ISTAT_2025"` |
| `cod_reg` | `str` (2 cifre, zero-padded) | Codice **Regione** (NUTS-2 ISTAT) | `"08"` (Emilia-Romagna; interseca `ITB`, `ITC`, `ITE`) |
| `cod_prov` | `str` (3 cifre, zero-padded) | Codice **Provincia / Città Metropolitana** (NUTS-3 ISTAT) | `"037"` (Bologna) |
| `pro_com` | `str` (6 cifre, zero-padded) | Codice univoco **Comune** ISTAT (LAU) | `"037006"` (Bologna) |
| `belfiore_code` | `str` (4 caratteri) | Codice catastale comunale (usato da OMI AdE), mappato ufficialmente a `pro_com` | `"A944"` |

### 1.2 Gerarchia idrografica (art. 64 D.Lgs. 152/2006 — L. 221/2015 / WISE-EEA)
| Campo | Tipo | Descrizione | Esempio / Dominio |
|---|---|---|---|
| `district_id` | `str` | Codice ufficiale WISE/EEA dei **7 Distretti Idrografici vigenti** | `"ITA"`, `"ITB"`, `"ITC"`, `"ITE"`, `"ITF"`, `"ITG"`, `"ITH"` *(storico `ITD` Serchio confluito in `ITC`; `ITN` è prefisso sottobacini, non RBD)* |
| `basin_id` | `str` | Identificativo univoco del **Bacino idrografico** principale all'interno del distretto | `"ITB_PO"`, `"ITB_RENO"`, `"ITC_ARNO"` |
| `subbasin_id` | `str` | Identificativo univoco del **Sottobacino idrografico** elementare (unità sperimentale pilota e supporto fisico) | `"ITB_SECCHIA"`, `"ITB_PANARO"`, `"ITN001"` |

## 2. Schema Crosswalk specifico per variabile (`CrosswalkWeightRow`)

| Campo | Tipo | Descrizione |
|---|---|---|
| `source_unit_id` | `str` | Unità di origine (es. `pro_com`, `subbasin_id`, cella griglia, zona OMI) |
| `target_unit_id` | `str` | Unità di destinazione (es. intersezione atomica `LAU × Sottobacino`) |
| `weight` | `float` in $[0, 1]$ | Peso normalizzato (non negativo, finito) |
| `variable_profile` | `str` | Profilo censito in `config/geography.yaml` (es. `economic_enterprise_exposure_asia`) |
| `weight_basis` | `enum` (`CrosswalkWeightBasis`) | `area`, `hydrological_contributing_area`, `flood_hazard_polygon_area`, `population_census_cells`, `residential_commercial_built_up_area`, `industrial_commercial_land_cover`, `agricultural_land_cover_area` |
| `support_value` | `float` $\ge 0$ *(opzionale nel row base, obbligatorio nel check fisico)* | Misura reale del supporto fisico/economico sottostante nella cella di intersezione (es. $m^2$ edificati, abitanti censuari, $m^2$ produttivi); se `support_value == 0`, il peso **deve** essere `0.0` |

## 3. Schema Manifest di Provenienza (`DatasetProvenance`)

Ogni dataset in `data/raw/`, `data/intermediate/` e `data/processed/` richiede un file adiacente `<filename>.manifest.json`:

| Campo | Obbligatorio | Tipo | Vincoli |
|---|---|---|---|
| `dataset_id` | Sì | `str` | Non vuoto |
| `source_id` | Sì | `str` | Per dati empirici deve esistere in `config/sources.yaml` |
| `data_origin` | Sì | `enum` (`DataOrigin`) | `empirical_official` oppure `synthetic_test_fixture` (vietato in pipeline empirica) |
| `epistemic_class` | Sì | `enum` (`EpistemicClass`) | `DIRECT_OBSERVATION`, `OFFICIAL_DERIVED_PRODUCT`, `MODELLED_INDICATOR`, `STATISTICAL_ESTIMATE`, `SIMULATION_OR_SCENARIO` |
| `url` | Sì | `str` | URL ufficiale della fonte |
| `acquired_at_utc` | Sì | `str` (ISO-8601 UTC) | Deve terminare con `Z` o `+00:00` |
| `reference_period` | Sì | `str` | Periodo coperto dai dati (es. `"1991-2020"`, `"2026-S1"`) |
| `license` | Sì | `str` | Licenza ufficiale |
| `sha256` | Sì | `str` (64 hex) | Hash SHA-256 del file dati (verificato byte-per-byte) |
| `version` | Sì | `str` | Versione/edizione ufficiale |
| `transformations` | Sì | `list[str]` | **Obbligatoriamente vuoto (`[]`) per `data/raw/`**; elenco ordinato per `intermediate/` e `processed/` |

## 4. Schema Copertura (`CoverageReport`) e Dato Mancante (`ExplicitMissingState`)

### `CoverageReport`
| Campo | Tipo | Vincoli |
|---|---|---|
| `scope` | `enum` (`PublicationScope`) | `pilot`, `regional`, `district`, `national` |
| `driver_id` | `str` | Driver censito in `config/model_config.yaml` |
| `lau_covered_pct` | `float` | Finito in $[0, 100]$ |
| `population_covered_pct` | `float` | Finito in $[0, 100]$ |
| `districts_covered_count` | `int` | Intero in $[0, 7]$ |
| `temporal_years_covered` | `int` | Intero $\ge 0$ |
| `missing_states` | `list[ExplicitMissingState]` | Dichiarazione esplicita di ogni lacuna |

### `ExplicitMissingState`
| Campo | Tipo | Vincoli |
|---|---|---|
| `source_id` | `str` | Non vuoto |
| `reason_code` | `enum` (`MissingReasonCode`) | `SOURCE_UNAVAILABLE`, `AUTH_REQUIRED`, `SPATIAL_GAP`, `TEMPORAL_GAP`, `LICENSE_RESTRICTED`, `NOT_YET_ACQUIRED`, `SENTINEL_MISSING` |
| `affected_units` | `list[str]` | Almeno un'unità non vuota |
| `detail` | `str` | Spiegazione verificabile (nessun fallback silenzioso) |
