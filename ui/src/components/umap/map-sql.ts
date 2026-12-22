/** SQL text for the map's DuckDB table `data`. */
import * as vg from '@uwdata/vgplot';

import { OTHER_CATEGORY, UPLOAD_CATEGORY, UPLOAD_NAME } from '../../utils';

/**
 * A value from outside this code (a file name, a BED id from the URL or the API, a
 * category from a query result) as a SQL literal: quotes doubled, a number that is
 * not finite as NULL. Put no such value into SQL any other way.
 */
export const sqlValue = (value: string | number) => String(vg.literal(value));

/** Values for SQL's IN (...), each made safe with sqlValue. */
export const sqlValues = (values: (string | number)[]) => values.map(sqlValue).join(', ');

/**
 * The legend for a colour grouping (cell_line_category, assay_category or
 * cell_type_category): one row per category with its name and size, the upload
 * first, then the largest. `where` is an optional SQL condition.
 */
export const legendQuery = (grouping: string, where?: string) => {
  const field = grouping.replace('_category', '');
  return `SELECT
      CASE WHEN ${grouping} = ${UPLOAD_CATEGORY} THEN ${sqlValue(UPLOAD_NAME)}
           WHEN ${grouping} = ${OTHER_CATEGORY} THEN 'Other'
           ELSE ${field} END AS name,
      ${grouping} AS category,
      COUNT(*) AS count
    FROM data${where ? ` WHERE ${where}` : ''}
    GROUP BY 1, 2
    ORDER BY ${grouping} = ${UPLOAD_CATEGORY} DESC, count DESC`;
};
