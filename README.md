# `water-risk-quantitative-monitoring-v2`

Nuova implementazione pulita, empirica e riproducibile per la misurazione quantitativa del rischio idrico in Italia a partire da fonti ufficiali, separata dal repository congelato `v1` (`https://github.com/pietroscik/water-risk-quantitative-monitoring.git`).

> **Stato corrente (aggiornato al 18/12/2026):** **Fase 0 chiusa (`phase_0_approved: true`); Fase 1 in corso con acquisizione empirica attiva (`137` manifest `SHA-256` versionati, `0` binari in Git; `dataset_verified = 0/22`; `scientific_data_or_model_approved: false`; `STATION_METADATA_VALIDATED: false`).**
>
> - **Coppia pilota confermata (Opzione 3):** **Secchia (`ITB`, `CODBAC 001086`)** + **Ombrone Grossetano a Sasso d'Ombrone (`ITC`, `TOS01005791`)**; **Sele (`ITF`)** sospeso in stato `pending_institutional_data`.
> - **Linea A (Contratti semantici e GIS):** congelata su **`963dedd`** (`72` manifest di freeze Phase 1 immutabili).
> - **Linea B1 (Ombrone — SIR Toscana):** `14` serie giornaliere + `2` documenti pubblici SIR (`dbbd599`), adapter GeoJSON con provenienza non falsificabile (`eced28d`); richiesta formale metadati inviata al SIR Toscana (`15/12/2026`); validazione metrologica aperta.
> - **Linea B2 (Secchia — ARPAE Dext3r):** **`27` serie reali (`54` manifest ZIP+CSV)** acquisite e auditate con l'adapter multi-blocco v3 (`15/15` pluviometri `simnpr`, `11/11` portate `idrtl9`, `1` controllo storico `Baiso idrost`); richiesta formale metadati inviata ad ARPAE-SIMC (`15/12/2026`); Gate 1.2 ancora aperto.
> - **Fonti nazionali/europee indipendenti (Fase 1):** acquisiti `2` indicatori storici **ISPRA BIGBANG** (`1951–2022`), `4` attivazioni **Copernicus EMS Rapid Mapping** (`EMSR260`, `EMSR359`, `EMSR664`, `EMSR705`, solo backtesting), **WRI Aqueduct 4.0** (`benchmark_only_both_pilots`) e `2` cataloghi ufficiali **JRC / Copernicus EDO** (`SPI-12 v2.1.0`, `CDI v4.1.1`).
> - **Linea C (Software riusabile, testato in CI):** diagnostica multi-stazione (`28fd018`) e motore crosswalk `LAU × Sottobacino` & MAUP con blocco Phase 1 (`f2ffd73`).
> - Nessun modello statistico, simulazione, `AAL`, `VaR`, `TVaR` o aggregazione multirischio è implementato o autorizzato prima della validazione scientifica dei dati reali.

## Principi non negoziabili

1. **Nessun dato sintetico nella pipeline empirica** (`data/synthetic/` è riservata esclusivamente ai test).
2. **Provenienza verificabile (SHA-256) e immutabilità del `raw`** per ogni file in `data/raw/`, `data/intermediate/` e `data/processed/`.
3. **Nessun fallback silenzioso** (incluso il blocco delle coercizioni `-1 → 0` e `-9999 → 0`): ogni dato mancante solleva `MissingDataError` o genera `ExplicitMissingState`.
4. **Nessun risultato nazionale senza copertura documentata** (`CoverageReport` verificato sulle soglie in `config/model_config.yaml`).
5. **Classificazione epistemica a 5 livelli con non-promozione** (`DIRECT_OBSERVATION` → `OFFICIAL_DERIVED_PRODUCT` → `MODELLED_INDICATOR` → `STATISTICAL_ESTIMATE` → `SIMULATION_OR_SCENARIO`).
6. **Crosswalk geografici `LAU × Sottobacino` specifici per variabile** con separazione esplicita `regione / distretto / bacino / sottobacino` sui 7 Distretti Idrografici vigenti (`ITA`, `ITB`, `ITC`, `ITE`, `ITF`, `ITG`, `ITH`, distinti dal soppresso `ITD` Serchio), divieto di join sul solo centroide, controlli di conservazione e verifica del supporto fisico/economico.
7. **Riproducibilità completa** verificata in ambiente Python pulito e tramite CI GitHub Actions (`.github/workflows/phase_gates.yml`).

## Documentazione principale

- **Fase 0 — Architettura e contratti:**
  - [Specifica Scientifica e Architetturale v2.0](docs/methodology/architectural_spec_v2.md)
  - [Inventario e Matrice delle 22 Fonti Ufficiali](docs/source_inventory.md)
  - [Protocollo di Validazione e Phase Gates](docs/validation_protocol.md)
  - [Protocollo e Registro di Audit `v1 → v2`](docs/methodology/v1_audit_triage_protocol.md)
  - [Dizionario Dati Canonico](docs/data_dictionary/core_schema.md)
- **Fase 1 — Audit e baseline:**
  - [Riepilogo Stato Fase 1 (`137` manifest)](docs/phase1_feasibility_summary.md)
  - [Freeze Tecnico Phase 1 (`72` manifest baseline)](docs/audits/PHASE1_TECHNICAL_FREEZE_2026-12-08.md)
  - [Consolidamento Semantico Gate 1.3 — Linea A (`963dedd`)](docs/audits/PHASE1_GATE13_SEMANTIC_CONSOLIDATION.md)
  - [Baseline Linea B — Ombrone B1 & Secchia B2](docs/audits/PHASE1_LINEAB_B1_OMBRONE_AND_B2_SECCHIA_STATUS.md)
  - [Audit Empirico Linea B2 — Secchia ARPAE Dext3r](docs/audits/PHASE1_B2_SECCHIA_DEXT3R_PILOT_AUDIT.md)

## Verifica dei Gate e della Suite di Test

```powershell
python scripts/check_phase0_gates.py          # CI: verifica manifest e contratti (raw assenti)
python scripts/check_phase0_gates.py --require-raw-files  # Locale: verifica contenuto + SHA-256 su disco
python -m pytest -v
```
