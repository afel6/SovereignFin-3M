"""Shared stand-ins for the knowledge-graph evaluation tests (not collected)."""

from atlas_kv.kg2kv import is_held_out

CANDIDATES = ["Acme", "Umbrella", "Wayne", "Globex", "Initech", "Hooli", "Stark", "Wonka"]
HELD = next(name for name in CANDIDATES if is_held_out(name))
KEPT = next(name for name in CANDIDATES if not is_held_out(name))
