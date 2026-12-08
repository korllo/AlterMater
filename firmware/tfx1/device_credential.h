#pragma once
#include <string.h>
#include <stdint.h>

namespace device_credential {
constexpr size_t bytes=32;
inline int nibble(char ch) {
  if(ch>='0' && ch<='9') return ch-'0';
  return ch>='a' && ch<='f' ? 10+ch-'a' : -1;
}
inline bool decode(const char *s,uint8_t (&out)[bytes]) {
  if(!s || strlen(s)!=bytes*2) return false;
  for(size_t i=0;i<bytes;++i) {
    int hi=nibble(s[i*2]),lo=nibble(s[i*2+1]);
    if(hi<0 || lo<0) return false;
    out[i]=(hi<<4)|lo;
  }
  return true;
}
inline void encode(const uint8_t (&in)[bytes],char (&out)[bytes*2+1]) {
  static const char hex[]="0123456789abcdef";
  for(size_t i=0;i<bytes;++i) {out[i*2]=hex[in[i]>>4];out[i*2+1]=hex[in[i]&15];}
  out[bytes*2]=0;
}
inline bool headerAllowed(const char *origin,const char *url) {
  if(!url || strncmp(url,"https://",8) || strncmp(origin,"https://",8)) return false;
  const char *path=strchr(url+8,'/');
  if(!path || strpbrk(url,"\r\n \t\\#")) return false;
  size_t host=(size_t)(path-(url+8));
  if(host>=4 && !strncmp(path-4,":443",4)) host-=4;
  if(host!=strlen(origin+8) || strncasecmp(url+8,origin+8,host)) return false;
  const char *const routes[]={"/api/v1/device/sync","/api/v1/device/wait","/api/v1/device/market",
                             "/api/v1/device/event","/api/v1/device/heartbeat"};
  size_t len=strcspn(path,"?");
  for(auto route:routes) if(strlen(route)==len && !strncmp(path,route,len)) return true;
  return false;
}
template<class Storage>
const char *provision(Storage &storage,const char *value,char (&cache)[65]) {
  uint8_t candidate[bytes],existing[bytes];
  if(!decode(value,candidate)) return "PROVISION:INVALID";
  if(!storage.begin("tfx-auth",false)) return "PROVISION:ERROR";
  if(storage.isKey("key")) {
    if(storage.getBytesLength("key")!=bytes || storage.getBytes("key",existing,bytes)!=bytes)
      return "PROVISION:ERROR";
    uint8_t diff=0;
    for(size_t i=0;i<bytes;++i) diff|=existing[i]^candidate[i];
    if(diff) return "PROVISION:LOCKED";
  } else if(storage.putBytes("key",candidate,bytes)!=bytes) return "PROVISION:ERROR";
  encode(candidate,cache);
  return "PROVISION:OK";
}
}
