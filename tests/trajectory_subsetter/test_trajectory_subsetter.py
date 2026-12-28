"""pytest suite for the sds/trajectory-subsetter service chain."""

from datetime import datetime
from os.path import splitext

import earthaccess
from harmony import Collection

from tests.conftest import AutotesterRequest, get_configured_variable_names
from tests.umm_g_utilities import get_temporal_range


def test_trajectory_subsetter(
    failed_tests, harmony_client, service_collection, earthaccess_login
):
    """Run a variable and temporal subset request for the Trajectory Subsetter."""
    try:
        harmony_request = None

        granules = earthaccess.search_data(
            collection_concept_id=service_collection['concept_id'], count=1
        )
        assert granules, 'The collection has no granules'

        # Request the full temporal extent of the granule.
        start_time, stop_time = map(
            datetime.fromisoformat, get_temporal_range(granules[0])
        )

        # Request up to two configured variables (all variables if none are configured).
        variables = get_configured_variable_names(
            harmony_client, service_collection['concept_id']
        )[0:2]

        harmony_request = AutotesterRequest(
            collection=Collection(id=service_collection['concept_id']),
            granule_id=[granules[0]['meta']['concept-id']],
            temporal={'start': start_time, 'stop': stop_time},
            variables=variables,
            format='application/x-hdf',
        )

        # Submit the job and get the JSON output once completed
        harmony_job_id = harmony_client.submit(harmony_request)
        result_json = harmony_client.result_json(harmony_job_id)

        # Check the response was successful
        assert result_json['status'] == 'successful', (
            f'Harmony request failed:\n\n{result_json["message"]}'
        )

        # Check the result is a subsetted file
        ensure_correct_files_created(result_json['links'], result_json['message'])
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


def ensure_correct_files_created(harmony_result_json_links: list[dict], message: str):
    """Check the output file.

    There should be one output data file with the `_subsetted` suffix. The
    Trajectory Subsetter keeps the extension of the input granule.

    """
    data_links = [link for link in harmony_result_json_links if link['rel'] == 'data']
    assert len(data_links) == 1, (
        f'Expected 1 data link, but found {len(data_links)}:\n\n{message}'
    )

    assert splitext(data_links[0]['href'])[0].endswith('_subsetted'), (
        f'Data link is not a subsetted file:\n\n{data_links[0]["href"]}'
    )
