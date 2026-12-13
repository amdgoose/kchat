import json, unittest
import native_catalog as catalog


def sample():
    tools = []
    for name in ['browser_get_images', 'image_generate', *(f'other_{n}' for n in range(100))]:
        tools.append(
            {
                'name': name,
                'toolset': 'private',
                'available': name == 'browser_get_images',
                'schema': {
                    'description': 'Download images from a page'
                    if name == 'browser_get_images'
                    else 'Another operation',
                    'parameters': {'properties': {'code': {'description': 'x' * 3000}}, 'required': ['code']},
                },
            }
        )
    return {'tools': tools}


class CatalogTests(unittest.TestCase):
    def test_nested_search_query_does_not_dump_entire_catalog(self):
        result = catalog.view(sample(), {'action': 'search', 'args': {'query': 'image download fetch'}})
        self.assertIn('browser_get_images', [t['name'] for t in result['tools']])
        self.assertLess(result['total'], 5)
        self.assertLess(len(json.dumps(result)), 4000)
        self.assertTrue(all('schema' not in t for t in result['tools']))

    def test_empty_search_reports_bad_arguments(self):
        with self.assertRaises(ValueError):
            catalog.parameters({'action': 'search'})

    def test_explicit_catalog_paginates_all_capabilities(self):
        names = []
        offset = 0
        while True:
            result = catalog.view(sample(), {'action': 'catalog', 'offset': offset, 'limit': 13})
            names.extend(t['name'] for t in result['tools'])
            if result['next_offset'] is None:
                break
            offset = result['next_offset']
        self.assertEqual(len(names), 102)
        self.assertEqual(len(set(names)), 102)

    def test_describe_preserves_full_schema_and_availability(self):
        result = catalog.view(sample(), {'action': 'describe', 'names': ['browser_get_images', 'missing']})
        self.assertEqual(result['tools'][0]['schema'], sample()['tools'][0]['schema'])
        self.assertEqual(result['not_found'], ['missing'])

    def test_top_level_query_takes_priority(self):
        result = catalog.view(sample(), {'action': 'search', 'query': 'browser_get_images', 'args': {'query': 'other'}})
        self.assertEqual(result['tools'][0]['name'], 'browser_get_images')

    def test_bad_pagination_cannot_trigger_unbounded_results(self):
        for args in ({'limit': 100000}, {'offset': -1}, {'limit': 'all'}):
            with self.assertRaises(ValueError):
                catalog.view(sample(), {'action': 'catalog', **args})


if __name__ == '__main__':
    unittest.main()
