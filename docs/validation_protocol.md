# Protocollo di Validazione e Criteri di Accettazione (Phase Gates)

Questo documento definisce i criteri oggettivi e verificabili necessari per promuovere il progetto da una fase alla successiva. **La Fase 0 è chiusa limitatamente a progettazione architetturale, contratti, governance e test (`phase_0_approved: true`, `scientific_data_or_model_approved: false`); ciò NON costituisce certificazione scientifica dei dataset, dei modelli o dei risultati.**

> **Distinzioni epistemiche obbligatorie sui test:**
> 1. I test contrattuali verdi in Fase 0 dimostrano che le guardie software funzionano sui casi previsti, **non** che i dati ufficiali reali siano già stati acquisiti o validati.
> 2. Un probe HTTP `200 OK` dimostra solo la raggiungibilità di un portale, **non** la correttezza, completezza, stabilità o usabilità del dataset sottostante.
> 3. La conservazione della massa nei crosswalk è condizione necessaria ma **non sufficiente** per la correttezza fisica e statistica delle ponderazioni territoriali.

---

## Gate 0 → Fase 1 (Specifica, Audit `v1`, CI e Governance — Chiuso su scope architetturale)

**Condizioni registrate:**
- [x] Approvazione di `docs/methodology/architectural_spec_v2.md` (tassonomia epistemica a 5 livelli, gerarchia relazionale `regione / distretto / bacino / sottobacino`, 7 distretti vigenti vs. `ITD` storico, crosswalk con supporto variabile-specifico e verifica MAUP).
- [x] Audit `v1` completato e archiviato in `docs/methodology/v1_audit_triage_protocol.md` (con `v1` congelato e intatto).
- [x] Scelta formale del perimetro pilota: **Opzione 3** (`selected_option: 3`), inizialmente candidata su Secchia (`ITB`) e Sele (`ITF`) in Fase 0 e successivamente allineata in Fase 1 (`config/geography.yaml`) sulla coppia attiva **Secchia (`ITB`)** e **Ombrone Grossetano a Sasso d'Ombrone (`ITC`)**, con **Sele (`ITF`)** sospeso in stato `pending_institutional_data`.
- [x] Decisione registrata sulle 3 fonti integrative (`EXP_ADE_CATASTO_2025`, `VAL_COPERNICUS_EMS`, `GEO_INGV_TINITALY_10M`).
- [x] Workflow CI GitHub Actions (`.github/workflows/phase_gates.yml`) creato e suite locale verde in ambiente isolato pulito (`Python 3.13.5`).
- [x] **Verifica remota CI completata su `main`:** esecuzione effettiva su GitHub Actions verde su **Python 3.11, 3.12 e 3.13** (gate `check_phase0_gates.py`, `pytest`, `ruff`).

---

## Gate 1 → Fase 2 (Gate di Fattibilità delle Fonti e Acquisizione riproducibile)

Nessuna fonte passa a `dataset_verified: true` semplicemente perché il download termina senza errori. Ogni fonte pertinente ai sottobacini pilota attivi (**Secchia `ITB`** e **Ombrone Grossetano `ITC`**; con **Sele `ITF`** sospeso in stato `pending_institutional_data`) deve attraversare i 7 controlli del Gate di Fattibilità, governati dal **modello a quattro assi** (`src/water_risk/governance/dataset_status.py`: `DATA_ACQUISITION_STATUS`, `DATA_QUALITY_STATUS`, `SCIENTIFIC_USE_STATUS`, `MODEL_APPROVAL_STATUS`), che impedisce promozioni implicite dall'integrità SHA-256 o dalla sola copertura quantitativa alla validazione metrologica o all'autorizzazione scientifica:

1. **URL diretto e modalità di accesso** verificati (distinguendo `portal_probed` da endpoint dati machine-readable).
2. **Download effettivo e riproducibile** del dataset (`verification_stage: downloaded`).
3. **Versione e licenza** identificate e compatibili con l'uso previsto.
4. **Ispezione di formato, schema, CRS, unità di misura, copertura spaziale e periodo temporale** (`verification_stage: inspected`).
5. **Hash SHA-256 e `<file>.manifest.json`** (`DatasetProvenance` con `transformations == []` su `data/raw/`).
6. **Controllo di completezza e qualità** (zero coercizioni silenziose `-1`/`-9999` → `0.0`, invarianza file `verify_unchanged_during_execution`).
7. **Decisione esplicita:** `verification_stage: verified` (`dataset_verified: true`) oppure `rejected_unavailable` (con `ExplicitMissingState` ed eventuale sostituzione del sottobacino nello stesso distretto).

### Criteri idrometeorologici separati (la sola durata nominale di 20 anni non basta)
Precipitazioni e portate sono valutate separatamente tramite `HydrometeoAdmissibilityCriteria` (`config/model_config.yaml`):
- **Durata della serie** ($\ge 20$ anni), **percentuale di missing** ($\le 10\%$ precipitazioni, $\le 15\%$ portate), **continuità temporale** (gap contiguo massimo $\le 90$ gg precipitazioni, $\le 120$ gg portate), **numero e distribuzione spaziale stazioni** ($\ge 3$ pluviometri con copertura areale/altimetrica; $\ge 1$ idrometro rappresentativo sull'asta/sezione di chiusura), **rappresentatività idrologica**, **audit di eventuali spostamenti o cambi strumentazione**.

### Procedura obbligatoria P3/P2/P1 (mai applicare `P3+P2+P1 <= 1` ai dati grezzi)
1. Verificare la semantica delle classi nella fonte originale (annidate vs. mutuamente esclusive);
2. Definire la regola di priorità/classificazione (`P3 > P2 > P1`);
3. Costruire le geometrie mutuamente esclusive;
4. Calcolare le quote territoriali;
5. Verificare `P3 + P2 + P1 <= 1` e registrare esplicitamente la quota non classificata (`unclassified_share`).

### Sensibilità MAUP a 3 dimensioni
`evaluate_maup_sensitivity()` distingue esplicitamente: `scale_effect` (scala geografica), `zoning_effect` (zonizzazione) e `weighting_variable_effect` (variabile di ponderazione del crosswalk).

---

## Gate 2 → Fase 3 (Dataset empirico territoriale e crosswalk multi-variabile)

**Condizioni obbligatorie:**
- [ ] Base geografica canonica costruita sul vintage `ISTAT_2025` e sui **7 Distretti Idrografici vigenti (`ITA`, `ITB`, `ITC`, `ITE`, `ITF`, `ITG`, `ITH`)** (distinti dal soppresso `ITD` Serchio), con gerarchia esplicita `cod_reg` / `district_id` / `basin_id` / `subbasin_id` e raccordo ufficiale `PRO_COM` storico e `belfiore_code ↔ pro_com`.
- [ ] Nessun join sul solo centroide né fallback `nearest-basin` silenzioso.
- [ ] Validazione **strutturale E fisica/statistica** dei crosswalk `LAU × Sottobacino` per ogni profilo di variabile:
  - **Condizione necessaria (conservazione):** `validate_crosswalk_weights` ($\sum w = 1 \pm 10^{-6}$), `assert_extensive_conservation` per grandezze estensive e `assert_intensive_bounds_preserved` per grandezze intensive.
  - **Condizione fisica/statistica:** `validate_crosswalk_physical_support` verifica `weight == 0` dove il supporto fisico/economico è nullo e proporzionalità esatta $w = s / \sum s$ rispetto al layer di supporto dichiarato (`support_layer` in `config/geography.yaml`).
  - **Sensibilità MAUP:** documentare lo scarto rispetto a ponderazioni alternative ove previsto in `maup_sensitivity_check`.
- [ ] Zero coercizioni silenziose di sentinelle (`-1`, `-9999`, `NaN`, `None` → `0.0`) verificate da `inspect_missing_values()`.
- [ ] `CoverageReport` generato per ogni driver e scala (Pilota, LAU, NUTS-3, NUTS-2, Distretto, Bacino, Sottobacino).

---

## Gate 3 → Fase 4 (Validazione indipendente dei singoli driver)

Ogni driver deve superare **separatamente** i propri test empirici prima di qualsiasi combinazione:

| Driver | Classe epistemica target | Verifica empirica minima richiesta |
|---|---|---|
| Alluvione fluviale | `OFFICIAL_DERIVED_PRODUCT` | Riconciliazione superfici P3/P2/P1 mutuamente esclusive rispetto ai totali ufficiali IdroGEO (scarto $< 1\%$) |
| Alluvione pluviale | `OFFICIAL_DERIVED_PRODUCT` | Confronto quantili estremi ERA5-Land vs. stazioni SCIA/ARPA sul perimetro pilota (bias e correlazione documentati) |
| Siccità meteorologica | `MODELLED_INDICATOR` | Verifica coerenza SPI/SPEI su anni siccitosi noti (2003, 2017, 2022) e confronto con EDO |
| Siccità idrologica | `OFFICIAL_DERIVED_PRODUCT` / `MODELLED_INDICATOR` | Verifica deficit di portata su serie storiche idrometriche ARPA/SIR (portata giornaliera da scala di deflusso = `OFFICIAL_DERIVED_PRODUCT`, non `DIRECT_OBSERVATION`; copertura stazioni, gap e validità delle scale di deflusso espliciti) |
| Stress idrico cronico | `MODELLED_INDICATOR` | Riconciliazione BIGBANG/WEI+ ISPRA per distretto e confronto diagnostico con WRI Aqueduct 4.0 |
| Esposizione economica | `STATISTICAL_ESTIMATE` | Riconciliazione unità locali/addetti ASIA e popolazione rispetto ai totali ISTAT (scarto $< 0.5\%$); copertura zone OMI documentata |
| Vulnerabilità | `MODELLED_INDICATOR` | Verifica classi copertura del suolo (CORINE/ISPRA) e dichiarazione esplicita della natura modellistica delle curve JRC |
| Perdite osservate | `DIRECT_OBSERVATION` / `STATISTICAL_ESTIMATE` | Deduping eventi, normalizzazione monetaria (EUR anno base), separazione tra danno economico totale, sinistro assicurato e finanziamento pubblico |

---

## Gate 4 → Fase 5 (Perdite e dipendenza)

**Condizioni obbligatorie:**
- [ ] Verifica della regola di non-promozione epistemica (`propagate_epistemic_class`) su tutti gli output derivati.
- [ ] Test empirici di dipendenza spaziale e multi-hazard documentati prima di qualsiasi specificazione a copula.
- [ ] Diagnostica di stazionarietà temporale documentata.
- [ ] In assenza di serie di danni osservati sufficienti per calibrazione out-of-sample, il sistema produce separatamente indicatori osservati, stime parzialmente calibrate (`STATISTICAL_ESTIMATE`) e scenari non calibrati (`SIMULATION_OR_SCENARIO`), senza mai confonderli.

---

## Gate 5 → Fase 6 (Aggregazione, capitale e pubblicazione)

**Condizioni obbligatorie:**
- [ ] Soglie minime di copertura per la pubblicazione **nazionale** (`config/model_config.yaml`): LAU $\ge 95\%$, popolazione $\ge 98\%$, $7/7$ distretti vigenti (`ITA`, `ITB`, `ITC`, `ITE`, `ITF`, `ITG`, `ITH`), $\ge 30$ anni per serie climatologiche.
- [ ] Soglie minime per validazione **Area Pilota (Opzione 3 — due sottobacini in due distretti)**: LAU $\ge 98\%$, popolazione $\ge 99\%$, $\ge 2$ distretti (`ITB` e `ITC`, con `ITF` Sele sospeso `pending_institutional_data`), $\ge 20$ anni.
- [ ] Riproducibilità end-to-end verificata entro tolleranza (`rtol=1e-9, atol=1e-12`).
- [ ] Backtesting su eventi storici documentati e sensitivity analysis sui parametri non osservabili.
