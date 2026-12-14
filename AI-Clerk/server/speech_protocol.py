"""Reserve a JSON-only output channel before any native library is loaded."""
import os
import sys


def reserve_protocol_stdout():
    # Python redirect_stdout alone does not redirect C/C++ printf/std::cout.
    # This is process-wide, and only called by dedicated worker entry points.
    sys.stdout.flush()
    output = os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8', buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    return output
