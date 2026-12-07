# `water-risk-quantitative-monitoring-v2`

Nuova implementazione pulita, empirica e riproducibile per la misurazione quantitativa del rischio idrico in Italia a partire da fonti ufficiali, separata dal repository congelato `v1` (`https://github.com/pietroscik/water-risk-quantitative-monitoring.git`).

> **Stato corrente:** **Fase 0 chiusa su architettura, contratti, governance e test (`phase_0_approved: true`, `scientific_data_or_model_approved: false`) — ingresso controllato al Gate di Fattibilità Fase 1.**
>
> Pilota confermato: **Opzione 3** (due sottobacini in distretti differenti; candidati iniziali **Secchia (`ITB`)** e **Sele (`ITF`)**, in stato `pending_data_feasibility`). Nessun modello statistico, simulazione o aggregazione viene implementato prima della validazione dei dati reali.

## Principi non negoziabili

1. **Nessun dato sintetico nella pipeline empirica** (`data/synthetic/` è riservata esclusivamente ai test).
2. **Provenienza verificabile (SHA-256) e immutabilità del `raw`** per ogni file in `data/raw/`, `data/intermediate/` e `data/processed/`.
3. **Nessun fallback silenzioso** (incluso il blocco delle coercizioni `-1 → 0` e `-9999 → 0`): ogni dato mancante solleva `MissingDataError` o genera `ExplicitMissingState`.
4. **Nessun risultato nazionale senza copertura documentata** (`CoverageReport` verificato sulle soglie in `config/model_config.yaml`).
5. **Classificazione epistemica a 5 livelli con non-promozione** (`DIRECT_OBSERVATION` → `OFFICIAL_DERIVED_PRODUCT` → `MODELLED_INDICATOR` → `STATISTICAL_ESTIMATE` → `SIMULATION_OR_SCENARIO`).
6. **Crosswalk geografici `LAU × Sottobacino` specifici per variabile** con separazione esplicita `regione / distretto / bacino / sottobacino` sui 7 Distretti Idrografici vigenti (`ITA`, `ITB`, `ITC`, `ITE`, `ITF`, `ITG`, `ITH`, distinti dal soppresso `ITD` Serchio), divieto di join sul solo centroide, controlli di conservazione e verifica del supporto fisico/economico.
7. **Riproducibilità completa** verificata in ambiente Python pulito e tramite CI GitHub Actions (`.github/workflows/phase_gates.yml`).

## Documentazione di Fase 0

- [Specifica Scientifica e Architetturale v2.0](docs/methodology/architectural_spec_v2.md)
- [Inventario e Matrice delle 19 Fonti Ufficiali](docs/source_inventory.md)
- [Protocollo di Validazione e Phase Gates](docs/validation_protocol.md)
- [Protocollo e Registro di Audit `v1 → v2`](docs/methodology/v1_audit_triage_protocol.md)
- [Dizionario Dati Canonico](docs/data_dictionary/core_schema.md)

## Verifica dei Gate di Fase 0

```powershell
python scripts/check_phase0_gates.py
python -m pytest -v
```
