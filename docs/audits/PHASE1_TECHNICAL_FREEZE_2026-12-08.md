# Documento di Congelamento Tecnico — Fase 1 (2026-12-08)

> **Ambito vincolante:** questo documento congela formalmente lo stato tecnico, i 72 manifest verificati localmente, il registro delle 4 trasformazioni derivate e lo stato dei Gate 1.1–1.3 al commit di riferimento **`8a26ee1`**. La chiusura tecnica dell'Audit `1.3.1` **non equivale** a validazione scientifica delle fonti né autorizza l'avvio di modelli di rischio o stime di perdita.

---

## 1. Commit di riferimento e perimetro di verifica

| Elemento | Valore verificato |
| --- | --- |
| Repository | `water-risk-quantitative-monitoring-v2` (ramo `main`, legacy `v1` congelato e intatto) |
| **Commit di riferimento (baseline tecnica)** | **`8a26ee19550265508f0aac1cc9f17aeb46586d0a`** (`8a26ee1`) |
| CI remota GitHub Actions su `8a26ee1` | Run `#48120874757` — Python `3.11 / 3.12 / 3.13` tutti `completed / success`, `0` annotations *(modalità `metadata-only`: binari raw/derivati assenti sul runner)* |
| Verifica locale completa su `8a26ee1` | `scripts/check_phase0_gates.py --require-raw-files`: **`72` manifest con contenuto + SHA-256 verificati su disco** (`68 raw` + `4 processed`), `0` metadata-only; `ruff`: `0` errori; `pytest`: `32 passed, 1 skipped` in `clean-venv` e `8/8 passed` nello stack geospaziale completo |
| Governance scientifica | `phase_0_approved: true` | **`dataset_verified: 0/22`** | **`scientific_data_or_model_approved: false`** |
| Nota epistemica di audit | I risultati sopra riportati sono stati prodotti e verificati nell'ambiente di esecuzione locale dell'agente e in CI remota; non sostituiscono un'eventuale ispezione indipendente del codice e dei binari da parte del revisore. |

---

## 2. Elenco completo dei 72 manifest verificati su disco (`68 raw` + `4 processed`)

Tutti i 72 manifest sotto `data/raw/` (`68`) e `data/processed/` (`4`) sono versionati in Git (con `0` file binari tracciati in Git) e hanno superato la verifica byte-per-byte `SHA-256` contro i rispettivi file su disco tramite `scripts/check_phase0_gates.py --require-raw-files`.

| # | Stage | Manifest versionato | `source_id` | `epistemic_class` | Versione | Dimensione (B) | SHA-256 (primi 16 hex) |
| ---: | --- | --- | --- | --- | --- | ---: | --- |
| 1 | `processed` | `data/processed/phase1_gate13_derived/ispra_flood_ombrone_exclusive_v1.gpkg.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `ISPRA_FLOOD_GRID_1MM_EXCLUSIVE_V1` | 12,042,240 | `c031826b591e41e5...` |
| 2 | `processed` | `data/processed/phase1_gate13_derived/pai_frane_2025_ombrone_exclusive_v1.gpkg.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `PAI_PRECEDENCE_V1` | 237,707,264 | `e7bf8a924725f28f...` |
| 3 | `processed` | `data/processed/phase1_gate13_derived/pai_frane_2025_secchia_exclusive_v1.gpkg.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `PAI_PRECEDENCE_V1` | 14,405,632 | `bf4e38ca0b3ffe9d...` |
| 4 | `processed` | `data/processed/phase1_gate13_derived/pgra_secchia_3domains_v1.gpkg.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `PGRA_3DOMAINS_V1` | 2,220,032 | `578cabb50a2ff424...` |
| 5 | `raw` | `data/raw/phase1_gate13/ade_catasto_tabelle2025.zip.manifest.json` | `EXP_ADE_CATASTO_2025` | `DIRECT_OBSERVATION` | `2025` | 139,854 | `f10f9a14688bbab1...` |
| 6 | `raw` | `data/raw/phase1_gate13/idrogeo_pir_comuni.json.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `2026-12-07` | 2,244,619 | `0a970c13712fb19f...` |
| 7 | `raw` | `data/raw/phase1_gate13/idrogeo_pir_pilot_details.json.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `2026-12-07` | 250,523 | `4328f28c2d1aba79...` |
| 8 | `raw` | `data/raw/phase1_gate13/istat_asia_ul_pilot_part1.csv.manifest.json` | `EXP_ISTAT_ASIA` | `DIRECT_OBSERVATION` | `2026-12-07` | 19,066 | `e5c16ff1c04a6390...` |
| 9 | `raw` | `data/raw/phase1_gate13/istat_asia_ul_pilot_part2.csv.manifest.json` | `EXP_ISTAT_ASIA` | `DIRECT_OBSERVATION` | `2026-12-07` | 19,048 | `82be2f7737536924...` |
| 10 | `raw` | `data/raw/phase1_gate13/istat_asia_ul_pilot_part3.csv.manifest.json` | `EXP_ISTAT_ASIA` | `DIRECT_OBSERVATION` | `2026-12-07` | 18,987 | `41fa136595bc25e8...` |
| 11 | `raw` | `data/raw/phase1_gate13/istat_asia_ul_pilot_part4.csv.manifest.json` | `EXP_ISTAT_ASIA` | `DIRECT_OBSERVATION` | `2026-12-07` | 17,472 | `6c53c9f419e9b7b0...` |
| 12 | `raw` | `data/raw/phase1_gate13/istat_popres_pilot_part1.csv.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2026-12-07` | 11,235 | `8626c7a01725dceb...` |
| 13 | `raw` | `data/raw/phase1_gate13/istat_popres_pilot_part2.csv.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2026-12-07` | 11,222 | `1d639d586b905071...` |
| 14 | `raw` | `data/raw/phase1_gate13/istat_popres_pilot_part3.csv.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2026-12-07` | 11,186 | `42f03c3bc1206089...` |
| 15 | `raw` | `data/raw/phase1_gate13/istat_popres_pilot_part4.csv.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2026-12-07` | 10,288 | `ffa28a5794491f50...` |
| 16 | `raw` | `data/raw/phase1_gate13_vectors/ispra_landslides/ispra_pai_frane_2025_ombrone.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `2025` | 413,630,483 | `f24af0c8de0a2124...` |
| 17 | `raw` | `data/raw/phase1_gate13_vectors/ispra_landslides/ispra_pai_frane_2025_secchia.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `2025` | 50,617,491 | `3ecaa87458a42ea2...` |
| 18 | `raw` | `data/raw/phase1_gate13_vectors/istat_2021/R03_21.zip.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2021` | 61,888,278 | `c4baaa8398dd24ab...` |
| 19 | `raw` | `data/raw/phase1_gate13_vectors/istat_2021/R08_21.zip.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2021` | 40,701,699 | `da376bd5bee0020c...` |
| 20 | `raw` | `data/raw/phase1_gate13_vectors/istat_2021/R09_21.zip.manifest.json` | `EXP_ISTAT_CENSUS_ACCOUNTS` | `DIRECT_OBSERVATION` | `2021` | 64,680,099 | `5b5a425a2cff239c...` |
| 21 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/arpae_pgra_secchia_bbox.geojson.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `2026-07-28` | 37,073,978 | `d86e55643855f838...` |
| 22 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p1_ombrone.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 29,739,786 | `76fb8ebae690a0d8...` |
| 23 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p1_secchia.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 180,784 | `5883c48372c2744b...` |
| 24 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p2_ombrone.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 22,083,638 | `a947601edcf0e1ba...` |
| 25 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p2_secchia.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 1,262,093 | `7960345e94343ba8...` |
| 26 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p3_ombrone.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 2,536,555 | `bb04c5409377dc9a...` |
| 27 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/ispra_flood_p3_secchia.geojson.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `4.0` | 3,184,791 | `b9a287dfa95c58a3...` |
| 28 | `raw` | `data/raw/phase1_gate13_vectors/pgra_flood/Mosaicatura_ISPRA_2020_aree_pericolosita_idraulica.zip.manifest.json` | `HAZ_FLUVIAL_IDROGEO` | `OFFICIAL_DERIVED_PRODUCT` | `v.5.0-2020` | 753,540,488 | `341bd743093e5e40...` |
| 29 | `raw` | `data/raw/phase1_geometries/adbam/EX_ADB_INTERR_SELE_PAI_RI_Fasce_fluviali.zip.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBAM_UoM_Sele_PAI_RI` | 9,669,367 | `e2ab63fcc51c37ac...` |
| 30 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.dbf.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 8,946 | `1402e49f029de298...` |
| 31 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.prj.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 462 | `9df1fcb5045da991...` |
| 32 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.SHP.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 510,452 | `7f170527955d4e7b...` |
| 33 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_bacini_12nov13_UTMED50.shx.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 404 | `d77c4559b1c91d93...` |
| 34 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_sottobac_12nov13_UTMED50.dbf.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 36,050 | `0d71f46a9a7bfb87...` |
| 35 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_sottobac_12nov13_UTMED50.prj.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 462 | `9df1fcb5045da991...` |
| 36 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_sottobac_12nov13_UTMED50.SHP.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 805,332 | `0081c8ce89817515...` |
| 37 | `raw` | `data/raw/phase1_geometries/adbpo/AdbPo_sottobac_12nov13_UTMED50.shx.manifest.json` | `HAZ_FLUVIAL_ABD` | `OFFICIAL_DERIVED_PRODUCT` | `AdBPo_2013-11-12_UTMED50` | 764 | `9a9a4cfb80a3a7e3...` |
| 38 | `raw` | `data/raw/phase1_geometries/istat/Limiti01012025_g.zip.manifest.json` | `GEO_ISTAT_BOUNDARIES` | `DIRECT_OBSERVATION` | `ISTAT_2025_generalized` | 10,410,520 | `d3bbf80b316a8014...` |
| 39 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/arpae_allerta_hydro_stations.json.manifest.json` | `HAZ_HYDRO_ARPA_ISPRA` | `DIRECT_OBSERVATION` | `AllertaMeteoER_B13215_snapshot` | 44,923 | `495da156d5a27a73...` |
| 40 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/arpae_allerta_rain_stations.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `AllertaMeteoER_B13011_snapshot` | 51,370 | `62eeae4e8f7f2e51...` |
| 41 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/arpae_portata_istantanea_recenti.json.manifest.json` | `HAZ_HYDRO_ARPA_ISPRA` | `DIRECT_OBSERVATION` | `ARPAE_ODS_discharge_recent` | 2,630,125 | `29a8a905a4aadc7f...` |
| 42 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/dext3r_archivesummary.json.manifest.json` | `HAZ_HYDRO_ARPA_ISPRA` | `DIRECT_OBSERVATION` | `2026-12-07` | 2,191,105 | `9a24a4c9e1e8f59c...` |
| 43 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/dext3r_stations.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 1,230,314 | `0bef4cc4269fb949...` |
| 44 | `raw` | `data/raw/phase1_hydrometeo/secchia_itb/dext3r_variables.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 22,844 | `7cda8c12c996bc7e...` |
| 45 | `raw` | `data/raw/phase1_hydrometeo/sele_itf/campania_cf_sensori.json.manifest.json` | `HAZ_HYDRO_ARPA_ISPRA` | `DIRECT_OBSERVATION` | `CampaniaCF_sensori_registry` | 193,301 | `8b2893de62958af4...` |
| 46 | `raw` | `data/raw/phase1_hydrometeo/sele_itf/campania_cf_stazioni.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `CampaniaCF_stazioni_registry` | 48,105 | `177d06acf99e087a...` |
| 47 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS01001284.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 528,849 | `4c009815f4113c1c...` |
| 48 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS01002779.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 528,937 | `f1a3224eb9d5b218...` |
| 49 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000015.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 803,332 | `0dd6716b76d79b86...` |
| 50 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000019.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 525,271 | `66738b0e6c61a021...` |
| 51 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000051.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 758,854 | `02bf531b26d4e0db...` |
| 52 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000052.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 735,914 | `d72b63b32c46d869...` |
| 53 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000058.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 760,848 | `04eaaed5d478d7a4...` |
| 54 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000059.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 724,386 | `72dc38b0476ff575...` |
| 55 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000061.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 760,875 | `7e5639051b956d44...` |
| 56 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000067.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 760,440 | `bf6ede45a6403b13...` |
| 57 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000080.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 727,054 | `3c38e5bcd29d324d...` |
| 58 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000082.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 758,507 | `b6d118580789df89...` |
| 59 | `raw` | `data/raw/phase1_itc_ombrone/p_TOS11000087.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 701,138 | `e8d58cfaf73e495a...` |
| 60 | `raw` | `data/raw/phase1_itc_ombrone/q_TOS01005791_sasso_dombrone.json.manifest.json` | `HAZ_HYDRO_ARPA_ISPRA` | `DIRECT_OBSERVATION` | `2026-12-07` | 1,475,863 | `7558b7dde801e74a...` |
| 61 | `raw` | `data/raw/phase1_itc_ombrone/sir_toscana_bacini_sottesi_2022.geojson.manifest.json` | `GEO_ISPRA_DISTRICTS` | `DIRECT_OBSERVATION` | `2026-12-07` | 6,606,309 | `d9aff216b8f59971...` |
| 62 | `raw` | `data/raw/phase1_itc_ombrone/sir_toscana_reports.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `OFFICIAL_DERIVED_PRODUCT` | `2026-12-07` | 111,066 | `24b388492a5e3ce5...` |
| 63 | `raw` | `data/raw/phase1_itc_ombrone/sir_toscana_stazioni.json.manifest.json` | `HAZ_METEO_SCIA_ARPA` | `DIRECT_OBSERVATION` | `2026-12-07` | 1,439,217 | `269953d5d601e5ba...` |
| 64 | `raw` | `data/raw/phase1_productive_support/corine/ispra_clc2018_l3_ombrone.geojson.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `CLC2018_L3` | 4,590,720 | `bcc77e83c9997353...` |
| 65 | `raw` | `data/raw/phase1_productive_support/corine/ispra_clc2018_l3_secchia.geojson.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `CLC2018_L3` | 11,451,350 | `fb94d1b87dcae251...` |
| 66 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_consumo_suolo_comunale_2025_pilots.json.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2025_RDN` | 124,148 | `9be51eb77b6cd98c...` |
| 67 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_sc_laea_2022_111_ombrone_strip1.tif.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2022_v4_1_111` | 26,045,731 | `b7857616cdb9122a...` |
| 68 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_sc_laea_2022_111_ombrone_strip2.tif.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2022_v4_1_111` | 27,487,523 | `372d95b157909aae...` |
| 69 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_sc_laea_2022_111_secchia_strip1.tif.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2022_v4_1_111` | 22,931,691 | `11717b19816a4213...` |
| 70 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_sc_laea_2022_111_secchia_strip2.tif.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2022_v4_1_111` | 25,503,979 | `0c687cf3ac895fb6...` |
| 71 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/ispra_sc_laea_2022_111_secchia_strip3.tif.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2022_v4_1_111` | 6,442,523 | `855da93a35a247d1...` |
| 72 | `raw` | `data/raw/phase1_productive_support/ispra_consumo_suolo/snpa_consumo_suolo_2026_dati_principali.xlsx.manifest.json` | `VULN_CLC_ISPRA_LAND` | `OFFICIAL_DERIVED_PRODUCT` | `2026-10` | 1,725,572 | `716e884e4249c658...` |

---

## 3. Stato dei Gate 1.1, 1.2 e 1.3

### 3.1 Riepilogo per gate e linea operativa

| Gate / Linea | Componente | Stato al congelamento | Condizioni residue / Note vincolanti |
| --- | --- | --- | --- |
| **Gate 1.1** | Geografia pilota (`ITB` Secchia `2.101,53 km²` + `ITC` Ombrone `2.687,66 km²`; `ITF` Sele sospeso) | **CHIUSO (PASS)** | Confini ufficiali AdBPo e SIR Toscana verificati in `EPSG:3035`; distinzione `7` distretti vigenti vs `ITD` storico preservata. |
| **Gate 1.2 (Linea B)** | **Ombrone (`ITC` — SIR Toscana)** | **APERTO** | `ACQUISITION_COMPLETE: true` · `SERIES_QUALITY_AUDITED: true` (10/13 pluviometri ammissibili quantitativamente e portata `TOS01005791` `0,66%` missing, gap max `8 gg`, transizione flag `V→P` documentata) · **`STATION_METADATA_VALIDATED: false`** (in attesa storia stazioni, spostamenti, cambi strumentali, curve di deflusso e semantica flag `P`). |
| **Gate 1.2 (Linea B)** | **Secchia (`ITB` — ARPAE Dext3r)** | **APERTO** | **`ACQUISITION_COMPLETE: false`** · `SERIES_QUALITY_AUDITED: false` · `STATION_METADATA_VALIDATED: false` (cataloghi verificati, in attesa CSV storici giornalieri `2004–2025`; distinzione permanente tra precipitazione, livello idrometrico e portata). |
| **Gate 1.3 (Linea A)** | **ISPRA `v. 5.0 – 2020` (mosaico idraulico nazionale)** | **CONGELATO SUL PIANO TECNICO (Audit `1.3.1` PASS)** | ZIP ufficiale `753,5 MB` immutato + evidenze documentali congelate (`outputs/ispra_v5_evidence_freeze.json`); derivato Ombrone `1 mm` congelato (`c031826b...`). **Non** validato scientificamente; **mai** fuso con PGRA ARPAE. |
| **Gate 1.3 (Linea A)** | **PGRA ARPAE Emilia-Romagna (Secchia — 3 domini)** | **PASS AUDIT GEOMETRICO** | Domini `RP`, `RSCM`, `RSP` mantenuti autonomi (`pgra_secchia_3domains_v1.gpkg`, `0,0 m²` overlap intra-dominio; `RSP P1` esplicitamente `MISSING_NOT_MAPPED_IN_SOURCE`, sentinella `-777` non numerica). |
| **Gate 1.3 (Linea A)** | **PAI Frane 2025 (Secchia e Ombrone)** | **PASS AUDIT GEOMETRICO** | Derivazioni esclusive `PAI_PRECEDENCE_V1` (`P4>P3>P2>P1>AA`) con `0` invalide e cataloghi completi delle geometrie vuote post-riparazione (`2` Secchia, `195` Ombrone, tutte con area raw `0,0 m²`). |
| **Gate 1.3 (Linea A)** | **CORINE 2018, ISPRA Consumo di Suolo `10 m` e ISTAT/AdE** | **ACQUISIZIONE E AUDIT PRELIMINARE SUPERATI** | Semantiche separate: copertura del suolo / suolo edificato (`VULN_CLC_ISPRA_LAND`), stock aziendale/demografico (`EXP_ISTAT_ASIA`, `EXP_ISTAT_CENSUS_ACCOUNTS`), consistenza catastale non di mercato (`EXP_ADE_CATASTO_2025`). Nessuna disaggregazione o stima di esposizione ancora eseguita. |

---

## 4. Fonti acquisite e fonti ancora mancanti (riconciliazione 22/22 `config/sources.yaml`)

Tutte le **22 fonti** censite (`19 core` + `3 integrative approvate`) mantengono **`dataset_verified: false`** (`0/22` validate). Al congelamento, **10 fonti** dispongono di artefatti raw/derivati acquisiti e verificati localmente su disco (`72` manifest) e **12 fonti** non risultano ancora acquisite.

| `source_id` | Gruppo | Driver | Manifest su disco | Stato acquisizione al 2026-12-08 | `dataset_verified` | Note e lacune esplicite |
| --- | --- | --- | ---: | --- | --- | --- |
| `GEO_ISTAT_BOUNDARIES` | `core_19` | `geography_admin` | 1 | Acquisita (raw verificato) | `false` | Confini amministrativi ISTAT 2025 (`Limiti01012025_g.zip`); Gate 1.1 superato; `dataset_verified: false`. |
| `GEO_ISPRA_DISTRICTS` | `core_19` | `geography_hydro` | 1 | Acquisita parzialmente (bacino ITC) | `false` | Bacini sottesi SIR Toscana 2022 (`TOS01005791` Ombrone, `2.687,66 km²`); per ITB Secchia geometria ufficiale AdBPo sotto `HAZ_FLUVIAL_ABD`; mancano confini distrettuali nazionali completi per scala nazionale. |
| `GEO_EU_DEM` | `core_19` | `topography` | 0 | Non acquisita | `false` | Copernicus DEM GLO-30 / EU-DEM; pianificata per fasi successive di supporto topografico. |
| `HAZ_FLUVIAL_IDROGEO` | `core_19` | `fluvial_flood` | 14 | Acquisita e auditata tecnicamente | `false` | ZIP ufficiale ISPRA `v. 5.0 – 2020` (`753,5 MB`, `EPSG:3035`), indicatori comunali PIR, REST v4 (lacune OID HTTP 500 sul Secchia documentate, non sostituite), PAI Frane 2025 Secchia & Ombrone, e 3 GeoPackage derivati. Validazione scientifica NON ancora concessa. |
| `HAZ_FLUVIAL_ABD` | `core_19` | `fluvial_flood` | 11 | Acquisita (piloti ITB + archivio ITF sospeso) | `false` | Geometrie ufficiali AdBPo (`AdbPo_bacini/sottobac`, Secchia `2.101,53 km²`), PGRA ARPAE Emilia-Romagna (3 domini autonomi `RP`/`RSCM`/`RSP` + derivato `pgra_secchia_3domains_v1.gpkg`), e archivio AdBAM Sele (pilota `ITF` sospeso). |
| `HAZ_PLUVIAL_ERA5LAND` | `core_19` | `pluvial_flood` | 0 | Non acquisita | `false` | Richiede credenziali `.cdsapirc` Copernicus CDS; rinviata dopo completamento osservazioni a terra Gate 1.2. |
| `HAZ_METEO_SCIA_ARPA` | `core_19` | `meteorological_drought_and_pluvial` | 19 | Acquisita parzialmente (Ombrone completa; Secchia solo cataloghi) | `false` | Ombrone (`ITC`): 13 pluviometri SIR Toscana `2004–2025` acquisiti e auditati (10 ammissibili quantitativamente; metadati storici e semantica flag `P` in attesa). Secchia (`ITB`): cataloghi Dext3r/Allerta verificati, **mancano CSV storici `2004–2025`**. Sele (`ITF`): solo registro stazioni (sospeso). |
| `HAZ_DROUGHT_EDO` | `core_19` | `meteorological_drought` | 0 | Non acquisita | `false` | European Drought Observatory (SPI/SPEI/SMA); prevista per Fase 3. |
| `HAZ_HYDRO_ARPA_ISPRA` | `core_19` | `hydrological_drought` | 5 | Acquisita parzialmente (Ombrone serie Q; Secchia solo cataloghi/recenti) | `false` | Ombrone (`ITC`): serie portata giornaliera Sasso d'Ombrone `TOS01005791` `2004–2025` (`0,66%` mancanti, gap max `8 gg`), **in attesa storia stazioni e curve di deflusso**. Secchia (`ITB`): cataloghi Dext3r e snapshot recenti, **mancano CSV storici `2004–2025`** (livello ≠ portata senza scala di deflusso). |
| `HAZ_STRESS_BIGBANG` | `core_19` | `chronic_water_stress` | 0 | Non acquisita | `false` | Bilancio idrologico ISPRA BIGBANG / WEI+; prevista per Fase 3. |
| `HAZ_STRESS_AQUEDUCT` | `core_19` | `chronic_water_stress` | 0 | Non acquisita | `false` | WRI Aqueduct 4.0 (solo benchmark globale diagnostico); prevista per Fase 3. |
| `EXP_ISTAT_ASIA` | `core_19` | `economic_exposure` | 4 | Acquisita (98 comuni pilota) | `false` | Unità locali e addetti ASIA ISTAT SDMX (`183_285`, 4 partizioni); supporto di esposizione aziendale, nessuna disaggregazione sub-comunale ancora eseguita. |
| `EXP_ISTAT_CENSUS_ACCOUNTS` | `core_19` | `economic_exposure` | 7 | Acquisita (98 comuni + basi territoriali 2021) | `false` | Popolazione residente (`22_289`, 4 partizioni) e basi territoriali ISTAT 2021 (`R03`, `R08`, `R09`); nessuna aggregazione di rischio ancora eseguita. |
| `EXP_ADE_OMI` | `core_19` | `economic_exposure` | 0 | Non acquisita | `false` | Quotazioni Immobiliari OMI Agenzia delle Entrate (richiede fornitura autenticata Fisconline/Entratel). |
| `VULN_CLC_ISPRA_LAND` | `core_19` | `vulnerability` | 9 | Acquisita (supporti spaziali piloti) | `false` | CORINE Land Cover 2018 L3 (Secchia & Ombrone), Consumo di Suolo ISPRA comunale 2025, 5 strisce raster `10 m` classe `111` edificato 2022 (`EPSG:3035`), e tabelle SNPA 2026. Mantenuto come supporto territoriale, non ancora esposizione stimata. |
| `VULN_JRC_CURVES` | `core_19` | `vulnerability` | 0 | Non acquisita | `false` | Curve profondità-danno JRC (Huizinga et al.); rinviate a Fase 3–4 (vietate prima dei gate). |
| `LOSS_HANZE` | `core_19` | `economic_losses` | 0 | Non acquisita | `false` | HANZE v2.1 Historical Flood Database; rinviata a Fase 4. |
| `LOSS_ISPRA_RENDIS_DPC` | `core_19` | `economic_losses` | 0 | Non acquisita | `false` | ReNDiS / DPC / CNR-IRPI Polaris; rinviata a Fase 4. |
| `LOSS_IVASS_ANIA` | `core_19` | `economic_losses` | 0 | Non acquisita | `false` | Statistiche sinistri catastrofi naturali IVASS/ANIA (solo aggregati pubblici); rinviata a Fase 4. |
| `EXP_ADE_CATASTO_2025` | `integrative_approved` | `economic_exposure` | 1 | Acquisita (raw verificato) | `false` | Statistiche catastali AdE `Tabelle2025.zip` (Gruppi A–F); solo stock amministrativo complementare, **vietato** usarlo come valore di mercato o assicurabile. |
| `VAL_COPERNICUS_EMS` | `integrative_approved` | `validation_backtesting` | 0 | Non acquisita | `false` | Copernicus EMS Rapid Mapping (solo backtesting eventi mappati; vietato per frequenze/tempi di ritorno). |
| `GEO_INGV_TINITALY_10M` | `integrative_approved` | `topography` | 0 | Non acquisita | `false` | Opzionale sul solo pilota per sensibilità topografica rispetto a Copernicus DEM 30 m. |

---

## 5. Trasformazioni approvate sul piano tecnico-topologico (`config/transformation_registry.yaml`)

Le 4 trasformazioni geospaziali seguenti sono registrate in `config/transformation_registry.yaml` (`schema_version: 1.2.0`) con catena completa a 4 stadi, separazione esplicita tra `historical_generator`, `reproduction_implementation` e `verifier`, versioni esatte delle dipendenze (`Python 3.13.5`, `GeoPandas 1.1.1`, `Shapely 2.1.2`, `GEOS 3.13.1`, `PyProj 3.7.2`, `Pyogrio 0.11.1`) e verifica automatica di integrità:

| Prodotto derivato | Regola / Algoritmo | Commit generatore storico | SHA-256 canonico (identità binaria) | Dimensione (B) | Verifiche tecniche superate |
| --- | --- | --- | --- | ---: | --- |
| `pai_frane_2025_secchia_exclusive_v1.gpkg` | `PAI_PRECEDENCE_V1` (`make_valid` + precedenza `P4>P3>P2>P1>AA`) | `2228497` | `bf4e38ca0b3ffe9d...` | 14,405,632 | `0` invalide, `0,0 m²` overlap inter-classe, conservazione `0,0 m²`, `2` vuote raw (`0 m²`) catalogate |
| `pai_frane_2025_ombrone_exclusive_v1.gpkg` | `PAI_PRECEDENCE_V1` (`make_valid` + precedenza `P4>P3>P2>P1>AA`) | `2228497` | `e7bf8a924725f28f...` | 237,707,264 | `0` invalide, `1,4e-5 m²` overlap inter-classe, conservazione `0,0 m²`, `195` vuote raw (`0 m²`) catalogate |
| `pgra_secchia_3domains_v1.gpkg` | `PGRA_GEOMETRIC_DECOMPOSITION_V1` (3 domini autonomi `RP`, `RSCM`, `RSP`) | `2228497` | `578cabb50a2ff424...` | 2,220,032 | `0,0 m²` overlap intra-dominio, `RSP P1 = NULL` esplicito, overlap `RP∩RSCM = 0,1016 km²` documentato |
| `ispra_flood_ombrone_exclusive_v1.gpkg` | `ISPRA_FLOOD_GRID_1MM_EXCLUSIVE_V1` (`set_precision(0.001)` + noding + `polygonize` + truth table) | `55fcdcd` | `c031826b591e41e5...` | 12,042,240 | `0` invalide, `0,0 m²` overlap, `43.410/43.410` facce contabilizzate (`0` orfane), invarianza d'ordine `0,0 m²`, bilancio IEEE-754 full-precision (`max residuo = 2,62e-8 m²`), `800` facce matchate sui `795/795` ring interni di `P1` (`soglia 0,999`, `min 0,999882`) + `2` cavità sub-microscopiche conservate + `18` vuoti tra poligoni |

**Clausole metodologiche congelate sull'Ombrone ISPRA `v. 5.0`:**
- **Congelamento del binario:** il GeoPackage `ispra_flood_ombrone_exclusive_v1.gpkg` (`c031826b...`) è congelato e non sarà riaperto per ulteriori rifiniture geometriche.
- **Distinzione a 4 livelli:** `SOURCE_NESTING` (proprietà ISPRA), `SNAPPED_MEMBERSHIP` (appartenenza post-snap `1 mm`), `EXCLUSIVE_CLASSIFICATION` (regola di precedenza/risoluzione anomalie) e `TOPOLOGICAL_VALIDITY` (`0` overlap; non dimostra `SOURCE_NESTING`).
- **Ring sorgente vs faccia derivata:** i `795` ring sorgenti di `P1` e le `800` facce derivate corrispondenti restano concettualmente distinti; la soglia di match geometrico `0,999` (`min = 0,999882`) e le `2` cavità sub-microscopiche (`4,47e-11 m²`) restano documentate esplicitamente.
- **Identità binaria vs equivalenza geometrica:** l'identità binaria è attestata solo da `sha256 == c031826b...`; l'equivalenza geometrica alla riesecuzione è una verifica metrica distinta (`<= 1,19e-7 m²`).

---

## 6. Trasformazioni e componenti NON ancora validate scientificamente

Nessuna delle seguenti componenti è considerata validata scientificamente al congelamento `8a26ee1`:

1. **Pericolosità idraulica ISPRA `v. 5.0` e PGRA ARPAE (`HAZ_FLUVIAL_IDROGEO`, `HAZ_FLUVIAL_ABD`):** l'integrità topologica dei derivati non dimostra la completezza o la validità idraulica della cartografia rispetto alla pericolosità reale del bacino; le `820` facce `UNMAPPED_NON_SCENARIO_FACE_000` interne al bacino certificano solo assenza di mappatura negli scenari `P3/P2/P1`, **non** assenza di rischio.
2. **Pericolosità da frana PAI 2025 (`HAZ_FLUVIAL_IDROGEO`):** `PAI_PRECEDENCE_V1` è una normalizzazione geometrica di progetto, non una classificazione originaria ISPRA né una validazione di suscettibilità geomorfologica.
3. **Serie idrometeorologiche (`HAZ_METEO_SCIA_ARPA`, `HAZ_HYDRO_ARPA_ISPRA`):** Ombrone in attesa di storia stazioni, spostamenti, cambi strumentali, curve di deflusso e semantica flag `P`; Secchia in attesa dei CSV storici `2004–2025`.
4. **Supporti territoriali ed esposizione (`VULN_CLC_ISPRA_LAND`, `EXP_ISTAT_ASIA`, `EXP_ISTAT_CENSUS_ACCOUNTS`, `EXP_ADE_CATASTO_2025`):** non ancora integrati in crosswalk validati `LAU × Sottobacino` né verificati per sensibilità MAUP (`scale`, `zoning`, `weighting`).
5. **Fonti di clima/siccità, vulnerabilità e perdite storiche (12 fonti non acquisite):** fuori perimetro fino al completamento dei Gate 1.2–1.3 e all'ingresso controllato nelle Fasi 2–4.

---

## 7. Divieto esplicito di modellazione, stima perdite e aggregazione

> [!CAUTION]
> **DIVIETO VINCOLANTE DI GOVERNANCE (`scientific_data_or_model_approved: false`):**
> Finché i Gate 1.2 (validazione idrometeorologica per bacino), Gate 1.3 (consolidamento documentale delle fonti territoriali), Gate 2 (crosswalk multi-variabile con supporto fisico e MAUP) e Gate 3 (validazione indipendente dei singoli driver) non siano formalmente superati e approvati, è **esplicitamente vietato**:
> 1. implementare o eseguire modelli statistici di rischio, stime di frequenza/tempi di ritorno, simulazioni Monte Carlo o copule di dipendenza (`src/water_risk/hazards/`, `dependence/`, `aggregation/`);
> 2. calcolare indicatori di perdita economica o assicurativa (**AAL**, **VaR**, **TVaR**, premi tecnici, curve di danno JRC) (`src/water_risk/vulnerability/`, `losses/`);
> 3. disaggregare l'esposizione aziendale ASIA o convertire stock catastali AdE in valori di mercato o assicurabili (`src/water_risk/exposure/`);
> 4. fondere il mosaico nazionale ISPRA `v. 5.0` con i domini regionali PGRA ARPAE (`RP`, `RSCM`, `RSP`), trattare `RSP P1` mancante come zero o trattare livelli idrometrici come portate senza curva di deflusso documentata;
> 5. promuovere qualsiasi fonte a `dataset_verified: true` o modificare il repository legacy `v1`.

La verifica automatizzata del blocco dei moduli Fase 3–5 resta attiva in `scripts/check_phase0_gates.py` (controllo 8) sia in locale sia in CI remota.
