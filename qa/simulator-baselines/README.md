# Simulator regression baselines

Earlier simulator modules kept only so that `test_simulator.cjs` and
`test_simulator_measurements.cjs` can check that the current engine
(`static/simulator-engine-v6.js`) still reproduces their results:

- `simulator-engine-v2.js`, `simulator-engine-v4.js`: previous estimators.
- `simulator-catalog-v3.js`, `simulator-catalog-v4.js`: previous catalogues
  (`simulator-engine-v4.js` loads `simulator-catalog-v4.js` from this folder).
- `simulator-measurements-v7.js`, `simulator-kchat-reference-v7.json`: the V7
  measured-reference contract and raw server measurements, kept for
  reproducibility of the [measurement audit](../../docs/SIMULATOR-PERF-AUDIT-20261201.md).

The live page (`static/simulator.html`) does not load any of these files, and
`deploy/prepare.py` does not copy `qa/` into a deployment.
