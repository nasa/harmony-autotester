"""Variable utility functions for harmony-autotester pytest test suites."""

from typing import Any
from urllib.parse import urlsplit

import requests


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


def get_visualization_variable(
    capabilities: dict[str, Any],
) -> str:
    """Returns the name of a collection's visualization variable."""
    visualization_variable = None
    collection_variables = capabilities.get('variables', [])
    if len(collection_variables) == 0:
        return visualization_variable

    # Create CMR Search URL to get varaiables
    res = urlsplit(capabilities['services'][0]['href'])
    cmr_root = f'{res.scheme}://{res.netloc}'
    cmr_url = f'{cmr_root}/search/variables.umm_json?page_size=100'

    query_params = {
        'concept_id': [
            variable['href'].split('/')[-1] for variable in collection_variables
        ]
    }

    cmr_response = requests.get(cmr_url, params=query_params)

    if cmr_response.ok:
        cmr_results = cmr_response.json()

        for item in cmr_results['items']:
            umm = item.get('umm', None)
            for related_url in item.get('umm', {}).get('RelatedURLs', []):
                if related_url['URLContentType'] == 'VisualizationURL':
                    return umm['Name']
    else:
        print('CMR query for visualization variables failed')
    return visualization_variable
