import unittest
from folio.bookmarks import snapshot, public_addresses, BlockedAddress

class BookmarkTests(unittest.TestCase):
    def test_private_addresses_and_credentials_blocked(self):
        for url in ('http://127.0.0.1','http://[::1]','http://user:pw@example.com','file:///etc/passwd','http://169.254.169.254','http://8.8.8.8:2222'):
            with self.subTest(url=url),self.assertRaises(BlockedAddress):
                public_addresses(url)
    def test_redirect_is_checked_again(self):
        calls=[]
        def request(url):
            public_addresses(url,resolve=lambda host,port:['8.8.8.8'] if host=='example.org' else ['127.0.0.1'])
            calls.append(url)
            return 301,{'location':'http://localhost/private'},b''
        with self.assertRaises(BlockedAddress):
            snapshot('https://example.org',request)
        self.assertEqual(len(calls),1)
    def test_article_snapshot_keeps_source_skips_script(self):
        name,data=snapshot('https://example.org', lambda url:(200,{'content-type':'text/html; charset=utf-8'},'<title>기사</title><script>noise</script><p>본문 문구</p>'.encode()))
        self.assertIn('기사',name)
        self.assertIn('https://example.org',data.decode())
        self.assertNotIn('noise',data.decode())
        self.assertIn('본문 문구',data.decode())

