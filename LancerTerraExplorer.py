"""Point d'entrée du pilote. Exemple : python LancerTerraExplorer.py --simulate --sim-dht."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "pc"))
    from main import main

    main()
