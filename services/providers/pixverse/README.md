# PixVerse

Independent workspace package. Operator-supplied routes live in packaged
`src/endpoints.json` and are loaded through the shared typed endpoint registry.
The separate `manifest.json` declares no models yet. No live adapter, login,
tokens or vendor calls are enabled. See [vendor contract](vendor-contract.md).
Activation requires authorized API verification and the mock provider gate.
