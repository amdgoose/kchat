"""Browser acceptance against temporary accounts prepared by the QA operator.

Usage: python qa/product_browser.py /private/fixtures.json /private/proofs
Fixtures contain base_url and cookies for two temporary accounts. Never commit
that file. The tested API is real, with no browser route mocks.
"""

import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright, expect


def run(fixtures, proofs):
    errors = []
    with sync_playwright() as playwright:
        arguments = ['--no-sandbox', '--disable-dev-shm-usage', '--no-proxy-server']
        if fixtures.get('host_map'):
            arguments.append('--host-resolver-rules=' + fixtures['host_map'])
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True, args=arguments)
        context = browser.new_context(viewport={'width': 1440, 'height': 1050})
        context.add_cookies(
            [
                {
                    'name': 'kchat_session',
                    'value': fixtures['cookies'][0],
                    'url': fixtures['base_url'],
                    'httpOnly': True,
                    'sameSite': 'Lax',
                }
            ]
        )
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(fixtures['base_url'])
        expect(page.locator('#workspace')).to_be_visible()
        expect(page.get_by_role('button', name='Mon espace', exact=True)).to_be_visible()

        page.get_by_role('button', name='Gérer les projets', exact=True).click()
        page.get_by_role('button', name='Nouveau projet', exact=True).click()
        page.get_by_label('Nom du projet', exact=True).fill('Projet navigateur')
        page.get_by_label('Consignes du projet', exact=True).fill('Réponds avec précision en français.')
        page.get_by_role('button', name='Enregistrer', exact=True).click()
        expect(page.get_by_role('heading', name='Projet navigateur')).to_be_visible()
        page.screenshot(path=str(proofs / 'project-desktop.png'), full_page=True)
        page.get_by_role('button', name='Nouvelle conversation dans ce projet', exact=True).click()
        expect(page.get_by_label('Projet de la conversation').locator('option:checked')).to_have_text(
            'Projet navigateur'
        )

        page.get_by_role('button', name='Mon espace', exact=True).click()
        page.get_by_role('button', name='Ajouter un souvenir', exact=True).click()
        page.get_by_label('Nom du souvenir', exact=True).fill('Préférence QA')
        page.get_by_label('Souvenir', exact=True).fill('Je préfère les réponses courtes.')
        page.get_by_role('button', name='Enregistrer', exact=True).click()
        expect(page.get_by_role('heading', name='Préférence QA')).to_be_visible()
        page.get_by_role('button', name='Tâches et rappels', exact=True).click()
        expect(page.get_by_text('Rappel navigateur', exact=True)).to_be_visible()
        page.get_by_role('button', name='Suspendre', exact=True).first.click()
        expect(page.get_by_text('Suspendu', exact=True)).to_be_visible()
        page.get_by_role('button', name='Reprendre', exact=True).first.click()
        expect(page.get_by_text('À venir', exact=True)).to_be_visible()
        page.screenshot(path=str(proofs / 'personal-desktop.png'), full_page=True)
        page.get_by_role('button', name='Fermer', exact=True).last.click()

        page.locator('.session-item').filter(has_text='Réponse QA').click()
        expect(page.get_by_role('button', name='Réponse utile')).to_be_visible()
        page.get_by_role('button', name='Réponse utile').click()
        expect(page.get_by_role('button', name='Réponse utile')).to_have_attribute('aria-pressed', 'true')
        page.get_by_role('button', name='Signaler un problème').click()
        page.get_by_label('Quel problème as-tu rencontré ?').select_option('slow')
        page.get_by_label('Précision facultative').fill('Retour navigateur QA')
        page.get_by_role('button', name='Envoyer le retour').click()
        expect(page.get_by_role('button', name='Signaler un problème')).to_have_attribute('aria-pressed', 'true')
        page.reload()
        page.locator('.session-item').filter(has_text='Réponse QA').click()
        expect(page.get_by_role('button', name='Signaler un problème')).to_have_attribute('aria-pressed', 'true')

        page.get_by_role('button', name='Partager', exact=True).click()
        expect(page.get_by_text('qa-file.txt', exact=True)).to_be_visible()
        page.locator('.product-check input').check()
        page.get_by_role('button', name='Créer le lien', exact=True).click()
        url = page.get_by_label('Lien de partage', exact=True).input_value()
        anonymous = browser.new_context()
        public = anonymous.new_page()
        public.goto(url)
        expect(public.get_by_role('heading', name='Résultat partagé')).to_be_visible()
        expect(public.locator('#shared-content')).to_contain_text('Résultat vérifié')
        expect(public.locator('#shared-content script')).to_have_count(0)
        expect(public.get_by_role('link', name='qa-file.txt')).to_be_visible()
        public.screenshot(path=str(proofs / 'shared-desktop.png'), full_page=True)
        page.get_by_role('button', name='Fermer', exact=True).last.click()
        page.get_by_role('button', name='Mon espace', exact=True).click()
        page.get_by_role('button', name='Partages', exact=True).click()
        with page.expect_response(
            lambda response: (
                '/api/shares/' in response.url
                and response.url.endswith('/revoke')
                and response.request.method == 'POST'
            )
        ) as revoke:
            page.get_by_role('button', name='Révoquer le lien', exact=True).click()
        assert revoke.value.status == 200
        expect(page.get_by_text('Révoqué', exact=True).first).to_be_visible()
        assert public.goto(url).status == 404

        # A different authenticated account sees neither the project nor memory.
        other = browser.new_context()
        other.add_cookies([{'name': 'kchat_session', 'value': fixtures['cookies'][1], 'url': fixtures['base_url']}])
        other_page = other.new_page()
        other_page.goto(fixtures['base_url'])
        other_page.get_by_role('button', name='Gérer les projets', exact=True).click()
        expect(other_page.get_by_role('heading', name='Projet navigateur')).to_have_count(0)
        other_page.get_by_role('button', name='Fermer', exact=True).last.click()
        other_page.get_by_role('button', name='Mon espace', exact=True).click()
        expect(other_page.get_by_role('heading', name='Préférence QA')).to_have_count(0)

        page.get_by_role('button', name='Fermer', exact=True).last.click()
        page.set_viewport_size({'width': 390, 'height': 844})
        page.get_by_role('button', name='Mon espace', exact=True).click()
        expect(page.locator('.product-dialog')).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert page.locator('.product-dialog').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
        page.screenshot(path=str(proofs / 'personal-mobile.png'), full_page=True)
        page.get_by_role('button', name='Fermer', exact=True).last.click()
        page.get_by_role('button', name='Gérer les projets', exact=True).click()
        expect(page.get_by_role('heading', name='Mes projets')).to_be_visible()
        page.screenshot(path=str(proofs / 'project-mobile.png'), full_page=True)
        page.get_by_role('button', name='Fermer', exact=True).last.click()
        for language, space, shares, close in [
            ('en', 'My space', 'Shared results', 'Close'),
            ('es', 'Mi espacio', 'Resultados compartidos', 'Cerrar'),
            ('de', 'Mein Bereich', 'Geteilte Ergebnisse', 'Schließen'),
        ]:
            page.locator('.topbar .language-select').select_option(language)
            expect(page.get_by_role('button', name=space, exact=True)).to_be_visible()
            page.get_by_role('button', name=space, exact=True).click()
            expect(page.get_by_role('button', name=shares, exact=True)).to_be_visible()
            page.get_by_role('button', name=close, exact=True).last.click()
        page.locator('.topbar .language-select').select_option('fr')
        assert not errors, errors
        browser.close()
    return {
        'status': 'PASS',
        'browser_errors': errors,
        'checks': [
            'projects',
            'memory',
            'reminder pause/resume',
            'feedback persistence',
            'public share rendering',
            'revoke',
            'account isolation',
            'desktop',
            'mobile',
            'four interface languages',
        ],
    }


if __name__ == '__main__':
    fixtures = json.loads(Path(sys.argv[1]).read_text())
    proofs = Path(sys.argv[2])
    proofs.mkdir(parents=True, exist_ok=True)
    result = run(fixtures, proofs)
    (proofs / 'browser-result.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
