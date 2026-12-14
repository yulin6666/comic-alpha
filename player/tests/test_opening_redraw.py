"""Only the approved public P01 may use replacement art."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
import app
import featured
import opening_lettering
import opening_redraw
import storage


def digest(data):
    return hashlib.sha256(data).hexdigest()


class RedrawTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {
            'PANELPLAY_DATA_DIR': temp.name, 'PANELPLAY_MODE': 'hosted',
            'PANELPLAY_PUBLIC_URL': 'http://localhost', 'PANELPLAY_SESSION_SECRET': 's'*40,
            'PANELPLAY_ADMIN_PASSWORD': 'admin-password-test', 'OPENAI_API_KEY': 'dummy'
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.client = app.create_app().test_client()
        self.slug = 'cheap-ex'
        self.url = '/api/stories/cheap-ex/pages/P01/image'
        self.source = {'id':'sb_'+'b'*24, 'title':featured.FEATURED_TITLE,
                       'pages':[{'id':'P01','rows':[{'panels':[{'text':'fixture'}]}]}],
                       'originals':{'0':'page-1.png'},
                       'interaction':{'pageIds':['P01'], 'startPageId':'P01',
                                      'nodes':{'P01':{'choices':[]}}}}
        self.original = storage.folder('storyboards', self.source['id']) / 'page-1.png'
        self.original.parent.mkdir(parents=True)
        storage.atomic_json(self.original.parent / "storyboard.json", self.source)
        Image.new('RGB',(80,120),'red').save(self.original)
        self.png = self.original.read_bytes()
        stream = io.BytesIO()
        Image.new('RGB',(80,120),'blue').save(stream,format='WEBP')
        self.webp = stream.getvalue()
        self.asset = self.root / 'cheap-ex.webp'
        self.asset.write_bytes(self.webp)
        self.manifest = self.root / 'manifest.json'
        hashes = {'artSha256':digest(self.png),
                  'scriptSha256':opening_lettering.script_digest(self.source['pages'][0])}
        self.entry = dict(hashes, approved=True, model='fixture', renderSha256=digest(self.webp))
        self.edition = dict(hashes, slug=self.slug, pageId='P01', size=[80,120],
                            edges=[0,120], panels=[[]])
        for mock in [patch.object(featured,'book',return_value=self.source),
                     patch.object(opening_redraw,'ROOT',self.root),
                     patch.dict(opening_lettering.BOOKS,{self.slug:self.edition})]:
            mock.start()
            self.addCleanup(mock.stop)
        self.publish()

    def publish(self, **overrides):
        self.manifest.write_text(json.dumps({'version':1,'renders':{self.slug:{**self.entry,**overrides}}}))

    def test_public_endpoints_only_and_no_gzip_for_webp(self):
        for path in (self.url, '/api/episode/pages/P01/image'):
            with self.client.get(path,headers={'Accept-Encoding':'gzip'}) as response:
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.mimetype,'image/webp')
                self.assertEqual(response.data,self.webp)
                self.assertEqual(response.headers['X-Content-Type-Options'],'nosniff')
                self.assertNotIn('Content-Encoding',response.headers)
                self.assertEqual(response.headers['X-Opening-Art'],'approved-ai-redraw')
        with self.client.get('/api/stories/cheap-ex/cover') as response:
            self.assertEqual(response.data,self.png)
        self.assertEqual(self.client.get(self.url.replace('P01','P02')).status_code,404)
        self.assertEqual(self.original.read_bytes(),self.png)
        self.assertEqual(featured.image('P01',self.slug),self.original)

    def test_missing_unapproved_invalid_or_replaced_data_falls_back(self):
        def fallback():
            with self.client.get(self.url) as response:
                self.assertEqual(response.mimetype,'image/svg+xml')
                self.assertNotIn('X-Opening-Art',response.headers)
        for changes in ({'approved':False},{'model':''},{'scriptSha256':'0'*64},
                        {'artSha256':'0'*64},{'renderSha256':'0'*64}):
            self.publish(**changes)
            fallback()
        self.manifest.write_text('bad')
        fallback()
        self.manifest.unlink()
        fallback()
        self.publish()
        with self.client.get(self.url) as response:
            self.assertEqual(response.data,self.webp)
        self.asset.write_bytes(self.png)
        fallback()
        self.publish(renderSha256=digest(self.png))
        fallback()
        self.asset.unlink()
        fallback()
        self.asset.symlink_to(self.original)
        fallback()
        self.assertIsNone(opening_redraw.approved(dict(self.edition,slug='../cheap-ex'), self.original))

    def test_wrong_source_falls_back_to_current_original_not_outdated_svg(self):
        self.source['pages'][0]['rows'][0]['panels'][0]['text']='revised'
        with self.client.get(self.url) as response:
            self.assertEqual(response.data,self.png)
        self.source['pages'][0]['rows'][0]['panels'][0]['text']='fixture'
        Image.new('RGB',(80,120),'green').save(self.original)
        with self.client.get(self.url) as response:
            self.assertEqual(response.data,self.original.read_bytes())
