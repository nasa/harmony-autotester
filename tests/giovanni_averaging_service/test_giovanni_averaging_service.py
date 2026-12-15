"""pytest suite for the giovanni-averaging-service service chain."""

import os
from datetime import datetime, timedelta, timezone

import pytest
import requests
from harmony import BBox, Collection

from tests.conftest import AutotesterRequest

GIOVANNI_METADATA_URLS = {
    'production': 'https://api.giovanni.earthdata.nasa.gov/get_metadata_json',
    'UAT': 'https://api.giovanni.uat.earthdata.nasa.gov/get_metadata_json',
}

MEDITOR_DOCUMENTS_URL = (
    'https://lb.gesdisc.eosdis.nasa.gov/meditor/api/models/'
    'Test%20Cases%20for%20Averaging%20Services/documents'
)


@pytest.fixture(scope='session')
def giovanni_variables() -> list[dict]:
    """Get all variables configured in Giovanni for the test environment.

    This is retrieved once per `pytest-xdist` worker, not once per collection.

    """
    url = GIOVANNI_METADATA_URLS[os.environ.get('EARTHDATA_ENVIRONMENT')]
    response = requests.get(url, timeout=10)
    response.raise_for_status()
    return response.json()['response']['docs']


@pytest.fixture(scope='session')
def area_average_test_cases() -> dict[str, list[dict]]:
    """Get all area MATCH averaging test cases, keyed by data field ID.

    Each test case names its Giovanni data field ID in its "data" field, which
    is used instead of the document title, as titles do not follow a single
    convention. Keys are upper case, so data field IDs are matched ignoring
    case. This is retrieved once per `pytest-xdist` worker, not once per
    collection.

    """
    response = requests.get(MEDITOR_DOCUMENTS_URL, timeout=10)
    response.raise_for_status()

    test_cases = {}
    for document in response.json():
        document_response = requests.get(
            f'{MEDITOR_DOCUMENTS_URL}/{document["title"]}', timeout=10
        )
        document_response.raise_for_status()

        for test_case in document_response.json()['test_cases']:
            if (
                'data' in test_case
                and test_case['type'] == 'area'
                and test_case['expected'] == 'MATCH'
            ):
                test_cases.setdefault(test_case['data'].upper(), []).append(test_case)

    return test_cases


def test_giovanni_averaging_service(
    failed_tests,
    harmony_client,
    service_collection,
    giovanni_variables,
    area_average_test_cases,
):
    """Request an area-averaged time series and make sure it is successful.

    The first data field ID configured in Giovanni for the collection that has
    an area MATCH test case in mEditor is used, alongside the bounding box and
    time range of its first area MATCH test case. The time range is shortened
    to at most 31 days to keep the request small.

    """
    try:
        harmony_request = None

        data_field_ids = sorted(
            variable['Variable.Id']
            for variable in giovanni_variables
            if variable['Collection.ShortName'] == service_collection['short_name']
            and variable['Collection.Version'] == service_collection['version']
        )
        assert data_field_ids, 'The collection has no variables configured in Giovanni'

        tested_data_field_ids = [
            data_field_id
            for data_field_id in data_field_ids
            if data_field_id.upper() in area_average_test_cases
        ]
        assert tested_data_field_ids, (
            'No variables in the collection have an mEditor area MATCH '
            'averaging test case'
        )

        data_field_id = tested_data_field_ids[0]
        test_case = area_average_test_cases[data_field_id.upper()][0]

        harmony_request = AutotesterRequest(
            collection=Collection(id=service_collection['concept_id']),
            variables=[data_field_id],
            spatial=BBox(
                test_case['west'],
                test_case['south'],
                test_case['east'],
                test_case['north'],
            ),
            temporal=get_temporal_range(test_case),
            format='text/csv',
            average='area',
        )

        # Submit the job and get the JSON output once completed
        harmony_job_id = harmony_client.submit(harmony_request)
        result_json = harmony_client.result_json(harmony_job_id)

        # Check the response was successful
        assert result_json['status'] == 'successful', (
            f'Harmony request failed:\n\n{result_json["message"]}'
        )

        # Check the result has a single CSV file
        ensure_correct_files_created(result_json['links'])
    except AssertionError as exception:
        # Cache error message and re-raise the AssertionError to fail the test
        url = (
            'NOT_APPLICABLE'
            if harmony_request is None
            else harmony_client.request_as_url(harmony_request)
        )

        failed_tests.append(
            {
                **service_collection,
                'error': str(exception),
                'url': url,
            }
        )
        raise
    except Exception as exception:
        # Catch other exception types and raise as an AssertionError to
        # ensure the test suite is robust against unexpected exceptions.
        # This does not cache the failure, as this should only arise from
        # systematic issues, such as connecting to Harmony, not issues specific
        # to the collection under test.
        raise AssertionError('Unexpected request failure') from exception


def get_temporal_range(test_case: dict) -> dict[str, datetime]:
    """Get the test case time range, shortened to at most 31 days.

    Times are converted to UTC without a time zone, matching the format of
    times Harmony is usually sent.

    """
    start = parse_test_case_time(test_case['starttime'])
    stop = parse_test_case_time(test_case['endtime'])
    return {'start': start, 'stop': min(stop, start + timedelta(days=31))}


def parse_test_case_time(test_case_time: str) -> datetime:
    """Convert an mEditor test case time to UTC without a time zone."""
    return (
        datetime.fromisoformat(test_case_time)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )


def ensure_correct_files_created(harmony_result_json_links: list[dict]):
    """Check the output link.

    There should be one data link, to a CSV file.

    """
    data_links = [link for link in harmony_result_json_links if link['rel'] == 'data']
    assert len(data_links) == 1, f'Expected 1 data link, but found {len(data_links)}'

    assert data_links[0]['href'].endswith('.csv'), (
        f'Data link is not a CSV file:\n\n{data_links[0]["href"]}'
    )
