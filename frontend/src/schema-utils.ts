import type { JsonSchema } from "./types";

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
