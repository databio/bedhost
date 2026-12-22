import { EmbeddingViewMosaic } from 'embedding-atlas/react';
import { useEffect, useState, useRef, useMemo, forwardRef, useImperativeHandle } from 'react';
import toast from 'react-hot-toast';
import * as vg from '@uwdata/vgplot';

import { AtlasTooltip } from './atlas-tooltip';
import { legendQuery, sqlValue, sqlValues } from './map-sql';
import { UploadCloudOverlay, cloudViewport } from './upload-cloud';
import type { Cloud } from './upload-cloud';
import { keepUpload, useUploadSelection, withUpload } from './upload-selection';
import { useMosaicCoordinator } from '../../contexts/mosaic-coordinator-context';

import { categoryColorsFor, isPointInPolygon, UPLOAD_CATEGORY } from '../../utils';

type Props = {
  bedIds?: string[];
  showStatus?: boolean;
  height?: number;
  preselectPoint?: boolean; // preselect an initial point that is provided either as bedId[0] or a file with custom points
  stickyInitial?: boolean; // forces initial point to remain selected as you select other points
  centerInitial?: boolean; // centers initial point on load
  tooltipInitial?: boolean; // show tooltip for initial selected point
  customCoordinates?: number[] | null;
  customFilename?: string;
  uploadCloud?: Cloud | null; // drawn around the uploaded file's point
  categoryColors?: string[]; // by category; pages with no legend get the plain list
  simpleTooltip?: boolean;
  colorGrouping?: string;
  onLegendItemsChange?: (items: any[]) => void;
  filterSelection?: any;
  onFilterSelectionChange?: (selection: any) => void;
  selectedPoints?: any[];
  onSelectedPointsChange?: (points: any[]) => void;
  embeddingHeight?: number;
  onEmbeddingHeightChange?: (embeddingHeight: number) => void;
  highlightPoints?: any[];
  persistentFilter?: { column: string; category: string; name: string } | null;
};

export type EmbeddingPlotRef = {
  centerOnBedId: (bedId: string, scale?: number, reselect?: boolean) => Promise<void>;
  handleFileUpload: () => Promise<void>;
  handleFileRemove: () => Promise<void>;
  handleLegendClick: (item: any) => void;
  queryByCategory: (category: string) => Promise<any[]>;
  clearRangeSelection: () => void;
}

const plainCategoryColors = categoryColorsFor([]);

export const EmbeddingPlot = forwardRef<EmbeddingPlotRef, Props>((props, ref) => {
  const {
    bedIds,
    showStatus,
    height,
    preselectPoint,
    stickyInitial,
    centerInitial,
    tooltipInitial,
    customCoordinates,
    customFilename,
    uploadCloud,
    simpleTooltip,
    colorGrouping = 'cell_line_category',
    onLegendItemsChange,
    filterSelection,
    onFilterSelectionChange,
    selectedPoints,
    onSelectedPointsChange,
    embeddingHeight,
    onEmbeddingHeightChange,
    highlightPoints,
    persistentFilter,
    categoryColors = plainCategoryColors,
  } = props;
  const { coordinator, initializeData, addCustomPoint, deleteCustomPoint, webglStatus } = useMosaicCoordinator();

  const containerRef = useRef<HTMLDivElement>(null);
  const baselinePointsRef = useRef<any[]>([]);
  const skipNextSelectionRef = useRef(false);

  const [containerWidth, setContainerWidth] = useState(900);
  const [isReady, setIsReady] = useState(false);
  const [tooltipPoint, setTooltipPoint] = useState<any>(null);
  const [viewportState, setViewportState] = useState<any>(null);
  const [initialPoint, setInitialPoint] = useState<any>(null);
  const [dataVersion, setDataVersion] = useState(0);
  const [selectionVersion, setSelectionVersion] = useState(0);
  const [rangeSelectionValue, setRangeSelectionValue] = useState<any>(undefined);

  const filter = useMemo(() => vg.Selection.intersect(), []);
  const legendFilterSource = useMemo(() => ({}), []);
  const uploadPoint = useMemo(
    () => (customCoordinates && customCoordinates.length >= 2 ? { x: customCoordinates[0], y: customCoordinates[1] } : null),
    [customCoordinates],
  );
  const cloudOverlay = useMemo(
    () => (uploadPoint ? { class: UploadCloudOverlay, props: { cloud: uploadCloud ?? null, point: uploadPoint } } : null),
    [uploadCloud, uploadPoint],
  );

  const visualSelection = useMemo(() => {
    const merged = [...(selectedPoints || [])];
    const seen = new Set(merged.map((p: any) => p.identifier));
    for (const point of highlightPoints || []) {
      if (!seen.has(point.identifier)) {
        merged.push(point);
      }
    }
    // The upload is marked by the overlay, never selected on the map: embedding-atlas
    // pins the tooltip to a lone selected point and then ignores hovering elsewhere.
    return merged.filter((p) => p.identifier !== 'custom_point');
  }, [selectedPoints, highlightPoints, selectionVersion]);

  const centerOnPoint = (point: any, scale: number = 1, tooltip: boolean = true) => {
    if (tooltip) {
      setTooltipPoint(null);
      setTimeout(() => {
        setTooltipPoint(point);
      }, 300);
    }
    // For the upload, show its whole cloud, zoomed in no further than `scale`.
    setViewportState(
      point.identifier === 'custom_point' && uploadCloud
        ? cloudViewport(uploadCloud, point, containerWidth, height || embeddingHeight || 500, scale)
        : { x: point.x, y: point.y, scale: scale },
    );
  };

  const uploadSelection = useUploadSelection((upload) => {
    onSelectedPointsChange?.(withUpload(selectedPoints || [], upload));
    if (upload) centerOnPoint(upload, 0.3);
  });

  const centerOnBedId = async (bedId: string, scale: number = 1, reselect: boolean = false) => {
    if (!isReady) return;

    const bedData: any = await coordinator.query(
      `SELECT
        x, y,
        cell_line_category, assay_category, cell_type_category,
        ${colorGrouping} as category,
        name as text,
        id as identifier,
        {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
       FROM data
       WHERE id = ${sqlValue(bedId)}`,
      { type: 'json' },
    );

    if (bedData && bedData.length > 0) {
      centerOnPoint(bedData[0], scale, true);
      if (reselect) onSelectedPointsChange?.([bedData[0]]);
    } else {
      toast.error('Error: BED file not present in embeddings.');
    }
  };

  const handleFileUpload = async () => {
    try {
      if (customCoordinates && customCoordinates.length >= 2) {
        await addCustomPoint(customCoordinates[0], customCoordinates[1], customFilename);

        const updatedLegend = await fetchLegendItems(coordinator);
        onLegendItemsChange?.(updatedLegend);

        const customPoint: any = await coordinator.query(
          `SELECT
            x, y,
            cell_line_category, assay_category, cell_type_category,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
            FROM data
            WHERE id = 'custom_point'`,
          { type: 'json' },
        );

        if (customPoint && customPoint.length > 0) {
          // Remount to show the new point; the selection gets it at the map's reset
          uploadSelection.expect(customPoint[0]);
          setDataVersion((v) => v + 1);
        }
      }
    } catch (error) {
      console.error('Error getting UMAP coordinates:', error);
      toast.error('Error: Failed to add uploaded file to plot.');
    }
  };

  const handleFileRemove = async () => {
    try {
      await deleteCustomPoint();
      const updatedLegend = await fetchLegendItems(coordinator);
      onLegendItemsChange?.(updatedLegend);
      // The upload's legend row goes with it, so drop a filter on that row.
      if (filterSelection?.category === UPLOAD_CATEGORY) clearLegendFilter();

      uploadSelection.expect(null);
      setDataVersion((v) => v + 1);
    } catch (error) {
      console.error('Error removing file');
    }
  };

  const fetchLegendItems = async (coordinator: any) => {
    const where = persistentFilter ? `${persistentFilter.column} = ${sqlValue(persistentFilter.category)}` : undefined;
    return (await coordinator.query(legendQuery(colorGrouping, where), { type: 'json' })) as any[];
  };

  const queryByCategory = async (category: string) => {
    const persistentClause = persistentFilter
      ? ` AND ${persistentFilter.column} = ${sqlValue(persistentFilter.category)}`
      : '';
    const result: any = await coordinator.query(
      `SELECT
        x, y,
        cell_line_category,
        assay_category,
        cell_type_category,
        name as text,
        id as identifier,
        {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
       FROM data
       WHERE ${colorGrouping} = ${sqlValue(category)}${persistentClause}`,
      { type: 'json' },
    );
    return result || [];
  };

  // Drop the legend filter, keeping the persistent filter if there is one.
  const clearLegendFilter = () => {
    onFilterSelectionChange?.(null);
    if (persistentFilter) {
      filter.update({
        source: legendFilterSource,
        value: persistentFilter.category,
        predicate: vg.eq(persistentFilter.column, persistentFilter.category),
      });
    } else {
      filter.update({
        source: legendFilterSource,
        value: null,
        predicate: null,
      });
    }
  };

  const handleLegendClick = (item: any) => {
    skipNextSelectionRef.current = true;
    setTimeout(() => {
      skipNextSelectionRef.current = false;
      setSelectionVersion(v => v + 1);
    }, 50);
    setRangeSelectionValue(null);
    onSelectedPointsChange?.([]);
    if (filterSelection?.category === item.category) {
      clearLegendFilter();
    } else {
      // Apply legend filter (combined with persistent if active)
      onFilterSelectionChange?.(item);
      const legendPredicate = vg.eq(colorGrouping, item.category);
      if (persistentFilter) {
        const persistentPredicate = vg.eq(persistentFilter.column, persistentFilter.category);
        filter.update({
          source: legendFilterSource,
          value: item.category,
          predicate: vg.and(persistentPredicate, legendPredicate),
        });
      } else {
        filter.update({
          source: legendFilterSource,
          value: item.category,
          predicate: legendPredicate,
        });
      }
    }
  };

  const handlePointSelection = (dataPoints: any[] | null) => {
    if (uploadSelection.applyAtReset(dataPoints)) return;
    if (skipNextSelectionRef.current) {
      return;
    }
    if (!dataPoints || (dataPoints.length === 0 && stickyInitial)) {
      setTimeout(() => {
        onSelectedPointsChange?.(keepUpload([...baselinePointsRef.current], selectedPoints || []));
      }, 0);
      return;
    }
    const validPoints = dataPoints.filter(point => point != null);
    onSelectedPointsChange?.(keepUpload(validPoints, selectedPoints || []))
  };

  const handleRangeSelection = async (coordinator: any, value: any) => {
    if (!value) {
      return;
    }

    let result;
    // filter clause prevents selecting points that are not within a selected legend/persistent category
    let filterClause = '';
    if (persistentFilter) {
      filterClause += ` AND ${persistentFilter.column} = ${sqlValue(persistentFilter.category)}`;
    }
    if (filterSelection) {
      filterClause += ` AND ${colorGrouping} = ${sqlValue(filterSelection.category)}`;
    }

    // Check if rectangle selection (bounding box)
    if (typeof value === 'object' && 'xMin' in value) {
      result = (await coordinator.query(
        `SELECT
          x, y,
          cell_line_category, assay_category, cell_type_category,
          ${colorGrouping} as category,
          name as text,
          id as identifier,
          {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
          FROM data
          WHERE x >= ${value.xMin} AND x <= ${value.xMax} AND y >= ${value.yMin} AND y <= ${value.yMax}${filterClause}`,
        { type: 'json' },
      )) as any[];
    }
    // Check if lasso selection (array of points)
    else if (Array.isArray(value) && value.length > 0) {
      // First get points within bounding box (optimization)
      const xCoords = value.map((p: any) => p.x);
      const yCoords = value.map((p: any) => p.y);
      const xMin = Math.min(...xCoords);
      const xMax = Math.max(...xCoords);
      const yMin = Math.min(...yCoords);
      const yMax = Math.max(...yCoords);

      // Only fetch x, y, identifier for filtering, then get full data for matches
      const candidates: any = await coordinator.query(
        `SELECT x, y, id as identifier FROM data
          WHERE x >= ${xMin} AND x <= ${xMax} AND y >= ${yMin} AND y <= ${yMax}${filterClause}`,
        { type: 'json' },
      );

      // Filter to points inside polygon
      const filteredIds: string[] = candidates
        .filter((point: any) => isPointInPolygon(point, value))
        .map((p: any) => p.identifier);

      if (filteredIds.length > 0) {
        result = (await coordinator.query(
          `SELECT
            x, y,
            cell_line_category, assay_category, cell_type_category,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
            FROM data
            WHERE id IN (${sqlValues(filteredIds)})${filterClause}`,
          { type: 'json' },
        )) as any[];
      } else {
        result = [];
      }
    }

    const resultArray = result || [];
    // const hasInitialPoint = resultArray.length > 0 && resultArray.some((p: any) => p.identifier === initialPoint?.identifier);
    let finalPoints = stickyInitial ? [initialPoint, ...resultArray] : resultArray;
    finalPoints = finalPoints.filter(point => point != null);

    onSelectedPointsChange?.(finalPoints)
  };

  useEffect(() => {
    if (isReady && customCoordinates) {
      handleFileUpload();
    }
  }, [customCoordinates, isReady]);

  useEffect(() => {
    // Clear legend filter when color grouping changes, but preserve persistent filter
    onFilterSelectionChange?.(null);
    if (persistentFilter) {
      filter.update({
        source: legendFilterSource,
        value: persistentFilter.category,
        predicate: vg.eq(persistentFilter.column, persistentFilter.category),
      });
    } else {
      filter.update({
        source: legendFilterSource,
        value: null,
        predicate: null,
      });
    }
  }, [colorGrouping]);

  useEffect(() => {
    // set legend items
    if (isReady) {
      fetchLegendItems(coordinator).then((result) => {
        onLegendItemsChange?.(result);
      });
    }
  }, [isReady, colorGrouping, persistentFilter, onLegendItemsChange]);

  useEffect(() => {
    // initialize data
    initializeData().then(async () => {
      if (!!customCoordinates) {
        // A failed insert must not keep the map on "Loading...".
        try {
          await addCustomPoint(customCoordinates[0], customCoordinates[1], customFilename);
        } catch (error) {
          console.error('Error adding the uploaded file to the map:', error);
        }
      }
      setIsReady(true);
    });
  }, []);

  useEffect(() => {
    // fetch provided bed ids
    if (isReady && bedIds && bedIds.length > 0) {
      setTimeout(async () => {
        const idsToQuery = customCoordinates ? ['custom_point', ...bedIds] : bedIds;
        const currentBed: any = await coordinator.query(
          `SELECT
            x, y,
            cell_line_category, assay_category, cell_type_category,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
           FROM data
           WHERE id IN (${sqlValues(idsToQuery)})`,
          { type: 'json' },
        );
        if (!currentBed || currentBed.length === 0) return;
        const pointToSelect = customCoordinates
          ? currentBed.find((bed: any) => bed.identifier === 'custom_point') || currentBed[0]
          : currentBed[0];
        setInitialPoint(pointToSelect);
        if (preselectPoint) {
          if (!!customCoordinates || centerInitial) {
            centerOnPoint(pointToSelect, 0.2, tooltipInitial);
          } else if (tooltipInitial) {
            setTimeout(() => {
              setTooltipPoint(pointToSelect);
            }, 300)
          }
        }
        baselinePointsRef.current = currentBed;
        onSelectedPointsChange?.(currentBed)
      }, 50);
    }
  }, [isReady, bedIds, coordinator, colorGrouping, customCoordinates]);

  useEffect(() => {
    // resize width and height of view based on window size
    const updateDimensions = () => {
      if (containerRef.current) {
        setContainerWidth(containerRef.current.offsetWidth);
      }
      // Calculate height: window height minus approximate offset for header/footer/margins
      const calculatedHeight = Math.max(400, window.innerHeight * 0.67);
      onEmbeddingHeightChange?.(calculatedHeight);
    };

    updateDimensions();
    window.addEventListener('resize', updateDimensions);

    return () => window.removeEventListener('resize', updateDimensions);
  }, [isReady]);

  useImperativeHandle(ref, () => ({
    centerOnBedId,
    handleFileUpload,
    handleFileRemove,
    handleLegendClick,
    queryByCategory,
    clearRangeSelection: () => setRangeSelectionValue(null),
  }), [filterSelection, colorGrouping, selectedPoints, initialPoint, persistentFilter, uploadCloud]);

  return (
    <>
      {webglStatus.error ? (
        <div
          className='w-100 d-flex align-items-center justify-content-center bg-white'
          style={{ height: height || 500 }}
          ref={containerRef}
        >
          <span className='text-muted text-sm'>{webglStatus.error}</span>
        </div>
      ) : (
        <>
          {isReady ? (
            <div className='w-100 fade-in' ref={containerRef} style={height ? { height: `${height}px`, overflow: 'hidden' } : {}}>
              <EmbeddingViewMosaic
                key={`embedding-${dataVersion}`}
                coordinator={coordinator}
                table='data'
                x='x'
                y='y'
                identifier='id'
                text='name'
                category={colorGrouping}
                categoryColors={categoryColors}
                additionalFields={{ Description: 'description', Assay: 'assay', 'Cell Line': 'cell_line', 'Cell Type': 'cell_type' }}
                height={height || embeddingHeight}
                width={containerWidth}
                config={{
                  autoLabelEnabled: false,
                }}
                filter={filter}
                viewportState={viewportState}
                onViewportState={setViewportState}
                tooltip={tooltipPoint}
                customTooltip={{
                  class: AtlasTooltip,
                  props: {
                    showLink: true,
                    simpleTooltip: simpleTooltip
                  },
                }}
                customOverlay={cloudOverlay}
                selection={visualSelection}
                onSelection={handlePointSelection}
                rangeSelectionValue={rangeSelectionValue}
                onRangeSelection={(e) => { setRangeSelectionValue(e); handleRangeSelection(coordinator, e); }}
                theme={{
                  statusBar: showStatus,
                }}
              />
            </div>
          ) : (
            <div
              className='w-100 d-flex align-items-center justify-content-center bg-white'
              style={{ height: height || 500 }}
              ref={containerRef}
            >
              <span className='text-muted text-sm'>Loading...</span>
            </div>
          )}
        </>
      )}
    </>
  );
});
