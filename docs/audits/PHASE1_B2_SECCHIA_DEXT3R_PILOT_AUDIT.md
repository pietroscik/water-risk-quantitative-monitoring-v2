# Linea B2 — Audit Empirico della Terna Pilota Secchia (ARPAE Dext3r)

> **Governance vincolante (baseline di riferimento `49ca2b3`):**
> - **Linea A congelata su `963dedd`** (nessuna modifica retroattiva ai contratti semantici o al freeze Phase 1).
> - **`dataset_verified = 0/22`** | **`scientific_data_or_model_approved = false`** | **`STATION_METADATA_VALIDATED = false`** | **`merge_performed = false`**.
> - Nessuna autorizzazione a calibrazione scientifica, modelli di rischio, `AAL`, `VaR`, `TVaR` o aggregazione multirischio.

---

## 1. Le tre richieste ARPAE Dext3r e relativi identificativi

Le tre estrazioni pilota sono state inviate sequenzialmente su `https://simc.arpae.it/dext3r/` (`source_host: simc.arpae.it`, formato `CSV`, singola stazione × singola variabile, licenza `CC-BY-4.0_ARPAE_Emilia_Romagna`):

| Richiesta | Stazione & Rete (`station_id` catalogo) | Variabile (`variable_id` BUFR) | Unità | Finestra richiesta | ID richiesta Dext3r (`task`) |
| --- | --- | --- | --- | --- | --- |
| **Richiesta 1** | **Lugo** — `idrtl9` (`-/1065365,4443329/idrtl9`) | Portata media giornaliera (`0,0,86400/1,-,-,-/B13226`) | `M**3/S` | `2004-01-01..2025-12-31` | `929882f2-1658-469f-8bda-3efd401e7fe6` |
| **Richiesta 2** | **Baiso** — `simnpr` (`-/1060571,4449907/simnpr`) | Precipitazione cumulata giornaliera (`1,0,86400/1,-,-,-/B13011`) | `KG/M**2` | `2004-01-01..2025-12-31` | `120685a8-7683-4cae-8c8a-23a5748b7580` |
| **Richiesta 3** | **Baiso** — `idrost` (`-/1060570,4449907/idrost`) | Precipitazione cumulata giornaliera (`1,0,86400/1,-,-,-/B13011`) | `KG/M**2` | `2004-01-01..2023-12-31` | `0ecff2ac-745f-4164-a867-38251595a54f` |

---

## 2. Provenienza, immutabilità e hash `SHA-256`

I file binari originali (`.zip` e `.csv` estratti byte-per-byte senza riscrittura) risiedono in `data/raw/phase1_hydrometeo/secchia_itb/dext3r/` e sono esclusi da Git tramite `.gitignore`. Sono tracciati in Git i **6 manifest immutabili** (`transformations: []`). La verifica su disco produce un'evidenza tipizzata non falsificabile (`VerifiedDext3rProvenance`) che distingue separatamente: (1) verifica del CSV contro il proprio manifest (`csv_verified_against_manifest`), (2) verifica dell'archivio ZIP padre contro il proprio manifest (`parent_zip_verified_against_manifest`, `None` se non eseguita) e (3) verifica del collegamento `parent_archive_sha256` (`parent_archive_sha256_link_verified`, `None` se lo ZIP non è verificato):

| Richiesta | Archivio ZIP (`size_bytes`, `SHA-256`) | CSV estratto (`size_bytes`, `SHA-256`) |
| --- | --- | --- |
| **Lugo (`idrtl9`)** | `dexter-929882f2-1658-469f-8bda-3efd401e7fe6.zip` — `64.720 B` — `1ef5d2400f0a1ac48749686d64f97feb2643a9a99575f4b8eaf44ab8b863ff8e` | `dexter-929882f2-1658-469f-8bda-3efd401e7fe6.csv` — `468.949 B` — `b06c8d8aefa393d5a3c1067cafb64336b3180a3c0c3c4e5a54eb61abcc5c1b7f` |
| **Baiso (`simnpr`)** | `dexter-120685a8-7683-4cae-8c8a-23a5748b7580.zip` — `46.577 B` — `c2636b7bdea482caa92623d0f71a3c4cd5c7e0d555b75bd5d0cc545df6671238` | `dexter-120685a8-7683-4cae-8c8a-23a5748b7580.csv` — `459.171 B` — `fbda079cd0f849e539ea6236f18578f0fbf6d4ef1b15cfcecf96dcfeabfeab23` |
| **Baiso (`idrost`)** | `dexter-0ecff2ac-745f-4164-a867-38251595a54f.zip` — `34.459 B` — `b15bc02321d40588fe4c694faa17d7b3c0f01b5a3e2d5e1b58bbc5797a6a2e28` | `dexter-0ecff2ac-745f-4164-a867-38251595a54f.csv` — `396.467 B` — `b7544ee6b0343e91da68b886f571225b801a1b8c7641151e75884932ba4f7189` |

---

## 3. Struttura reale dei CSV Dext3r e contratto dell'adapter

Tutti e tre i CSV condividono la stessa struttura **multi-blocco a 4 sezioni** (`UTF-8` senza BOM, `CRLF`, delimitatore `,`, decimale `.`):
1. **Preambolo:** `Arpae-SIMC` / riga vuota / `<Nome stazione>`.
2. **Serie temporale giornaliera UTC:** intestazione `Inizio validità (UTC),Fine validità (UTC),<Variabile> (<Unità>)`, intervalli esatti di 24h (`00:00:00+00:00` → `+1g`), **assenza totale di colonna flag di qualità**, mancanti rappresentati come **celle esplicitamente vuote** (`0` giorni omessi), `1` riga fuori finestra in testa (`2003-12-31`) dovuta a `begin_datetime=2003-12-31T23:00:00Z`.
3. **Metadati stazione in coda (10 colonne ufficiali):** nome, rete, comune, provincia, regione, nazione, quota, longitudine, latitudine, bacino — riconciliati al `100%` con `config/gate12_secchia_dext3r_target_catalog.yaml` *(etichetta ARPAE `"Gradi Centesimali"` = gradi decimali WGS84)*.
4. **Metadati variabile in coda (2 colonne ufficiali):** `Nome della variabile,Unita' di misura` *(i codici BUFR non compaiono nel CSV e vengono risolti tramite riconciliazione univoca sul catalogo)*.

### Confini espliciti del parser (`src/water_risk/acquisition/arpae_dext3r_adapter.py`)
- **Formato supportato:** estrazioni giornaliere UTC (`24h`) ARPAE-SIMC a singola stazione e singola variabile.
- **`Dext3rUnsupportedFormatError`:** estrazioni ben formate ma fuori perimetro (multi-stazione, multi-variabile, intervalli sub-giornalieri/plurigiornalieri, confini non mezzanotte UTC, versioni future di intestazione, invocazione del parser flat-table su file `Arpae-SIMC`).
- **`Dext3rMalformedFileError`:** file vuoti, blocchi mancanti/troncati, valori o metadati non finiti (`NaN`, `Inf`, `-Inf`), coordinate/quote fuori intervallo geografico, timestamp non UTC o intervalli non positivi, incoerenze tra blocchi, date duplicate o fuori ordine cronologico, finestra analitica invertita.
- **Preservazione dei valori e limite del parser:** `raw_value_text` conserva il testo decodificato della cella senza `.strip()`, separando rigorosamente cella vuota (`None`), zero numerico (`0.0`) e giorno assente dal calendario; l'immutabilità byte-per-byte è garantita dal file originale e dal relativo `SHA-256`. Il parser utilizza `splitlines()` e legge ogni riga singolarmente con `csv.reader`: eventuali campi CSV quotati contenenti ritorni a capo sono dichiaratamente fuori dal contratto supportato e vengono rifiutati fail-closed (`Dext3rMalformedFileError`).
- **Controlli cronologici obbligatori:** il rigetto di date duplicate e date fuori ordine cronologico è obbligatorio nel percorso produttivo e non disattivabile.
- **Screening Pettitt su soli anni completi (`>= 95%`):** gli anni con completezza inferiore al `95%` sono esclusi dall'aggregazione annuale passata a Pettitt e registrati esplicitamente in `excluded_incomplete_years`.

---

## 4. Copertura, completezza annuale e anomalie osservate

| Metrica (finestra individuale) | Lugo (`idrtl9`, `B13226`) | Baiso (`simnpr`, `B13011`) | Baiso (`idrost`, `B13011`) |
| --- | --- | --- | --- |
| Finestra analitica (`gg` attesi) | `2004-01-01..2025-12-31` (`8.036`) | `2004-01-01..2025-12-31` (`8.036`) | `2004-01-01..2023-12-31` (`7.305`) |
| Righe fuori finestra escluse dalle metriche | `1` (`2003-12-31`, `48.62`) | `1` (`2003-12-31`, `4.8`) | `1` (`2003-12-31`, `<VUOTO>`) |
| Giorni numerici validi (`%`) | `8.003` (`99,589%`) | `8.026` (`99,876%`) | `478` (`6,543%`) |
| Celle vuote esplicite (`%`) / giorni omessi | `33` (`0,411%`) / `0` | `10` (`0,124%`) / `0` | `6.827` (`93,457%`) / `0` |
| Gap continuo massimo | `14` gg (`2021-09-13..2021-09-26`) | `4` gg (`2024-04-21..2024-04-24`) | `6.454` gg (`2006-05-01..2023-12-31`) |
| Anni con completezza `>= 95%` | `22 / 22` | `22 / 22` | `1 / 20` (solo `2005`; `2006` parziale `120/365`) |
| Duplicati / Negativi | `0` / `0` | `0` / `0` | `0` / `0` |
| Zeri numerici (`0.0`) | **`271`** (`0` nel `2004–2021`; `271` dal `2022-07-10`) | `5.200` (`64,79%` giorni secchi) | `297` (`62,13%` su `478` gg validi) |
| Min / Media / Max | `0,00` / `18,2946` / `329,46 m³/s` | `0,0` / `2,3256` / `131,4 mm` | `0,0` / `3,1469` / `104,2 mm` |
| Screening Pettitt (`role="screening_only"`) | Media annua: `p = 0,8082` | Somma annua: `p = 1,0000` *(non certifica omogeneità strumentale né assenza di discontinuità)* | `INSUFFICIENT_YEARS` (`n_years = 2`) |
| `TEMPORAL_COVERAGE_STATUS` | `QUANTITATIVE_COVERAGE_ADMISSIBLE` | `QUANTITATIVE_COVERAGE_ADMISSIBLE` | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| `ANOMALY_SCREENING_STATUS` | `REQUIRES_DIAGNOSTIC_REVIEW_OBSERVED_ANOMALIES` | `NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT` | `NO_EXTREME_OR_NEGATIVE_FLAGS_OBSERVED_QUALITY_FLAGS_ABSENT` |
| `METROLOGICAL_VALIDATION_STATUS` | `PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT` | `PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT` | `PENDING_STATION_HISTORY_AND_METROLOGICAL_AUDIT` |

- **Lugo — i 271 zeri dal luglio 2022:** anomalia osservata di causa non ancora accertata (dal `2004` al `2021` il minimo assoluto è `0,35 m³/s`; dal `2022-07-10` compaiono `271` giorni a `0,00 m³/s` inclusi salti bruschi come `5,84 -> 0,00 -> 6,52` e `40,64 -> 0,00`). Non viene classificata automaticamente come guasto e non viene applicata alcuna correzione, filtro o sostituzione statistica.
- **Pettitt su Baiso `simnpr`:** `p = 1,0000` indica esclusivamente che questa specifica procedura di screening sulle cumulate annue non ha individuato un punto di cambiamento; non dimostra omogeneità strumentale, qualità metrologica né assenza di discontinuità.

---

## 5. Confronto `Baiso simnpr` vs `Baiso idrost` (`merge_performed: false`)

Classificazione: **`CANDIDATE_SPATIAL_OVERLAP_PENDING_STATION_IDENTITY_VALIDATION`** (`merge_performed: false`).

- **Sovrapposizione effettiva (`2004–2023`):** `478` giorni comuni validi (`2005-01-01..2006-04-30`), `6.821` solo in `simnpr`, `0` solo in `idrost`, `6` mancanti in entrambi.
- **Anno `2005` (`358` gg comuni):** `sum_simnpr = 871,2 mm` vs `sum_idrost = 1.316,8 mm` (**`-445,6 mm`**), `r = 0,6307`, `MAE = 2,941 mm/g`, scarto massimo **`76,0 mm`** (`2005-10-06`: `16,0` vs `92,0 mm`), non spiegato da slittamento di ±1 giorno (`lag 0` è il picco di correlazione).
- **Periodo `2006-01-01..2006-04-30` (`120` gg comuni):** corrispondenza identica **`120/120` (`100,0%`)**, `MAE = 0,000`, `r = 1,0000`, seguita dall'assenza di dati `idrost` dal `2006-05-01` al `2023-12-31`.
- **Conclusione:** l'evidenza esclude l'equivalenza operativa delle due serie nel `2005` e impedisce qualsiasi fusione automatica, senza ancora dimostrare la causa della divergenza né la relazione strumentale. La cessazione dei dati `idrost` nel `2006` dimostra una discontinuità nella disponibilità della serie, non necessariamente la cessazione fisica della stazione.

---

## 6. Limiti metrologici e separazione CI vs regressione empirica locale

- **Limiti metrologici aperti:** assenza di colonna flag di qualità in tutti i CSV Dext3r (quindi `validated_flag_days = 0`); assenza di storia stazionale, log di manutenzione/sostituzione sensori e scale di deflusso storiche per `Lugo idrtl9`.
- **Verifica CI vs verifica locale:** poiché i 6 binari `.zip`/`.csv` sono esclusi da Git, la CI remota verifica i contratti strutturali/semantici, i test sintetici negativi e la coerenza incrociata dei 6 manifest; il test `test_real_b2_pilot_trio_reproduces_independent_audit_and_baiso_overlap` viene eseguito come **regressione empirica locale** quando i tre CSV originali sono presenti su disco (e saltato in CI).

---

## 7. Decisioni di esclusione, sospensione e conservazione

- **`Baiso idrost`:** classificata `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` sulla finestra `2004–2023`; i `478` giorni validi restano conservati nell'archivio per confronti diagnostici storici senza attribuire loro rappresentatività ventennale.
- **`Lugo idrtl9`:** utilizzabile per audit tecnico-diagnostico, sospesa per qualsiasi impiego scientifico/modellistico in attesa di chiarimento ARPAE sui `271` zeri dal `2022` e sulle scale di deflusso.
- **`Baiso simnpr`:** copertura quantitativamente promettente, ma sospesa per validazione metrologica/scientifica in attesa di metadati stazionali e chiarimento sull'assenza di flag e sulla divergenza `2005` con `idrost`.

---

## 8. Stato delle quattro dimensioni di governance

| Serie pilota B2 | `DATA_ACQUISITION_STATUS` | `DATA_QUALITY_STATUS` | `SCIENTIFIC_USE_STATUS` | `MODEL_APPROVAL_STATUS` |
| --- | --- | --- | --- | --- |
| `Lugo (idrtl9 / B13226)` | `ACQUIRED_SHA256_VERIFIED` *(con manifest verificato su disco)* | `QUANTITATIVELY_AUDITED_WITH_RESERVATIONS` | `DIAGNOSTIC_AND_INVENTORY_ONLY` | `EMPIRICAL_DIAGNOSTIC_UNAPPROVED` |
| `Baiso (simnpr / B13011)` | `ACQUIRED_SHA256_VERIFIED` *(con manifest verificato su disco)* | `QUANTITATIVELY_AUDITED_ADMISSIBLE` *(esprime **esclusivamente** ammissibilità quantitativa su copertura e screening base — **non** validazione metrologica né approvazione scientifica)* | `DIAGNOSTIC_AND_INVENTORY_ONLY` | `EMPIRICAL_DIAGNOSTIC_UNAPPROVED` |
| `Baiso (idrost / B13011)` | `ACQUIRED_SHA256_VERIFIED` *(con manifest verificato su disco)* | `QUANTITATIVELY_AUDITED_WITH_RESERVATIONS` (`INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW`) | `DIAGNOSTIC_AND_INVENTORY_ONLY` | `EMPIRICAL_DIAGNOSTIC_UNAPPROVED` |

Stato globale invariato: **`dataset_verified = 0/22`**, **`scientific_data_or_model_approved = false`**, **`STATION_METADATA_VALIDATED = false`**, **Linea A congelata su `963dedd`**.

---

## 9. Estensione Ondata 2 e Ondata 3 (`8` nuove serie / `16` manifest — `6ce4ba6`)

In data `15/12/2026` sono state acquisite, congelate con doppia catena `SHA-256` (ZIP + CSV) e auditate tramite l'adapter v3 **otto ulteriori serie reali Dext3r** (`16` nuovi manifest, portando il bacino Secchia a **`11` serie reali / `22` manifest Dext3r** su **`96` manifest totali** nel repository). Tutte e `8` le serie sono state riconciliate al `100%` sul catalogo ufficiale senza modifiche all'adapter.

### 9.1 Audit individuale sulle finestre proprie (nessuna finestra comune artificiale)

| Serie & Rete (`task` ID) | Classe epistemica | Finestra propria | Validi (`%`) | Vuote / Gap max | Zeri (`0.0`) | Media / Max | Pettitt (`>= 95%`) | `TEMPORAL_COVERAGE_STATUS` / Note |
| --- | --- | --- | --- | --- | ---: | --- | --- | --- |
| **Ponte Bacchello** `idrtl9` (`36783a83`) | `OFFICIAL_DERIVED_PRODUCT` | `2004–2023` (`7.305` gg) | `6.209` (`84,997%`) | `1.096` / `366` gg (`2004`) | **`0`** | `21,94` / `478,72 m³/s` | `p = 0,8097` (`17` anni, `3` esclusi) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| **Ponte Alto** `idrtl9` (`f44122bc`) | `OFFICIAL_DERIVED_PRODUCT` | `2004–2023` (`7.305` gg) | `6.574` (`89,993%`) | `731` / `366` gg (`2004`) | **`0`** | `19,45` / `539,18 m³/s` | `p = 0,9828` (`18` anni, `2` esclusi) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| **Civago** `simnpr` (`b472d810`, `1.051 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `7.988` (`99,403%`) | `48` / `9` gg | `4.563` | `5,67` / `210,2 mm` | `p = 0,2519` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` · `1` estremo `>= 200 mm` da rivedere |
| **Ca' de Caroli** `simnpr` (`d5ce15a7`, `98 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `7.513` (`93,492%`) | `523` / `463` gg (`2008–2010`) | `4.750` | `2,15` / `101,8 mm` | `p = 1,0000` (`18` anni, `4` esclusi) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| **Ponte Cavola** `simnpr` (`5df1f87f`, `367 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `8.026` (`99,876%`) | `10` / `2` gg | `4.699` | `2,33` / `151,6 mm` | `p = 1,0000` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` *(copertura/screening base; metrologia pendente)* |
| **Pavullo** `simnpr` (`6a0b9a1b`, `687 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `8.016` (`99,751%`) | `20` / `5` gg | `5.463` | `2,17` / `134,0 mm` | `p = 1,0000` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` *(copertura/screening base; metrologia pendente)* |
| **Collagna** `simnpr` (`7f7b2806`, `832 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `8.019` (`99,788%`) | `17` / `10` gg | `4.968` | `4,75` / `204,8 mm` | `p = 0,4657` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` · `1` estremo `>= 200 mm` da rivedere |
| **S. Valentino** `simnpr` (`4099735f`, `302 m`) | `DIRECT_OBSERVATION` | `2004–2025` (`8.036` gg) | `7.176` (`89,298%`) | `860` / `459` gg (`2018–2019`) | `4.640` | `2,14` / `111,6 mm` | `p = 1,0000` (`16` anni, `6` esclusi) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |

### 9.2 Principali evidenze e stato Gate 1.2 Secchia
- **Localizzazione degli zeri di Lugo:** né `Ponte Bacchello` (`0` zeri, `min 0,01 m³/s`) né `Ponte Alto` (`0` zeri, `min 0,01 m³/s`) registrano portate nulle nel `2022–2023`, indicando che i `271` zeri dal luglio 2022 di `Lugo` non riflettono un'asciutta estesa al tratto di valle (causa comunque aperta in attesa di riscontro ARPAE).
- **Richiesta istituzionale inviata:** in data `15/12/2026` è stata inviata richiesta formale ad ARPAE-SIMC (`simc-urp@arpae.it`, CC `dext3r@arpae.it`) per scale di deflusso `Lugo`, divergenza `Baiso simnpr`/`idrost`, assenza di flag nei CSV Dext3r e storia stazionale.
- **Gate 1.2 Secchia:** resta **aperto** (`STATION_METADATA_VALIDATED: false`, `dataset_verified = 0/22`, `scientific_data_or_model_approved = false`).

---

## 10. Completamento Ondate 4–7 (`16` nuove serie / `32` manifest — `15/15 simnpr` + `11/11 idrtl9` = `128` manifest totali)

Tra il `15/12/2026` e il `16/12/2026` sono state acquisite, congelate con doppia catena `SHA-256` (ZIP + CSV) e auditate con l'adapter v3 le rimanenti **`16` serie operative Dext3r** (`8` pluviometri `simnpr` + `8` sezioni di portata `idrtl9`), raggiungendo il **100% del catalogo operativo Secchia** (`15/15` `simnpr` + `11/11` `idrtl9`, più `1` controllo storico `Baiso idrost` = **`27` coppie ZIP/CSV / `54` manifest Dext3r** su **`128` manifest totali**). Tutte le `16` serie sono state riconciliate al `100%` sul catalogo ufficiale senza alcuna modifica all'adapter.

### 10.1 Audit individuale sulle finestre proprie (Ondata 4–5: completamento `15/15` `simnpr`, `B13011`, `DIRECT_OBSERVATION`)

| Serie `simnpr` (`task` ID, quota) | Finestra propria | Validi (`%`) | Vuote / Gap max | Zeri (`0.0`) | Media / Max (`mm/g`) | Pettitt (`>= 95%`) | `TEMPORAL_COVERAGE_STATUS` / Note |
| --- | --- | --- | --- | ---: | --- | --- | --- |
| **Villa Minozzo** (`21653949`, `704 m`) | `2004–2025` (`8.036` gg) | `8.026` (`99,876%`) | `10` / `3` gg | `5.391` | `2,76` / `116,6` | `p = 1,0000` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |
| **Ligonchio** (`e2f85bfe`, `900 m`) | `2004–2025` (`8.036` gg) | `8.001` (`99,564%`) | `35` / `19` gg | `4.918` | `4,86` / `180,6` | `p = 0,6040` (`21/22` anni, `1` escl.) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |
| **Farneta** (`ed613105`, `703 m`) | `2004–2025` (`8.036` gg) | `8.022` (`99,826%`) | `14` / `7` gg | `5.068` | `2,75` / `124,2` | `p = 1,0000` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |
| **Febbio** (`a303dfed`, `1.148 m`) | `2004–2025` (`8.036` gg) | `8.016` (`99,751%`) | `20` / `9` gg | `4.405` | `4,92` / `186,8` | `p = 0,3471` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |
| **Ospitaletto** (`c7787060`, `1.150 m`) | `2004–2025` (`8.036` gg) | `8.024` (`99,851%`) | `12` / `5` gg | `4.509` | `6,06` / `221,8` | `p = 0,3689` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` · `1` estremo `>= 200 mm` da rivedere |
| **Frassinoro 0** (`3a7abcbe`, `1.091 m`) | `2004–2023` (`7.305` gg) | `6.920` (`94,730%`) | `385` / `365` gg (`2023`) | `4.535` | `2,99` / `119,8` | `p = 0,6024` (`19` anni, `2023` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` *(fine nominale `2023-01-01`)* |
| **Piandelagotti** (`e585dc56`, `1.219 m`) | `2004–2025` (`8.036` gg) | `7.996` (`99,502%`) | `40` / `38` gg | `4.190` | `4,80` / `162,6` | `p = 0,4004` (`21/22` anni, `1` escl.) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |
| **Polinago** (`0c81f731`, `754 m`) | `2004–2025` (`8.036` gg) | `8.025` (`99,863%`) | `11` / `8` gg | `5.234` | `2,53` / `147,4` | `p = 1,0000` (`22/22` anni) | `QUANTITATIVE_COVERAGE_ADMISSIBLE` |

### 10.2 Audit individuale sulle finestre proprie (Ondata 6–7: completamento `11/11` `idrtl9`, `B13226`, `OFFICIAL_DERIVED_PRODUCT`)

| Serie `idrtl9` (`task` ID, quota) | Finestra propria | Validi (`%`) | Vuote / Gap max | Zeri (`0.0`) | Media / Mediana / Max (`m³/s`) | Pettitt (`>= 95%`) | `TEMPORAL_COVERAGE_STATUS` / Note |
| --- | --- | --- | --- | ---: | --- | --- | --- |
| **Pioppa** (`b995ccb1`, `32 m`) | `2004–2023` (`7.305` gg) | `6.937` (`94,962%`) | `368` / `365` gg (`2019`) | `52` | `23,97` / `10,14` / `381,10` | `p = 1,0000` (`19` anni, `1` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` · zeri da verificare |
| **Rubiera SS9** (`b8a25b9a`, `57 m`) | `2004–2023` (`7.305` gg) | `5.817` (`79,630%`) | `1.488` / `730` gg (`2013–2014`) | **`847`** | `23,61` / `14,11` / `525,85` | `p = 1,0000` (`12` anni, `8` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` · `847` zeri da verificare |
| **Rossenna** (`07d3e33a`, `250 m`) | `2004–2023` (`7.305` gg) | `6.568` (`89,911%`) | `737` / `365` gg (`2005`) | `46` | `1,86` / `0,54` / `111,95` | `p = 0,0599` (`18` anni, `2` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` · zeri da verificare |
| **Ponte Cavola** (`ac5b0ba6`, `367 m`) | `2004–2023` (`7.305` gg) | `5.652` (`77,372%`) | `1.653` / `730` gg (`2017–2018`) | **`0`** | `7,14` / `4,50` / `116,85` | `p = 0,7253` (`13` anni, `7` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| **Gatta** (`5aa92718`, `397 m`) | `2004–2023` (`7.305` gg) | `4.447` (`60,876%`) | `2.858` / `1.461` gg (`2016–2019`) | `1` | `4,09` / `2,19` / `112,08` | `p = 0,6944` (`11` anni, `9` escl.) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` |
| **Ca' de Caroli** (`1471169a`, `98 m`) | `2004–2023` (`7.305` gg) | `2.554` (`34,962%`) | `4.751` / `3.287` gg (`2015–2023`) | `214` | `1,59` / `0,62` / `116,52` | `INSUFFICIENT_YEARS` (`6` anni) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` *(serie storica breve)* |
| **Ponte Dolo** (`3aa87b8e`, `339 m`) | `2004–2023` (`7.305` gg) | `2.192` (`30,007%`) | `5.113` / `3.287` gg (`2011–2019`) | `311` | `4,11` / `1,13` / `112,93` | `INSUFFICIENT_YEARS` (`6` anni) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` *(serie storica breve)* |
| **Gatta Secchiello** (`ca18e541`, `396 m`) | `2004–2023` (`7.305` gg) | `1.096` (`15,003%`) | `6.209` / `5.478` gg (`2009–2023`) | `1` | `0,89` / `0,66` / `14,14` | `INSUFFICIENT_YEARS` (`3` anni) | `INSUFFICIENT_TEMPORAL_COVERAGE_FOR_TARGET_WINDOW` *(serie storica breve)* |

### 10.3 Sintesi di chiusura acquisizione operativa Secchia (Gate 1.2 ancora aperto)
- **Rete pluviometrica `simnpr` (`15/15` acquisiti):** **`12/15`** stazioni superano la soglia di copertura temporale (`>= 99,4%` su `2004–2025`, con gap max `<= 38` gg); **`3/15`** presentano lacune pluriennali (`Ca' de Caroli`, `S. Valentino`, `Frassinoro 0` terminata al `2022-12-31`); **`3/15`** stazioni di crinale (`Civago`, `Collagna`, `Ospitaletto`) mostrano ciascuna `1` evento `>= 200 mm/g` coerente con l'orografia appenninica ma segnalato per revisione diagnostica.
- **Rete idrometrica portate `idrtl9` (`11/11` acquisite):** nessuna sezione è esente da riserve su `2004–2023/2025` — `Lugo` ha copertura `99,589%` ma `271` zeri anomali dal luglio `2022`; `Pioppa`, `Ponte Alto`, `Ponte Bacchello`, `Rossenna`, `Rubiera SS9`, `Ponte Cavola` e `Gatta` presentano da `1` a `9` anni interi vuoti (oltre a `847` zeri su `Rubiera SS9`); `Ca' de Caroli`, `Ponte Dolo` e `Gatta Secchiello` coprono solo `3–6` anni completi.
- **Governance immutata:** la completezza dell'acquisizione (`128/128` manifest verificati su disco) **non** promuove alcuna serie a validazione metrologica o scientifica (`STATION_METADATA_VALIDATED: false`, `dataset_verified = 0/22`, `scientific_data_or_model_approved = false`, Linea A congelata su `963dedd`).


