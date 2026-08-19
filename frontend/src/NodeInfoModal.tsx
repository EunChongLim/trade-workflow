import { useRef } from "react";

import { useModalChrome } from "./modal-chrome";
import styles from "./NodeInfoModal.module.css";
import { CATEGORY_LABEL } from "./node-categories";
import { classifyField, type FieldShape } from "./schema-utils";
import type { JsonSchemaProperty, NodeMeta } from "./types";

// CONTEXT.md의 카테고리별 입출력 invariant 요약.
const CATEGORY_CONTRACT: Record<string, string> = {
  source: "입력 없음 · 종목 집합(DataFrame) 출력",
  filter: "입력 1개 · 행 줄임, 컬럼 집합 유지",
  score: "입력 1개 · 행 수 유지, 점수 컬럼 추가",
  combine: "입력 2개+ · 여러 흐름을 하나로 결합",
  output: "입력 1개 · 파이프라인 종착점 (입력 passthrough)",
  meta: "입력 1개+ · 시점 재실행기 (백테스트)",
  liquidation: "입력 1개+ · 보유 종목 청산 신호 산출",
};

const KIND_LABEL: Record<FieldShape["kind"], string> = {
  string: "문자열",
  date: "날짜",
  integer: "정수",
  number: "실수",
  boolean: "불리언",
  array: "목록",
  dict: "사전",
  enum: "선택",
  unknown: "기타",
};

function typeLabel(shape: FieldShape): string {
  let base = KIND_LABEL[shape.kind];
  if (shape.kind === "array" && shape.itemKind) {
    base = `목록<${KIND_LABEL[shape.itemKind] ?? shape.itemKind}>`;
  }
  if (shape.kind === "dict" && shape.valueKind) {
    base = `사전<문자열, ${KIND_LABEL[shape.valueKind] ?? shape.valueKind}>`;
  }
  if (shape.kind === "enum" && shape.enumValues) {
    base = `선택(${shape.enumValues.map(String).join(" / ")})`;
  }
  return shape.nullable ? `${base} | null` : base;
}

function constraintText(prop: JsonSchemaProperty): string {
  const inner =
    prop.anyOf?.find((p) => p.type !== "null") ?? prop;
  const parts: string[] = [];
  if (inner.minimum !== undefined) parts.push(`≥ ${inner.minimum}`);
  if (inner.maximum !== undefined) parts.push(`≤ ${inner.maximum}`);
  if (inner.minLength !== undefined) parts.push(`길이 ≥ ${inner.minLength}`);
  if (inner.minItems !== undefined) parts.push(`항목 ≥ ${inner.minItems}`);
  return parts.join(", ");
}

function defaultText(prop: JsonSchemaProperty): string {
  if (prop.default === undefined) return "(필수)";
  if (prop.default === null) return "null";
  if (Array.isArray(prop.default)) return `[${prop.default.join(", ")}]`;
  return String(prop.default);
}

export interface NodeInfoModalProps {
  node: NodeMeta | null;
  onClose: () => void;
}

export function NodeInfoModal({ node, onClose }: NodeInfoModalProps) {
  const dialogRef = useRef<HTMLDivElement | null>(null);

  // 이 모달은 `LibraryPanel`이 소유해서 App의 `modalOpen` 계산에 없었다 —
  // 열어 둔 채 `?`를 누르면 단축키 모달이 위에 겹쳤다(F-4). 공용 크롬이
  // 열림을 전역에 등록하므로 App이 소유 관계를 몰라도 단축키가 잠긴다.
  useModalChrome({ open: node !== null, onClose, dialogRef });

  if (!node) return null;

  const props = Object.entries(node.params_schema.properties ?? {});

  return (
    <div
      className={styles.backdrop}
      onClick={onClose}
      role="presentation"
    >
      <div
        ref={dialogRef}
        className={styles.modal}
        role="dialog"
        aria-modal="true"
        aria-label={`${node.display_name} 노드 정보`}
        onClick={(e) => e.stopPropagation()}
      >
        <header className={styles.header}>
          <div>
            <div className={styles.titleRow}>
              <span className={styles.title}>{node.display_name}</span>
              <span
                className={`${styles.categoryBadge} ${styles[`cat-${node.category}`]}`}
              >
                {CATEGORY_LABEL[node.category] ?? node.category}
              </span>
            </div>
            <div className={styles.type}>{node.type}</div>
          </div>
          <button
            type="button"
            className={styles.close}
            onClick={onClose}
            aria-label="닫기"
            title="닫기 (Esc)"
          >
            ✕
          </button>
        </header>

        <div className={styles.body}>
          <p className={styles.contract}>
            {CATEGORY_CONTRACT[node.category] ?? ""}
          </p>

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>설명</h4>
            <p className={styles.description}>
              {node.description || "(설명 없음)"}
            </p>
          </section>

          <section className={styles.section}>
            <h4 className={styles.sectionTitle}>
              파라미터 {props.length > 0 ? `(${props.length})` : ""}
            </h4>
            {props.length === 0 ? (
              <p className={styles.noParams}>이 노드는 파라미터가 없습니다.</p>
            ) : (
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th>이름</th>
                    <th>타입</th>
                    <th>기본값</th>
                    <th>제약</th>
                    <th>설명</th>
                  </tr>
                </thead>
                <tbody>
                  {props.map(([key, prop]) => {
                    const shape = classifyField(prop);
                    return (
                      <tr key={key}>
                        <td className={styles.paramName}>{key}</td>
                        <td>{typeLabel(shape)}</td>
                        <td className={styles.mono}>{defaultText(prop)}</td>
                        <td className={styles.mono}>
                          {constraintText(prop) || "—"}
                        </td>
                        <td>{prop.description ?? ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
