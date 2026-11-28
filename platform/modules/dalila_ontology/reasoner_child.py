"""Child process: load an N-Triples file and run HermiT; prints {"consistent": bool} or nothing."""
from __future__ import annotations

import json
import sys


def main(argv: list[str]) -> int:
    try:
        import owlready2
        from owlready2 import OwlReadyInconsistentOntologyError

        path, memory_mb = argv[0], int(argv[1])
        world = owlready2.World()
        world.get_ontology(f"file://{path}").load(format="ntriples")
        owlready2.reasoning.JAVA_MEMORY = memory_mb
        try:
            owlready2.sync_reasoner_hermit(world, infer_property_values=False, debug=0)
        except OwlReadyInconsistentOntologyError:
            consistent = False
        else:
            consistent = True
    except Exception:
        return 3
    print(json.dumps({"consistent": consistent}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
