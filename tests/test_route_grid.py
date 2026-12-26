import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'verify'))
from route_grid import review_routes

try:
    import scipy
except ImportError:
    scipy = None


def fixture():
    def pad(i, x):
        return dict(id=i, x=x, y=0, net='V', pad=['RECT', 24, 24], layer=1, rotation=0)
    def line(x, u):
        return dict(net='V', x1=x, x2=u, y1=0, y2=0, width=20, layer=1)
    return dict(pads=[pad('a', 0), pad('b', 200)], lines=[line(0, 100), line(100, 200)],
                regions=[dict(net='OTHER', layer=1, rings=[])], vias=[],
                review=dict(stages=[dict(distances=[dict(net='V', a='a', b='b')])]))


@unittest.skipUnless(scipy, 'optional scipy')
class RouteGrid(unittest.TestCase):
    def test_straight_and_open(self):
        d = fixture()
        path = review_routes(d)['paths'][0]
        self.assertAlmostEqual(path['mm'], 5.08)
        self.assertEqual(path['vias'], [])
        self.assertAlmostEqual(path['check_mm'], 5.08)
        d['lines'][0]['net'] = 'OTHER'
        self.assertIn('reason', review_routes(d)['paths'][0])
        d['regions'] = []
        self.assertIn('reason', review_routes(d)['paths'][0])
        d['lines'][0]['net'] = 'V'
        partial = review_routes(d)
        self.assertTrue(partial['reason'])
        self.assertAlmostEqual(partial['paths'][0]['mm'], 5.08)

    def test_layer_change(self):
        d = fixture()
        d['lines'][1]['layer'] = d['pads'][1]['layer'] = 2
        self.assertIn('reason', review_routes(d)['paths'][0])
        via = dict(x=100, y=0, net='V', diameter=30, hole=10, viaType=0, id='v')
        d['vias'].append(via)
        self.assertEqual(review_routes(d)['paths'][0]['vias'], ['v'])
        via['net'] = 'OTHER'
        self.assertIn('reason', review_routes(d)['paths'][0])

    def test_ring_and_cutout(self):
        d = fixture()
        d['lines'] = []
        rings = [[[-15,-60],[215,-60],[215,60],[-15,60]],[[50,-42],[150,-42],[150,42],[50,42]]]
        d['regions'] = [dict(net='V', layer=1, rings=rings)]
        p = review_routes(d)['paths'][0]
        self.assertGreater(p['mm'], p['direct'])
        self.assertTrue(all(not (51 < x < 149 and -41 < y < 41) for x, y, _ in p['pts']))
        d['pads'][0]['rotation'] = 17
        self.assertIn('reason', review_routes(d)['paths'][0])
