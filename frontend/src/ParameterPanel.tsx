import { useMemo, useState, type ChangeEvent, type ReactNode } from "react";

import styles from "./ParameterPanel.module.css";
import type { CanvasNodeData } from "./CanvasNode";
import { accountLabel, isOrderPlacingTrade } from "./live-order";
import {
  classifyField,
  formatKoreanUnit,
  groupParamEntries,
  isGroupOpenByDefault,
  type FieldShape,
} from "./schema-utils";
import type { JsonSchemaProperty, NodeMeta } from "./types";
import { bypassBlockedReason, isEmptyParamValue, ownerOnlyModeReason } from "./validate";

export interface ParameterPanelProps {
  library: NodeMeta[];
  selectedNodeId: string | null;
  selectedData: CanvasNodeData | null;
  onParamChange: (nodeId: string, key: string, value: unknown) => void;
  onDeleteNode: (nodeId: string) => void;
  /** 우회(bypass) 토글 — 지우지 않고 층만 뺀다. "정확히 한 비트만 다른 두
   *  스펙"을 만드는 통제 변인 장치 (.scratch/product-benchmark/issues/07). */
  onToggleBypass: (nodeId: string, disabled: boolean) => void;
  /** ``claude/*`` 워크스페이스 로드 시 true — 삭제 버튼 숨김 + 모든 입력 disabled
   *  (ADR 0007 결정 4번, .scratch/claude-canvas-sync/issues/02 그릴 3). */
  readOnly?: boolean;
  /** 현재 사용자가 소유자인가 (이슈 15 E항).
   *
   *  거래 평면 선택지(`Trade.mode` = 실테스트·실운영)를 **숨기지 않고 비활성**
   *  하는 데 쓴다. 숨기면 소유자가 만든 실테스트 스펙을 멤버가 열었을 때
   *  "왜 이 노드가 안 도나"를 알 길이 없어진다 — 존재는 보이고 사유가 붙는다.
   *  `validatePipelineForRun`과 기본값 규약이 같다(미지정=소유자, fail-open). */
  isOwner?: boolean;
}

export function ParameterPanel({
  library,
  selectedNodeId,
  selectedData,
  onParamChange,
  onDeleteNode,
  onToggleBypass,
  readOnly = false,
  isOwner = true,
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
  const bypassed = selectedData.disabled === true;
  // 금지 카테고리(source/combine/meta)는 토글 자체를 잠근다 — 백엔드도 422로
  // 거부하므로, 만들 수 없는 상태를 UI에서 먼저 못 만들게 한다.
  const bypassBlocked = bypassBlockedReason(selectedData.category);
  // 선택지 하나가 막히는 사유 — 지금은 Trade의 실행 모드뿐이다. 스키마의
  // enum 값을 그대로 받아 판정하므로 백엔드가 모드를 늘려도 따라온다.
  const blockedOption = (fieldKey: string, option: string): string | null =>
    selectedData.type === "trade" && fieldKey === "mode"
      ? ownerOnlyModeReason(option, isOwner)
      : null;
  // 실주문 모드 — 패널도 함께 갈린다 (감사 마찰 #3). 우회 중이면 실행되지
  // 않으므로 경고를 띄우지 않는다: 우회 배너가 이미 그 사실을 말한다.
  const orderPlacing = isOrderPlacingTrade(
    selectedData.type,
    selectedData.params,
    bypassed,
  );
  const orderMode = String(selectedData.params["mode"] ?? "");

  return (
    <div className={styles.panel}>
      <div className={styles.header}>
        <div className={styles.headerRow}>
          <div className={styles.nodeName}>{selectedData.label}</div>
          <label className={styles.bypassToggle}>
            <input
              type="checkbox"
              checked={bypassed}
              disabled={readOnly || bypassBlocked !== null}
              aria-label="우회"
              title={
                bypassBlocked ??
                "우회 — 실행 시 이 노드를 건너뛰고 입력을 그대로 통과시킵니다"
              }
              onChange={(e) => onToggleBypass(selectedNodeId, e.target.checked)}
            />
            <span>우회</span>
          </label>
          {!readOnly && (
            <button
              type="button"
              className={styles.deleteButton}
              onClick={() => onDeleteNode(selectedNodeId)}
              title="선택 노드 삭제 (Delete / Backspace)"
            >
              삭제
            </button>
          )}
        </div>
        <div className={styles.nodeMeta}>
          {selectedData.type} · {selectedNodeId}
        </div>
        {meta.description && (
          <p className={styles.nodeDescription}>{meta.description}</p>
        )}
        {orderPlacing && (
          <div className={styles.orderBanner} role="note">
            <strong>⚠ 실주문 모드 — 시뮬레이션이 아닙니다</strong>
            <span>
              이 노드를 실행하면 <code>{orderMode}</code>로{" "}
              {accountLabel(orderMode)}에 매수·매도 주문이 전송됩니다. 규칙만
              확인하려면 <code>mode</code>를 <code>백테스트</code>로 바꾸세요.
            </span>
          </div>
        )}
        {bypassed && (
          <div className={styles.bypassBanner}>
            <span>
              이 노드는 우회 상태입니다 — 실행 시 입력을 그대로 통과시킵니다
            </span>
            <button
              type="button"
              className={styles.bypassRelease}
              onClick={() => onToggleBypass(selectedNodeId, false)}
              disabled={readOnly}
            >
              해제
            </button>
          </div>
        )}
      </div>

      {propEntries.length === 0 ? (
        <p className={styles.empty}>이 노드는 파라미터가 없습니다</p>
      ) : (
        <form className={styles.form} onSubmit={(e) => e.preventDefault()}>
          {/* fieldset disabled — 모든 자식 form control이 자동 비활성화 (HTML 표준) */}
          <fieldset
            disabled={readOnly}
            style={{ border: "none", padding: 0, margin: 0 }}
          >
            {(() => {
              const requiredKeys = meta.params_schema.required ?? [];
              const renderField = ([key, prop]: [string, JsonSchemaProperty]) => (
                <ParamField
                  key={`${selectedNodeId}-${key}`}
                  fieldKey={key}
                  prop={prop}
                  required={requiredKeys.includes(key)}
                  value={selectedData.params[key]}
                  onChange={(v) => onParamChange(selectedNodeId, key, v)}
                  blockedOption={blockedOption}
                />
              );
              const view = groupParamEntries(propEntries);
              return (
                <>
                  {view.ungrouped.map(renderField)}
                  {view.groups.map((g) => (
                    <ParamGroup
                      // 노드 전환 시 기본 펼침 재평가 — mode 변경만으로는
                      // remount하지 않는다 (입력 중 값 초기화 회피)
                      key={`${selectedNodeId}-${g.name}`}
                      name={g.name}
                      count={g.entries.length}
                      setCount={
                        g.entries.filter(
                          ([k]) => !isEmptyParamValue(selectedData.params[k]),
                        ).length
                      }
                      missingRequired={
                        g.entries.filter(
                          ([k]) =>
                            requiredKeys.includes(k) &&
                            isEmptyParamValue(selectedData.params[k]),
                        ).length
                      }
                      defaultOpen={isGroupOpenByDefault(
                        g.name,
                        selectedData.params["mode"],
                      )}
                    >
                      {g.entries.map(renderField)}
                    </ParamGroup>
                  ))}
                </>
              );
            })()}
          </fieldset>
        </form>
      )}
    </div>
  );
}

/** 접기 그룹 — hidden 속성으로 DOM 유지(자식 미언마운트, 입력 상태 보존).
 *  <details>가 아닌 제어 컴포넌트인 이유: 접힘 상태·dimmed 스타일을 함께 관리. */
function ParamGroup({
  name,
  count,
  setCount,
  missingRequired,
  defaultOpen,
  children,
}: {
  name: string;
  count: number;
  setCount: number;
  missingRequired: number;
  defaultOpen: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className={`${styles.group}${open ? "" : ` ${styles.groupClosed}`}`}>
      <button
        type="button"
        className={styles.groupHeader}
        onClick={() => setOpen((v) => !v)}
        title={open ? "접기" : "펼치기 (접혀 있어도 값은 보존됩니다)"}
      >
        <span>
          {open ? "▾" : "▸"} {name} 전용 · {count}개 · 설정됨 {setCount}
        </span>
        {missingRequired > 0 && (
          <span className={styles.groupBadge}>필수 누락 {missingRequired}</span>
        )}
      </button>
      <div hidden={!open}>{children}</div>
    </div>
  );
}

function ParamField({
  fieldKey,
  prop,
  required = false,
  value,
  onChange,
  blockedOption,
}: {
  fieldKey: string;
  prop: JsonSchemaProperty;
  required?: boolean;
  value: unknown;
  onChange: (v: unknown) => void;
  /** 이 필드의 선택지 하나가 막히는 사유 — 없으면 null (이슈 15 E항). */
  blockedOption?: (fieldKey: string, option: string) => string | null;
}) {
  const label = prop.title ?? fieldKey;
  const shape = classifyField(prop);
  // 막힌 선택지가 **지금 선택돼 있으면** 사유를 필드 아래에 띄운다. 비활성
  // <option>은 title이 브라우저마다 안 뜨므로, 보이는 자리에 한 줄로 남긴다.
  const blockedReason =
    blockedOption && (shape.enumValues ?? []).length > 0
      ? blockedOption(fieldKey, String(value ?? ""))
      : null;
  // 실행 시점 검증(validatePipelineForRun)과 같은 기준 — 입력 시점 경고만.
  const missingRequired = required && isEmptyParamValue(value);

  return (
    <label
      className={`${styles.field}${missingRequired ? ` ${styles.fieldMissing}` : ""}`}
    >
      <span className={styles.label}>
        {label}
        {required && (
          <span className={styles.requiredMark} title="필수 파라미터">
            *
          </span>
        )}
        {prop.description && (
          <span className={styles.description}> · {prop.description}</span>
        )}
      </span>
      <FieldInput
        shape={shape}
        value={value}
        onChange={onChange}
        blockedOption={
          blockedOption ? (option) => blockedOption(fieldKey, option) : undefined
        }
      />
      {blockedReason && <span className={styles.blockedNote}>{blockedReason}</span>}
    </label>
  );
}

function FieldInput({
  shape,
  value,
  onChange,
  blockedOption,
}: {
  shape: FieldShape;
  value: unknown;
  onChange: (v: unknown) => void;
  blockedOption?: (option: string) => string | null;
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
          {(shape.enumValues ?? []).map((opt) => {
            const blocked = blockedOption?.(String(opt)) ?? null;
            return (
              <option key={String(opt)} value={String(opt)} disabled={blocked !== null}>
                {String(opt)}
                {blocked !== null ? " — 소유자 전용" : ""}
              </option>
            );
          })}
        </select>
      );

    case "integer":
    case "number":
      return <NumberInput shape={shape} value={value} onChange={onChange} />;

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

    case "dict":
      return <DictEditor shape={shape} value={value} onChange={onChange} />;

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

function NumberInput({
  shape,
  value,
  onChange,
}: {
  shape: FieldShape;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  // raw text를 내부 state로 보유 — 매 keystroke 정규화로 '0.0' '0.05' 같은
  // 중간 입력이 잘리는 버그 회피. 마운트 시 props value로 시드, 노드 전환은
  // 상위 ParamField key remount로 재초기화.
  const initialText = useMemo(
    () => (value === undefined || value === null ? "" : String(value)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const [text, setText] = useState(initialText);

  const numericValue =
    typeof value === "number" ? value : Number.parseFloat(text);
  const hint = Number.isFinite(numericValue)
    ? formatKoreanUnit(numericValue as number)
    : null;

  return (
    <>
      <input
        // type="number" 대신 text+inputMode=decimal — 마우스 휠 ±step 동작
        // 자동 제거 + raw 중간 입력 자유. 검증은 백엔드 pydantic이 권위.
        type="text"
        inputMode={shape.kind === "integer" ? "numeric" : "decimal"}
        value={text}
        onChange={(e) => {
          const raw = e.target.value;
          setText(raw);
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
      {hint && <span className={styles.koreanUnitHint}>{hint}</span>}
    </>
  );
}

function DictEditor({
  shape,
  value,
  onChange,
}: {
  shape: FieldShape;
  value: unknown;
  onChange: (v: unknown) => void;
}) {
  const valueKind = shape.valueKind ?? "string";
  const isNumeric = valueKind === "integer" || valueKind === "number";

  const initialRows = useMemo<{ k: string; v: string }[]>(() => {
    if (value && typeof value === "object" && !Array.isArray(value)) {
      return Object.entries(value as Record<string, unknown>).map(([k, v]) => ({
        k,
        v: v === undefined || v === null ? "" : String(v),
      }));
    }
    return [];
    // 마운트 시 한 번만 — 노드 전환은 상위 key로 remount되어 다시 초기화됨.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [rows, setRows] = useState(initialRows);

  function emit(next: { k: string; v: string }[]) {
    const dict: Record<string, unknown> = {};
    for (const { k, v } of next) {
      const key = k.trim();
      if (!key) continue;
      if (isNumeric) {
        if (v === "") continue;
        const n = valueKind === "integer" ? parseInt(v, 10) : parseFloat(v);
        dict[key] = Number.isNaN(n) ? v : n;
      } else if (valueKind === "boolean") {
        dict[key] = v === "true";
      } else {
        dict[key] = v;
      }
    }
    onChange(dict);
  }

  function update(i: number, patch: Partial<{ k: string; v: string }>) {
    const next = rows.map((r, idx) => (idx === i ? { ...r, ...patch } : r));
    setRows(next);
    emit(next);
  }

  function removeRow(i: number) {
    const next = rows.filter((_, idx) => idx !== i);
    setRows(next);
    emit(next);
  }

  function addRow() {
    setRows([...rows, { k: "", v: "" }]);
  }

  return (
    <div className={styles.dictEditor}>
      {rows.length === 0 && (
        <p className={styles.dictEmpty}>(빈 dict — 아래 버튼으로 행 추가)</p>
      )}
      {rows.map((r, i) => (
        <div key={i} className={styles.dictRow}>
          <input
            type="text"
            value={r.k}
            placeholder="키 (예: score_volume)"
            onChange={(e) => update(i, { k: e.target.value })}
            className={`${styles.input} ${styles.dictKey}`}
          />
          <input
            // dict의 numeric value도 type=text+inputMode로 — 휠 ±step 방지 +
            // 중간 입력(소수점) 보존 (이슈 02 부속 적용).
            type="text"
            inputMode={
              valueKind === "integer"
                ? "numeric"
                : isNumeric
                  ? "decimal"
                  : undefined
            }
            value={r.v}
            placeholder={isNumeric ? "값 (숫자)" : "값"}
            onChange={(e) => update(i, { v: e.target.value })}
            className={`${styles.input} ${styles.dictValue}`}
          />
          <button
            type="button"
            className={styles.dictRemove}
            onClick={() => removeRow(i)}
            title="행 삭제"
            aria-label="행 삭제"
          >
            ✕
          </button>
        </div>
      ))}
      <button type="button" className={styles.dictAdd} onClick={addRow}>
        + 행 추가
      </button>
    </div>
  );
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
