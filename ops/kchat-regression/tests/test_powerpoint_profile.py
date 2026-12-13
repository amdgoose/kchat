import contextlib, hashlib, io, json, sqlite3, tempfile, unittest, zipfile
from pathlib import Path
from unittest.mock import patch
import powerpoint_templates as p
import runtime_checkpoint as checkpoint

ROOT = Path(__file__).parent


def fixture(slides=0, generic=False, logo=True, width=12192000, layout=None, body_count=0):
    """Small relationship graph for structural tests; no private brand assets."""
    ns = p.P
    r = p.R
    relns = 'http://schemas.openxmlformats.org/package/2006/relationships'

    def rels(items):
        return (
            '<Relationships xmlns="'
            + relns
            + '">'
            + ''.join(f'<Relationship Id="{key}" Target="{target}" Type="test"/>' for key, target in items)
            + '</Relationships>'
        )

    label = layout or ('Generic' if generic else 'Couverture')
    parts = {
        '[Content_Types].xml': f'<Types xmlns="{p.CT}"><Override PartName="/ppt/presentation.xml" ContentType="{p.PPT_MAIN}"/></Types>',
        'ppt/presentation.xml': f'<p:presentation xmlns:p="{ns}" xmlns:r="{r}"><p:sldMasterIdLst><p:sldMasterId r:id="m"/></p:sldMasterIdLst><p:sldSz cx="{width}" cy="6858000"/><p:sldIdLst>'
        + ''.join(f'<p:sldId r:id="s{i}"/>' for i in range(slides))
        + '</p:sldIdLst></p:presentation>',
        'ppt/_rels/presentation.xml.rels': rels(
            [('m', 'slideMasters/slideMaster1.xml')] + [(f's{i}', f'slides/slide{i + 1}.xml') for i in range(slides)]
        ),
        'ppt/slideMasters/slideMaster1.xml': f'<p:sldMaster xmlns:p="{ns}" xmlns:r="{r}"><p:sldLayoutIdLst><p:sldLayoutId r:id="l"/></p:sldLayoutIdLst></p:sldMaster>',
        'ppt/slideMasters/_rels/slideMaster1.xml.rels': rels(
            [('l', '../slideLayouts/slideLayout1.xml'), ('logo', '../media/logo.png')]
        ),
        'ppt/slideLayouts/slideLayout1.xml': f'<p:sldLayout xmlns:p="{ns}"><p:cSld name="{label}"/></p:sldLayout>',
        'ppt/slideLayouts/_rels/slideLayout1.xml.rels': rels([('m', '../slideMasters/slideMaster1.xml')]),
    }
    if logo:
        parts['ppt/media/logo.png'] = b'original-style-resource'
    for i in range(slides):
        bodies = ''.join(
            f'<p:sp><p:nvSpPr><p:nvPr><p:ph type="body"/></p:nvPr></p:nvSpPr><p:txBody><a:p><a:r><a:t>Column {j}</a:t></a:r></a:p></p:txBody></p:sp>'
            for j in range(body_count)
        )
        parts[f'ppt/slides/slide{i + 1}.xml'] = (
            f'<p:sld xmlns:p="{ns}" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>{bodies}</p:spTree></p:cSld></p:sld>'
        )
        parts[f'ppt/slides/_rels/slide{i + 1}.xml.rels'] = rels([('l', '../slideLayouts/slideLayout1.xml')])
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w') as z:
        for name, value in parts.items():
            z.writestr(name, value)
    return out.getvalue()


class Templates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.DATA = Path(self.tmp.name)
        (self.DATA / 'files').mkdir()
        self.path = self.DATA / 'accounts.sqlite3'
        with self.db() as c:
            c.executescript(
                'CREATE TABLE sessions(id TEXT PRIMARY KEY, owner TEXT);CREATE TABLE users(id TEXT PRIMARY KEY);CREATE TABLE files(id TEXT PRIMARY KEY);INSERT INTO sessions VALUES ("chat","owner");'
            )
        p.init(self)
        real = (ROOT / 'AMD1.pptx').is_file() and (ROOT / 'lab/comparatif_mi355x_b200_AMD1.pptx').is_file()
        source = (ROOT / 'AMD1.pptx').read_bytes() if real else fixture()
        self.good = (ROOT / 'lab/comparatif_mi355x_b200_AMD1.pptx').read_bytes() if real else fixture(3)
        self.bad = (ROOT / 'failed.pptx').read_bytes() if real else fixture(3, generic=True)
        meta, data = p.inspect(source, 'AMD1.pptx')
        self.meta = meta
        (self.DATA / 'files' / 'source').write_bytes(data)
        with self.db() as c:
            c.execute(
                'INSERT INTO powerpoint_templates VALUES (?,?,?,?,?,?,?,?,?,?)',
                ('amd', 'owner', 'AMD1', 'amd1', 'source', 'source', None, json.dumps(meta), 1, 1),
            )
            c.execute(
                'INSERT INTO powerpoint_templates VALUES (?,?,?,?,?,?,?,?,?,?)',
                ('other', 'other-owner', 'SECRET2', 'secret2', 'source', 'source', None, json.dumps(meta), 1, 1),
            )

    @contextlib.contextmanager
    def db(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def owned_session(self, sid, owner):
        with self.db() as c:
            if not c.execute('SELECT 1 FROM sessions WHERE id=? AND owner=?', (sid, owner)).fetchone():
                raise ValueError('Wrong owner')

    def test_exact_comparison_request_selects_amd1(self):
        text = 'Fait moi un PowerPoint avec le template amd1 sur un comparatif entre l’AMD mi355x et la nvidia b200'
        result = p.context(self, 'owner', 'chat', text)
        self.assertIn('SÉLECTIONNÉ', result)
        self.assertEqual(p.selected(self, 'owner', 'chat')['name'], 'AMD1')
        self.assertIn('open_presentation', result)

    def test_template_comparison_does_not_select(self):
        p.context(self, 'owner', 'chat', 'Compare les templates avec AMD1 et les autres modèles')
        self.assertIsNone(p.selected(self, 'owner', 'chat'))

    def test_unknown_and_private_templates_are_not_selected(self):
        for label in ['UNKNOWN', 'SECRET2']:
            result = p.context(self, 'owner', 'chat', 'Fais un PowerPoint avec le template ' + label)
            self.assertIn('INTROUVABLE', result)
            self.assertIn('disponibles : ["AMD1"]', result)
            self.assertIsNone(p.selected(self, 'owner', 'chat'))

    def test_explicit_removal_and_selection_only(self):
        p.context(self, 'owner', 'chat', 'utilise AMD1')
        self.assertIsNotNone(p.selected(self, 'owner', 'chat'))
        p.context(self, 'owner', 'chat', 'Fais une présentation sans template')
        self.assertIsNone(p.selected(self, 'owner', 'chat'))

    def test_real_roundtrip_passes_generic_output_fails(self):
        p.choose(self, 'owner', 'chat', 'amd')
        with patch.object(p.account, 'db', self.db), patch.object(p.account, 'DATA', self.DATA):
            good = p.validate_delivery('owner', 'chat', self.good)
            self.assertGreaterEqual(good['slides'], 3)
            with self.assertRaisesRegex(ValueError, 'non appliqué'):
                p.validate_delivery('owner', 'chat', self.bad)

    def test_missing_logo_rejected_even_if_layout_name_is_correct(self):
        p.choose(self, 'owner', 'chat', 'amd')
        out = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(self.good)) as source, zipfile.ZipFile(out, 'w') as target:
            for name in source.namelist():
                if not name.startswith('ppt/media/'):
                    target.writestr(name, source.read(name))
        with patch.object(p.account, 'db', self.db), patch.object(p.account, 'DATA', self.DATA):
            with self.assertRaisesRegex(ValueError, 'non appliqué'):
                p.validate_delivery('owner', 'chat', out.getvalue())

    def test_blank_and_generic_layout_calls_blocked(self):
        p.choose(self, 'owner', 'chat', 'amd')
        with patch.object(p.account, 'db', self.db):
            for target, args in [('new_presentation', {}), ('add_slide', {'layout': 'titleAndContent'})]:
                with self.assertRaises(ValueError):
                    p.guard_craft(
                        'owner',
                        'chat',
                        'mcp__kchat_craft__craft_call_tool',
                        {'app': 'deckcraft', 'tool': target, 'arguments': args},
                    )

    def test_other_owner_cannot_apply_private_template(self):
        p.choose(self, 'owner', 'chat', 'amd')
        with patch.object(p.account, 'db', self.db):
            self.assertIsNone(p.validate_delivery('other-owner', 'chat', self.bad))

    def test_empty_comparison_columns_cannot_be_delivered(self):
        meta, data = p.inspect(fixture(layout='Deux colonnes'), 'columns.pptx')
        (self.DATA / 'files/source').write_bytes(data)
        with self.db() as db:
            db.execute('UPDATE powerpoint_templates SET metadata=? WHERE id=?', (json.dumps(meta), 'amd'))
        p.choose(self, 'owner', 'chat', 'amd')
        with patch.object(p.account, 'db', self.db), patch.object(p.account, 'DATA', self.DATA):
            for count in [0, 1]:
                with self.assertRaisesRegex(ValueError, 'colonne vide'):
                    p.validate_delivery('owner', 'chat', fixture(1, layout='Deux colonnes', body_count=count))
            self.assertEqual(
                p.validate_delivery('owner', 'chat', fixture(1, layout='Deux colonnes', body_count=2))['slides'], 1
            )

    def test_read_only_mcp_calls_skip_checkpoint_but_edits_do_not(self):
        for name in checkpoint.CRAFT_DISCOVERY:
            self.assertFalse(checkpoint.needed('native', {'name': name, 'args': {}}, {}))
        for target in ['inspect_document', 'get_text']:
            self.assertFalse(
                checkpoint.needed(
                    'native',
                    {'name': 'mcp__kchat_craft__craft_call_tool', 'args': {'app': 'deckcraft', 'tool': target}},
                    {},
                )
            )
        for target in ['add_slide', 'save_presentation', 'export', 'run_command']:
            self.assertTrue(
                checkpoint.needed(
                    'native',
                    {'name': 'mcp__kchat_craft__craft_call_tool', 'args': {'app': 'deckcraft', 'tool': target}},
                    {},
                )
            )
        self.assertTrue(checkpoint.needed('native', {'name': 'terminal', 'args': {}}, {}))


if __name__ == '__main__':
    unittest.main()
