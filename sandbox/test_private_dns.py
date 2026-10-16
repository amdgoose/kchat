import io,json,unittest
from unittest.mock import patch
import dns.message,dns.rcode,dns.flags
import private_dns

class SocketReply:
    def __init__(self,value):self.value=value
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def settimeout(self,*args):pass
    def connect(self,*args):pass
    def sendall(self,*args):pass
    def makefile(self,*args):return io.BytesIO(json.dumps(self.value).encode()+b'\n')

class DNSTests(unittest.TestCase):
    def setUp(self):private_dns.cache.clear()
    def reply(self,name='public.example',kind='A'):
        return dns.message.from_wire(private_dns.answer(dns.message.make_query(name,kind).to_wire()))
    def test_ipv4_and_ipv6_answers_preserve_question(self):
        with patch.object(private_dns,'addresses',return_value=['8.8.8.8','2606:4700:4700::1111']):
            for kind,address in [('A','8.8.8.8'),('AAAA','2606:4700:4700::1111')]:
                result=self.reply(kind=kind);self.assertEqual(result.rcode(),dns.rcode.NOERROR)
                self.assertIn(address,result.answer[0].to_text());self.assertTrue(result.flags & dns.flags.RA)
    def test_non_address_queries_are_refused(self):
        with patch.object(private_dns,'addresses') as lookup:
            self.assertEqual(self.reply(kind='TXT').rcode(),dns.rcode.REFUSED);lookup.assert_not_called()
    def test_lookup_failure_is_servfail(self):
        with patch.object(private_dns,'addresses',side_effect=ValueError('blocked')):
            self.assertEqual(self.reply().rcode(),dns.rcode.SERVFAIL)
    def test_malformed_packet_does_not_become_query(self):
        with self.assertRaises(Exception):private_dns.answer(b'not a DNS packet')
    def test_broker_private_or_mixed_addresses_are_never_cached(self):
        for addresses in [['127.0.0.1'],['8.8.8.8','10.0.0.1']]:
            with patch.object(private_dns.socket,'socket',return_value=SocketReply({'addresses':addresses})),self.assertRaises(ValueError):private_dns.addresses('mixed.example')
            self.assertNotIn('mixed.example',private_dns.cache)
    def test_cache_avoids_repeated_rpc(self):
        with patch.object(private_dns.socket,'socket',return_value=SocketReply({'addresses':['8.8.8.8']})) as factory:
            self.assertEqual(private_dns.addresses('public.example'),['8.8.8.8'])
            self.assertEqual(private_dns.addresses('public.example'),['8.8.8.8']);self.assertEqual(factory.call_count,1)

if __name__=='__main__':unittest.main()
