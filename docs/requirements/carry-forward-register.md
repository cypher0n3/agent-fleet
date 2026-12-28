# Carry-Forward Register

## Overview

Every existing requirement keeps its id.
"Carry" means the text moves unchanged.
"Amend" means the text must change to agree with the requirement named.
"Review" means an owner question decides it.

## Status

All carried documents are now in this folder, with the Amend and Review rows applied.
The ids that are not carried are R-SETUP-008, R-SETUP-009, R-ROLE-026, R-FLEET-158, R-FLEET-159, R-FLEET-161, and R-ARMADA-011, and their text is in the [moved requirements](moved-requirements.md).
The external skills and private fork documents, with R-EXTSKILL and R-PFORK, are not copied.
R-FLEET-071 stays, with a remedy that names the migration skill, and R-ROLE-010 stays.
The backend capacity requirements moved from the agent fleet document into their own, to keep the document within its length limit, with their ids unchanged.

## Register

Each item names an existing requirement document, its ids, and what happens to them.

- Agent fleet coordination, R-FLEET-001 to R-FLEET-243: Carry, except the items below.
- Agent fleet coordination, R-FLEET-017: Amend for R-FMT-018.
- Agent fleet coordination, R-FLEET-023: Amend: its rules move to R-IMPL-001 through R-IMPL-007.
- Agent fleet coordination, R-FLEET-024: Amend for R-PKG-005.
- Agent fleet coordination, R-FLEET-037, R-FLEET-090: Amend for R-FMT-002 and R-FMT-003.
- Agent fleet coordination, R-FLEET-071: Review: it refuses a legacy file (Q3).
- Agent fleet coordination, R-FLEET-081: Amend for R-FMT-014.
- Agent fleet coordination, R-FLEET-082, R-FLEET-085: Amend for R-OUT-008 and R-OUT-011.
- Agent fleet coordination, R-FLEET-093: Amend for R-OUT-001.
- Agent fleet coordination, R-FLEET-094, R-FLEET-096: Amend for R-COMPAT-005.
- Agent fleet coordination, R-FLEET-121: Amend for R-FMT-008.
- Agent-friendly output, R-FLEET-178 to R-FLEET-183: Carry; amend 178, 181, 182, 183 for R-OUT-004 through R-OUT-006 and R-OUT-011.
- Fleet search, R-FLEET-244 to R-FLEET-249: Carry (R-KEEP-003).
- Command input, R-FLEET-151 to R-FLEET-156: Carry.
- Configuration folder, R-FLEET-157, R-FLEET-160: Carry.
- Configuration folder, R-FLEET-158, R-FLEET-159, R-FLEET-161: Review: they move old paths (Q3).
- Agent notes, R-FLEET-162 to R-FLEET-171: Carry.
- Policy key removal, R-FLEET-177: Carry.
- Relaunch into the configured home, R-FLEET-184 to R-FLEET-187, 214, 215, 226 to 229: Carry (R-KEEP-006).
- Fleet budget, R-FLEET-101 to R-FLEET-117, 188 to 206, 216, 217, 219: Carry; records that live in the event log follow R-FMT-002.
- Agent rename, fleet rename, R-FLEET-210 to R-FLEET-212, R-FLEET-232 to R-FLEET-236: Carry.
- Agent mail, R-MAIL-001 to R-MAIL-010: Carry; amend 005 and 008 for R-FMT-010 through R-FMT-012.
- Fleet roles, R-ROLE-001 to R-ROLE-028: Carry; amend 009 and 020 for R-FMT-018; R-ROLE-010 and R-ROLE-026 are Review (Q3, Q4).
- Armada, R-ARMADA-001 to R-ARMADA-013: Carry; R-ARMADA-011 is Review (Q3).
- Envoy agents, R-ENVOY-001 to R-ENVOY-006: Carry.
- Fleet setup check, R-SETUP-001 to R-SETUP-012: Carry, except R-SETUP-008 and R-SETUP-009, which move to the host skills collection (R-PKG-010).
- Meta repositories, R-META-001 to R-META-017: Carry.
- Peer agents in lanes, R-PEER-001 to R-PEER-018: Carry.
- Task management, R-TODOS-001 to R-TODOS-112: Carry; amend 014, 036 to 041, 057, 084, 110 to 112 for R-STATE-009, R-STATE-010, and R-FMT-022.
- Work log, R-WORKLOG-001 to R-WORKLOG-008: Carry; the stored time form follows R-FMT-014 and R-FMT-015.
- Decision log, no ids of its own: Its specification moves; new ids are needed for what it requires.
- Safe-send, no ids of its own: R-SEND-001 to R-SEND-009, with the rest still to be given ids from the reference.
- YAML subset, schema subset, file repair, tolerant command line, R-FLEET-023, R-FLEET-077 to R-FLEET-097: Carry with their specifications.
- External skills, private forks, shared agent templates, R-EXTSKILL, R-PFORK: Not moved; they stay with the host skills collection.
