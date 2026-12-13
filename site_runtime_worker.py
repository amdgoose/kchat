"""Render one account's static site with the real publishing CSP, without networking."""

import json, mimetypes, sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from playwright.sync_api import sync_playwright


def run(request):
    root = Path('/site').resolve()
    prefix = '/sites/' + request['slug'] + '/'
    errors = []
    details = []
    blocked = []
    clicks = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(
            executable_path='/usr/bin/chromium',
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--no-proxy-server'],
        )
        page = browser.new_page(viewport={'width': 1280, 'height': 900})

        def page_error(error):
            errors.append(str(error)[:1000])
            details.append({'message': str(error)[:1000], 'stack': str(error.stack)[:2200]})

        page.on('pageerror', page_error)

        def route_file(route):
            url = urlsplit(route.request.url)
            path = unquote(url.path)
            if (
                url.hostname != 'khassoum.toure.pro'
                or not path.startswith(prefix)
                or route.request.method not in ('GET', 'HEAD')
            ):
                blocked.append({'type': route.request.resource_type, 'url': url.scheme + '://' + url.netloc + url.path})
                route.abort()
                return
            target = (root / path[len(prefix) :]).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                route.fulfill(status=404, body='Not found')
                return
            route.fulfill(
                status=200,
                body=target.read_bytes(),
                headers={
                    'content-type': mimetypes.guess_type(target.name)[0] or 'application/octet-stream',
                    'content-security-policy': request['csp'],
                    'x-content-type-options': 'nosniff',
                },
            )

        page.route('**/*', route_file)
        try:
            response = page.goto(
                'https://khassoum.toure.pro' + prefix + request['path'], wait_until='domcontentloaded', timeout=10000
            )
            page.wait_for_timeout(350)
            for selector in request.get('click', []):
                displayed = '''element=>{if(!element.isConnected)return false;for(let e=element;e;e=e.parentElement){let s=getComputedStyle(e);if(s.display==='none'||s.visibility==='hidden'||Number(s.opacity)===0)return false}return Boolean(element.getClientRects().length)}'''
                try:
                    matches = page.locator(selector)
                    if not matches.count():
                        raise ValueError('Aucun bouton ne correspond au sélecteur.')
                    button = next(
                        (matches.nth(i) for i in range(matches.count()) if matches.nth(i).is_visible()), matches.first
                    ).element_handle(timeout=2000)
                    before = button.evaluate(displayed)
                    button.click(timeout=2000)
                    page.wait_for_timeout(450)
                    clicks.append(
                        {'selector': selector, 'visible_before': before, 'visible_after': button.evaluate(displayed)}
                    )
                except Exception as error:
                    errors.append('Bouton ' + selector + ' : ' + str(error)[:350])
                    clicks.append({'selector': selector, 'error': str(error)[:350]})
            uncertain = any(row['type'] not in ('font', 'image', 'stylesheet') for row in blocked)
            return {
                'available': True,
                'status': response.status,
                'runtime_ok': None if uncertain else not bool(errors),
                'page_errors': errors[:10],
                'page_error_details': details[:10],
                'blocked_external_resources': blocked[:15],
                'buttons': page.locator('button').evaluate_all(
                    '(elements)=>elements.slice(0,20).map((e,i)=>({id:e.id,text:e.textContent.trim().slice(0,80),selector:e.id?"#"+CSS.escape(e.id):e.parentElement.id?"#"+CSS.escape(e.parentElement.id)+" > button":"button >> nth="+i}))'
                ),
                'clicks': clicks,
                'functional_tested': False,
                'policy': 'same CSP as the published page',
            }
        finally:
            browser.close()


if __name__ == '__main__':
    try:
        result = run(json.loads(sys.argv[1]))
    except Exception as error:
        result = {'available': False, 'error': str(error)[:1000], 'functional_tested': False}
    print(json.dumps(result, ensure_ascii=False), flush=True)
