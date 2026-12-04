"""Publish cut: how many ranked comments to show for a diff."""


def publish_cut(diff_lines: int) -> int:
    if diff_lines < 0:
        raise ValueError("diff_lines must be >= 0")
    return 8 + diff_lines // 250
