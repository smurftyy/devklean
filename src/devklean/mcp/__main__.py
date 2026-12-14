"""Allow ``python -m devklean.mcp``."""

from __future__ import annotations

import sys

from devklean.mcp.cli import main

sys.exit(main())
