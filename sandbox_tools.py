"""Thin native tool adapters. The browser never receives account DB or host credentials."""
import httpx
import account_tools as account


def call(kind,args,native):
    account.identity(native)
    key=(account.DATA/'tools-bridge.key').read_text().strip()
    r=httpx.post('http://127.0.0.1:9121/call',headers={'X-KChat-Tools':key},json={'native':native,'args':{**args,'kind':kind}},timeout=135)
    r.raise_for_status();return r.json()


def browser(args,native):return call('browser',args,native)
def workspace(args,native):return call('file',args,native)
def execute(args,native):return call('execute',args,native)

def delegate(args,native):
    account.identity(native)
    key=(account.DATA/'tools-bridge.key').read_text().strip()
    r=httpx.post('http://127.0.0.1:9121/agents/delegate',headers={'X-KChat-Tools':key},json={'native':native,'args':args},timeout=550)
    r.raise_for_status();return r.json()


def cleanup(owner):
    import personal_tools
    personal_tools.wait_for_delivery(owner)
    key=account.DATA/'tools-bridge.key'
    if not key.exists():return  # Older install/tests without the capability service.
    r=httpx.post('http://127.0.0.1:9121/delete',headers={'X-KChat-Tools':key.read_text().strip()},json={'owner':owner},timeout=150)
    r.raise_for_status()
