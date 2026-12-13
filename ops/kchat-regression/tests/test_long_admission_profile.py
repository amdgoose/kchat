import secrets, time, unittest
from unittest.mock import patch
import test_features
import app as a
import video_sequences as v


class LongAdmission(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def tearDown(self):
        with a.db() as db:
            db.execute(
                "UPDATE video_sequence_jobs SET state='cancelled' WHERE owner=? AND state='queued'", (self.owner,)
            )

    def session(self, text):
        sid = secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'long-' + sid, 'QA', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', text, '[]', time.time()),
            )
        return sid

    def test_human_verbatim_script_is_authoritative_for_twenty_segments(self):
        text = 'La voix et le visage restent identiques pendant cette longue démonstration.'
        sid = self.session('Fais une vidéo parlante de 140 secondes. Il dit mot pour mot : «' + text + '»')
        result = v.start(
            {
                'duration_seconds': 140,
                'prompt': 'A fixed studio shot of a speaking man',
                'use_previous_image': False,
                'dialogue_text': 'Wrong model paraphrase',
                'dialogue_language': 'fr',
            },
            'long-' + sid,
        )
        self.assertEqual(result['segments'], 20)
        self.assertEqual(result['duration'], 140)
        self.assertEqual(v.get(result['id'])['dialogue_text'], text)
        self.assertEqual((result['width'], result['height'], result['fps']), (1280, 768, 24))

    def test_space_is_reserved_for_the_final_hd_video_before_queuing(self):
        sid = self.session('Une vidéo de 140 secondes avec des sons de rivière.')
        with patch.object(v.account, 'occupied', return_value=400_000_000):
            with self.assertRaisesRegex(ValueError, 'Mo'):
                v.start(
                    {'duration_seconds': 140, 'prompt': 'A river with water sounds', 'use_previous_image': False},
                    'long-' + sid,
                )
