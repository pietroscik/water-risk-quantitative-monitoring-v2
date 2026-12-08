# Consolidamento Documentale e Semantico — Gate 1.3 (Linea A)

> **Ambito vincolante:** questo documento consolida semantica, unità geografiche, CRS nativi, limitazioni, incompatibilità (distinte in quattro livelli) e operazioni rinviate delle fonti territoriali e di pericolosità acquisite nel Gate 1.3, sulla base del congelamento tecnico di Fase 1 (commit **`6be5b77`** / baseline tecnica **`8a26ee1`**). **Non** produce indicatori economici, **non** esegue crosswalk né disaggregazioni ASIA e **non** promuove alcuna fonte a `dataset_verified: true` (`0/22`, `scientific_data_or_model_approved: false`).

La separazione documentata qui sotto è resa vincolante anche a livello programmatico nei contratti e nelle procedure di elaborazione tramite:
- registro machine-readable: `config/gate13_semantic_registry.yaml` (`schema_version: 1.1.0`);
- contratti eseguibili di separazione: `src/water_risk/validation/semantic_contracts.py` (`Gate13SemanticRegistry`, `CompatibilityTier`, `ExplicitCrsTransformRecord`, `SemanticContractError`, `DeferredOperationError`).

---

## 0. Tassonomia a quattro livelli di incompatibilità e compatibilità

| Livello (`CompatibilityTier`) | Significato operativo | Esempi nel Gate 1.3 |
| --- | --- | --- |
| **`ABSOLUTE_INCOMPATIBILITY`** | Incompatibilità semantica o fisica **non superabile** tramite riproiezione o trasformazione geometrica. | Rendita catastale provinciale usata come valore assicurato; censimento residenziale usato per allocare unità produttive ASIA; fusione diretta ISPRA `v. 5.0` + PGRA ARPAE; somma diretta alluvioni + frane; facce `(0,0,0)` interpretate come rischio nullo. |
| **`DIRECT_JOIN_INCOMPATIBILITY`** | Incompatibilità di granularità o supporto geografico: vieta il join diretto anche in presenza di codici o nomi coincidenti. | `NUTS3 × Cap/NonCap` (Catasto AdE) vs `LAU` (ASIA) o bacino; `LAU` (Consumo di Suolo tabelle) vs bacino/pericolosità; `RASTER_10M_PIXEL` vs `LAU`. Richiede crosswalk validato in Gate 2. |
| **`CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED`** | Compatibilità subordinata a una trasformazione CRS **esplicita, registrata e verificata dalla libreria** (`ExplicitCrsTransformRecord`). | Overlay tra dataset spaziali in CRS nativi differenti (`EPSG:4326`, `EPSG:32632`, `IGNF:ETRS89LAEA`, `EPSG:3035`). |
| **`SCIENTIFICALLY_UNAPPROVED_DEFERRED`** | Operazione bloccata fino al superamento dei gate richiesti e all'approvazione scientifica (`scientific_data_or_model_approved: true`). | Crosswalk `LAU × Sottobacino`, disaggregazione ASIA, stima valori economici/assicurati, aggregazione multi-rischio, modellazione perdite `AAL/VaR/TVaR/JRC`. |

---

## 1. Matrice fonte–variabile–unità geografica

Le specifiche seguenti derivano dall'ispezione diretta in sola lettura degli schemi e dei metadati dei file raw acquisiti su disco (nessuna trasformazione, nessun crosswalk, nessuna stima).

### 1.1 Verifica empirica del CRS `IGNF:ETRS89LAEA` vs `EPSG:3035`

L'ispezione diretta dei GeoTIFF ISPRA classe `111` con `rasterio` e `pyproj 3.7.2` ha dimostrato che **`IGNF:ETRS89LAEA` NON deve mai essere presunto equivalente a `EPSG:3035`**:
- `pyproj.CRS.from_user_input("IGNF:ETRS89LAEA")` è riconosciuto dalla libreria con authority `('IGNF', 'ETRS89LAEA')`.
- L'ordine nativo degli assi è **`(Easting, Northing)`** in `IGNF:ETRS89LAEA`, ma **`(Northing, Easting)`** in `EPSG:3035`.
- `pyproj.CRS.equals()` restituisce **`False`** tra `IGNF:ETRS89LAEA` e `EPSG:3035` sia in senso stretto sia con `ignore_axis_order=True`.
- Una trasformazione con assi nativi (`always_xy=False`) scambia le coordinate; pertanto ogni passaggio da `IGNF:ETRS89LAEA` a `EPSG:3035` richiede un `ExplicitCrsTransformRecord` esplicito, registrato e con politica d'assi verificata (`always_xy=True`).

### 1.2 Fonti territoriali e di esposizione (6 gruppi Linea A — 21 manifest)

| Chiave contratto | Fonte (`source_id`) | Variabili osservate su disco | Unità geografica e CRS nativo | Copertura spaziale e temporale | Unità di misura e risoluzione | Utilizzi consentiti |
| --- | --- | --- | --- | --- | --- | --- |
| `corine_clc2018` | **CORINE CLC 2018 L3** (`VULN_CLC_ISPRA_LAND`, 2 manifest) | `clc18`, `geometry` | Poligoni copertura del suolo (`POLYGON_LAND_COVER_PATCH`); **`EPSG:4326`** *(trasformazione esplicita e registrata verso `EPSG:3035` obbligatoria)* | Piloti Secchia (`811` poligoni, `25` classi L3) e Ombrone (`1.379` poligoni, `23` classi L3); anno `2018` | Codice categorico L3 (adimensionale); MMU `25 ha`, larghezza min `100 m` (scala `1:100.000`) | Contesto territoriale, inventario classi d'uso del suolo, screening macro-aree a MMU `25 ha` |
| `ispra_consumo_suolo_tables` | **ISPRA / SNPA Consumo di Suolo — Tabelle** (`VULN_CLC_ISPRA_LAND`, 2 manifest) | `csuolo1_06..24`, `csuolo4_24`, `csuolo8_12..24`; fogli SNPA `Incremento netto/lordo`, `Ripristino` | Aggregato amministrativo comunale **`LAU_MUNICIPALITY`** (`PRO_COM`) + fogli `NUTS3`/`NUTS2` in XLSX; tabellare senza geometria (`NONE_TABULAR_LAU_KEY`) | `98` comuni intersecanti i piloti (`2006–2024`, JSON) + `7.896` comuni italiani (`2006–2025`, XLSX SNPA) | Ettari (`ha`), ettari/anno (`ha`), percentuale (`%`) su superficie comunale | Contesto comunale del consumo di suolo, audit serie temporali LAU, benchmark amministrativo |
| `ispra_raster_class_111` | **ISPRA Raster Consumo di Suolo Classe 111** (`VULN_CLC_ISPRA_LAND`, 5 manifest) | `band_1_class_111` (solo edifici permanentemente impermeabilizzati) | Griglia raster **`RASTER_10M_PIXEL`**; **`IGNF:ETRS89LAEA`** *(NON identico a `EPSG:3035`: ordine assi opposto, `equals() == False`)* | Ombrone (`2` strisce: `7368×3800`, `7368×3730` px) e Secchia (`3` strisce: `6574×3800`, `6574×3800`, `6574×906` px); anno `2022` (`v4.1`) | Pixel `10,0 m × 10,0 m` (`100 m²/pixel`), `uint8`, `nodata = 0` | Mappatura impronta edifici permanenti, futuro supporto fisico candidato per crosswalk Gate 2, audit distribuzione edificato |
| `istat_census_2021_and_popres` | **ISTAT Censimento 2021 e Popolazione Residente** (`EXP_ISTAT_CENSUS_ACCOUNTS`, 7 manifest) | `POP21`, `FAM21`, `ABI21`, `EDI21` (sezioni 2021); `OBS_VALUE` con `DATA_TYPE=JAN` (SDMX `IT1:22_289`) | Sezioni di censimento `SEZ21_ID` + comunale `LAU` (`CENSUS_SECTION_SEZ21_AND_LAU`); **`EPSG:32632`** *(UTM 32N — trasformazione esplicita e registrata verso `EPSG:3035`)* | `R03` Lombardia (`99.886` sez.), `R08` Emilia-Romagna (`60.171` sez.), `R09` Toscana (`47.712` sez.) al `2021`; `98` comuni pilota `2021–2026` | Conteggi interi: abitanti, famiglie, abitazioni, edifici censuari | Inventario esposizione residenziale e demografica, audit struttura residenziale sub-comunale, futuro input crosswalk residenziale (post-Gate 2) |
| `istat_asia_ul` | **ISTAT ASIA Unità Locali e Addetti** (`EXP_ISTAT_ASIA`, 4 manifest) | `OBS_VALUE` con `DATA_TYPE=LU` (unità locali) e `DATA_TYPE=LUEMPDAA` (addetti medi annui), estratto totale ATECO `0010` | Aggregato amministrativo comunale **`LAU_MUNICIPALITY`** (`REF_AREA` = `PRO_COM` 6 cifre); tabellare (`NONE_TABULAR_LAU_KEY`) | `98` comuni intersecanti i piloti (`784` righe); anni `2021–2024` | Unità locali (conteggio), addetti medi annui (persone) | Inventario stock produttivo comunale, baseline imprese/addetti a livello LAU, audit completezza comuni pilota |
| `ade_catasto_2025` | **Catasto AdE 2025 (Gruppi A–F, Altro/BCNC)** (`EXP_ADE_CATASTO_2025`, 1 manifest) | `Totale_UIU` / `UIU con/senza rend`, `Totale_Rendita`, `Totale_Superficie_MQ` (A), `Totale_Consistenza_MQ` (C), `Totale_Consistenza_MC` (B), `Totale_Vani` (A) | **`NUTS3_PROVINCE_CAP_SPLIT`** (`Provincia × Capoluogo/NonCapoluogo` — più grossolano sia del LAU sia del bacino); tabellare (`NONE_TABULAR_NUTS3_CAP_KEY`) | Nazionale per Provincia × Cap/NonCap (`7` CSV); stock `2025` | Unità immobiliari (conteggio), **EUR di rendita catastale fiscale**, `m²` (A/C), `m³` (B), `vani` (A) — assenza superfici per D/E/F | Contesto stock catastale provinciale, audit composizione categorie catastali, controllo amministrativo complementare non di mercato |

### 1.3 Riferimenti di pericolosità Gate 1.3 nel registro di incompatibilità

| Chiave contratto | Fonte (`source_id`) | Unità geografica e CRS | Utilizzi consentiti al Gate 1.3 |
| --- | --- | --- | --- |
| `ispra_flood_v5` | ISPRA Mosaicatura Nazionale `v. 5.0 – 2020` (`HAZ_FLUVIAL_IDROGEO`, derivato Ombrone congelato `c031826b...`) | `HAZARD_POLYGON_EPSG3035` (`EPSG:3035`) | Audit integrità topologica e inventario scenari separato dal PGRA regionale |
| `arpae_pgra_3domains` | PGRA ARPAE Emilia-Romagna — 3 domini autonomi `RP`, `RSCM`, `RSP` (`HAZ_FLUVIAL_ABD`) | `HAZARD_POLYGON_EPSG3035` (`EPSG:3035`) | Inventario pericolosità fluviale Secchia a domini separati (`RSP P1` esplicitamente mancante) |
| `pai_frane_2025` | ISPRA PAI Frane 2025 Secchia & Ombrone (`HAZ_FLUVIAL_IDROGEO`, regola `PAI_PRECEDENCE_V1`) | `HAZARD_POLYGON_EPSG3035` (`EPSG:3035`) | Inventario topologico frane separato dalle alluvioni fluviali |

---

## 2. Registro delle limitazioni (cosa NON può essere inferito)

| ID Limitazione | Fonte | Cosa NON può essere inferito | Confine vincolante |
| --- | --- | --- | --- |
| `LIM_CORINE_NO_ENTERPRISES_OR_VALUES` | `corine_clc2018` | Non identifica singole imprese, singoli edifici né valori economici o assicurati. | Solo contesto territoriale e uso del suolo a MMU `25 ha`; vietate inferenze su imprese o valori e vietato il calcolo di aree in `EPSG:4326`. |
| `LIM_ISPRA_CS_LAU_NOT_BASIN` | `ispra_consumo_suolo_tables` | Le statistiche comunali/provinciali/regionali non equivalgono automaticamente alla superficie consumata entro i confini del bacino. | Vietata la somma diretta dei `98` comuni intersecanti come consumo di suolo di bacino. |
| `LIM_ISPRA_111_NOT_TOTAL_CONSUMED_LAND` | `ispra_raster_class_111` | La classe `111` (`10 m`) copre solo gli edifici permanentemente impermeabilizzati, non l'intero consumo di suolo (esclude strade `112`, ferrovie `113`, piazzali `114–126`, consumo reversibile `2xx`), e non distingue destinazione d'uso, altezza/piani o valore; `IGNF:ETRS89LAEA` non è identico a `EPSG:3035`. | Vietato equiparare l'impronta `111` al consumo di suolo totale o presumere equivalenza implicita con `EPSG:3035`. |
| `LIM_ISTAT_CENSUS_NOT_PRODUCTIVE_ALLOCATOR` | `istat_census_2021_and_popres` | Misura esclusivamente esposizione residenziale e demografica (`POP21`, `FAM21`, `ABI21`, `EDI21`, `JAN`); non rappresenta la localizzazione produttiva. | Vietato usare la popolazione o le abitazioni censuarie per allocare unità locali o addetti ASIA. |
| `LIM_ISTAT_ASIA_NOT_DISAGGREGATED` | `istat_asia_ul` | Acquisito al solo livello comunale `LAU` e totale `ATECO 0010`, senza localizzazione sub-comunale, scomposizione settoriale fine o valori monetari. | Vietata la disaggregazione a sottobacini o zone di pericolosità prima di un crosswalk produttivo validato in Gate 2. |
| `LIM_ADE_CATASTO_NON_MARKET_AND_NUTS3` | `ade_catasto_2025` | Contiene stock amministrativo-fiscale (`UIU`, rendita catastale, `m²`/`m³`/`vani` eterogenei per gruppo) aggregato a livello **`Provincia × Capoluogo/NonCapoluogo` (`NUTS3`)**, non comunale e non di mercato. | Vietato convertire la rendita catastale in valore di mercato o assicurato (`ABSOLUTE_INCOMPATIBILITY`), sommare unità eterogenee tra gruppi o eseguire join diretti con `LAU` o bacini. |
| `LIM_ISPRA_FLOOD_000_NOT_DRY` | `ispra_flood_v5` | Le `820` facce `UNMAPPED_NON_SCENARIO_FACE_000` interne al bacino Ombrone attestano solo assenza di mappatura negli scenari `P3/P2/P1`. | Vietata ogni inferenza di assenza di rischio idraulico o suolo asciutto da facce `(0,0,0)`. |

---

## 3. Matrice delle incompatibilità (combinazioni vietate, classificate per livello)

| ID Incompatibilità | Livello (`CompatibilityTier`) | Fonte A | Fonte B | Operazioni vietate | Motivazione tecnica | Prerequisito futuro |
| --- | --- | --- | --- | --- | --- | --- |
| `INCOMPAT_CENSUS_TO_ASIA_ALLOCATION` | `ABSOLUTE_INCOMPATIBILITY` | `istat_census_2021_and_popres` | `istat_asia_ul` | `direct_spatial_allocation`, `weighted_disaggregation`, `direct_exposure_merge` | Il supporto residenziale (`POP21`/`FAM21`/`ABI21`) non riflette la distribuzione spaziale delle unità produttive ASIA, neppure dopo riproiezione. | Gate 2: supporto fisico produttivo dedicato + test MAUP. |
| `INCOMPAT_RASTER111_AS_TOTAL_CS` | `ABSOLUTE_INCOMPATIBILITY` | `ispra_raster_class_111` | `ispra_consumo_suolo_tables` | `direct_substitution`, `direct_ratio_as_total_land_consumption`, `direct_aggregation` | La classe `111` (soli edifici `10 m`) è un sottoinsieme stretto del consumo di suolo totale comunale (`csuolo1_*`) su supporto geografico diverso. | Mantenere grandezze separate; confronto solo su dominio spaziale omogeneo dichiarato. |
| `INCOMPAT_CORINE_TO_ASIA_DIRECT` | `DIRECT_JOIN_INCOMPATIBILITY` | `corine_clc2018` | `istat_asia_ul` | `direct_enterprise_localization`, `direct_insured_value_estimation`, `direct_spatial_allocation` | CORINE (`MMU 25 ha`, `EPSG:4326`) codifica macro-copertura e non consente di localizzare imprese o stimare valori. | Gate 2: crosswalk multi-sorgente validato con sensibilità MAUP. |
| `INCOMPAT_ADE_TO_ASIA_DIRECT_JOIN` | `DIRECT_JOIN_INCOMPATIBILITY` | `ade_catasto_2025` | `istat_asia_ul` | `direct_tabular_join`, `direct_aggregation`, `market_value_imputation` | Granularità incompatibili (`NUTS3 × Cap/NonCap` vs `LAU`) e semantiche incompatibili (stock fiscale vs stock produttivo). | Solo contesto amministrativo `NUTS3`; attendere OMI/valori validati. |
| `INCOMPAT_ADE_TO_CENSUS_DIRECT_JOIN` | `DIRECT_JOIN_INCOMPATIBILITY` | `ade_catasto_2025` | `istat_census_2021_and_popres` | `direct_tabular_join`, `market_value_imputation`, `direct_aggregation` | Granularità incompatibili (`NUTS3 × Cap/NonCap` vs `SEZ21`/`LAU`) e semantica fiscale vs residenziale. | Nessun join diretto; eventuale confronto solo a livello `NUTS3` con non-equivalenza esplicita. |
| `INCOMPAT_ADE_TO_RASTER111_DIRECT` | `ABSOLUTE_INCOMPATIBILITY` | `ade_catasto_2025` | `ispra_raster_class_111` | `direct_value_per_sqm_mapping`, `direct_spatial_allocation`, `market_value_imputation` | Una rendita provinciale non diventa valore economico o assicurato al m² tramite proiezione su pixel `10 m`. | Gate 2 + acquisizione OMI e contratti di valore/vulnerabilità. |
| `INCOMPAT_LAU_CS_TO_ISPRA_FLOOD_DIRECT` | `DIRECT_JOIN_INCOMPATIBILITY` | `ispra_consumo_suolo_tables` | `ispra_flood_v5` | `direct_tabular_join`, `direct_aggregation`, `direct_spatial_allocation` | Le statistiche comunali `LAU` non equivalgono alla superficie nel bacino e non sono unibili per semplice coincidenza di codici/nomi. | Gate 2: crosswalk `LAU × Sottobacino` con supporto spaziale verificato. |
| `INCOMPAT_ISPRA_FLOOD_AND_ARPAE_PGRA` | `ABSOLUTE_INCOMPATIBILITY` | `ispra_flood_v5` | `arpae_pgra_3domains` | `direct_geometry_merge`, `direct_gap_filling`, `direct_aggregation` | Tassonomie, domini (`RP`/`RSCM`/`RSP`), date e procedure di mosaicatura differenti tra prodotto nazionale `2020` e PGRA regionale `2026`. | Mantenere sempre paralleli e separati. |
| `INCOMPAT_FLOOD_AND_LANDSLIDE_SUM` | `ABSOLUTE_INCOMPATIBILITY` | `ispra_flood_v5` | `pai_frane_2025` | `direct_hazard_sum`, `direct_risk_aggregation` | Processi fisici, scale temporali e tassonomie non sommabili direttamente. | Gate 3: validazione indipendente per singolo driver + dipendenza empirica. |
| `INCOMPAT_PGRA_AND_LANDSLIDE_SUM` | `ABSOLUTE_INCOMPATIBILITY` | `arpae_pgra_3domains` | `pai_frane_2025` | `direct_hazard_sum`, `direct_risk_aggregation` | Domini fluviali PGRA e classi di frana PAI non sommabili senza validazione separata per driver. | Gate 3: validazione indipendente per singolo driver. |

---

## 4. Registro delle operazioni rinviate (`SCIENTIFICALLY_UNAPPROVED_DEFERRED`)

| ID Operazione | Categoria | Stato | Gate richiesti prima dello sblocco | Motivazione |
| --- | --- | --- | --- | --- |
| `LAU_TO_SUBBASIN_CROSSWALK` | `spatial_crosswalk` | **`DEFERRED_BLOCKED`** | `GATE_1_2_HYDROMETEO_PER_BASIN`, `GATE_1_3_SEMANTIC_CONSOLIDATION_APPROVED`, `GATE_2_CROSSWALK_AND_MAUP_DESIGN` | Richiede chiusura consolidamento semantico Gate 1.3 e progettazione formale dei pesi fisici con test MAUP (`scale`, `zoning`, `weighting`). |
| `ASIA_PRODUCTIVE_DISAGGREGATION` | `exposure_allocation` | **`DEFERRED_BLOCKED`** | `GATE_1_3_SEMANTIC_CONSOLIDATION_APPROVED`, `GATE_2_CROSSWALK_AND_MAUP_DESIGN` | Vietata ogni allocazione sub-comunale di unità locali/addetti fino alla validazione di un supporto produttivo dedicato (mai popolazione residenziale). |
| `ECONOMIC_AND_INSURED_VALUE_ESTIMATION` | `economic_valuation` | **`DEFERRED_BLOCKED`** | `GATE_1_3_SEMANTIC_CONSOLIDATION_APPROVED`, `GATE_2_CROSSWALK_AND_MAUP_DESIGN`, `EXP_ADE_OMI_ACQUIRED_AND_AUDITED` | Nessuna delle fonti attualmente acquisite contiene valori di mercato, costi di ricostruzione o capitali assicurabili. |
| `MULTI_HAZARD_AND_RISK_AGGREGATION` | `hazard_and_risk_aggregation` | **`DEFERRED_BLOCKED`** | `GATE_1_2_HYDROMETEO_PER_BASIN`, `GATE_3_INDEPENDENT_DRIVER_VALIDATION` | Vietata l'integrazione di pericolosità eterogenee prima della validazione separata di ogni singolo driver. |
| `LOSS_MODELING_AAL_VAR_TVAR_JRC` | `loss_and_actuarial_modeling` | **`DEFERRED_BLOCKED`** | `GATE_3_INDEPENDENT_DRIVER_VALIDATION`, `GATE_4_EMPIRICAL_LOSS_BACKTESTING`, `SCIENTIFIC_DATA_OR_MODEL_APPROVED_TRUE` | Bloccata sia dal registro Gate 1.3 sia dal Gate Fase 0 (`scientific_data_or_model_approved: false`, `dataset_verified: 0/22`). |

---

## 5. I cinque controlli runtime nei contratti e nelle procedure

La separazione delle fonti è applicata a runtime tramite `src/water_risk/validation/semantic_contracts.py` (verificato da `tests/unit/test_gate13_semantic_contracts.py`):

1. **Simmetria delle incompatibilità:** `assert_sources_compatible(A, B, op)` e `assert_sources_compatible(B, A, op)` restituiscono sempre lo stesso esito, lo stesso `rule_id` e lo stesso `CompatibilityTier`.
2. **CRS esplicito e registrato:** qualsiasi overlay spaziale tra CRS nativi differenti (incluso `IGNF:ETRS89LAEA` vs `EPSG:3035`) viene bloccato con `CONDITIONAL_EXPLICIT_TRANSFORM_REQUIRED` se non sono forniti `ExplicitCrsTransformRecord` registrati, verificati dalla libreria e con politica d'assi esplicita. Un record CRS **non supera mai** un'`ABSOLUTE_INCOMPATIBILITY` o una `DIRECT_JOIN_INCOMPATIBILITY`.
3. **Granularità rigorosa:** `assert_direct_spatial_or_tabular_join_allowed` blocca con `DIRECT_JOIN_INCOMPATIBILITY` qualsiasi join tra unità geografiche diverse (`NUTS3 × Cap/NonCap` ↔ `LAU`, `LAU` ↔ bacino/pericolosità, `SEZ21` ↔ `LAU`, `RASTER_10M_PIXEL` ↔ `LAU`), ignorando qualsiasi coincidenza di codici o nomi (`matching_codes_or_names=True`).
4. **Operazioni rinviate fail-closed:** ogni operazione `DEFERRED_BLOCKED` solleva `DeferredOperationError` senza fallback o autorizzazioni implicite; qualsiasi operazione non registrata solleva `SemanticContractError`.
5. **Conservatività su fonti sconosciute (fail-closed):** qualsiasi `source_key` non presente nel registro solleva `SemanticContractError` in ogni metodo (`get_source`, `assert_use_allowed`, `assert_sources_compatible`, `assert_direct_spatial_or_tabular_join_allowed`), anche se confrontata con se stessa. Una fonte sconosciuta non è mai considerata compatibile per default.

---

## 6. Stato invariato dei gate di governance

| Controllo | Stato mantenuto |
| --- | --- |
| Gate 1.1 | `PASS` |
| Gate 1.2 (Linea B — Ombrone & Secchia) | Parzialmente aperto (due percorsi indipendenti) |
| Gate 1.3 (Linea A) | Consolidamento semantico e contrattuale |
| Fonti `dataset_verified` | **`0/22`** |
| `scientific_data_or_model_approved` | **`false`** |
| Modellazione AAL / VaR / TVaR / JRC | Bloccata (`DEFERRED_BLOCKED`) |
| Allocazione ASIA / Crosswalk LAU×Bacino | Bloccati (`DEFERRED_BLOCKED`) |
| Stima esposizione economica e aggregazione dei rischi | Bloccate (`DEFERRED_BLOCKED`) |
