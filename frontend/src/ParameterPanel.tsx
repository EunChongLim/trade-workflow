import type { ChangeEvent } from "react";

import styles from "./ParameterPanel.module.css";
import type { CanvasNodeData } from "./CanvasNode";
import { classifyField, type FieldShape } from "./schema-utils";
import type { JsonSchemaProperty, NodeMeta } from "./types";

export interface ParameterPanelProps {
  library: NodeMeta[];
  selectedNodeId: string | null;
  selectedData: CanvasNodeData | null;
  onParamChange: (nodeId: string, key: string, value: unknown) => void;
  onDeleteNode: (nodeId: string) => void;
}

export function ParameterPanel({
  library,
  selectedNodeId,
  selectedData,
  onParamChange,
  onDeleteNode,
}: ParameterPanelProps) {
  if (!selectedNodeId || !selectedData) {
    return <p className={styles.empty}>노드를 선택하세요</p>;
  }

  const meta = library.find((m) => m.type === selectedData.type);
  if (!meta) {
    return <p className={styles.empty}>알 수 없는 노드 타입: {selectedData.type}</p>;
  }

  const schema = meta.params_schema;
  const properties = schema.properties ?? {};
  const propEntries = Object.entries(properties);

  return (
    <div className={styles.panel}>
      <div className={styles.header}>
        <div className={styles.headerRow}>
          <div className={styles.nodeName}>{selectedData.label}</div>
          <button
            type="button"
            className={styles.deleteButton}
            onClick={() => onDeleteNode(selectedNodeId)}
            title="선택 노드 삭제 (Delete / Backspace)"
          >
            삭제
          </button>
        </div>
        <div className={styles.nodeMeta}>
          {selectedData.type} · {selectedNodeId}
        </div>
        {meta.description && (
          <p className={styles.nodeDescription}>{meta.description}</p>
        )}
      </div>

      {propEntries.length === 0 ? (
        <p className={styles.empty}>이 노드는 파라미터가 없습니다</p>
      ) : (
        <form className={styles.form} onSubmit={(e) => e.preventDefault()}>
          {propEntries.map(([key, prop]) => (
            <ParamField
              key={key}
              fieldKey={key}
              prop={prop}
              value={selectedData.params[key]}
              onChange={(v) => onParamChange(selectedNodeId, key, v)}
            />
          ))}
        </form>
      )}
    </div>
  );
}

function ParamField({
  fieldKey,
  prop,
  value,
  onChange,
}: {
  fieldKey: string;
  prop: JsonSchemaProperty;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  const label = prop.title ?? fieldKey;
  const shape = classifyField(prop);

  return (
    <label className={styles.field}>
      <span className={styles.label}>
        {label}
        {prop.description && (
          <span className={styles.description}> · {prop.description}</span>
        )}
      </span>
      <FieldInput shape={shape} value={value} onChange={onChange} />
    </label>
  );
}

function FieldInput({
  shape,
  value,
  onChange,
}: {
  shape: FieldShape;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  switch (shape.kind) {
    case "boolean":
      return (
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={(e) => onChange(e.target.checked)}
          className={styles.checkbox}
        />
      );

    case "date":
      return (
        <input
          type="date"
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e) => {
            const raw = e.target.value;
            onChange(raw === "" ? (shape.nullable ? null : undefined) : raw);
          }}
          className={styles.input}
        />
      );

    case "enum":
      return (
        <select
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e) => onChange(e.target.value || null)}
          className={styles.input}
        >
          {shape.nullable && <option value="">(없음)</option>}
          {!shape.nullable && value === undefined && (
            <option value="" disabled>
              선택…
            </option>
          )}
          {(shape.enumValues ?? []).map((opt) => (
            <option key={String(opt)} value={String(opt)}>
              {String(opt)}
            </option>
          ))}
        </select>
      );

    case "integer":
    case "number":
      return (
        <input
          type="number"
          value={value === undefined || value === null ? "" : String(value)}
          step={shape.kind === "integer" ? 1 : "any"}
          min={shape.source.minimum}
          max={shape.source.maximum}
          onChange={(e) => {
            const raw = e.target.value;
            if (raw === "") {
              onChange(shape.nullable ? null : undefined);
              return;
            }
            const n =
              shape.kind === "integer" ? parseInt(raw, 10) : parseFloat(raw);
            onChange(Number.isNaN(n) ? raw : n);
          }}
          className={styles.input}
        />
      );

    case "array":
      return (
        <textarea
          value={Array.isArray(value) ? (value as unknown[]).join("\n") : ""}
          placeholder={
            shape.itemKind === "string"
              ? "한 줄에 하나씩 입력 (예: 005930)"
              : "한 줄에 하나씩 숫자 입력"
          }
          rows={4}
          onChange={(e) => onChange(parseArrayInput(e.target.value, shape.itemKind))}
          className={styles.input}
        />
      );

    case "string":
      return (
        <input
          type="text"
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e) => {
            const raw = e.target.value;
            onChange(raw === "" && shape.nullable ? null : raw);
          }}
          className={styles.input}
        />
      );

    default:
      return (
        <input
          type="text"
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e: ChangeEvent<HTMLInputElement>) => onChange(e.target.value)}
          className={styles.input}
          disabled
        />
      );
  }
}

function parseArrayInput(
  raw: string,
  itemKind: FieldShape["itemKind"],
): unknown[] {
  const items = raw
    .split(/[\n,]/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0);
  if (itemKind === "integer" || itemKind === "number") {
    return items.map((s) =>
      itemKind === "integer" ? parseInt(s, 10) : parseFloat(s),
    );
  }
  return items;
}
