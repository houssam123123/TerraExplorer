"""Host C++ mock, not an AVR compilation. Needs g++ or CXX on PATH."""
import os
import subprocess
import tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as tmp:
    for enabled in (0, 1):
        executable = Path(tmp)/f"firmware{enabled}"
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++11", "-Wall", "-Wextra",
                        f"-DENABLE_DHT11={enabled}", "-I", str(HERE/"firmware_stubs"),
                        str(HERE/"firmware_test.cpp"), "-o", str(executable)], check=True)
        subprocess.run([str(executable)], check=True)
