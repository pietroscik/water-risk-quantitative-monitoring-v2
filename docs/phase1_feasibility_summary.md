# Fase 1 — Riepilogo Stato Gate 1.1, 1.2 e 1.3 (aggiornato a 137 manifest)

- **Coppia pilota confermata:** **Secchia (`ITB`, `CODBAC 001086`)** + **Ombrone Grossetano a Sasso d'Ombrone (`ITC`, `TOS01005791`)**; **Sele (`ITF`)** sospeso in stato `pending_institutional_data`.
- **Stato validazione scientifica:** **`0 / 22`** fonti promosse a `dataset_verified: true`; **`scientific_data_or_model_approved: false`**; **`STATION_METADATA_VALIDATED: false`**; nessun modello di perdita o aggregazione implementato.
- **Linea A congelata:** `963dedd` (contratti semantici e GIS); freeze storico di Fase 1 (`72` manifest) preservato immutabilmente in `docs/audits/PHASE1_TECHNICAL_FREEZE_2026-12-08.md`.
- **Ambito metodologico:** due sottobacini consentono di verificare la portabilità della pipeline e di eseguire un confronto esplorativo tra due regimi idroclimatici distinti, ma **non** dimostrano una trasferibilità statistica generalizzabile a scala nazionale.

## 1. Stato individuale dei Gate di Fase 1

| Gate | Stato | Sintesi verificata |
|---|---|---|
| **1.1 Geografico** | **PASS** | Secchia `2.101,53 km²` (`56` comuni toccati / `55` non-sliver `>= 0,01 km²`, `2` sottobacini AdBPo); Ombrone `2.687,66 km²` (`43` comuni, `11` sottobacini annidati SIR Toscana, scarto areale `0,0000%`). |
| **1.2 Ombrone (Linea B1) — acquisizione e anagrafica** | **Completata** (`dbbd599`) | `14` serie giornaliere JSON (`2004–2025`), anagrafica riconciliata programmaticamente dai raw, `2` documenti pubblici SIR (`idro_curve_TOS01005791.csv` valida solo dal `01/01/2025`, `criteri_di_validazione_e_cd.pdf`). `S. Fiora` (`Bacino Fiora`) esclusa dalle `12` interne e conservata in archivio; `Pentolina` rigettata (`27` gg `>= 200 mm` in `P`). |
| **1.2 Ombrone (Linea B1) — validazione metrologica** | **Aperto** | Richiesta formale a 7 punti inviata al SIR Toscana (`servizio.idrologico@regione.toscana.it`, `15/12/2026`) per scale `2004–2024`, misure dirette, zeri idrometrici (`54,46` vs `54,68 m`), storia stazionale, flag `'A'`/`""`, stato `P` e dati a 15'. |
| **1.2 Secchia (Linea B2) — catalogo e adapter v3** | **PASS tecnico** (`ee0f2f3`) | Catalogo deterministico da `73` serie (`11` `B13226`, `15` `simnpr`, `15` `idrost`, `32` `B13215` separati); adapter 4-blocchi v3 con verifica `SHA-256` non falsificabile (`VerifiedDext3rProvenance`) e CI verde su Python `3.11–3.13`. |
| **1.2 Secchia (Linea B2) — acquisizione e audit empirico** | **Acquisizione operativa completata; validazione metrologica aperta** | Acquisite e auditate su disco **`27` serie reali (`54` manifest ZIP+CSV)**: **`15/15` (`100%`)** pluviometri `simnpr` (`B13011`), **`11/11` (`100%`)** sezioni di portata `idrtl9` (`B13226`), più `1` controllo storico `idrost` (`Baiso`, `merge_performed: false`). Finestre temporali preservate individualmente (`2004–2023` vs `2004–2025`, nessuna finestra comune artificiale). Richiesta formale inviata ad ARPAE-SIMC (`15/12/2026`). |
| **1.3 Acquisizione e contratti semantici (Linea A)** | **Congelata (`963dedd`)** | Acquisiti e auditati sui `98` comuni pilota non-sliver: IdroGEO, ISTAT Popolazione `2025`, ISTAT ASIA `2024`, AdE Catasto `2025`, vettori PGRA/frane/ISTAT 2021, supporto produttivo CORINE/ISPRA e `4` GPKG derivati; contratti runtime attivi in `semantic_contracts.py`. |
| **1.3 Crosswalk vettoriale `LAU × sottobacino`** | **Da completare** | Deferito esplicitamente (bloccato in `semantic_contracts.py` fino alla chiusura metrologica di Fase 1). |

## 2. Riconciliazione manifest SHA-256 versionati (`137` manifest, `0` file raw in Git)

I file raw binari/JSON/CSV/ZIP/XLSX sono esclusi da Git (`.gitignore`); in repository sono versionati **`137` file `.manifest.json`** (`72` del freeze Phase 1 + `2` metadati pubblici SIR Toscana + `54` acquisizioni Dext3r Secchia + `2` indicatori nazionali ISPRA BIGBANG + `4` attivazioni Copernicus EMS Rapid Mapping + `1` WRI Aqueduct 4.0 + `2` cataloghi JRC/EDO):

- `data/processed/phase1_gate13_derived/`: `4` manifest (derivati geospaziali Gate 1.3)
- `data/raw/phase1_gate13/`: `11` manifest (`idrogeo`, ISTAT `22_289`, ISTAT `183_285` ASIA, AdE Catasto `2025`)
- `data/raw/phase1_gate13_vectors/`: `13` manifest (`2` ISPRA frane, `3` ISTAT 2021, `8` PGRA alluvioni)
- `data/raw/phase1_geometries/`: `10` manifest (`1` AdBAM, `8` AdBPo, `1` ISTAT)
- `data/raw/phase1_hydrometeo/secchia_itb/`: `6` manifest (cataloghi Dext3r e feed di riferimento)
- `data/raw/phase1_hydrometeo/secchia_itb/dext3r/`: **`54` manifest** (`27` coppie ZIP originale + CSV estratto, con catena `parent_archive_sha256`: `15` `simnpr` + `11` `idrtl9` + `1` `idrost`)
- `data/raw/phase1_hydrometeo/sele_itf/`: `2` manifest (`pending_institutional_data`)
- `data/raw/phase1_itc_ombrone/`: `17` manifest (`14` serie giornaliere SIR Toscana + bacino/anagrafica/report)
- `data/raw/phase1_itc_ombrone/sir_metadata/`: `2` manifest (`idro_curve_TOS01005791.csv`, `criteri_di_validazione_e_cd.pdf`)
- `data/raw/phase1_national_indicators/copernicus_edo/`: **`2` manifest** (cataloghi JRC `SPI-12 v2.1.0` e `CDI v4.1.1`, `HAZ_DROUGHT_EDO`, `MODELLED_INDICATOR`)
- `data/raw/phase1_national_indicators/ispra_bigbang/`: **`2` manifest** (`IndiceRunoff_1951-2022.xlsx`, `InternalFlow_1951-2022.xlsx`, `HAZ_STRESS_BIGBANG`)
- `data/raw/phase1_national_indicators/wri_aqueduct40/`: **`1` manifest** (`aqueduct-4-0-water-risk-data.zip`, `HAZ_STRESS_AQUEDUCT`, `MODELLED_INDICATOR`, `benchmark_only_both_pilots`)
- `data/raw/phase1_productive_support/`: `9` manifest (`2` CORINE CLC 2018, `7` ISPRA consumo di suolo)
- `data/raw/phase1_validation_backtesting/copernicus_ems/`: **`4` manifest** (`EMSR260`, `EMSR359`, `EMSR664`, `EMSR705`, `VAL_COPERNICUS_EMS`, solo backtesting)

Il contratto `audit_empirical_data_stage` in `src/water_risk/contracts.py` distingue rigorosamente `CONTENT_AND_SHA256_VERIFIED` (verifica locale su disco con `--require-raw-files`: **`137/137` verificati localmente**) da `METADATA_ONLY_RAW_ABSENT` (verifica strutturale dei soli manifest in CI, senza mai dichiarare verificato il contenuto raw).

## 3. Coerenza delle classificazioni epistemiche sui `137` manifest

Distribuzione attuale sui `137` manifest: **`69` `DIRECT_OBSERVATION`**, **`65` `OFFICIAL_DERIVED_PRODUCT`**, **`3` `MODELLED_INDICATOR`**.

Criterio applicato alle acquisizioni idrometeorologiche Dext3r (`54` manifest):
- **Precipitazione cumulata giornaliera `B13011` (`15` `simnpr` + `1` `idrost` — `32` manifest ZIP+CSV):** classificata **`DIRECT_OBSERVATION`**, in quanto accumulo pluviometrico giornaliero diretto su 24h UTC (coerente con i `13` pluviometri giornalieri SIR Toscana di Ombrone).
- **Portata media giornaliera `B13226` (`11` `idrtl9` — `22` manifest ZIP+CSV):** classificata **`OFFICIAL_DERIVED_PRODUCT`**, in quanto la portata fluviale `Q` non è una misura diretta ma deriva indirettamente dal livello idrometrico `H` tramite scala di deflusso empirica `Q = f(H)` (oltre all'aggregazione giornaliera).
- **Nota di riconciliazione storica con il freeze B1:** nel baseline congelato del 7–8 dicembre (`72` manifest, non riscritto retroattivamente), `q_TOS01005791_sasso_dombrone.json.manifest.json` riporta `DIRECT_OBSERVATION`. Tale disallineamento storico rispetto al criterio più rigoroso adottato in B2 (`OFFICIAL_DERIVED_PRODUCT` per le portate da scala di deflusso) è registrato esplicitamente come riserva documentale senza alterare il freeze storico.

## 4. Semantica IdroGEO: Alluvioni cumulative vs. Frane mutuamente esclusive

In `src/water_risk/contracts.py` e `scripts/phase1_acquire_gate13.py` le due famiglie di pericolo sono validate con contratti distinti:

- **Alluvioni (`ar_id_p3`, `ar_id_p2`, `ar_id_p1`):** classi **annidate/cumulative** (`P3 <= P2 <= P1`), validate sui dati grezzi tramite `validate_cumulative_flood_hazard_hierarchy()`. Le quote territoriali disgiunte (`P3`, `P2 - P3`, `P1 - P2`, `unclassified`) sono ottenute solo tramite `decompose_cumulative_flood_to_mutually_exclusive_shares()`.
- **Frane (`ar_fr_p4`, `ar_fr_p3`, `ar_fr_p2`, `ar_fr_p1`, `ar_fr_aa`):** classi nativamente **mutuamente esclusive**, validate separatamente tramite `validate_mutually_exclusive_landslide_areas()`.
