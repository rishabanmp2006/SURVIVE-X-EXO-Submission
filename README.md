# SURVIVE-X: EXO

### Offline Mission Intelligence & Emergency Assistance System

**Developed by Team SyMbioTe**

![Platform](https://img.shields.io/badge/Platform-Arduino%20UNO%20Q-teal)
![Architecture](https://img.shields.io/badge/Architecture-Offline--First-blue)
![Languages](https://img.shields.io/badge/Languages-Python%20%7C%20C%2B%2B-orange)
![Status](https://img.shields.io/badge/Status-Engineering%20Prototype-green)

## Overview

SURVIVE-X: EXO is a standalone handheld mission assistance
prototype designed for environments where internet access and
continuous communication cannot be guaranteed.

It combines offline intelligence, mission-specific document
retrieval, worldwide geographic navigation, emergency guidance,
resource monitoring, persistent communication and incident
reconstruction in a compact embedded system.

## The Problem

Conventional cloud-based assistants depend on connectivity.
Remote expeditions and isolated mission environments require
local access to information, reliable navigation and coordinated
incident response even when external connectivity is unavailable.

EXO explores an integrated offline-first approach to this problem.

## Core Applications

| Application | Function |
|---|---|
| Knowledge AI | Offline scientific retrieval and local language-model assistance |
| Mission AI | Document-grounded mission-specific question answering |
| AEGIS | Guided emergency response and incident coordination |
| Navigation | Worldwide geographic search, interactive radar and direct bearings |
| ECHO | Persistent message queuing and receiver acknowledgement |
| Resource Guard | Resource monitoring and endurance estimation |
| Black Box | Timestamped incident history and reconstruction |
| ATLAS | Interactive 3D exploration of nine celestial bodies |
| ODYSSEY | Interactive lunar landing training simulation |
| Mission Control | Local dashboard, mission import and training management |

## System Architecture

```mermaid
flowchart TD
    H[Arduino UNO Q] --> UI[Physical Handheld Interface]
    H --> AI[Offline Intelligence]
    H --> NAV[Navigation Engine]
    H --> SYS[Mission Systems]
    H --> GPU[Native Graphics Engine]

    AI --> KA[Knowledge AI]
    AI --> MA[Mission AI]
    MA --> VAULT[Mission Documents]

    NAV --> GEO[Worldwide Geographic Database]
    NAV --> POS[Position Integrity Engine]
    NAV --> COMPASS[Digital Compass]

    SYS --> AEGIS
    AEGIS --> RG[Resource Guard]
    AEGIS --> ECHO
    AEGIS --> BB[Black Box]

    GPU --> ATLAS
    GPU --> ODYSSEY

    MC[Mission Control Dashboard] <--> H
```

## Hardware

| Component | Specification |
|---|---|
| Main computing platform | Arduino UNO Q, 4 GB RAM |
| Display | 2.8-inch ILI9341, 320 x 240 |
| Input | Analog joystick and rotary encoder |
| Compass | QMC5883P |
| Positioning | External location feed |
| Graphics | Native EGL / OpenGL ES rendering |
| Connectivity | Local network and USB ADB |

The physical handheld is the primary operator interface.
Mission Control supplements the device with document import,
communication and mission management.

## Worldwide Offline Navigation

The complete deployed geographic dataset contains
**10,869,903 GeoNames records**, supplemented by 3,553 regional
OpenStreetMap records.

Capabilities include:

- Interactive radar with selectable nearby location markers.
- Worldwide geographic name search.
- Location details, distance and bearing.
- Destination selection and turn arrow.
- Persistent waypoints.
- Save Base and Return to Base.
- Position freshness and integrity validation.
- Independent Earth and Space navigation modes.

Navigation provides direct geographic guidance, not turn-by-turn
road routing. Global geographic coverage does not imply global
emergency facility coverage.

## Mission Intelligence

Mission Control allows the operator to import mission packages,
review their contents and activate mission-specific knowledge.

Mission AI retrieves answers from the active mission documents
without retraining the language model. Missing information is
explicitly identified rather than treated as an established fact.

The supplied LUNA-07 mission is a fictional training expedition.

## AEGIS Emergency Assistance

AEGIS stands for Autonomous Emergency Guidance and Incident Support.

```mermaid
flowchart TD
    A[Incident Detected] --> B[Operator Verification]
    B --> C[Mission Procedure]
    C --> D[Checklist Review]
    D --> E[Incident Report]
    E --> F[ECHO Persistent Queue]
    F --> G[Receiver Acknowledgement]
    G --> H[Incident Resolution]
    A --> I[Black Box]
    H --> I
```

AEGIS uses deterministic incident logic and operator confirmation
rather than relying solely on generative AI.

## Measured Performance

| Metric | Recorded Result |
|---|---:|
| Geographic records | 10,869,903 |
| Worldwide first-query latency | 2.97 - 22.30 ms |
| Sourced science retrieval median | 1.96 ms |
| Mission AI lookup median | 3.02 ms |
| Local model generation median | 23.6 seconds |
| Final-release Mac regression | 440 passed, 8 skipped |
| Final-release UNO Q tests | 35 passed |
| Interactive Radar Mac tests | 46 passed |
| Interactive Radar UNO Q tests | 13 passed |

These measurements were recorded during project development.
Retrieval timings exclude screen refresh and operator input.
Fast science responses retrieve authored, sourced local notes;
they are not full language-model generation timings.

## Repository Structure

    exo_render/       Native graphics renderer
    unoq_sketch/      Microcontroller firmware source
    mission_control/  Local browser dashboard
    deploy/           Deployment tooling
    data/             Local runtime assets
    tools/            Utilities and asset generation
    tests/            Regression tests
    docs/             Technical documentation
    demo/             Signed LUNA-07 training mission

## Setup

The repository contains the application source and selected
runtime assets.

Large geographic databases, generated indexes and model weights
must be supplied separately.

See:

- [Asset requirements](ASSETS.md)
- [Existing setup documentation](docs/ORIGINAL_SETUP.md)
- [Verified AI answers](docs/VERIFIED_AI_ANSWERS.md)
- [Training mission](demo/LUNA-07.md)
- [Signed mission package](demo/LUNA-07.json)

The existing setup documentation may describe earlier development
stages and should be interpreted alongside the current source.

## Limitations

- EXO is an engineering prototype, not flight-certified equipment.
- Planetary positioning and training resource values are simulated
  or manually supplied.
- Local generative AI can produce slow or inaccurate responses.
- External positioning and communication require suitable inputs
  and physical transport.
- Automated test results do not replace physical acceptance testing.
- The training package uses project-local signature verification.

## Data Attribution

- GeoNames geographic data — CC BY 4.0.
- OpenStreetMap contributor data — ODbL.
- NASA scientific reference material and planetary data,
  subject to the original source-specific terms.

See ASSETS.md for additional information.

## Team SyMbioTe

Department of Mechatronics Engineering
The Oxford College of Engineering, Bengaluru

---

**SURVIVE-X: EXO — Offline intelligence. Mission awareness.
Resilient assistance.**
