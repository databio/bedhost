import { EmbeddingViewMosaic } from 'embedding-atlas/react';
import { useEffect, useState, useRef, useMemo } from 'react';
import * as vg from '@uwdata/vgplot';

import { isPointInPolygon, categoryColorsFor, UPLOAD_CATEGORY } from '../../utils';
import { useBedCart } from '../../contexts/bedcart-context';
import { components } from '../../../bedbase-types';
import { AtlasTooltip } from './atlas-tooltip';
import { useMosaicCoordinator } from '../../contexts/mosaic-coordinator-context';
import { useBedUmap, umapErrorMessage } from '../../queries/useBedUmap';
import { UploadCloudOverlay, cloudFor, cloudViewport } from './upload-cloud';
import type { Cloud } from './upload-cloud';
import { EmbeddingStats } from './embedding-stats';
import { legendQuery, sqlValue, sqlValues } from './map-sql';
import { keepUpload, useUploadSelection, withUpload } from './upload-selection';

type SearchResponse = components['schemas']['BedListSearchResult'];

type Props = {
  bedId?: string;
  neighbors?: SearchResponse;
  showNeighbors?: boolean;
  enableUpload?: boolean;
};

export const BEDEmbeddingView = (props: Props) => {
  const { bedId, neighbors, showNeighbors, enableUpload } = props;
  const { coordinator, initializeData, addCustomPoint, deleteCustomPoint, webglStatus } = useMosaicCoordinator();
  const { addMultipleBedsToCart } = useBedCart();
  const { mutateAsync: getUmapPlacement } = useBedUmap();

  const containerRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [containerWidth, setContainerWidth] = useState(900);
  const [embeddingHeight, setEmbeddingHeight] = useState(500);
  const [isReady, setIsReady] = useState(false);
  const [colorGrouping, setColorGrouping] = useState('cell_line_category');
  const [selectedPoints, setSelectedPoints] = useState<any[]>([]);
  const [initialPoint, setInitialPoint] = useState<any>(null);
  const [viewportState, setViewportState] = useState<any>(null);
  const [legendItems, setLegendItems] = useState<any[]>([]);
  const [filterSelection, setFilterSelection] = useState<any>(null);
  const [addedToCart, setAddedToCart] = useState(false);
  const [tooltipPoint, setTooltipPoint] = useState<any>(null);
  const [uploadedFilename, setUploadedFilename] = useState('');
  const [dataVersion, setDataVersion] = useState(0);
  const [uploadButtonText, setUploadButtonText] = useState('Upload BED');
  const [uploadCloud, setUploadCloud] = useState<Cloud | null>(null);
  const [uploadPoint, setUploadPoint] = useState<{ x: number; y: number } | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [pinnedCategories, setPinnedCategories] = useState<Set<any>>(new Set());
  const [pinGrouping, setPinGrouping] = useState<string>(colorGrouping);

  const categoryColors = useMemo(() => categoryColorsFor(legendItems), [legendItems]);

  const filter = useMemo(() => vg.Selection.intersect(), []);
  const legendFilterSource = useMemo(() => ({}), []);
  const neighborIDs = useMemo(() => neighbors?.results?.map((result) => result.id), [neighbors]);
  const cloudOverlay = useMemo(
    () => (uploadPoint ? { class: UploadCloudOverlay, props: { cloud: uploadCloud, point: uploadPoint } } : null),
    [uploadCloud, uploadPoint],
  );
  // The upload is marked by the overlay, never selected on the map: embedding-atlas
  // pins the tooltip to a lone selected point and then ignores hovering elsewhere.
  const mapSelection = useMemo(
    () => selectedPoints.filter((p: any) => p.identifier !== 'custom_point'),
    [selectedPoints],
  );

  const centerOnPoint = (point: any, scale: number = 1) => {
    // A fresh object, so the map shows it again after hovering replaced it.
    setTooltipPoint({ ...point });
    // For the upload, show its whole cloud, zoomed in no further than `scale`.
    setViewportState(
      point.identifier === 'custom_point' && uploadCloud
        ? cloudViewport(uploadCloud, point, containerWidth, embeddingHeight, scale)
        : { x: point.x, y: point.y, scale: scale },
    );
  };

  const uploadSelection = useUploadSelection((upload) => {
    setSelectedPoints((points) => withUpload(points, upload));
    if (upload) centerOnPoint(upload, 0.3);
  });

  const handleFileRemove = async () => {
    try {
      await deleteCustomPoint();
      setUploadedFilename('');
      setUploadCloud(null);
      setUploadPoint(null);
      setUploadError(null);

      // The upload's legend row goes with it, so drop a filter or pin on that row.
      if (filterSelection?.category === UPLOAD_CATEGORY) {
        setFilterSelection(null);
        filter.update({ source: legendFilterSource, value: null, predicate: null });
      }
      if (pinnedCategories.has(UPLOAD_CATEGORY)) {
        const rest = Array.from(pinnedCategories).filter((c) => c !== UPLOAD_CATEGORY);
        setPinnedCategories(new Set(rest));
        // The pins set the filter, unless another legend row still does.
        if (!filterSelection || filterSelection.category === UPLOAD_CATEGORY) {
          filter.update(
            rest.length === 0
              ? { source: legendFilterSource, value: null, predicate: null }
              : {
                  source: legendFilterSource,
                  value: rest,
                  predicate: vg.or(...rest.map((c) => vg.eq(pinGrouping, c))),
                },
          );
        }
      }

      const updatedLegend = await fetchLegendItems(coordinator);
      setLegendItems(updatedLegend);

      // Force remount to remove point from map; the selection drops it at the map's reset
      uploadSelection.expect(null);
      setDataVersion((v) => v + 1);
    } catch (error) {
      console.error('Error deleting file');
    }
  };

  const handleFileUpload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setUploadButtonText('Uploading...');
    setUploadError(null);

    try {
      const placement = await getUmapPlacement(file);
      await addCustomPoint(placement.x, placement.y, file.name);
      setUploadCloud(cloudFor(placement));
      setUploadPoint({ x: placement.x, y: placement.y });
      setUploadedFilename(file.name);

      const updatedLegend = await fetchLegendItems(coordinator);
      setLegendItems(updatedLegend);

      // Query the uploaded point
      const customPoint: any = await coordinator.query(
        `SELECT
          x, y,
          ${colorGrouping} as category,
          name as text,
          id as identifier,
          {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
          FROM data
          WHERE id = 'custom_point'`,
        { type: 'json' },
      );

      if (customPoint && customPoint.length > 0) {
        // Force remount to show new point; the selection gets it at the map's reset
        uploadSelection.expect(customPoint[0]);
        setDataVersion((v) => v + 1);
      }
    } catch (error) {
      setUploadError(umapErrorMessage(error));
    } finally {
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      setUploadButtonText('Upload BED');
    }
  };

  const handleUploadClick = () => {
    fileInputRef.current?.click();
  };

  const getSortedSelectedPoints = () => {
    if (!selectedPoints || selectedPoints.length === 0) return [];

    const currentBed = selectedPoints.find((p: any) => p.identifier === bedId);
    const others = selectedPoints.filter((p: any) => p.identifier !== bedId);

    if (neighbors?.results && neighbors.results.length > 0) {
      const scoreMap = new Map(neighbors.results.map((n) => [n.id, n.score]));
      others.sort((a: any, b: any) => {
        const scoreA = scoreMap.get(a.identifier) || 0;
        const scoreB = scoreMap.get(b.identifier) || 0;
        return scoreB - scoreA; // Descending order
      });
    }

    return currentBed ? [currentBed, ...others] : others;
  };

  const handleLegendClick = (item: any) => {
    if (filterSelection?.category === item.category) {
      setFilterSelection(null);
      filter.update({
        source: legendFilterSource, // memoized so that mosaic can keep track of source and clear previous selection
        value: null,
        predicate: null,
      });
    } else {
      setFilterSelection(item);
      filter.update({
        source: legendFilterSource,
        value: item.category,
        predicate: vg.eq(colorGrouping, item.category),
      });
    }
  };

  const handlePinToggle = (item: any) => {
    setPinnedCategories((prev) => {
      // If pinning in a different grouping than existing pins, start fresh
      if (prev.size > 0 && pinGrouping !== colorGrouping) {
        const next = new Set([item.category]);
        setPinGrouping(colorGrouping);
        filter.update({
          source: legendFilterSource,
          value: [item.category],
          predicate: vg.eq(colorGrouping, item.category),
        });
        setFilterSelection(null);
        return next;
      }

      const next = new Set(prev);
      if (next.has(item.category)) {
        next.delete(item.category);
      } else {
        next.add(item.category);
        setPinGrouping(colorGrouping);
      }

      if (next.size === 0) {
        setFilterSelection(null);
        filter.update({ source: legendFilterSource, value: null, predicate: null });
      } else {
        const categories = Array.from(next);
        const predicate =
          categories.length === 1
            ? vg.eq(colorGrouping, categories[0])
            : vg.or(...categories.map((cat) => vg.eq(colorGrouping, cat)));
        filter.update({ source: legendFilterSource, value: categories, predicate });
        setFilterSelection(null);
      }
      return next;
    });
  };

  const handlePointSelection = (dataPoints: any[] | null) => {
    if (uploadSelection.applyAtReset(dataPoints)) return;
    // console.log('Selection changed via onSelection callback:', dataPoints);
    const points = dataPoints || [];
    const hasInitialPoint = points.some((p) => p.identifier === initialPoint?.identifier);
    let finalPoints = hasInitialPoint ? points : initialPoint ? [initialPoint, ...points] : points;

    if (showNeighbors && neighborIDs && neighborIDs.length > 0) {
      const selectedIds = new Set(finalPoints.map((p: any) => p.identifier));
      const missingNeighborIds = neighborIDs.filter((id) => !selectedIds.has(id));

      if (missingNeighborIds.length > 0) {
        coordinator
          .query(
            `SELECT
            x, y,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
           FROM data
           WHERE id IN (${sqlValues(missingNeighborIds)})`,
            { type: 'json' },
          )
          .then((neighborPoints: any) => {
            setSelectedPoints((before) => keepUpload([...finalPoints, ...neighborPoints], before));
          });
        return;
      }
    }

    // setTooltipPoint(finalPoints.slice(-1)[0])
    setSelectedPoints((before) => keepUpload(finalPoints, before));
  };

  // Range selection (for rectangle/lasso)
  const handleRangeSelection = async (coordinator: any, value: any) => {
    // console.log('Range selection updated:', value);

    if (!value) {
      return;
    }

    let result;

    // filter clause prevents selecting points that are not within a selected legend category or pinned categories
    let filterClause = '';
    if (filterSelection) {
      filterClause = ` AND ${colorGrouping} = ${sqlValue(filterSelection.category)}`;
    } else if (pinnedCategories.size > 0) {
      const pinList = sqlValues(Array.from(pinnedCategories));
      filterClause = ` AND ${pinGrouping} IN (${pinList})`;
    }

    // Check if rectangle selection (bounding box)
    if (typeof value === 'object' && 'xMin' in value) {
      result = (await coordinator.query(
        `SELECT
          x, y,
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
    const hasInitialPoint =
      resultArray.length > 0 && resultArray.some((p: any) => p.identifier === initialPoint?.identifier);
    let finalPoints = hasInitialPoint ? resultArray : initialPoint ? [initialPoint, ...resultArray] : resultArray;

    if (showNeighbors && neighborIDs && neighborIDs.length > 0) {
      const selectedIds = new Set(finalPoints.map((p: any) => p.identifier));
      const missingNeighborIds = neighborIDs.filter((id) => !selectedIds.has(id));

      if (missingNeighborIds.length > 0) {
        // fetch missing neighbor points
        const neighborPoints = (await coordinator.query(
          `SELECT
            x, y,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
           FROM data
           WHERE id IN (${sqlValues(missingNeighborIds)})`,
          { type: 'json' },
        )) as any[];
        finalPoints = [...finalPoints, ...neighborPoints];
      }
    }

    setSelectedPoints(finalPoints);
  };

  const fetchLegendItems = async (coordinator: any) => {
    return (await coordinator.query(legendQuery(colorGrouping), { type: 'json' })) as any[];
  };

  useEffect(() => {
    // initialize data
    initializeData().then(() => {
      setIsReady(true);
    });
  }, []);

  useEffect(() => {
    // resize width and height of view based on window size
    const updateDimensions = () => {
      if (containerRef.current) {
        setContainerWidth(containerRef.current.offsetWidth);
      }
      // Calculate height: window height minus approximate offset for header/footer/margins
      const calculatedHeight = Math.max(400, window.innerHeight * 0.6);
      setEmbeddingHeight(calculatedHeight);
    };

    updateDimensions();
    window.addEventListener('resize', updateDimensions);

    return () => window.removeEventListener('resize', updateDimensions);
  }, [isReady]);

  useEffect(() => {
    if (!isReady) return;

    const refresh = async () => {
      const newLegend = await fetchLegendItems(coordinator);
      setLegendItems(newLegend);

      // Re-apply pin filter using the ORIGINAL pinGrouping column
      if (pinnedCategories.size > 0) {
        const categories = Array.from(pinnedCategories);
        const predicate =
          categories.length === 1
            ? vg.eq(pinGrouping, categories[0])
            : vg.or(...categories.map((cat) => vg.eq(pinGrouping, cat)));
        filter.update({ source: legendFilterSource, value: categories, predicate });
      }
    };

    refresh();
  }, [isReady, colorGrouping]);

  useEffect(() => {
    // fetch initial bed id and neighbors
    if (isReady && !!bedId) {
      setTimeout(async () => {
        const currentBed: any = await coordinator.query(
          `SELECT
            x, y,
            ${colorGrouping} as category,
            name as text,
            id as identifier,
            {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
           FROM data
           WHERE id = ${sqlValue(bedId)}`,
          { type: 'json' },
        );
        if (!currentBed || currentBed.length === 0) return;
        setInitialPoint(currentBed[0]);
        setTooltipPoint(currentBed[0]);

        if (showNeighbors && neighborIDs && neighborIDs.length > 0) {
          const neighborPoints: any = await coordinator.query(
            `SELECT
              x, y,
              ${colorGrouping} as category,
              name as text,
              id as identifier,
              {'Description': description, 'Assay': assay, 'Cell Line': cell_line, 'Cell Type': cell_type} as fields
             FROM data
             WHERE id IN (${sqlValues(neighborIDs)})`,
            { type: 'json' },
          );
          setSelectedPoints([currentBed[0], ...neighborPoints]);
        } else if (showNeighbors && enableUpload) {
          setSelectedPoints([currentBed[0]]);
        } else {
          setSelectedPoints([currentBed[0]]);
        }
      }, 200);
    }
  }, [isReady, bedId, coordinator, colorGrouping, showNeighbors, neighborIDs]);

  return (
    <>
      <div className='row mt-2 pt-1'>
        {enableUpload && (
          <div className='col-12'>
            <div className='d-flex align-items-start justify-content-between'></div>
          </div>
        )}
      </div>
      {isReady ? (
        <div className='row mb-4 g-2'>
          <div className='col-sm-10'>
            <div className='card mb-2 border overflow-hidden'>
              <div className='card-header text-xs fw-bolder border-bottom d-flex justify-content-between align-items-center'>
                <span>Region Embeddings</span>
                <button
                  className='btn btn-secondary btn-xs ms-auto'
                  onClick={handleUploadClick}
                  disabled={uploadButtonText !== 'Upload BED'}
                >
                  {uploadButtonText}
                </button>
                <input
                  ref={fileInputRef}
                  className='d-none'
                  type='file'
                  accept='.bed,.gz,application/gzip,application/x-gzip'
                  onChange={handleFileUpload}
                />
                {!!uploadedFilename && (
                  <span className='btn btn-outline-secondary btn-xs ms-1' onClick={handleFileRemove}>
                    {uploadedFilename}
                    <i
                      className='bi bi-trash3-fill text-danger ms-1 cursor-pointer'
                      style={{ position: 'relative', top: '-1px' }}
                    />
                  </span>
                )}
                {!!uploadError && <span className='text-danger fw-normal ms-2'>{uploadError}</span>}
                <button
                  className='btn btn-primary btn-xs ms-1'
                  onClick={() => {
                    const bedItems = selectedPoints
                      .filter((point: any) => point.identifier !== 'custom_point')
                      .map((point: any) => ({
                        id: point.identifier,
                        name: point.text || 'No name',
                        genome: point.genome_alias || 'N/A',
                        tissue: point.annotation?.tissue || 'N/A',
                        cell_line: point.fields?.['Cell Line'] || 'N/A',
                        cell_type: point.fields?.['Cell Type'] || 'N/A',
                        description: point.fields?.Description || '',
                        assay: point.fields?.Assay || 'N/A',
                      }));

                    addMultipleBedsToCart(bedItems);
                    setAddedToCart(true);
                    setTimeout(() => {
                      setAddedToCart(false);
                    }, 500);
                  }}
                >
                  {addedToCart
                    ? 'Adding...'
                    : `Add ${selectedPoints.filter((p) => p.identifier !== 'custom_point').length} to Cart`}
                </button>
              </div>
              <div className='w-100' ref={containerRef}>
                {webglStatus.error ? (
                  <div
                    className='w-100 d-flex align-items-center justify-content-center bg-white'
                    style={{ height: embeddingHeight || 500 }}
                    ref={containerRef}
                  >
                    <span className='text-muted text-sm'>{webglStatus.error}</span>
                  </div>
                ) : (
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
                    height={embeddingHeight}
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
                      },
                    }}
                    selection={mapSelection}
                    onSelection={handlePointSelection}
                    onRangeSelection={(e) => handleRangeSelection(coordinator, e)}
                    customOverlay={cloudOverlay}
                  />
                )}
              </div>
            </div>

            <div className='card border overflow-hidden' style={{ height: `calc(100vh - ${embeddingHeight + 140}px)` }}>
              <div className='card-body table-responsive p-0'>
                <table className='table table-striped table-hover text-xs'>
                  <thead className='sticky-top'>
                    <tr className='text-nowrap'>
                      <th scope='col'>BED Name</th>
                      <th scope='col'>Assay</th>
                      <th scope='col'>Cell Line</th>
                      <th scope='col'>Cell Type</th>
                      <th scope='col'>Description</th>
                      <th scope='col'></th>
                    </tr>
                  </thead>
                  <tbody>
                    {getSortedSelectedPoints().map((point: any, index: number) => (
                      <tr
                        className='text-nowrap cursor-pointer'
                        onClick={() => centerOnPoint(point, 0.3)}
                        key={point.identifier + '_' + index}
                      >
                        <td>{point.text}</td>
                        <td>{point.fields?.Assay}</td>
                        <td>{point.fields?.['Cell Line']}</td>
                        <td>{point.fields?.['Cell Type']}</td>
                        <td>{point.fields?.Description}</td>
                        <td className='text-center' onClick={(e) => e.stopPropagation()}>
                          {point.identifier !== 'custom_point' && (
                            <a href={`/bed/${point.identifier}`} className='text-primary text-decoration-none' title='View BED page'>
                              <i className='bi bi-box-arrow-up-right' /> View
                            </a>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
          <div className='col-sm-2'>
            <div className='card mb-2 border overflow-hidden' style={{ maxHeight: `calc(50vh - 50px)` }}>
              <div className='card-header text-xs fw-bolder border-bottom d-flex justify-content-between align-items-center'>
                <span>Legend</span>
                <div className='btn-group btn-group-xs' role='group'>
                  <input
                    type='radio'
                    className='btn-check'
                    name='color_legend'
                    id='color_legend_1'
                    value='cell_line_category'
                    autoComplete='off'
                    checked={colorGrouping === 'cell_line_category'}
                    onChange={(e) => setColorGrouping(e.target.value)}
                  />
                  <label className='btn btn-outline-secondary' htmlFor={'color_legend_1'}>
                    Cell Line
                  </label>
                  <input
                    type='radio'
                    className='btn-check'
                    name='color_legend'
                    id='color_legend_2'
                    value='assay_category'
                    autoComplete='off'
                    checked={colorGrouping === 'assay_category'}
                    onChange={(e) => setColorGrouping(e.target.value)}
                  />
                  <label className='btn btn-outline-secondary' htmlFor={'color_legend_2'}>
                    Assay
                  </label>
                  <input
                    type='radio'
                    className='btn-check'
                    name='color_legend'
                    id='color_legend_3'
                    value='cell_type_category'
                    autoComplete='off'
                    checked={colorGrouping === 'cell_type_category'}
                    onChange={(e) => setColorGrouping(e.target.value)}
                  />
                  <label className='btn btn-outline-secondary' htmlFor={'color_legend_3'}>
                    Cell Type
                  </label>
                </div>
              </div>
              {legendItems?.length > 0 && (
                <div className='card-header border-bottom py-1 px-2 d-flex justify-content-between align-items-center'>
                  {pinnedCategories.size > 0 && (
                    <span className='text-xs text-muted'>{pinnedCategories.size} pinned</span>
                  )}
                  <span className='d-flex gap-1 ms-auto'>
                    {pinnedCategories.size < legendItems.length && (
                      <button
                        className='btn btn-outline-primary btn-xs'
                        onClick={() => {
                          const allCategories = new Set(legendItems.map((item: any) => item.category));
                          setPinnedCategories(allCategories);
                          setPinGrouping(colorGrouping);
                          const categories = Array.from(allCategories);
                          const predicate = vg.or(...categories.map((cat: any) => vg.eq(colorGrouping, cat)));
                          filter.update({ source: legendFilterSource, value: categories, predicate });
                          setFilterSelection(null);
                        }}
                      >
                        Pin All
                      </button>
                    )}
                    {pinnedCategories.size > 0 && (
                      <button
                        className='btn btn-outline-danger btn-xs'
                        onClick={() => {
                          setPinnedCategories(new Set());
                          setFilterSelection(null);
                          filter.update({ source: legendFilterSource, value: null, predicate: null });
                        }}
                      >
                        Unpin All
                      </button>
                    )}
                  </span>
                </div>
              )}
              <div className='card-body table-responsive p-0'>
                <table className='table table-hover text-xs mb-2'>
                  <tbody>
                    {legendItems?.map((item: any) => {
                      const isPinned = colorGrouping === pinGrouping && pinnedCategories.has(item.category);
                      const isFiltered = filterSelection?.category === item.category;
                      return (
                        <tr
                          className={`text-nowrap cursor-pointer ${isFiltered ? 'table-active' : ''} ${isPinned ? 'table-info' : ''}`}
                          onClick={() => handleLegendClick(item)}
                          key={item.category}
                        >
                          <td className='d-flex justify-content-between align-items-center' style={{ height: '30px' }}>
                            <span className='text-truncate' style={{ maxWidth: '200px' }} title={item.name}>
                              <i className='bi bi-square-fill me-3' style={{ color: categoryColors[item.category] }} />
                              {item.name}
                              {item.count != null && (
                                <span className='text-muted ms-1'>({Number(item.count).toLocaleString()})</span>
                              )}
                            </span>
                            <span className='d-flex align-items-center gap-1'>
                              {/*{isFiltered && <button className='btn btn-danger btn-xs'>Clear</button>}*/}
                              <i
                                className={`bi ${isPinned ? 'bi-pin-fill text-primary' : 'bi-pin text-muted'} cursor-pointer`}
                                title={isPinned ? 'Unpin' : 'Pin'}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  handlePinToggle(item);
                                }}
                              />
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            <EmbeddingStats
              selectedPoints={selectedPoints}
              colorGrouping={colorGrouping}
              legendItems={legendItems}
              filterSelection={filterSelection}
            />
          </div>
        </div>
      ) : (
        <div className='row mb-4'>
          <div className='col-12 d-flex align-items-center justify-content-center' style={{ minHeight: '400px' }}>
            <span>Loading...</span>
          </div>
        </div>
      )}
    </>
  );
};
