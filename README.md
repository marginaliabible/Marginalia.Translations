# Marginalia.Translations

Public mono-repo of Bible translation payloads for [Marginalia](https://github.com/grinn/Marginalia), organized by license status and upstream source.

## Layout

```
src/{Source}/           # Importers and license research notes
licensed/               # Freely redistributable translations (aggregate catalog)
  library.json
  translations.json
  {Source}/{id}.json
license-pending/        # Restricted or unresolved licenses (aggregate catalog)
  library.json
  translations.json
  {Source}/{id}.json
```

`licensed/translations.json` and `license-pending/translations.json` are **aggregate** catalogs across every source folder. Marginalia should only consume entries from `licensed/`.

## Sources

### GitBible (getBible v2)

Imports from [api.getbible.net/v2](https://api.getbible.net/v2/translations.json).

```bash
npm run import:getbible
```

Options (via the importer):

- `--marginalia-root=<path>` — path to the Marginalia repo (default: `../Marginalia`)
- `--rebuild-catalogs-only` — rescan payload folders and rewrite aggregate catalogs
- `--rewrite-raw-addresses` — point catalog `address` fields at GitHub raw URLs
- `--apply-overrides` — re-bucket using `src/GitBible/license-overrides.json`

License research for ambiguous getBible modules lives in `src/GitBible/license-overrides.json`.

## License buckets

**Licensed:** Public Domain, Creative Commons (including NC), GPL, GFDL, “Freely distributable”, plus researched overrides when the delivered text is free.

**License-pending:** CrossWire-only / proprietary grants, blank licenses, and anything still unclear after content inspection and research.
