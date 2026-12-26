# SPDX-License-Identifier: GPL-2.0-or-later
"""Base types of every configuration model.

They live apart from deltasim.config.schema so that the models of the edge
section (deltasim.config.edge) and of the edge package (deltasim.edge) can
use them without importing each other.
"""

from __future__ import annotations

import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

SLUG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
"""A file name under configs/ without .yaml: lowercase letters, digits and hyphens."""
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]*$", max_length=64)]
ParamValue = bool | int | float | str


class StrictModel(BaseModel):
    """Unknown fields are errors, and a validated model never changes."""

    model_config = ConfigDict(extra="forbid", frozen=True)
