"""Flag-time lock: tip/head remap must fail; per-snapshot_sha assemble must pass."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import flag_time_lock as F  # noqa: E402


def _items():
    return {
        "prs": [
            {
                "label": "nv-pr20836@1ab88bf",
                "snap_id": "nv-pr20836",
                "snapshot_sha": "1ab88bff9b7b8ee6a2cbaee769c2dd1b2bb4ca3f",
                "kind": "fix",
                "split": "heldout",
                "fix_items": [{"item_id": "a", "tier": "human_runtime"}],
            },
            {
                "label": "nv-pr20836@3036aa5",
                "snap_id": "nv-pr20836",
                "snapshot_sha": "3036aa577d17da6221ecf66e718cd4b9fa45e869",
                "kind": "fix",
                "split": "heldout",
                "fix_items": [{"item_id": "b", "tier": "coderabbit"}],
            },
        ]
    }


def _cand(cid, sha, **extra):
    return {
        "candidate_id": cid,
        "path": "x.py",
        "line": 1,
        "title": "t",
        "body": "b",
        "reviewed_snapshot_sha": sha,
        **extra,
    }


def test_flag_time_ok_distinct_pools():
    items = _items()
    cands = {
        "nv-pr20836@1ab88bf": [
            _cand("1ab88bf-1", "1ab88bff9b7b8ee6a2cbaee769c2dd1b2bb4ca3f")
        ],
        "nv-pr20836@3036aa5": [
            _cand("3036aa5-1", "3036aa577d17da6221ecf66e718cd4b9fa45e869")
        ],
    }
    cov = {
        "candidate_source": "hub_runs",
        "mapping": "flag_time_per_snapshot_sha",
    }
    out = F.assert_flag_time_candidates(items, cands, coverage=cov)
    assert out["ok"] is True


def test_tip_remap_shared_pool_fails():
    items = _items()
    shared = [
        _cand("head-1", "a1bece8578c99fcac5bd34b1f82d83149e821c74", source_snap_head="nv-pr20836")
    ]
    # Same ids remapped onto two flag-time labels (classic bug), even if sha stamped wrong/missing
    cands = {
        "nv-pr20836@1ab88bf": [
            {
                "candidate_id": "head-1",
                "path": "x.py",
                "line": 1,
                "title": "t",
                "body": "b",
                "source_snap_head": "nv-pr20836",
            }
        ],
        "nv-pr20836@3036aa5": [
            {
                "candidate_id": "head-1",
                "path": "x.py",
                "line": 1,
                "title": "t",
                "body": "b",
                "source_snap_head": "nv-pr20836",
            }
        ],
    }
    with pytest.raises(F.FlagTimeLockError) as ei:
        F.assert_flag_time_candidates(items, cands)
    assert "FLAG_TIME_LOCK" in str(ei.value)


def test_coverage_snap_list_head_marker_fails():
    items = _items()
    cands = {
        "nv-pr20836@1ab88bf": [
            _cand("1", "1ab88bff9b7b8ee6a2cbaee769c2dd1b2bb4ca3f")
        ],
    }
    cov = {
        "mapping": "SNAP_LIST-head hub_isolated candidates attached to every pack label of that snap_id",
    }
    with pytest.raises(F.FlagTimeLockError) as ei:
        F.assert_flag_time_candidates(items, cands, coverage=cov)
    assert "SNAP_LIST-head" in str(ei.value) or "tip/head" in str(ei.value)


def test_wrong_reviewed_sha_fails():
    items = _items()
    cands = {
        "nv-pr20836@1ab88bf": [
            _cand("1", "a1bece8578c99fcac5bd34b1f82d83149e821c74")  # tip head, not label sha
        ],
    }
    with pytest.raises(F.FlagTimeLockError):
        F.assert_flag_time_candidates(items, cands)


def test_cli_rejects_tip_pattern(tmp_path):
    items = _items()
    # Mimic phase-c tip assemble: source_snap_head, no reviewed_snapshot_sha, shared across labels
    cands = {
        "nv-pr20836@1ab88bf": [
            {
                "candidate_id": "x",
                "path": "a",
                "line": 1,
                "title": "t",
                "body": "b",
                "source_snap_head": "nv-pr20836",
            }
        ],
        "nv-pr20836@3036aa5": [
            {
                "candidate_id": "x",
                "path": "a",
                "line": 1,
                "title": "t",
                "body": "b",
                "source_snap_head": "nv-pr20836",
            }
        ],
    }
    ip = tmp_path / "items.json"
    cp = tmp_path / "candidates.json"
    covp = tmp_path / "CANDIDATE_COVERAGE.json"
    ip.write_text(json.dumps(items))
    cp.write_text(json.dumps(cands))
    covp.write_text(
        json.dumps(
            {
                "mapping": "SNAP_LIST-head hub_isolated candidates attached to every pack label of that snap_id"
            }
        )
    )
    r = subprocess.run(
        [
            sys.executable,
            "-I",
            str(ROOT / "tools/assert_flag_time.py"),
            "--items",
            str(ip),
            "--candidates",
            str(cp),
            "--coverage",
            str(covp),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode != 0
    assert "FLAG_TIME_LOCK" in (r.stderr + r.stdout)
