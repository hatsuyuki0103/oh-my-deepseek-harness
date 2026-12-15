# character-modeling test fixtures

## `other_face.jpg`

- Purpose: **negative identity fixture only** — a different person's stock portrait used to prove the gate rejects a swapped anchor.
- Source: Pexels, photo **40755637**, “Smiling Woman Posing in Black Shirt” by **Joni Musi**.
- Page: https://www.pexels.com/photo/smiling-woman-posing-in-black-shirt-40755637/
- Direct asset used for download: `https://images.pexels.com/photos/40755637/pexels-photo-40755637.jpeg?auto=compress&cs=tinysrgb&w=640`
- License: [Pexels License](https://www.pexels.com/license/) — free to use; do not imply endorsement by the pictured person. Used here only as a technical negative test; not part of any claimed character.
- Downloaded: 2026-12-15; size 35,032 bytes; sha256 `e7335d1066f8edd0d8619fba83ea309f666a26356cc463e57c228f7dd9f4eabb`.

## `gate-metrics.sample.json`

- Frozen producer output from the Phase 0 spike (`face_gate.py` on the prototype work dir), used as a round-trip contract fixture for Node `applyGate`. It is machine metrics only; the person's image is the user-supplied reference (`examples/character-modeling/qingdai/refs/reference.png`).
