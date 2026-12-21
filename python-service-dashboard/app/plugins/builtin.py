from __future__ import annotations

from app.core.registry import PluginRegistry
from app.plugins.bch_stratum.plugin import BitcoinCashStratumProxyPlugin


def build_builtin_registry() -> PluginRegistry:
    registry = PluginRegistry()
    registry.register(BitcoinCashStratumProxyPlugin())
    return registry
