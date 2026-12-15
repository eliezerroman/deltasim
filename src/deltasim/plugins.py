# SPDX-License-Identifier: GPL-2.0-or-later
"""Name-based plugin registries.

A plugin is a class registered under the name used in YAML configs::

    from deltasim.agents import Agent, registry

    @registry.register("my-agent")
    class MyAgent(Agent): ...

Code that lives outside this repository does not need to be registered: a
config may name it with an import path, ``"my_package.agents:MyAgent"``. The
module is looked up in the installed packages, then in the working directory
(``my_agents/late_switch.py`` next to ``configs/``, as in the how-to).
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Generic, TypeVar, cast

T = TypeVar("T")


class PluginError(LookupError):
    """Raised when a plugin name cannot be resolved."""


class Registry(Generic[T]):
    """A mapping from plugin names to classes of one kind (agent, degradation)."""

    def __init__(self, kind: str, base: type) -> None:
        self.kind = kind
        self.base = base
        self._classes: dict[str, type[T]] = {}

    def register(self, name: str) -> Callable[[type[T]], type[T]]:
        """Class decorator that registers ``cls`` under ``name``."""

        def decorator(cls: type[T]) -> type[T]:
            if name in self._classes and self._classes[name] is not cls:
                raise PluginError(f"{self.kind} '{name}' is already registered")
            self._classes[name] = cls
            return cls

        return decorator

    def get(self, name: str) -> type[T]:
        """Return the class for ``name`` or for an import path ``module:Class``."""
        if ":" in name:
            return self._import(name)
        try:
            return self._classes[name]
        except KeyError:
            known = ", ".join(sorted(self._classes)) or "none"
            raise PluginError(
                f"unknown {self.kind} '{name}'. Registered {self.kind}s: {known}. "
                "Code outside DeltaSim can be named as 'module.path:ClassName'."
            ) from None

    def names(self) -> list[str]:
        return sorted(self._classes)

    def _import(self, path: str) -> type[T]:
        module_name, _, class_name = path.partition(":")
        cwd = str(Path.cwd())
        if cwd not in sys.path:
            sys.path.append(cwd)  # last: an installed package of the same name wins
        try:
            obj = getattr(importlib.import_module(module_name), class_name)
        except (ImportError, AttributeError) as exc:
            raise PluginError(f"cannot import {self.kind} '{path}': {exc}") from exc
        if not (isinstance(obj, type) and issubclass(obj, self.base)):
            raise PluginError(f"'{path}' is not a subclass of {self.base.__name__}")
        return cast("type[T]", obj)
