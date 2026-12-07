# Specifica Scientifica e Architetturale v2.0 (Revisione Audit 2 — Fase 0)

- **Progetto:** `water-risk-quantitative-monitoring-v2`
- **Stato:** Fase 0 chiusa (limitatamente ad architettura, contratti, governance e test: `phase_0_approved: true`, `scientific_data_or_model_approved: false`) — ingresso controllato al Gate di Fattibilità Fase 1
- **Versione:** 2.3.0

---

## 1. Finalità scientifica e perimetro del sistema

`water-risk-quantitative-monitoring-v2` costruisce una pipeline riproducibile, tracciabile e verificabile per **misurare quantitativamente il rischio idrico sul territorio italiano** a partire da dati territoriali reali provenienti da fonti ufficiali.

Il sistema separa nettamente quattro grandezze fisiche ed economiche:

1. **Pericolosità ($H$, Hazard):** probabilità, frequenza, intensità e durata di un evento fisico avverso (alluvione fluviale, alluvione pluviale, siccità meteorologica, siccità idrologica, stress idrico cronico).
2. **Esposizione ($E$, Exposure):** popolazione, edifici, superfici produttive/agricole e attività economiche localizzati nell'area soggetta a pericolosità, espressi in unità fisiche o monetarie stimate da registri ufficiali.
3. **Vulnerabilità ($V$, Vulnerability):** funzione di risposta che traduce un'intensità fisica di pericolosità in frazione di danno o perdita funzionale per una data classe di bene/settore.
4. **Perdita economica ($L$, Loss):**
   - **Perdita osservata ($L_{\text{obs}}$):** danno effettivamente registrato in archivi assicurativi, amministrativi o di protezione civile.
   - **Perdita modellata ($L_{\text{mod}}$):** stima statistica calibrata o simulazione/scenario ottenuta combinando $(H, E, V)$. In assenza di serie storiche sufficienti di danni osservati, il sistema dichiara il limite senza presentare simulazioni come distribuzioni empiriche di perdita.

---

## 2. Classificazione epistemica a 5 livelli e regola di non-promozione

Ogni dataset, indicatore o output deve dichiarare una delle **5 classi epistemiche ordinate** (`config/model_config.yaml`, `water_risk.contracts.EpistemicClass`):

| Rango | Classe epistemica | Definizione | Esempi nel dominio |
|---:|---|---|---|
| 1 | `DIRECT_OBSERVATION` | Osservazioni strumentali dirette, registri censuari/amministrativi e archivi di eventi/danni effettivamente registrati | Stazioni pluviometriche e idrometriche (SCIA/ARPA), confini ISTAT, registro unità locali ISTAT ASIA, Censimento popolazione, archivi eventi/danni osservati (HANZE, Polaris/DPC, statistiche IVASS/ANIA) |
| 2 | `OFFICIAL_DERIVED_PRODUCT` | Prodotti derivati istituzionali elaborati da enti ufficiali su osservazioni e modelli fisici validati | Mosaicatura pericolosità idraulica ISPRA IdroGEO / PGRA ABD, Copernicus DEM, reanalisi ERA5-Land, bilancio idrologico ISPRA BIGBANG, CORINE / Consumo di Suolo ISPRA, quotazioni OMI semestrali AdE |
| 3 | `MODELLED_INDICATOR` | Indicatori modellistici o funzioni di risposta standardizzate / di letteratura | Indici SPI/SPEI (EDO o calcolati), WEI+, WRI Aqueduct 4.0, curve profondità-danno JRC (Huizinga et al.) |
| 4 | `STATISTICAL_ESTIMATE` | Stime statistiche o econometriche ottenute combinando/disaggregando osservazioni o prodotti ufficiali | Valore economico esposto stimato (OMI × superfici / ASIA × stock capitale), disaggregazione comunale del valore aggiunto NUTS-3, stime di perdita calibrate su serie storiche |
| 5 | `SIMULATION_OR_SCENARIO` | Simulazioni stocastiche, copule, stress test e proiezioni di scenario | Simulazioni Monte Carlo, copule multi-bacino, metriche simulate di capitale (`AAL`, `VaR`, `TVaR`), stress test climatici (SSP2-4.5 / SSP5-8.5), scenari non calibrati |

### Regola di non-promozione epistemica (monotonicità)
Per ogni trasformazione $y = f(x_1, \dots, x_m)$:
$$\operatorname{rank}(y) \ge \max_{i=1,\dots,m} \operatorname{rank}(x_i)$$
Un output che combina input eterogenei **non può mai essere promosso** a una classe più osservazionale del proprio input più debole (`propagate_epistemic_class()` → `EpistemicPromotionError`).

---

## 3. Modello geografico multi-scala: separazione amministrativo / idrografico e crosswalk

### 3.1 Separazione formale tra regione, distretto, bacino e sottobacino
Il modello geografico vieta denominazioni composite ambigue (`forbid_ambiguous_admin_hydro_labels: true` in `config/geography.yaml`) e mantiene distinti quattro livelli:

1. **Regione (e gerarchia amministrativa ISTAT `ISTAT_2025`):** `cod_reg` (NUTS-2), `cod_prov` (NUTS-3), `pro_com` (LAU comunale 6 cifre), `belfiore_code` (catastale). Richiede tabella ufficiale di storicizzazione per fusioni comunali e vieta lookup hardcoded di province.
2. **Distretto Idrografico (`district_id`, art. 64 D.Lgs. 152/2006 — L. 221/2015 / WISE-EEA):**
   - **Classificazione normativa vigente (7 distretti):** `ITA` (Alpi Orientali), `ITB` (Fiume Po), `ITC` (Appennino Settentrionale), `ITE` (Appennino Centrale), `ITF` (Appennino Meridionale), `ITG` (Sardegna), `ITH` (Sicilia).
   - **Distinzione storica esplicita:** la precedente ripartizione normativa prevedeva **8 distretti**, includendo il distretto del **Serchio (`ITD`)**, successivamente accorpato in `ITC` (Appennino Settentrionale) dalla L. 221/2015. Il codice `ITD` non fa parte dei 7 distretti vigenti. Il codice `ITN` non è un distretto RBD ma un prefisso tecnico WISE/ISPRA per sottobacini e corpi idrici.
3. **Bacino idrografico (`basin_id`):** bacino fluviale principale all'interno del distretto (es. Po, Reno, Arno, Tevere).
4. **Sottobacino idrografico (`subbasin_id`):** unità idrologica elementare di calcolo e di sperimentazione del pilota.

### 3.2 Perimetro dell'Area Pilota — Opzione 3 confermata (`pending_data_feasibility`)
La **Regione Emilia-Romagna (`cod_reg: "08"`) NON coincide con il Distretto del Po (`ITB`)**, poiché il territorio regionale ricade in tre distretti distinti: **Po (`ITB`)**, **Appennino Settentrionale (`ITC`)** e, marginalmente, **Appennino Centrale (`ITE`)**. Le relazioni gerarchiche tra i quattro livelli (`subbasin → basin → district` molti-a-uno; `region ↔ district` molti-a-molti) sono verificate a runtime da `validate_geographic_hierarchy_relations()`.

È confermata l'**Opzione 3** (`pilot_area.selected_option: 3` in `config/geography.yaml`): **due sottobacini appartenenti a distretti idrografici differenti**, per verificare la trasferibilità del metodo:
- **Candidato A:** sottobacino **Secchia** nel Distretto del Po (**`ITB`**), delimitato mediante geometria ufficiale;
- **Candidato B:** sottobacino **Sele** nel Distretto dell'Appennino Meridionale (**`ITF`**), delimitato mediante geometria ufficiale.

Lo stato della selezione è registrato come **`subbasin_selection_status: "pending_data_feasibility"`**: i due sottobacini non vengono fissati definitivamente prima di aver verificato geometrie ufficiali, serie idrometriche, precipitazioni e copertura territoriale ed economica nel Gate di Fattibilità di Fase 1. Se uno dei due non supera i requisiti minimi, viene sostituito con un altro sottobacino dello stesso distretto.

### 3.3 Crosswalk `LAU × Sottobacino`: conservazione necessaria, adeguatezza fisica obbligatoria
- **CRS metrico per calcoli areali:** `EPSG:3035` (locale `EPSG:32632`, interscambio `EPSG:4326`).
- **Divieti assoluti:** vietato il join sul solo centroide (`forbid_centroid_only_join: true`) e vietato il fallback `nearest-basin` silenzioso (`forbid_silent_nearest_basin_fallback: true`).
- **Principio metodologico sui pesi:** la conservazione della massa ($\sum_{\text{target}} X = \sum_{\text{source}} X$) e la normalizzazione ($\sum w = 1$) sono condizioni **necessarie ma non sufficienti** per la correttezza fisica e statistica di un crosswalk. Ogni profilo definito in `config/geography.yaml` deve soddisfare anche tre controlli fisici/statistici:
  1. **Regola di supporto nullo (`zero_support_rule`):** dove il supporto fisico/economico è zero (es. boschi/acque per l'esposizione industriale; aree non edificate per lo stock OMI; aree fuori poligoni P3/P2/P1), il peso deve essere esattamente `0.0`.
  2. **Proporzionalità variabile-specifica al supporto appropriato:** la proporzionalità dipende dalla natura della variabile (superficie agricola → supporto agricolo; popolazione → distribuzione demografica; valore economico → esposizione economica/produttiva; precipitazione → supporto spaziale + interpolazione; pericolosità alluvionale → geometrie P3/P2/P1 mutuamente esclusive verificate con `validate_mutually_exclusive_hazard_shares()`).
  3. **Esplicitazione dell'ipotesi di omogeneità intra-cella e verifica MAUP:** ogni profilo documenta l'ipotesi di disaggregazione e misura quantitativamente la sensibilità alla scala/ponderazione tramite `evaluate_maup_sensitivity()`.

| Profilo variabile (`config/geography.yaml`) | Natura | Base di ponderazione (`weight_basis`) | Regola di supporto nullo (`zero_support_rule`) |
|---|---|---|---|
| `precipitation_and_meteo_drought` | `intensive` | `area` | `weight=0` fuori dominio terrestre |
| `hydrological_runoff_and_water_balance` | `extensive` | `hydrological_contributing_area` | `weight=0` fuori area drenante effettiva |
| `chronic_water_stress_index` | `intensive` | `hydrological_contributing_area` | `weight=0` senza copertura idrologica (mai coercizione a `0.0`) |
| `fluvial_pluvial_flood_hazard_area` | `extensive` | `flood_hazard_polygon_area` | `weight=0` fuori poligoni P3/P2/P1 mutuamente esclusivi |
| `demographic_exposure` | `extensive` | `population_census_cells` | `weight=0` su sezioni/celle con popolazione residente `0` |
| `real_estate_exposure_omi` | `extensive` *(stock)* / `intensive` *(EUR/m²)* | `residential_commercial_built_up_area` | `weight=0` su superfici non edificate |
| `economic_enterprise_exposure_asia` | `extensive` | `industrial_commercial_land_cover` | `weight=0` su boschi, rilievi, corpi idrici e aree non produttive |
| `agricultural_drought_exposure` | `extensive` | `agricultural_land_cover_area` | `weight=0` su aree urbane, industriali e forestali non agricole |

---

## 4. Limiti espliciti delle verifiche di Fase 0

Per prevenire fraintendimenti epistemici, la documentazione fissa tre distinzioni non negoziabili:

1. **Test software verdi $\neq$ validità scientifica su dati reali:** i test di Fase 0 dimostrano che i contratti e i gate funzionano sui casi previsti, non che i dati ufficiali reali siano stati acquisiti o validati.
2. **Raggiungibilità HTTP (`200 OK`) $\neq$ validazione del dataset:** verificare che un portale risponda via HTTP non dimostra completezza, stabilità, schema o usabilità del dataset sottostante.
3. **Conservazione della massa $\neq$ correttezza fisica/statistica dei pesi:** una matrice di pesi può conservare esattamente i totali e tuttavia essere fisicamente errata se usa un supporto inappropriato (es. ripartire imprese sulla superficie boschiva).

---

## 5. Le 7 regole architetturali non negoziabili e Roadmap (Fasi 0–6)

1. Nessun dato sintetico nella pipeline empirica (`assert_empirical_path`, `DatasetProvenance.assert_empirical`).
2. Provenienza verificabile (SHA-256) e immutabilità di `data/raw/` (`verify_dataset_bundle`, `verify_unchanged_during_execution`).
3. Nessun fallback silenzioso (intercettazione esplicita di `None`, `NaN`, `inf`, `-1`, `-9999` tramite `inspect_missing_values`).
4. Nessun risultato nazionale senza `CoverageReport` conforme alle soglie in `config/model_config.yaml`.
5. Classificazione epistemica a 5 livelli e divieto di promozione (`propagate_epistemic_class`).
6. Nessuna aggregazione prima della validazione empirica indipendente degli 8 driver (`assert_drivers_validated_for_aggregation`).
7. Riproducibilità completa verificata in ambiente isolato pulito e CI automatica (`.github/workflows/phase_gates.yml`).

Il repository `v1` (`https://github.com/pietroscik/water-risk-quantitative-monitoring.git`) rimane congelato e separato; l'audit completo dei suoi componenti è archiviato in `docs/methodology/v1_audit_triage_protocol.md`. Nessun modello statistico, simulazione Monte Carlo o aggregazione viene implementato in Fase 0.
