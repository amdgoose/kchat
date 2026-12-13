import unittest
from native_windows_chat import render


class NativeRuntimeRenderTests(unittest.TestCase):
    def project(self):
        return {
            'title': 'KChat SSH',
            'id': '1' * 32,
            'revision': 1,
            'build': {
                'id': '2' * 32,
                'state': 'succeeded',
                'revision': 1,
                'artifact_sha256': 'a' * 64,
                'report': {
                    'independent_gui_qa': dict.fromkeys(
                        (
                            'success',
                            'native_gui_launched',
                            'ssh_key_authentication',
                            'independent_ssh_tabs',
                            'utf8_terminal_output',
                            'closing_one_preserves_other',
                        ),
                        True,
                    )
                    | {'artifact_sha256': 'a' * 64}
                },
            },
        }

    def test_completed_runtime_qa_is_shown(self):
        self.assertIn('Recette Windows indépendante réussie', render(self.project()))

    def test_stale_artifact_qa_is_not_shown(self):
        project = self.project()
        project['build']['artifact_sha256'] = 'b' * 64
        self.assertIn('restent à effectuer', render(project))

    def test_partial_runtime_qa_is_not_shown(self):
        project = self.project()
        project['build']['report']['independent_gui_qa']['closing_one_preserves_other'] = False
        self.assertIn('restent à effectuer', render(project))

    def test_calculator_qa_is_shown_only_for_the_verified_archive(self):
        project = self.project()
        project['profile'] = 'csharp-dotnet'
        project['build']['report'] = {
            'independent_native_gui_qa': {
                'success': True,
                'native_window': True,
                'button_invoked': True,
                'artifact_sha256': 'a' * 64,
                'calculator_scenarios': ['2+3=5', 'sqrt(9)=3'],
            }
        }
        self.assertIn('2 scénarios de calcul', render(project))
        project['build']['artifact_sha256'] = 'b' * 64
        self.assertNotIn('2 scénarios de calcul', render(project))


if __name__ == '__main__':
    unittest.main()
