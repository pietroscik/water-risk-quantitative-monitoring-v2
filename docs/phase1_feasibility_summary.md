# Fase 1.1–1.2 — Riepilogo di Fattibilità Geografica e Idrometeorologica

- **Stato:** Coppia pilota confermata (`Secchia ITB` + `Ombrone Grossetano ITC`); `Sele ITF` sospeso in stato `pending_institutional_data`.
- **Stato validazione scientifica:** `0 / 22` fonti promosse a `dataset_verified: true`; `scientific_data_or_model_approved: false`.
- **Ambito metodologico:** due sottobacini consentono di verificare la portabilità della pipeline e di eseguire un confronto esplorativo tra due regimi idroclimatici distinti, ma **non** dimostrano una trasferibilità statistica generalizzabile a scala nazionale.

## 1. Decisione sui bacini pilota

| Sottobacino | Distretto WISE | Stato operativo | Gate 1.1 (Geografico) | Gate 1.2 (Idrometeorologico) | Criticità residue |
|---|---|---|---|---|---|
| **Secchia** (`CODBAC 001086`) | `ITB` (Fiume Po) | Confermato con riserva | **PASS** — `2.101,53 km²` (`EPSG:3035`), `2` sottobacini AdBPo, `56` comuni ISTAT 2025 su 3 Regioni (`03`, `08`, `09`) | **IN CORSO** — censiti `23` pluviometri e `20` idrometri RIRER; in attesa di estratti storici CSV **Dext3r** (`2004–2025`) e verifica scale di deflusso | Serie storiche puntuali di precipitazione e portata (Ponte Bacchello, Ponte Alto, Ponte Veggia, Lugo) non ancora acquisite |
| **Ombrone Grossetano a Sasso d'Ombrone** (`TOS01005791`) | `ITC` (Appennino Settentrionale) | Confermato come pilota | **PASS** — `2.687,66 km²` (`EPSG:3035`), `11` sottobacini ufficiali annidati, `43` comuni ISTAT 2025 (`09`, scarto areale `0,0000%`) | **PASS quantitativo (`2004–2025`)** — portata `0,66%` mancanti, gap max `8` gg (`99,95% V`); `10/13` pluviometri ammissibili (`165–813 m`, media mancanti `0,58%`, gap max `58` gg; `3` stazioni scartate per gap `231–523` gg) | Audit documentale aperto su spostamenti stazioni, sostituzioni strumentali e modifiche delle scale di deflusso SIR Toscana (`metadata_changes_documented: false`) |
| **Sele** | `ITF` (Appennino Meridionale) | Sospeso (`pending_institutional_data`) | Incompleto — scaricate solo `Fasce_Fluviali.shp` (`102,87 km²`), manca lo spartiacque completo | Bloccato — API pubblica Campania espone `0` sensori di portata su `730` (`13` soli idrometri) e subordina gli storici a richiesta PEC | Riapribile dopo acquisizione istituzionale via PEC da Regione Campania e AdBAM |

## 2. Manifest SHA-256 versionati (32 file) e distinzione Locale vs. CI

I file raw binari/JSON/ZIP scaricati da fonti ufficiali risiedono localmente in `data/raw/` e sono esclusi da Git (`.gitignore`); in repository vengono versionati esclusivamente i relativi `.manifest.json` (`32` file: `10` in `data/raw/phase1_geometries/`, `5` in `data/raw/phase1_hydrometeo/`, `17` in `data/raw/phase1_itc_ombrone/`).

Il contratto `audit_empirical_data_stage` in `src/water_risk/contracts.py` (invocato da `scripts/check_phase0_gates.py`) distingue esplicitamente:

1. **Verifica locale con file raw presenti (`CONTENT_AND_SHA256_VERIFIED`):** verifica effettiva di ogni digest SHA-256 sui byte su disco (con `--require-raw-files` che fallisce se qualunque file raw è assente).
2. **Verifica strutturale in CI (`METADATA_ONLY_RAW_ABSENT`):** in assenza dei binari raw, verifica sintassi JSON, origine empirica, `source_id` registrato, formato SHA-256, timestamp UTC e assenza di trasformazioni in `data/raw/`, dichiarando esplicitamente che **il contenuto del dataset non è stato verificato in CI**.

## 3. Script riproducibili

- `src/water_risk/acquisition/downloader.py`: download atomico con rifiuto di pagine HTML di errore, blocco di path sintetici e generazione/verifica del manifest SHA-256.
- `scripts/phase1_acquire_geometries.py`: acquisizione e audit geografico ISTAT 2025, AdBPo (Secchia) e AdBAM (Sele).
- `scripts/phase1_acquire_hydrometeo.py`: inventario stazioni/sensori ARPAE (Secchia) e Centro Funzionale Campania (Sele).
- `scripts/phase1_acquire_itc_ombrone.py`: acquisizione completa (`--download-only`) e audit offline geografico + idrometeorologico (`--inspect-only`) per Ombrone Grossetano (`ITC`).
