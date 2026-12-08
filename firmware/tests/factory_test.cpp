// c++ -std=c++17 firmware/tests/factory_test.cpp -o factory_test
#include "../tfx1/device_credential.h"
#include "../tfx1/ota_transfer.h"
#include "../tfx1/boot_report.h"
#include <cassert>
#include <cstdio>
#include <string>
#include <vector>
#include <limits>

struct Storage {
  std::vector<uint8_t> value;
  unsigned writes=0;
  bool open=true, readable=true, writable=true;
  bool begin(const char *space,bool readOnly) {assert(!strcmp(space,"tfx-auth")&&!readOnly);return open;}
  bool isKey(const char *) {return !value.empty();}
  size_t getBytesLength(const char *) {return value.size();}
  size_t getBytes(const char *,void *out,size_t n) {
    if(!readable || n!=value.size()) return 0;
    memcpy(out,value.data(),n);return n;
  }
  size_t putBytes(const char *,const uint8_t *in,size_t n) {
    if(!writable) return 0;
    ++writes;value.assign(in,in+n);return n;
  }
};

static void factoryCredential() {
  const std::string a(64,'a'),b(64,'3');
  Storage s;char key[65]{};
  auto provision=[&](const std::string &input) {return std::string(device_credential::provision(s,input.c_str(),key));};
  assert(provision("invalid")=="PROVISION:INVALID" && !s.writes);
  assert(provision(std::string(64,'A'))=="PROVISION:INVALID");
  s.writable=false;assert(provision(a)=="PROVISION:ERROR" && !*key);
  s.writable=true;assert(provision(a)=="PROVISION:OK" && key==a && s.writes==1);
  key[0]=0;assert(provision(a)=="PROVISION:OK" && key==a && s.writes==1);
  assert(provision(b)=="PROVISION:LOCKED" && s.writes==1 && key==a);
  s.readable=false;assert(provision(b)=="PROVISION:ERROR" && s.writes==1);
  s.value.resize(1);assert(provision(b)=="PROVISION:ERROR" && s.writes==1);
  const char origin[]="https://release.example";
  for(auto path:{"sync","wait","market","event","heartbeat"}) {
    auto url=std::string(origin)+"/api/v1/device/"+path+"?mac=aa";
    assert(device_credential::headerAllowed(origin,url.c_str()));
  }
  assert(device_credential::headerAllowed(origin,"https://RELEASE.example:443/api/v1/device/sync"));
  for(auto url:{"http://release.example/api/v1/device/sync","https://release.example.attacker.test/api/v1/device/event",
      "https://release.example@elsewhere.test/api/v1/device/wait","https://release.example:444/api/v1/device/sync",
      "https://release.example/firmware/manifest.json","https://release.example/api/v1/device/voice/abc",
      "https://release.example/api/v1/device/heartbeat/foo","https://release.example/api/v1/device/sync?q=\r\nHost:evil",
      "https://release.example/api/v1/device/sync#frag","https://release.example\\@elsewhere.test/api/v1/device/sync"}) {
    assert(!device_credential::headerAllowed(origin,url));
  }
}

static void weakNetwork() {
  const size_t total=2708224, drop=1545200;
  device_ota::TransferWindow w(0);
  uint32_t now=0;
  size_t fragmented=0;
  std::vector<uint8_t> expected(total),received;
  for(size_t i=0;i<total;++i) expected[i]=(uint8_t)(i*37+11);
  while(w.offset<total) {
    assert(!w.expired(now));
    size_t from=w.offset,end=w.end(total);
    size_t got=end-from+1;
    if(from<drop && end>=drop) got=drop-from;
    else if(from>=drop && fragmented<20) {
      got=500; ++fragmented; // More than eight partially written requests.
      now+=300;
    }
    received.insert(received.end(),expected.begin()+from,expected.begin()+from+got);
    w.wrote(got,++now);
    w.complete(w.offset>end,true);
    assert(w.window>=4096 && w.window<=65536 && w.failures==0);
  }
  assert(fragmented==20 && received==expected);
  w=device_ota::TransferWindow(0);
  for(int i=0;i<15;++i) {w.complete(false,false);assert(!w.expired(1000));}
  assert(w.backoff()==4000);
  w.wrote(1024,1001);w.complete(false,true);assert(w.failures==0);
  for(int i=0;i<16;++i) w.complete(false,false);
  assert(w.expired(1020));
  uint32_t nearWrap=std::numeric_limits<uint32_t>::max()-10000;
  w=device_ota::TransferWindow(nearWrap);
  assert(!w.expired(nearWrap+119999u) && w.expired(nearWrap+120000u));
  w.wrote(512,nearWrap+719999u);
  assert(w.expired(nearWrap+720000u));
}
static void coldBootReport() {
  device_policy::BootReport boot;
  int sends=0;
  uint32_t start=UINT32_MAX-15000u;
  auto send=[&](){return ++sends==2;};
  boot.afterSync(start,send);assert(sends==1 && !boot.delivered);
  boot.afterSync(start+29999u,send);assert(sends==1);
  boot.afterSync(start+30000u,send);assert(sends==2 && boot.delivered);
  boot.afterSync(start+90000u,send);assert(sends==2);
}
int main() {
  factoryCredential();weakNetwork();coldBootReport();
  puts("Factory credential enrollment, authorized origins, 57.1% fragmented resume and offline timeout passed.");
}
