// Native regression for the response reader used in both ESP32 polling builds.
#include "../tfx1/sync_http.h"
#include <assert.h>
#include <string>

using sync_http::Response;
static bool parse(const std::string &wire,size_t fragment,Response &parser,std::string &body) {
  for(size_t i=0;i<wire.size();i+=fragment) {
    size_t n=wire.size()-i;
    if(n>fragment) n=fragment;
    if(!parser.feed(wire.data()+i,n,[&](const char *p,size_t count){
      body.append(p,count); return true;
    })) return false;
  }
  return parser.eof();
}
int main() {
  std::string payload="{\"changed\":true,\"pad\":\""+std::string(3400,'t')+"\"}";
  std::string start="HTTP/1.1 200 OK\r\n";
  for(size_t fragment : {1,13,768,8192}) {
    Response fixed; std::string body;
    assert(parse(start+"Content-Length: "+std::to_string(payload.size())+"\r\n\r\n"+payload,fragment,fixed,body));
    assert(fixed.code==200 && !fixed.close && body==payload);
    Response chunked; body.clear();
    std::string wire=start+"Transfer-Encoding: Chunked\r\n\r\n";
    for(char c:payload) wire+="1;extension=A\r\n"+std::string(1,c)+"\r\n";
    assert(parse(wire+"0\r\nDigest: example\r\n\r\n",fragment,chunked,body));
    assert(body==payload && chunked.bytes==payload.size());
    Response close; body.clear();
    assert(parse(start+"Connection: close\r\n\r\n"+payload,fragment,close,body));
    assert(close.close && body==payload);
  }
  for(const char *bad : {"Content-Length: 32769\r\n\r\n", "Content-Length: 10\r\n\r\nabc",
       "Content-Length: 2\r\nContent-Length: 3\r\n\r\nab",
       "Transfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n",
       "Transfer-Encoding: chunked\r\n\r\n8001\r\n", "Transfer-Encoding: gzip\r\n\r\n",
       "Transfer-Encoding: chunked\r\n\r\n1\r\na\n", "Transfer-Encoding: chunked\r\n\r\n0\r\n",
       "Transfer-Encoding: chunked\r\n\r\nQ\r\n", "Content-Length: 0\r\n"}) {
    Response parser; std::string body;
    assert(!parse(start+bad,7,parser,body));
  }
  Response forbidden;
  assert(forbidden.feed("HTTP/1.1 403 Forbidden\r\n",24,[](const char*,size_t){return false;}));
  assert(forbidden.done() && forbidden.code==403 && forbidden.close);
  uint32_t startMs=UINT32_MAX-100;
  sync_http::Budget shortPoll(startMs,startMs,12000);
  assert(!shortPoll.expired(startMs+11999));
  shortPoll.advanced(startMs+11500);
  assert(!shortPoll.expired(startMs+20000));
  assert(shortPoll.expired(startMs+23500));
  shortPoll.advanced(startMs+41000);
  assert(shortPoll.expired(startMs+42000));
  sync_http::Budget longPoll(0,0,35000);
  assert(!longPoll.expired(34000) && longPoll.expired(35000));
}
