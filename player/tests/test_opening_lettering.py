import base64
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import opening_lettering as lettering


class OpeningLetteringTests(unittest.TestCase):
    def test_15_reviewed_editions_keep_panel_and_text_order(self):
        self.assertEqual(len(lettering.BOOKS), 15)
        self.assertEqual(len({value['slug'] for value in lettering.BOOKS.values()}), 15)
        for value in lettering.BOOKS.values():
            self.assertEqual(value['pageId'], 'P01')
            self.assertEqual(len(value['panels']), 5)
            edges = value['edges']
            self.assertEqual(edges[0], 0)
            self.assertEqual(edges[-1], value['size'][1])
            self.assertTrue(all(a < b for a,b in zip(edges,edges[1:])))
            for panel in value['panels']:
                for line in panel:
                    self.assertEqual(' '.join(line['text'].split()), ' '.join(line['lines']))

    def test_art_embeds_original_bytes_and_missing_text_only_is_visibly_added(self):
        stream = io.BytesIO()
        Image.new('RGB',(128,128),'purple').save(stream,format='PNG')
        original = stream.getvalue()
        page = {'id':'P01','rows':[{'panels':[{'text':'One > two'}, {'text':'Already present'}]}]}
        source = {'id':'local-author-id','pages':[page]}
        data = {
            'slug': 'fixture', 'pageId': 'P01',
            'scriptSha256': lettering.script_digest(page),
            'size': [128,128],
            'edges': [0,63,128],
            'artSha256': hashlib.sha256(original).hexdigest(),
            'panels': [[{'speaker': 'A & B', 'text': 'One > two', 'kind':'speech','lines':['One > two']}],
                       [{'speaker':'Narrator','text':'Already present','kind':'caption','lines':['Already present'],'typeset':False}]],
        }
        with tempfile.TemporaryDirectory() as directory, patch.dict(lettering.BOOKS, {data['slug']:data}):
            path = Path(directory)/'original.png'
            path.write_bytes(original)
            self.assertIsNone(lettering.edition(source,'P02-A','fixture'))
            self.assertEqual(lettering.edition(source,'P01','fixture'),data)
            self.assertEqual(lettering.edition({**source,'id':'imported-id'},'P01','fixture'),data)
            mismatch={**source,'pages':[{'id':'P01','rows':[{'panels':[{'text':'different dialogue'}]}]}]}
            self.assertIsNone(lettering.edition(mismatch,'P01','fixture'))
            svg = lettering.render(data,path)
            self.assertEqual(path.read_bytes(), original)
            node = ElementTree.fromstring(svg)
            image = node.find('.//{*}image')
            self.assertEqual(base64.b64decode(image.attrib['href'].split(',')[1]),original)
            self.assertIn('One > two', ''.join(node.itertext()))
            self.assertNotIn('Already present', ''.join(node.itertext()))
            self.assertEqual(lettering.transcript(data)[1][0]['text'],'Already present')
            path.write_bytes(b'unexpected asset')
            self.assertIsNone(lettering.render(data,path))
