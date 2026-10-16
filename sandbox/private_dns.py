"""Loopback DNS in a networkless account; resolution travels over its Unix RPC."""
import ipaddress
import json
import socket
import socketserver
import struct
import threading
import time
import dns.flags
import dns.message
import dns.opcode
import dns.rcode
import dns.rdatatype
import dns.rrset

cache={}
lock=threading.Lock()
limit=threading.BoundedSemaphore(8)

def addresses(host):
    with lock:cached=cache.get(host)
    if cached and cached[0]>time.monotonic():return cached[1]
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(8);client.connect('/proxy/tools.sock')
        client.sendall(json.dumps({'name':'_dns_resolve','args':{'host':host}}).encode()+b'\n')
        result=json.loads(client.makefile('rb').readline(64000))
    if result.get('error'):raise ValueError(result['error'])
    ips=result['addresses']
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):raise ValueError('Nonpublic DNS answer')
    with lock:
        if len(cache)>=512:cache.clear()
        cache[host]=(time.monotonic()+30,ips)
    return ips

def answer(packet):
    query=dns.message.from_wire(packet)
    response=dns.message.make_response(query);response.flags|=dns.flags.RA
    if query.opcode()!=dns.opcode.QUERY or len(query.question)!=1:
        response.set_rcode(dns.rcode.REFUSED);return response.to_wire(max_size=4096)
    question=query.question[0]
    if question.rdtype not in (dns.rdatatype.A,dns.rdatatype.AAAA) or question.rdclass!=1:
        response.set_rcode(dns.rcode.REFUSED);return response.to_wire(max_size=4096)
    if not limit.acquire(blocking=False):
        response.set_rcode(dns.rcode.SERVFAIL);return response.to_wire(max_size=4096)
    try:
        ips=addresses(question.name.to_text(omit_final_dot=True))
        version=4 if question.rdtype==dns.rdatatype.A else 6
        ips=[ip for ip in ips if ipaddress.ip_address(ip).version==version]
        if ips:response.answer.append(dns.rrset.from_text(question.name,30,'IN',question.rdtype,*ips))
    except Exception:response.set_rcode(dns.rcode.SERVFAIL)
    finally:limit.release()
    return response.to_wire(max_size=4096)

class UDP(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            packet,sock=self.request;sock.sendto(answer(packet),self.client_address)
        except Exception:pass  # Malformed packets receive no response.

class TCP(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(10);header=self.rfile.read(2)
            if len(header)!=2:return
            length=struct.unpack('!H',header)[0]
            if not 12<=length<=4096:return
            packet=self.rfile.read(length)
            if len(packet)!=length:return
            result=answer(packet);self.wfile.write(struct.pack('!H',len(result))+result)
        except Exception:pass

class UDPServer(socketserver.ThreadingMixIn,socketserver.UDPServer):
    daemon_threads=True
    max_packet_size=4096

class TCPServer(socketserver.ThreadingMixIn,socketserver.TCPServer):
    daemon_threads=True
    allow_reuse_address=True

def start():
    servers=[UDPServer(('127.0.0.1',53),UDP),TCPServer(('127.0.0.1',53),TCP)]
    for server in servers:threading.Thread(target=server.serve_forever,daemon=True).start()
    return servers
