import unittest, xml.etree.ElementTree as ET
from gpu_profiler_charts import roofline_svg


class RooflinePointMetadataTests(unittest.TestCase):
    def report(self):
        p = {
            'gpu': 0,
            'name': 'kernel<unsafe & "quoted">',
            'duration_ns': 1000000,
            'calls': 4,
            'ops': {'BF16': 64000000},
            'traffic': {'HBM': 64000000, 'L2': 32000000, 'L1': 16000000, 'LDS': 8000000},
        }
        return {
            'full_roofline': {
                'peaks': {'0': {'MFMABF16Flops': 85000, 'HBMBw': 1400, 'L2Bw': 5000, 'L1Bw': 9000, 'LDSBw': 16000}},
                'points': [dict(p, gpu=1), p],
            }
        }

    def test_points_reference_original_report_index_and_preserve_units(self):
        root = ET.fromstring(roofline_svg(self.report()))
        points = root.findall('.//{http://www.w3.org/2000/svg}circle')
        self.assertEqual(len(points), 4)
        self.assertEqual({p.attrib['data-memory'] for p in points}, {'HBM', 'L2', 'L1', 'LDS'})
        for p in points:
            self.assertEqual(p.attrib['data-point-index'], '1')
            self.assertEqual(p.attrib['tabindex'], '0')
            self.assertEqual(p.attrib['role'], 'button')
            title = p.find('{http://www.w3.org/2000/svg}title').text
            self.assertIn('total 1.000 ms', title)
            self.assertIn('mean 250.000 us', title)
            self.assertIn('4 calls', title)
            self.assertIn('64.000 GFlops/s', title)

    def test_kernel_names_are_text_not_markup_or_attributes(self):
        report = self.report()
        report['full_roofline']['points'][1]['name'] = '</title><script>alert(1)</script><circle onload="evil">'
        root = ET.fromstring(roofline_svg(report))
        self.assertEqual(root.findall('.//{http://www.w3.org/2000/svg}script'), [])
        for node in root.iter():
            self.assertFalse(any(k.startswith('on') for k in node.attrib))
        self.assertIn('<script>', root.find('.//{http://www.w3.org/2000/svg}title').text)


if __name__ == '__main__':
    unittest.main()
