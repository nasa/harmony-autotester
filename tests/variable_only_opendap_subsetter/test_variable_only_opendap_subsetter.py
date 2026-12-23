"""pytest suite for the variable-only-opendap-subsetter service chain."""

import earthaccess
from harmony import Collection

from tests.conftest import (
    AutotesterRequest,
    check_result_service_name,
    check_result_status,
    get_configured_variable_names,
)


def test_variable_only_opendap_subsetter(
    failed_tests, harmony_client, service_collection, earthaccess_login
):
    """Run a variable subset request for variable-only-opendap-subsetter."""
    try:
        harmony_request = None

        granules = earthaccess.search_data(
            collection_concept_id=service_collection['concept_id'], count=1
        )
        assert granules, 'The collection has no granules'

        # Request up to two configured variables.
        variables = get_configured_variable_names(
            harmony_client, service_collection['concept_id']
        )[0:2]

        # The VOSS chain is associated with the collection and yet no variables
        # have been configured.
        assert variables != ['all'], (
            'The collection has no configured variables (UMM-Var) to subset'
        )

        harmony_request = AutotesterRequest(
            collection=Collection(id=service_collection['concept_id']),
            granule_id=[granules[0]['meta']['concept-id']],
            variables=variables,
            format='application/netcdf',
        )

        # Submit the job and get the JSON output once completed
        harmony_job_id = harmony_client.submit(harmony_request)
        result_json = harmony_client.result_json(harmony_job_id)

        # Check request success and that the correct service was called
        check_result_service_name('variable-only-opendap-subsetter', result_json)
        check_result_status(result_json)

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

    There should be one output data file with the HOSS subsetting suffix
    `_subsetted.nc4`.

    """
    data_links = [link for link in harmony_result_json_links if link['rel'] == 'data']
    assert len(data_links) == 1, (
        f'Expected 1 data link, but found {len(data_links)}:\n\n{message}'
    )

    assert data_links[0]['href'].endswith('_subsetted.nc4'), (
        f'Data link is not a subsetted NetCDF-4 file:\n\n{data_links[0]["href"]}'
    )
