import type { OrgUnit } from "../api/types";

/** Structures in tree order (each one followed by those below it), with their depth. */
export function orderTree(
  units: OrgUnit[],
): { unit: OrgUnit; depth: number }[] {
  const ids = new Set(units.map((u) => u.id));
  const children = new Map<string | null, OrgUnit[]>();
  for (const u of units) {
    const parent = u.parent_id && ids.has(u.parent_id) ? u.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), u]);
  }
  const byCode = (a: OrgUnit, b: OrgUnit) =>
    a.code.localeCompare(b.code, undefined, { numeric: true }) ||
    a.name.localeCompare(b.name);
  const out: { unit: OrgUnit; depth: number }[] = [];
  const seen = new Set<string>();
  const walk = (parent: string | null, depth: number) => {
    for (const u of [...(children.get(parent) ?? [])].sort(byCode)) {
      if (seen.has(u.id)) continue;
      seen.add(u.id);
      out.push({ unit: u, depth });
      walk(u.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

/** The accounts of a structure and everything below it. */
export const orgAccountsUrl = (id: string) =>
  `/accounts?f=${encodeURIComponent(`org:under:${id}`)}`;

/** A structure as an option label, indented by its depth. */
export const orgOption = (unit: OrgUnit, depth: number) =>
  `${"  ".repeat(depth)}${unit.name}`;
