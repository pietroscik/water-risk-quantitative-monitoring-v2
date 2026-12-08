# Linea B — Baseline Operativa Indipendente Gate 1.2 (B1 Ombrone · B2 Secchia)

> **Governance vincolante:** la **Linea A resta congelata sul commit `963dedd`** (nessun contratto semantico modificato). Questo documento congela le evidenze preliminari, le anomalie osservate e le specifiche di acquisizione della **Linea B** mantenendo **rigorosamente separati** dato osservato, segnale statistico di screening e causa fisica/strumentale non ancora accertata. Nessuna fonte è promossa a `dataset_verified: true` (`0/22`, `scientific_data_or_model_approved: false`).

> **Nota sulla riproducibilità degli script esplorativi:** l'auditor versionato di copertura/flag del Gate 1.2 è `scripts/phase1_audit_gate12_hydrometeo.py`. Le analisi diagnostiche esplorative aggiuntive riportate qui sotto (screening Pettitt, conteggio picchi `>= 200 mm`, quantili annui `TOS01005791` e incrocio dei cataloghi Dext3r sul poligono AdBPo) sono state prodotte con script esplorativi di scratch in sola lettura (`diagnose_b1_ombrone.py` e `audit_b2_secchia_catalog_and_b1_spikes.py`), **intenzionalmente esclusi da questo commit**; tali analisi non sono quindi ancora riproducibili tramite un'interfaccia CLI consolidata e versionata, che sarà introdotta al momento dell'ingestione dei metadati SIR e dei CSV Dext3r.

---

## 1. Quadro sintetico a tre stati indipendenti (Gate 1.2)

| Bacino pilota | Percorso | `ACQUISITION_COMPLETE` | `SERIES_QUALITY_AUDITED` | `STATION_METADATA_VALIDATED` | Stato operativo al 2026-12-08 |
| --- | --- | --- | --- | --- | --- |
| **Ombrone Grossetano (`ITC`)** | **B1 — SIR Toscana** | `true` *(14 serie JSON + catalogo stazioni su disco)* | `true` *(audit copertura + screening anomalie completato)* | `false` *(in attesa metadati storici e scale di deflusso SIR)* | **Aperto — anomalie empiriche documentate, validazione metrologica pendente** |
| **Secchia (`ITB`)** | **B2 — ARPAE Dext3r** | `false` *(solo cataloghi verificati; CSV 2004–2025 assenti)* | `false` | `false` | **In attesa estrazione CSV Dext3r (nessun PASS anticipato)** |

---

## 2. Percorso B1 — Ombrone (SIR Toscana): anomalie osservate e cautele metodologiche

Il registro strutturato delle 14 serie è mantenuto in `config/gate12_ombrone_station_history_registry.yaml` (`schema_version: 1.1.0`).

### 2.1 Distinzione tra dato osservato, segnale statistico e causa non ancora accertata

> **Cautela sul test di Pettitt:** il test di Pettitt applicato alle cumulate o medie annue risente di anni incompleti, stagionalità, autocorrelazione e variazioni nella copertura; il `p-value` costituisce esclusivamente un **segnale di screening diagnostico** e **non** un verdetto autonomo di discontinuità fisica.

1. **Valori estremi anomali in flag `P` — `TOS11000080` (Pentolina):**
   - *Dato osservato:* tra dicembre 2012 e febbraio 2014 compaiono **`27` giorni `>= 200 mm`** fino a **`620,8 mm/giorno`** (`2012-12-29`), **`591,6 mm/g`** (`2013-01-15`) e **`611,2 mm/g`** (`2014-01-23`), con totali annui di **`5.249,0 mm`** (2012), **`6.181,6 mm`** (2013) e **`3.471,4 mm` in 44 giorni** (2014), tutti marcati `P` (Prevalidato), oltre a `14,76%` mancanti e `gap max = 523 gg`.
   - *Limite epistemico:* il guasto del sensore resta un'**ipotesi** finché non confermato dai metadati strumentali SIR Toscana.
   - Giudizio serie: **`REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS`**.
2. **Doppia anomalia da chiarire — `TOS11000052` (S. Fiora):**
   - *Segnale statistico e posizione osservati:* pur con `0,087%` mancanti (`gap max = 2 gg`), lo screening Pettitt sulle cumulate annue `2004–2025` segnala un salto al **`2011`** (`p = 0,028`: media `~1.261 mm/anno` nel `2004–2010` vs `~575 mm/anno` nel `2011–2022`, e `~1.000 mm/anno` nel `2023–2024`); inoltre le coordinate ricadono **`128,88 m` fuori** dal poligono del bacino sotteso Sasso d'Ombrone 2022.
   - *Limite epistemico:* né la causa della variazione statistica né l'effettiva appartenenza idrografica al dominio di contribuzione pluviometrica del bacino sono ancora dimostrate.
   - Giudizio serie: **`SUSPENDED_DUAL_ANOMALY_PENDING_SIR_CLARIFICATION`**.
3. **Picco isolato da verificare — `TOS01002779` (Campiano):**
   - *Dato osservato:* `0,10%` mancanti, ma `348,6 mm` il `2013-01-20` (`flag P`, `2013 = 1.842,5 mm`).
   - *Limite epistemico:* merita verifica incrociata con stazioni vicine e metadati SIR, ma **non** viene respinto soltanto per coincidenza temporale con Pentolina.
   - Giudizio serie: **`PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA`**.
4. **Portata a Sasso d'Ombrone — `TOS01005791`:**
   - *Dato osservato:* nella finestra `2004–2025` la serie è `99,34%` completa (`gap max = 8 gg`), con `7.979` giorni `V` (`0` giorni `P` nel `2004–2025`; `239` giorni `P` nel solo `2026`).
   - *Anomalie aperte:*
     - **`4` giorni nel `2004–2025` con `TipoValore` vuoto `""`** (`2014-07-30`, `2024-11-17`, `2024-12-13`, `2024-12-25`) più `1` flag `'A'` (`1992-08-10`): **conservati come `UNCLASSIFIED_FLAG_OR_MISSING`**, mai riclassificati automaticamente come validi (`V`).
     - **Pavimento di magra piatto nel triennio `2023–2025`** (`min` annui `1,525 / 1,454 / 1,444 m³/s` vicini al `p10`, contro `0,061–0,90 m³/s` in anni secchi precedenti): segnale importante di **causa non ancora accertata** (soglia strumentale, scala di deflusso, variazione di sezione o caratteristica idrologica).
     - Sull'intero archivio `1940–2025` (`61` anni completi, `25` mancanti tra cui `1974–1981` e `2003`) lo screening Pettitt segnala una variazione al `1988` (`p = 0,0067`, `-31,8%`).
   - Giudizio serie: **`PROVISIONAL_QUANTITATIVE_PASS_PENDING_RATING_CURVE_HISTORY`**.
5. **Coerenza geospaziale e di formato confermata su tutte le 14 serie:** tutte le 13 serie pluviometriche usano `PLUVIOMETRIA - Aggregazione a 24 ore (0-24)` (`mm`), `0` duplicati, `0` negativi, corrispondenza `0,000 m` con `sir_toscana_stazioni.json`. Nessuna promozione automatica di `P` a `V`.

### 2.2 Giudizio individuale sulle 14 serie Ombrone (B1)

| Codice | Stazione | Variabile | Nel poligono 2022 | Mancanti `%` | Gap max (gg) | Ultimo `V` → Primo `P` | Giudizio individuale B1 |
| --- | --- | --- | --- | ---: | ---: | --- | --- |
| `TOS01005791` | Sasso d'Ombrone | Portata (`m³/s`) | Sì (`0 m`) | `0,660` | `8` | `2025-12-31 → nessuno (2004–25)` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_RATING_CURVE_HISTORY` |
| `TOS01001284` | Radda in Chianti | Pioggia (`mm`) | Sì (`0 m`) | `0,012` | `1` | `2010-12-31 → 2011-01-01` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS01002779` | Campiano | Pioggia (`mm`) | Sì (`0 m`) | `0,100` | `3` | `2010-12-31 → 2011-01-01` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA` |
| `TOS11000015` | Roccatederighi | Pioggia (`mm`) | Sì (`0 m`) | `6,645` | `519` | `2015-07-19 → 2012-01-24` | `NOT_ADMISSIBLE_GAP_THRESHOLD` |
| `TOS11000019` | Castelnuovo B.ga | Pioggia (`mm`) | Sì (`0 m`) | `0,859` | `55` | `2016-11-24 → 2011-12-30` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000051` | Montenero | Pioggia (`mm`) | Sì (`0 m`) | `0,834` | `58` | `2016-11-24 → 2012-01-22` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000052` | S. Fiora | Pioggia (`mm`) | No (`128,88 m`) | `0,087` | `2` | `2014-12-09 → 2011-01-02` | `SUSPENDED_DUAL_ANOMALY_PENDING_SIR_CLARIFICATION` |
| `TOS11000058` | Castiglione d'Orcia | Pioggia (`mm`) | Sì (`0 m`) | `0,585` | `13` | `2015-12-31 → 2012-01-23` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000059` | Ripa d'Orcia | Pioggia (`mm`) | Sì (`0 m`) | `0,498` | `12` | `2015-12-31 → 2012-01-23` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000061` | Radicofani | Pioggia (`mm`) | Sì (`0 m`) | `0,174` | `3` | `2016-11-24 → 2011-01-20` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000067` | Buonconvento | Pioggia (`mm`) | Sì (`0 m`) | `3,111` | `231` | `2016-11-24 → 2011-11-02` | `NOT_ADMISSIBLE_GAP_THRESHOLD` |
| `TOS11000080` | Pentolina | Pioggia (`mm`) | Sì (`0 m`) | `14,759` | `523` | `2015-07-15 → 2011-12-30` | `REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS` |
| `TOS11000082` | Monteroni Arbia Biena | Pioggia (`mm`) | Sì (`0 m`) | `2,414` | `56` | `2015-12-30 → 2011-12-30` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000087` | Gaiole in Chianti | Pioggia (`mm`) | Sì (`0 m`) | `0,249` | `5` | `2016-11-24 → 2012-01-22` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |

---

## 3. Percorso B2 — Secchia (ARPAE Dext3r): specifica di estrazione (NON equivale ad acquisizione)

Stati mantenuti integralmente chiusi in attesa dei CSV reali:
- **`ACQUISITION_COMPLETE: false`**
- **`SERIES_QUALITY_AUDITED: false`**
- **`STATION_METADATA_VALIDATED: false`**

### 3.1 Separazione rigorosa delle variabili Dext3r

| Variabile Dext3r (ID esatto) | Descrizione ufficiale | Unità | Trattamento vincolante |
| --- | --- | --- | --- |
| `0,0,86400/1,-,-,-/B13226` | **Portata media giornaliera** | `M**3/S` | Serie di portata (`11` stazioni `idrtl9` nel bacino ufficiale AdBPo `2.101,53 km²`) |
| `1,0,86400/1,-,-,-/B13011` | **Precipitazione cumulata giornaliera** | `KG/M**2` (`mm`) | Serie pluviometrica (`14` `simnpr` + `15` `idrost`, **mai accorpate senza audit di omogeneità**) |
| `254,0,0/1,-,-,-/B13215` | **Livello idrometrico** | `M` | Serie di livello (`34` serie): **vietata qualsiasi conversione in portata senza scala di deflusso** |

### 3.2 Limiti della copertura nominale del catalogo

- **Portata (`B13226`, `idrtl9`):** la fine nominale del catalogo al `2024-01-01` per le sezioni principali (`Ponte Bacchello`, `Rossenna`, `Pioppa`, `Ponte Alto`, `Rubiera SS9`, `Ponte Cavola`; solo `Lugo` arriva nominalmente al `2026-12-04`) **non soddisfa ancora la finestra `2004–2025`** e la data di fine catalogo **non dimostra** osservazioni giornaliere continue fino a quella data.
- **Precipitazione (`B13011`):** le `14` serie `simnpr` (`2000–2026`) e le `15` `idrost` (`1942–2023-12-31`) **non devono essere accorpate** prima di aver verificato sovrapposizioni temporali, identificativi, unità, flag e continuità delle stazioni (stessa località ≠ omogeneità dimostrata).
- **Target di deposito:** `data/raw/phase1_hydrometeo/secchia_itb/dext3r/`, seguito da verifica indipendente con `scripts/phase1_audit_gate12_hydrometeo.py --register-dext3r-manifests`.
