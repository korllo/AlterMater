#pragma once
#include "device_policy.h"
#include <stdio.h>

namespace device_ota {
enum Code { Ok=0, Invalid=3, Partition=4, Write=5, Transfer=6, Digest=7, Activate=8, Interrupted=9 };
struct Receipt {
  char version[32]{}, id[37]{};
  int code=0;
};
// Firmware <=0.4.1 stores target#id immediately before selecting the other slot.
// A suffixed error is a durable intent/result. Both remain identifiable on reboot.
inline bool read(const char *raw,const char *running,Receipt &out) {
  if(!raw) return false;
  const char *sep=strchr(raw,'#');
  if(!sep || (size_t)(sep-raw)>=sizeof out.version) return false;
  size_t tail=strlen(sep+1);
  if(tail!=36 && tail!=38) return false;
  Receipt next{};
  memcpy(next.version,raw,sep-raw);
  unsigned parts[3];
  if((next.version[0] || tail==36) && !device_policy::version(next.version,parts)) return false;
  memcpy(next.id,sep+1,36);
  if(!device_policy::uuid(next.id)) return false;
  if(tail==36) next.code=!strcmp(next.version,running)?Ok:Interrupted;
  else {
    if(sep[37]!='#' || sep[38]<'3' || sep[38]>'9') return false;
    next.code=sep[38]-'0';
  }
  out=next;
  return true;
}

template<class Post,class SaveAck,class Erase>
bool finish(const Receipt &result,Post post,SaveAck saveAck,Erase erase) {
  // After a power failure, replaying a correlated terminal event is idempotent.
  // Never consume an old command without a durable device result.
  return post(result) && saveAck(result.id) && erase();
}
} // namespace device_ota
