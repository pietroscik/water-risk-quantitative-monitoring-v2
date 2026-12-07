# Fase 1 — Riepilogo Stato Gate 1.1, 1.2 e 1.3 Preliminare

- **Coppia pilota confermata:** **Secchia (`ITB`, `CODBAC 001086`)** + **Ombrone Grossetano a Sasso d'Ombrone (`ITC`, `TOS01005791`)**; **Sele (`ITF`)** sospeso in stato `pending_institutional_data`.
- **Stato validazione scientifica:** `0 / 22` fonti promosse a `dataset_verified: true`; `scientific_data_or_model_approved: false`; nessun modello di perdita o aggregazione implementato.
- **Ambito metodologico:** due sottobacini consentono di verificare la portabilità della pipeline e di eseguire un confronto esplorativo tra due regimi idroclimatici distinti, ma **non** dimostrano una trasferibilità statistica generalizzabile a scala nazionale.

## 1. Stato individuale dei Gate di Fase 1

| Gate | Stato | Sintesi verificata |
|---|---|---|
| **1.1 Geografico** | **PASS** | Secchia `2.101,53 km²` (`56` comuni toccati / `55` non-sliver `>= 0,01 km²`, `2` sottobacini AdBPo); Ombrone `2.687,66 km²` (`43` comuni, `11` sottobacini annidati SIR Toscana, scarto areale `0,0000%`). |
| **1.2 Ombrone quantitativo** | **PASS quantitativo** | Finestra `2004–2025` (`22` anni): portata `TOS01005791` `0,66%` mancanti, gap max `8` gg (`99,95% V`); `10/13` pluviometri ammissibili (`165–813 m`, media mancanti `0,58%`, gap max `58` gg; `3` stazioni scartate per gap `231–523` gg). |
| **1.2 Ombrone metadati** | **Aperto** | Richiesta formale a SIR Toscana necessaria per spostamenti stazioni, strumenti, scale di deflusso e validazione definitiva anni marcati `P` (`2016–2025`). |
| **1.2 Secchia catalogo** | **PASS catalogo** | Cataloghi Dext3r (`stations`, `variables`, `archivesummary`) acquisiti e verificati; riconciliati pluviometri (`20` nel poligono esatto AdBPo su `2004–2025` + `5` su buffer/pianura di contorno) e separate portate `B13226` dai soli livelli `B13215` (`Ponte Veggia` escluso dalle portate). |
| **1.2 Secchia serie storiche** | **Aperto** | In attesa di estrazione CSV da Dext3r (`Lugo`, `Ponte Bacchello`, `Pioppa`, `Rossenna`, `Ponte Alto` + pluviometri `2004–2025`) e verifica continuità/scale di deflusso. |
| **1.3 Acquisizione e audit semantico** | **PASS preliminare** | Acquisiti e auditati sui `98` comuni pilota non-sliver: IdroGEO (dettaglio comunale), ISTAT Popolazione `2025` (`22_289`), ISTAT ASIA `2024` (`183_285`, `LU` + `LUEMPDAA`) e AdE Catasto `2025` (`Tabelle2025.zip`, `7/7` province `NUTS3`, solo stock amministrativo). |
| **1.3 Crosswalk vettoriale** | **Da completare** | Acquisizione e preparazione geospaziale in corso (sezioni censuarie ISTAT 2021, poligoni PGRA/IdroGEO, crosswalk `LAU × sottobacino × sezione`). |

## 2. Riconciliazione manifest SHA-256 versionati (46 manifest, 0 file raw in Git)

I file raw binari/JSON/CSV/ZIP sono esclusi da Git (`.gitignore`); in repository sono versionati **46 file `.manifest.json`** (`32` già nel commit `09fd4c0` + `14` nuovi):

- `data/raw/phase1_geometries/`: `10` manifest (ISTAT 2025, AdBPo bacini/sottobacini, AdBAM Sele PAI-RI)
- `data/raw/phase1_hydrometeo/`: `8` manifest (`5` precedenti + `3` nuovi cataloghi Dext3r Secchia: `dext3r_stations.json`, `dext3r_variables.json`, `dext3r_archivesummary.json`)
- `data/raw/phase1_itc_ombrone/`: `17` manifest (SIR Toscana bacini sottesi, anagrafica, report, portata `TOS01005791`, `13` pluviometri)
- `data/raw/phase1_gate13/`: `11` nuovi manifest (`idrogeo_pir_comuni.json`, `idrogeo_pir_pilot_details.json`, `4` batch ISTAT `22_289`, `4` batch ISTAT `183_285` ASIA, `ade_catasto_tabelle2025.zip`)

Il contratto `audit_empirical_data_stage` in `src/water_risk/contracts.py` distingue rigorosamente `CONTENT_AND_SHA256_VERIFIED` (verifica locale su disco con `--require-raw-files`) da `METADATA_ONLY_RAW_ABSENT` (verifica strutturale dei soli manifest in CI, senza mai dichiarare verificato il contenuto raw).

## 3. Riconciliazione pluviometri Secchia (AllertaMeteo vs. Dext3r)

- **Poligono esatto AdBPo (`CODBAC 001086`, senza buffer):** `20` stazioni Dext3r coprono nominalmente `2004–2025` (`19` presenti anche nel feed AllertaMeteo attivo + `1` stazione `agrmet`, `Carpineti`).
- **Stazioni AllertaMeteo nel poligono esatto escluse dalla finestra `2004–2025` in Dext3r (`5`):** `Cortile di Carpi` (dal `2007`), `Marzaglia` (dal `2008`), `Frassinoro` (`2022–2023`), `Fiorano` (`2026`), `Ponte Bacchello` pioggia (`1942–2023`).
- **Stazioni fuori dal poligono esatto incluse nel precedente conteggio grezzo di `25` (`5`):** `Albareto` (solo buffer `500 m` sullo spartiacque, tag `PANARO`) e `4` stazioni di pianura di contorno (`Finale Emilia`, `Mirandola`, `Reggio nell'Emilia urbana`, `S. Felice sul Panaro`, tag `PIANURA FRA SECCHIA E PANARO/CROSTOLO`), ora separate esplicitamente in `outside_exact_polygon_buffer_or_plain_only`.

## 4. Semantica IdroGEO: Alluvioni cumulative vs. Frane mutuamente esclusive

In `src/water_risk/contracts.py` e `scripts/phase1_acquire_gate13.py` le due famiglie di pericolo sono validate con contratti distinti:

- **Alluvioni (`ar_id_p3`, `ar_id_p2`, `ar_id_p1`):** classi **annidate/cumulative** (`P3 <= P2 <= P1`), validate sui dati grezzi tramite `validate_cumulative_flood_hazard_hierarchy()` (che registra esplicitamente eventuali eccedenze di confine `P1 > ar_kmq`, senza imporre l'esclusività ai dati grezzi). Le quote territoriali disgiunte (`P3`, `P2 - P3`, `P1 - P2`, `unclassified`) sono ottenute solo tramite la trasformazione esplicita `decompose_cumulative_flood_to_mutually_exclusive_shares()`, che invoca `validate_mutually_exclusive_hazard_shares()` esclusivamente sulle quote trasformate.
- **Frane (`ar_fr_p4`, `ar_fr_p3`, `ar_fr_p2`, `ar_fr_p1`, `ar_fr_aa`):** classi nativamente **mutuamente esclusive**, validate separatamente tramite `validate_mutually_exclusive_landslide_areas()`.
