# Linea B — Baseline Operativa Indipendente Gate 1.2 (B1 Ombrone · B2 Secchia)

> **Governance vincolante:** la **Linea A resta congelata sul commit `963dedd`** (nessun contratto semantico modificato). La baseline documentale precedente della Linea B è fissata su **`37ed81e`**; l'acquisizione immutabile dei due documenti pubblici SIR Toscana è registrata sul commit **`fb5b349`**. L'anagrafica delle 14 stazioni in `config/gate12_ombrone_station_history_registry.yaml` (`schema_version: 1.2.0`) è ora riconciliata programmaticamente dai 14 JSON raw originali (zero trascrizioni manuali, zero trasformazioni di coordinate in riconciliazione). **La validazione metrologica dell'Ombrone resta aperta (`STATION_METADATA_VALIDATED: false`), `dataset_verified = 0/22` e `scientific_data_or_model_approved: false`.**

> **Nota sulla riproducibilità degli script esplorativi:** l'auditor versionato di copertura/flag del Gate 1.2 è `scripts/phase1_audit_gate12_hydrometeo.py`, affiancato dallo script di acquisizione riproducibile `scripts/phase1_acquire_sir_public_metadata.py`. Le analisi diagnostiche esplorative aggiuntive (screening Pettitt, conteggio picchi `>= 200 mm`, quantili annui `TOS01005791` e incrocio dei cataloghi Dext3r sul poligono AdBPo) sono state prodotte con script esplorativi di scratch in sola lettura (`diagnose_b1_ombrone.py` e `audit_b2_secchia_catalog_and_b1_spikes.py`), **intenzionalmente esclusi dal repository** fino al consolidamento di un'interfaccia CLI versionata.

---

## 1. Quadro sintetico a tre stati indipendenti (Gate 1.2)

| Bacino pilota | Percorso | `ACQUISITION_COMPLETE` | `SERIES_QUALITY_AUDITED` | `STATION_METADATA_VALIDATED` | Stato operativo al 2026-12-08 |
| --- | --- | --- | --- | --- | --- |
| **Ombrone Grossetano (`ITC`)** | **B1 — SIR Toscana** | `true` *(14 serie JSON + catalogo + 2 documenti pubblici SIR su disco)* | `true` *(audit copertura + screening anomalie + riconciliazione anagrafica)* | `false` *(in attesa metadati storici, trasferimenti e scale pre-2025 SIR)* | **Aperto — anagrafica riconciliata e 2 docs pubblici acquisiti; validazione metrologica pendente** |
| **Secchia (`ITB`)** | **B2 — ARPAE Dext3r** | `false` *(solo cataloghi verificati; CSV 2004–2025 assenti)* | `false` | `false` | **In attesa estrazione CSV Dext3r (nessun PASS anticipato)** |

---

## 2. Percorso B1 — Ombrone (SIR Toscana): documenti pubblici acquisiti, evidenze e anomalie

### 2.1 Documenti pubblici SIR Toscana acquisiti in modo immutabile (`fb5b349`)

| File originale (`data/raw/phase1_itc_ombrone/sir_metadata/`) | URL ufficiale (`www.sir.toscana.it`) | Dimensione (B) | SHA-256 (primi 16 hex) | Limite di governance |
| --- | --- | ---: | --- | --- |
| `idro_curve_TOS01005791.csv` | `https://www.sir.toscana.it/archivio/download.php?IDST=idro_curve&IDS=TOS01005791` | `1.460` | `324a4189a564c496...` | Valida **solo dal `01/01/2025`** (`27` coppie `H=-0,85..9,69 m`, `Q=0,200..2500 m³/s` + estrapolazione). **Vietata ogni retrodatazione al `2004–2024`.** |
| `criteri_di_validazione_e_cd.pdf` | `https://www.sir.toscana.it/supports/download/criteri_di_validazione_e_cd.pdf` | `279.702` | `e17942698c442600...` | `Last-Modified: Mon, 16 Dec 2013 15:50:10 GMT`. Documenta il flusso generale `Prevalidato`/`Validato`; **non** definisce il flag `'A'` e non sostituisce la storia stazionale. |

### 2.2 Disponibilità delle evidenze documentali (ispezione `sir.toscana.it`)

> **Regola epistemica vincolante:** non trasformare l'assenza di documentazione pubblica in prova dell'assenza di eventi o modifiche.

| Evidenza | Disponibilità | Conseguenza |
| --- | --- | --- |
| Scala Sasso d'Ombrone dal 2025 | Pubblica | Documenta solo il periodo dichiarato |
| Scale storiche precedenti al 2025 | Non disponibili online | Richiesta formale |
| Zero idrometrico delle stazioni parallele | Pubblico | Discontinuità di riferimento da chiarire |
| Origine ex-ARSIA | Pubblica | Integrazione storica documentata |
| Definizione flag A | Non reperita | Flag non classificato |
| Log di trasferimenti e manutenzioni | Non disponibili online | Richiesta formale |
| Misure dirette di portata | Non disponibili online | Richiesta formale |

### 2.3 Tre evidenze critiche emerse dall'ispezione del portale e dai raw

1. **Zero idrometrico (`22 cm` di scarto su Sasso d'Ombrone):** `TOS01005791` (`Zero idr. = 54,46 m slm`) differisce di **`0,22 m`** dalle stazioni storica e parallela sullo stesso sito (`TOS10005790` tradizionale e `TOS03005792` Siap, entrambe `Zero idr. = 54,68 m slm`). Le tre serie **non** possono essere considerate equivalenti nonostante la vicinanza geografica: servono verifiche sulla continuità altimetrica, sulle installazioni e sulle eventuali correzioni.
2. **Origine ex-ARSIA (DGR 857/2010):** `11` dei `13` pluviometri (`TOS11*`) rientrano nell'integrazione regionale del `2012–2015` delle `133` stazioni agrometeorologiche ex-ARSIA. Questo dato arricchisce la tracciabilità storica ma **non** consente di dedurre che il flag `P` derivi da una particolare procedura di acquisizione o da un problema strumentale (la causa resta aperta).
3. **S. Fiora (`TOS11000052`) — `Bacino Fiora`:** ufficialmente classificata nel **`Bacino Fiora`** (`Arcidosso GR`, `Quota 813,00 m`) e posta `128,88 m` fuori dal poligono del bacino sotteso Sasso d'Ombrone 2022. È **esclusa dal gruppo delle `12` stazioni pluviometriche interne al bacino**, ma **conservata in archivio** (`EXTERNAL_BASIN_FIORA_RETAINED_IN_ARCHIVE`) come osservazione pluviometrica esterna previa futura valutazione di pertinenza spaziale.
4. **Cautela su Pettitt, anomalie osservate e flag vuoti:**
   - Il test di Pettitt sulle cumulate/medie annue risente di anni incompleti, stagionalità, autocorrelazione e copertura ed è usato **esclusivamente come screening diagnostico**.
   - **Pentolina (`TOS11000080`):** `27` giorni `>= 200 mm` fino a `620,8 mm/g` in flag `P`, `14,76%` mancanti e gap `523 gg` → **`REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS`** (guasto strumentale ipotizzato, non ancora accertato).
   - **Campiano (`TOS01002779`, `Montieri GR`):** picco isolato `348,6 mm` il `2013-01-20` (`flag P`), da verificare con stazioni vicine senza respingerlo per sola coincidenza temporale con Pentolina → **`PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA`**.
   - **Sasso d'Ombrone (`TOS01005791`):** i `4` giorni con `TipoValore` vuoto `""` nel `2004–2025` sono conservati come `UNCLASSIFIED_FLAG_OR_MISSING` (mai promossi a `V`); il pavimento di magra `2023–2025` (`1,444–1,525 m³/s`) resta un segnale di causa aperta da chiarire con le scale di deflusso pre-2025.
   - Disclaimer `(*)` SIR Toscana: coordinate e quote pubblicate su `/consistenza-rete` non derivano da rilievi topografici di precisione (IGM 1:25.000, CTR 1:10.000 o GPS).

### 2.4 Giudizio individuale sulle 14 serie Ombrone (anagrafica riconciliata dai JSON raw)

| Codice | Stazione | Comune (Prov.) | Quota raw | Appartenenza bacino | Mancanti `%` | Gap max (gg) | Giudizio individuale B1 |
| --- | --- | --- | --- | --- | ---: | ---: | --- |
| `TOS01005791` | Sasso d'Ombrone | Cinigiano (`GR`) | `68.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,660` | `8` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_RATING_CURVE_HISTORY` |
| `TOS01001284` | Radda in Chianti | Radda in Chianti (`SI`) | `495.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,012` | `1` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS01002779` | Campiano | Montieri (`GR`) | `500.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,100` | `3` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_SPIKE_AND_METADATA` |
| `TOS11000015` | Roccatederighi | Roccastrada (`GR`) | `475.00 mslm` | Interno (`Ombrone`, `0 m`) | `6,645` | `519` | `NOT_ADMISSIBLE_GAP_THRESHOLD` |
| `TOS11000019` | Castelnuovo B.ga | Gaiole in Chianti (`SI`) | `300.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,859` | `55` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000051` | Montenero | Castel del Piano (`GR`) | `193.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,834` | `58` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000052` | S. Fiora | Arcidosso (`GR`) | `813.00 mslm` | **Esterno (`Bacino Fiora`, `128,88 m`) — conservata** | `0,087` | `2` | `SUSPENDED_DUAL_ANOMALY_PENDING_SIR_CLARIFICATION` |
| `TOS11000058` | Castiglione d'Orcia | Castiglione d' Orcia (`SI`) | `672.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,585` | `13` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000059` | Ripa d'Orcia | Castiglione d'Orcia (`SI`) | `506.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,498` | `12` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000061` | Radicofani | Radicofani (`SI`) | `618.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,174` | `3` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000067` | Buonconvento | Montalcino (`SI`) | `188.00 mslm` | Interno (`Ombrone`, `0 m`) | `3,111` | `231` | `NOT_ADMISSIBLE_GAP_THRESHOLD` |
| `TOS11000080` | Pentolina | Chiusdino (`SI`) | `450.00 mslm` | Interno (`Ombrone`, `0 m`) | `14,759` | `523` | `REJECTED_EXTREME_VALUES_PENDING_SENSOR_DIAGNOSTICS` |
| `TOS11000082` | Monteroni Arbia Biena | Monteroni d'Arbia (`SI`) | `165.00 mslm` | Interno (`Ombrone`, `0 m`) | `2,414` | `56` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |
| `TOS11000087` | Gaiole in Chianti | Gaiole in Chianti (`SI`) | `360.00 mslm` | Interno (`Ombrone`, `0 m`) | `0,249` | `5` | `PROVISIONAL_QUANTITATIVE_PASS_PENDING_METADATA_AND_P_FLAG` |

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
