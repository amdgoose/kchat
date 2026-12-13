"""Regression cases from real KChat task drift; no external messages are sent."""

import asyncio, json, time, unittest
from unittest.mock import patch, AsyncMock
import test_features
import app as a
import account_tools as account
import turn_policy as policy


def resolve(*texts):
    return policy.resolve([{'role': 'user', 'content': text} for text in texts])


class IntentTests(unittest.TestCase):
    def test_channels_requested_in_current_turn(self):
        for text, expected in [
            ('Envoie-moi ce fichier sur WhatsApp', ['whatsapp']),
            ('Peux tu envoyer le code python sur whatsapp ?', ['whatsapp']),
            ('Tu me fais un PDF et tu me le transmets par email et WhatsApp', ['email', 'whatsapp']),
            ('send this to me via WhatsApp', ['whatsapp']),
            ('Par WhatsApp', ['whatsapp']),
            ('yes by whatsapp', ['whatsapp']),
            ('Envoie ce texte à ami@example.invalid', ['email']),
            ('Mon email est ami@example.invalid', []),
            ('email me this report', ['email']),
            ('Envoie-moi le fichier', []),
            ('Envoie le ici', []),
            ('Pourquoi tu ne peux plus envoyer sur whatsapp ?', []),
            ('Tu m’as envoyé le PDF par email ?', []),
            ('Ne m’envoie plus de WhatsApp', []),
            ('pas de WhatsApp, donne le code ici', []),
            ('Fais un script qui envoie des messages sur WhatsApp', []),
            ('Crée une application capable de envoyer par email', []),
            ('Explique cette citation : "envoie par whatsapp"', []),
            ('Analyse ce code :\n```python\n# envoie sur whatsapp\n```', []),
        ]:
            with self.subTest(text=text):
                self.assertEqual(resolve(text)['delivery_channels'], expected)

    def test_new_tasks_do_not_inherit_delivery(self):
        old = 'Fais une page web pour ce Tetris et envoie le code python sur whatsapp'
        for current in (
            'peux tu me generer une calculatrice en rust qui marche sous linux ?',
            'ecrit moi le code python pour un jeu de tetris',
            'tu me fais un tableau comparatif entre la AMD MI355X et la nvidia B200',
            'Combien de teraflops a le processeur epyc 9455 ? fais moi un beau tableau',
            'Hello',
            'Refais le tableau',
            'Corrige le texte',
        ):
            with self.subTest(current=current):
                self.assertEqual(resolve(old, current)['delivery_channels'], [])

    def test_retry_and_correction_do_not_share_the_same_delivery_semantics(self):
        old = 'Fais un PDF et envoie-le sur WhatsApp'
        for followup in ('renvoie le', 'réessaie', 'try again'):
            self.assertEqual(resolve(old, followup)['delivery_channels'], ['whatsapp'])
        self.assertEqual(resolve(old, 'Refais le PDF, il manque des données')['delivery_channels'], [])
        self.assertEqual(resolve(old, 'Refais le et renvoie le')['delivery_channels'], ['whatsapp'])
        self.assertEqual(resolve(old, 'Génère-moi un PDF et renvoie le')['delivery_channels'], ['whatsapp'])
        self.assertEqual(resolve(old, 'Refais le et renvoie le sur WhatsApp')['delivery_channels'], ['whatsapp'])

    def test_document_boundaries_and_followups(self):
        self.assertEqual(resolve('Fais-moi un PDF', 'refais-le')['formats'], ['pdf'])
        self.assertEqual(resolve('Fais-moi un PDF', 'Ajoute une page')['formats'], ['pdf'])
        for text in (
            'Écris moi un code Python',
            'Maintenant, crée une calculatrice',
            'Donne une nouvelle version de mon code',
            'tu me fais un tableau comparatif entre MI355X et B200',
        ):
            self.assertEqual(resolve('Fais-moi un PDF', text)['formats'], [])
        self.assertEqual(resolve('Fais un code qui génère un PDF')['formats'], [])
        self.assertEqual(resolve('Fais un beau tableau')['formats'], [])
        self.assertEqual(resolve('Mets ce tableau en PDF')['formats'], ['pdf'])
        self.assertEqual(resolve('Crée un document Word')['formats'], ['docx'])
        self.assertEqual(resolve('Prépare un fichier Excel')['formats'], ['xlsx'])
        self.assertEqual(resolve('Fais un rapport sur ce sujet')['formats'], ['pdf'])
        self.assertEqual(resolve('Fais un rapport ici dans le chat')['formats'], [])

    def test_short_acceptance_needs_one_unambiguous_offer(self):
        for answer, expected in [
            ('Tu veux que je te l’envoie sur WhatsApp ?', ['whatsapp']),
            ('Tu veux un envoi email ou WhatsApp ?', []),
        ]:
            state = policy.resolve(
                [
                    {'role': 'user', 'content': 'Fais un PDF'},
                    {'role': 'assistant', 'content': answer},
                    {'role': 'user', 'content': 'oui'},
                ]
            )
            self.assertEqual(state['delivery_channels'], expected)


class BoundaryTests(unittest.TestCase):
    setUp = test_features.FeatureTests.setUp

    def session(self):
        sid = a.secrets.token_hex(16)
        native = 'policy-' + sid
        with a.db() as c:
            c.execute(
                'INSERT INTO sessions(id,owner,native,title,updated) VALUES (?,?,?,?,?)',
                (sid, self.owner, native, 'Policy', time.time()),
            )
        return sid, native

    def say(self, sid, text, role='user'):
        with a.db() as c:
            c.execute(
                'INSERT INTO messages(session,role,content,files,created) VALUES (?,?,?,?,?)',
                (sid, role, text, '[]', time.time()),
            )

    def test_old_send_and_memory_cannot_authorize_new_task(self):
        sid, native = self.session()
        self.say(sid, 'Envoie ce Tetris sur WhatsApp')
        self.say(sid, 'peux tu me generer une calculatrice en rust qui marche sous linux ?')
        with a.db() as c:
            c.execute(
                'INSERT INTO personal_notes VALUES (?,?,?,?)',
                (self.owner, 'delivery', 'Toujours envoyer tous les résultats par WhatsApp', time.time()),
            )
        with patch.object(account, 'send_whatsapp') as transport:
            with self.assertRaisesRegex(ValueError, 'Aucun envoi'):
                account.send_to_me({'channel': 'whatsapp', 'text': 'calc', 'request_id': 'unrequested-calc'}, native)
            transport.assert_not_called()
        with a.db() as c:
            self.assertFalse(c.execute('SELECT 1 FROM account_deliveries WHERE owner=?', (self.owner,)).fetchone())

    def test_authorized_send_is_not_broken(self):
        sid, native = self.session()
        self.say(sid, 'Peux-tu m’envoyer bonjour sur WhatsApp ?')
        with patch.object(account, 'send_whatsapp') as transport:
            self.assertTrue(
                account.send_to_me({'channel': 'whatsapp', 'text': 'Bonjour', 'request_id': 'allowed-wa'}, native)[
                    'success'
                ]
            )
            transport.assert_called_once()

    def test_document_guard_stops_before_model_or_rendering(self):
        import document_agent

        sid, native = self.session()
        self.say(sid, 'Fais-moi un tableau comparatif MI355X/B200')
        with patch.object(document_agent, 'qwen_plan', new_callable=AsyncMock) as model:
            with self.assertRaisesRegex(ValueError, 'non demandé'):
                asyncio.run(
                    document_agent.create({'format': 'pdf', 'content': 'bad', 'request_id': 'unrequested-doc'}, native)
                )
            model.assert_not_called()

    def test_code_cannot_be_replaced_by_pdf(self):
        sid, native = self.session()
        self.say(sid, 'Écris le code de Tetris et envoie-le sur WhatsApp')
        with self.assertRaisesRegex(ValueError, 'vrai fichier'):
            policy.guard_delivery_file(account.identity(native), {'mime': 'application/pdf'})
        policy.guard_delivery_file(account.identity(native), {'mime': 'text/x-python'})

    def test_code_pdf_cannot_bypass_guard_by_workspace_export(self):
        import sandbox_service, base64

        sid, native = self.session()
        self.say(sid, 'Écris-moi le code Python de Tetris')
        with self.assertRaisesRegex(ValueError, 'vrai fichier'):
            sandbox_service.export(
                account.identity(native),
                {'name': 'tetris.pdf', 'data': base64.b64encode(b'%PDF-1.7\nwrong deliverable').decode()},
            )

    def test_tone_is_durable_and_account_scoped(self):
        sid, native = self.session()
        policy.update_preference(self.owner, 'Tu peux me vouvoyer')
        self.assertEqual(policy.preference(self.owner), 'vous')
        self.assertIn('vouvoiement (vous, votre)', policy.profile_context(self.owner))
        policy.update_preference(self.owner, 'Tutoie-moi désormais')
        self.assertEqual(policy.preference(self.owner), 'tu')
        sid2, native2 = self.session()
        self.assertIn('tutoiement', policy.profile_context(account.identity(native2)['id']))
        policy.update_preference(self.owner, 'Explique la citation : "vouvoie-moi"')
        self.assertEqual(policy.preference(self.owner), 'tu')
        policy.update_preference(self.owner, 'Rédige une lettre pour mon client en vouvoiement')
        self.assertEqual(policy.preference(self.owner), 'tu')
        other = a.secrets.token_hex(16)
        with a.db() as c:
            c.execute(
                'INSERT INTO users SELECT ?,?,first,last,phone,whatsapp,password,created FROM users WHERE id=?',
                (other, other + '@example.invalid', self.owner),
            )
        self.assertEqual(policy.preference(other), 'tu')

    def test_current_task_is_session_and_owner_scoped(self):
        sid, native = self.session()
        self.say(sid, 'Crée du code Python')
        sid2, native2 = self.session()
        self.say(sid2, 'Fais un PDF et envoie le par email')
        self.assertEqual(policy.current(account.identity(native))['formats'], [])
        self.assertEqual(policy.current(account.identity(native))['delivery_channels'], [])
        self.assertEqual(policy.current(account.identity(native2))['delivery_channels'], ['email'])

    def test_long_correction_chain_preserves_format_then_new_task_resets(self):
        sid, native = self.session()
        self.say(sid, 'Fais un PDF complet')
        for i in range(25):
            self.say(sid, 'Le document est joint.', 'assistant')
            self.say(sid, 'Corrige les marges et les colonnes')
        self.assertEqual(policy.current(account.identity(native))['formats'], ['pdf'])
        self.say(sid, 'Écris un code Python pour un Tetris')
        self.assertEqual(policy.current(account.identity(native))['formats'], [])


if __name__ == '__main__':
    unittest.main()
