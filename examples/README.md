# Examples

- **`ocenv.toml`** - a complete, commented configuration showing all three section types
  (`layers`, `identities`, `profiles`), inline and file-referenced layers, a custom
  identity root, and profiles with extra env and a working directory.
- **`providers.json`** - an example external provider layer, the kind of file a
  `company-providers` layer references via `file = "..."`.

## Try it without touching your real config

Point ocenv at these files directly with `--config` and preview the composed result -
nothing is launched:

```sh
uv run ocenv --config examples/ocenv.toml --profile personal show
uv run ocenv --config examples/ocenv.toml list
```

To make the `company-providers` layer resolve, edit the `file = "..."` path in
`ocenv.toml` to point at `examples/providers.json` (use an absolute or `~`-rooted path),
then:

```sh
uv run ocenv --config examples/ocenv.toml --profile work show
```
