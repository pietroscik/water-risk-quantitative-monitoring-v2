# `data/synthetic/` — Riservata esclusivamente ai test automatici

Questa directory contiene **solo piccole fixture sintetiche** utilizzate da `tests/` per verificare schemi, trasformazioni, contratti e riproducibilità.

**DIVIETO ASSOLUTO:** nessun modulo della pipeline empirica (`acquisition`, `ingestion`, `geography`, `exposure`, `hazards`, `vulnerability`, `losses`, `dependence`, `aggregation`, `reporting`) può leggere o importare file da questa directory. Il rispetto del vincolo è imposto a runtime da `water_risk.contracts.assert_empirical_path()`.
