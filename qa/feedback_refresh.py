"""Real streamed-answer regression for controls lost during the 5s refresh."""

import json
from pathlib import Path
import sys

from playwright.sync_api import sync_playwright, expect


def run(fixture, proofs):
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path='/usr/bin/chromium',
            headless=True,
            args=[
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--no-proxy-server',
                '--host-resolver-rules=MAP kchat.toure.pro 127.0.0.1',
            ],
        )
        context = browser.new_context(viewport={'width': 1365, 'height': 1000})
        context.add_cookies([{'name': 'kchat_session', 'value': fixture['cookie'], 'url': fixture['base_url']}])
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto(fixture['base_url'])
        expect(page.locator('#workspace')).to_be_visible()
        page.locator('#prompt').fill(
            'Sans outil, réponds avec un tableau Markdown de deux lignes comparant les nombres 2 et 3, puis une phrase courte.'
        )
        page.locator('#send').click()
        expect(page.locator('#stop')).to_be_hidden(timeout=180000)
        expect(page.locator('.message.assistant table')).to_be_visible()
        expect(page.get_by_role('button', name='Réponse utile')).to_have_count(1)
        expect(page.get_by_role('button', name='Signaler un problème')).to_have_count(1)
        # Cover two timer ticks after the complete event and Markdown formatting.
        page.wait_for_timeout(10500)
        expect(page.get_by_role('button', name='Réponse utile')).to_be_visible()
        expect(page.get_by_role('button', name='Signaler un problème')).to_be_visible()
        expect(page.get_by_role('button', name='Partager', exact=True)).to_have_count(1)
        with page.expect_response(
            lambda response: response.url.endswith('/feedback') and response.request.method == 'POST'
        ) as vote:
            page.get_by_role('button', name='Réponse utile').click()
        assert vote.value.status == 200
        expect(page.get_by_role('button', name='Réponse utile')).to_have_attribute('aria-pressed', 'true')
        page.reload()
        expect(page.locator('#workspace')).to_be_visible()
        page.locator('.session-item').first.click()
        expect(page.get_by_role('button', name='Réponse utile')).to_have_attribute('aria-pressed', 'true')
        page.locator('#prompt').fill('Sans outil, réponds uniquement en gras avec le mot Merci.')
        page.locator('#send').click()
        expect(page.locator('#stop')).to_be_hidden(timeout=180000)
        expect(page.get_by_role('button', name='Réponse utile')).to_have_count(2)
        page.wait_for_timeout(6500)
        expect(page.get_by_role('button', name='Réponse utile')).to_have_count(2)
        expect(page.get_by_role('button', name='Signaler un problème')).to_have_count(2)
        expect(page.get_by_role('button', name='Partager', exact=True)).to_have_count(2)
        expect(page.get_by_role('button', name='Réponse utile').first).to_have_attribute('aria-pressed', 'true')
        page.screenshot(path=str(proofs / 'feedback-desktop.png'), full_page=True)
        page.set_viewport_size({'width': 390, 'height': 844})
        expect(page.get_by_role('button', name='Réponse utile').last).to_be_visible()
        page.screenshot(path=str(proofs / 'feedback-mobile.png'), full_page=True)
        assert not errors, errors
        browser.close()
    return {
        'status': 'PASS',
        'real_answers': 2,
        'markdown_table': True,
        'controls_survive_timer': True,
        'saved_vote_survives_reload': True,
        'no_duplicate_controls': True,
        'desktop_mobile': True,
        'browser_errors': errors,
    }


if __name__ == '__main__':
    fixture = json.loads(Path(sys.argv[1]).read_text())
    proofs = Path(sys.argv[2])
    proofs.mkdir(parents=True, exist_ok=True)
    report = run(fixture, proofs)
    (proofs / 'feedback-result.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report))
