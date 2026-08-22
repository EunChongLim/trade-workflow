"""두 런의 스펙 차이 — ``spec_fingerprint``(run_history.py)와 같은 필드를 본다.

비교 항목: 노드 ``id·type·params·disabled``, 엣지 ``source·target·target_port``.
프론트 ``spec-diff.ts``는 아직 엣지를 ``source·target``만 보고 ``target_port``는
보지 않는다 — 역할 포트만 바뀐 재배선(발굴↔청산 재배선처럼 전략이 달라지는
변화)이 AI 쪽 diff에는 잡히고 화면 diff에는 안 잡히는 간극이 지금 존재한다.
프론트가 따라잡을 때까지는 이 간극을 감수한다 — 더 넓게 보는 쪽이 안전하다
(``spec_fingerprint``의 근거와 동일: 포트만 다른데 같은 실험으로 셀 수 없다).
"""

from __future__ import annotations

from typing import Any


def _by_id(nodes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(n.get("id")): n for n in nodes}


def _edge_key(e: dict[str, Any]) -> dict[str, str]:
    return {
        "source": str(e.get("source")),
        "target": str(e.get("target")),
        "target_port": str(e.get("target_port") or ""),
    }


def diff_specs(
    a_nodes: list[dict[str, Any]],
    a_edges: list[dict[str, Any]],
    b_nodes: list[dict[str, Any]],
    b_edges: list[dict[str, Any]],
) -> dict[str, Any]:
    """a→b 차이. 키: added · removed · changed · edges_added · edges_removed."""
    a_map, b_map = _by_id(a_nodes), _by_id(b_nodes)
    added = [
        {"node_id": nid, "type": str(b_map[nid].get("type"))}
        for nid in b_map.keys() - a_map.keys()
    ]
    removed = [
        {"node_id": nid, "type": str(a_map[nid].get("type"))}
        for nid in a_map.keys() - b_map.keys()
    ]
    changed: list[dict[str, Any]] = []
    for nid in sorted(a_map.keys() & b_map.keys()):
        pa = a_map[nid].get("params") or {}
        pb = b_map[nid].get("params") or {}
        for key in sorted(set(pa) | set(pb)):
            if pa.get(key) != pb.get(key):
                changed.append(
                    {"node_id": nid, "param": key, "a": pa.get(key), "b": pb.get(key)}
                )
        if bool(a_map[nid].get("disabled")) != bool(b_map[nid].get("disabled")):
            changed.append({
                "node_id": nid, "param": "disabled",
                "a": bool(a_map[nid].get("disabled")),
                "b": bool(b_map[nid].get("disabled")),
            })
    ae = [_edge_key(e) for e in a_edges]
    be = [_edge_key(e) for e in b_edges]
    return {
        "added": sorted(added, key=lambda d: d["node_id"]),
        "removed": sorted(removed, key=lambda d: d["node_id"]),
        "changed": changed,
        "edges_added": [e for e in be if e not in ae],
        "edges_removed": [e for e in ae if e not in be],
    }
