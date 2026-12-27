# Browser modules

`../app.js` is the native ES-module entry point. No bundler or build step is required.

- `core.js`: shared state, DOM/format helpers, destination selection, thumb placement and `squish` motion
- `data.js`: compact records and lazy detail loading
- `price-contract.js`: pure comparison arithmetic, price basis and observation age
- `pricing.js`: offering arithmetic and amenity predicates
- `query.js`: natural-language search parsing
- `filters.js`: filter controls, ranking and search dispatch
- `list.js`: result cards and source price labels
- `evidence.js`: price and source disclosures
- `drawer.js`: details and animation
- `compare.js`: explicit comparison basis, billing periods and price dates
- `map.js`, `map-style.js`, `map-layout.js`: map lifecycle, background map colors, pins and collision layout
- `room-plan.js`: room arrangements and individual budgets
- `refresh.js`, `events.js`, `main.js`: refresh, event bindings (including the bottom-sheet spring) and startup
- `glint.js`: pointer-following highlight position for glass controls

Dependencies are explicit imports. Some existing UI callbacks form cycles; module top-level code must not invoke another module's state before initialization. Pure price rules live in `price-contract.js` and have no UI dependencies. Functions stay module-scoped.

Verification: `node tools/test_loading.cjs`, `node tools/test_map_layout.cjs`, `node tools/test_price_contract.cjs`, plus a local browser smoke test. Use a static server or `python3 server.py`, not a file URL.
