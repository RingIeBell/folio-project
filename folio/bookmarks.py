"""Capture public pages without contacting private addresses, including after redirects."""
import http.client
import ipaddress
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

class BlockedAddress(ValueError):
    pass

def public_addresses(url,resolve=None):
    parts=urlsplit(url)
    if parts.scheme not in ('https','http') or not parts.hostname or parts.username is not None or parts.password is not None:
        raise BlockedAddress('공개 HTTP(S) 주소만 수집할 수 있습니다.')
    port=parts.port or (443 if parts.scheme=='https' else 80)
    if port!=(443 if parts.scheme=='https' else 80):
        raise BlockedAddress('기본 웹 포트만 허용합니다.')
    resolve=resolve or (lambda host,port:[r[4][0] for r in socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)])
    addresses=resolve(parts.hostname,port)
    if not addresses or any(not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in addresses):
        raise BlockedAddress('로컬·사설망 주소에는 접근할 수 없습니다.')
    return parts,port,addresses

def fetch_public(url):
    parts,port,addresses=public_addresses(url)
    host=parts.hostname.encode('idna').decode()
    # Connect to the exact address that passed policy; TLS still verifies the original host.
    connection=http.client.HTTPConnection(host,port,timeout=8)
    try:
        connection.sock=socket.create_connection((addresses[0],port),timeout=8)
        if parts.scheme=='https':
            connection.sock=ssl.create_default_context().wrap_socket(connection.sock,server_hostname=host)
        path=parts.path or '/'
        if parts.query:path+='?'+parts.query
        from urllib.parse import quote
        connection.request('GET',quote(path,safe="/%?&=:+,@!$'()*;~"),headers={'User-Agent':'Folio/1','Accept':'text/html,text/plain','Accept-Encoding':'identity'})
        response=connection.getresponse()
        raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError('본문 크기 한도 초과')
        return response.status,{k.lower():v for k,v in response.getheaders()},raw
    finally:connection.close()

class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.muted=0
        self.in_title=False
        self.title=[]
        self.body=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','nav','footer','noscript','svg'):self.muted+=1
        if tag=='title':self.in_title=True
        if tag in ('p','br','div','h1','h2','h3','li','article'):self.body.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','nav','footer','noscript','svg'):self.muted=max(0,self.muted-1)
        if tag=='title':self.in_title=False
        if tag in ('p','div','li'):self.body.append('\n')
    def handle_data(self,data):
        if not self.muted:(self.title if self.in_title else self.body).append(data)

def snapshot(url,request=fetch_public):
    current=url
    for _ in range(5):
        status,headers,raw=request(current)
        if status in (301,302,303,307,308) and headers.get('location'):
            current=urljoin(current,headers['location'])
            continue
        content_type=headers.get('content-type','')
        if status!=200 or not content_type.startswith(('text/html','text/plain')):
            raise ValueError('본문에 접근할 수 없습니다.')
        charset=re.search(r'charset=["\']?([\w-]+)',content_type,re.I)
        decoded=raw.decode(charset[1] if charset else 'utf-8','replace')
        parser=PageText()
        if content_type.startswith('text/html'):
            parser.feed(decoded)
            decoded=''.join(parser.body)
        body='\n'.join(' '.join(line.split()) for line in decoded.splitlines() if line.strip())
        if not body:raise ValueError('저장할 본문이 없습니다.')
        title=(''.join(parser.title).strip() or urlsplit(current).hostname)[:120]
        return title+' — 기사.txt',(title+'\n'+url+'\n'+body).encode()
    raise ValueError('재지정 횟수 초과')

