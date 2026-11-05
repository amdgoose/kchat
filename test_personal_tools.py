from datetime import datetime,timedelta,timezone
import json
import socket
import time
import unittest
from unittest.mock import patch
import test_account_tools
import account_tools as account
import personal_tools as p
import public_proxy
import app as a


class PersonalTests(unittest.TestCase):
    setUp=test_account_tools.AccountToolTests.setUp
    session=test_account_tools.AccountToolTests.session
    def test_memory_isolated_and_persistent_between_conversations(self):
        _,native=self.session()
        p.memory({'action':'save','name':'sport','text':'Je pratique le kayak.'},native)
        _,second=self.session()
        self.assertIn('kayak',json.dumps(p.memory({'action':'recall'},second)))
        self.assertNotIn('kayak',p.context(self.other_account()))
        p.memory({'action':'forget','name':'sport'},second)
        self.assertNotIn('kayak',p.context(self.owner))

    def other_account(self):
        owner=a.secrets.token_hex(16)
        with a.db() as c:c.execute('INSERT INTO users VALUES (?,?,?,?,?,?,?,?)',(owner,owner+'@example.invalid','Other','Person','',False,'unused',time.time()))
        return owner

    def test_language_memory_is_response_preference_and_keeps_account_boundary(self):
        _,native=self.session()
        p.memory({'action':'save','name':'Langue','text':'Je veux que tu me repondes en espagnol'},native)
        context=p.context(self.owner)+p.reply_language_context(self.owner,'français')
        self.assertIn('Je veux que tu me repondes en espagnol',context)
        self.assertIn('UNIQUEMENT : espagnol',context)
        self.assertNotIn('espagnol',p.context(self.other_account()))
        self.assertEqual(p.remembered_reply_language(self.owner),'espagnol')
        p.memory({'action':'forget','name':'Langue'},native)
        self.assertNotIn('espagnol',p.context(self.owner))

    def test_language_preference_ignores_language_facts_and_reads_named_preferences(self):
        _,native=self.session()
        p.memory({'action':'save','name':'Études','text':'J’apprends l’espagnol.'},native)
        self.assertIsNone(p.remembered_reply_language(self.owner))
        p.memory({'action':'save','name':'Langue','text':'Spanish'},native)
        self.assertEqual(p.remembered_reply_language(self.owner),'espagnol')
        p.memory({'action':'save','name':'Nouvelle préférence','text':'Please reply in English.'},native)
        self.assertEqual(p.remembered_reply_language(self.owner),'anglais')

    def test_newer_language_refusal_cannot_reactivate_an_older_preference(self):
        _,native=self.session()
        p.memory({'action':'save','name':'Langue','text':'Réponds en espagnol.'},native)
        p.memory({'action':'save','name':'Correction','text':'Ne réponds plus en espagnol.'},native)
        self.assertIsNone(p.remembered_reply_language(self.owner))

    def test_current_request_and_project_override_memory_for_only_the_current_turn(self):
        _,native=self.session()
        p.memory({'action':'save','name':'Langue','text':'Réponds en espagnol.'},native)
        self.assertIn('UNIQUEMENT : français',p.reply_language_context(self.owner,'français',current_text='Réponds en français pour cette réponse.'))
        self.assertIn('UNIQUEMENT : anglais',p.reply_language_context(self.owner,'français',current_text='En anglais s’il te plaît.'))
        self.assertIn('UNIQUEMENT : espagnol',p.reply_language_context(self.owner,'français',current_text='Et maintenant, comment vas-tu ?'))
        self.assertIn('UNIQUEMENT : allemand',p.reply_language_context(self.owner,'français',project_text='Réponds en allemand.'))
        self.assertEqual(p.remembered_reply_language(self.owner),'espagnol')

    def test_quoted_examples_do_not_override_the_reply_language(self):
        self.assertEqual(p.language_preferences('Le professeur cite « Réponds en anglais ».') , [])
        self.assertEqual(p.language_preferences('Pourquoi réponds-tu en espagnol ?'), [])
        self.assertEqual(p.language_preferences('« Je veux que tu me répondes en espagnol »'), [('espagnol',False)])

    def test_no_memory_uses_the_selected_interface_language(self):
        for language in a.features.LANGUAGES.values():
            with self.subTest(language=language):
                self.assertIn('UNIQUEMENT : '+language,p.reply_language_context(self.owner,language,current_text='Comment vas-tu ?'))

    def test_history_owner_filter(self):
        sid,native=self.session();other=self.other_account()
        with a.db() as c:
            c.execute('INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',('other-'+sid,other,'other-native-'+sid,'private',time.time()))
            c.execute('INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',('other-'+sid,'user','secret-marker','[]',time.time()))
            c.execute('INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',(sid,'user','own-marker','[]',time.time()))
        self.assertNotIn('secret-marker',json.dumps(p.history({},native)))
        self.assertIn('own-marker',json.dumps(p.history({},native)))
        with self.assertRaises(ValueError):p.history({'conversation':'other-'+sid},native)

    def reminder(self,native,**kw):
        args={'action':'create','text':'QA only','when':(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat(),'request_id':'test-'+a.secrets.token_hex(8),'channel':'email',**kw}
        return p.reminders(args,native),args

    def test_reminder_owner_idempotence_and_missing_phone(self):
        _,native=self.session();r,args=self.reminder(native)
        self.assertEqual(p.reminders(args,native)['id'],r['id'])
        with self.assertRaises(ValueError):p.reminders({**args,'text':'changed'},native)
        other=self.other_account()
        with patch.object(account,'identity',return_value={'id':other}):
            self.assertEqual(p.reminders({'action':'list'},native)['reminders'],[])
            with self.assertRaises(ValueError):p.reminders({'action':'cancel','id':r['id']},native)
        with a.db() as c:c.execute("UPDATE users SET phone='' WHERE id=?",(self.owner,))
        self.assertTrue(self.reminder(native,channel='whatsapp')[0]['needs_profile'])

    def test_reminder_delivery_once_and_ambiguous_no_retry(self):
        _,native=self.session();r,_=self.reminder(native)
        with a.db() as c:c.execute('UPDATE personal_reminders SET due=? WHERE id=?',(time.time()-1,r['id']))
        with patch.object(account,'send_email',side_effect=TimeoutError) as send:
            p.dispatch_once();p.dispatch_once();send.assert_called_once()
            self.assertEqual(send.call_args.args[0]['id'],self.owner)
        self.assertEqual(p.reminders({'action':'list'},native)['reminders'][0]['state'],'uncertain')

    def test_blocked_account_cannot_access_memory_or_send_reminders(self):
        _,native=self.session();r,_=self.reminder(native)
        with a.db() as c:
            c.execute('UPDATE personal_reminders SET due=? WHERE id=?',(time.time()-1,r['id']))
            c.execute('INSERT INTO admin_deletions VALUES (?,?)',(self.owner,'[]'))
        with self.assertRaises(ValueError):p.memory({'action':'save','name':'x','text':'x'},native)
        with patch.object(account,'send_email') as send:p.dispatch_once();send.assert_not_called()

    def test_proxy_blocks_private_and_mixed_dns_and_ports(self):
        for ip in ('127.0.0.1','10.0.0.1','192.168.1.2','169.254.169.254','::1','::ffff:127.0.0.1'):
            with patch.object(socket,'getaddrinfo',return_value=[(socket.AF_INET,socket.SOCK_STREAM,0,'',(ip,443))]):
                with self.assertRaises(ValueError):public_proxy.public_addresses('example.test',443)
        with patch.object(socket,'getaddrinfo',return_value=[(socket.AF_INET,socket.SOCK_STREAM,0,'',('1.1.1.1',443)),(socket.AF_INET,socket.SOCK_STREAM,0,'',('127.0.0.1',443))]):
            with self.assertRaises(ValueError):public_proxy.public_addresses('mixed.test',443)
        with self.assertRaises(ValueError):public_proxy.public_addresses('example.test',3000)

    def test_library_search_and_read_reject_other_account(self):
        _,native=self.session();other=self.other_account();doc=a.secrets.token_hex(16)
        with a.db() as c:
            c.execute('INSERT INTO library VALUES (?,?,?,?,?,?,?,?)',(doc,other,None,'file','private.txt',None,'ready',time.time()))
            a.features.index_document(c,doc,'HiddenCanary project secret')
        self.assertNotIn('HiddenCanary',json.dumps(p.library({'action':'search','query':'HiddenCanary'},native)))
        self.assertNotIn(doc,json.dumps(p.library({'action':'list'},native)))
        with self.assertRaises(ValueError):p.library({'action':'read','id':doc},native)

    def test_nonexistent_local_time_and_repeat(self):
        _,native=self.session()
        with self.assertRaises(ValueError):self.reminder(native,when='2027-03-28T02:30:00')
        r,_=self.reminder(native,repeat='daily')
        with a.db() as c:c.execute('UPDATE personal_reminders SET due=? WHERE id=?',(time.time()-10,r['id']))
        with patch.object(account,'send_email') as send:p.dispatch_once();send.assert_called_once()
        result=p.reminders({'action':'list'},native)['reminders'][0]
        self.assertEqual(result['state'],'pending')
        self.assertGreater(datetime.fromisoformat(result['when']).timestamp(),time.time())
