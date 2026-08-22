"""두 런의 스펙 차이 — ``spec_fingerprint``(run_history.py)와 같은 필드를 본다.

비교 항목: 노드 ``id·type·params·disabled``, 엣지 ``source·target·target_port``.
프론트 ``spec-diff.ts``도 이제 엣지를 ``source·target·target_port``로 본다 —
역할 포트만 바뀐 재배선(발굴↔청산 재배선처럼 전략이 달라지는 변화)이 AI 쪽
diff와 화면 diff에서 같게 잡힌다(연구실 태스크 8, R3). 두 구현이 갈라지면
사용자와 AI가 "무엇이 달랐나"를 다르게 보는 재현성 사고가 나므로, 필드 하나를
더하거나 뺄 때는 항상 이 두 파일을 같이 고친다.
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
