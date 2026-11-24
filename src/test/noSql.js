/**
 * Finds text that reads like a SQL statement anywhere in a value: a string,
 * an array, an object (keys and values), or a rendered page's text.
 *
 * CLAUDE.md rule 4 and v6.1 A1: the generated SQL never reaches a client.
 * These patterns describe the shape of a statement so the tests can look
 * for one without containing one. A bare keyword such as the
 * `statement_kind` "DELETE" (which §10.6 sends on purpose) is not a
 * statement and does not match.
 */

const STATEMENT_SHAPES = [
  /\bselect\b[\s\S]{1,400}?\bfrom\b/i, // a projection read from a relation
  /\bdelete\s+from\b/i,
  /\binsert\s+into\b/i,
  /\bupdate\s+[\w."]+\s+set\b/i,
  /\b(?:drop|truncate|alter)\s+table\b/i,
  /\bgroup\s+by\b/i,
  /\border\s+by\b/i,
  /\bwhere\s+[\w."]+\s*(?:=|<|>|\bis\b|\bin\b|\blike\b|\bbetween\b)/i,
]

/** Field names a payload must never carry, whatever is in them. */
const SQL_FIELDS = /^(?:sql|generated_sql|query_sql|statement|statement_text)$/i

/** @returns {string[]} where SQL-shaped text or a SQL field was found */
export function findSql(value, path = '$') {
  if (typeof value === 'string') {
    return STATEMENT_SHAPES.some((p) => p.test(value)) ? [`${path}: ${value.slice(0, 80)}`] : []
  }
  if (Array.isArray(value)) return value.flatMap((item, i) => findSql(item, `${path}[${i}]`))
  if (value && typeof value === 'object') {
    return Object.entries(value).flatMap(([key, item]) => [
      ...(SQL_FIELDS.test(key) ? [`${path}.${key}: a field for SQL`] : []),
      ...findSql(item, `${path}.${key}`),
    ])
  }
  return []
}
