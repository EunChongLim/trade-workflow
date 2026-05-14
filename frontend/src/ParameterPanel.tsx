import type { ChangeEvent } from "react";

import styles from "./ParameterPanel.module.css";
import type { CanvasNodeData } from "./CanvasNode";
import type { JsonSchema, JsonSchemaProperty, NodeMeta } from "./types";

export interface ParameterPanelProps {
  library: NodeMeta[];
  selectedNodeId: string | null;
  selectedData: CanvasNodeData | null;
  onParamChange: (nodeId: string, key: string, value: unknown) => void;
}

export function ParameterPanel({
  library,
  selectedNodeId,
  selectedData,
  onParamChange,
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
        <div className={styles.nodeName}>{selectedData.label}</div>
        <div className={styles.nodeMeta}>
          {selectedData.type} · {selectedNodeId}
        </div>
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
  const isNumber = prop.type === "integer" || prop.type === "number";
  const isBoolean = prop.type === "boolean";

  const handle = (e: ChangeEvent<HTMLInputElement>) => {
    if (isBoolean) {
      onChange(e.target.checked);
    } else if (isNumber) {
      const raw = e.target.value;
      if (raw === "") {
        onChange(undefined);
      } else {
        const n = prop.type === "integer" ? parseInt(raw, 10) : parseFloat(raw);
        onChange(Number.isNaN(n) ? raw : n);
      }
    } else {
      onChange(e.target.value);
    }
  };

  return (
    <label className={styles.field}>
      <span className={styles.label}>
        {label}
        {prop.description && (
          <span className={styles.description}> · {prop.description}</span>
        )}
      </span>
      {isBoolean ? (
        <input
          type="checkbox"
          checked={Boolean(value)}
          onChange={handle}
          className={styles.checkbox}
        />
      ) : (
        <input
          type={isNumber ? "number" : "text"}
          value={value === undefined || value === null ? "" : String(value)}
          step={prop.type === "integer" ? 1 : "any"}
          min={prop.minimum}
          max={prop.maximum}
          onChange={handle}
          className={styles.input}
        />
      )}
    </label>
  );
}

export function defaultParamsFromSchema(
  schema: JsonSchema,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) {
      out[key] = prop.default;
    }
  }
  return out;
}
