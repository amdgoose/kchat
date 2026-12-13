"""Verify composer control placement and one model label with a real answer."""

import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright, expect


def run(fixture, proofs):
    errors = []
    with sync_playwright() as playwright:
        args = ['--no-sandbox', '--disable-dev-shm-usage', '--no-proxy-server']
        if fixture.get('host_map'):
            args.append('--host-resolver-rules=' + fixture['host_map'])
        browser = playwright.chromium.launch(executable_path='/usr/bin/chromium', headless=True, args=args)
        context = browser.new_context(viewport={'width': 1365, 'height': 1000})
        context.add_cookies([{'name': 'kchat_session', 'value': fixture['cookies'][1], 'url': fixture['base_url']}])
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(fixture['base_url'])
        expect(page.locator('#workspace')).to_be_visible()
        page.locator('#prompt').fill('Sans outil, réponds uniquement en gras avec le nombre 4.')
        page.locator('#send').click()
        expect(page.locator('#stop')).to_be_hidden(timeout=180000)
        expect(page.get_by_role('button', name='Réponse utile')).to_have_count(1)
        expect(page.get_by_role('button', name='Partager', exact=True)).to_have_count(1)
        expect(page.locator('.answer-actions small')).to_have_count(0)
        expect(page.locator('#model-name')).to_have_count(1)
        expect(page.locator('#model-name')).to_contain_text('qwen')
        for width, height, label in [(1365, 1000, 'desktop'), (390, 844, 'mobile')]:
            page.set_viewport_size({'width': width, 'height': height})
            toolbar = page.locator('.product-toolbar').bounding_box()
            textarea = page.locator('#prompt').bounding_box()
            assert toolbar['y'] >= textarea['y'] + textarea['height'], (toolbar, textarea)
            expect(page.get_by_label('Projet de la conversation')).to_be_visible()
            expect(page.locator('#document-mode')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.screenshot(path=str(proofs / (label + '.png')), full_page=True)
        assert not errors, errors
        browser.close()
    return {
        'status': 'PASS',
        'project_documents_below_textarea': True,
        'one_model_label_in_footer': True,
        'feedback_share_controls_present': True,
        'desktop_mobile': True,
        'browser_errors': errors,
    }


if __name__ == '__main__':
    fixture = json.loads(Path(sys.argv[1]).read_text())
    proofs = Path(sys.argv[2])
    proofs.mkdir(parents=True, exist_ok=True)
    result = run(fixture, proofs)
    (proofs / 'layout-result.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
