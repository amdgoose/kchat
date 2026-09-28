import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import context_usage as context
import test_features as fixtures
import app as a

class ContextTests(unittest.TestCase):
    def test_configured_limit_and_unavailable_measurement(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,'config.yaml').write_text('model:\n  default: custom-model\n  context_length: 131072\n')
            result=context.snapshot(folder)
            self.assertEqual(result['context_limit'],131072);self.assertIsNone(result['context_used'])
            with patch.object(context,'native_usage',side_effect=RuntimeError('unavailable')):
                self.assertEqual(context.snapshot(folder,'native')['context_limit'],131072)
    def test_native_anchor_and_compaction_staleness(self):
        from agent.usage_anchor import capture_usage_anchor
        messages=[{'role':'user','content':'Hello'}]
        anchor=capture_usage_anchor(1200,80,messages)
        messages.append({'role':'assistant','content':'Hi'})
        class FakeDB:
            def __init__(self,*args,**kwargs):assert kwargs['read_only'] is True
            def get_session(self,sid):return {'model':'custom'}
            def get_session_model_config_value(self,*args):return anchor
            def get_messages_as_conversation(self,sid):return messages
            def close(self):pass
        with tempfile.TemporaryDirectory() as folder,patch('hermes_state.SessionDB',FakeDB):
            Path(folder,'state.db').touch()
            result=context.native_usage(folder,'native')
            self.assertEqual(result['context_used'],1280);self.assertFalse(result['context_estimated'])
            messages.append({'role':'user','content':'Additional tokens'})
            self.assertGreater(context.native_usage(folder,'native')['context_used'],1280)
            self.assertTrue(context.native_usage(folder,'native')['context_estimated'])
            messages[0]['content']='Compacted replacement'
            self.assertIsNone(context.native_usage(folder,'native')['context_used'])

class ContextApiTests(unittest.TestCase):
    setUp=fixtures.FeatureTests.setUp
    def test_context_is_owner_scoped_and_refreshes_history(self):
        sid='context-'+self.owner
        with a.db() as c:
            c.execute('INSERT INTO sessions(id,owner,native,title,updated,stats) VALUES (?,?,?,?,?,?)',(sid,self.owner,'native-'+sid,'Context',0,json.dumps({'total_tokens':999999})))
            c.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',('other-'+self.owner,'other-'+self.owner+'@example.invalid','Other','User','',0,'not-used',0))
            c.execute('INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',('private-'+sid,'other-'+self.owner,'private-native-'+sid,'Private',0))
        value={'context_used':1280,'context_limit':131072,'context_estimated':False}
        with patch.object(context,'snapshot',return_value=value) as read:
            self.assertEqual(self.c.get('/api/sessions/'+sid+'/context').json(),value)
            self.assertEqual(self.c.get('/api/sessions/'+sid).json()['stats']['context_used'],1280)
            self.assertEqual(self.c.get('/api/sessions/'+sid).json()['stats']['total_tokens'],999999)
            before=read.call_count
            self.assertEqual(self.c.get('/api/sessions/private-'+sid+'/context').status_code,404)
            self.assertEqual(read.call_count,before)

if __name__=='__main__':unittest.main()
