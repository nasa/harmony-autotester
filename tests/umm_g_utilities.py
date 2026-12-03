"""Utility functions for harmony-autotester pytest test suites."""

import json
from datetime import datetime
from typing import Any
from urllib import request


def get_granule_filename(granule: dict[str, Any]) -> str:
    """Extract the granule filename from the UMM RelatedUrls."""
    urls = granule['umm']['RelatedUrls']

    for item in urls:
        url = item.get('URL')

        if (
            item.get('Type') == 'GET DATA'
            and item.get('Subtype') in [None, 'DIRECT DOWNLOAD']
            and url
            and not url.endswith(('.bin', '.sha256'))
        ):
            return url.split('?')[0].rstrip('/').split('/')[-1]

    raise ValueError(
        f'Unable to find granule filename for {granule["meta"]["concept-id"]}'
    )


def get_bounding_box(granule: dict[str, Any]) -> tuple[float, float, float, float]:
    """Extract the bounding box from a granule UMM JSON response.

    Notes:
        Adopted from l2ss-py-autotest:
        https://github.com/podaac/l2ss-py-autotest/blob/9243876/tests/verify_collection.py#L246
    """
    geometry = (
        granule['umm']
        .get('SpatialExtent', {})
        .get('HorizontalSpatialDomain', {})
        .get('Geometry')
    )
    assert geometry, 'Granule has no horizontal spatial geometry'

    try:
        longitude_list: list[float] = []
        latitude_list: list[float] = []

        polygons = geometry.get('GPolygons')
        lines = geometry.get('Lines')

        if polygons:
            points = polygons[0]['Boundary']['Points']
            for point in points:
                longitude_list.append(point.get('Longitude'))
                latitude_list.append(point.get('Latitude'))

        elif lines:
            points = lines[0].get('Points')
            for point in points:
                longitude_list.append(point.get('Longitude'))
                latitude_list.append(point.get('Latitude'))

        if not longitude_list or not latitude_list:
            raise ValueError('Empty longitude or latitude list')

        north = max(latitude_list)
        south = min(latitude_list)
        west = min(longitude_list)
        east = max(longitude_list)

    except (KeyError, ValueError):
        bounding_rectangles = geometry.get('BoundingRectangles')
        assert bounding_rectangles, 'Granule has no usable spatial geometry'
        bounding_box = bounding_rectangles[0]

        north = bounding_box.get('NorthBoundingCoordinate')
        south = bounding_box.get('SouthBoundingCoordinate')
        west = bounding_box.get('WestBoundingCoordinate')
        east = bounding_box.get('EastBoundingCoordinate')

    return west, east, south, north


def generate_partial_spatial_box(
    granules: list[dict[str, Any]], output_size: float
) -> tuple[float, float, float, float]:
    """Return a bounding box for spatial subsetting tests.

    Reduce each granule bounding box to the requested output size
    by reducing each side equally
    then use the min/max extents of all reduced granules
    to create a combined spatial subset box.
    """
    boxes = [get_bounding_box(granule) for granule in granules]

    reduction_percent = (100.0 - output_size) / 2.0
    interior_boxes: list[tuple[float, float, float, float]] = [
        (
            west + (east - west) * (reduction_percent / 100.0),
            west + (east - west) * ((100.0 - reduction_percent) / 100.0),
            south + (north - south) * (reduction_percent / 100.0),
            south + (north - south) * ((100.0 - reduction_percent) / 100.0),
        )
        for west, east, south, north in boxes
    ]

    west = max(box[0] for box in interior_boxes)
    east = min(box[1] for box in interior_boxes)
    south = max(box[2] for box in interior_boxes)
    north = min(box[3] for box in interior_boxes)

    return west, east, south, north


def get_temporal_range(granule: dict[str, Any]) -> tuple[str, str]:
    """Extract the temporal range from a granule UMM JSON response."""
    temporal_extent = granule['umm']['TemporalExtent']
    range_datetime = temporal_extent.get('RangeDateTime')
    single_datetime = temporal_extent.get('SingleDateTime')

    if range_datetime:
        start_time = range_datetime.get('BeginningDateTime')
        end_time = range_datetime.get('EndingDateTime')
    elif single_datetime:
        start_time = single_datetime
        end_time = single_datetime
    else:
        raise ValueError('Unable to find temporal range')

    return start_time, end_time


def generate_near_full_temporal_range(
    granules: list[dict[str, Any]],
) -> tuple[datetime, datetime]:
    """Return the near-full temporal range for temporal subsetting tests."""
    umm_times = [get_temporal_range(granule) for granule in granules]

    obj_times: list[tuple[datetime, datetime]] = [
        (datetime.fromisoformat(start_time), datetime.fromisoformat(end_time))
        for start_time, end_time in umm_times
    ]

    reduced_times: list[tuple[datetime, datetime]] = [
        (
            start_time + (end_time - start_time) * 0.05,
            start_time + (end_time - start_time) * 0.95,
        )
        for start_time, end_time in obj_times
    ]

    start_time = min(start_time for start_time, end_time in reduced_times)
    end_time = max(end_time for start_time, end_time in reduced_times)

    return start_time, end_time


def generate_near_full_variable_subset(
    capabilities: dict[str, Any],
) -> list[str]:
    """Return a near-full variable subset for subsetting tests.

    Removes one variable from the full variable list to avoid
    requesting all variables during subsetting tests.
    """
    variables = capabilities.get('variables')

    if variables:
        return [item['name'] for item in variables[:-1]]

    return ['all']


def get_filter_variables(
    capabilities: dict[str, Any],
) -> list[str]:
    """Returns list of variables that can be used for filtering."""
    vars = []
    variables = capabilities.get('variables', None)
    if not variables:
        return vars

    # Set base cmr_url based on environment and then build CMR query based on variables
    #  in collection.
    if 'cmr.uat' in capabilities['services'][0]['href']:
        cmr_url = (
            'https://cmr.uat.earthdata.nasa.gov/search/variables.umm_json?page_size=100'
        )
    else:
        cmr_url = (
            'https://cmr.earthdata.nasa.gov/search/variables.umm_json?page_size=100'
        )
    for variable in variables:
        cmr_url += f'&concept_id={variable["href"].split("/")[-1]}'

    cmr_response = request.urlopen(cmr_url)
    cmr_results = json.loads(cmr_response.read().decode('utf-8'))
    for item in cmr_results['items']:
        umm = item.get('umm', None)
        rurl = umm.get('RelatedURLs', None)
        if rurl:
            for r in rurl:
                if r['URLContentType'] == 'VisualizationURL':
                    vars.append(umm['Name'])
    return vars
