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

## Extraction Tool

Mikero's DePboTools is used to extract the rapified `.pbo` files into human-readable `.c` format. The tool is available at:

```
/home/tz/Mikero/DePboTools
```

The relevant binaries are:

- `DePbo` — depboifies (decompresses) .pbo files
- `ExtractPbo` — extracts .pbo archive contents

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

**Vanilla extraction is currently DEFERRED** because the DayZ installation is not available in this environment. Once obtained through `steamcmd` and extracted as above, set the environment variable and re-run the presence test:

```bash
ENFORCE_CPG_VANILLA=/home/tz/vanilla_scripts uv run pytest tests/test_vanilla_present.py -v
```

The test verifies that vanilla `PlayerBase` and other core classes are accessible.
