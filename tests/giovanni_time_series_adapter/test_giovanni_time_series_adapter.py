"""pytest suite for the giovanni-time-series-adapter service chain."""

import os
from datetime import datetime, timedelta, timezone

import pytest
import requests
from harmony import WKT, Collection

from tests.conftest import AutotesterRequest

GIOVANNI_METADATA_URLS = {
    'production': 'https://api.giovanni.earthdata.nasa.gov/get_metadata_json',
    'UAT': 'https://api.giovanni.uat.earthdata.nasa.gov/get_metadata_json',
}

MEDITOR_DOCUMENTS_URL = (
    'https://lb.gesdisc.eosdis.nasa.gov/meditor/api/models/'
    'Variable%20Test%20Cases%20For%20Cloud%20Giovanni/documents'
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
def time_series_titles() -> dict[str, str]:
    """Get the titles of all mEditor time series test case documents.

    Titles are keyed by their upper case form, because they do not always
    match the case of the collection short name, e.g. OMSO2E_003 for OMSO2e.
    This is retrieved once per `pytest-xdist` worker, not once per collection.

    """
    response = requests.get(MEDITOR_DOCUMENTS_URL, timeout=10)
    response.raise_for_status()
    return {
        document['title'].upper(): document['title'] for document in response.json()
    }


def test_giovanni_time_series_adapter(
    failed_tests,
    harmony_client,
    service_collection,
    giovanni_variables,
    time_series_titles,
):
    """Request a time series at a single point and make sure it is successful.

    The data field ID comes from the Giovanni configured variables, and the
    point and time range come from the first MATCH test case in the mEditor
    time series test case document for the collection. That document is
    titled with the collection short name and version, with any "." in the
    version replaced by "_". The time range is shortened to at most 31 days to
    keep the request small.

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

        version = service_collection['version'].replace('.', '_')
        title = f'{service_collection["short_name"]}_{version}'.upper()
        assert title in time_series_titles, (
            f'There is no mEditor time series test case document titled {title}'
        )

        test_cases = [
            test_case
            for test_case in get_test_cases(time_series_titles[title])
            if test_case['expected'] == 'MATCH'
        ]
        assert test_cases, f'The mEditor document {title} has no MATCH test cases'

        harmony_request = AutotesterRequest(
            collection=Collection(id=service_collection['concept_id']),
            variables=[data_field_ids[0]],
            spatial=WKT(f'POINT ({test_cases[0]["lon"]} {test_cases[0]["lat"]})'),
            temporal=get_temporal_range(test_cases[0]),
            format='text/csv',
        )

        # Submit the job and get the JSON output once completed
        harmony_job_id = harmony_client.submit(harmony_request)
        result_json = harmony_client.result_json(harmony_job_id)

        # Check the response was successful
        assert result_json['status'] == 'successful', (
            f'Harmony request failed:\n\n{result_json["message"]}'
        )

        # Check the result links to a Giovanni time series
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


def get_test_cases(title: str) -> list[dict]:
    """Get the test cases from a single mEditor time series document."""
    response = requests.get(f'{MEDITOR_DOCUMENTS_URL}/{title}', timeout=10)
    response.raise_for_status()
    return response.json()['test_cases']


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

    There should be one data link, to the Giovanni time series endpoint.

    """
    data_links = [link for link in harmony_result_json_links if link['rel'] == 'data']
    assert len(data_links) == 1, f'Expected 1 data link, but found {len(data_links)}'

    assert '/proxy-timeseries?' in data_links[0]['href'], (
        f'Data link is not a Giovanni time series:\n\n{data_links[0]["href"]}'
    )
