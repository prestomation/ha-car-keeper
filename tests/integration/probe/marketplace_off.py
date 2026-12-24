"""Add a disabled Marketplace entry to the config directory: the experiment.

    python marketplace_off.py <config dir>

Home Assistant adds the entry by itself when there is none. A disabled entry is how a
user turns Marketplace off.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

path = Path(sys.argv[1]) / ".storage" / "core.config_entries"
document = json.loads(path.read_text())
like = document["data"]["entries"][0]
document["data"]["entries"].append(
    {
        **like,
        "entry_id": "marketplacedisabledintests0001",
        "domain": "marketplace",
        "title": "Marketplace",
        "data": {},
        "options": {},
        "unique_id": None,
        "source": "system",
        "disabled_by": "user",
    }
)
path.write_text(json.dumps(document, indent=2) + "\n")
