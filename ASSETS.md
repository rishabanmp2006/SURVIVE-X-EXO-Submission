# External Runtime Assets

Large generated databases and AI model weights are distributed
separately from the Git source repository.

## Worldwide Geographic Database

Filename: places_world.db

Original deployed dataset:
- 10,869,903 geographic records
- 2,957,709,312 bytes
- Snapshot: 2026-11-21

SHA-256:
cfcea258c4d94673f566b8721b4f8533e46297e677adb131f659d65a80286404

Source:
https://www.geonames.org/export/

The exact SQLite database is a generated project asset.
The raw GeoNames download is not a byte-identical replacement.

Place the verified database in the application root.

## Geographic Cell Index

Filename: places_world.grid

Original size: 154,759,168 bytes.

Generation tooling:
tools/world_grid.py

Inspect the tool for its required arguments before rebuilding.
The index must correspond to the installed worldwide database.

## Regional Geographic Database

Filename: places_bengaluru.db

Contains 3,553 regional OpenStreetMap records.

Attribution:
https://www.openstreetmap.org/copyright

## Local Language Model

Model:
LFM2.5-1.2B-Instruct-Q4_K_M.gguf

The original model weights are not included.

Inference runtime: llama.cpp

Use the existing application configuration and setup
documentation to determine the required installation paths.

## Training Mission

The demo directory contains the fictional LUNA-07 mission.

training.pem is the public verification key.
The private signing key is intentionally excluded.

Do not modify the signed JSON package.

## Storage

Allow sufficient space for geographic assets, model weights,
runtime dependencies and installation backups.

The application requires its external runtime assets for
complete reproduction of the deployed hardware configuration.
