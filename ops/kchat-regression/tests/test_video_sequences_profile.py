import json, secrets, time, unittest, subprocess
from unittest.mock import patch
import test_features
import app as a
import account_tools as account
import video_sequences as v
import video_requests


class VideoSequences(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self, text='Fais une vidéo de 14 secondes, sans image de départ.'):
        v.init()
        sid = secrets.token_hex(16)
        native = 'sequence-' + sid
        with a.db() as db:
            db.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'QA', time.time()),
            )
            db.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, 'user', text, '[]', time.time()),
            )
        return sid, native

    def start(self, native, **extra):
        return v.start(
            {
                'prompt': 'A calm lake with continuing water sounds',
                'duration_seconds': 14,
                'use_previous_image': False,
                **extra,
            },
            native,
        )

    def test_requested_duration_wins_and_starts_once(self):
        sid, native = self.session('Fais une vidéo de 28 secondes, sans image.')
        first = self.start(native)
        again = self.start(native, prompt='Another model retry must not replace the admitted request')
        self.assertEqual(first['duration'], 28)
        self.assertEqual(first['id'], again['id'])
        with a.db() as db:
            self.assertEqual(
                db.execute('SELECT count(*) FROM video_sequence_jobs WHERE owner=?', (self.owner,)).fetchone()[0], 1
            )

    def test_all_three_lengths_keep_hd(self):
        for seconds in [14, 21, 28]:
            sid, native = self.session(f'Create a {seconds}-second video of a lake.')
            # One active video per account; mark fixtures terminal between admissions.
            r = self.start(native, duration_seconds=seconds)
            self.assertEqual(
                (r['duration'], r['segments'], r['width'], r['height'], r['fps']),
                (seconds, seconds // 7, 1280, 768, 24),
            )
            v.change(r['id'], state='cancelled')

    def test_unsupported_duration_and_missing_reference_do_not_queue(self):
        sid, native = self.session('Fais une vidéo de 20 secondes.')
        with self.assertRaises(ValueError):
            self.start(native)
        sid, native = self.session('Anime cette image pendant 21 secondes.')
        with self.assertRaises(ValueError):
            self.start(native, use_previous_image=True)
        with a.db() as db:
            self.assertEqual(
                db.execute('SELECT count(*) FROM video_sequence_jobs WHERE owner=?', (self.owner,)).fetchone()[0], 0
            )

    def test_failed_job_resumes_without_losing_segments(self):
        sid, native = self.session()
        r = self.start(native)
        directory = v.folder(r['id'])
        (directory / 'manifest.json').write_text('{"segments":[{"canonical":"segment-0.mp4"}]}')
        (directory / 'segment-0.mp4').write_bytes(b'finished-segment')
        v.change(r['id'], state='failed', completed=1, error='fixture failure')
        resumed = v.tool({'action': 'resume', 'job': r['id']}, native)
        self.assertEqual(resumed['id'], r['id'])
        self.assertEqual(resumed['state'], 'queued')
        self.assertEqual(resumed['completed'], 1)
        self.assertEqual((directory / 'segment-0.mp4').read_bytes(), b'finished-segment')

    def test_recovery_keeps_completed_segments(self):
        sid, native = self.session()
        r = self.start(native)
        (v.folder(r['id']) / 'segment-0.mp4').write_bytes(b'checkpoint')
        v.change(r['id'], state='generating', completed=1)
        v.recover()
        self.assertEqual(v.get(r['id'])['state'], 'queued')
        self.assertEqual(v.get(r['id'])['completed'], 1)
        self.assertTrue((v.folder(r['id']) / 'segment-0.mp4').exists())

    def test_foreign_job_and_other_conversation_cannot_be_managed(self):
        sid, native = self.session()
        r = self.start(native)
        sid2, native2 = self.session('Quel est le statut ?')
        with self.assertRaises(ValueError):
            v.tool({'action': 'cancel', 'job': r['id']}, native2)
        with a.db() as db:
            with self.assertRaises(ValueError):
                v.owned(db, 'different-owner', r['id'])
        self.assertFalse((v.folder(r['id']) / 'cancel').exists())

    def test_public_progress_hides_paths_prompts_and_private_errors(self):
        sid, native = self.session()
        r = self.start(native)
        v.change(r['id'], state='failed', error='/home/private/token-secret')
        result = json.dumps(v.public(v.get(r['id'])))
        self.assertNotIn('/home', result)
        self.assertNotIn('token-secret', result)
        self.assertNotIn('calm lake', result)

    def test_completed_video_is_attached_exactly_once(self):
        sid, native = self.session()
        r = self.start(native)
        path = v.folder(r['id']) / 'final.mp4'
        path.write_bytes(b'validated fixture video')
        report = {'ok': True, 'width': 512, 'height': 768, 'fps': 24}
        v.change(r['id'], state='validating')
        v.publish(v.get(r['id']), path, report)
        v.publish(v.get(r['id']), path, report)
        with a.db() as db:
            messages = db.execute(
                "SELECT files,content FROM messages WHERE session=? AND role='assistant'", (sid,)
            ).fetchall()
            self.assertEqual(len(messages), 1)
            self.assertEqual(len(json.loads(messages[0]['files'])), 1)
        self.assertEqual(v.get(r['id'])['state'], 'completed')
        self.assertEqual((v.public(v.get(r['id']))['width'], v.public(v.get(r['id']))['height']), (512, 768))

    def test_english_completion_stays_english(self):
        sid, native = self.session('Create a 21-second video without an image.')
        r = self.start(native)
        row = v.get(r['id'])
        self.assertEqual(row['language'], 'anglais')
        self.assertIn('Your 21-second', v.message(row, 'completed'))

    def test_cancelled_job_never_publishes(self):
        sid, native = self.session()
        r = self.start(native)
        v.cancel(r['id'])
        path = v.folder(r['id']) / 'final.mp4'
        path.write_bytes(b'fixture')
        with self.assertRaises(InterruptedError):
            v.publish(v.get(r['id']), path, {'ok': True})
        with a.db() as db:
            self.assertEqual(
                db.execute('SELECT count(*) FROM account_artifacts WHERE session=?', (sid,)).fetchone()[0], 0
            )

    def test_old_quality_rejection_is_recovered_once_without_rerendering(self):
        sid, native = self.session()
        r = self.start(native)
        path = v.folder(r['id']) / 'final.mp4'
        path.write_bytes(b'owned playable fixture')
        v.change(r['id'], state='failed', completed=2, error='DIALOGUE_MISMATCH: ASR uncertainty')
        with patch.object(v, 'validate', return_value={'ok': True, 'quality_warnings': []}) as check:
            first = v.tool({'action': 'status', 'job': r['id']}, native)
            again = v.tool({'action': 'resume', 'job': r['id']}, native)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(first['file']['id'], again['file']['id'])
        self.assertEqual(first['state'], 'completed')

    def test_playable_silent_video_is_delivered_with_an_advisory(self):
        sid, native = self.session()
        r = self.start(native)
        directory = v.folder(r['id'])
        silent = directory / 'silent.mp4'
        audible = directory / 'audible.mp4'
        subprocess.run(
            [
                'ffmpeg',
                '-v',
                'error',
                '-y',
                '-f',
                'lavfi',
                '-i',
                'color=c=black:s=1280x768:r=24:d=14',
                '-f',
                'lavfi',
                '-i',
                'anullsrc=r=48000:cl=stereo',
                '-t',
                '14',
                '-c:v',
                'libx264',
                '-preset',
                'ultrafast',
                '-threads',
                '2',
                '-c:a',
                'aac',
                str(silent),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        self.assertIn('audio_inaudible', v.validate(silent, 14, (1280, 768))['quality_warnings'])
        self.assertTrue(v.validate(silent, 14, (1280, 768), audio_required=False)['ok'])
        subprocess.run(
            [
                'ffmpeg',
                '-v',
                'error',
                '-y',
                '-i',
                str(silent),
                '-f',
                'lavfi',
                '-i',
                'sine=frequency=440:sample_rate=48000:duration=14',
                '-map',
                '0:v',
                '-map',
                '1:a',
                '-c:v',
                'copy',
                '-c:a',
                'aac',
                str(audible),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        self.assertTrue(v.validate(audible, 14, (1280, 768))['ok'])
        muted = directory / 'muted.mp4'
        subprocess.run(
            ['ffmpeg', '-v', 'error', '-y', '-i', str(audible), '-map', '0:v:0', '-c:v', 'copy', '-an', str(muted)],
            check=True,
            capture_output=True,
            timeout=30,
        )
        self.assertTrue(v.validate(muted, 14, (1280, 768), audio_required=False)['ok'])
        self.assertIn('audio_inaudible', v.validate(muted, 14, (1280, 768))['quality_warnings'])
        half = directory / 'half-muted.mp4'
        subprocess.run(
            [
                'ffmpeg',
                '-v',
                'error',
                '-y',
                '-i',
                str(audible),
                '-c:v',
                'copy',
                '-af',
                'afade=t=out:st=6:d=1',
                '-c:a',
                'aac',
                str(half),
            ],
            check=True,
            capture_output=True,
            timeout=30,
        )
        report = v.validate(half, 14, (1280, 768))
        self.assertIn('audio_inaudible', report['quality_warnings'])
        v.publish(v.get(r['id']), half, report)
        row = v.get(r['id'])
        self.assertEqual(row['state'], 'completed')
        self.assertTrue(v.public(row)['file'])
        self.assertIn('audio_inaudible', v.public(row)['quality_warnings'])
        self.assertIn('À toi de juger', v.message(row, 'completed'))
        with a.db() as db:
            self.assertTrue(
                json.loads(db.execute('SELECT files FROM messages WHERE id=?', (row['message_id'],)).fetchone()[0])
            )

    def test_legacy_silent_rejection_can_resume_under_the_advisory_policy(self):
        sid, native = self.session()
        r = self.start(native)
        v.finish_error(r['id'], 'failed', 'AUDIO_SILENT: fixture')
        state = v.public(v.get(r['id']))
        self.assertTrue(state['resumable'])
        resumed = v.tool({'action': 'resume', 'job': r['id']}, native)
        self.assertEqual(resumed['id'], r['id'])
        self.assertEqual(resumed['state'], 'queued')


class DurationParsing(unittest.TestCase):
    def test_explicit_silent_video_is_respected(self):
        self.assertTrue(video_requests.wants_silence('Une vidéo de 14 secondes sans son.'))
        self.assertTrue(video_requests.wants_silence('A silent video of a lake.'))
        self.assertFalse(video_requests.wants_silence('Quiet water sounds, no speech or music.'))

    def test_french_english_and_attached_units(self):
        for text, value in [
            ('Une vidéo de 14s', 14),
            ('A 21-second video', 21),
            ('vingt-huit secondes', 28),
            ('Une fille de 14 ans', None),
        ]:
            self.assertEqual(video_requests.duration(text), value)

    def test_ambiguous_request_requires_choice(self):
        with self.assertRaises(ValueError):
            video_requests.duration('Une vidéo de 14 ou 21 secondes ? 14 secondes ou 21 secondes ?')


if __name__ == '__main__':
    unittest.main()
