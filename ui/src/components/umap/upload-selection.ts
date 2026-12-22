/**
 * The selection step after an uploaded BED file is added to the map or removed from it,
 * shared by the /umap page and the search page's map.
 *
 * Both change the map's table, so the map remounts, loads its data, then resets its
 * selection and tooltip (it calls onSelection(null)). Whatever is applied before that
 * reset is wiped by it, and how long the load takes varies. So the change waits for the
 * reset and is applied there.
 */
import { useState } from 'react';

const UPLOAD_ID = 'custom_point';

type Point = { identifier?: unknown };

/** `points` without the upload, then with `upload` at the end unless it is null. */
export const withUpload = <P extends Point>(points: P[], upload: P | null) => {
  const kept = points.filter((p) => p?.identifier !== UPLOAD_ID);
  return upload ? [...kept, upload] : kept;
};

/**
 * A new selection from the map, keeping the upload listed if it was before. The map is
 * never given the upload as selected (see the overlay), so a click or shift-click would
 * otherwise drop it from the list.
 */
export const keepUpload = <P extends Point>(points: P[], before: P[]) => {
  const find = (ps: P[]) => ps.find((p) => p?.identifier === UPLOAD_ID) ?? null;
  return withUpload(points, find(points) ?? find(before));
};

/**
 * Call `expect(upload)` when you remount the map: `upload` is the uploaded point, or null
 * after a removal. Start the map's onSelection handler with
 * `if (applyAtReset(dataPoints)) return;`: at the map's reset it calls `apply(upload)`,
 * which should put the upload in the selection (see withUpload) and show it.
 */
export const useUploadSelection = <P>(apply: (upload: P | null) => void) => {
  const [pending, setPending] = useState<{ upload: P | null } | null>(null);

  const expect = (upload: P | null) => setPending({ upload });

  const applyAtReset = (dataPoints: unknown[] | null) => {
    if (dataPoints !== null || pending === null) return false;
    apply(pending.upload);
    setPending(null);
    return true;
  };

  return { expect, applyAtReset };
};
