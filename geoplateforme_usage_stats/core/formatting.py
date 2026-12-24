"""French number formatting for the dashboard."""
from __future__ import annotations

from typing import Optional

NBSP = "\u00a0"


def fr_int(value) -> str:
    return f"{int(round(value)):,}".replace(",", NBSP)


def fr_compact(value) -> str:
    """Headline figure: exact below one million."""
    for limit, suffix in ((1_000_000_000, "Md"), (1_000_000, "M")):
        if value >= limit:
            return f"{value / limit:.2f}".replace(".", ",") + NBSP + suffix
    return fr_int(value)


def fr_bytes(value) -> str:
    size = float(value or 0)
    for unit in ("o", "Ko", "Mo", "Go"):
        if size < 1024.0:
            return (f"{size:.0f}" if unit == "o" else f"{size:.1f}".replace(".", ",")) + NBSP + unit
        size /= 1024.0
    return f"{size:.1f}".replace(".", ",") + NBSP + "To"


def fr_change(current, previous) -> Optional[str]:
    if not previous:
        return None
    change = 100.0 * (current - previous) / previous
    sign = "+" if change >= 0.5 else ("−" if change <= -0.5 else "")
    return f"{sign}{abs(change):.0f}{NBSP}%"
