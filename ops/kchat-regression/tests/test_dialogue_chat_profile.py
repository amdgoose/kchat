import secrets, time, unittest
import test_features
import app as a
import video_sequences as v


class DialogueChat(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def tearDown(self):
        with a.db() as db:
            db.execute(
                "UPDATE video_sequence_jobs SET state='cancelled' WHERE owner=? AND state IN ('queued','generating','merging','validating','cancel_requested')",
                (self.owner,),
            )

    def session(self, text):
        sid = secrets.token_hex(16)
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, 'dialogue-' + sid, 'QA', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', text, '[]', time.time()),
            )
        return sid

    def test_verbatim_plan_is_saved_and_context_is_not_a_duration_conflict(self):
        sid = self.session('Une vidéo parlante de 14 secondes avec raccord à 7 secondes.')
        text = 'La voix reste identique, même au raccord.'
        args = {
            'prompt': 'The same man talking in a studio',
            'duration_seconds': 14,
            'use_previous_image': False,
            'dialogue_text': text,
            'dialogue_language': 'fr',
        }
        result = v.start(args, 'dialogue-' + sid)
        row = v.get(result['id'])
        self.assertEqual(row['dialogue_text'], text)
        self.assertEqual(row['dialogue_language'], 'fr')
        self.assertEqual(row['duration'], 14)
        self.assertEqual(v.start(args, 'dialogue-' + sid)['id'], result['id'])

    def test_speaking_cannot_silently_fall_back_to_independent_speech(self):
        sid = self.session('Une vidéo parlante de 14 secondes.')
        with self.assertRaisesRegex(ValueError, 'dialogue_text'):
            v.start(
                {'prompt': 'The same man speaks', 'duration_seconds': 14, 'use_previous_image': False},
                'dialogue-' + sid,
            )

    def test_old_quality_interruption_is_resumable_but_not_falsely_ready(self):
        sid = self.session('Une vidéo de 14 secondes.')
        result = v.start({'prompt': 'A river with water sounds', 'use_previous_image': False}, 'dialogue-' + sid)
        v.finish_error(result['id'], 'failed', 'DIALOGUE_MISMATCH: omitted words')
        row = v.get(result['id'])
        self.assertTrue(v.public(row)['resumable'])
        self.assertIsNone(row['file_id'])
        self.assertNotIn('prête', v.message(row, 'failed'))
        resumed = v.tool({'action': 'resume', 'job': row['id']}, 'dialogue-' + sid)
        self.assertEqual(resumed['state'], 'queued')
        self.assertEqual(resumed['id'], row['id'])
