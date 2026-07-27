# Vanilla Scripts.pbo Extraction

## Overview

The DayZ `Scripts.pbo` contains the base game classes that Enforce script inherits from. To resolve inheritance and override chains fully, this rapified binary must be extracted into readable `.c` files.

## Source Location

The vanilla `Scripts.pbo` is found in two possible DayZ installations:

1. **DayZ Client** (Steam App 221100):
   - Path: `<Steam>/steamapps/common/DayZ/dta/scripts.pbo`

2. **DayZ Server** (Steam App 223350):
   - Path: `<Steam>/steamapps/common/DayZServer/dta/scripts.pbo`

Either source is valid; obtain via `steamcmd`:

```bash
steamcmd +app_update 221100 validate +quit      # Client
# or
steamcmd +app_update 223350 validate +quit      # Server
```

> **Gotcha:** the server app (223350) is **not** anonymous — `steamcmd +login anonymous`
> returns `Failed to install app '223350' (No subscription)`; it needs a Steam account
> that owns DayZ. The client (221100) is a multi-GB full download.
>
> **Fastest path if you already run/host a DayZ server:** `dta/scripts.pbo` is already
> in the server install. Pull it **read-only over the host's SFTP** (managed hosts like
> GTX/Nitrado expose the game files) — it's a single ~13 MB file — and skip `steamcmd`
> entirely. No Steam auth, no full install.

## Extraction Tool

Mikero's DePboTools is used to extract the rapified `.pbo` files into human-readable `.c` format. The tool is available at:

```
/home/tz/Mikero/DePboTools
```

The relevant binaries are:

- `DePbo` — depboifies (decompresses) .pbo files
- `ExtractPbo` — extracts .pbo archive contents

**Prefer the linux-native build (no wine).** Mikero ships a linux depbo-tools tarball
(`bin/extractpbo`, `bin/derap`, … — set `LD_LIBRARY_PATH` to its `lib/`). It's faster
and more deterministic than the Windows `.exe`s under wine. Enforce `.c` script files
are stored as **plain text** in the PBO, so a straight `extractpbo scripts.pbo <dest>`
yields readable source directly — no de-rapify needed for scripts. (Only `config.bin`
is rapified; run `derap config.bin config.cpp` if you also want the addon's config,
though enforce-cpg discovers scripts by `rglob("*.c")` and does not require it.)

## Extraction Procedure

1. **Locate and validate the source:**
   ```bash
   ls -l /path/to/dta/scripts.pbo
   ```

2. **Create extraction directory:**
   ```bash
   mkdir -p /home/tz/vanilla_scripts
   ```

3. **Extract with DePboTools:**
   ```bash
   cd /home/tz/Mikero/DePboTools
   ./DePbo /path/to/dta/scripts.pbo /home/tz/vanilla_scripts/
   ```

   This will produce a directory structure like:
   ```
   /home/tz/vanilla_scripts/
   ├── scripts/
   │   ├── PlayerBase.c
   │   ├── ItemBase.c
   │   ├── ... (many more .c files)
   └── config.cpp
   ```

## Configuration

Once extracted, enable vanilla scripts in `enforce-cpg.toml` by adding a `[[sources]]` entry:

```toml
[[sources]]
kind = "core"
path = "/home/tz/vanilla_scripts"
```

No code changes are required; the configuration is the sole integration point.

## Current Status

**Proven in practice (2026-07-24).** Vanilla `scripts.pbo` (~13 MB) was pulled read-only
over a running DayZ server's SFTP (no `steamcmd`, no Steam auth), extracted with the
linux depbo-tools (no wine) into 2810 `.c` across `1_Core`…`5_Mission`, and added as the
first `kind="core"` source. With it in place, `resolve_method` walks an override all the
way to the engine base — e.g. `PlayerBase.EEKilled` resolves `[vanilla ManBase/PlayerBase]
→ [mod override]`, super-chain intact.

To verify a fresh extraction:

```bash
ENFORCE_CPG_VANILLA=/path/to/vanilla_scripts uv run pytest tests/test_vanilla_present.py -v
```

The test verifies that vanilla `PlayerBase` and other core classes are accessible.
