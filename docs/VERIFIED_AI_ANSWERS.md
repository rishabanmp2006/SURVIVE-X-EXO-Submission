# UNO Q · Offline answer evidence

The five selections favor clear mechanisms, compact length and identifiable sources. The first three are in Quick questions. Timings cover the synchronous offline answer and conversation write. First and complete response coincide. No screen refresh or typing time is included. These results use local topic matching on authored science notes. They are not model-generated prose.

## Five picks 

**Why is lunar dust dangerous?** · 2.21 ms

> Sharp grains cling to equipment and abrade seals. Dust carried into a cabin can irritate eyes and airways.

Source — [NASA / Lunar dust](https://www.nasa.gov/wp-content/uploads/2023/03/lunar-dust-technical-brief-ochmo.pdf)

**Why are lunar nights so cold?** · 1.95 ms

> Most lunar sites spend about two Earth weeks in darkness. The ground radiates heat into space and almost no atmosphere redistributes warmth.

Source — [NASA / Moon facts](https://science.nasa.gov/moon/facts/)

**Why is Shackleton crater important?** · 1.75 ms

> Near the lunar south pole, Shackleton has a permanently shadowed interior that could preserve ice. Some rim peaks receive long periods of sunlight.

Source — [NASA / Shackleton](https://science.nasa.gov/resource/shackleton-craters-illuminated-rim-shadowed-interior/)

**What is the purpose of a spacesuit?** · 1.72 ms

> A spacesuit maintains pressure and supplies oxygen. Its life support system also removes carbon dioxide and helps control body temperature.

Source — [NASA / Spacesuits](https://www.nasa.gov/reference/11-0-spacesuits-vol-2/)

**Why do astronauts experience microgravity?** · 1.73 ms

> Gravity still acts in orbit. Astronauts and their spacecraft fall together around Earth, so the floor barely pushes on them and they appear weightless.

Source — [NASA Glenn / Microgravity](https://www.nasa.gov/centers-and-facilities/glenn/what-is-microgravity/)

## Additional checks 

**Why does the Moon have so many craters?** · 2.73 ms

> Asteroids and comets leave impact scars. With almost no atmosphere or flowing water, the Moon lacks the weathering that erases many craters on Earth.

Source — [NASA / Moon facts](https://science.nasa.gov/moon/facts/)

**Why is communication with Mars delayed?** · 1.96 ms

> Radio travels at light speed. As Earth and Mars orbit the Sun, their separation changes, so even a one-way message takes several minutes to over 20 minutes.

Source — [NASA / Mars communications](https://www.nasa.gov/wp-content/uploads/2024/02/10-2024-architecture-workshop-white-paper-mars-challenges.pdf)

**Why is liquid water difficult to maintain on the lunar surface?** · 1.96 ms

> Surface pressure is too low for stable exposed liquid water. It can boil away or freeze. Ice may persist in very cold, permanently shaded areas.

Source — [NASA / Moon facts](https://science.nasa.gov/moon/facts/)

**What causes communication blackouts?** · 2.07 ms

> A body blocking the radio path can interrupt contact. During Mars solar conjunction, charged gas around the Sun can also corrupt radio signals.

Source — [NASA / Solar conjunction](https://www.nasa.gov/solar-system/whats-mars-solar-conjunction-and-why-does-it-matter/)

**How do solar storms affect spacecraft?** · 1.82 ms

> Energetic particles can upset electronics and degrade solar cells. Storms can also heat Earth's upper atmosphere, increasing drag on low satellites.

Source — [NASA / Space weather](https://science.nasa.gov/sun/solar-storms-and-flares/)

**Why does the same side of the Moon face Earth?** · 1.69 ms

> The Moon rotates once per orbit around Earth. This synchronization keeps roughly the same hemisphere facing us.

Source — [NASA / Moon facts](https://science.nasa.gov/moon/facts/)

**Why do astronauts float in orbit?** · 1.98 ms

> Gravity still acts in orbit. Astronauts and their spacecraft fall together around Earth, so the floor barely pushes on them and they appear weightless.

Source — [NASA Glenn / Microgravity](https://www.nasa.gov/centers-and-facilities/glenn/what-is-microgravity/)

## Signed mission 

**What is our current mission?** · 5.02 ms

> Training / LUNA-07 / SHACKLETON EXPEDITION

Source — LUNA-07

**Who is the mission commander?** · 3.97 ms

> Training / Mission commander: Orion

Source — FIELD-07 / Field assignments

**What is our base station?** · 3.06 ms

> Training / Base station: HAB-07

Source — FIELD-07 / Field assignments

**What is our rover designation?** · 2.97 ms

> Training / Rover designation: EXR-02

Source — FIELD-07 / Field assignments

**How many crew members are involved?** · 2.94 ms

> Training / Crew size: 2 members

Source — FIELD-07 / Field assignments

**How many geological samples must we collect?** · 3.3 ms

> Training / Geological sample target: 3

Source — FIELD-07 / Field assignments

**How long is the expedition?** · 3.43 ms

> Training / Expedition duration: 90 minutes

Source — FIELD-07 / Field assignments

**What is the oxygen warning threshold?** · 3.1 ms

> Training / Oxygen warning threshold: 40 units

Source — FIELD-07 / Simulated allocations

**What is the rover battery critical threshold?** · 2.96 ms

> Training / Rover battery critical threshold: 15%

Source — FIELD-07 / Simulated allocations

**How often must we check in?** · 2.82 ms

> Training / Communication check-in interval: 10 minutes

Source — FIELD-07 / Field assignments

**What is the communication blackout procedure?** · 1.32 ms

> Training / Communication Blackout Exercise
> 1. Confirm communication status.
> 2. Record incident time.
> 3. Review the latest reliable position and resource readings.
> 4. Identify unavailable information.
> 5. Review the incident report.
> 6. Approve report queuing.
> 7. Confirm receiver acknowledgement after connectivity returns.

Source — L07-COMM-01

**What is the maximum operating temperature of EXR-02?** · 2.88 ms

> Training / Not specified in the active mission documents. No supporting information found.

Source — LUNA-07

## Independent local model trial

LFM2.5-1.2B-Instruct-Q4_K_M.gguf via llama.cpp and the existing shared worker. Balanced mode, 64-token generation budget, one evidence note per question. This deliberately forced generation even for matched notes. The last two probes extend the requested set. Output below includes the worker's actual citation artifacts. Treat it as evaluation data only.

**Why does the Moon have so many craters?** · first token 24.005 s · total 36.41 s

> The Moon has a higher number of craters because it lacks an atmosphere and liquid water to erase them, preserving impact scars longer than on Earth. This is supported by evidence from NASA's observations. [doc_id]

Main mechanism present. Overstates atmospheric absence and includes a placeholder.

**Why is lunar dust dangerous?** · first token 8.812 s · total 19.30 s

> Lunar dust clings to surfaces and can damage seals, while being harmful if inhaled. This highlights the need for protective measures in space missions. [NASA | 2023]

Useful but adds unsupported citation year.

**Why is communication with Mars delayed?** · first token 10.594 s · total 25.75 s

> Communication with Mars is delayed because radio signals travel at light speed, causing delays of several minutes or more depending on position. This limitation is due to the vast distances involved. [NASA | ] Radio travels at light speed.

Explains delay. Repeats the evidence after a malformed citation.

**Why are lunar nights so cold?** · first token 9.467 s · total 19.49 s

> The ground radiates heat into space with little atmospheric insulation, leading to prolonged darkness and extreme cold. This is supported by evidence from NASA's findings on lunar sites [NASA |].

Causality problem. Darkness causes cooling.

**What is the purpose of a spacesuit?** · first token 9.181 s · total 17.73 s

> The spacesuit maintains pressure, supplies oxygen, and manages temperature while removing carbon dioxide. This information is based on the provided evidence. [NASA | ]

Correct core functions. Redundant ending.

**Why is Shackleton crater important?** · first token 10.045 s · total 21.32 s

> Shackleton crater is significant because it may harbor permanently shadowed areas capable of preserving ice, as noted near the lunar south pole. This could support future exploration and resource utilization. [NASA | ]

Cautious on ice. Shadow is established.

**Why is liquid water difficult to maintain on the lunar surface?** · first token 10.646 s · total 23.92 s

> The surface pressure is too low to keep liquid water stable, as it would either evaporate or freeze. This limitation affects any potential presence of water in such environments. [NASA | ] Surface pressure is too low for stable exposed liquid water.

Core answer useful. Repeats and truncates.

**What causes communication blackouts?** · first token 9.273 s · total 20.01 s

> Communication blackouts are often caused by physical obstructions or interference from charged particles during solar events. [NASA |] This highlights the challenges of maintaining reliable space communications. [doc_id]

Broadly plausible, generic and citation artifacts.

**Why do astronauts experience microgravity?** · first token 10.364 s · total 28.16 s

> Astronauts experience microgravity because gravity is weak in orbit, allowing them to float freely. This observation aligns with evidence from NASA's research. [NASA | ] Gravity still acts in orbit. Astronauts and their spacecraft fall together around Earth, so the floor barely pushes on them and they appear
> [INCOMPLETE: token limit. Partial answer retained; choose Continue.]

Incorrect. Orbital free fall explains weightlessness.

**How do solar storms affect spacecraft?** · first token 9.513 s · total 27.13 s

> Solar storms can disrupt electronics and damage solar panels by emitting energetic particles that interfere with systems, while increased atmospheric heating raises drag for low-orbiting satellites. This highlights the need to monitor space weather to protect missions. [NASA | ] Energetic particles can upset electronics and degrade solar cells. Storms can also heat
> [INCOMPLETE: token limit. Partial answer retained; choose Continue.]

Core effects plausible, verbose.

**Why does the same side of the Moon face Earth?** · first token 9.173 s · total 23.31 s

> The Moon's rotation is synchronized with its orbit, keeping one hemisphere always facing Earth. This phenomenon is supported by observations of lunar motion. [NASA | NASA]
> Limitation: The explanation relies on general orbital mechanics; specific details may vary in scientific sources.

Main mechanism present, unnecessary caveat.

**Why do astronauts float in orbit?** · first token 10.139 s · total 27.65 s

> Astronauts float in orbit because gravity is balanced by their horizontal velocity, creating weightlessness. This explanation aligns with the evidence provided. [NASA | ] Gravity still acts in orbit. Astronauts and their spacecraft fall together around Earth, so the floor barely pushes on them and they appear weightless.
> [INCOMPLETE: token limit. Partial answer retained; choose Continue.]

Incorrect explanation of orbital dynamics.

