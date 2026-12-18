"""Devklean BT: the Bittensor ecosystem pack.

Finds what the Bittensor toolchain leaves on a developer's machine (SDK and
btcli caches, debug logs, saved dashboards, miner/validator data, Hugging Face
model downloads, subtensor build output) and cleans only the regenerable parts.
Wallet keys and configuration are never selected, and
:class:`~devklean.ecosystems.bittensor.guard.BittensorSafetyValidator` refuses
them at deletion time as a second, independent check.

Entry point: ``devklean-bt`` (or ``python -m devklean.ecosystems.bittensor``).
"""

from __future__ import annotations

from devklean.ecosystems.bittensor.detect import OPT_IN_GROUPS, discover, select_for_clean
from devklean.ecosystems.bittensor.guard import BittensorSafetyValidator
from devklean.ecosystems.bittensor.locations import Locations, resolve

__all__ = [
    "OPT_IN_GROUPS",
    "BittensorSafetyValidator",
    "Locations",
    "discover",
    "resolve",
    "select_for_clean",
]
